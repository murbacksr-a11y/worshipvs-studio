"""Motor de reprodução multipista ao vivo por streaming em disco (baixo uso de RAM), Loops e roteamento L/R/ASIO."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Optional

import numpy as np
import sounddevice as sd
import soundfile as sf

from app.config import SAMPLE_RATE
from app.models.project import (
    ChannelMixerState,
    LivePlaybackState,
    RoutingMode,
    SongSection,
    VSProject,
)
from app.services.audio_io import apply_master_eq_and_limiter
from app.services.click_generator import get_click_pulses
from app.services.guide_tts import build_countin_cue_sequence
from app.services.midi_out import MidiOutDispatcher
from app.services.pad_engine import get_pad_loop_buffer, normalize_pad_key

logger = logging.getLogger("worshipvs.live_engine")


def list_audio_devices() -> list[dict]:
    """Lista dispositivos de saída de áudio disponíveis no Windows (WASAPI / ASIO / MME)."""
    devices = []
    try:
        hostapis = sd.query_hostapis()
        for idx, dev in enumerate(sd.query_devices()):
            if dev["max_output_channels"] >= 2:
                api_name = hostapis[dev["hostapi"]]["name"]
                devices.append(
                    {
                        "id": idx,
                        "name": f"{dev['name']} ({api_name})",
                        "channels": int(dev["max_output_channels"]),
                        "is_asio": "ASIO" in api_name.upper(),
                        "default_sr": int(dev["default_samplerate"]),
                    }
                )
    except Exception as exc:
        logger.warning("Erro ao listar dispositivos de áudio: %s", exc)
    return devices


class LiveAudioEngine:
    """Engine multipista por streaming direto do disco com Loops sample-accurate e Voz Guia dinâmica."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stream: Optional[sd.OutputStream] = None
        self._project_dir: Optional[Path] = None
        self._project: Optional[VSProject] = None

        # Handles abertos para streaming direto do SSD (~35 MB de RAM em vez de ~500 MB)
        self._track_files: dict[str, sf.SoundFile] = {}
        self._track_frames: dict[str, int] = {}
        self._track_pos: dict[str, int] = {}
        # Pequenas cues dinâmicas ficam em memória para disparo instantâneo
        self._cues: dict[str, np.ndarray] = {}
        self._total_samples: int = 0

        # Estado de reprodução
        self._is_playing: bool = False
        self._cursor: int = 0
        self._loop_enabled: bool = False
        self._loop_section_id: Optional[str] = None
        self._queued_section_id: Optional[str] = None
        self._loop_count: int = 0
        self._device_id: Optional[int] = None
        self._out_channels: int = 2

        # Cue dinâmica agendada
        self._active_dynamic_cue: Optional[tuple[np.ndarray, int]] = None
        self._last_cue_trigger_key: Optional[str] = None
        self._vu_peaks: dict[str, float] = {}

        # Modo Espontâneo & Pad Contínuo
        self._spontaneous_state: str = "off"  # off | counting_in | active | exiting
        self._spont_wait_downbeat_s: Optional[int] = None
        self._spont_cue_remaining: int = 0
        self._spont_started_from_stop: bool = False
        self._spont_exit_target_sec_id: Optional[str] = None
        self._spont_exit_wait_bar: bool = False
        self._spont_click_bar: Optional[np.ndarray] = None
        self._spont_click_pos: int = 0

        self._pad_enabled: bool = False
        self._pad_pinned: bool = False
        self._pad_model: str = "warm_analog"
        self._pad_key: str = "C"
        self._pad_volume: float = 0.65
        self._pad_pos: int = 0
        self._pad_buf: Optional[np.ndarray] = None

        self.midi_out = MidiOutDispatcher()
        self._last_midi_label: Optional[str] = None
        # Buffer pré-alocado para reduzir alocações e Garbage Collection no callback de áudio
        self._scratch_seg: np.ndarray = np.zeros((16384, 2), dtype=np.float32)

        # Fase 1 (Palco Ao Vivo): Fade-Out suave, Crossfade em Loop/Jump e Auto-Pad no final
        self._auto_pad_on_end: bool = False
        self._fade_out_active: bool = False
        self._fade_out_pos: int = 0
        self._fade_out_total: int = int(round(3.0 * SAMPLE_RATE))
        self._fade_keep_pad: bool = False
        self._crossfade_samples: int = int(round(0.010 * SAMPLE_RATE))  # ~10ms anti-estalo
        self._xfade_in_rem: int = 0
        self._end_pad_holding: bool = False

    def _close_track_handles(self) -> None:
        for fh in self._track_files.values():
            try:
                fh.close()
            except Exception:
                pass
        self._track_files.clear()
        self._track_frames.clear()
        self._track_pos.clear()

    def unload(self) -> None:
        self.stop()
        with self._lock:
            self._close_track_handles()
            self._cues.clear()
            self._project = None
            self._total_samples = 0

    def load_project(self, project: VSProject, project_dir: Path, keep_pad: bool = False) -> None:
        was_pad_on = keep_pad and self._pad_enabled
        if not was_pad_on:
            self.stop()
        with self._lock:
            self._is_playing = was_pad_on
            self._close_track_handles()
            self._project = project
            self._project_dir = project_dir
            self._cues.clear()
            self._cursor = 0
            self._loop_count = 0
            self._loop_enabled = False
            self._loop_section_id = None
            self._queued_section_id = None
            self._active_dynamic_cue = None
            self._last_cue_trigger_key = None
            self._last_midi_label = None

            max_len = 0
            for ch in project.channels:
                if not ch.file_path:
                    continue
                wav = project_dir / ch.file_path
                if wav.exists():
                    fh = sf.SoundFile(str(wav), mode="r")
                    self._track_files[ch.id] = fh
                    self._track_frames[ch.id] = int(fh.frames)
                    self._track_pos[ch.id] = 0
                    max_len = max(max_len, int(fh.frames))

            for sec in project.sections:
                for key, rel in ((f"cue_{sec.id}", sec.cue_file), (f"loop_{sec.id}", sec.loop_cue_file)):
                    if rel:
                        p = project_dir / rel
                        if p.exists():
                            c_data, _ = sf.read(str(p), dtype="float32", always_2d=True)
                            if c_data.shape[1] == 1:
                                c_data = np.repeat(c_data, 2, axis=1)
                            self._cues[key] = c_data[:, :2]

            # Prepara recursos de Modo Espontâneo e Pad Contínuo (Click loop 1 compasso + voz Piper "Espontâneo 1-2-3-4")
            self._spontaneous_state = "off"
            self._spont_wait_downbeat_s = None
            self._spont_cue_remaining = 0
            self._spont_exit_target_sec_id = None
            self._spont_exit_wait_bar = False
            self._spont_click_pos = 0
            self._pad_pos = 0
            self._pad_enabled = was_pad_on
            self._pad_pinned = was_pad_on
            self._fade_out_active = False
            self._fade_out_pos = 0
            self._xfade_in_rem = 0
            self._end_pad_holding = False
            self._pad_key = normalize_pad_key(project.analysis.musical_key)
            self._pad_buf = get_pad_loop_buffer(self._pad_model, self._pad_key)

            bpb = (
                3
                if project.analysis.time_signature == "3/4"
                else (6 if project.analysis.time_signature == "6/8" else 4)
            )
            bpm = max(40.0, project.analysis.bpm_mean)
            beat_dur = 60.0 / bpm
            bar_samples = max(1, int(round(beat_dur * bpb * SAMPLE_RATE)))
            click_mono = np.zeros(bar_samples, dtype=np.float32)
            if project.click_config.enabled:
                p_acc, p_beat, p_sub = get_click_pulses(project.click_config, SAMPLE_RATE)
                subdiv = int(project.click_config.subdivision.value)
                for b in range(bpb):
                    idx = int(round(b * beat_dur * SAMPLE_RATE))
                    pulse = p_acc if (b == 0 and project.click_config.accent_first_beat) else p_beat
                    end = min(bar_samples, idx + len(pulse))
                    if end > idx:
                        click_mono[idx:end] += pulse[: end - idx]
                    if subdiv > 1:
                        for s in range(1, subdiv):
                            s_idx = int(round((b + s / subdiv) * beat_dur * SAMPLE_RATE))
                            s_end = min(bar_samples, s_idx + len(p_sub))
                            if s_end > s_idx:
                                click_mono[s_idx:s_end] += p_sub[: s_end - s_idx]
                click_mono = np.clip(click_mono, -0.98, 0.98)
            self._spont_click_bar = np.stack([click_mono, click_mono], axis=1)

            cues_dir = project_dir / "audio" / "cues"
            self._cues["spont_enter"] = build_countin_cue_sequence(
                label_text="Espontâneo",
                bpm=bpm,
                beats_per_bar=bpb,
                cues_dir=cues_dir,
                label_voice_id="piper_faber",
                speed=project.guide_config.speed,
            )

            self._total_samples = max_len

    def update_project_meta(self, project: VSProject) -> None:
        with self._lock:
            self._project = project

    def set_device(self, device_id: Optional[int]) -> None:
        was_playing = self._is_playing
        self.stop()
        with self._lock:
            self._device_id = device_id
            if device_id is not None:
                info = sd.query_devices(device_id)
                self._out_channels = max(2, min(8, int(info["max_output_channels"])))
            else:
                self._out_channels = 2
        if was_playing:
            self.play()

    def play(self) -> None:
        with self._lock:
            if not self._project or self._total_samples == 0:
                return
            self._end_pad_holding = False
            self._fade_out_active = False
            if self._cursor >= self._total_samples:
                self._cursor = 0
            if self._is_playing and self._stream is not None:
                return
            req_channels = (
                max(2, min(self._out_channels, 4))
                if self._project.routing_mode == RoutingMode.ASIO_MULTICHANNEL
                else 2
            )
            self._is_playing = True
            self._stream = sd.OutputStream(
                samplerate=SAMPLE_RATE,
                blocksize=1024,
                device=self._device_id,
                channels=req_channels,
                dtype="float32",
                callback=self._audio_callback,
            )
            self._stream.start()

    def pause(self) -> None:
        with self._lock:
            self._is_playing = False
            if self._stream is not None:
                try:
                    self._stream.stop()
                    self._stream.close()
                except Exception:
                    pass
                self._stream = None

    def stop(self) -> None:
        self.pause()
        with self._lock:
            self._cursor = 0
            self._loop_count = 0
            self._active_dynamic_cue = None
            self._last_cue_trigger_key = None
            self._spontaneous_state = "off"
            self._spont_wait_downbeat_s = None
            self._spont_cue_remaining = 0
            self._spont_exit_target_sec_id = None
            self._spont_exit_wait_bar = False
            self._fade_out_active = False
            self._fade_out_pos = 0
            self._xfade_in_rem = 0
            self._end_pad_holding = False
            self._pad_enabled = self._pad_pinned

    def fade_out_stop(self, duration_sec: float = 3.0, keep_pad: bool = False) -> LivePlaybackState:
        """Inicia Fade-Out suave (padrão 3s) antes de parar a música (opcionalmente mantendo o Pad)."""
        with self._lock:
            if not self._is_playing:
                return self.get_state()
            dur = max(0.3, min(12.0, float(duration_sec)))
            self._fade_out_total = max(1, int(round(dur * SAMPLE_RATE)))
            self._fade_out_pos = 0
            self._fade_keep_pad = bool(keep_pad)
            self._fade_out_active = True
            return self.get_state()

    def set_auto_pad_on_end(self, enabled: bool) -> LivePlaybackState:
        """Define se o Pad Contínuo no tom da música assume automaticamente ao final da faixa."""
        with self._lock:
            self._auto_pad_on_end = bool(enabled)
            return self.get_state()

    def set_pad(
        self,
        enabled: Optional[bool] = None,
        model: Optional[str] = None,
        key: Optional[str] = None,
        volume: Optional[float] = None,
    ) -> LivePlaybackState:
        should_start = False
        with self._lock:
            if model is not None:
                self._pad_model = model
            if key is not None:
                self._pad_key = normalize_pad_key(key)
            if volume is not None:
                self._pad_volume = float(np.clip(volume, 0.0, 1.5))
            if model is not None or key is not None or self._pad_buf is None:
                self._pad_buf = get_pad_loop_buffer(self._pad_model, self._pad_key)
                self._pad_pos = self._pad_pos % max(1, len(self._pad_buf))
            if enabled is not None:
                self._pad_enabled = bool(enabled)
                self._pad_pinned = bool(enabled)
                if enabled and not self._is_playing:
                    should_start = True
        if should_start:
            self.play()
        return self.get_state()

    def enter_spontaneous(self) -> LivePlaybackState:
        should_start = False
        with self._lock:
            if not self._project:
                return self.get_state()
            if self._spontaneous_state in ("counting_in", "active"):
                return self.exit_spontaneous()

            cue_arr = self._cues.get("spont_enter")
            if cue_arr is None:
                return self.get_state()

            self._loop_enabled = False
            self._loop_section_id = None
            self._queued_section_id = None
            self._spont_exit_target_sec_id = None
            self._spont_exit_wait_bar = False

            if not self._is_playing or self._cursor >= self._total_samples:
                self._spontaneous_state = "counting_in"
                self._spont_started_from_stop = True
                self._spont_wait_downbeat_s = None
                self._spont_click_pos = 0
                self._active_dynamic_cue = (cue_arr, 0)
                self._spont_cue_remaining = len(cue_arr)
                should_start = True
            else:
                cur_t = self._cursor / SAMPLE_RATE
                next_db = next(
                    (db for db in (self._project.analysis.downbeats or []) if db > cur_t + 0.04),
                    None,
                )
                if next_db is not None and (next_db - cur_t) < 5.0:
                    self._spont_wait_downbeat_s = int(round(next_db * SAMPLE_RATE))
                else:
                    self._spontaneous_state = "counting_in"
                    self._spont_started_from_stop = False
                    self._spont_wait_downbeat_s = None
                    self._active_dynamic_cue = (cue_arr, 0)
                    self._spont_cue_remaining = len(cue_arr)
        if should_start:
            self.play()
        return self.get_state()

    def exit_spontaneous(self, target_section_id: Optional[str] = None) -> LivePlaybackState:
        with self._lock:
            if not self._project or self._spontaneous_state == "off":
                return self.get_state()

            target_sec = self._find_section(target_section_id) if target_section_id else None
            if target_sec is None:
                target_sec = self._section_at_time(self._cursor / SAMPLE_RATE)
            if target_sec is None and self._project.sections:
                target_sec = self._project.sections[0]
            if target_sec is None:
                self._spontaneous_state = "off"
                self._pad_enabled = self._pad_pinned
                return self.get_state()

            bpb = (
                3
                if self._project.analysis.time_signature == "3/4"
                else (6 if self._project.analysis.time_signature == "6/8" else 4)
            )
            bpm = max(40.0, self._project.analysis.bpm_mean)
            cues_dir = (self._project_dir or Path(".")) / "audio" / "cues"
            exit_cue = build_countin_cue_sequence(
                label_text=target_sec.cue_text or target_sec.name,
                bpm=bpm,
                beats_per_bar=bpb,
                cues_dir=cues_dir,
                label_voice_id=self._project.guide_config.voice_id,
                speed=self._project.guide_config.speed,
                section=target_sec,
            )
            self._cues["spont_exit"] = exit_cue
            self._spont_exit_target_sec_id = target_sec.id

            if self._spontaneous_state == "counting_in" or (self._spont_click_pos < 2048):
                self._spontaneous_state = "exiting"
                self._spont_exit_wait_bar = False
                self._active_dynamic_cue = (exit_cue, 0)
                self._spont_cue_remaining = len(exit_cue)
            else:
                self._spont_exit_wait_bar = True
            return self.get_state()

    def seek(self, time_sec: float) -> None:
        with self._lock:
            s = int(round(max(0.0, time_sec) * SAMPLE_RATE))
            self._cursor = min(s, max(0, self._total_samples - 1))
            self._active_dynamic_cue = None
            self._last_cue_trigger_key = None

    def toggle_section_loop(self, section_id: str) -> LivePlaybackState:
        with self._lock:
            if self._loop_enabled and self._loop_section_id == section_id:
                self._loop_enabled = False
                self._loop_section_id = None
            else:
                self._loop_enabled = True
                self._loop_section_id = section_id
                self._loop_count = 0
                if not self._is_playing:
                    sec = self._find_section(section_id)
                    if sec:
                        self._cursor = int(round(sec.start_sec * SAMPLE_RATE))
            return self.get_state()

    def queue_section_jump(self, section_id: str) -> LivePlaybackState:
        with self._lock:
            if self._spontaneous_state != "off":
                return self.exit_spontaneous(section_id)
            self._queued_section_id = section_id
            if self._loop_section_id != section_id:
                self._loop_enabled = False
                self._loop_section_id = None
            return self.get_state()

    def exit_loop(self) -> LivePlaybackState:
        with self._lock:
            self._loop_enabled = False
            self._loop_section_id = None
            return self.get_state()

    def _find_section(self, sec_id: Optional[str]) -> Optional[SongSection]:
        if not self._project or not sec_id:
            return None
        for sec in self._project.sections:
            if sec.id == sec_id:
                return sec
        return None

    def _section_at_time(self, t_sec: float) -> Optional[SongSection]:
        if not self._project:
            return None
        for sec in self._project.sections:
            if sec.start_sec <= t_sec < sec.end_sec:
                return sec
        return self._project.sections[-1] if self._project.sections else None

    def get_state(self) -> LivePlaybackState:
        with self._lock:
            pos_sec = self._cursor / SAMPLE_RATE
            cur_sec = self._section_at_time(pos_sec)
            cur_bar = 1
            cur_beat = 1
            if self._project and self._project.analysis.downbeats:
                dbs = self._project.analysis.downbeats
                cur_bar = max(1, int(np.searchsorted(dbs, pos_sec + 0.02, side="right")))
            if self._project and self._project.analysis.beats:
                beats = self._project.analysis.beats
                b_idx = int(np.searchsorted(beats, pos_sec + 0.02, side="right"))
                bpb = (
                    3
                    if self._project.analysis.time_signature == "3/4"
                    else (6 if self._project.analysis.time_signature == "6/8" else 4)
                )
                cur_beat = ((max(1, b_idx) - 1) % bpb) + 1

            if self._is_playing and self.midi_out.get_config().enabled:
                midi_key = (
                    "Espontâneo"
                    if self._spontaneous_state == "active"
                    else (f"{cur_sec.id}:{cur_sec.type.value}" if cur_sec else None)
                )
                if midi_key and midi_key != self._last_midi_label:
                    self._last_midi_label = midi_key
                    lbl = "Espontâneo" if self._spontaneous_state == "active" else cur_sec.type.value  # type: ignore[union-attr]
                    threading.Thread(
                        target=self.midi_out.send_section_trigger,
                        args=(lbl,),
                        daemon=True,
                    ).start()

            return LivePlaybackState(
                is_playing=self._is_playing,
                position_sec=round(pos_sec, 3),
                current_bar=cur_bar,
                current_beat=cur_beat,
                current_section_id=cur_sec.id if cur_sec else None,
                loop_section_id=self._loop_section_id,
                loop_enabled=self._loop_enabled,
                queued_section_id=self._queued_section_id,
                loop_count=self._loop_count,
                audio_device=str(self._device_id) if self._device_id is not None else "Padrão",
                spontaneous_state=self._spontaneous_state,  # type: ignore[arg-type]
                pad_enabled=self._pad_enabled,
                pad_model=self._pad_model,
                pad_key=self._pad_key,
                pad_volume=self._pad_volume,
                auto_pad_on_end=self._auto_pad_on_end,
                fade_out_active=self._fade_out_active,
            )

    def get_peaks(self) -> dict[str, float]:
        with self._lock:
            return dict(self._vu_peaks)

    def _maybe_trigger_dynamic_cue(self, cursor: int) -> bool:
        if not self._project:
            return False

        lead_sec = (60.0 / max(self._project.analysis.bpm_mean, 40.0)) * (
            self._project.guide_config.lead_in_beats
        )
        lead_samples = int(round(lead_sec * SAMPLE_RATE))

        dbs = self._project.analysis.downbeats or []

        if self._queued_section_id and dbs:
            for idx_db, db in enumerate(dbs):
                db_s = int(round(db * SAMPLE_RATE))
                prev_db_s = int(round(dbs[idx_db - 1] * SAMPLE_RATE)) if idx_db > 0 else max(0, db_s - lead_samples)
                if prev_db_s <= cursor < db_s:
                    key = f"cue_{self._queued_section_id}"
                    trigger_id = f"jump_{db_s}_{key}"
                    if self._last_cue_trigger_key != trigger_id and key in self._cues:
                        self._active_dynamic_cue = (self._cues[key], 0)
                        self._last_cue_trigger_key = trigger_id
                    return True

        if self._loop_enabled and self._loop_section_id:
            loop_sec = self._find_section(self._loop_section_id)
            if loop_sec:
                end_s = int(round(loop_sec.end_sec * SAMPLE_RATE))
                trigger_s = end_s - lead_samples
                if dbs:
                    idx_end = int(np.searchsorted(dbs, loop_sec.end_sec - 0.05, side="left")) - 1
                    if idx_end >= 0:
                        trigger_s = int(round(float(dbs[idx_end]) * SAMPLE_RATE))
                if trigger_s <= cursor < end_s:
                    key = f"loop_{loop_sec.id}"
                    trigger_id = f"loop_{self._loop_count}_{key}"
                    if self._last_cue_trigger_key != trigger_id and key in self._cues:
                        self._active_dynamic_cue = (self._cues[key], 0)
                        self._last_cue_trigger_key = trigger_id
                    return True

        return False

    def _route_channel(
        self,
        out_buf: np.ndarray,
        sig: np.ndarray,
        ch_state: ChannelMixerState,
        routing_mode: RoutingMode,
    ) -> None:
        out_ch = out_buf.shape[1]
        if routing_mode == RoutingMode.SPLIT_LR:
            mono = 0.5 * (sig[:, 0] + sig[:, 1])
            if ch_state.route_target == "L":
                out_buf[:, 0] += mono
            elif ch_state.route_target == "R":
                out_buf[:, 1] += mono
            else:
                gain_l = float(np.clip(1.0 - max(0.0, ch_state.pan), 0.0, 1.0))
                gain_r = float(np.clip(1.0 + min(0.0, ch_state.pan), 0.0, 1.0))
                out_buf[:, 0] += sig[:, 0] * gain_l
                out_buf[:, 1] += sig[:, 1] * gain_r
        elif routing_mode == RoutingMode.ASIO_MULTICHANNEL and out_ch >= 4:
            if ch_state.route_target == "ASIO_3":
                out_buf[:, 2] += 0.5 * (sig[:, 0] + sig[:, 1])
            elif ch_state.route_target == "ASIO_4":
                out_buf[:, 3] += 0.5 * (sig[:, 0] + sig[:, 1])
            else:
                out_buf[:, 0] += sig[:, 0]
                out_buf[:, 1] += sig[:, 1]
        else:
            gain_l = float(np.clip(1.0 - max(0.0, ch_state.pan), 0.0, 1.0))
            gain_r = float(np.clip(1.0 + min(0.0, ch_state.pan), 0.0, 1.0))
            out_buf[:, 0] += sig[:, 0] * gain_l
            out_buf[:, 1] += sig[:, 1] * gain_r

    def _read_track_slice(self, ch_id: str, start_s: int, count: int) -> Optional[np.ndarray]:
        fh = self._track_files.get(ch_id)
        total = self._track_frames.get(ch_id, 0)
        if fh is None or start_s >= total or count <= 0:
            return None
        avail = min(count, total - start_s)
        if self._track_pos.get(ch_id, -1) != start_s:
            fh.seek(start_s)
        seg = fh.read(frames=avail, dtype="float32", always_2d=True)
        self._track_pos[ch_id] = start_s + seg.shape[0]
        if seg.shape[1] == 1:
            seg = np.repeat(seg, 2, axis=1)
        elif seg.shape[1] > 2:
            seg = seg[:, :2]
        return seg

    def _copy_circular_scaled(
        self, src: np.ndarray, pos: int, count: int, gain: float
    ) -> tuple[np.ndarray, int]:
        """Copia `count` frames de buffer circular aplicando ganho sem alocações repetidas."""
        n_total = len(src)
        if count <= len(self._scratch_seg):
            dst = self._scratch_seg[:count]
        else:
            dst = np.empty((count, 2), dtype=np.float32)
        rem = count
        out_off = 0
        while rem > 0:
            take = min(rem, n_total - pos)
            np.multiply(src[pos : pos + take], np.float32(gain), out=dst[out_off : out_off + take])
            pos = (pos + take) % n_total
            out_off += take
            rem -= take
        return dst, pos

    def _mix_pad_slice(self, out_buf: np.ndarray, count: int) -> None:
        if not self._pad_enabled or self._pad_buf is None or not self._project or count <= 0:
            self._vu_peaks["pad"] = 0.0
            return
        buf = self._pad_buf
        if len(buf) == 0:
            return
        seg, self._pad_pos = self._copy_circular_scaled(buf, self._pad_pos, count, self._pad_volume)
        self._vu_peaks["pad"] = float(max(abs(float(seg.min())), abs(float(seg.max()))))

        mode = self._project.routing_mode
        if mode == RoutingMode.SPLIT_LR:
            out_buf[:, 1] += 0.5 * (seg[:, 0] + seg[:, 1])
        else:
            out_buf[:, 0] += seg[:, 0]
            out_buf[:, 1] += seg[:, 1]

    def _mix_spont_click_and_cue(self, out_buf: np.ndarray, count: int, with_pad: bool) -> None:
        if not self._project or count <= 0:
            return
        ch_map = {c.id: c for c in self._project.channels}
        click_ch = ch_map.get("click")
        guia_ch = ch_map.get("voz_guia")

        if self._spont_click_bar is not None and click_ch and not click_ch.mute:
            cbar = self._spont_click_bar
            if len(cbar) > 0:
                c_seg, self._spont_click_pos = self._copy_circular_scaled(
                    cbar, self._spont_click_pos, count, click_ch.volume
                )
                self._vu_peaks["click"] = float(max(abs(float(c_seg.min())), abs(float(c_seg.max()))))
                self._route_channel(out_buf, c_seg, click_ch, self._project.routing_mode)
            else:
                self._vu_peaks["click"] = 0.0
        else:
            self._vu_peaks["click"] = 0.0

        if self._active_dynamic_cue is not None and guia_ch and not guia_ch.mute:
            cue_arr, cue_pos = self._active_dynamic_cue
            avail = min(count, cue_arr.shape[0] - cue_pos)
            if avail > 0:
                g_seg = cue_arr[cue_pos : cue_pos + avail] * np.float32(guia_ch.volume)
                self._route_channel(out_buf[:avail], g_seg, guia_ch, self._project.routing_mode)
                self._vu_peaks["voz_guia"] = float(np.max(np.abs(g_seg)))
                cue_pos += avail
                self._spont_cue_remaining = max(0, self._spont_cue_remaining - avail)
                self._active_dynamic_cue = (cue_arr, cue_pos) if cue_pos < cue_arr.shape[0] else None
            else:
                self._active_dynamic_cue = None
                self._spont_cue_remaining = 0
                self._vu_peaks["voz_guia"] = 0.0
        else:
            self._vu_peaks["voz_guia"] = 0.0

        if with_pad:
            self._mix_pad_slice(out_buf, count)

    def _render_slice(self, out_buf: np.ndarray, start_s: int, count: int) -> None:
        if not self._project or count <= 0:
            return
        channels = self._project.channels
        any_solo = any(c.solo for c in channels)
        suppress_static_guide = (
            self._spontaneous_state == "counting_in"
            or self._maybe_trigger_dynamic_cue(start_s)
        )

        for ch_state in channels:
            if ch_state.mute or (any_solo and not ch_state.solo):
                self._vu_peaks[ch_state.id] = 0.0
                continue

            if ch_state.id == "voz_guia" and suppress_static_guide:
                if self._active_dynamic_cue is not None:
                    cue_arr, cue_pos = self._active_dynamic_cue
                    avail = min(count, cue_arr.shape[0] - cue_pos)
                    if avail > 0:
                        seg = cue_arr[cue_pos : cue_pos + avail] * np.float32(ch_state.volume)
                        self._route_channel(out_buf[:avail], seg, ch_state, self._project.routing_mode)
                        self._vu_peaks[ch_state.id] = float(np.max(np.abs(seg)))
                        cue_pos += avail
                        if self._spontaneous_state == "counting_in":
                            self._spont_cue_remaining = max(0, self._spont_cue_remaining - avail)
                        self._active_dynamic_cue = (
                            (cue_arr, cue_pos) if cue_pos < cue_arr.shape[0] else None
                        )
                    else:
                        self._active_dynamic_cue = None
                        if self._spontaneous_state == "counting_in":
                            self._spont_cue_remaining = 0
                        self._vu_peaks[ch_state.id] = 0.0
                else:
                    self._vu_peaks[ch_state.id] = 0.0
                continue

            seg = self._read_track_slice(ch_state.id, start_s, count)
            if seg is None or seg.shape[0] == 0:
                self._vu_peaks[ch_state.id] = 0.0
                continue
            seg = seg * np.float32(ch_state.volume)
            self._vu_peaks[ch_state.id] = float(np.max(np.abs(seg)))
            self._route_channel(out_buf[: seg.shape[0]], seg, ch_state, self._project.routing_mode)

        if self._pad_enabled and not (self._fade_out_active and self._fade_keep_pad):
            self._mix_pad_slice(out_buf, count)

    def _finalize_output_block(self, outdata: np.ndarray, frames: int) -> None:
        """Aplica Fade-Out suave, EQ Master 3 bandas na saída da banda e Limiter -1 dBFS."""
        if not self._project:
            return
        if self._fade_out_active:
            total = max(1, self._fade_out_total)
            start_pos = self._fade_out_pos
            end_pos = min(total, start_pos + frames)
            n_ramp = end_pos - start_pos
            if n_ramp > 0:
                gains = np.linspace(
                    1.0 - (start_pos / total),
                    1.0 - (end_pos / total),
                    n_ramp,
                    dtype=np.float32,
                )[:, None]
                outdata[:n_ramp] *= gains
            if n_ramp < frames:
                outdata[n_ramp:] = 0.0
            self._fade_out_pos = end_pos
            if self._fade_keep_pad and self._pad_enabled:
                self._mix_pad_slice(outdata, frames)
            if self._fade_out_pos >= total:
                self._fade_out_active = False
                self._fade_out_pos = 0
                self._cursor = 0
                self._loop_count = 0
                self._active_dynamic_cue = None
                self._last_cue_trigger_key = None
                if self._fade_keep_pad:
                    self._pad_enabled = True
                    self._pad_pinned = True
                    self._end_pad_holding = True
                else:
                    self._is_playing = False

        eq = self._project.master_eq
        if self._project.routing_mode == RoutingMode.SPLIT_LR:
            outdata[:, 1:2] = apply_master_eq_and_limiter(
                outdata[:, 1:2],
                sr=SAMPLE_RATE,
                low_db=eq.low_db,
                mid_db=eq.mid_db,
                high_db=eq.high_db,
                limiter_enabled=eq.limiter_enabled,
            )
            if eq.limiter_enabled:
                outdata[:, 0:1] = apply_master_eq_and_limiter(
                    outdata[:, 0:1],
                    sr=SAMPLE_RATE,
                    low_db=0.0,
                    mid_db=0.0,
                    high_db=0.0,
                    limiter_enabled=True,
                )
        else:
            outdata[:, :2] = apply_master_eq_and_limiter(
                outdata[:, :2],
                sr=SAMPLE_RATE,
                low_db=eq.low_db,
                mid_db=eq.mid_db,
                high_db=eq.high_db,
                limiter_enabled=eq.limiter_enabled,
            )
        np.clip(outdata, -0.99, 0.99, out=outdata)

    def _audio_callback(self, outdata: np.ndarray, frames: int, time_info, status) -> None:
        outdata.fill(0.0)
        with self._lock:
            if not self._is_playing or not self._project:
                return

            # Estado Espontâneo ativo ou saindo / iniciando fora da faixa
            if self._spontaneous_state in ("active", "exiting") or (
                self._spontaneous_state == "counting_in" and self._spont_started_from_stop
            ):
                if self._spontaneous_state == "active" and self._spont_exit_wait_bar and self._spont_click_bar is not None:
                    n_bar = len(self._spont_click_bar)
                    to_wrap = n_bar - self._spont_click_pos
                    if to_wrap <= frames:
                        self._mix_spont_click_and_cue(outdata[:to_wrap], to_wrap, with_pad=True)
                        self._spontaneous_state = "exiting"
                        self._spont_exit_wait_bar = False
                        ex_cue = self._cues.get("spont_exit")
                        if ex_cue is not None:
                            self._active_dynamic_cue = (ex_cue, 0)
                            self._spont_cue_remaining = len(ex_cue)
                        rem = frames - to_wrap
                        if rem > 0:
                            self._mix_spont_click_and_cue(outdata[to_wrap:], rem, with_pad=True)
                        np.clip(outdata, -0.99, 0.99, out=outdata)
                        return

                self._mix_spont_click_and_cue(
                    outdata,
                    frames,
                    with_pad=(self._spontaneous_state in ("active", "exiting") or self._pad_enabled),
                )
                if self._spontaneous_state == "counting_in" and self._spont_cue_remaining <= 0:
                    self._spontaneous_state = "active"
                    self._pad_enabled = True
                    self._spont_click_pos = 0
                elif self._spontaneous_state == "exiting" and self._spont_cue_remaining <= 0:
                    target = self._find_section(self._spont_exit_target_sec_id)
                    if target is not None and self._total_samples > 0:
                        self._cursor = min(
                            max(0, int(round(target.start_sec * SAMPLE_RATE))),
                            self._total_samples - 1,
                        )
                    self._spontaneous_state = "off"
                    self._pad_enabled = self._pad_pinned
                    self._spont_exit_target_sec_id = None
                    self._last_cue_trigger_key = None
                    if self._total_samples == 0 and not self._pad_enabled:
                        self._is_playing = False
                np.clip(outdata, -0.99, 0.99, out=outdata)
                return

            if self._total_samples == 0 or self._end_pad_holding:
                if self._pad_enabled:
                    self._mix_pad_slice(outdata, frames)
                self._finalize_output_block(outdata, frames)
                return

            remaining = frames
            write_offset = 0

            while remaining > 0:
                if self._cursor >= self._total_samples:
                    if self._auto_pad_on_end:
                        self._pad_enabled = True
                        self._pad_pinned = True
                        self._end_pad_holding = True
                        self._mix_pad_slice(outdata[write_offset:], remaining)
                    else:
                        self._is_playing = False
                        self._cursor = 0
                    break

                if self._spont_wait_downbeat_s is not None and self._cursor >= self._spont_wait_downbeat_s:
                    cue_arr = self._cues.get("spont_enter")
                    self._spont_wait_downbeat_s = None
                    if cue_arr is not None:
                        self._spontaneous_state = "counting_in"
                        self._spont_started_from_stop = False
                        self._active_dynamic_cue = (cue_arr, 0)
                        self._spont_cue_remaining = len(cue_arr)

                next_boundary = self._total_samples
                jump_target: Optional[int] = None
                is_loop_wrap = False

                if self._spont_wait_downbeat_s is not None and self._spont_wait_downbeat_s < next_boundary:
                    next_boundary = max(self._cursor + 1, self._spont_wait_downbeat_s)

                if self._queued_section_id and self._project.analysis.downbeats:
                    cur_t = self._cursor / SAMPLE_RATE
                    for db in self._project.analysis.downbeats:
                        if db > cur_t + 0.005:
                            db_sample = int(round(db * SAMPLE_RATE))
                            if db_sample < next_boundary:
                                next_boundary = db_sample
                                target_sec = self._find_section(self._queued_section_id)
                                if target_sec:
                                    jump_target = int(round(target_sec.start_sec * SAMPLE_RATE))
                            break

                if self._loop_enabled and self._loop_section_id:
                    loop_sec = self._find_section(self._loop_section_id)
                    if loop_sec:
                        loop_start_s = int(round(loop_sec.start_sec * SAMPLE_RATE))
                        loop_end_s = int(round(loop_sec.end_sec * SAMPLE_RATE))
                        if loop_start_s <= self._cursor < loop_end_s and loop_end_s <= next_boundary:
                            next_boundary = loop_end_s
                            jump_target = loop_start_s
                            is_loop_wrap = True

                chunk = min(remaining, max(1, next_boundary - self._cursor))
                chunk_buf = outdata[write_offset : write_offset + chunk]
                self._render_slice(
                    chunk_buf,
                    self._cursor,
                    chunk,
                )
                if self._xfade_in_rem > 0 and chunk > 0:
                    xf_n = min(chunk, self._xfade_in_rem)
                    start_g = 1.0 - (self._xfade_in_rem / max(1, self._crossfade_samples))
                    end_g = 1.0 - ((self._xfade_in_rem - xf_n) / max(1, self._crossfade_samples))
                    chunk_buf[:xf_n] *= np.linspace(start_g, end_g, xf_n, dtype=np.float32)[:, None]
                    self._xfade_in_rem -= xf_n
                self._cursor += chunk
                write_offset += chunk
                remaining -= chunk

                if self._spontaneous_state == "counting_in" and self._spont_cue_remaining <= 0:
                    self._spontaneous_state = "active"
                    self._pad_enabled = True
                    self._spont_click_pos = 0
                    break

                if self._cursor >= next_boundary and jump_target is not None:
                    xf_out = min(chunk, self._crossfade_samples)
                    if xf_out > 1:
                        chunk_buf[-xf_out:] *= np.linspace(1.0, 0.0, xf_out, dtype=np.float32)[:, None]
                    self._xfade_in_rem = self._crossfade_samples
                    self._cursor = jump_target
                    if is_loop_wrap:
                        self._loop_count += 1
                    else:
                        self._queued_section_id = None
                    self._last_cue_trigger_key = None

            self._finalize_output_block(outdata, frames)

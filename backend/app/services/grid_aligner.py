"""Alinhamento ao Grid, remoção de silêncio inicial e inserção de Pré-Contagem (Count-in)."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

import numpy as np
from pedalboard import time_stretch

from app.config import SAMPLE_RATE
from app.models.project import GridMode, MusicalAnalysis, SongSection, StemId, TempoPoint
from app.services.audio_io import read_stereo, write_stereo

logger = logging.getLogger("worshipvs.grid_aligner")


def trim_leading_silence(
    wav_path: Path,
    threshold: float = 0.012,
    pre_margin_sec: float = 0.025,
) -> float:
    """
    Remove silêncio morto ou ruído residual inicial antes da primeira entrada musical
    para sincronizar o grid. Retorna quantos segundos foram cortados.
    """
    audio, sr = read_stereo(wav_path)
    mono = np.max(np.abs(audio), axis=1)
    idx = np.where(mono > threshold)[0]
    if len(idx) == 0:
        return 0.0
    first_active = int(idx[0])
    margin_samples = int(round(pre_margin_sec * sr))
    cut_sample = max(0, first_active - margin_samples)
    if cut_sample < int(0.08 * sr):
        return 0.0
    trimmed = audio[cut_sample:]
    write_stereo(wav_path, trimmed, sr)
    return round(cut_sample / sr, 4)


def prepend_count_in_to_audio_files(
    audio_paths: list[Path],
    analysis: MusicalAnalysis,
    sections: list[SongSection],
    count_in_bars: int = 2,
) -> tuple[MusicalAnalysis, list[SongSection], int]:
    """
    Insere pré-contagem real (1 ou 2 compassos) antes do Tempo 1 da música
    em todos os arquivos de stems/referência e desloca beats, downbeats e seções.
    Crava o Tempo 1 real (`first_db`) exatamente no Click 1 após a contagem (`1, 2, 3, 4`),
    mantendo eventuais viradas/pickups curtas sobre os últimos tempos da pré-contagem.
    """
    if count_in_bars <= 0:
        return analysis, sections, 0

    beats_per_bar = (
        3 if analysis.time_signature == "3/4" else (6 if analysis.time_signature == "6/8" else 4)
    )
    start_bpm = analysis.tempo_points[0].bpm if analysis.tempo_points else analysis.bpm_mean
    beat_dur = 60.0 / max(start_bpm, 40.0)
    bar_dur = beat_dur * beats_per_bar
    target_entry_sec = bar_dur * count_in_bars

    first_db = analysis.downbeats[0] if analysis.downbeats else 0.0
    if 0.0 <= first_db <= target_entry_sec:
        # Crava first_db exatamente no Click 1 logo após "1, 2, 3, 4" (padrão MultiTracks)
        prepend_sec = max(0.0, target_entry_sec - first_db)
        song_anchor_sec = target_entry_sec
        extra_bars = 0
    else:
        # Caso raro de prelúdio livre maior que a pré-contagem: alinha em múltiplo inteiro de compassos
        extra_bars = max(1, int(np.ceil((first_db - target_entry_sec - 0.05) / max(bar_dur, 0.5))))
        song_anchor_sec = target_entry_sec + extra_bars * bar_dur
        prepend_sec = max(0.0, song_anchor_sec - first_db)

    prepend_samples = int(round(prepend_sec * SAMPLE_RATE))
    silence = np.zeros((prepend_samples, 2), dtype=np.float32)

    final_total_samples = 0
    for p in audio_paths:
        if not p.exists():
            continue
        arr, sr = read_stereo(p)
        out = np.vstack([silence, arr]) if prepend_samples > 0 else arr
        write_stereo(p, out, sr)
        final_total_samples = max(final_total_samples, out.shape[0])

    # Constrói beats e downbeats contínuos da pré-contagem + eventuais compassos de prelúdio até song_anchor_sec
    pre_bars_total = count_in_bars + extra_bars
    ci_beats: list[float] = []
    ci_downbeats: list[float] = []
    ci_tempo_pts: list[TempoPoint] = []
    for bar_i in range(pre_bars_total):
        db_t = round(bar_i * bar_dur, 4)
        ci_downbeats.append(db_t)
        ci_tempo_pts.append(TempoPoint(time_sec=db_t, bar=bar_i + 1, bpm=round(start_bpm, 2)))
        for b in range(beats_per_bar):
            ci_beats.append(round(db_t + b * beat_dur, 4))

    # Filtra beats e downbeats da música a partir do Tempo 1 real cravado em song_anchor_sec,
    # evitando batidas órfãs de anacruse que criariam compassos quebrados após o "4".
    song_anchor_thresh = song_anchor_sec - min(0.08, beat_dur * 0.25)
    shifted_song_beats = [
        round(b + prepend_sec, 4)
        for b in analysis.beats
        if (b + prepend_sec) >= song_anchor_thresh
    ]
    shifted_song_downbeats = [
        round(d + prepend_sec, 4)
        for d in analysis.downbeats
        if (d + prepend_sec) >= song_anchor_thresh
    ]
    if not shifted_song_downbeats:
        shifted_song_downbeats = [round(song_anchor_sec, 4)]
    if not shifted_song_beats or abs(shifted_song_beats[0] - shifted_song_downbeats[0]) > 0.08:
        # Garante downbeat 1 presente na lista de beats
        shifted_song_beats = [shifted_song_downbeats[0]] + [
            bt for bt in shifted_song_beats if bt > shifted_song_downbeats[0] + 0.08
        ]

    # Preenchimento contínuo (bridge beats): se houver distância entre o último beat prévio e o primeiro da música
    bridge_beats: list[float] = []
    bridge_downbeats: list[float] = []
    last_ci_beat = ci_beats[-1] if ci_beats else 0.0
    first_song_beat = shifted_song_beats[0] if shifted_song_beats else song_anchor_sec

    gap = first_song_beat - last_ci_beat
    if gap > beat_dur * 1.35:
        curr = last_ci_beat + beat_dur
        while curr < first_song_beat - (beat_dur * 0.40):
            t_val = round(curr, 4)
            bridge_beats.append(t_val)
            if abs(t_val - song_anchor_sec) < beat_dur * 0.35:
                bridge_downbeats.append(t_val)
            curr += beat_dur

    shifted_beats = ci_beats + bridge_beats + shifted_song_beats
    shifted_downbeats = ci_downbeats + bridge_downbeats + shifted_song_downbeats
    shifted_tempo = ci_tempo_pts + [
        TempoPoint(
            time_sec=round(tp.time_sec + prepend_sec, 4),
            bar=tp.bar + pre_bars_total,
            bpm=tp.bpm,
        )
        for tp in analysis.tempo_points
        if (tp.time_sec + prepend_sec) >= song_anchor_thresh or tp.bar > 1
    ]

    db_arr = np.asarray(shifted_downbeats, dtype=np.float64)
    shifted_sections: list[SongSection] = []
    for idx, sec in enumerate(sections):
        new_start = round(sec.start_sec + prepend_sec, 4)
        if idx == 0:
            new_start = round(target_entry_sec, 4)
        else:
            new_start = max(round(target_entry_sec, 4), new_start)
        new_end = max(new_start + 0.5, round(sec.end_sec + prepend_sec, 4))
        s_bar = int(np.argmin(np.abs(db_arr - new_start))) + 1 if len(db_arr) else sec.start_bar + pre_bars_total
        e_bar = int(np.argmin(np.abs(db_arr - new_end))) + 1 if len(db_arr) else sec.end_bar + pre_bars_total
        shifted_sections.append(
            sec.model_copy(
                update={
                    "start_sec": new_start,
                    "end_sec": new_end,
                    "start_bar": s_bar,
                    "end_bar": max(s_bar + 1, e_bar),
                }
            )
        )

    for idx in range(len(shifted_sections) - 1):
        shifted_sections[idx].end_sec = shifted_sections[idx + 1].start_sec
        shifted_sections[idx].end_bar = max(shifted_sections[idx].start_bar + 1, shifted_sections[idx + 1].start_bar)

    actual_dur = round(final_total_samples / SAMPLE_RATE, 4) if final_total_samples > 0 else round(analysis.duration_sec + prepend_sec, 4)
    new_analysis = analysis.model_copy(
        update={
            "beats": shifted_beats,
            "downbeats": shifted_downbeats,
            "tempo_points": shifted_tempo,
            "count_in_sec": round(target_entry_sec, 4),
            "duration_sec": actual_dur,
        }
    )
    return new_analysis, shifted_sections, final_total_samples


def align_audio_to_grid(
    source_wav: Path,
    aligned_wav: Path,
    analysis: MusicalAnalysis,
    sections: list[SongSection],
    target_bpm: float | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[MusicalAnalysis, list[SongSection]]:
    """
    Se grid_mode == TEMPO_MAP: preserva o áudio original intacto (cópia/referência).
    Se grid_mode == GRID_FIXO: aplica time-stretch por compasso com Rubber Band (Pedalboard)
    para cravar todos os downbeats em um BPM constante ideal para loops ao vivo.
    """
    if analysis.grid_mode == GridMode.TEMPO_MAP or len(analysis.downbeats) < 3:
        if source_wav != aligned_wav:
            data, sr = read_stereo(source_wav)
            write_stereo(aligned_wav, data, sr)
        return analysis, sections

    if progress_cb:
        progress_cb("Alinhando áudio ao Grid Fixo com Rubber Band (time-stretch sem artefatos)...")

    locked_bpm = round(target_bpm or analysis.bpm_mean, 1)
    beats_per_bar = (
        3 if analysis.time_signature == "3/4" else (6 if analysis.time_signature == "6/8" else 4)
    )
    bar_duration_target = (60.0 * beats_per_bar) / locked_bpm

    audio, sr = read_stereo(source_wav)
    total_samples = audio.shape[0]
    downbeats = analysis.downbeats

    chunks: list[np.ndarray] = []
    old_to_new_time: list[tuple[float, float]] = [(0.0, 0.0)]

    first_db_sample = int(round(downbeats[0] * sr))
    if first_db_sample > 0:
        chunks.append(audio[:first_db_sample])
        cursor_new = first_db_sample / sr
    else:
        cursor_new = 0.0

    new_downbeats: list[float] = [round(cursor_new, 4)]

    for i in range(len(downbeats) - 1):
        t0 = downbeats[i]
        t1 = downbeats[i + 1]
        s0 = int(round(t0 * sr))
        s1 = int(round(t1 * sr))
        if s1 <= s0 or s0 >= total_samples:
            continue
        seg = audio[s0:min(s1, total_samples)]
        seg_dur = seg.shape[0] / sr
        factor = bar_duration_target / max(seg_dur, 0.1)
        factor = float(np.clip(factor, 0.80, 1.25))

        if abs(factor - 1.0) > 0.002:
            stretched = time_stretch(
                seg.T,
                samplerate=float(sr),
                stretch_factor=factor,
                high_quality=True,
                preserve_formants=False,
            ).T
        else:
            stretched = seg

        target_samples = int(round(bar_duration_target * sr))
        if stretched.shape[0] > target_samples:
            stretched = stretched[:target_samples]
        elif stretched.shape[0] < target_samples:
            pad = np.zeros((target_samples - stretched.shape[0], 2), dtype=np.float32)
            stretched = np.vstack([stretched, pad])

        chunks.append(stretched)
        cursor_new += target_samples / sr
        new_downbeats.append(round(cursor_new, 4))
        old_to_new_time.append((t1, cursor_new))

    last_db_sample = int(round(downbeats[-1] * sr))
    if last_db_sample < total_samples:
        tail = audio[last_db_sample:]
        chunks.append(tail)
        final_dur = cursor_new + (tail.shape[0] / sr)
    else:
        final_dur = cursor_new

    out_audio = np.vstack(chunks) if chunks else audio
    write_stereo(aligned_wav, out_audio, sr)

    new_beats: list[float] = []
    beat_dur = bar_duration_target / beats_per_bar
    for db in new_downbeats[:-1]:
        for b in range(beats_per_bar):
            new_beats.append(round(db + b * beat_dur, 4))

    def _remap_time(old_t: float) -> float:
        old_xs = [p[0] for p in old_to_new_time]
        new_ys = [p[1] for p in old_to_new_time]
        if old_t <= old_xs[-1]:
            return round(float(np.interp(old_t, old_xs, new_ys)), 4)
        return round(float(new_ys[-1] + (old_t - old_xs[-1])), 4)

    new_sections: list[SongSection] = []
    for sec in sections:
        new_sections.append(
            sec.model_copy(
                update={
                    "start_sec": _remap_time(sec.start_sec),
                    "end_sec": min(round(final_dur, 4), _remap_time(sec.end_sec)),
                }
            )
        )

    new_analysis = analysis.model_copy(
        update={
            "bpm_mean": locked_bpm,
            "bpm_min": locked_bpm,
            "bpm_max": locked_bpm,
            "has_tempo_variation": False,
            "beats": new_beats,
            "downbeats": new_downbeats,
            "tempo_points": [TempoPoint(time_sec=0.0, bar=1, bpm=locked_bpm)],
            "duration_sec": round(final_dur, 4),
        }
    )
    return new_analysis, new_sections

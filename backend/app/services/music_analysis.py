"""Análise musical com IA: BPM (fixo/variável), downbeats, compasso e mapa estrutural PT-BR."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Literal

import librosa
import numpy as np
import soundfile as sf

from app.models.project import (
    SECTION_COLORS,
    GridMode,
    MusicalAnalysis,
    ProcessingProfile,
    SectionType,
    SongSection,
    TempoPoint,
)
from app.services.audio_io import free_memory

logger = logging.getLogger("worshipvs.music_analysis")

_LABEL_TO_SECTION: dict[str, SectionType] = {
    "start": SectionType.INTRO,
    "intro": SectionType.INTRO,
    "verse": SectionType.VERSO,
    "pre-chorus": SectionType.PRE_REFRAO,
    "prechorus": SectionType.PRE_REFRAO,
    "chorus": SectionType.REFRAO,
    "bridge": SectionType.PONTE,
    "solo": SectionType.SOLO,
    "inst": SectionType.MINISTRANDO,
    "instrumental": SectionType.MINISTRANDO,
    "break": SectionType.MINISTRANDO,
    "outro": SectionType.FINAL,
    "end": SectionType.FINAL,
}


def _infer_time_signature(
    beats: np.ndarray,
    downbeats: np.ndarray,
    bpm_mean: float,
) -> Literal["4/4", "3/4", "6/8"]:
    """Infere fórmula de compasso (4/4, 3/4 ou 6/8) a partir da razão beats/downbeat."""
    if len(downbeats) < 3 or len(beats) < 6:
        return "4/4"

    counts: list[int] = []
    for i in range(len(downbeats) - 1):
        t0 = downbeats[i] - 0.03
        t1 = downbeats[i + 1] - 0.03
        n = int(np.sum((beats >= t0) & (beats < t1)))
        if 2 <= n <= 8:
            counts.append(n)

    if not counts:
        return "4/4"

    median_beats = int(round(float(np.median(counts))))
    if median_beats == 6:
        return "6/8"
    if median_beats == 3:
        # Em músicas de louvor 6/8 lentas/médias (~45-70 BPM de semínima pontuada),
        # beat trackers muitas vezes marcam 3 colcheias rápidas por pulso
        return "6/8" if bpm_mean >= 135 else "3/4"
    return "4/4"


def _compute_tempo_curve(
    downbeats: np.ndarray,
    beats_per_bar: int,
    duration_sec: float,
) -> tuple[list[TempoPoint], float, float, float, bool]:
    """Calcula curva de BPM por compasso com trava anti-salto de oitava."""
    if len(downbeats) < 2:
        return (
            [TempoPoint(time_sec=0.0, bar=1, bpm=120.0)],
            120.0,
            120.0,
            120.0,
            False,
        )

    bar_durations = np.diff(downbeats)
    raw_bpms = (60.0 * beats_per_bar) / np.clip(bar_durations, 0.35, 8.0)

    # Trava global de faixa musical (evita múltiplos extremos como 320+ ou 444 BPM)
    anchor = float(np.median(raw_bpms))
    while anchor > 185.0:
        anchor /= 2.0
    while anchor < 52.0:
        anchor *= 2.0

    # Trava anti-salto de oitava por compasso (ex: 80 -> 160 BPM em 1 compasso)
    norm_bpms = np.empty_like(raw_bpms)
    for i, b in enumerate(raw_bpms):
        val = float(b)
        while val > anchor * 1.65:
            val /= 2.0
        while val < anchor * 0.60:
            val *= 2.0
        norm_bpms[i] = val

    # Suavização mediana móvel de 3 compassos para evitar jitter de tracking
    smoothed_bpms: list[float] = []
    for i in range(len(norm_bpms)):
        window = norm_bpms[max(0, i - 1) : min(len(norm_bpms), i + 2)]
        smoothed_bpms.append(round(float(np.median(window)), 2))

    tempo_points: list[TempoPoint] = []
    for idx, bpm in enumerate(smoothed_bpms):
        tempo_points.append(
            TempoPoint(
                time_sec=round(float(downbeats[idx]), 4),
                bar=idx + 1,
                bpm=bpm,
            )
        )

    bpm_mean = round(float(np.median(smoothed_bpms)), 2)
    bpm_min = round(float(np.percentile(smoothed_bpms, 10)), 2)
    bpm_max = round(float(np.percentile(smoothed_bpms, 90)), 2)
    has_variation = (bpm_max - bpm_min) >= 2.2 or float(np.std(smoothed_bpms)) >= 1.1

    return tempo_points, bpm_mean, bpm_min, bpm_max, has_variation


def _rebuild_clean_beats(
    downbeats: np.ndarray,
    beats_per_bar: int,
    bpm_mean: float,
    duration_sec: float,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Remove downbeats duplicados (meio-compasso) e reconstrói beats regulares
    entre downbeats reais para garantir Click sem acelerações bruscas.
    """
    if len(downbeats) < 2:
        return downbeats, downbeats

    expected_bar_dur = (60.0 * beats_per_bar) / max(bpm_mean, 40.0)
    clean_dbs: list[float] = [float(downbeats[0])]
    for db in downbeats[1:]:
        dt = float(db) - clean_dbs[-1]
        # Ignora downbeat espúrio na metade do compasso (< 65% da duração esperada)
        if dt >= expected_bar_dur * 0.65:
            clean_dbs.append(float(db))

    dbs_arr = np.asarray(clean_dbs, dtype=np.float64)
    clean_beats: list[float] = []
    for i in range(len(dbs_arr) - 1):
        t0, t1 = float(dbs_arr[i]), float(dbs_arr[i + 1])
        bar_dt = t1 - t0
        # Se houve pulo de 2 compassos sem downbeat, subdivide proporcionalmente
        n_bars = max(1, int(round(bar_dt / expected_bar_dur)))
        total_b = n_bars * beats_per_bar
        for k in range(total_b):
            clean_beats.append(t0 + (bar_dt * k) / total_b)

    # Preenche cauda após último downbeat até o fim da música
    last_t = float(dbs_arr[-1])
    beat_step = expected_bar_dur / beats_per_bar
    t_cur = last_t
    while t_cur < duration_sec - 0.1:
        clean_beats.append(t_cur)
        t_cur += beat_step

    return np.asarray(clean_beats, dtype=np.float64), dbs_arr


def _find_bulldog_onnx() -> Path | None:
    """Localiza o modelo beat_this_final0.onnx do Bulldog Detect BPM ou cache local."""
    import os
    from app.config import MODELS_DIR, RESOURCES_DIR

    candidates = [
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Programs"
        / "Bulldog Detect BPM"
        / "beat_this_final0.onnx",
        RESOURCES_DIR / "models" / "beat_this_final0.onnx",
        MODELS_DIR / "beat_this_final0.onnx",
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


def _detect_beats_with_bulldog_onnx(wav_path: Path) -> tuple[np.ndarray, np.ndarray] | None:
    """Executa inferência Beat This! via ONNX Runtime usando o beat_this_final0.onnx."""
    onnx_path = _find_bulldog_onnx()
    if onnx_path is None:
        return None
    try:
        import onnxruntime as ort
        import soxr
        import torch
        import torchaudio
        from beat_this.inference import aggregate_prediction, split_piece
        from beat_this.model.postprocessor import Postprocessor

        logger.info("Executando Beat This! ONNX (Bulldog Detect BPM): %s", onnx_path)
        audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
        mono = np.mean(audio, axis=1)
        if sr != 22050:
            mono = soxr.resample(mono, in_rate=sr, out_rate=22050)

        spec_tf = torchaudio.transforms.Spectrogram(
            n_fft=1024,
            hop_length=441,
            normalized="frame_length",
            power=1.0,
        )
        mag = spec_tf(torch.from_numpy(mono.astype(np.float32))).T  # (T, 513)

        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = 4
        sess = ort.InferenceSession(
            str(onnx_path), sess_options=sess_opts, providers=["CPUExecutionProvider"]
        )

        chunk_size = 1500
        border_size = 6
        chunks, starts = split_piece(mag, chunk_size=chunk_size, border_size=border_size)
        pred_chunks = []
        for ch in chunks:
            b_out, db_out = sess.run(None, {"mag": ch.unsqueeze(0).numpy().astype(np.float32)})
            pred_chunks.append(
                {
                    "beat": torch.from_numpy(b_out[0]),
                    "downbeat": torch.from_numpy(db_out[0]),
                }
            )

        b_logits, db_logits = aggregate_prediction(
            pred_chunks,
            starts,
            mag.shape[0],
            chunk_size,
            border_size,
            overlap_mode="keep_first",
            device=torch.device("cpu"),
        )
        pp = Postprocessor(type="minimal", fps=50)
        beats, downbeats = pp(b_logits, db_logits)

        del sess, mag, mono, audio
        free_memory()
        return np.asarray(beats, dtype=np.float64), np.asarray(downbeats, dtype=np.float64)
    except Exception as exc:
        logger.warning("Beat This! ONNX falhou (%s); tentando PyTorch/fallback.", exc)
        return None


def _detect_beats_with_beat_this(wav_path: Path) -> tuple[np.ndarray, np.ndarray] | None:
    """Usa CPJKU/beat_this (priorizando ONNX do Bulldog Detect BPM) para alta precisão em CPU."""
    onnx_res = _detect_beats_with_bulldog_onnx(wav_path)
    if onnx_res is not None:
        return onnx_res
    try:
        from beat_this.inference import File2Beats

        logger.info("Executando Beat This! PyTorch em %s", wav_path.name)
        file2beats = File2Beats(checkpoint_path="final0", device="cpu", dbn=False)
        beats, downbeats = file2beats(str(wav_path))
        del file2beats
        free_memory()
        return np.asarray(beats, dtype=np.float64), np.asarray(downbeats, dtype=np.float64)
    except Exception as exc:
        logger.warning("Beat This! indisponível ou falhou (%s); usando fallback.", exc)
        return None


def _analyze_structure_with_allin1(
    wav_path: Path,
    stems_dir: Path | None = None,
) -> tuple[list[dict], np.ndarray | None, np.ndarray | None, float | None]:
    """Executa allin1_infer em subprocesso isolado (reaproveitando stems se disponíveis)."""
    import json
    import subprocess
    import sys
    from app.config import BACKEND_DIR, IS_FROZEN

    out_json = wav_path.parent / "allin1_result.json"
    if out_json.exists():
        out_json.unlink()

    worker_args = [
        "--input",
        str(wav_path),
        "--output-json",
        str(out_json),
    ]
    if stems_dir and stems_dir.exists():
        worker_args.extend(["--stems-dir", str(stems_dir)])

    if IS_FROZEN:
        cmd = [sys.executable, "--analysis-worker", *worker_args]
    else:
        cmd = [sys.executable, "-m", "app.services.analysis_worker", *worker_args]

    try:
        logger.info("Executando allin1 em subprocesso isolado: %s", wav_path.name)
        proc = subprocess.run(
            cmd,
            cwd=str(BACKEND_DIR),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 or not out_json.exists():
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "exit nonzero")

        data = json.loads(out_json.read_text(encoding="utf-8"))
        segments = data.get("segments", []) or []
        beats = (
            np.asarray(data["beats"], dtype=np.float64)
            if data.get("beats") is not None
            else None
        )
        downbeats = (
            np.asarray(data["downbeats"], dtype=np.float64)
            if data.get("downbeats") is not None
            else None
        )
        bpm = float(data["bpm"]) if data.get("bpm") else None
        return segments, beats, downbeats, bpm
    except Exception as exc:
        logger.warning("allin1 indisponível ou falhou (%s); usando fallback estrutural.", exc)
        return [], None, None, None


def _fallback_librosa_beats(wav_path: Path) -> tuple[np.ndarray, np.ndarray, float]:
    """Fallback determinístico com librosa quando modelos neurais não estão instalados."""
    y, sr = librosa.load(str(wav_path), sr=22050, mono=True)
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr, units="frames")
    beats = librosa.frames_to_time(beat_frames, sr=sr)
    bpm = float(np.atleast_1d(tempo)[0]) if len(np.atleast_1d(tempo)) else 120.0
    if len(beats) == 0:
        duration = float(librosa.get_duration(y=y, sr=sr))
        step = 60.0 / max(bpm, 60.0)
        beats = np.arange(0.0, duration, step)
    downbeats = beats[::4]
    return beats.astype(np.float64), downbeats.astype(np.float64), bpm


def _fallback_segments(
    downbeats: np.ndarray,
    duration_sec: float,
) -> list[dict]:
    """Gera segmentação musical básica alinhada a múltiplos de 8 compassos."""
    if len(downbeats) < 8:
        return [{"start": 0.0, "end": duration_sec, "label": "intro"}]

    template = ["intro", "verse", "pre-chorus", "chorus", "verse", "chorus", "bridge", "chorus", "outro"]
    bars_per_chunk = max(4, len(downbeats) // len(template))
    segments: list[dict] = []
    idx = 0
    for label in template:
        if idx >= len(downbeats):
            break
        start_t = float(downbeats[idx])
        next_idx = min(len(downbeats) - 1, idx + bars_per_chunk)
        end_t = float(downbeats[next_idx]) if next_idx > idx else duration_sec
        if label == "outro" or next_idx >= len(downbeats) - 1:
            end_t = duration_sec
        segments.append({"start": start_t, "end": end_t, "label": label})
        idx = next_idx
        if end_t >= duration_sec:
            break
    return segments


def _snap_to_downbeat(t: float, downbeats: np.ndarray) -> tuple[float, int]:
    """Alinha um instante ao downbeat mais próximo e retorna (tempo, número_do_compasso)."""
    if len(downbeats) == 0:
        return round(t, 4), 1
    idx = int(np.argmin(np.abs(downbeats - t)))
    return round(float(downbeats[idx]), 4), idx + 1


def _build_sections_ptbr(
    raw_segments: list[dict],
    downbeats: np.ndarray,
    duration_sec: float,
) -> list[SongSection]:
    """Converte segmentos detectados em seções PT-BR com texto de Voz Guia."""
    sections: list[SongSection] = []
    type_counts: dict[SectionType, int] = {}

    for i, seg in enumerate(raw_segments):
        raw_label = seg.get("label", "verse").lower().strip()
        sec_type = _LABEL_TO_SECTION.get(raw_label, SectionType.MINISTRANDO)
        if raw_label in ("start", "end") and seg["end"] - seg["start"] < 1.5:
            continue

        start_sec, start_bar = _snap_to_downbeat(float(seg["start"]), downbeats)
        if i == 0 and start_sec < 1.0:
            start_sec = 0.0
            start_bar = 1

        if i == len(raw_segments) - 1:
            end_sec = round(duration_sec, 4)
            end_bar = max(start_bar + 1, len(downbeats) + 1)
        else:
            end_sec, end_bar = _snap_to_downbeat(float(seg["end"]), downbeats)

        if end_sec <= start_sec + 0.5:
            continue

        type_counts[sec_type] = type_counts.get(sec_type, 0) + 1
        count = type_counts[sec_type]
        display_name = (
            sec_type.value
            if sec_type in (SectionType.INTRO, SectionType.FINAL, SectionType.SOLO, SectionType.MINISTRANDO)
            and count == 1
            else (f"{sec_type.value} {count}" if count > 1 else sec_type.value)
        )

        cue_base = (
            "Introdução"
            if sec_type == SectionType.INTRO and count == 1
            else (f"Introdução {count}" if sec_type == SectionType.INTRO else display_name)
        )
        cue_text = "Introdução" if (i == 0 and sec_type == SectionType.INTRO) else cue_base
        loop_cue_text = f"Repetindo {cue_base}"

        sections.append(
            SongSection(
                id=f"sec_{len(sections) + 1}",
                name=display_name,
                type=sec_type,
                start_sec=start_sec,
                end_sec=end_sec,
                start_bar=start_bar,
                end_bar=end_bar,
                color_hex=SECTION_COLORS[sec_type],
                cue_text=cue_text,
                loop_cue_text=loop_cue_text,
            )
        )

    # Garante continuidade sem buracos entre seções adjacentes
    for i in range(len(sections) - 1):
        sections[i].end_sec = sections[i + 1].start_sec
        sections[i].end_bar = max(sections[i].start_bar + 1, sections[i + 1].start_bar)

    if not sections:
        sections.append(
            SongSection(
                id="sec_1",
                name="Música Completa",
                type=SectionType.INTRO,
                start_sec=0.0,
                end_sec=round(duration_sec, 4),
                start_bar=1,
                end_bar=max(2, len(downbeats)),
                color_hex=SECTION_COLORS[SectionType.INTRO],
                cue_text="Introdução, 1, 2, 3, 4",
                loop_cue_text="Repetindo seção",
            )
        )

    return sections


def detect_musical_key(wav_path: Path) -> str:
    """Estima a tonalidade musical (ex: G, Em, C#m) via perfis de Krumhansl-Schmuckler."""
    try:
        y, sr = librosa.load(str(wav_path), sr=22050, mono=True, duration=120.0)
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
        profile = np.mean(chroma, axis=1)
        if np.sum(profile) <= 1e-6:
            return "C"

        major_template = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
        minor_template = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
        names = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

        best_score = -1e9
        best_key = "C"
        for i in range(12):
            maj_corr = float(np.corrcoef(profile, np.roll(major_template, i))[0, 1])
            min_corr = float(np.corrcoef(profile, np.roll(minor_template, i))[0, 1])
            if maj_corr > best_score:
                best_score = maj_corr
                best_key = names[i]
            if min_corr > best_score:
                best_score = min_corr
                best_key = f"{names[i]}m"
        return best_key
    except Exception as exc:
        logger.warning("Falha ao detectar tonalidade (%s); usando C.", exc)
        return "C"


def _segment_with_spectral_novelty(
    wav_path: Path,
    downbeats: np.ndarray,
    duration_sec: float,
) -> list[dict]:
    """
    Segmentação estrutural leve por novidade espectral e energia de RMS
    alinhada aos downbeats (evita rodar Demucs duas vezes no Perfil Rápido).
    """
    if len(downbeats) < 8:
        return _fallback_segments(downbeats, duration_sec)
    try:
        y, sr = librosa.load(str(wav_path), sr=22050, mono=True)
        hop = 512
        chroma = librosa.feature.chroma_stft(y=y, sr=sr, hop_length=hop)
        rms = librosa.feature.rms(y=y, hop_length=hop)[0]
        novelty = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)

        # Energia média por compasso (entre downbeats)
        bar_energies: list[float] = []
        bar_novelties: list[float] = []
        for i in range(len(downbeats) - 1):
            f0 = int(librosa.time_to_frames(downbeats[i], sr=sr, hop_length=hop))
            f1 = int(librosa.time_to_frames(downbeats[i + 1], sr=sr, hop_length=hop))
            f1 = max(f0 + 1, min(len(rms), f1))
            bar_energies.append(float(np.mean(rms[f0:f1])))
            # Pico de contraste harmônico no início do compasso
            c_diff = float(np.linalg.norm(np.mean(chroma[:, f0:f1], axis=1)))
            bar_novelties.append(float(np.mean(novelty[f0:f1])) * (0.5 + c_diff))

        energies = np.asarray(bar_energies, dtype=np.float32)
        novs = np.asarray(bar_novelties, dtype=np.float32)
        median_e = float(np.median(energies)) if len(energies) else 0.1

        # Escolhe fronteiras de seção a cada >= 8 compassos onde há mudança de energia/novidade
        boundaries = [0]
        last_b = 0
        for b in range(4, len(downbeats) - 4):
            if b - last_b < 8:
                continue
            prev_e = float(np.mean(energies[max(0, b - 4) : b]))
            next_e = float(np.mean(energies[b : min(len(energies), b + 4)]))
            rel_change = abs(next_e - prev_e) / max(median_e, 1e-4)
            if rel_change > 0.24 or novs[b] > float(np.percentile(novs, 82)):
                boundaries.append(b)
                last_b = b
        if len(downbeats) - boundaries[-1] < 4 and len(boundaries) > 1:
            boundaries[-1] = len(downbeats)

        segments: list[dict] = []
        for idx, b_start in enumerate(boundaries):
            b_end = boundaries[idx + 1] if idx + 1 < len(boundaries) else len(downbeats)
            t_start = 0.0 if idx == 0 else float(downbeats[b_start])
            t_end = duration_sec if idx == len(boundaries) - 1 else float(downbeats[min(len(downbeats) - 1, b_end)])
            seg_e = float(np.mean(energies[b_start:max(b_start + 1, min(len(energies), b_end))]))

            if idx == 0:
                label = "intro"
            elif idx == len(boundaries) - 1:
                label = "outro"
            elif seg_e >= median_e * 1.15:
                label = "chorus"
            elif idx >= len(boundaries) - 3 and seg_e < median_e * 0.9:
                label = "bridge"
            else:
                label = "verse"
            segments.append({"start": t_start, "end": t_end, "label": label})

        return segments if len(segments) >= 2 else _fallback_segments(downbeats, duration_sec)
    except Exception as exc:
        logger.warning("Segmentação espectral leve falhou (%s); usando fallback.", exc)
        return _fallback_segments(downbeats, duration_sec)


def analyze_song_beats_and_key(
    wav_path: Path,
    grid_mode: GridMode = GridMode.TEMPO_MAP,
    progress_cb: Callable[[str], None] | None = None,
) -> MusicalAnalysis:
    """Detecta BPM (com trava anti-oitava), compasso, downbeats regulares e tonalidade."""
    duration_sec = float(sf.info(str(wav_path)).duration)
    if progress_cb:
        progress_cb("Detectando BPM, downbeats e tonalidade (Beat This! ONNX)...")

    bt_result = _detect_beats_with_beat_this(wav_path)
    musical_key = detect_musical_key(wav_path)

    if bt_result is not None and len(bt_result[1]) >= 4:
        beats, downbeats = bt_result
        engine = "beat_this"
    else:
        beats, downbeats, _ = _fallback_librosa_beats(wav_path)
        engine = "librosa_fallback"

    time_sig = _infer_time_signature(beats, downbeats, bpm_mean=120.0)
    beats_per_bar = 6 if time_sig == "6/8" else (3 if time_sig == "3/4" else 4)
    tempo_points, bpm_mean, bpm_min, bpm_max, has_variation = _compute_tempo_curve(
        downbeats, beats_per_bar, duration_sec
    )
    time_sig = _infer_time_signature(beats, downbeats, bpm_mean=bpm_mean)
    beats_per_bar = 6 if time_sig == "6/8" else (3 if time_sig == "3/4" else 4)

    # Limpa eventuais saltos de oitava/meio-compasso no array de beats
    clean_beats, clean_dbs = _rebuild_clean_beats(downbeats, beats_per_bar, bpm_mean, duration_sec)
    tempo_points, bpm_mean, bpm_min, bpm_max, has_variation = _compute_tempo_curve(
        clean_dbs, beats_per_bar, duration_sec
    )

    return MusicalAnalysis(
        bpm_mean=bpm_mean,
        bpm_min=bpm_min,
        bpm_max=bpm_max,
        has_tempo_variation=has_variation,
        time_signature=time_sig,
        beats=[round(float(b), 4) for b in clean_beats.tolist()],
        downbeats=[round(float(d), 4) for d in clean_dbs.tolist()],
        tempo_points=tempo_points,
        duration_sec=round(duration_sec, 4),
        grid_mode=grid_mode,
        musical_key=musical_key,
        analysis_engine=engine,
    )


def analyze_song_structure(
    wav_path: Path,
    analysis: MusicalAnalysis,
    profile: ProcessingProfile = ProcessingProfile.CPU_OTIMIZADO,
    stems_dir: Path | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[MusicalAnalysis, list[SongSection]]:
    """Detecta seções estruturais usando allin1_infer (reaproveitando stems) ou novidade espectral."""
    duration_sec = analysis.duration_sec or float(sf.info(str(wav_path)).duration)
    downbeats = np.asarray(analysis.downbeats, dtype=np.float64)
    raw_segments: list[dict] = []
    struct_tag = "struct_fallback"

    if profile in (ProcessingProfile.MAXIMA_FIDELIDADE, ProcessingProfile.CPU_OTIMIZADO):
        if progress_cb:
            progress_cb("Mapeando seções da música (allin1_infer com stems separados)...")
        raw_segments, _, _, _ = _analyze_structure_with_allin1(wav_path, stems_dir=stems_dir)
        if raw_segments:
            struct_tag = "allin1_struct"

    if not raw_segments:
        raw_segments = _segment_with_spectral_novelty(wav_path, downbeats, duration_sec)
        struct_tag = "spectral_struct"

    sections = _build_sections_ptbr(raw_segments, downbeats, duration_sec)

    # Refinamento bidirecional de Introdução vs Verso usando o stem da Voz Principal:
    # 1) Verso/Pré-Refrão inicial (< 45s) sem canto sustentado -> converte para Intro.
    # 2) Intro/Ministrando com canto sustentado (> 8s) -> converte para Verso.
    # 3) Funde Intros consecutivas no início e renumera todas as seções em ordem cronológica.
    if stems_dir and stems_dir.exists():
        lead_stem = stems_dir / "voz_principal.wav"
        if lead_stem.exists():
            try:
                vox_data, v_sr = sf.read(str(lead_stem), dtype="float32", always_2d=True)
                vox_mono = np.mean(vox_data, axis=1)
                win_len = max(1, int(round(0.25 * v_sr)))
                for sec in sections:
                    s0 = max(0, int(round(sec.start_sec * v_sr)))
                    s1 = min(len(vox_mono), int(round(sec.end_sec * v_sr)))
                    if s1 <= s0:
                        continue
                    sec_slice = vox_mono[s0:s1]
                    rms_global = float(np.sqrt(np.mean(sec_slice ** 2)))
                    n_wins = max(1, len(sec_slice) // win_len)
                    trimmed_len = n_wins * win_len
                    win_rms = np.sqrt(np.mean(sec_slice[:trimmed_len].reshape(n_wins, win_len) ** 2, axis=1))
                    active_ratio = float(np.mean(win_rms > 0.025))

                    if sec.type in (SectionType.VERSO, SectionType.PRE_REFRAO) and sec.start_sec < 45.0 and active_ratio < 0.30:
                        logger.info(
                            "Seção inicial '%s' (%.1fs-%.1fs) é instrumental (vocal ativo=%.0f%%, RMS=%.3f). Mantendo como Intro.",
                            sec.name, sec.start_sec, sec.end_sec, active_ratio * 100, rms_global,
                        )
                        sec.type = SectionType.INTRO
                        sec.color_hex = SECTION_COLORS[SectionType.INTRO]
                        sec.cue_text = "Introdução"
                        sec.loop_cue_text = "Repetindo Introdução"
                    elif sec.type in (SectionType.INTRO, SectionType.MINISTRANDO) and sec.start_sec > 8.0 and (active_ratio >= 0.35 and rms_global > 0.035):
                        logger.info(
                            "Seção '%s' (%s) possui canto sustentado (vocal ativo=%.0f%%, RMS=%.3f). Convertendo para Verso.",
                            sec.name, sec.type.value, active_ratio * 100, rms_global,
                        )
                        sec.type = SectionType.VERSO
                        sec.color_hex = SECTION_COLORS[SectionType.VERSO]
                        sec.cue_text = "Verso"
                        sec.loop_cue_text = "Repetindo Verso"

                # Funde Intros consecutivas na abertura para evitar anúncios quebrados
                merged: list[SongSection] = []
                for sec in sections:
                    if merged and merged[-1].type == SectionType.INTRO and sec.type == SectionType.INTRO:
                        merged[-1].end_sec = sec.end_sec
                        merged[-1].end_bar = max(merged[-1].end_bar, sec.end_bar)
                    else:
                        merged.append(sec)
                sections = merged

                # Renumera IDs, nomes e textos de cue sequenciais após possíveis conversões/fusões
                type_counts: dict[SectionType, int] = {}
                for idx_s, sec in enumerate(sections):
                    sec.id = f"sec_{idx_s + 1}"
                    type_counts[sec.type] = type_counts.get(sec.type, 0) + 1
                    cnt = type_counts[sec.type]
                    sec.name = sec.type.value if cnt == 1 else f"{sec.type.value} {cnt}"
                    cue_lbl = (
                        "Introdução"
                        if sec.type == SectionType.INTRO and cnt == 1
                        else (f"Introdução {cnt}" if sec.type == SectionType.INTRO else sec.name)
                    )
                    sec.cue_text = cue_lbl
                    sec.loop_cue_text = f"Repetindo {cue_lbl}"
            except Exception as exc:
                logger.warning("Falha ao analisar atividade vocal nas seções: %s", exc)

    updated_analysis = analysis.model_copy(
        update={"analysis_engine": f"{analysis.analysis_engine}+{struct_tag}"}
    )
    return updated_analysis, sections


def realign_grid_from_beat1(
    analysis: MusicalAnalysis,
    sections: list[SongSection],
    beat1_sec: float,
) -> tuple[MusicalAnalysis, list[SongSection]]:
    """Realinha a grade de beats, downbeats e seções tendo `beat1_sec` como Tempo 1 de referência."""
    beats_per_bar = (
        3 if analysis.time_signature == "3/4" else (6 if analysis.time_signature == "6/8" else 4)
    )
    beat_dur = 60.0 / max(analysis.bpm_mean, 40.0)
    bar_dur = beat_dur * beats_per_bar
    anchor = max(0.0, beat1_sec)

    # Caminha para trás e para frente a partir do novo Tempo 1
    while anchor - bar_dur >= 0.0:
        anchor -= bar_dur

    new_dbs: list[float] = []
    t = anchor
    while t < analysis.duration_sec - 0.1:
        new_dbs.append(round(t, 4))
        t += bar_dur

    new_beats: list[float] = []
    for db in new_dbs:
        for b in range(beats_per_bar):
            bt = round(db + b * beat_dur, 4)
            if bt < analysis.duration_sec:
                new_beats.append(bt)

    dbs_arr = np.asarray(new_dbs, dtype=np.float64)
    new_sections: list[SongSection] = []
    for i, sec in enumerate(sections):
        s_sec, s_bar = _snap_to_downbeat(sec.start_sec, dbs_arr)
        if i == len(sections) - 1:
            e_sec = analysis.duration_sec
            e_bar = max(s_bar + 1, len(dbs_arr) + 1)
        else:
            e_sec, e_bar = _snap_to_downbeat(sec.end_sec, dbs_arr)
        new_sections.append(
            sec.model_copy(
                update={
                    "start_sec": s_sec,
                    "end_sec": max(s_sec + 0.5, e_sec),
                    "start_bar": s_bar,
                    "end_bar": max(s_bar + 1, e_bar),
                }
            )
        )

    new_analysis = analysis.model_copy(
        update={
            "beats": new_beats,
            "downbeats": new_dbs,
            "tempo_points": [TempoPoint(time_sec=0.0, bar=1, bpm=analysis.bpm_mean)],
        }
    )
    return new_analysis, new_sections


def analyze_song(
    wav_path: Path,
    grid_mode: GridMode = GridMode.TEMPO_MAP,
    profile: ProcessingProfile = ProcessingProfile.MAXIMA_FIDELIDADE,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[MusicalAnalysis, list[SongSection]]:
    """Wrapper completo de análise (usado quando chamado isoladamente sem stems prévios)."""
    analysis = analyze_song_beats_and_key(wav_path, grid_mode=grid_mode, progress_cb=progress_cb)
    return analyze_song_structure(wav_path, analysis, profile=profile, progress_cb=progress_cb)

"""Detector offline de Cifras/Acordes usando stems harmônicos + baixo e transposição tonal."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

from app.models.project import ChordEvent, StemId, VSProject

logger = logging.getLogger("worshipvs.chord_detector")

_NOTE_NAMES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_NOTE_NAMES_FLAT = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

_NOTE_TO_PC = {
    "C": 0, "B#": 0,
    "C#": 1, "DB": 1,
    "D": 2,
    "D#": 3, "EB": 3,
    "E": 4, "FB": 4,
    "F": 5, "E#": 5,
    "F#": 6, "GB": 6,
    "G": 7,
    "G#": 8, "AB": 8,
    "A": 9,
    "A#": 10, "BB": 10,
    "B": 11, "CB": 11,
}

# Templates harmônicos normalizados (C=0)
_TEMPLATES: dict[str, np.ndarray] = {}
for root in range(12):
    name_r = _NOTE_NAMES_FLAT[root]
    v_maj = np.zeros(12, dtype=np.float32)
    v_maj[[root, (root + 4) % 12, (root + 7) % 12]] = [1.0, 0.85, 0.90]
    _TEMPLATES[name_r] = v_maj / np.linalg.norm(v_maj)

    v_min = np.zeros(12, dtype=np.float32)
    v_min[[root, (root + 3) % 12, (root + 7) % 12]] = [1.0, 0.85, 0.90]
    _TEMPLATES[f"{name_r}m"] = v_min / np.linalg.norm(v_min)

    v_sus4 = np.zeros(12, dtype=np.float32)
    v_sus4[[root, (root + 5) % 12, (root + 7) % 12]] = [1.0, 0.78, 0.90]
    _TEMPLATES[f"{name_r}sus4"] = v_sus4 / np.linalg.norm(v_sus4)


def transpose_note_name(note: str, semitones: int) -> str:
    pc = _NOTE_TO_PC.get(note.strip().upper())
    if pc is None:
        return note
    return _NOTE_NAMES_FLAT[(pc + semitones) % 12]


def transpose_key_symbol(key: str, semitones: int) -> str:
    if not key or semitones == 0:
        return key
    raw = key.strip()
    is_minor = raw.lower().endswith("m")
    base = raw[:-1] if is_minor else raw
    new_base = transpose_note_name(base, semitones)
    return f"{new_base}m" if is_minor else new_base


def transpose_chord_symbol(chord: str, semitones: int) -> str:
    if not chord or semitones == 0:
        return chord
    parts = chord.split("/")
    m = re.match(r"^([A-Ga-g][#b]?)(.*)$", parts[0].strip())
    if not m:
        return chord
    root = transpose_note_name(m.group(1), semitones)
    suffix = m.group(2)
    if len(parts) > 1 and parts[1].strip():
        bass = transpose_note_name(parts[1].strip(), semitones)
        return f"{root}{suffix}/{bass}"
    return f"{root}{suffix}"


def _load_mono_sum(paths: list[Path], target_sr: int = 22050) -> np.ndarray | None:
    acc: np.ndarray | None = None
    for p in paths:
        if not p.exists():
            continue
        data, sr = sf.read(str(p), dtype="float32", always_2d=True)
        mono = np.mean(data, axis=1)
        if sr != target_sr:
            mono = librosa.resample(mono, orig_sr=sr, target_sr=target_sr).astype(np.float32)
        if acc is None:
            acc = mono
        else:
            m = min(len(acc), len(mono))
            acc[:m] += mono[:m]
    return acc


def detect_project_chords(project: VSProject, project_dir: Path) -> list[ChordEvent]:
    """
    Detecta progressão de cifras alinhada aos compassos/tempos usando os stems harmônicos
    (baixo + teclados + violão + guitarras) sem bateria e sem voz.
    """
    sr = 22050
    harmonic_paths = [
        project_dir / "stems" / f"{StemId.BAIXO.value}.wav",
        project_dir / "stems" / f"{StemId.TECLADOS_PADS.value}.wav",
        project_dir / "stems" / f"{StemId.VIOLAO.value}.wav",
        project_dir / "stems" / f"{StemId.GUITARRAS.value}.wav",
    ]
    y_harm = _load_mono_sum(harmonic_paths, sr)
    if y_harm is None:
        fallback = project_dir / "work" / "aligned.wav"
        if fallback.exists():
            y_harm = _load_mono_sum([fallback], sr)
    if y_harm is None or len(y_harm) < sr:
        return []

    y_bass = _load_mono_sum([project_dir / "stems" / f"{StemId.BAIXO.value}.wav"], sr)

    hop = 512
    chroma = librosa.feature.chroma_cqt(y=y_harm, sr=sr, hop_length=hop)
    chroma_bass = (
        librosa.feature.chroma_cqt(y=y_bass, sr=sr, hop_length=hop, fmin=librosa.note_to_hz("C1"), n_chroma=12)
        if y_bass is not None
        else None
    )

    downbeats = project.analysis.downbeats
    if not downbeats:
        dur = len(y_harm) / sr
        step = (60.0 / max(project.analysis.bpm_mean, 40.0)) * 4.0
        downbeats = [round(t, 3) for t in np.arange(project.analysis.count_in_sec, dur, step)]

    count_in_sec = project.analysis.count_in_sec
    events: list[ChordEvent] = []
    tpl_names = list(_TEMPLATES.keys())
    tpl_mat = np.stack([_TEMPLATES[k] for k in tpl_names], axis=0)

    # Analisa 2 sub-janelas por compasso (tempos 1-2 e 3-4) para captar mudanças de meio compasso
    for bar_idx, db_t in enumerate(downbeats):
        if db_t < count_in_sec - 0.1:
            continue
        next_db = (
            downbeats[bar_idx + 1]
            if bar_idx + 1 < len(downbeats)
            else min(len(y_harm) / sr, db_t + (60.0 / max(project.analysis.bpm_mean, 40.0)) * 4.0)
        )
        mid_t = 0.5 * (db_t + next_db)
        sub_windows = [(db_t, mid_t, bar_idx + 1), (mid_t, next_db, bar_idx + 1)]

        for w0, w1, b_num in sub_windows:
            f0 = int(librosa.time_to_frames(w0, sr=sr, hop_length=hop))
            f1 = int(librosa.time_to_frames(w1, sr=sr, hop_length=hop))
            if f1 <= f0 or f0 >= chroma.shape[1]:
                continue
            vec = np.mean(chroma[:, f0 : min(f1, chroma.shape[1])], axis=1)
            norm = float(np.linalg.norm(vec))
            if norm < 1e-4:
                continue
            vec_n = vec / norm

            # Dá leve vantagem às tríades simples (major/minor) sobre sus4
            scores = tpl_mat @ vec_n
            for idx_n, nm in enumerate(tpl_names):
                if nm.endswith("sus4"):
                    scores[idx_n] *= 0.94

            best_idx = int(np.argmax(scores))
            chord_name = tpl_names[best_idx]
            if float(scores[best_idx]) < 0.55:
                continue

            # Verifica inversão de baixo (slash chord) se stem de baixo estiver forte e em nota da tríade
            if chroma_bass is not None and f0 < chroma_bass.shape[1]:
                b_vec = np.mean(chroma_bass[:, f0 : min(f1, chroma_bass.shape[1])], axis=1)
                if float(np.max(b_vec)) > 0.35:
                    bass_pc = int(np.argmax(b_vec))
                    bass_note = _NOTE_NAMES_FLAT[bass_pc]
                    root_part = chord_name.replace("sus4", "").rstrip("m")
                    root_pc = _NOTE_TO_PC.get(root_part.upper(), -1)
                    if bass_pc != root_pc and ((bass_pc - root_pc) % 12) in (3, 4, 7):
                        chord_name = f"{chord_name}/{bass_note}"

            # Evita repetir acorde idêntico consecutivo
            if events and events[-1].chord == chord_name:
                continue
            events.append(ChordEvent(time_sec=round(float(w0), 3), bar=b_num, chord=chord_name))

    return events

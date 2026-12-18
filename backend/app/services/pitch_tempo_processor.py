"""Processador de Transposição de Tom (Pitch Shift sem alterar bateria) e Ajuste de BPM."""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Optional

import numpy as np
from pedalboard import Pedalboard, PitchShift, time_stretch

from app.config import SAMPLE_RATE
from app.models.project import MusicalAnalysis, StemId, VSProject
from app.services.audio_io import free_memory, read_stereo, write_stereo
from app.services.chord_detector import transpose_key_symbol
from app.services.click_generator import generate_click_track
from app.services.guide_tts import render_guide_track_and_cues
from app.services.reaper_exporter import export_to_reaper

logger = logging.getLogger("worshipvs.pitch_tempo")


def _ensure_original_snapshot(project: VSProject, project_dir: Path) -> dict:
    """Preserva os stems e metadados originais na primeira edição tonal/rítmica para evitar perda geracional."""
    orig_stems_dir = project_dir / "stems_orig"
    orig_meta_file = project_dir / "analysis_orig.json"

    if not orig_stems_dir.exists():
        orig_stems_dir.mkdir(parents=True, exist_ok=True)
        for ch in project.channels:
            if ch.file_path and ch.id not in ("click", "voz_guia"):
                src = project_dir / ch.file_path
                if src.exists():
                    shutil.copy2(src, orig_stems_dir / src.name)

    if not orig_meta_file.exists():
        snapshot = {
            "analysis": project.analysis.model_dump(),
            "sections": [s.model_dump() for s in project.sections],
            "chords": [c.model_dump() for c in project.chords],
            "lyrics_lines": [l.model_dump() for l in project.lyrics_lines],
        }
        orig_meta_file.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
        return snapshot

    return json.loads(orig_meta_file.read_text(encoding="utf-8"))


def transpose_and_retempo_project(
    project: VSProject,
    project_dir: Path,
    semitones: int = 0,
    target_bpm: Optional[float] = None,
) -> VSProject:
    """
    Transpõe o tom (-6 a +6 semitons) preservando a Bateria intacta e/ou ajusta o BPM,
    regerando Click, Voz Guia, Tom e projeto REAPER.
    """
    semitones = max(-6, min(6, int(semitones)))
    snap = _ensure_original_snapshot(project, project_dir)
    orig_an = MusicalAnalysis.model_validate(snap["analysis"])

    orig_bpm = max(40.0, float(orig_an.bpm_mean))
    eff_bpm = float(target_bpm) if (target_bpm and 40.0 <= target_bpm <= 220.0) else orig_bpm
    stretch_factor = round(eff_bpm / orig_bpm, 5)
    needs_stretch = abs(stretch_factor - 1.0) > 0.002

    orig_stems_dir = project_dir / "stems_orig"
    pitch_board = Pedalboard([PitchShift(semitones=float(semitones))]) if semitones != 0 else None

    max_samples = 0
    for ch in project.channels:
        if ch.id in ("click", "voz_guia") or not ch.file_path:
            continue
        dst = project_dir / ch.file_path
        src = orig_stems_dir / dst.name
        if not src.exists():
            src = dst
        if not src.exists():
            continue

        audio, sr = read_stereo(src)
        out = audio

        # Bateria não deve receber Pitch Shift para preservar ataque natural de bumbo/caixa
        if pitch_board is not None and ch.id != StemId.BATERIA.value:
            out = pitch_board(out.T, sample_rate=float(sr)).T.astype(np.float32)

        if needs_stretch:
            out = time_stretch(
                out.T,
                samplerate=float(sr),
                stretch_factor=stretch_factor,
                high_quality=True,
                preserve_formants=False,
            ).T.astype(np.float32)

        write_stereo(dst, out, sr)
        max_samples = max(max_samples, out.shape[0])

    free_memory()

    # Escala tempos e transpõe metadados a partir do snapshot original
    inv = 1.0 / stretch_factor
    new_beats = [round(b * inv, 4) for b in orig_an.beats]
    new_dbs = [round(d * inv, 4) for d in orig_an.downbeats]
    new_tps = [
        tp.model_copy(
            update={
                "time_sec": round(tp.time_sec * inv, 4),
                "bpm": round(tp.bpm * stretch_factor, 2),
            }
        )
        for tp in orig_an.tempo_points
    ]
    new_dur = round(
        (max_samples / SAMPLE_RATE) if max_samples > 0 else (orig_an.duration_sec * inv),
        4,
    )
    new_key = transpose_key_symbol(orig_an.musical_key, semitones)

    project.analysis = orig_an.model_copy(
        update={
            "bpm_mean": round(orig_an.bpm_mean * stretch_factor, 2),
            "bpm_min": round(orig_an.bpm_min * stretch_factor, 2),
            "bpm_max": round(orig_an.bpm_max * stretch_factor, 2),
            "beats": new_beats,
            "downbeats": new_dbs,
            "tempo_points": new_tps,
            "duration_sec": new_dur,
            "count_in_sec": round(orig_an.count_in_sec * inv, 4),
            "musical_key": new_key,
            "semitone_shift": semitones,
            "bpm_scale": stretch_factor,
        }
    )

    from app.models.project import LyricLine, SongSection

    project.sections = [
        SongSection.model_validate(s).model_copy(
            update={
                "start_sec": round(s["start_sec"] * inv, 4),
                "end_sec": round(s["end_sec"] * inv, 4),
            }
        )
        for s in snap["sections"]
    ]
    project.chords = []
    project.lyrics_lines = [
        LyricLine(
            start_sec=round(l["start_sec"] * inv, 3),
            end_sec=round(l["end_sec"] * inv, 3),
            text=l["text"],
            section_id=l.get("section_id"),
        )
        for l in snap.get("lyrics_lines", [])
    ]

    total_samples = max_samples or int(round(project.analysis.duration_sec * SAMPLE_RATE))
    generate_click_track(
        project.analysis,
        project.click_config,
        project_dir / "audio" / "click.wav",
        total_samples=total_samples,
    )
    project.sections = render_guide_track_and_cues(
        project.analysis,
        project.sections,
        project.guide_config,
        project_dir / "audio" / "cues",
        project_dir / "audio" / "voz_guia.wav",
        total_samples=total_samples,
        count_in_bars=project.click_config.count_in_bars,
    )
    rpp_path = export_to_reaper(project, project_dir, open_in_reaper=False)
    project.reaper_project_path = str(rpp_path)
    return project

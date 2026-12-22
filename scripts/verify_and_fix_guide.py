"""
Auditoria e padronização geral da Voz Guia (Multitracks PT-BR, 2 compassos, Tempo 1 real).
Corrige projetos existentes SEM reseparar stems:
  - Padroniza guide_config.voice_id = "multitracks_ptbr"
  - Se count_in_bars < 2, insere +1 compasso exato na frente de aligned.wav + stems e desloca grid/seções
  - Atualiza cue_text/loop_cue_text para preservar números (Verso 2, Refrão 2, Ponte 2...)
  - Regenera audio/click.wav, audio/cues/*.wav, audio/voz_guia.wav e o .rpp
  - Mede erro de alinhamento cue -> downbeat real em ms
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import MULTITRACKS_GUIDES_DIR, SAMPLE_RATE  # noqa: E402
from app.models.project import SectionType, TempoPoint, VSProject  # noqa: E402
from app.services.audio_io import compute_waveform_peaks, read_stereo, write_stereo  # noqa: E402
from app.services.click_generator import generate_click_track  # noqa: E402
from app.services.guide_tts import (  # noqa: E402
    _compute_cue_start_sec,
    _resolve_multitracks_files,
    render_guide_track_and_cues,
    should_announce_section_cue,
)
from app.services.reaper_exporter import export_to_reaper  # noqa: E402

DEFAULT_DIRS = [
    REPO_ROOT / "projects",
    Path.home() / "Documents" / "WorshipVS" / "Projetos",
]


def _beats_per_bar(sig: str) -> int:
    return 3 if sig == "3/4" else (6 if sig == "6/8" else 4)


def _normalize_section_cues(project: VSProject) -> None:
    counts: dict[SectionType, int] = {}
    for sec in project.sections:
        counts[sec.type] = counts.get(sec.type, 0) + 1
        cnt = counts[sec.type]
        display = sec.type.value if cnt == 1 else f"{sec.type.value} {cnt}"
        sec.name = display
        lbl = (
            "Introdução"
            if sec.type == SectionType.INTRO and cnt == 1
            else (f"Introdução {cnt}" if sec.type == SectionType.INTRO else display)
        )
        sec.cue_text = lbl
        sec.loop_cue_text = f"Repetindo {lbl}"


def _upgrade_count_in_to_2_bars(project: VSProject, pdir: Path) -> int:
    """Adiciona compassos inteiros na frente de stems + aligned.wav até atingir 2 compassos de pré-contagem."""
    cur_bars = max(0, int(project.click_config.count_in_bars))
    add_bars = max(0, 2 - cur_bars)
    if add_bars <= 0:
        return 0

    bpb = _beats_per_bar(project.analysis.time_signature)
    start_bpm = (
        project.analysis.tempo_points[0].bpm
        if project.analysis.tempo_points
        else project.analysis.bpm_mean
    )
    if len(project.analysis.downbeats) >= 2 and cur_bars >= 1:
        bar_dur = float(project.analysis.downbeats[1]) - float(project.analysis.downbeats[0])
        if bar_dur < 0.8 or bar_dur > 8.0:
            bar_dur = (60.0 / max(start_bpm, 40.0)) * bpb
    else:
        bar_dur = (60.0 / max(start_bpm, 40.0)) * bpb

    beat_dur = bar_dur / bpb
    add_sec = round(bar_dur * add_bars, 4)
    add_samples = int(round(add_sec * SAMPLE_RATE))
    silence = np.zeros((add_samples, 2), dtype=np.float32)

    audio_files: list[Path] = []
    aligned = pdir / "work" / "aligned.wav"
    if aligned.exists():
        audio_files.append(aligned)
    for ch in project.channels:
        if ch.id in ("click", "voz_guia") or not ch.file_path:
            continue
        sp = pdir / ch.file_path
        if sp.exists() and sp not in audio_files:
            audio_files.append(sp)

    total_samples = 0
    for wav in audio_files:
        data, sr = read_stereo(wav)
        shifted = np.vstack([silence, data])
        write_stereo(wav, shifted, sr)
        total_samples = max(total_samples, shifted.shape[0])

    # Atualiza grade musical deslocada com os novos compassos iniciais
    new_beats: list[float] = []
    new_dbs: list[float] = []
    new_tp: list[TempoPoint] = []
    for bar_i in range(add_bars):
        db_t = round(bar_i * bar_dur, 4)
        new_dbs.append(db_t)
        new_tp.append(TempoPoint(time_sec=db_t, bar=bar_i + 1, bpm=round(start_bpm, 2)))
        for b in range(bpb):
            new_beats.append(round(db_t + b * beat_dur, 4))

    project.analysis.beats = new_beats + [round(b + add_sec, 4) for b in project.analysis.beats]
    project.analysis.downbeats = new_dbs + [round(d + add_sec, 4) for d in project.analysis.downbeats]
    project.analysis.tempo_points = new_tp + [
        TempoPoint(time_sec=round(tp.time_sec + add_sec, 4), bar=tp.bar + add_bars, bpm=tp.bpm)
        for tp in project.analysis.tempo_points
    ]
    project.analysis.count_in_sec = round(float(project.analysis.count_in_sec) + add_sec, 4)
    project.analysis.duration_sec = round(
        (total_samples / SAMPLE_RATE) if total_samples > 0 else (project.analysis.duration_sec + add_sec),
        4,
    )

    for sec in project.sections:
        sec.start_sec = round(sec.start_sec + add_sec, 4)
        sec.end_sec = round(sec.end_sec + add_sec, 4)
        sec.start_bar += add_bars
        sec.end_bar += add_bars
    for ln in project.lyrics_lines:
        ln.start_sec = round(ln.start_sec + add_sec, 4)
        ln.end_sec = round(ln.end_sec + add_sec, 4)

    if aligned.exists():
        project.waveform_peaks = compute_waveform_peaks(aligned)
    project.click_config.count_in_bars = 2
    return total_samples


def _measure_project(project: VSProject, pdir: Path) -> tuple[float, int, int]:
    """Retorna (erro_medio_ms, cues_multitracks_ok, cues_totais_verificadas)."""
    guia_wav = pdir / "audio" / "voz_guia.wav"
    if not guia_wav.exists():
        return (9999.0, 0, 0)
    data, sr = read_stereo(guia_wav)
    mono = np.mean(data, axis=1)
    dbs = project.analysis.downbeats or []
    errors_ms: list[float] = []
    mt_ok = 0
    mt_total = 0

    for idx, sec in enumerate(project.sections):
        resolved = _resolve_multitracks_files(sec.cue_text or sec.name, section=sec, is_loop=False)
        mt_total += 1
        if resolved:
            mt_ok += 1
        if not should_announce_section_cue(idx, project.sections, project.analysis, project.guide_config.lead_in_beats):
            continue
        cue_p = pdir / (sec.cue_file or f"audio/cues/cue_{sec.id}.wav")
        cue_dur = sf.info(str(cue_p)).duration if cue_p.exists() else 0.5
        expected_t = _compute_cue_start_sec(
            sec.start_sec, cue_dur, project.analysis, project.guide_config.lead_in_beats
        )
        if dbs:
            nearest_db = min(dbs, key=lambda d: abs(d - expected_t))
            errors_ms.append(abs(expected_t - nearest_db) * 1000.0)
        # Checa presença de energia real na janela da cue
        s0 = max(0, int(round(expected_t * sr)))
        s1 = min(len(mono), s0 + int(0.8 * sr))
        if s1 > s0 and float(np.max(np.abs(mono[s0:s1]))) < 0.01:
            errors_ms.append(500.0)

    avg_err = float(np.mean(errors_ms)) if errors_ms else 0.0
    return (avg_err, mt_ok, mt_total)


def process_project_dir(pdir: Path, do_fix: bool) -> str:
    pfile = pdir / "project.json"
    if not pfile.exists():
        return f"SKIP {pdir.name}: sem project.json"
    try:
        proj = VSProject.model_validate_json(pfile.read_text(encoding="utf-8"))
    except Exception as exc:
        return f"SKIP {pdir.name}: JSON inválido ({exc})"
    if proj.status != "pronto":
        return f"SKIP {proj.id} ({proj.name}): status={proj.status}"

    if do_fix:
        # Testa permissão de escrita antes de modificar WAVs
        try:
            with pfile.open("a", encoding="utf-8"):
                pass
        except PermissionError:
            return f"SKIP {proj.id} ({proj.name}): project.json bloqueado (PermissionError)"

        old_voice = proj.guide_config.voice_id
        old_bars = proj.click_config.count_in_bars

        total_samples = _upgrade_count_in_to_2_bars(proj, pdir)
        if total_samples == 0:
            aligned = pdir / "work" / "aligned.wav"
            if aligned.exists():
                total_samples = int(sf.info(str(aligned)).frames)
            else:
                for ch in proj.channels:
                    if ch.id not in ("click", "voz_guia") and ch.file_path:
                        sp = pdir / ch.file_path
                        if sp.exists():
                            total_samples = max(total_samples, int(sf.info(str(sp)).frames))

        proj.guide_config.voice_id = "multitracks_ptbr"
        proj.guide_config.enabled = True
        proj.click_config.count_in_bars = 2
        _normalize_section_cues(proj)

        # Limpa cues antigos de TTS para garantir 100% WAVs Multitracks recém-gerados
        cues_dir = pdir / "audio" / "cues"
        if cues_dir.exists():
            for old_f in cues_dir.glob("*.wav"):
                if not old_f.name.startswith("spont_"):
                    old_f.unlink(missing_ok=True)

        generate_click_track(
            proj.analysis,
            proj.click_config,
            pdir / "audio" / "click.wav",
            total_samples=total_samples or None,
        )
        proj.sections = render_guide_track_and_cues(
            proj.analysis,
            proj.sections,
            proj.guide_config,
            cues_dir,
            pdir / "audio" / "voz_guia.wav",
            total_samples=total_samples or None,
            count_in_bars=2,
        )
        rpp_path = export_to_reaper(proj, pdir, open_in_reaper=False)
        proj.reaper_project_path = str(rpp_path)
        pfile.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
        tag = f"FIXED ({old_voice}/{old_bars}c -> multitracks_ptbr/2c)"
    else:
        tag = f"AUDIT ({proj.guide_config.voice_id}/{proj.click_config.count_in_bars}c)"

    avg_err_ms, mt_ok, mt_total = _measure_project(proj, pdir)
    return (
        f"{tag:<48} | {proj.id} | {proj.name[:28]:<28} | "
        f"ci={proj.analysis.count_in_sec:.2f}s | cues_MT={mt_ok}/{mt_total} | err={avg_err_ms:.1f}ms"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-id", help="ID específico")
    parser.add_argument("--dir", help="Pasta específica de projetos")
    parser.add_argument("--all", action="store_true", help="Varre projects/ e Documents/WorshipVS/Projetos")
    parser.add_argument("--fix", action="store_true", help="Aplica correção e regenera click/guia/rpp")
    args = parser.parse_args()

    print(f"Samples Multitracks PT-BR: {MULTITRACKS_GUIDES_DIR} (existe={MULTITRACKS_GUIDES_DIR.exists()})")
    roots = [Path(args.dir)] if args.dir else DEFAULT_DIRS
    targets: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        for sub in sorted(root.iterdir()):
            if not sub.is_dir() or sub.name.startswith("_"):
                continue
            if args.project_id and sub.name != args.project_id:
                continue
            if (sub / "project.json").exists():
                targets.append(sub)

    if not targets:
        print("Nenhum projeto encontrado.")
        return 1

    for t in targets:
        print(process_project_dir(t, do_fix=args.fix), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

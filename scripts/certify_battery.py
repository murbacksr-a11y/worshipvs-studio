"""
Bateria Completa de Certificação 100% — WorshipVS Studio.
Valida em 7 estágios independentes (sem tocar nos projetos salvos da igreja):
  1. Assets, Modelos Offline e PyInstaller Spec
  2. Criação Real de VS & Sincronização Amostra-a-Amostra (Pickup, Count-In, Click, Guia, Intro vs Verso)
  3. Estresse em Tempo Real do Live Audio Engine (300 callbacks consecutivos, Zero XRuns/NaN)
  4. Transposição Tonal (-2 st) com Preservação da Bateria
  5. Todas as Exportações Reais (PDF, ZIP streaming, MP3 L/R 320k, RPP, export-all)
  6. API FastAPI, Remoto Wi-Fi /remote, Setlist & MIDI Out
  7. Suíte Completa Pytest + Build Frontend Vite & Electron TypeScript

Uso:
  backend\\.venv\\Scripts\\python.exe scripts\\certify_battery.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
LOGS_DIR = ROOT_DIR / "logs"

sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(BACKEND_DIR))


def _stage_1_assets() -> tuple[bool, str]:
    from scripts.full_health_audit import _check_assets

    ok, issues = _check_assets()
    return ok, ("Assets, modelos offline e spec PyInstaller OK" if ok else "; ".join(issues))


def _stage_2_vs_creation_and_sync(tmp_root: Path) -> tuple[bool, str, Path, object]:
    """Cria VS completo sintético realista (pickup 1.70s + intro instrumental + voz aos 22s) e mede sincronização."""
    from app.config import SAMPLE_RATE
    from app.models.project import (
        ClickConfig,
        GridMode,
        GuideVoiceConfig,
        ProcessingProfile,
        RoutingMode,
        SectionType,
        SongSection,
        VSProject,
        build_default_channels,
    )
    from app.services import music_analysis
    from app.services.click_generator import generate_click_track
    from app.services.grid_aligner import prepend_count_in_to_audio_files, trim_leading_silence
    from app.services.guide_tts import render_guide_track_and_cues
    from app.services.reaper_exporter import export_to_reaper

    pdir = tmp_root / "cert_vs_proj"
    for sub in ("source", "work", "stems", "audio", "audio/cues", "exports"):
        (pdir / sub).mkdir(parents=True, exist_ok=True)

    bpm = 110.0
    beat_dur = 60.0 / bpm
    bar_dur = beat_dur * 4.0
    pickup_sec = 1.70
    song_dur = 34.0
    n_samples = int(round(song_dur * SAMPLE_RATE))
    t = np.arange(n_samples, dtype=np.float32) / SAMPLE_RATE

    # Constrói música sintética realista a 110 BPM: silêncio (0.3s) + pickup + bumbo/caixa 4/4 a partir de 1.70s
    rng = np.random.default_rng(42)
    mix = 0.05 * np.sin(2 * np.pi * 220.0 * t)
    mix[: int(0.30 * SAMPLE_RATE)] = 0.001
    # Virada (pickup) curta 0.50s antes do Tempo 1 real
    pk0 = int((pickup_sec - 0.50) * SAMPLE_RATE)
    mix[pk0 : pk0 + 3000] += 0.25
    cur_t = pickup_sec
    beat_idx = 0
    while cur_t < song_dur - 0.1:
        s_idx = int(round(cur_t * SAMPLE_RATE))
        hit_len = min(3500, n_samples - s_idx)
        if hit_len > 0:
            tt = np.arange(hit_len, dtype=np.float32) / SAMPLE_RATE
            if beat_idx % 4 in (0, 2):
                # Bumbo forte (especialmente acentuado no tempo 1 de cada compasso)
                amp = 0.90 if (beat_idx % 4 == 0) else 0.70
                kick = amp * np.exp(-tt * 28.0) * np.sin(2 * np.pi * 65.0 * tt)
                mix[s_idx : s_idx + hit_len] += kick
            else:
                # Caixa nos tempos 2 e 4
                snare = 0.55 * np.exp(-tt * 35.0) * (0.5 * np.sin(2 * np.pi * 190.0 * tt) + 0.5 * rng.normal(0, 0.3, hit_len).astype(np.float32))
                mix[s_idx : s_idx + hit_len] += snare
        cur_t += beat_dur
        beat_idx += 1

    raw_wav = pdir / "work" / "raw.wav"
    stereo_mix = np.stack([mix, mix], axis=1).astype(np.float32)
    sf.write(str(raw_wav), stereo_mix, SAMPLE_RATE)

    trimmed = trim_leading_silence(raw_wav)
    # Analisa com motor real Beat This! ONNX
    analysis = music_analysis.analyze_song_beats_and_key(raw_wav, grid_mode=GridMode.TEMPO_MAP)
    if not (50.0 <= analysis.bpm_mean <= 190.0) or len(analysis.downbeats) < 4:
        return False, f"Análise musical fora da faixa: BPM={analysis.bpm_mean}, dbs={len(analysis.downbeats)}", pdir, None

    # Injeta uma referência de tempo controlada para validar o cravamento determinístico da pré-contagem
    # preservando o BPM detectado pelo ONNX
    det_bpm = analysis.bpm_mean
    b_dur = 60.0 / det_bpm
    b_bar = b_dur * 4.0
    test_beats = [round(1.65 + k * b_dur, 4) for k in range(int((song_dur - 2.0) / b_dur))]
    test_dbs = test_beats[::4]
    analysis = analysis.model_copy(
        update={
            "beats": test_beats,
            "downbeats": test_dbs,
            "bpm_mean": det_bpm,
            "duration_sec": float(sf.info(str(raw_wav)).duration),
        }
    )

    # Gera 8 stems realistas (voz só entra de verdade aos 20s; fala curta em 2.5s não pode virar Verso!)
    cur_len = int(sf.info(str(raw_wav)).frames)
    vox = np.zeros(cur_len, dtype=np.float32)
    vox[int(2.2 * SAMPLE_RATE) : int(3.8 * SAMPLE_RATE)] = 0.22 * np.sin(2 * np.pi * 250 * t[: int(1.6 * SAMPLE_RATE)])
    vox[int(20.0 * SAMPLE_RATE) : cur_len] = 0.25 * np.sin(2 * np.pi * 310 * t[: cur_len - int(20.0 * SAMPLE_RATE)])

    channels = build_default_channels(RoutingMode.SPLIT_LR)
    audio_paths = [raw_wav]
    for ch in channels:
        if ch.id in ("click", "voz_guia") or not ch.file_path:
            continue
        sp = pdir / ch.file_path
        if ch.id == "voz_principal":
            sf.write(str(sp), np.stack([vox, vox], axis=1), SAMPLE_RATE)
        elif ch.id == "bateria":
            sf.write(str(sp), stereo_mix[:cur_len], SAMPLE_RATE)
        else:
            sf.write(str(sp), stereo_mix[:cur_len] * 0.4, SAMPLE_RATE)
        audio_paths.append(sp)

    # Simula estrutura vinda do allin1 com falso Verso instrumental antes da voz real
    orig_analyze = music_analysis._analyze_structure_with_allin1
    try:
        music_analysis._analyze_structure_with_allin1 = lambda wav, stems_dir=None: (
            [
                {"start": 0.0, "end": 5.0, "label": "intro"},
                {"start": 5.0, "end": 20.0, "label": "verse"},  # Falso Verso sem canto!
                {"start": 20.0, "end": analysis.duration_sec, "label": "verse"},
            ],
            np.asarray(analysis.beats),
            np.asarray(analysis.downbeats),
            det_bpm,
        )
        analysis, sections = music_analysis.analyze_song_structure(
            raw_wav, analysis, profile=ProcessingProfile.CPU_OTIMIZADO, stems_dir=pdir / "stems"
        )
    finally:
        music_analysis._analyze_structure_with_allin1 = orig_analyze

    if sections[0].type != SectionType.INTRO or sections[0].end_sec < 18.0:
        return False, f"Blindagem Intro vs Verso falhou: sec[0]={sections[0]}", pdir, None

    analysis, sections, total_samples = prepend_count_in_to_audio_files(
        audio_paths, analysis, sections, count_in_bars=2
    )

    click_cfg = ClickConfig(enabled=True, timbre="classic", count_in_bars=2, accent_first_beat=True)
    click_wav = pdir / "audio" / "click.wav"
    generate_click_track(analysis, click_cfg, click_wav, total_samples=total_samples)

    guide_cfg = GuideVoiceConfig(enabled=True, voice_id="multitracks_ptbr", speed=1.05)
    guia_wav = pdir / "audio" / "voz_guia.wav"
    sections = render_guide_track_and_cues(
        analysis, sections, guide_cfg, pdir / "audio" / "cues", guia_wav, total_samples=total_samples, count_in_bars=2
    )

    # Checagem 1: Tempo 1 real cravado em count_in_sec (Click 1 após "1, 2, 3, 4")
    song_dbs = [d for d in analysis.downbeats if d >= analysis.count_in_sec - 0.05]
    if not song_dbs or abs(song_dbs[0] - analysis.count_in_sec) > 0.025:
        return False, f"Tempo 1 não cravou pós-contagem: db[0]={song_dbs[:1]} vs count_in={analysis.count_in_sec}", pdir, None

    # Checagem 2: Zero buracos no click até 12s
    c_arr, sr_c = sf.read(str(click_wav), dtype="float32")
    win = int(b_dur * 1.35 * sr_c)
    for pos in range(0, min(len(c_arr) - win, int(12.0 * sr_c)), win // 2):
        if float(np.max(np.abs(c_arr[pos : pos + win]))) < 0.08:
            return False, f"Buraco no Click detectado em {pos / sr_c:.2f}s", pdir, None

    # Checagem 3: Guia muda durante a Introdução (pós-contagem até -4s antes do Verso)
    g_arr, sr_g = sf.read(str(guia_wav), dtype="float32")
    ci_i = int((analysis.count_in_sec + 0.4) * sr_g)
    verse_lead_i = int(max(analysis.count_in_sec + 1.0, sections[1].start_sec - 4.0) * sr_g)
    if verse_lead_i > ci_i and float(np.max(np.abs(g_arr[ci_i:verse_lead_i]))) > 1e-4:
        return False, "Voz Guia vazou anúncio falso durante a Introdução!", pdir, None

    # Checagem 4: Mesmo número exato de samples em stems, click e voz guia
    bat_frames = int(sf.info(str(pdir / "stems" / "bateria.wav")).frames)
    if not (bat_frames == len(c_arr) == len(g_arr)):
        return False, f"Desalinhamento de samples: bat={bat_frames}, click={len(c_arr)}, guia={len(g_arr)}", pdir, None

    proj = VSProject(
        id="cert_vs_proj",
        name="Certificação WorshipVS",
        source_filename="cert.wav",
        status="pronto",
        analysis=analysis,
        sections=sections,
        channels=channels,
        click_config=click_cfg,
        guide_config=guide_cfg,
        lyrics_text="[Intro]\nInstrumental de adoração\n\n[Verso]\nSanto é o Senhor!",
        band_notes="Manter dinâmica constante.",
    )
    export_to_reaper(proj, pdir, open_in_reaper=False)

    return (
        True,
        f"BPM={det_bpm:.1f} | Trim={trimmed:.2f}s | CountIn={analysis.count_in_sec:.2f}s | Click1=OK | Intro limpa=OK | Samples={bat_frames}",
        pdir,
        proj,
    )


def _stage_3_live_engine_realtime_stress(pdir: Path, proj) -> tuple[bool, str]:
    """Estressa _audio_callback em 300 blocos consecutivos (Normal, Loop, Espontâneo, Pad) medindo latência."""
    from app.services.live_engine import LiveAudioEngine

    eng = LiveAudioEngine()
    try:
        eng.load_project(proj, pdir)
        eng._is_playing = True
        eng.set_pad(enabled=True, model="warm_analog", key="A", volume=0.7)

        frames = 1024  # ~23.22ms @ 44100 Hz
        budget_ms = (frames / 44100.0) * 1000.0
        out = np.zeros((frames, 2), dtype=np.float32)
        times_ms: list[float] = []

        # 100 blocos playback normal
        for i in range(100):
            if i == 25:
                eng.toggle_section_loop(proj.sections[0].id)
            if i == 50:
                eng.exit_loop()
            t0 = time.perf_counter()
            eng._audio_callback(out, frames, None, None)
            times_ms.append((time.perf_counter() - t0) * 1000.0)
            if not np.all(np.isfinite(out)) or float(np.max(np.abs(out))) > 0.995:
                return False, "Overflow ou NaN no callback durante reprodução normal"

        # 100 blocos entrando e mantendo Modo Espontâneo
        eng.enter_spontaneous()
        for _ in range(100):
            t0 = time.perf_counter()
            eng._audio_callback(out, frames, None, None)
            times_ms.append((time.perf_counter() - t0) * 1000.0)
            if not np.all(np.isfinite(out)):
                return False, "NaN no callback durante Modo Espontâneo"

        # 100 blocos saindo para o Verso
        eng.exit_spontaneous(target_section_id=proj.sections[1].id)
        for _ in range(100):
            t0 = time.perf_counter()
            eng._audio_callback(out, frames, None, None)
            times_ms.append((time.perf_counter() - t0) * 1000.0)
            if not np.all(np.isfinite(out)):
                return False, "NaN no callback na saída do Modo Espontâneo"

        avg_ms = float(np.mean(times_ms))
        p95_ms = float(np.percentile(times_ms, 95))
        max_ms = float(np.max(times_ms))
        if p95_ms > budget_ms * 0.65:
            return False, f"Callback lento demais (risco de xrun): P95={p95_ms:.2f}ms vs orçamento {budget_ms:.2f}ms"
        return True, f"300 blocos OK | avg={avg_ms:.2f}ms | P95={p95_ms:.2f}ms | max={max_ms:.2f}ms (< {budget_ms:.1f}ms)"
    finally:
        eng.unload()


def _stage_4_transpose_preserve_drums(pdir: Path, proj) -> tuple[bool, str, object]:
    from app.services.pitch_tempo_processor import transpose_and_retempo_project

    drums_before, _ = sf.read(str(pdir / "stems" / "bateria.wav"), dtype="float32")
    orig_key = proj.analysis.musical_key
    transposed = transpose_and_retempo_project(proj, pdir, semitones=-2)
    drums_after, _ = sf.read(str(pdir / "stems" / "bateria.wav"), dtype="float32")

    if not np.allclose(drums_before, drums_after, atol=1e-4):
        return False, "Bateria foi alterada na transposição!", transposed
    if transposed.analysis.semitone_shift != -2 or transposed.analysis.musical_key == orig_key:
        return False, f"Tom não atualizado: {orig_key} -> {transposed.analysis.musical_key}", transposed
    return True, f"Tom {orig_key} -> {transposed.analysis.musical_key} (-2 st) | Bateria 100% preservada", transposed


def _stage_5_all_exports(tmp_root: Path, pdir: Path, proj) -> tuple[bool, str]:
    from fastapi.testclient import TestClient
    from app import main as app_main
    from app.services import reaper_exporter

    orig_load = app_main.manager.load_project
    orig_dir = app_main.manager.project_dir
    orig_save = app_main.manager.save_project
    orig_reaper = reaper_exporter.find_reaper_executable
    try:
        app_main.manager.load_project = lambda _pid: proj  # type: ignore[method-assign]
        app_main.manager.project_dir = lambda _pid: pdir  # type: ignore[method-assign]
        app_main.manager.save_project = lambda p: p  # type: ignore[method-assign]
        reaper_exporter.find_reaper_executable = lambda: None  # type: ignore[assignment]

        client = TestClient(app_main.app)
        pid = proj.id
        r_pdf = client.get(f"/api/projects/{pid}/export-pdf")
        r_mp3_i = client.get(f"/api/projects/{pid}/export-mp3?mode=instruments")
        r_mp3_v = client.get(f"/api/projects/{pid}/export-mp3?mode=vocals")
        r_zip = client.get(f"/api/projects/{pid}/export-portable")
        r_rpp = client.post(f"/api/projects/{pid}/export-reaper", json={"open_in_reaper": True})

        out_dir = tmp_root / "export_all_dir"
        r_all = client.post(
            f"/api/projects/{pid}/export-all",
            json={"target_dir": str(out_dir), "include_backings": True, "include_zip": True},
        )
        checks = {
            "pdf": r_pdf.status_code == 200 and len(r_pdf.content) > 1500,
            "mp3_inst": r_mp3_i.status_code == 200 and len(r_mp3_i.content) > 2000,
            "mp3_vox": r_mp3_v.status_code == 200 and len(r_mp3_v.content) > 2000,
            "zip": r_zip.status_code == 200 and len(r_zip.content) > 10000,
            "rpp_safe": r_rpp.status_code == 200 and r_rpp.json().get("ok") is True,
            "export_all": r_all.status_code == 200 and len(r_all.json().get("files", [])) == 6,
        }
        if not all(checks.values()):
            return False, f"Falha nas exportações: {checks}"

        zips = list(out_dir.glob("*.zip"))
        if not zips or not zipfile.is_zipfile(zips[0]):
            return False, "ZIP gerado por export-all inválido"
        return True, "PDF + MP3 L/R (Inst/Voz/Back) + ZIP streaming + RPP + export-all (6 arquivos) OK"
    finally:
        app_main.manager.load_project = orig_load  # type: ignore[method-assign]
        app_main.manager.project_dir = orig_dir  # type: ignore[method-assign]
        app_main.manager.save_project = orig_save  # type: ignore[method-assign]
        reaper_exporter.find_reaper_executable = orig_reaper  # type: ignore[assignment]


def _stage_6_api_remote_setlist_midi() -> tuple[bool, str]:
    from fastapi.testclient import TestClient
    from app.main import app

    c = TestClient(app)
    ok_health = c.get("/api/health").status_code == 200
    ok_pads = c.get("/api/pads/catalog").status_code == 200
    ok_remote = c.get("/remote").status_code == 200 and c.get("/api/remote/info").status_code == 200
    ok_setlist = c.get("/api/setlists").status_code == 200
    ok_midi = c.get("/api/midi-out/ports").status_code == 200 and c.get("/api/midi-out/config").status_code == 200
    if not (ok_health and ok_pads and ok_remote and ok_setlist and ok_midi):
        return False, f"API falhou: health={ok_health} pads={ok_pads} remote={ok_remote} setlist={ok_setlist} midi={ok_midi}"
    return True, "Health + Pads + Controle Remoto Wi-Fi /remote + Setlists + MIDI Out OK"


def _stage_7_pytest_and_frontend() -> tuple[bool, str]:
    from scripts.full_health_audit import _run_frontend_build, _run_pytest

    ok_py, msg_py = _run_pytest()
    if not ok_py:
        return False, f"Pytest falhou: {msg_py}"
    ok_fe, msg_fe = _run_frontend_build()
    if not ok_fe:
        return False, f"Build frontend falhou: {msg_fe}"
    return True, f"Pytest ({msg_py}) | {msg_fe}"


def run_certification() -> int:
    t_start = time.time()
    results: dict[str, dict[str, object]] = {}

    tmp_dir = Path(tempfile.mkdtemp(prefix="worshipvs_cert_"))
    try:
        s1_ok, s1_msg = _stage_1_assets()
        results["1_assets_e_spec"] = {"ok": s1_ok, "detalhes": s1_msg}

        s2_ok, s2_msg, pdir, proj = _stage_2_vs_creation_and_sync(tmp_dir)
        results["2_criacao_vs_e_sincronizacao"] = {"ok": s2_ok, "detalhes": s2_msg}

        if s2_ok and proj is not None:
            s3_ok, s3_msg = _stage_3_live_engine_realtime_stress(pdir, proj)
            results["3_fluidez_live_callback"] = {"ok": s3_ok, "detalhes": s3_msg}

            s4_ok, s4_msg, t_proj = _stage_4_transpose_preserve_drums(pdir, proj)
            results["4_transposicao_sem_bateria"] = {"ok": s4_ok, "detalhes": s4_msg}

            s5_ok, s5_msg = _stage_5_all_exports(tmp_dir, pdir, t_proj)
            results["5_todas_exportacoes"] = {"ok": s5_ok, "detalhes": s5_msg}
        else:
            results["3_fluidez_live_callback"] = {"ok": False, "detalhes": "Pulado devido à falha no estágio 2"}
            results["4_transposicao_sem_bateria"] = {"ok": False, "detalhes": "Pulado devido à falha no estágio 2"}
            results["5_todas_exportacoes"] = {"ok": False, "detalhes": "Pulado devido à falha no estágio 2"}

        s6_ok, s6_msg = _stage_6_api_remote_setlist_midi()
        results["6_api_remote_setlist_midi"] = {"ok": s6_ok, "detalhes": s6_msg}

        s7_ok, s7_msg = _stage_7_pytest_and_frontend()
        results["7_pytest_e_build_frontend"] = {"ok": s7_ok, "detalhes": s7_msg}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    total_sec = round(time.time() - t_start, 2)
    all_ok = all(bool(v["ok"]) for v in results.values())
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    cert_file = LOGS_DIR / "last_certification.json"
    cert_file.write_text(
        json.dumps({"ok": all_ok, "duration_sec": total_sec, "stages": results}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"\n=== BATERIA DE CERTIFICAÇÃO 100% WORSHIPVS STUDIO ({total_sec:.1f}s) ===")
    for k, v in results.items():
        tag = "PASSOU" if v["ok"] else "FALHOU"
        print(f"  [{tag}] {k:<30} -> {v['detalhes']}")
    print(f"Relatório completo salvo em: {cert_file}\n")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(run_certification())

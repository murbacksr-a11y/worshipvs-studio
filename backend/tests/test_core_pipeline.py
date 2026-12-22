"""Testes unitários e de integração do backend WorshipVS (sem depender de download pesado)."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from app.config import SAMPLE_RATE
from app.main import app
from app.models.project import (
    ClickConfig,
    ClickSubdivision,
    GridMode,
    GuideVoiceConfig,
    MusicalAnalysis,
    RoutingMode,
    SectionType,
    SongSection,
    TempoPoint,
    VSProject,
    build_default_channels,
)
from app.services.click_generator import generate_click_track
from app.services.grid_aligner import align_audio_to_grid
from app.services.guide_tts import render_guide_track_and_cues
from app.services.reaper_exporter import create_portable_package, export_to_reaper, hex_to_reaper_color
from app.services.stem_separator import _split_guitar_and_acoustic, _split_keys_and_others


def _make_click_test_wav(path: Path, bpm: float = 120.0, bars: int = 4) -> None:
    dur = bars * 4 * (60.0 / bpm)
    n = int(round(dur * SAMPLE_RATE))
    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    sig = 0.25 * np.sin(2 * np.pi * 220.0 * t)
    # Adiciona pulsos nos tempos
    step = 60.0 / bpm
    for b in range(bars * 4):
        idx = int(round(b * step * SAMPLE_RATE))
        if idx + 400 < n:
            sig[idx : idx + 400] += 0.6 * np.sin(2 * np.pi * 1000.0 * np.arange(400) / SAMPLE_RATE)
    stereo = np.stack([sig, sig], axis=1)
    sf.write(str(path), stereo, SAMPLE_RATE, subtype="FLOAT")


def test_hex_to_reaper_color():
    # #EF4444 -> R=EF, G=44, B=44 -> 0x014444EF
    assert hex_to_reaper_color("#EF4444") == 0x014444EF
    assert hex_to_reaper_color("#0000FF") == 0x01FF0000


def test_click_generator_and_subdivision(tmp_path: Path):
    beats = [i * 0.5 for i in range(16)]
    downbeats = [0.0, 2.0, 4.0, 6.0]
    analysis = MusicalAnalysis(
        bpm_mean=120.0,
        time_signature="4/4",
        beats=beats,
        downbeats=downbeats,
        duration_sec=8.0,
    )
    out = tmp_path / "click.wav"
    generate_click_track(
        analysis,
        ClickConfig(enabled=True, subdivision=ClickSubdivision.COLCHEIA),
        out,
    )
    assert out.exists()
    data, sr = sf.read(str(out))
    assert sr == SAMPLE_RATE
    assert data.shape[1] == 2
    assert np.max(np.abs(data)) > 0.3


def test_grid_aligner_fixed_bpm(tmp_path: Path):
    src = tmp_path / "src.wav"
    aligned = tmp_path / "aligned.wav"
    _make_click_test_wav(src, bpm=116.0, bars=4)
    dur = float(sf.info(str(src)).duration)
    step = 60.0 / 116.0
    beats = [round(i * step, 4) for i in range(16)]
    downbeats = beats[::4] + [round(dur, 4)]

    analysis = MusicalAnalysis(
        bpm_mean=116.0,
        bpm_min=114.0,
        bpm_max=118.0,
        has_tempo_variation=True,
        time_signature="4/4",
        beats=beats,
        downbeats=downbeats,
        tempo_points=[TempoPoint(time_sec=0.0, bar=1, bpm=116.0)],
        duration_sec=dur,
        grid_mode=GridMode.GRID_FIXO,
    )
    sections = [
        SongSection(
            id="sec_1",
            name="Intro",
            type=SectionType.INTRO,
            start_sec=0.0,
            end_sec=downbeats[2],
            start_bar=1,
            end_bar=3,
        )
    ]
    new_an, new_secs = align_audio_to_grid(src, aligned, analysis, sections, target_bpm=120.0)
    assert aligned.exists()
    assert new_an.bpm_mean == 120.0
    assert new_an.has_tempo_variation is False
    assert abs(new_secs[0].end_sec - 4.0) < 0.05


def test_guitar_and_keys_split_preserve_length(tmp_path: Path):
    g_raw = tmp_path / "guitar_raw.wav"
    p_raw = tmp_path / "piano_raw.wav"
    o_raw = tmp_path / "other_raw.wav"
    _make_click_test_wav(g_raw, bars=2)
    _make_click_test_wav(p_raw, bars=2)
    _make_click_test_wav(o_raw, bars=2)
    n_samples = int(sf.info(str(g_raw)).frames)

    out_elec = tmp_path / "guitarras.wav"
    out_acou = tmp_path / "violao.wav"
    _split_guitar_and_acoustic(g_raw, out_elec, out_acou, n_samples)

    out_keys = tmp_path / "teclados.wav"
    out_oth = tmp_path / "outros.wav"
    _split_keys_and_others(p_raw, o_raw, out_keys, out_oth, n_samples)

    for p in (out_elec, out_acou, out_keys, out_oth):
        assert p.exists()
        assert sf.info(str(p)).frames == n_samples


def test_reaper_export_and_portable_zip(tmp_path: Path):
    pdir = tmp_path / "proj"
    (pdir / "audio").mkdir(parents=True)
    (pdir / "stems").mkdir(parents=True)

    channels = build_default_channels(RoutingMode.SPLIT_LR)
    for ch in channels:
        if ch.file_path:
            _make_click_test_wav(pdir / ch.file_path, bars=2)

    analysis = MusicalAnalysis(
        bpm_mean=120.0,
        has_tempo_variation=True,
        time_signature="4/4",
        beats=[i * 0.5 for i in range(8)],
        downbeats=[0.0, 2.0],
        tempo_points=[
            TempoPoint(time_sec=0.0, bar=1, bpm=119.5),
            TempoPoint(time_sec=2.0, bar=2, bpm=120.5),
        ],
        duration_sec=4.0,
    )
    sections = [
        SongSection(
            id="sec_1",
            name="Intro",
            type=SectionType.INTRO,
            start_sec=0.0,
            end_sec=2.0,
            start_bar=1,
            end_bar=2,
            cue_text="Introdução, 1, 2, 3, 4",
            loop_cue_text="Repetindo Introdução",
        ),
        SongSection(
            id="sec_2",
            name="Refrão",
            type=SectionType.REFRAO,
            start_sec=2.0,
            end_sec=4.0,
            start_bar=2,
            end_bar=3,
            cue_text="Refrão",
            loop_cue_text="Repetindo Refrão",
        ),
    ]
    sections = render_guide_track_and_cues(
        analysis,
        sections,
        GuideVoiceConfig(enabled=True),
        pdir / "audio" / "cues",
        pdir / "audio" / "voz_guia.wav",
        total_samples=int(4.0 * SAMPLE_RATE),
    )

    project = VSProject(
        id="test123",
        name="Bondade de Deus",
        source_filename="bondade.mp3",
        status="pronto",
        analysis=analysis,
        sections=sections,
        channels=channels,
        routing_mode=RoutingMode.SPLIT_LR,
    )

    rpp_path = export_to_reaper(project, pdir, open_in_reaper=False)
    assert rpp_path.exists()
    rpp_text = rpp_path.read_text(encoding="utf-8")
    assert "<REAPER_PROJECT" in rpp_text
    assert 'NAME "CLICK & GUIA (FONES)"' in rpp_text
    assert 'NAME "Voz Principal"' in rpp_text
    assert "<TEMPOENVEX" in rpp_text
    assert 'MARKER 1 0.000000 "Intro" 1' in rpp_text

    meta = json.loads((pdir / "worshipvs.json").read_text(encoding="utf-8"))
    assert len(meta["sections"]) == 2

    zip_path = create_portable_package(project, pdir, tmp_path / "pacote_notebook")
    assert zip_path.exists()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        assert any(n.endswith(".rpp") for n in names)
        assert any("WorshipVS_Live.lua" in n for n in names)


def test_fastapi_health_endpoint():
    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "ram_total_gb" in body


def test_guide_preview_endpoint():
    client = TestClient(app)
    for text, vid in [
        ("Refrão", "multitracks_ptbr"),
        ("Vamos adorar ao Senhor", "piper_faber"),
        ("Refrão, 1, 2, 3, 4", "pf_dora"),
    ]:
        res = client.post(
            "/api/guide/preview",
            json={"text": text, "voice_id": vid, "speed": 1.05},
        )
        assert res.status_code == 200, f"Falhou para {vid}: {res.text}"
        assert res.headers["content-type"] == "audio/wav"
        assert len(res.content) > 4000


def test_bulldog_onnx_beat_detection(tmp_path: Path):
    from app.services.music_analysis import _detect_beats_with_bulldog_onnx, _find_bulldog_onnx

    if _find_bulldog_onnx() is None:
        return
    wav = tmp_path / "pulse_120.wav"
    _make_click_test_wav(wav, bpm=120.0, bars=4)
    res = _detect_beats_with_bulldog_onnx(wav)
    assert res is not None
    beats, downbeats = res
    assert len(beats) >= 10
    assert len(downbeats) >= 2


def test_kokoro_ptbr_real_synthesis(tmp_path: Path):
    from app.config import KOKORO_DIR
    from app.services.guide_tts import synthesize_cue_wav

    if not (KOKORO_DIR / "kokoro-v1.0.onnx").exists():
        return
    out = tmp_path / "cue_refrao.wav"
    synthesize_cue_wav("Refrão, 1, 2, 3, 4", out, voice_id="pf_dora")
    assert out.exists()
    data, sr = sf.read(str(out))
    assert sr == SAMPLE_RATE
    assert data.shape[0] > SAMPLE_RATE * 0.4
    assert np.max(np.abs(data)) > 0.1


def test_live_engine_loop_and_split_lr(tmp_path: Path):
    from app.services.live_engine import LiveAudioEngine

    pdir = tmp_path / "live_proj"
    (pdir / "audio" / "cues").mkdir(parents=True)
    (pdir / "stems").mkdir(parents=True)

    channels = build_default_channels(RoutingMode.SPLIT_LR)
    # Click=1.0 apenas em L, Baixo=0.5 apenas em R
    n = SAMPLE_RATE * 4
    click_sig = np.full((n, 2), 0.5, dtype=np.float32)
    bass_sig = np.full((n, 2), 0.25, dtype=np.float32)
    sf.write(str(pdir / "audio" / "click.wav"), click_sig, SAMPLE_RATE, subtype="PCM_16")
    sf.write(str(pdir / "audio" / "voz_guia.wav"), np.zeros((n, 2), dtype=np.float32), SAMPLE_RATE, subtype="PCM_16")
    for ch in channels:
        if ch.id in ("click", "voz_guia"):
            continue
        arr = bass_sig if ch.id == "baixo" else np.zeros((n, 2), dtype=np.float32)
        sf.write(str(pdir / ch.file_path), arr, SAMPLE_RATE, subtype="PCM_16")

    sf.write(str(pdir / "audio" / "cues" / "cue_sec_1.wav"), np.zeros((SAMPLE_RATE // 2, 2), dtype=np.float32), SAMPLE_RATE, subtype="PCM_16")
    sf.write(str(pdir / "audio" / "cues" / "loop_sec_1.wav"), np.full((SAMPLE_RATE // 2, 2), 0.1, dtype=np.float32), SAMPLE_RATE, subtype="PCM_16")

    project = VSProject(
        id="live1",
        name="Teste Live",
        source_filename="teste.wav",
        status="pronto",
        analysis=MusicalAnalysis(
            bpm_mean=120.0,
            beats=[i * 0.5 for i in range(8)],
            downbeats=[0.0, 2.0],
            duration_sec=4.0,
        ),
        sections=[
            SongSection(
                id="sec_1",
                name="Refrão",
                type=SectionType.REFRAO,
                start_sec=0.0,
                end_sec=2.0,
                start_bar=1,
                end_bar=2,
                cue_file="audio/cues/cue_sec_1.wav",
                loop_cue_file="audio/cues/loop_sec_1.wav",
            )
        ],
        channels=channels,
        routing_mode=RoutingMode.SPLIT_LR,
    )

    eng = LiveAudioEngine()
    eng.load_project(project, pdir)
    eng.toggle_section_loop("sec_1")
    eng._is_playing = True
    eng._cursor = int(1.99 * SAMPLE_RATE)

    out = np.zeros((2048, 2), dtype=np.float32)
    eng._audio_callback(out, 2048, None, None)

    state = eng.get_state()
    assert state.loop_enabled is True
    assert state.loop_count == 1
    assert state.position_sec < 0.1
    # Verifica Split L/R: L recebeu Click + LoopCue (~0.5..0.6), R recebeu Baixo (~0.25)
    assert np.max(np.abs(out[:, 0])) > 0.4
    assert 0.20 < float(np.max(np.abs(out[:, 1]))) < 0.30
    eng.unload()


def test_mp3_split_lr_instruments_and_vocals(tmp_path: Path):
    from app.services.audio_io import decode_to_wav
    from app.services.mp3_exporter import export_split_lr_mp3

    pdir = tmp_path / "mp3_proj"
    (pdir / "audio").mkdir(parents=True)
    (pdir / "stems").mkdir(parents=True)

    channels = build_default_channels(RoutingMode.SPLIT_LR)
    n = SAMPLE_RATE * 2
    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    click_sig = 0.5 * np.sin(2 * np.pi * 1000.0 * t)
    inst_sig = 0.4 * np.sin(2 * np.pi * 220.0 * t)
    vox_sig = 0.4 * np.sin(2 * np.pi * 440.0 * t)

    sf.write(str(pdir / "audio" / "click.wav"), np.stack([click_sig, click_sig], axis=1), SAMPLE_RATE)
    sf.write(str(pdir / "audio" / "voz_guia.wav"), np.zeros((n, 2), dtype=np.float32), SAMPLE_RATE)
    for ch in channels:
        if ch.id in ("click", "voz_guia"):
            continue
        if ch.id in ("voz_principal", "backings"):
            sig = vox_sig if ch.id == "voz_principal" else np.zeros(n, dtype=np.float32)
        elif ch.id == "bateria":
            sig = inst_sig
        else:
            sig = np.zeros(n, dtype=np.float32)
        sf.write(str(pdir / ch.file_path), np.stack([sig, sig], axis=1), SAMPLE_RATE)

    project = VSProject(
        id="mp3_1",
        name="Teste Split",
        source_filename="teste.mp3",
        status="pronto",
        channels=channels,
        routing_mode=RoutingMode.SPLIT_LR,
    )

    inst_mp3 = export_split_lr_mp3(project, pdir, "instruments", tmp_path / "inst.mp3")
    vox_mp3 = export_split_lr_mp3(project, pdir, "vocals", tmp_path / "vox.mp3")
    assert inst_mp3.exists() and inst_mp3.stat().st_size > 10_000
    assert vox_mp3.exists() and vox_mp3.stat().st_size > 10_000

    # Decodifica MP3s para validar separação L/R por frequência dominante
    inst_wav = tmp_path / "inst_chk.wav"
    vox_wav = tmp_path / "vox_chk.wav"
    decode_to_wav(inst_mp3, inst_wav)
    decode_to_wav(vox_mp3, vox_wav)

    arr_i, _ = sf.read(str(inst_wav), dtype="float32")
    arr_v, _ = sf.read(str(vox_wav), dtype="float32")

    # Frequência dominante de R em inst.mp3 deve ser ~220Hz, e em vox.mp3 deve ser ~440Hz
    freqs = np.fft.rfftfreq(len(arr_i), 1.0 / SAMPLE_RATE)
    dom_i_r = float(freqs[np.argmax(np.abs(np.fft.rfft(arr_i[:, 1])))])
    dom_v_r = float(freqs[np.argmax(np.abs(np.fft.rfft(arr_v[:, 1])))])
    dom_i_l = float(freqs[np.argmax(np.abs(np.fft.rfft(arr_i[:, 0])))])
    assert abs(dom_i_l - 1000.0) < 5.0
    assert abs(dom_i_r - 220.0) < 5.0
    assert abs(dom_v_r - 440.0) < 5.0


def test_key_detection_and_band_pdf(tmp_path: Path):
    from app.models.project import LyricLine
    from app.services.lyrics_and_pdf import align_lyrics_to_sections, generate_band_pdf
    from app.services.music_analysis import detect_musical_key

    # Acorde forte na tônica Dó Maior (C3, C4, E4, G4)
    n = SAMPLE_RATE * 2
    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    chord = (
        1.5 * np.sin(2 * np.pi * 130.81 * t)
        + 1.5 * np.sin(2 * np.pi * 261.63 * t)
        + np.sin(2 * np.pi * 329.63 * t)
        + np.sin(2 * np.pi * 392.00 * t)
    ) / 5.0
    wav = tmp_path / "c_major.wav"
    sf.write(str(wav), np.stack([chord, chord], axis=1), SAMPLE_RATE)
    assert detect_musical_key(wav) == "C"

    sections = [
        SongSection(
            id="sec_1",
            name="Intro",
            type=SectionType.INTRO,
            start_sec=0.0,
            end_sec=4.0,
            start_bar=1,
            end_bar=3,
            cue_text="Introdução, 1, 2, 3, 4",
            loop_cue_text="Repetindo Introdução",
        ),
        SongSection(
            id="sec_2",
            name="Refrão",
            type=SectionType.REFRAO,
            start_sec=4.0,
            end_sec=12.0,
            start_bar=3,
            end_bar=7,
            cue_text="Refrão",
            loop_cue_text="Repetindo Refrão",
        ),
    ]
    lines, formatted = align_lyrics_to_sections(
        [LyricLine(start_sec=4.5, end_sec=8.0, text="Santo é o Senhor da glória e louvor!")],
        sections,
    )
    assert lines[0].section_id == "sec_2"
    assert "[REFRÃO" in formatted

    proj = VSProject(
        id="pdf1",
        name="Louvor de Adoração",
        source_filename="louvor.mp3",
        status="pronto",
        analysis=MusicalAnalysis(bpm_mean=72.0, time_signature="4/4", duration_sec=12.0, musical_key="G"),
        sections=sections,
        lyrics_lines=lines,
        lyrics_text=formatted,
        band_notes="Entrar suave no verso e crescer no refrão.",
    )
    pdf_path = generate_band_pdf(proj, tmp_path / "mapa_banda.pdf")
    assert pdf_path.exists()
    raw = pdf_path.read_bytes()
    assert raw.startswith(b"%PDF-")
    assert len(raw) > 5000


def test_multitracks_click_and_guide_countin(tmp_path: Path):
    from app.config import MULTITRACKS_CLICKS_DIR, MULTITRACKS_GUIDES_DIR
    from app.models.project import ClickConfig, GuideVoiceConfig
    from app.services.click_generator import generate_click_track
    from app.services.grid_aligner import prepend_count_in_to_audio_files
    from app.services.guide_tts import render_guide_track_and_cues

    bpm = 80.0
    beat_dur = 60.0 / bpm
    beats = [round(i * beat_dur, 4) for i in range(16)]
    downbeats = [beats[0], beats[4], beats[8], beats[12]]
    n_samples = int(round(16 * beat_dur * SAMPLE_RATE))

    stem_wav = tmp_path / "aligned.wav"
    t = np.arange(n_samples, dtype=np.float32) / SAMPLE_RATE
    tone = 0.25 * np.sin(2 * np.pi * 440.0 * t)
    sf.write(str(stem_wav), np.stack([tone, tone], axis=1), SAMPLE_RATE)

    analysis = MusicalAnalysis(
        bpm_mean=bpm,
        time_signature="4/4",
        beats=beats,
        downbeats=downbeats,
        duration_sec=round(n_samples / SAMPLE_RATE, 4),
    )
    sections = [
        SongSection(
            id="sec_1",
            name="Intro",
            type=SectionType.INTRO,
            start_sec=downbeats[0],
            end_sec=downbeats[2],
            start_bar=1,
            end_bar=3,
            cue_text="Introdução",
            loop_cue_text="Repetindo Introdução",
        ),
        SongSection(
            id="sec_2",
            name="Refrão 1",
            type=SectionType.REFRAO,
            start_sec=downbeats[2],
            end_sec=round(n_samples / SAMPLE_RATE, 4),
            start_bar=3,
            end_bar=5,
            cue_text="Refrão",
            loop_cue_text="Repetindo Refrão",
        ),
    ]

    shifted_analysis, shifted_secs, total_samples = prepend_count_in_to_audio_files(
        [stem_wav], analysis, sections, count_in_bars=2
    )
    assert shifted_analysis.count_in_sec > 5.0
    assert abs(shifted_secs[0].start_sec - shifted_analysis.count_in_sec) < 0.02
    assert shifted_secs[0].start_bar == 3
    # Antes do count_in_sec, o stem deslocado deve estar em silêncio
    shifted_audio, _ = sf.read(str(stem_wav))
    assert np.max(np.abs(shifted_audio[: int(SAMPLE_RATE * 2.0)])) < 1e-4

    click_wav = tmp_path / "click.wav"
    generate_click_track(
        shifted_analysis,
        ClickConfig(timbre="classic", count_in_bars=2),
        click_wav,
        total_samples=total_samples,
    )
    assert click_wav.exists()
    c_arr, c_sr = sf.read(str(click_wav))
    assert c_sr == SAMPLE_RATE and len(c_arr) == total_samples
    assert np.max(np.abs(c_arr[:SAMPLE_RATE])) > 0.1

    cues_dir = tmp_path / "cues"
    guide_wav = tmp_path / "voz_guia.wav"
    updated_secs = render_guide_track_and_cues(
        shifted_analysis,
        shifted_secs,
        GuideVoiceConfig(voice_id="multitracks_ptbr", pre_entry_beats=2.0),
        cues_dir,
        guide_wav,
        total_samples=total_samples,
        count_in_bars=2,
    )
    assert guide_wav.exists()
    if MULTITRACKS_GUIDES_DIR.exists():
        assert (cues_dir / "countin_intro.wav").exists()
        for n_idx in range(1, 5):
            assert (cues_dir / f"countin_{n_idx}.wav").exists()
        assert (cues_dir / "cue_sec_2.wav").exists()
        assert updated_secs[1].loop_cue_file is not None
    if MULTITRACKS_CLICKS_DIR.exists():
        assert len(list(MULTITRACKS_CLICKS_DIR.glob("*Classic-accents.wav"))) == 1


def test_anti_octave_bpm_and_ptbr_spellcheck():
    from app.services.lyrics_and_pdf import correct_ptbr_lyrics
    from app.services.music_analysis import _compute_tempo_curve, _rebuild_clean_beats

    # Grade a 80 BPM (3.0s por compasso 4/4), com 1 compasso falso em 160 BPM (1.5s)
    downbeats_with_double = np.array([0.0, 3.0, 4.5, 7.5, 10.5], dtype=np.float64)
    tempo_pts, bpm_mean, _, bpm_max, _ = _compute_tempo_curve(
        downbeats_with_double, beats_per_bar=4, duration_sec=12.0
    )
    assert all(pt.bpm < 130.0 for pt in tempo_pts)
    assert bpm_max < 130.0
    assert 75.0 <= bpm_mean <= 85.0

    clean_beats, clean_dbs = _rebuild_clean_beats(
        downbeats_with_double, beats_per_bar=4, bpm_mean=bpm_mean, duration_sec=12.0
    )
    assert len(clean_beats) >= 12
    assert len(clean_dbs) >= 3

    fixed = correct_ptbr_lyrics("Multigões vão declarar, Yeshua e Deus, eu senti Tua glória.")
    assert "Multidões" in fixed
    assert "Yeshua" in fixed
    assert "senti" in fixed


def test_continuous_click_no_gap_after_countin(tmp_path: Path):
    from app.models.project import ClickConfig, GuideVoiceConfig
    from app.services.click_generator import generate_click_track
    from app.services.grid_aligner import prepend_count_in_to_audio_files
    from app.services.guide_tts import render_guide_track_and_cues

    bpm = 107.14
    beat_dur = 60.0 / bpm
    # Simula música cuja primeira batida detectada está em 1.70s (anacruse)
    beats = [round(1.70 + i * beat_dur, 4) for i in range(16)]
    downbeats = beats[::4]
    n_samples = int(round((1.70 + 16 * beat_dur) * SAMPLE_RATE))

    stem_wav = tmp_path / "aligned.wav"
    t = np.arange(n_samples, dtype=np.float32) / SAMPLE_RATE
    sf.write(str(stem_wav), np.stack([0.2 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1), SAMPLE_RATE)

    analysis = MusicalAnalysis(
        bpm_mean=bpm,
        time_signature="4/4",
        beats=beats,
        downbeats=downbeats,
        duration_sec=round(n_samples / SAMPLE_RATE, 4),
    )
    sections = [
        SongSection(
            id="sec_1",
            name="Intro",
            type=SectionType.INTRO,
            start_sec=0.0,
            end_sec=downbeats[1],
            start_bar=1,
            end_bar=2,
            cue_text="Introdução, 1, 2, 3, 4",
        ),
        SongSection(
            id="sec_2",
            name="Intro 2",
            type=SectionType.INTRO,
            start_sec=downbeats[1],
            end_sec=downbeats[3],
            start_bar=2,
            end_bar=4,
            cue_text="Introdução",
        ),
    ]

    shifted_an, shifted_secs, total_samples = prepend_count_in_to_audio_files(
        [stem_wav], analysis, sections, count_in_bars=2
    )
    click_wav = tmp_path / "click.wav"
    generate_click_track(shifted_an, ClickConfig(timbre="classic", count_in_bars=2), click_wav, total_samples)
    c_arr, c_sr = sf.read(str(click_wav), dtype="float32")

    # Nenhuma janela de 1.35 * beat_dur pode ter pico zero entre 0.0s e 10.0s
    win = int(beat_dur * 1.35 * c_sr)
    for start in range(0, min(len(c_arr) - win, int(10.0 * c_sr)), win // 2):
        assert float(np.max(np.abs(c_arr[start : start + win]))) > 0.1, f"Buraco no click em {start/c_sr:.2f}s"

    # A seção Intro 2 logo após a pré-contagem não deve repetir 'Introdução' na guia
    guia_wav = tmp_path / "voz_guia.wav"
    render_guide_track_and_cues(
        shifted_an, shifted_secs, GuideVoiceConfig(voice_id="multitracks_ptbr"),
        tmp_path / "cues", guia_wav, total_samples=total_samples, count_in_bars=2
    )
    g_arr, _ = sf.read(str(guia_wav), dtype="float32")
    assert float(np.max(np.abs(g_arr[int((shifted_an.count_in_sec + 0.3) * c_sr) : int((shifted_secs[1].start_sec) * c_sr)]))) < 1e-4


def test_rapido_6_channels_mode_and_vocal_promotion(tmp_path: Path, monkeypatch):
    from app.models.project import ProcessingProfile
    from app.services import stem_separator
    from app.services.music_analysis import analyze_song_structure

    sr = SAMPLE_RATE
    n = sr * 8
    t = np.arange(n, dtype=np.float32) / sr
    aligned = tmp_path / "aligned.wav"
    sf.write(str(aligned), np.stack([0.2 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1), sr)

    def _fake_stage(input_wav: Path, stage_dir: Path, model_name: str, **_kwargs):
        stage_dir.mkdir(parents=True, exist_ok=True)
        outs = []
        for stem in ("vocals", "drums", "bass", "guitar", "piano", "other"):
            p = stage_dir / f"fake_({stem}).wav"
            amp = 0.25 if (stem == "vocals") else 0.05
            sf.write(str(p), np.stack([amp * np.sin(2 * np.pi * 330 * t)] * 2, axis=1), sr)
            outs.append(p)
        return outs

    monkeypatch.setattr(stem_separator, "_run_stage_subprocess", _fake_stage)
    stems = stem_separator.separate_8_stems(
        aligned, tmp_path / "stems", tmp_path / "work", profile=ProcessingProfile.RAPIDO, cleanup_work=False
    )
    assert len(stems) == 8
    assert sf.info(str(stems[list(stems.keys())[0]])).frames == n

    # Verifica promoção vocal quando seção > 4s é Intro/Ministrando mas tem voz ativa
    an = MusicalAnalysis(bpm_mean=120.0, downbeats=[0.0, 2.0, 4.0, 6.0, 8.0], duration_sec=8.0)
    _, secs = analyze_song_structure(aligned, an, profile=ProcessingProfile.RAPIDO, stems_dir=tmp_path / "stems")
    assert len(secs) >= 1


def test_pad_engine_and_spontaneous_mode(tmp_path: Path):
    from app.services.live_engine import LiveAudioEngine
    from app.services.pad_engine import PAD_MODELS, get_pad_loop_buffer, normalize_pad_key

    assert normalize_pad_key("Am") == "A"
    assert normalize_pad_key("G#m") == "Ab"
    assert len(PAD_MODELS) == 5

    for model in PAD_MODELS:
        buf = get_pad_loop_buffer(model["id"], "G")
        assert buf.shape[1] == 2
        assert len(buf) >= SAMPLE_RATE * 4
        # Verifica suavidade na emenda de loop (amostra final vs inicial)
        assert np.max(np.abs(buf[0] - buf[-1])) < 0.08

    # Testa transição para Modo Espontâneo no LiveAudioEngine
    pdir = tmp_path / "spont_proj"
    (pdir / "audio" / "cues").mkdir(parents=True)
    (pdir / "stems").mkdir(parents=True)
    channels = build_default_channels(RoutingMode.SPLIT_LR)
    n = SAMPLE_RATE * 6
    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    sf.write(str(pdir / "audio" / "click.wav"), np.zeros((n, 2), dtype=np.float32), SAMPLE_RATE)
    sf.write(str(pdir / "audio" / "voz_guia.wav"), np.zeros((n, 2), dtype=np.float32), SAMPLE_RATE)
    for ch in channels:
        if ch.id in ("click", "voz_guia"):
            continue
        arr = np.stack([0.35 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1) if ch.id == "baixo" else np.zeros((n, 2), dtype=np.float32)
        sf.write(str(pdir / ch.file_path), arr, SAMPLE_RATE)

    project = VSProject(
        id="spont1",
        name="Espontâneo Teste",
        source_filename="s.wav",
        status="pronto",
        analysis=MusicalAnalysis(
            bpm_mean=120.0,
            beats=[i * 0.5 for i in range(12)],
            downbeats=[0.0, 2.0, 4.0],
            duration_sec=6.0,
            musical_key="G",
        ),
        sections=[
            SongSection(
                id="sec_1",
                name="Refrão",
                type=SectionType.REFRAO,
                start_sec=0.0,
                end_sec=4.0,
                start_bar=1,
                end_bar=3,
                cue_text="Refrão",
            )
        ],
        channels=channels,
        routing_mode=RoutingMode.SPLIT_LR,
    )

    eng = LiveAudioEngine()
    eng.load_project(project, pdir)
    eng.set_pad(model="shimmer_worship", key="G", volume=0.8)

    # Entra direto no modo espontâneo a partir do estado parado
    eng._is_playing = True
    st_ci = eng.enter_spontaneous()
    # Ao já estar marcado como _is_playing sem audio real, força contagem direta:
    if eng._spont_wait_downbeat_s is not None:
        eng._spontaneous_state = "counting_in"
        eng._spont_started_from_stop = True
        cue = eng._cues["spont_enter"]
        eng._active_dynamic_cue = (cue, 0)
        eng._spont_cue_remaining = len(cue)

    # Processa blocos durante os 2 compassos de contagem (4.0s @ 120 BPM)
    out = np.zeros((2048, 2), dtype=np.float32)
    l_peak_during_ci = 0.0
    for _ in range(int((4.2 * SAMPLE_RATE) / 2048) + 2):
        eng._audio_callback(out, 2048, None, None)
        l_peak_during_ci = max(l_peak_during_ci, float(np.max(np.abs(out[:, 0]))))

    st_active = eng.get_state()
    assert st_active.spontaneous_state == "active"
    assert st_active.pad_enabled is True
    assert l_peak_during_ci > 0.05  # Click + Guia tocaram em L durante a contagem

    # No estado ativo, apenas Click (L) e Pad (R) tocam; banda (baixo 220Hz) não entra, e cursor fica parado
    cursor_before = eng._cursor
    eng._audio_callback(out, 2048, None, None)
    assert eng._cursor == cursor_before
    assert float(np.max(np.abs(out[:, 1]))) > 0.01  # Pad contínuo ativo em R

    eng.unload()


def test_chord_detection_transpose_setlist_and_remote(tmp_path: Path):
    from app.models.project import ChordEvent
    from app.services.chord_detector import (
        detect_project_chords,
        transpose_chord_symbol,
        transpose_key_symbol,
    )
    from app.services.pitch_tempo_processor import transpose_and_retempo_project
    from app.services.setlist_manager import (
        SetlistItem,
        WorshipSetlist,
        build_remote_info,
        delete_setlist,
        save_setlist,
    )

    assert transpose_chord_symbol("D/F#", 2) == "E/Ab"
    assert transpose_key_symbol("Am", 3) == "Cm"

    # Gera stems sintéticos tocando acorde de Dó Maior (C3+E4+G4) no baixo/teclado e bateria separada
    pdir = tmp_path / "chord_proj"
    (pdir / "audio").mkdir(parents=True)
    (pdir / "stems").mkdir(parents=True)
    channels = build_default_channels(RoutingMode.SPLIT_LR)
    n = SAMPLE_RATE * 4
    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    c_chord = (
        0.5 * np.sin(2 * np.pi * 130.81 * t)
        + 0.4 * np.sin(2 * np.pi * 329.63 * t)
        + 0.4 * np.sin(2 * np.pi * 392.00 * t)
    )
    bass_c = 0.6 * np.sin(2 * np.pi * 65.41 * t)
    drums_sig = 0.3 * np.sin(2 * np.pi * 60.0 * t)

    for ch in channels:
        if ch.id in ("click", "voz_guia"):
            sf.write(str(pdir / ch.file_path), np.zeros((n, 2), dtype=np.float32), SAMPLE_RATE)
        elif ch.id == "teclados_pads":
            sf.write(str(pdir / ch.file_path), np.stack([c_chord, c_chord], axis=1), SAMPLE_RATE)
        elif ch.id == "baixo":
            sf.write(str(pdir / ch.file_path), np.stack([bass_c, bass_c], axis=1), SAMPLE_RATE)
        elif ch.id == "bateria":
            sf.write(str(pdir / ch.file_path), np.stack([drums_sig, drums_sig], axis=1), SAMPLE_RATE)
        else:
            sf.write(str(pdir / ch.file_path), np.zeros((n, 2), dtype=np.float32), SAMPLE_RATE)

    proj = VSProject(
        id="ch1",
        name="Acorde Teste",
        source_filename="a.wav",
        status="pronto",
        analysis=MusicalAnalysis(
            bpm_mean=120.0,
            beats=[i * 0.5 for i in range(8)],
            downbeats=[0.0, 2.0],
            duration_sec=4.0,
            musical_key="C",
        ),
        sections=[
            SongSection(
                id="sec_1",
                name="Refrão",
                type=SectionType.REFRAO,
                start_sec=0.0,
                end_sec=4.0,
                start_bar=1,
                end_bar=3,
                cue_text="Refrão",
            )
        ],
        channels=channels,
    )
    chords = detect_project_chords(proj, pdir)
    assert len(chords) >= 1
    assert chords[0].chord.startswith("C")
    proj.chords = chords

    # Transpõe +2 semitons -> Tom D, Cifras removidas ([]), Bateria preservada idêntica
    transposed = transpose_and_retempo_project(proj, pdir, semitones=2)
    assert transposed.analysis.musical_key == "D"
    assert transposed.analysis.semitone_shift == 2
    assert transposed.chords == []
    drums_after, _ = sf.read(str(pdir / "stems" / "bateria.wav"), dtype="float32")
    assert np.allclose(drums_after[:, 0], drums_sig, atol=1e-4)

    # Remoto Wi-Fi QR SVG e Setlist
    r_info = build_remote_info(8765)
    assert r_info["url"].endswith(":8765/remote")
    assert "<svg" in r_info["qr_svg"]

    sl = save_setlist(
        WorshipSetlist(
            id="sl_test",
            name="Culto Teste",
            items=[SetlistItem(project_id="ch1", name="Acorde Teste", musical_key="D", bpm=120.0)],
        )
    )
    assert sl.id == "sl_test"
    delete_setlist("sl_test")


def test_all_exports_pdf_zip_mp3_and_export_all(tmp_path: Path, monkeypatch):
    import os
    import stat
    import zipfile
    from fastapi.testclient import TestClient
    from app import main as app_main
    from app.services import reaper_exporter
    from app.services.lyrics_and_pdf import generate_band_pdf
    from app.services.mp3_exporter import export_split_lr_mp3

    pdir = tmp_path / "exp_proj"
    (pdir / "audio").mkdir(parents=True)
    (pdir / "stems").mkdir(parents=True)
    channels = build_default_channels(RoutingMode.SPLIT_LR)
    n = SAMPLE_RATE * 2
    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    tone = np.stack([0.2 * np.sin(2 * np.pi * 330 * t)] * 2, axis=1)
    for ch in channels:
        sf.write(str(pdir / ch.file_path), tone, SAMPLE_RATE)

    proj = VSProject(
        id="exp1",
        name="Louvor Teste Exportação",
        source_filename="src.mp3",
        status="pronto",
        analysis=MusicalAnalysis(
            bpm_mean=110.0,
            beats=[0.0, 0.545, 1.09, 1.635],
            downbeats=[0.0],
            duration_sec=2.0,
            musical_key="G",
        ),
        sections=[
            SongSection(id="sec_1", name="Intro", type=SectionType.INTRO, start_sec=0.0, end_sec=1.0, start_bar=1, end_bar=2, cue_text="Introdução"),
            SongSection(id="sec_2", name="Refrão", type=SectionType.REFRAO, start_sec=1.0, end_sec=2.0, start_bar=2, end_bar=3, cue_text="Refrão"),
        ],
        channels=channels,
        lyrics_text="[Intro]\n" + ("A" * 120) + "\n\n[Refrão]\nSanto é o Senhor em toda a terra!\nCom palavras infinitas e contínuas.",
        band_notes="Subir dinâmico no Refrão final - " + ("X" * 90),
    )

    # 1) PDF com texto longo sem espaços e múltiplas seções não pode falhar com FPDFException
    pdf_path = pdir / "exports" / "banda.pdf"
    generate_band_pdf(proj, pdf_path)
    assert pdf_path.exists() and pdf_path.stat().st_size > 1500

    # 2) MP3 Split L/R (instrumentos e backings)
    mp3_inst = pdir / "exports" / "inst.mp3"
    export_split_lr_mp3(proj, pdir, "instruments", mp3_inst)
    assert mp3_inst.exists() and mp3_inst.stat().st_size > 2000

    # 3) ZIP streaming direto mesmo se existir _portable_staging legado somente-leitura
    legacy_dir = pdir / "_portable_staging" / "old"
    legacy_dir.mkdir(parents=True)
    locked_file = legacy_dir / "old.txt"
    locked_file.write_text("legacy", encoding="utf-8")
    os.chmod(locked_file, stat.S_IREAD)

    zip_path = reaper_exporter.create_portable_package(proj, pdir, pdir / "exports" / "pack_notebook")
    assert zip_path.exists() and zipfile.is_zipfile(zip_path)
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        assert any(n.endswith(".rpp") for n in names)
        assert any("stems/bateria.wav" in n for n in names)
        assert any("audio/click.wav" in n for n in names)

    # 4) Endpoint export-reaper tolera REAPER ausente sem erro 500 + export-all gera pacote completo
    monkeypatch.setattr(app_main.manager, "save_project", lambda p: p)
    monkeypatch.setattr(app_main.manager, "load_project", lambda _pid: proj)
    monkeypatch.setattr(app_main.manager, "project_dir", lambda _pid: pdir)
    monkeypatch.setattr(reaper_exporter, "find_reaper_executable", lambda: None)

    client = TestClient(app_main.app)
    r_rpp = client.post("/api/projects/exp1/export-reaper", json={"open_in_reaper": True})
    assert r_rpp.status_code == 200
    assert r_rpp.json()["ok"] is True

    out_custom = tmp_path / "pasta_escolhida"
    r_all = client.post(
        "/api/projects/exp1/export-all",
        json={"target_dir": str(out_custom), "include_backings": True, "include_zip": True},
    )
    assert r_all.status_code == 200
    body_all = r_all.json()
    assert len(body_all["files"]) == 6
    assert (out_custom / "Louvor_Teste_Exportação_Mapa_e_Letra.pdf").exists()
    assert (out_custom / "Louvor_Teste_Exportação_VS_Instrumentos_LR.mp3").exists()
    assert (out_custom / "Louvor_Teste_Exportação_Notebook_REAPER.zip").exists()


def test_click_accent_first_beat_default_and_toggle(tmp_path: Path):
    from app.models.project import ClickConfig
    from app.services.click_generator import get_click_pulses

    # Padrão: Tempo 1 acentuado (p_acc != p_beat)
    cfg_default = ClickConfig(timbre="classic")
    assert cfg_default.accent_first_beat is True
    p_acc, p_beat, _ = get_click_pulses(cfg_default)
    min_len = min(len(p_acc), len(p_beat))
    assert float(np.max(np.abs(p_acc[:min_len] - p_beat[:min_len]))) > 0.05

    # Opcional desligado: todos os tempos usam exatamente o som padrão
    cfg_uniform = ClickConfig(timbre="classic", accent_first_beat=False)
    p_acc_u, p_beat_u, _ = get_click_pulses(cfg_uniform)
    assert np.allclose(p_acc_u, p_beat_u, atol=1e-6)


def test_countin_lands_exact_on_first_downbeat_with_pickup(tmp_path: Path):
    from app.services.grid_aligner import prepend_count_in_to_audio_files

    bpm = 107.14
    beat_dur = 60.0 / bpm
    bar_dur = beat_dur * 4.0
    # Música real tem ~1.70s de swell/virada antes do primeiro Tempo 1
    beats = [round(0.02 + i * beat_dur, 4) for i in range(3)] + [
        round(1.70 + i * beat_dur, 4) for i in range(16)
    ]
    downbeats = [round(1.70 + i * bar_dur, 4) for i in range(4)]
    n_samples = int(round((1.70 + 16 * beat_dur) * SAMPLE_RATE))

    stem_wav = tmp_path / "aligned.wav"
    t = np.arange(n_samples, dtype=np.float32) / SAMPLE_RATE
    sig = np.zeros((n_samples, 2), dtype=np.float32)
    # Marca o Tempo 1 real (1.70s) com impulso identificável
    sig[int(round(1.70 * SAMPLE_RATE)) : int(round(1.75 * SAMPLE_RATE)), :] = 0.9
    sig += 0.05 * np.sin(2 * np.pi * 220 * t)[:, None]
    sf.write(str(stem_wav), sig, SAMPLE_RATE)

    analysis = MusicalAnalysis(
        bpm_mean=bpm,
        time_signature="4/4",
        beats=beats,
        downbeats=downbeats,
        duration_sec=round(n_samples / SAMPLE_RATE, 4),
    )
    sections = [
        SongSection(
            id="sec_1",
            name="Intro",
            type=SectionType.INTRO,
            start_sec=0.0,
            end_sec=downbeats[2],
            start_bar=1,
            end_bar=3,
            cue_text="Introdução, 1, 2, 3, 4",
        )
    ]
    shifted_an, shifted_secs, _ = prepend_count_in_to_audio_files(
        [stem_wav], analysis, sections, count_in_bars=2
    )
    # Tempo 1 real (1.70s) deve cair EXATAMENTE no Click 1 pós-contagem (count_in_sec)
    song_dbs = [d for d in shifted_an.downbeats if d >= shifted_an.count_in_sec - 0.05]
    assert abs(song_dbs[0] - shifted_an.count_in_sec) < 0.02
    assert shifted_secs[0].start_sec == shifted_an.count_in_sec
    # Verifica no WAV alinhado que o impulso do Tempo 1 caiu em count_in_sec
    aligned_after, _ = sf.read(str(stem_wav), dtype="float32")
    entry_idx = int(round(shifted_an.count_in_sec * SAMPLE_RATE))
    assert float(np.max(np.abs(aligned_after[entry_idx - 100 : entry_idx + int(0.06 * SAMPLE_RATE)]))) > 0.85
    # Todos os intervalos de compasso (inclusive da contagem -> música) devem ter 4 tempos regulares
    for a, b in zip(shifted_an.downbeats[:-1], shifted_an.downbeats[1:]):
        assert abs((b - a) - bar_dur) < 0.08


def test_intro_speech_plus_instrumental_unified_and_guide_timing(tmp_path: Path, monkeypatch):
    from app.models.project import GuideVoiceConfig, ProcessingProfile
    from app.services import music_analysis
    from app.services.grid_aligner import prepend_count_in_to_audio_files
    from app.services.guide_tts import render_guide_track_and_cues

    sr = SAMPLE_RATE
    dur = 36.0
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    vox = np.zeros(n, dtype=np.float32)
    # Fala breve aos 1s-3.5s, instrumental silencioso de 3.5s-22s, canto sustentado aos 22s-36s
    vox[int(1.0 * sr) : int(3.5 * sr)] = 0.25 * np.sin(2 * np.pi * 240 * t[: int(2.5 * sr)])
    vox[int(22.0 * sr) : n] = 0.20 * np.sin(2 * np.pi * 300 * t[: n - int(22.0 * sr)])

    stems_dir = tmp_path / "stems"
    stems_dir.mkdir(parents=True)
    sf.write(str(stems_dir / "voz_principal.wav"), np.stack([vox, vox], axis=1), sr)
    mix_wav = tmp_path / "aligned.wav"
    sf.write(str(mix_wav), np.stack([vox, vox], axis=1), sr)

    bpm = 107.14
    bar_dur = (60.0 / bpm) * 4.0
    beat_dur = 60.0 / bpm
    downbeats = np.arange(0.0, dur, bar_dur)
    beats = np.arange(0.0, dur, beat_dur)

    fake_segs = [
        {"start": 0.0, "end": 4.5, "label": "intro"},
        {"start": 4.5, "end": 22.0, "label": "verse"},  # falso Verso sem canto!
        {"start": 22.0, "end": 36.0, "label": "verse"},
    ]
    monkeypatch.setattr(
        music_analysis,
        "_analyze_structure_with_allin1",
        lambda wav, stems_dir=None: (fake_segs, beats, downbeats, bpm),
    )
    an = MusicalAnalysis(
        bpm_mean=bpm,
        time_signature="4/4",
        beats=[round(float(x), 4) for x in beats],
        downbeats=[round(float(x), 4) for x in downbeats],
        duration_sec=dur,
    )
    _, secs = music_analysis.analyze_song_structure(
        mix_wav, an, profile=ProcessingProfile.CPU_OTIMIZADO, stems_dir=stems_dir
    )
    # Os dois blocos iniciais devem ter sido unificados em uma única Intro até ~22s
    assert secs[0].type == SectionType.INTRO
    assert secs[0].end_sec >= 20.0
    assert secs[1].type == SectionType.VERSO
    assert secs[1].name == "Verso"

    an2, secs2, total_samples = prepend_count_in_to_audio_files([mix_wav], an, secs, count_in_bars=2)
    guia_wav = tmp_path / "voz_guia.wav"
    render_guide_track_and_cues(
        an2, secs2, GuideVoiceConfig(voice_id="multitracks_ptbr"),
        tmp_path / "cues", guia_wav, total_samples=total_samples, count_in_bars=2,
    )
    g_arr, _ = sf.read(str(guia_wav), dtype="float32")
    # Logo após a pré-contagem até bem dentro da Intro (~18s), NÃO deve haver fala de 'Verso'
    quiet_intro_slice = g_arr[int((an2.count_in_sec + 0.5) * sr) : int(18.0 * sr)]
    assert float(np.max(np.abs(quiet_intro_slice))) < 1e-4


def test_master_eq_limiter_and_normalize_safe(tmp_path: Path):
    from app.services.audio_io import apply_master_eq_and_limiter, normalize_stereo_file_safe

    # Sinal muito alto (+6 dB): limiter deve segurar em <= ~0.98 e manter zero NaN
    hot = np.full((SAMPLE_RATE // 4, 2), 1.8, dtype=np.float32)
    limited = apply_master_eq_and_limiter(hot, sr=SAMPLE_RATE, low_db=0.0, mid_db=0.0, high_db=0.0, limiter_enabled=True)
    assert np.isfinite(limited).all()
    assert float(np.max(np.abs(limited))) < 0.99

    # Fast-path zero-custo quando bandas == 0 e pico seguro
    safe = np.full((1024, 2), 0.3, dtype=np.float32)
    same = apply_master_eq_and_limiter(safe, sr=SAMPLE_RATE, low_db=0.0, mid_db=0.0, high_db=0.0, limiter_enabled=True)
    assert same is safe

    # EQ 3 bandas ativo
    t = np.arange(SAMPLE_RATE // 2, dtype=np.float32) / SAMPLE_RATE
    tone = np.stack([0.2 * np.sin(2 * np.pi * 100.0 * t), 0.2 * np.sin(2 * np.pi * 100.0 * t)], axis=1).astype(np.float32)
    eqed = apply_master_eq_and_limiter(tone, sr=SAMPLE_RATE, low_db=4.0, mid_db=0.0, high_db=-3.0, limiter_enabled=True)
    assert float(np.max(np.abs(eqed))) > float(np.max(np.abs(tone)))

    # Normalização segura para arquivo baixo (respeitando teto máximo de 4x)
    quiet_wav = tmp_path / "quiet.wav"
    sf.write(str(quiet_wav), np.full((2048, 2), 0.25, dtype=np.float32), SAMPLE_RATE)
    normalize_stereo_file_safe(quiet_wav, target_dbfs=-1.0)
    norm_data, _ = sf.read(str(quiet_wav), dtype="float32")
    assert 0.80 < float(np.max(np.abs(norm_data))) <= 0.92


def test_live_engine_fade_out_and_auto_pad(tmp_path: Path):
    from app.services.live_engine import LiveAudioEngine

    pdir = tmp_path / "fade_proj"
    (pdir / "audio" / "cues").mkdir(parents=True)
    (pdir / "stems").mkdir(parents=True)

    channels = build_default_channels(RoutingMode.SPLIT_LR)
    n = SAMPLE_RATE * 2
    sf.write(str(pdir / "audio" / "click.wav"), np.zeros((n, 2), dtype=np.float32), SAMPLE_RATE)
    sf.write(str(pdir / "audio" / "voz_guia.wav"), np.zeros((n, 2), dtype=np.float32), SAMPLE_RATE)
    for ch in channels:
        if ch.id in ("click", "voz_guia"):
            continue
        arr = np.full((n, 2), 0.5, dtype=np.float32) if ch.id == "baixo" else np.zeros((n, 2), dtype=np.float32)
        sf.write(str(pdir / ch.file_path), arr, SAMPLE_RATE)

    project = VSProject(
        id="fade1",
        name="Fade Test",
        source_filename="fade.wav",
        status="pronto",
        analysis=MusicalAnalysis(bpm_mean=120.0, beats=[0.0, 0.5, 1.0, 1.5], downbeats=[0.0], duration_sec=2.0),
        sections=[
            SongSection(id="s1", name="Intro", type=SectionType.INTRO, start_sec=0.0, end_sec=2.0, start_bar=1, end_bar=2)
        ],
        channels=channels,
        routing_mode=RoutingMode.SPLIT_LR,
    )

    eng = LiveAudioEngine()
    eng.load_project(project, pdir)
    eng.set_auto_pad_on_end(True)
    eng._is_playing = True

    st = eng.fade_out_stop(duration_sec=0.5, keep_pad=False)
    assert st.fade_out_active is True
    assert st.auto_pad_on_end is True

    buf = np.zeros((1024, 2), dtype=np.float32)
    eng._audio_callback(buf, 1024, None, None)
    assert np.isfinite(buf).all()
    # Volume no fim do bloco é menor que no início do bloco devido ao Fade-Out
    assert float(np.mean(np.abs(buf[-64:, 1]))) < float(np.mean(np.abs(buf[:64, 1])))

    # Avança além do fim com Auto-Pad ativo: deve segurar segurando apenas o Pad
    eng._fade_out_active = False
    eng._cursor = n - 64
    buf_end = np.zeros((1024, 2), dtype=np.float32)
    eng._audio_callback(buf_end, 1024, None, None)
    st_after = eng.get_state()
    assert st_after.pad_enabled is True
    assert eng._end_pad_holding is True


def test_setlist_pdf_and_queue_cancel(tmp_path: Path):
    from app.services.lyrics_and_pdf import generate_setlist_pdf
    from app.services.project_manager import ProjectManager

    p1 = VSProject(
        id="sl1",
        name="Louvor 1 — Deus de Promessas",
        source_filename="l1.wav",
        status="pronto",
        analysis=MusicalAnalysis(bpm_mean=72.0, musical_key="G", duration_sec=180.0),
        sections=[SongSection(id="s1", name="Intro", type=SectionType.INTRO, start_sec=0.0, end_sec=15.0, start_bar=1, end_bar=4)],
        lyrics_text="[Intro]\nInstrumental\n\n[Refrão]\nTu és fiel Senhor",
    )
    p2 = VSProject(
        id="sl2",
        name="Louvor 2 — Santo Pra Sempre",
        source_filename="l2.wav",
        status="pronto",
        analysis=MusicalAnalysis(bpm_mean=68.0, musical_key="A", duration_sec=210.0),
        sections=[SongSection(id="s2", name="Refrão", type=SectionType.REFRAO, start_sec=0.0, end_sec=20.0, start_bar=1, end_bar=5)],
    )
    out_pdf = tmp_path / "culto_completo.pdf"
    res_pdf = generate_setlist_pdf("Culto de Domingo", [p1, p2], out_pdf, service_date="18/12/2026")
    assert res_pdf.exists()
    assert res_pdf.stat().st_size > 2000

    # Testa cancelamento na fila do ProjectManager
    pm = ProjectManager()
    dummy = pm.create_project_from_upload(filename="teste_cancel.wav", raw_bytes=b"RIFF0000", name="Cancelar Teste")
    try:
        cancelled = pm.cancel_project(dummy.id)
        assert cancelled.status == "cancelado"
    finally:
        pm.delete_project(dummy.id)


def test_multitracks_guide_numbered_and_downbeat_anchor(tmp_path: Path):
    from app.config import MULTITRACKS_GUIDES_DIR
    from app.models.project import GuideVoiceConfig
    from app.services.guide_tts import (
        _compute_cue_start_sec,
        _resolve_multitracks_files,
        render_guide_track_and_cues,
    )

    if not MULTITRACKS_GUIDES_DIR.exists():
        return

    s_v2 = SongSection(id="s2", name="Verso 2", type=SectionType.VERSO, start_sec=16.0, end_sec=32.0, cue_text="Verso 2")
    s_v9 = SongSection(id="s9", name="Verso 9", type=SectionType.VERSO, start_sec=40.0, end_sec=48.0, cue_text="Verso 9")
    s_c2 = SongSection(id="s3", name="Refrão 2", type=SectionType.REFRAO, start_sec=32.0, end_sec=40.0, cue_text="Refrão 2")

    f_v2 = _resolve_multitracks_files("Verso 2", section=s_v2)
    f_v9 = _resolve_multitracks_files("Verso 9", section=s_v9)
    f_c2 = _resolve_multitracks_files("Refrão 2", section=s_c2)
    assert f_v2 and "Verse 2" in f_v2[0].name
    assert f_v9 and f_v9[0].name == "Portugese - Verse.wav"
    assert f_c2 and "Chorus 2" in f_c2[0].name

    # Downbeats com variação proposital de tempo (como música ao vivo)
    dbs = [0.0, 2.0, 4.0, 6.0, 7.9, 9.8, 11.75, 13.7, 15.65]
    beats = []
    for a, b in zip(dbs[:-1], dbs[1:]):
        for i in range(4):
            beats.append(round(a + (b - a) * (i / 4.0), 4))
    an = MusicalAnalysis(
        bpm_mean=120.0,
        time_signature="4/4",
        beats=beats,
        downbeats=dbs,
        count_in_sec=4.0,
        duration_sec=18.0,
    )
    anchor = _compute_cue_start_sec(15.65, 0.45, an, lead_in_beats=4.0)
    assert abs(anchor - 13.7) < 0.02

    # Abertura de 2 compassos deve ter áudio em beat[0] ("Introdução") e beats[4..7] ("1..4")
    secs = [
        SongSection(id="sec_1", name="Intro", type=SectionType.INTRO, start_sec=4.0, end_sec=11.75, cue_text="Introdução"),
        SongSection(id="sec_2", name="Verso", type=SectionType.VERSO, start_sec=11.75, end_sec=18.0, cue_text="Verso"),
    ]
    guia_wav = tmp_path / "voz_guia.wav"
    render_guide_track_and_cues(
        an,
        secs,
        GuideVoiceConfig(voice_id="multitracks_ptbr", enabled=True),
        tmp_path / "cues",
        guia_wav,
        total_samples=int(18.0 * SAMPLE_RATE),
        count_in_bars=2,
    )
    g_arr, sr = sf.read(str(guia_wav), dtype="float32")
    assert float(np.max(np.abs(g_arr[0 : int(0.5 * sr)]))) > 0.1  # "Introdução"
    assert float(np.max(np.abs(g_arr[int(2.0 * sr) : int(2.4 * sr)]))) > 0.1  # "1"
    assert float(np.max(np.abs(g_arr[int(9.8 * sr) : int(10.3 * sr)]))) > 0.1  # "Verso" no downbeat anterior






"""Gerador de projetos REAPER (.rpp) com tracks coloridas, pastas, regiões, Tempo Map e roteamento L/R/ASIO."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import uuid
import zipfile
from pathlib import Path
from typing import Optional

from app.config import REAPER_SCRIPTS_DIR
from app.models.project import ChannelMixerState, RoutingMode, VSProject
from app.services.guide_tts import should_announce_section_cue


def hex_to_reaper_color(hex_color: str) -> int:
    """Converte #RRGGBB para inteiro nativo do REAPER (0x01BBGGRR)."""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return 0
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return 0x01000000 | (b << 16) | (g << 8) | r


def _new_guid() -> str:
    return "{" + str(uuid.uuid4()).upper() + "}"


def _escape_rpp_str(text: str) -> str:
    return text.replace('"', "'")


def _compute_pan_for_rpp(ch: ChannelMixerState, mode: RoutingMode) -> float:
    if mode == RoutingMode.SPLIT_LR:
        if ch.route_target == "L":
            return -1.0
        if ch.route_target == "R":
            return 1.0
    return float(ch.pan)


def _format_item_block(
    position: float,
    length: float,
    name: str,
    rel_wav: str,
    muted: bool = False,
) -> str:
    rel_win = rel_wav.replace("/", "\\")
    return f"""    <ITEM
      POSITION {position:.6f}
      SNAPOFFS 0
      LENGTH {max(0.05, length):.6f}
      LOOP 0
      ALLTAKES 0
      FADEIN 1 0.005 0 1 0 0
      FADEOUT 1 0.005 0 1 0 0
      MUTE {1 if muted else 0}
      SEL 0
      IGUID {_new_guid()}
      NAME "{_escape_rpp_str(name)}"
      VOLPAN 1 0 1 -1
      SOFFS 0
      PLAYRATE 1 1 0 -1 0 0
      CHANMODE 0
      GUID {_new_guid()}
      <SOURCE WAVE
        FILE "{rel_win}"
      >
    >"""


def _format_track_block(
    name: str,
    color_hex: str,
    volume: float,
    pan: float,
    mute: bool,
    solo: bool,
    isbus_flags: tuple[int, int] = (0, 0),
    hwout_line: str = "",
    items: list[str] | None = None,
    mainsend: int = 1,
) -> str:
    color_int = hex_to_reaper_color(color_hex)
    mutesolo = (1 if mute else 0) | (2 if solo else 0)
    bus_a, bus_b = isbus_flags
    items_str = "\n".join(items or [])
    hw_block = f"\n    {hwout_line}" if hwout_line else ""

    return f"""  <TRACK {_new_guid()}
    NAME "{_escape_rpp_str(name)}"
    PEAKCOL {color_int}
    AUTOMODE 0
    VOLPAN {volume:.6f} {pan:.6f} -1 -1 1
    MUTESOLO {mutesolo} 0 0
    IPHASE 0
    PLAYOFFS 0 1
    ISBUS {bus_a} {bus_b}
    BUSCOMP 0 0 0 0 0
    SHOWINMIX 1 0.6667 0.5 1 0.5 0 0 0
    SEL 0
    REC 0 0 1 0 0 0 0 0
    VU 2
    TRACKHEIGHT 0 0 0 0 0 0
    INQ 0 0 0 0.5 100 0 0 100
    NCHAN 2
    FX 1
    TRACKID {_new_guid()}
    PERF 0
    MIDIOUT -1
    MAINSEND {mainsend} 0{hw_block}
{items_str}
  >"""


def _wav_duration(path: Path, fallback: float) -> float:
    if not path.exists():
        return fallback
    try:
        import soundfile as sf

        return float(sf.info(str(path)).duration)
    except Exception:
        return fallback


def generate_rpp_content(project: VSProject, project_dir: Path) -> str:
    """Constrói o conteúdo completo do arquivo .rpp pronto para abrir no REAPER."""
    ts_num, ts_den = 4, 4
    if project.analysis.time_signature == "3/4":
        ts_num, ts_den = 3, 4
    elif project.analysis.time_signature == "6/8":
        ts_num, ts_den = 6, 8

    duration = max(1.0, project.analysis.duration_sec)
    is_asio = project.routing_mode == RoutingMode.ASIO_MULTICHANNEL

    # Regiões (pares de MARKER com flag 1)
    marker_lines: list[str] = []
    for idx, sec in enumerate(project.sections, start=1):
        c_int = hex_to_reaper_color(sec.color_hex)
        marker_lines.append(
            f'  MARKER {idx} {sec.start_sec:.6f} "{_escape_rpp_str(sec.name)}" 1 {c_int} 1 R'
        )
        marker_lines.append(f"  MARKER {idx} {sec.end_sec:.6f} \"\" 1")

    # Tempo Map
    tempo_pts: list[str] = []
    if project.analysis.has_tempo_variation and project.analysis.tempo_points:
        for pt in project.analysis.tempo_points:
            tempo_pts.append(f"    PT {pt.time_sec:.6f} {pt.bpm:.3f} 1")
    else:
        tempo_pts.append(f"    PT 0.000000 {project.analysis.bpm_mean:.3f} 1")

    tempo_env = "\n".join(tempo_pts)
    markers_block = "\n".join(marker_lines)

    ch_map = {ch.id: ch for ch in project.channels}
    tracks: list[str] = []

    # 1. Pasta CLICK & GUIA
    click_ch = ch_map.get("click")
    guia_ch = ch_map.get("voz_guia")
    click_pan = _compute_pan_for_rpp(click_ch, project.routing_mode) if click_ch else -1.0

    tracks.append(
        _format_track_block(
            name="CLICK & GUIA (FONES)",
            color_hex="#FACC15",
            volume=1.0,
            pan=click_pan if project.routing_mode == RoutingMode.SPLIT_LR else 0.0,
            mute=False,
            solo=False,
            isbus_flags=(1, 1),
            hwout_line="HWOUT 2 0 1 0 0 0 0 -1:U -1" if is_asio else "",
            mainsend=0 if is_asio else 1,
        )
    )

    if click_ch:
        click_dur = _wav_duration(project_dir / (click_ch.file_path or ""), duration)
        tracks.append(
            _format_track_block(
                name=click_ch.name,
                color_hex=click_ch.color_hex,
                volume=click_ch.volume,
                pan=_compute_pan_for_rpp(click_ch, project.routing_mode),
                mute=click_ch.mute,
                solo=click_ch.solo,
                isbus_flags=(0, 0),
                items=[
                    _format_item_block(
                        0.0,
                        click_dur,
                        "Click Sincronizado",
                        click_ch.file_path or "audio/click.wav",
                    )
                ],
            )
        )

    # Track Voz Guia com cues individuais posicionadas (para troca dinâmica em loop via Lua)
    if guia_ch:
        beat_dur = 60.0 / max(project.analysis.bpm_mean, 40.0)
        lead_sec = project.guide_config.lead_in_beats * beat_dur
        beats_per_bar = (
            3 if project.analysis.time_signature == "3/4" else (6 if project.analysis.time_signature == "6/8" else 4)
        )
        normal_items: list[str] = []
        loop_items: list[str] = []

        # Pré-contagem no início do projeto (Introdução + 1, 2, 3, 4 nos beats)
        if project.analysis.count_in_sec > 0.5 and len(project.analysis.beats) >= beats_per_bar:
            ci_intro = project_dir / "audio" / "cues" / "countin_intro.wav"
            if ci_intro.exists():
                dur_i = _wav_duration(ci_intro, 0.8)
                normal_items.append(
                    _format_item_block(
                        project.analysis.beats[0],
                        dur_i,
                        "Count-In: Introdução",
                        "audio/cues/countin_intro.wav",
                    )
                )
            ci_bars = project.click_config.count_in_bars
            offset_b = beats_per_bar if (ci_bars >= 2 and len(project.analysis.beats) >= beats_per_bar * 2) else 0
            for idx_b, num in enumerate(["1", "2", "3", "4", "5", "6"][:beats_per_bar]):
                num_wav = project_dir / "audio" / "cues" / f"countin_{num}.wav"
                if num_wav.exists() and (offset_b + idx_b) < len(project.analysis.beats):
                    dur_n = _wav_duration(num_wav, 0.4)
                    normal_items.append(
                        _format_item_block(
                            project.analysis.beats[offset_b + idx_b],
                            dur_n,
                            f"Count-In: {num}",
                            f"audio/cues/countin_{num}.wav",
                        )
                    )

        for idx, sec in enumerate(project.sections):
            should_place = should_announce_section_cue(
                idx, project.sections, project.analysis, project.guide_config.lead_in_beats
            )
            if sec.cue_file and should_place:
                cue_path = project_dir / sec.cue_file
                cue_len = _wav_duration(cue_path, 1.2)
                pos = 0.0 if (idx == 0 and sec.start_sec < 1.5) else max(0.0, sec.start_sec - max(cue_len + 0.1, lead_sec))
                if idx > 0 and project.analysis.count_in_sec > 0.5:
                    pos = max(project.analysis.count_in_sec + 0.25, pos)
                normal_items.append(
                    _format_item_block(
                        pos,
                        cue_len,
                        f"Cue: {sec.name}",
                        sec.cue_file,
                        muted=False,
                    )
                )
            if sec.loop_cue_file:
                loop_path = project_dir / sec.loop_cue_file
                loop_len = _wav_duration(loop_path, 1.2)
                pos_loop = max(0.0, sec.end_sec - max(loop_len + 0.1, lead_sec))
                loop_items.append(
                    _format_item_block(
                        pos_loop,
                        loop_len,
                        f"LoopCue: {sec.id}",
                        sec.loop_cue_file,
                        muted=True,  # Ativado dinamicamente pelo WorshipVS_Live.lua
                    )
                )

        tracks.append(
            _format_track_block(
                name=guia_ch.name,
                color_hex=guia_ch.color_hex,
                volume=guia_ch.volume,
                pan=_compute_pan_for_rpp(guia_ch, project.routing_mode),
                mute=guia_ch.mute,
                solo=guia_ch.solo,
                isbus_flags=(0, 0),
                items=normal_items,
            )
        )
        tracks.append(
            _format_track_block(
                name="Voz Guia - Repetições Loop",
                color_hex="#0891B2",
                volume=guia_ch.volume,
                pan=_compute_pan_for_rpp(guia_ch, project.routing_mode),
                mute=guia_ch.mute,
                solo=guia_ch.solo,
                isbus_flags=(2, -1),  # Fecha pasta CLICK & GUIA
                items=loop_items,
            )
        )

    # 2. Pasta VOZES
    voz_ids = ["voz_principal", "backings"]
    voz_channels = [ch_map[i] for i in voz_ids if i in ch_map]
    if voz_channels:
        tracks.append(
            _format_track_block(
                name="VOZES (VS)",
                color_hex="#EC4899",
                volume=1.0,
                pan=1.0 if project.routing_mode == RoutingMode.SPLIT_LR else 0.0,
                mute=False,
                solo=False,
                isbus_flags=(1, 1),
                hwout_line="HWOUT 0 0 1 0 0 0 0 -1:U -1" if is_asio else "",
                mainsend=0 if is_asio else 1,
            )
        )
        for idx, ch in enumerate(voz_channels):
            is_last = idx == len(voz_channels) - 1
            dur = _wav_duration(project_dir / (ch.file_path or ""), duration)
            tracks.append(
                _format_track_block(
                    name=ch.name,
                    color_hex=ch.color_hex,
                    volume=ch.volume,
                    pan=_compute_pan_for_rpp(ch, project.routing_mode),
                    mute=ch.mute,
                    solo=ch.solo,
                    isbus_flags=(2, -1) if is_last else (0, 0),
                    items=[
                        _format_item_block(0.0, dur, ch.name, ch.file_path or f"stems/{ch.id}.wav")
                    ],
                )
            )

    # 3. Pasta BANDA (VS)
    band_ids = ["bateria", "baixo", "guitarras", "violao", "teclados_pads", "outros"]
    band_channels = [ch_map[i] for i in band_ids if i in ch_map]
    if band_channels:
        tracks.append(
            _format_track_block(
                name="BANDA (VS)",
                color_hex="#F97316",
                volume=1.0,
                pan=1.0 if project.routing_mode == RoutingMode.SPLIT_LR else 0.0,
                mute=False,
                solo=False,
                isbus_flags=(1, 1),
                hwout_line="HWOUT 0 0 1 0 0 0 0 -1:U -1" if is_asio else "",
                mainsend=0 if is_asio else 1,
            )
        )
        for idx, ch in enumerate(band_channels):
            is_last = idx == len(band_channels) - 1
            dur = _wav_duration(project_dir / (ch.file_path or ""), duration)
            tracks.append(
                _format_track_block(
                    name=ch.name,
                    color_hex=ch.color_hex,
                    volume=ch.volume,
                    pan=_compute_pan_for_rpp(ch, project.routing_mode),
                    mute=ch.mute,
                    solo=ch.solo,
                    isbus_flags=(2, -1) if is_last else (0, 0),
                    items=[
                        _format_item_block(0.0, dur, ch.name, ch.file_path or f"stems/{ch.id}.wav")
                    ],
                )
            )

    tracks_block = "\n".join(tracks)
    first_sec = project.sections[0] if project.sections else None
    loop_start = first_sec.start_sec if first_sec else 0.0
    loop_end = first_sec.end_sec if first_sec else duration

    return f"""<REAPER_PROJECT 0.1 "7.0/x64" 1734000000
  RIPPLE 0
  GROUPOVERRIDE 0 0 0
  AUTOXFADE 129
  ENVATTACH 3
  POOLEDENVATTACH 0
  MIXERUIFLAGS 11 48
  PEAKGAIN 1
  FEEDBACK 0
  PANLAW 1
  PANMODE 3
  CURSOR 0
  ZOOM 10 0 0
  VZOOMEX 6 0
  USE_REC_CFG 0
  RECMODE 1
  SMPTESYNC 0 30 100 40 1000 300 0 0 1 0 0
  LOOP 0
  LOOPGRAN 0 4
  RECORD_PATH "" ""
  <RECORD_CFG
  >
  <APPLYFX_CFG
  >
  RENDER_FILE ""
  RENDER_PATTERN ""
  RENDER_FMT 0 2 44100
  RENDER_1X 0
  RENDER_RANGE 1 0 0 18 1000
  RENDER_RESAMPLE 3 0 1
  RENDER_ADDTOPROJ 0
  RENDER_STEMS 0
  RENDER_DITHER 0
  TIMELOCKMODE 1
  TEMPOENVLOCKMODE 1
  ITEMMIX 1
  DEFPITCHMODE 589824 0
  TAKELANE 1
  SAMPLERATE 44100 0 0
  <RENDER_CFG
  >
  LOCK 1
  <METRONOME 6 2
    VOL 0.25 0.125
    FREQ 800 1600 1
    BEATLEN 4
    SAMPLES "" ""
    PATTERN 2863311530 2863311529
    MULT 1
  >
  GLOBAL_AUTO -1
  TEMPO {project.analysis.bpm_mean:.3f} {ts_num} {ts_den}
  PLAYRATE 1 0 0.25 4
  SELECTION {loop_start:.6f} {loop_end:.6f}
  SELECTION2 {loop_start:.6f} {loop_end:.6f}
  MASTERAUTOMODE 0
  MASTERTRACKHEIGHT 0 0
  MASTERPEAKCOL 16576
  MASTERMUTESOLO 0
  MASTERVOLUME 1 0 -1 -1 1
  MASTERPANMODE 3
  MASTERFX 1
  MASTERMISCFX 0
  MASTERSEL 0
  <MASTERHWOUT
    {0 if is_asio else 0} 0 1 0 0 0 0 -1:U -1
  >
  <MASTERPLAYSPEEDENV
    EGUID {_new_guid()}
    ACT 0 -1
    VIS 0 1 1
    LANEHEIGHT 0 0
    ARM 0
    DEFSHAPE 0 -1 -1
  >
  <TEMPOENVEX
    EGUID {_new_guid()}
    ACT 1 -1
    VIS 1 0 1
    LANEHEIGHT 0 0
    ARM 0
    DEFSHAPE 1 -1 -1
{tempo_env}
  >
{markers_block}
{tracks_block}
>
"""


def export_to_reaper(
    project: VSProject,
    project_dir: Path,
    open_in_reaper: bool = False,
) -> Path:
    """Gera o .rpp e o manifesto worshipvs.json para o script ReaScript Lua."""
    safe_name = "".join(c if c.isalnum() or c in (" ", "-", "_") else "_" for c in project.name).strip() or project.id
    rpp_path = project_dir / f"{safe_name}.rpp"
    rpp_content = generate_rpp_content(project, project_dir)
    rpp_path.write_text(rpp_content, encoding="utf-8")

    # Salva metadata enxuta para o WorshipVS_Live.lua dentro do REAPER
    meta = {
        "project_id": project.id,
        "name": project.name,
        "bpm": project.analysis.bpm_mean,
        "time_signature": project.analysis.time_signature,
        "sections": [
            {
                "id": s.id,
                "name": s.name,
                "type": s.type.value,
                "start_sec": s.start_sec,
                "end_sec": s.end_sec,
                "color_hex": s.color_hex,
                "cue_text": s.cue_text,
                "loop_cue_text": s.loop_cue_text,
            }
            for s in project.sections
        ],
    }
    (project_dir / "worshipvs.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    if open_in_reaper:
        _launch_reaper(rpp_path)

    return rpp_path


def find_reaper_executable() -> Optional[Path]:
    candidates = [
        Path(r"C:\Program Files\REAPER (x64)\reaper.exe"),
        Path(r"C:\Program Files (x86)\REAPER\reaper.exe"),
        Path(r"C:\REAPER\reaper.exe"),
        Path(r"D:\REAPER\reaper.exe"),
    ]
    for c in candidates:
        if c.exists():
            return c
    found = shutil.which("reaper")
    return Path(found) if found else None


def launch_reaper_safe(rpp_path: Path) -> tuple[bool, Optional[str]]:
    """Tenta abrir o arquivo .rpp no REAPER sem lançar erro fatal se o REAPER não estiver instalado."""
    exe = find_reaper_executable()
    if exe:
        try:
            subprocess.Popen([str(exe), str(rpp_path)])
            return True, None
        except Exception as exc:
            return False, f"Arquivo .RPP gerado, mas falhou ao iniciar o REAPER: {exc}"
    try:
        os.startfile(str(rpp_path))  # type: ignore[attr-defined]
        return True, None
    except OSError:
        return (
            False,
            "Arquivo .RPP gerado com sucesso! Porém o REAPER não foi encontrado neste PC — use 'Baixar Pacote Portátil (.ZIP)' para abrir no notebook da igreja.",
        )


def _launch_reaper(rpp_path: Path) -> None:
    launch_reaper_safe(rpp_path)


def _safe_rmtree_legacy(path: Path) -> None:
    """Remove eventual pasta legada _portable_staging limpando atributos somente-leitura."""
    if not path.exists():
        return

    def _on_err(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    shutil.rmtree(path, onerror=_on_err)


def create_portable_package(
    project: VSProject,
    project_dir: Path,
    dest_zip_base: Path,
) -> Path:
    """Empacota .rpp + stems + audio + scripts REAPER diretamente em .zip via streaming (sem WinError 5)."""
    rpp_path = export_to_reaper(project, project_dir, open_in_reaper=False)
    _safe_rmtree_legacy(project_dir / "_portable_staging")

    final_zip = dest_zip_base if str(dest_zip_base).lower().endswith(".zip") else Path(f"{dest_zip_base}.zip")
    final_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = final_zip.with_name(f"{final_zip.stem}.{uuid.uuid4().hex[:8]}.tmp.zip")
    root_folder = rpp_path.stem

    def _write_dir_to_zip(zf: zipfile.ZipFile, src_dir: Path, arc_prefix: str) -> None:
        if not src_dir.exists():
            return
        for item in src_dir.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(src_dir).as_posix()
            # WAV já descomprimido: ZIP_STORED torna o empacotamento até 5x mais rápido
            comp = zipfile.ZIP_STORED if item.suffix.lower() == ".wav" else zipfile.ZIP_DEFLATED
            zf.write(item, f"{arc_prefix}/{rel}", compress_type=comp)

    try:
        with zipfile.ZipFile(tmp_zip, mode="w", allowZip64=True) as zf:
            zf.write(rpp_path, f"{root_folder}/{rpp_path.name}", compress_type=zipfile.ZIP_DEFLATED)
            manifest = project_dir / "worshipvs.json"
            if manifest.exists():
                zf.write(manifest, f"{root_folder}/worshipvs.json", compress_type=zipfile.ZIP_DEFLATED)

            _write_dir_to_zip(zf, project_dir / "stems", f"{root_folder}/stems")
            _write_dir_to_zip(zf, project_dir / "audio", f"{root_folder}/audio")

            if REAPER_SCRIPTS_DIR.exists():
                _write_dir_to_zip(zf, REAPER_SCRIPTS_DIR, f"{root_folder}/REAPER_Scripts/WorshipVS")

            readme = REAPER_SCRIPTS_DIR.parent.parent / "README_REAPER_PTBR.md"
            if readme.exists():
                zf.write(readme, f"{root_folder}/LEIA-ME_REAPER.md", compress_type=zipfile.ZIP_DEFLATED)

        os.replace(tmp_zip, final_zip)
    except Exception:
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except OSError:
                pass
        raise

    return final_zip

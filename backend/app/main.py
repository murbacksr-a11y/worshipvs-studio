"""API FastAPI + WebSocket do Criador Profissional de VS & Separador com IA."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
from pathlib import Path
from typing import Literal, Optional

import psutil
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel

from app.config import IS_FROZEN, KOKORO_DIR, PROJECTS_DIR, SEPARATOR_DIR, ensure_directories
from app.models.project import (
    ChannelMixerState,
    ClickConfig,
    ClickTimbre,
    GridMode,
    GuideVoiceConfig,
    MasterEqConfig,
    ProcessingProfile,
    RoutingMode,
    SongSection,
    VSProject,
    build_default_channels,
)
from app.services.guide_tts import synthesize_cue_wav
from app.services.live_engine import LiveAudioEngine, list_audio_devices
from app.services.lyrics_and_pdf import generate_band_pdf, generate_setlist_pdf
from app.services.midi_out import MidiOutConfig, list_midi_output_ports
from app.services.mp3_exporter import Mp3SplitMode, export_split_lr_mp3
from app.services.pad_engine import PAD_KEYS, PAD_MODELS
from app.services.project_manager import ProjectManager
from app.services.reaper_exporter import (
    create_portable_package,
    export_to_reaper,
    find_reaper_executable,
    launch_reaper_safe,
)
from app.services.remote_html import REMOTE_HTML
from app.services.setlist_manager import (
    WorshipSetlist,
    build_remote_info,
    delete_setlist,
    list_setlists,
    save_setlist,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("worshipvs.api")

ensure_directories()
app = FastAPI(title="WorshipVS Studio API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

manager = ProjectManager()
live_engine = LiveAudioEngine()
_loaded_project_id: Optional[str] = None


class MixerUpdateRequest(BaseModel):
    routing_mode: Optional[RoutingMode] = None
    channels: list[ChannelMixerState]


class SectionsUpdateRequest(BaseModel):
    sections: list[SongSection]


class ExportReaperRequest(BaseModel):
    open_in_reaper: bool = True


class ExportAllRequest(BaseModel):
    target_dir: Optional[str] = None
    include_backings: bool = False
    include_zip: bool = True


class DeviceRequest(BaseModel):
    device_id: Optional[int] = None


class SeekRequest(BaseModel):
    position_sec: float


class GuidePreviewRequest(BaseModel):
    text: str = "Refrão"
    voice_id: str = "multitracks_ptbr"
    speed: float = 1.05


class LyricsUpdateRequest(BaseModel):
    lyrics_text: str
    musical_key: Optional[str] = None
    band_notes: Optional[str] = None


class AlignBeat1Request(BaseModel):
    beat1_sec: float


class FetchLyricsRequest(BaseModel):
    artist: str = ""


class PadUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    model: Optional[str] = None
    key: Optional[str] = None
    volume: Optional[float] = None


class SpontaneousRequest(BaseModel):
    action: Literal["toggle", "enter", "exit"] = "toggle"
    target_section_id: Optional[str] = None


class TransposeRequest(BaseModel):
    semitones: int = 0
    target_bpm: Optional[float] = None


class MidiTestRequest(BaseModel):
    type: Literal["note", "pc"] = "note"
    number: int = 60
    channel: int = 1


class FadeStopRequest(BaseModel):
    duration_sec: float = 3.0
    keep_pad: bool = False


class AutoPadRequest(BaseModel):
    enabled: bool = True


@app.post("/api/guide/preview")
def preview_guide_voice(body: GuidePreviewRequest):
    preview_dir = PROJECTS_DIR / "_preview_cache"
    preview_dir.mkdir(parents=True, exist_ok=True)
    out_wav = preview_dir / "guide_preview.wav"
    synthesize_cue_wav(
        text=body.text,
        output_wav=out_wav,
        voice_id=body.voice_id,
        speed=body.speed,
    )
    return Response(content=out_wav.read_bytes(), media_type="audio/wav")


@app.get("/api/health")
def health():
    vm = psutil.virtual_memory()
    reaper_exe = find_reaper_executable()
    return {
        "status": "ok",
        "is_frozen": IS_FROZEN,
        "projects_dir": str(PROJECTS_DIR),
        "ram_total_gb": round(vm.total / (1024**3), 1),
        "ram_available_gb": round(vm.available / (1024**3), 1),
        "ffmpeg_ok": shutil.which("ffmpeg") is not None,
        "reaper_found": reaper_exe is not None,
        "reaper_path": str(reaper_exe) if reaper_exe else None,
        "kokoro_ready": (KOKORO_DIR / "kokoro-v1.0.onnx").exists(),
        "separator_models_count": len(list(SEPARATOR_DIR.glob("*"))) if SEPARATOR_DIR.exists() else 0,
        "player_only": os.environ.get("WORSHIPVS_PLAYER_ONLY") == "1",
    }


@app.get("/api/pads/catalog")
def get_pad_catalog():
    return {"models": PAD_MODELS, "keys": PAD_KEYS}


@app.get("/api/projects", response_model=list[VSProject])
def list_projects():
    return manager.list_projects()


@app.post("/api/projects/import", response_model=VSProject)
async def import_project(
    file: UploadFile = File(...),
    name: Optional[str] = Form(None),
    grid_mode: GridMode = Form(GridMode.TEMPO_MAP),
    routing_mode: RoutingMode = Form(RoutingMode.SPLIT_LR),
    processing_profile: ProcessingProfile = Form(ProcessingProfile.CPU_OTIMIZADO),
    target_bpm: Optional[float] = Form(None),
    click_timbre: ClickTimbre = Form("ableton"),
    count_in_bars: int = Form(2),
    accent_first_beat: bool = Form(True),
    guide_voice_id: str = Form("multitracks_ptbr"),
    auto_normalize: bool = Form(True),
):
    if os.environ.get("WORSHIPVS_PLAYER_ONLY") == "1":
        raise HTTPException(
            status_code=403,
            detail="Modo Live Player Leve ativo: use o WorshipVS Studio completo para importar e separar novas músicas.",
        )
    if not file.filename:
        raise HTTPException(status_code=400, detail="Arquivo inválido.")
    raw = await file.read()
    project = manager.create_project_from_upload(
        filename=file.filename,
        raw_bytes=raw,
        name=name,
        grid_mode=grid_mode,
        routing_mode=routing_mode,
        processing_profile=processing_profile,
        click_timbre=click_timbre,
        count_in_bars=count_in_bars,
        accent_first_beat=accent_first_beat,
        guide_voice_id=guide_voice_id,
        auto_normalize=auto_normalize,
    )
    manager.start_processing_async(project.id, target_bpm=target_bpm)
    return project


@app.post("/api/projects/{project_id}/cancel", response_model=VSProject)
def cancel_project(project_id: str):
    try:
        return manager.cancel_project(project_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Projeto não encontrado.")


@app.get("/api/projects/{project_id}", response_model=VSProject)
def get_project(project_id: str):
    try:
        return manager.load_project(project_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Projeto não encontrado.")


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str):
    global _loaded_project_id
    if _loaded_project_id == project_id:
        live_engine.unload()
        _loaded_project_id = None
    manager.delete_project(project_id)
    return {"ok": True}


@app.patch("/api/projects/{project_id}/mixer", response_model=VSProject)
def update_mixer(project_id: str, body: MixerUpdateRequest):
    project = manager.load_project(project_id)
    if body.routing_mode is not None and body.routing_mode != project.routing_mode:
        project.routing_mode = body.routing_mode
        # Reaplica targets padrão se usuário trocou o modo global de roteamento
        defaults = {c.id: c for c in build_default_channels(body.routing_mode)}
        updated = []
        for ch in body.channels:
            d = defaults.get(ch.id)
            if d:
                ch.route_target = d.route_target
                ch.pan = d.pan
                ch.asio_channels = d.asio_channels
            updated.append(ch)
        project.channels = updated
    else:
        project.channels = body.channels

    manager.save_project(project)
    if _loaded_project_id == project_id:
        live_engine.update_project_meta(project)
    return project


@app.patch("/api/projects/{project_id}/master-eq", response_model=VSProject)
def update_master_eq(project_id: str, body: MasterEqConfig):
    project = manager.load_project(project_id)
    project.master_eq = body
    manager.save_project(project)
    if _loaded_project_id == project_id:
        live_engine.update_project_meta(project)
    return project


@app.patch("/api/projects/{project_id}/sections", response_model=VSProject)
def update_sections(project_id: str, body: SectionsUpdateRequest):
    was_loaded = _loaded_project_id == project_id
    if was_loaded:
        live_engine.unload()
    project = manager.rerender_guide(project_id, sections=body.sections)
    if was_loaded:
        live_engine.load_project(project, manager.project_dir(project_id))
    return project


@app.patch("/api/projects/{project_id}/click", response_model=VSProject)
def update_click(project_id: str, body: ClickConfig):
    was_loaded = _loaded_project_id == project_id
    if was_loaded:
        live_engine.unload()
    project = manager.rerender_click(project_id, body)
    if was_loaded:
        live_engine.load_project(project, manager.project_dir(project_id))
    return project


@app.patch("/api/projects/{project_id}/guide", response_model=VSProject)
def update_guide(project_id: str, body: GuideVoiceConfig):
    was_loaded = _loaded_project_id == project_id
    if was_loaded:
        live_engine.unload()
    project = manager.rerender_guide(project_id, guide_config=body)
    if was_loaded:
        live_engine.load_project(project, manager.project_dir(project_id))
    return project


@app.post("/api/projects/{project_id}/sections/{sec_id}/custom-cue", response_model=VSProject)
async def upload_custom_cue(
    project_id: str,
    sec_id: str,
    file: UploadFile = File(...),
):
    was_loaded = _loaded_project_id == project_id
    if was_loaded:
        live_engine.unload()
    project = manager.load_project(project_id)
    pdir = manager.project_dir(project_id)
    custom_dir = pdir / "audio" / "custom_cues"
    custom_dir.mkdir(parents=True, exist_ok=True)
    dest = custom_dir / f"{sec_id}_{Path(file.filename or 'cue.wav').name}"
    dest.write_bytes(await file.read())

    for sec in project.sections:
        if sec.id == sec_id:
            sec.custom_cue_wav = str(dest)
            break

    project = manager.rerender_guide(project_id, sections=project.sections)
    if was_loaded:
        live_engine.load_project(project, pdir)
    return project


@app.get("/api/audio-devices")
def get_audio_devices():
    return list_audio_devices()


@app.post("/api/live/device")
def set_audio_device(body: DeviceRequest):
    live_engine.set_device(body.device_id)
    return live_engine.get_state()


@app.post("/api/live/load/{project_id}")
def live_load(project_id: str, keep_pad: bool = False):
    global _loaded_project_id
    project = manager.load_project(project_id)
    if project.status != "pronto":
        raise HTTPException(status_code=409, detail="O projeto ainda está sendo processado.")
    live_engine.load_project(project, manager.project_dir(project_id), keep_pad=keep_pad)
    _loaded_project_id = project_id
    return live_engine.get_state()


@app.post("/api/live/play")
def live_play():
    live_engine.play()
    return live_engine.get_state()


@app.post("/api/live/pause")
def live_pause():
    live_engine.pause()
    return live_engine.get_state()


@app.post("/api/live/stop")
def live_stop():
    live_engine.stop()
    return live_engine.get_state()


@app.post("/api/live/fade-stop")
def live_fade_stop(body: FadeStopRequest):
    return live_engine.fade_out_stop(duration_sec=body.duration_sec, keep_pad=body.keep_pad)


@app.post("/api/live/auto-pad")
def live_auto_pad(body: AutoPadRequest):
    return live_engine.set_auto_pad_on_end(body.enabled)


@app.post("/api/live/seek")
def live_seek(body: SeekRequest):
    live_engine.seek(body.position_sec)
    return live_engine.get_state()


@app.post("/api/live/loop/{sec_id}")
def live_toggle_loop(sec_id: str):
    return live_engine.toggle_section_loop(sec_id)


@app.post("/api/live/jump/{sec_id}")
def live_jump_section(sec_id: str):
    return live_engine.queue_section_jump(sec_id)


@app.post("/api/live/exit-loop")
def live_exit_loop():
    return live_engine.exit_loop()


@app.post("/api/live/pad")
def live_pad_update(body: PadUpdateRequest):
    return live_engine.set_pad(
        enabled=body.enabled,
        model=body.model,
        key=body.key,
        volume=body.volume,
    )


@app.post("/api/live/spontaneous")
def live_spontaneous(body: SpontaneousRequest):
    if body.action == "enter":
        return live_engine.enter_spontaneous()
    if body.action == "exit":
        return live_engine.exit_spontaneous(body.target_section_id)
    st = live_engine.get_state()
    if st.spontaneous_state in ("counting_in", "active"):
        return live_engine.exit_spontaneous(body.target_section_id)
    return live_engine.enter_spontaneous()


@app.get("/api/live/state")
def live_state():
    return {
        "playback": live_engine.get_state(),
        "peaks": live_engine.get_peaks(),
    }


@app.post("/api/projects/{project_id}/export-reaper")
def api_export_reaper(project_id: str, body: ExportReaperRequest):
    try:
        project = manager.load_project(project_id)
        pdir = manager.project_dir(project_id)
        rpp_path = export_to_reaper(project, pdir, open_in_reaper=False)
        project.reaper_project_path = str(rpp_path)
        manager.save_project(project)
        opened = False
        warning = None
        if body.open_in_reaper:
            opened, warning = launch_reaper_safe(rpp_path)
        return {
            "ok": True,
            "rpp_path": str(rpp_path),
            "reaper_opened": opened,
            "warning": warning,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao gerar projeto REAPER: {exc}")


@app.get("/api/projects/{project_id}/export-portable")
def api_export_portable(project_id: str):
    try:
        project = manager.load_project(project_id)
        pdir = manager.project_dir(project_id)
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in project.name) or project.id
        zip_path = create_portable_package(project, pdir, pdir / "exports" / f"{safe_name}_Notebook_REAPER")
        return FileResponse(
            path=str(zip_path),
            filename=zip_path.name,
            media_type="application/zip",
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao gerar Pacote Portátil (.ZIP): {exc}")


@app.get("/api/projects/{project_id}/export-mp3")
def api_export_split_mp3(
    project_id: str,
    mode: Mp3SplitMode = "instruments",
):
    try:
        project = manager.load_project(project_id)
        pdir = manager.project_dir(project_id)
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in project.name) or project.id
        suffix = {
            "instruments": "VS_Instrumentos_LR",
            "vocals": "VS_Vozes_LR",
            "backings": "VS_Backings_LR",
        }[mode]
        out_mp3 = pdir / "exports" / f"{safe_name}_{suffix}.mp3"
        export_split_lr_mp3(project, pdir, mode=mode, output_mp3=out_mp3)
        return FileResponse(
            path=str(out_mp3),
            filename=out_mp3.name,
            media_type="audio/mpeg",
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao exportar MP3 L/R ({mode}): {exc}")


@app.post("/api/projects/{project_id}/transcribe-lyrics", response_model=VSProject)
def api_transcribe_lyrics(project_id: str):
    return manager.transcribe_lyrics(project_id)


@app.post("/api/projects/{project_id}/fetch-lyrics", response_model=VSProject)
def api_fetch_lyrics_online(project_id: str, body: FetchLyricsRequest):
    try:
        return manager.fetch_lyrics_online(project_id, artist=body.artist)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/projects/{project_id}/align-beat1", response_model=VSProject)
def api_align_beat1(project_id: str, body: AlignBeat1Request):
    was_loaded = _loaded_project_id == project_id
    if was_loaded:
        live_engine.unload()
    project = manager.realign_beat1(project_id, body.beat1_sec)
    if was_loaded:
        live_engine.load_project(project, manager.project_dir(project_id))
    return project


@app.patch("/api/projects/{project_id}/lyrics", response_model=VSProject)
def api_update_lyrics(project_id: str, body: LyricsUpdateRequest):
    return manager.update_lyrics(
        project_id,
        lyrics_text=body.lyrics_text,
        musical_key=body.musical_key,
        band_notes=body.band_notes,
    )


@app.get("/api/projects/{project_id}/export-pdf")
def api_export_pdf(project_id: str):
    try:
        project = manager.load_project(project_id)
        pdir = manager.project_dir(project_id)
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in project.name) or project.id
        out_pdf = pdir / "exports" / f"{safe_name}_Mapa_e_Letra.pdf"
        generate_band_pdf(project, out_pdf)
        return FileResponse(
            path=str(out_pdf),
            filename=out_pdf.name,
            media_type="application/pdf",
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao gerar PDF da Banda: {exc}")


@app.post("/api/projects/{project_id}/export-all")
def api_export_all(project_id: str, body: ExportAllRequest):
    try:
        project = manager.load_project(project_id)
        pdir = manager.project_dir(project_id)
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in project.name) or project.id
        out_dir = Path(body.target_dir).expanduser() if (body.target_dir and body.target_dir.strip()) else (pdir / "exports" / safe_name)
        out_dir.mkdir(parents=True, exist_ok=True)

        generated: list[str] = []
        mp3_inst = out_dir / f"{safe_name}_VS_Instrumentos_LR.mp3"
        export_split_lr_mp3(project, pdir, mode="instruments", output_mp3=mp3_inst)
        generated.append(mp3_inst.name)

        mp3_vox = out_dir / f"{safe_name}_VS_Vozes_LR.mp3"
        export_split_lr_mp3(project, pdir, mode="vocals", output_mp3=mp3_vox)
        generated.append(mp3_vox.name)

        if body.include_backings:
            mp3_back = out_dir / f"{safe_name}_VS_Backings_LR.mp3"
            export_split_lr_mp3(project, pdir, mode="backings", output_mp3=mp3_back)
            generated.append(mp3_back.name)

        pdf_out = out_dir / f"{safe_name}_Mapa_e_Letra.pdf"
        generate_band_pdf(project, pdf_out)
        generated.append(pdf_out.name)

        rpp_path = export_to_reaper(project, pdir, open_in_reaper=False)
        project.reaper_project_path = str(rpp_path)
        manager.save_project(project)
        if out_dir.resolve() != pdir.resolve():
            import shutil

            shutil.copy2(rpp_path, out_dir / rpp_path.name)
        generated.append(rpp_path.name)

        if body.include_zip:
            zip_out = create_portable_package(project, pdir, out_dir / f"{safe_name}_Notebook_REAPER")
            generated.append(zip_out.name)

        return {"ok": True, "target_dir": str(out_dir), "files": generated}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao exportar pacote completo: {exc}")


@app.post("/api/projects/{project_id}/transpose", response_model=VSProject)
def api_transpose_project(project_id: str, body: TransposeRequest):
    was_loaded = _loaded_project_id == project_id
    if was_loaded:
        live_engine.unload()
    project = manager.transpose_project(
        project_id, semitones=body.semitones, target_bpm=body.target_bpm
    )
    if was_loaded:
        live_engine.load_project(project, manager.project_dir(project_id))
    return project


@app.get("/api/setlists", response_model=list[WorshipSetlist])
def api_list_setlists():
    return list_setlists()


@app.post("/api/setlists", response_model=WorshipSetlist)
def api_save_setlist(body: WorshipSetlist):
    return save_setlist(body)


@app.delete("/api/setlists/{setlist_id}")
def api_delete_setlist(setlist_id: str):
    delete_setlist(setlist_id)
    return {"ok": True}


@app.get("/api/setlists/{setlist_id}/export-pdf")
def api_export_setlist_pdf(setlist_id: str):
    target = next((s for s in list_setlists() if s.id == setlist_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Setlist não encontrada.")
    ordered_projects: list[VSProject] = []
    for item in target.items:
        try:
            ordered_projects.append(manager.load_project(item.project_id))
        except FileNotFoundError:
            continue
    if not ordered_projects:
        raise HTTPException(status_code=400, detail="Nenhuma música válida encontrada nesta setlist.")
    safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in target.name) or target.id
    out_pdf = PROJECTS_DIR / "_setlist_exports" / f"{safe_name}_Culto_Completo.pdf"
    generate_setlist_pdf(target.name, ordered_projects, out_pdf, service_date=target.service_date)
    return FileResponse(
        path=str(out_pdf),
        filename=out_pdf.name,
        media_type="application/pdf",
    )


@app.get("/api/midi-out/ports")
def api_midi_out_ports():
    return {"ports": list_midi_output_ports()}


@app.get("/api/midi-out/config", response_model=MidiOutConfig)
def api_get_midi_out_config():
    return live_engine.midi_out.get_config()


@app.post("/api/midi-out/config", response_model=MidiOutConfig)
def api_save_midi_out_config(body: MidiOutConfig):
    return live_engine.midi_out.save_config(body)


@app.post("/api/midi-out/test")
def api_test_midi_out(body: MidiTestRequest):
    ok = live_engine.midi_out.send_trigger(body.type, body.number, body.channel)
    return {"ok": ok}


@app.get("/api/remote/info")
def api_remote_info():
    port = int(os.environ.get("WORSHIPVS_PORT", "8765"))
    return build_remote_info(port=port)


@app.get("/remote", response_class=HTMLResponse)
def remote_ui():
    return HTMLResponse(content=REMOTE_HTML)


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict] = asyncio.Queue()

    def _on_event(payload: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, payload)

    manager.add_listener(_on_event)

    async def _sender():
        while True:
            st = live_engine.get_state()
            # 12.5 Hz (80ms) mantém medidores VU e agulha fluidos reduzindo ~38% de JSON/re-renders
            interval = 0.08 if st.is_playing else 1.0
            try:
                evt = await asyncio.wait_for(queue.get(), timeout=interval)
                await ws.send_json(evt)
            except asyncio.TimeoutError:
                await ws.send_json(
                    {
                        "type": "live_tick",
                        "playback": live_engine.get_state().model_dump(),
                        "peaks": live_engine.get_peaks() if st.is_playing else {},
                    }
                )

    sender_task = asyncio.create_task(_sender())
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        sender_task.cancel()
        manager.remove_listener(_on_event)

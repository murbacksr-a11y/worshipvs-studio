"""Orquestrador de projetos WorshipVS: persistência, fila de IA e re-renderização rápida."""
from __future__ import annotations

import gc
import logging
import queue
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from app.config import PROJECTS_DIR, SAMPLE_RATE, ensure_directories
from app.models.project import (
    ClickConfig,
    ClickTimbre,
    GridMode,
    GuideVoiceConfig,
    ProcessingProfile,
    RoutingMode,
    SongSection,
    VSProject,
    build_default_channels,
)
from app.services.audio_io import (
    compute_waveform_peaks,
    decode_to_wav,
    free_memory,
    normalize_stereo_file_safe,
)
from app.services.click_generator import generate_click_track
from app.services.grid_aligner import (
    align_audio_to_grid,
    prepend_count_in_to_audio_files,
    trim_leading_silence,
)
from app.services.guide_tts import render_guide_track_and_cues
from app.services.lyrics_and_pdf import (
    fetch_official_lyrics_lrclib,
    transcribe_project_lyrics,
)
from app.services.music_analysis import (
    analyze_song_beats_and_key,
    analyze_song_structure,
    realign_grid_from_beat1,
)
from app.services.pitch_tempo_processor import transpose_and_retempo_project
from app.services.reaper_exporter import export_to_reaper
from app.services.stem_separator import separate_8_stems

logger = logging.getLogger("worshipvs.project_manager")


class ProjectManager:
    """Gerencia ciclo de vida de projetos no disco e fila sequencial de processamento."""

    def __init__(self) -> None:
        ensure_directories()
        self._pipeline_lock = threading.Lock()
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._job_queue: queue.Queue[tuple[str, Optional[float]]] = queue.Queue()
        self._cancelled_ids: set[str] = set()
        self._cancel_lock = threading.Lock()
        self._worker_thread = threading.Thread(target=self._queue_worker, daemon=True)
        self._worker_thread.start()

    def _queue_worker(self) -> None:
        while True:
            project_id, target_bpm = self._job_queue.get()
            try:
                with self._cancel_lock:
                    is_cancelled = project_id in self._cancelled_ids
                if is_cancelled:
                    continue
                self._run_pipeline(project_id, target_bpm)
            except Exception:
                logger.exception("Erro inesperado no worker da fila para %s", project_id)
            finally:
                with self._cancel_lock:
                    self._cancelled_ids.discard(project_id)
                self._job_queue.task_done()

    def add_listener(self, cb: Callable[[dict[str, Any]], None]) -> None:
        self._listeners.append(cb)

    def remove_listener(self, cb: Callable[[dict[str, Any]], None]) -> None:
        if cb in self._listeners:
            self._listeners.remove(cb)

    def _notify(self, payload: dict[str, Any]) -> None:
        for cb in list(self._listeners):
            try:
                cb(payload)
            except Exception:
                pass

    def project_dir(self, project_id: str) -> Path:
        return PROJECTS_DIR / project_id

    def save_project(self, project: VSProject) -> VSProject:
        pdir = self.project_dir(project.id)
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "project.json").write_text(
            project.model_dump_json(indent=2), encoding="utf-8"
        )
        return project

    def load_project(self, project_id: str) -> VSProject:
        pfile = self.project_dir(project_id) / "project.json"
        if not pfile.exists():
            raise FileNotFoundError(f"Projeto não encontrado: {project_id}")
        return VSProject.model_validate_json(pfile.read_text(encoding="utf-8"))

    def list_projects(self) -> list[VSProject]:
        ensure_directories()
        items: list[VSProject] = []
        for pdir in PROJECTS_DIR.iterdir():
            if pdir.is_dir():
                pfile = pdir / "project.json"
                if pfile.exists():
                    try:
                        items.append(
                            VSProject.model_validate_json(pfile.read_text(encoding="utf-8"))
                        )
                    except Exception as exc:
                        logger.warning("Ignorando projeto inválido %s: %s", pdir.name, exc)
        items.sort(key=lambda p: p.created_at, reverse=True)
        return items

    def delete_project(self, project_id: str) -> None:
        pdir = self.project_dir(project_id)
        if pdir.exists():
            shutil.rmtree(pdir)

    def create_project_from_upload(
        self,
        filename: str,
        raw_bytes: bytes,
        name: Optional[str] = None,
        grid_mode: GridMode = GridMode.TEMPO_MAP,
        routing_mode: RoutingMode = RoutingMode.SPLIT_LR,
        processing_profile: ProcessingProfile = ProcessingProfile.MAXIMA_FIDELIDADE,
        click_timbre: ClickTimbre = "ableton",
        count_in_bars: int = 2,
        accent_first_beat: bool = True,
        guide_voice_id: str = "multitracks_ptbr",
        auto_normalize: bool = True,
    ) -> VSProject:
        project_id = uuid.uuid4().hex[:10]
        pdir = self.project_dir(project_id)
        (pdir / "source").mkdir(parents=True, exist_ok=True)
        (pdir / "audio").mkdir(parents=True, exist_ok=True)
        (pdir / "stems").mkdir(parents=True, exist_ok=True)

        source_path = pdir / "source" / Path(filename).name
        source_path.write_bytes(raw_bytes)

        clean_name = (name or Path(filename).stem).strip() or f"VS {project_id}"
        project = VSProject(
            id=project_id,
            name=clean_name,
            source_filename=Path(filename).name,
            status="na_fila",
            current_stage="Na fila para criação de VS...",
            channels=build_default_channels(routing_mode),
            routing_mode=routing_mode,
            processing_profile=processing_profile,
            auto_normalize=bool(auto_normalize),
        )
        project.analysis.grid_mode = grid_mode
        project.click_config.timbre = click_timbre
        project.click_config.count_in_bars = max(0, min(2, int(count_in_bars)))
        project.click_config.accent_first_beat = bool(accent_first_beat)
        project.guide_config.voice_id = guide_voice_id
        self.save_project(project)
        return project

    def start_processing_async(
        self,
        project_id: str,
        target_bpm: Optional[float] = None,
    ) -> None:
        with self._cancel_lock:
            self._cancelled_ids.discard(project_id)
        try:
            proj = self.load_project(project_id)
            if proj.status not in ("analisando", "alinhando", "separando", "gerando_cues"):
                self._update_progress(proj, "na_fila", 0.0, "Na fila de processamento...")
        except Exception:
            pass
        self._job_queue.put((project_id, target_bpm))

    def cancel_project(self, project_id: str) -> VSProject:
        with self._cancel_lock:
            self._cancelled_ids.add(project_id)
        project = self.load_project(project_id)
        return self._update_progress(
            project,
            "cancelado",
            project.progress_pct,
            "Cancelado pelo usuário",
        )

    def _update_progress(
        self,
        project: VSProject,
        status: str,
        pct: float,
        stage: str,
    ) -> VSProject:
        project.status = status  # type: ignore[assignment]
        project.progress_pct = round(pct, 1)
        project.current_stage = stage
        self.save_project(project)
        self._notify(
            {
                "type": "project_progress",
                "project_id": project.id,
                "status": project.status,
                "progress_pct": project.progress_pct,
                "current_stage": project.current_stage,
            }
        )
        return project

    def _run_pipeline(self, project_id: str, target_bpm: Optional[float] = None) -> None:
        with self._pipeline_lock:
            project = self.load_project(project_id)
            pdir = self.project_dir(project_id)
            source_path = pdir / "source" / project.source_filename
            raw_wav = pdir / "work" / "decoded.wav"
            aligned_wav = pdir / "work" / "aligned.wav"

            def _check_cancelled() -> None:
                with self._cancel_lock:
                    if project_id in self._cancelled_ids:
                        raise InterruptedError("Processamento cancelado pelo usuário")

            try:
                _check_cancelled()
                self._update_progress(project, "analisando", 5.0, "Convertendo áudio e removendo silêncio inicial...")
                decode_to_wav(source_path, raw_wav)
                trim_leading_silence(raw_wav)

                _check_cancelled()
                self._update_progress(
                    project,
                    "analisando",
                    12.0,
                    "Detectando BPM, compasso, downbeats e tonalidade...",
                )
                analysis = analyze_song_beats_and_key(
                    raw_wav,
                    grid_mode=project.analysis.grid_mode,
                    progress_cb=lambda msg: self._update_progress(project, "analisando", 16.0, msg),
                )
                project.analysis = analysis

                _check_cancelled()
                self._update_progress(
                    project,
                    "alinhando",
                    20.0,
                    "Aplicando alinhamento ao grid..."
                    if analysis.grid_mode == GridMode.GRID_FIXO
                    else "Preservando Tempo Map dinâmico...",
                )
                analysis, _ = align_audio_to_grid(
                    raw_wav, aligned_wav, analysis, [], target_bpm=target_bpm
                )
                project.analysis = analysis
                self.save_project(project)

                _check_cancelled()
                def _stem_cb(sub_pct: float, msg: str) -> None:
                    overall = 22.0 + (sub_pct * 0.50)
                    self._update_progress(project, "separando", overall, msg)

                stem_paths = separate_8_stems(
                    aligned_wav=aligned_wav,
                    stems_dir=pdir / "stems",
                    work_dir=pdir / "work",
                    profile=project.processing_profile,
                    cleanup_work=True,
                    progress_cb=_stem_cb,
                )

                _check_cancelled()
                if project.auto_normalize:
                    self._update_progress(project, "separando", 73.0, "Normalizando stems com segurança (-1 dBFS)...")
                    for s_path in stem_paths.values():
                        normalize_stereo_file_safe(s_path, target_dbfs=-1.0)

                self._update_progress(
                    project,
                    "analisando",
                    75.0,
                    "Mapeando seções da música (allin1 com stems separados)...",
                )
                analysis, sections = analyze_song_structure(
                    aligned_wav,
                    analysis,
                    profile=project.processing_profile,
                    stems_dir=pdir / "stems",
                )

                _check_cancelled()
                self._update_progress(
                    project,
                    "alinhando",
                    79.0,
                    "Inserindo pré-contagem sincronizada antes do Tempo 1...",
                )
                audio_to_shift = [aligned_wav] + list(stem_paths.values())
                analysis, sections, total_samples = prepend_count_in_to_audio_files(
                    audio_to_shift,
                    analysis,
                    sections,
                    count_in_bars=project.click_config.count_in_bars,
                )
                project.analysis = analysis
                project.sections = sections
                project.waveform_peaks = compute_waveform_peaks(aligned_wav)
                self.save_project(project)

                _check_cancelled()
                self._update_progress(
                    project,
                    "gerando_cues",
                    83.0,
                    "Gerando Click e Voz Guia PT-BR (Multitracks)...",
                )
                generate_click_track(
                    project.analysis,
                    project.click_config,
                    pdir / "audio" / "click.wav",
                    total_samples=total_samples,
                )
                project.sections = render_guide_track_and_cues(
                    project.analysis,
                    project.sections,
                    project.guide_config,
                    pdir / "audio" / "cues",
                    pdir / "audio" / "voz_guia.wav",
                    total_samples=total_samples,
                    count_in_bars=project.click_config.count_in_bars,
                )

                _check_cancelled()
                self._update_progress(
                    project,
                    "gerando_cues",
                    91.0,
                    "Transcrevendo letra com Whisper Medium + Corretor PT-BR...",
                )
                try:
                    lines, lyrics_txt = transcribe_project_lyrics(project, pdir)
                    project.lyrics_lines = lines
                    project.lyrics_text = lyrics_txt
                except Exception as exc:
                    logger.warning("Transcrição automática de letra falhou (%s); editável na UI.", exc)

                rpp_path = export_to_reaper(project, pdir, open_in_reaper=False)
                project.reaper_project_path = str(rpp_path)
                self._update_progress(project, "pronto", 100.0, "VS pronto para ensaio e ao vivo!")
                free_memory()
                gc.collect()
            except InterruptedError:
                logger.info("Pipeline do projeto %s cancelado pelo usuário.", project_id)
                self._update_progress(project, "cancelado", project.progress_pct, "Cancelado pelo usuário")
                free_memory()
                gc.collect()
            except Exception as exc:
                logger.exception("Erro no pipeline do projeto %s", project_id)
                project.status = "erro"
                project.error_message = str(exc)
                project.current_stage = f"Erro: {exc}"
                self.save_project(project)
                self._notify(
                    {
                        "type": "project_progress",
                        "project_id": project.id,
                        "status": "erro",
                        "progress_pct": project.progress_pct,
                        "current_stage": project.current_stage,
                        "error_message": project.error_message,
                    }
                )

    def rerender_click(self, project_id: str, config: ClickConfig) -> VSProject:
        project = self.load_project(project_id)
        pdir = self.project_dir(project_id)
        project.click_config = config
        aligned_wav = pdir / "work" / "aligned.wav"
        total_samples = None
        if aligned_wav.exists():
            import soundfile as sf

            total_samples = int(sf.info(str(aligned_wav)).frames)
        generate_click_track(
            project.analysis,
            config,
            pdir / "audio" / "click.wav",
            total_samples=total_samples,
        )
        return self.save_project(project)

    def rerender_guide(
        self,
        project_id: str,
        guide_config: Optional[GuideVoiceConfig] = None,
        sections: Optional[list[SongSection]] = None,
    ) -> VSProject:
        project = self.load_project(project_id)
        pdir = self.project_dir(project_id)
        if guide_config is not None:
            project.guide_config = guide_config
        if sections is not None:
            project.sections = sections

        aligned_wav = pdir / "work" / "aligned.wav"
        total_samples = None
        if aligned_wav.exists():
            import soundfile as sf

            total_samples = int(sf.info(str(aligned_wav)).frames)
        project.sections = render_guide_track_and_cues(
            project.analysis,
            project.sections,
            project.guide_config,
            pdir / "audio" / "cues",
            pdir / "audio" / "voz_guia.wav",
            total_samples=total_samples,
            count_in_bars=project.click_config.count_in_bars,
        )
        return self.save_project(project)

    def realign_beat1(self, project_id: str, beat1_sec: float) -> VSProject:
        project = self.load_project(project_id)
        pdir = self.project_dir(project_id)
        new_an, new_secs = realign_grid_from_beat1(project.analysis, project.sections, beat1_sec)
        project.analysis = new_an
        project.sections = new_secs

        aligned_wav = pdir / "work" / "aligned.wav"
        total_samples = None
        if aligned_wav.exists():
            import soundfile as sf

            total_samples = int(sf.info(str(aligned_wav)).frames)

        generate_click_track(
            project.analysis,
            project.click_config,
            pdir / "audio" / "click.wav",
            total_samples=total_samples,
        )
        project.sections = render_guide_track_and_cues(
            project.analysis,
            project.sections,
            project.guide_config,
            pdir / "audio" / "cues",
            pdir / "audio" / "voz_guia.wav",
            total_samples=total_samples,
            count_in_bars=project.click_config.count_in_bars,
        )
        return self.save_project(project)

    def fetch_lyrics_online(self, project_id: str, artist: str = "") -> VSProject:
        project = self.load_project(project_id)
        res = fetch_official_lyrics_lrclib(
            title=project.name,
            artist=artist,
            sections=project.sections,
            count_in_sec=project.analysis.count_in_sec,
        )
        if res is None:
            raise FileNotFoundError("Nenhuma letra encontrada no LRCLIB para este título.")
        lines, lyrics_txt = res
        project.lyrics_lines = lines
        project.lyrics_text = lyrics_txt
        return self.save_project(project)

    def transcribe_lyrics(self, project_id: str) -> VSProject:
        project = self.load_project(project_id)
        pdir = self.project_dir(project_id)
        lines, lyrics_txt = transcribe_project_lyrics(project, pdir)
        project.lyrics_lines = lines
        project.lyrics_text = lyrics_txt
        return self.save_project(project)

    def update_lyrics(
        self,
        project_id: str,
        lyrics_text: str,
        musical_key: Optional[str] = None,
        band_notes: Optional[str] = None,
    ) -> VSProject:
        project = self.load_project(project_id)
        project.lyrics_text = lyrics_text
        if musical_key is not None:
            project.analysis.musical_key = musical_key.strip() or project.analysis.musical_key
        if band_notes is not None:
            project.band_notes = band_notes
        return self.save_project(project)

    def transpose_project(
        self,
        project_id: str,
        semitones: int = 0,
        target_bpm: Optional[float] = None,
    ) -> VSProject:
        project = self.load_project(project_id)
        pdir = self.project_dir(project_id)
        updated = transpose_and_retempo_project(
            project, pdir, semitones=semitones, target_bpm=target_bpm
        )
        return self.save_project(updated)

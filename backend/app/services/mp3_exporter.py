"""Exportador de mixes MP3 320 kbps em Split L/R (Click+Guia no L / Instrumentos ou Vozes no R)."""
from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Literal

import numpy as np
import soundfile as sf

from app.config import RESOURCES_DIR, SAMPLE_RATE
from app.models.project import StemId, VSProject
from app.services.audio_io import apply_master_eq_and_limiter

Mp3SplitMode = Literal["instruments", "vocals", "backings"]

INSTRUMENT_STEMS = {
    StemId.BATERIA.value,
    StemId.BAIXO.value,
    StemId.GUITARRAS.value,
    StemId.VIOLAO.value,
    StemId.TECLADOS_PADS.value,
    StemId.OUTROS.value,
}
VOCAL_STEMS = {
    StemId.VOZ_PRINCIPAL.value,
    StemId.BACKINGS.value,
}


def _open_mono_sources(
    project: VSProject,
    project_dir: Path,
    allowed_ids: set[str],
) -> list[tuple[sf.SoundFile, float]]:
    ch_map = {ch.id: ch for ch in project.channels}
    opened: list[tuple[sf.SoundFile, float]] = []
    for cid in allowed_ids:
        ch = ch_map.get(cid)
        if not ch or ch.mute or not ch.file_path:
            continue
        wav = project_dir / ch.file_path
        if wav.exists():
            opened.append((sf.SoundFile(str(wav), mode="r"), float(ch.volume)))
    return opened


def _read_mono_sum(sources: list[tuple[sf.SoundFile, float]], frames: int) -> np.ndarray:
    acc = np.zeros(frames, dtype=np.float32)
    for fh, vol in sources:
        data = fh.read(frames=frames, dtype="float32", always_2d=True)
        if data.shape[0] == 0:
            continue
        mono = np.mean(data, axis=1) * np.float32(vol)
        acc[: len(mono)] += mono
    return acc


def _resolve_ffmpeg_exe() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for cand in (
        RESOURCES_DIR / "bin" / "ffmpeg.exe",
        RESOURCES_DIR / "ffmpeg.exe",
    ):
        if cand.exists():
            return str(cand)
    raise RuntimeError("FFmpeg não encontrado para exportar MP3. Verifique resources/bin/ffmpeg.exe.")


def export_split_lr_mp3(
    project: VSProject,
    project_dir: Path,
    mode: Mp3SplitMode,
    output_mp3: Path,
    bitrate: str = "320k",
) -> Path:
    """
    Gera um arquivo .mp3 estéreo Split L/R:
      - Canal L (esquerdo): Click + Voz Guia (PT-BR)
      - Canal R (direito):
          * mode="instruments" -> 6 instrumentos sem vozes
          * mode="vocals"      -> Voz Principal + Backings
          * mode="backings"    -> Apenas Backings
    """
    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    temp_wav = output_mp3.with_name(f"{output_mp3.stem}.{uuid.uuid4().hex[:8]}.tmp_split.wav")

    left_sources = _open_mono_sources(project, project_dir, {"click", "voz_guia"})
    if mode == "instruments":
        right_ids = INSTRUMENT_STEMS
    elif mode == "backings":
        right_ids = {StemId.BACKINGS.value}
    else:
        right_ids = VOCAL_STEMS
    right_sources = _open_mono_sources(project, project_dir, right_ids)

    all_handles = [fh for fh, _ in left_sources + right_sources]
    total_frames = max((int(fh.frames) for fh in all_handles), default=0)
    if total_frames == 0:
        for fh in all_handles:
            fh.close()
        raise RuntimeError("Nenhuma faixa de áudio encontrada para exportar o MP3.")

    chunk = 65536
    try:
        # Primeira passada rápida: calcula pico global de L e R para evitar clipping mantendo volume firme
        peak_l = 1e-6
        peak_r = 1e-6
        pos = 0
        while pos < total_frames:
            n = min(chunk, total_frames - pos)
            l_buf = _read_mono_sum(left_sources, n)
            r_buf = _read_mono_sum(right_sources, n)
            peak_l = max(peak_l, float(np.max(np.abs(l_buf))))
            peak_r = max(peak_r, float(np.max(np.abs(r_buf))))
            pos += n

        gain_l = min(1.0, 0.92 / peak_l) if peak_l > 0.92 else 1.0
        gain_r = min(1.0, 0.92 / peak_r) if peak_r > 0.92 else 1.0

        for fh in all_handles:
            fh.seek(0)

        with sf.SoundFile(
            str(temp_wav), mode="w", samplerate=SAMPLE_RATE, channels=2, subtype="PCM_24"
        ) as out_wav:
            eq = project.master_eq
            pos = 0
            while pos < total_frames:
                n = min(chunk, total_frames - pos)
                l_buf = _read_mono_sum(left_sources, n) * np.float32(gain_l)
                r_buf = _read_mono_sum(right_sources, n) * np.float32(gain_r)
                r_proc = apply_master_eq_and_limiter(
                    r_buf[:, None],
                    sr=SAMPLE_RATE,
                    low_db=eq.low_db,
                    mid_db=eq.mid_db,
                    high_db=eq.high_db,
                    limiter_enabled=eq.limiter_enabled,
                )[:, 0]
                if eq.limiter_enabled:
                    l_buf = apply_master_eq_and_limiter(
                        l_buf[:, None],
                        sr=SAMPLE_RATE,
                        low_db=0.0,
                        mid_db=0.0,
                        high_db=0.0,
                        limiter_enabled=True,
                    )[:, 0]
                stereo = np.stack([l_buf, r_proc], axis=1)
                out_wav.write(np.clip(stereo, -0.99, 0.99))
                pos += n
    finally:
        for fh in all_handles:
            try:
                fh.close()
            except Exception:
                pass

    ffmpeg_exe = _resolve_ffmpeg_exe()
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        str(temp_wav),
        "-codec:a",
        "libmp3lame",
        "-b:a",
        bitrate,
        str(output_mp3),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if temp_wav.exists():
        try:
            temp_wav.unlink()
        except OSError:
            pass
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg falhou ao codificar MP3: {proc.stderr.strip()}")
    return output_mp3

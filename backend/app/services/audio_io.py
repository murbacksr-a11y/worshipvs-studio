"""Utilitários de I/O de áudio, normalização e gerenciamento de memória."""
from __future__ import annotations

import gc
import logging
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np
import psutil
import soundfile as sf

from app.config import SAMPLE_RATE

logger = logging.getLogger("worshipvs.audio_io")


def get_ram_usage_mb() -> float:
    """Retorna o consumo atual de memória RAM do processo em MB."""
    return psutil.Process().memory_info().rss / (1024 * 1024)


def free_memory() -> None:
    """Libera memória Python e caches PyTorch entre estágios pesados."""
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass
    logger.info("Memória liberada. Uso atual do processo: %.1f MB", get_ram_usage_mb())


def decode_to_wav(
    input_path: Path,
    output_wav: Path,
    target_sr: int = SAMPLE_RATE,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[float, int]:
    """Converte qualquer áudio (.mp3, .wav, etc.) para WAV estéreo 32-bit float."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    if progress_cb:
        progress_cb("Convertendo áudio para WAV padrão (44.1 kHz / 32-bit float)...")

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "2",
        "-ar",
        str(target_sr),
        "-c:a",
        "pcm_f32le",
        str(output_wav),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg falhou: {proc.stderr.strip()}")
    except FileNotFoundError:
        # Fallback direto via soundfile caso seja WAV e FFmpeg não esteja no PATH
        data, sr = sf.read(str(input_path), dtype="float32", always_2d=True)
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        elif data.shape[1] > 2:
            data = data[:, :2]
        if sr != target_sr:
            import librosa

            data = librosa.resample(data.T, orig_sr=sr, target_sr=target_sr).T
        sf.write(str(output_wav), data, target_sr, subtype="FLOAT")

    info = sf.info(str(output_wav))
    return float(info.duration), int(info.samplerate)


def compute_waveform_peaks(wav_path: Path, num_points: int = 800) -> list[float]:
    """Calcula envoltória de picos normalizada [0..1] para visualização na timeline."""
    data, _ = sf.read(str(wav_path), dtype="float32", always_2d=True)
    mono = np.mean(np.abs(data), axis=1)
    if len(mono) == 0:
        return [0.0] * num_points
    chunk_size = max(1, len(mono) // num_points)
    usable = (len(mono) // chunk_size) * chunk_size
    if usable == 0:
        peak = float(np.max(mono)) or 1.0
        return [float(x / peak) for x in mono[:num_points]]
    reshaped = mono[:usable].reshape(-1, chunk_size)
    peaks = np.max(reshaped, axis=1)[:num_points]
    max_peak = float(np.max(peaks))
    if max_peak > 1e-6:
        peaks = peaks / max_peak
    return [round(float(v), 4) for v in peaks]


def read_stereo(wav_path: Path) -> tuple[np.ndarray, int]:
    """Lê um arquivo WAV sempre no formato (samples, 2) float32."""
    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    return data, int(sr)


def write_stereo(wav_path: Path, data: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    """Grava array (samples, 2) float32 em WAV de alta qualidade (24-bit PCM)."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    peak = float(np.max(np.abs(data))) if len(data) > 0 else 0.0
    if peak > 0.99:
        data = data * (0.98 / peak)
    sf.write(str(wav_path), data.astype(np.float32), sr, subtype="PCM_24")


def apply_master_eq_and_limiter(
    audio: np.ndarray,
    sr: int = SAMPLE_RATE,
    low_db: float = 0.0,
    mid_db: float = 0.0,
    high_db: float = 0.0,
    limiter_enabled: bool = True,
) -> np.ndarray:
    """
    EQ de 3 bandas leve (Grave <180Hz, Médio 180-3.5kHz, Agudo >3.5kHz) + Limiter -1 dBFS.
    Possui fast-path com custo quase zero quando bandas estão em 0 dB e não há sobrecarga.
    """
    if len(audio) == 0:
        return audio
    out = audio
    if abs(low_db) > 0.05 or abs(mid_db) > 0.05 or abs(high_db) > 0.05:
        from scipy.signal import butter, sosfilt

        sos_lp = butter(2, 180.0, btype="lowpass", fs=sr, output="sos")
        sos_hp = butter(2, 3500.0, btype="highpass", fs=sr, output="sos")
        g_low = float(10.0 ** (np.clip(low_db, -12.0, 12.0) / 20.0)) - 1.0
        g_mid = float(10.0 ** (np.clip(mid_db, -12.0, 12.0) / 20.0)) - 1.0
        g_high = float(10.0 ** (np.clip(high_db, -12.0, 12.0) / 20.0)) - 1.0

        low_band = sosfilt(sos_lp, out, axis=0)
        high_band = sosfilt(sos_hp, out, axis=0)
        mid_band = out - low_band - high_band
        out = (out + g_low * low_band + g_mid * mid_band + g_high * high_band).astype(np.float32)

    if limiter_enabled:
        ceil = np.float32(0.891)  # ~ -1.0 dBFS True Peak seguro
        peak = float(np.max(np.abs(out)))
        if peak > float(ceil):
            if out is audio:
                out = audio.copy()
            over = np.abs(out) > ceil
            # Soft knee acima de -1 dBFS mantendo dinâmica natural até 0.891
            excess = np.abs(out[over]) - ceil
            out[over] = np.sign(out[over]) * (ceil + np.float32(0.09) * np.tanh(excess / np.float32(0.18)))
    return out


def normalize_stereo_file_safe(wav_path: Path, target_dbfs: float = -1.0) -> None:
    """Normaliza com segurança para pico máximo em -1 dBFS se o stem estiver muito baixo ou clipando."""
    if not wav_path.exists():
        return
    data, sr = read_stereo(wav_path)
    peak = float(np.max(np.abs(data))) if len(data) > 0 else 0.0
    if peak < 1e-4:
        return
    target_lin = float(10.0 ** (target_dbfs / 20.0))
    gain = target_lin / peak
    # Só ajusta se estiver muito baixo (< 0.45) ou acima de -0.5 dBFS (> 0.94)
    if peak > 0.94 or (0.01 < peak < 0.45):
        gain = min(gain, 4.0)
        write_stereo(wav_path, (data * np.float32(gain)).astype(np.float32), sr)

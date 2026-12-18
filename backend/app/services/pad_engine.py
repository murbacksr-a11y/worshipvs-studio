"""Motor de Pads Contínuos (5 modelos worship x 12 tons) com loop perfeito e suporte a WAVs customizados."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

import librosa
import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt

from app.config import MODELS_DIR, RESOURCES_DIR, SAMPLE_RATE

logger = logging.getLogger("worshipvs.pad_engine")

PadModelId = Literal[
    "warm_analog",
    "shimmer_worship",
    "strings_orchestra",
    "organ_swell",
    "ambient_drone",
]

PAD_MODELS: list[dict[str, str]] = [
    {
        "id": "warm_analog",
        "name": "Warm Analog Worship",
        "description": "Pad analógico quente com sub grave e filtro suave",
    },
    {
        "id": "shimmer_worship",
        "name": "Shimmer Atmosférico",
        "description": "Oitavas brilhantes e modulação estéreo para adoração",
    },
    {
        "id": "strings_orchestra",
        "name": "Strings / Orquestra",
        "description": "Cordas sustentadas quentes para ministração",
    },
    {
        "id": "organ_swell",
        "name": "Organ / B3 Swell",
        "description": "Órgão worship encorpado com vibrato sutil",
    },
    {
        "id": "ambient_drone",
        "name": "Ambient Drone Suave",
        "description": "Fundo minimalista limpo para oração e palavra",
    },
]

PAD_KEYS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

_ENHARMONIC_MAP = {
    "DB": "C#",
    "D#": "Eb",
    "EB": "Eb",
    "GB": "F#",
    "G#": "Ab",
    "AB": "Ab",
    "A#": "Bb",
    "BB": "Bb",
}

_BASE_FREQ_C2 = 65.40639  # Dó2 (~65.4 Hz)
_KEY_SEMITONES = {k: i for i, k in enumerate(PAD_KEYS)}
_PAD_CACHE: dict[tuple[str, str], np.ndarray] = {}


def normalize_pad_key(musical_key: str) -> str:
    """Normaliza tonalidade (ex: 'Am', 'Db', 'G#m') para um dos 12 tons base dos Pads."""
    raw = (musical_key or "C").strip()
    if raw.lower().endswith("m") and len(raw) >= 2:
        raw = raw[:-1]
    up = raw.upper()
    if up in _ENHARMONIC_MAP:
        return _ENHARMONIC_MAP[up]
    for k in PAD_KEYS:
        if k.upper() == up:
            return k
    return "C"


def _find_custom_pad_wav(model_id: str, key: str) -> Path | None:
    safe_key = key.replace("#", "s")
    for root in (RESOURCES_DIR / "pads" / model_id, MODELS_DIR / "pads" / model_id):
        if not root.exists():
            continue
        for candidate in (f"{key}.wav", f"{safe_key}.wav", f"Pad - {key}.wav"):
            p = root / candidate
            if p.exists():
                return p
    return None


def _synthesize_seamless_pad(model_id: str, key: str, duration_sec: float = 8.0, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Sintetiza loop estéreo de alta fidelidade (voicing aberto Tônica+5ª+8ª) sem cliques na emenda."""
    semi = _KEY_SEMITONES.get(key, 0)
    # Mantém grave confortável entre F2 e E3 (~87 Hz a ~165 Hz) para sonar encorpado em PAs e fones
    octave_shift = 12 if semi < 5 else 0
    f0 = _BASE_FREQ_C2 * (2.0 ** ((semi + octave_shift) / 12.0))

    fade_sec = 0.8
    fade_n = int(round(fade_sec * sr))
    loop_n = int(round(duration_sec * sr))
    total_gen = (fade_n * 2) + loop_n
    t = np.arange(total_gen, dtype=np.float64) / sr

    def _tone(freq: float, detune_cents: float = 0.0) -> np.ndarray:
        f = freq * (2.0 ** (detune_cents / 1200.0))
        return np.sin(2.0 * np.pi * f * t)

    if model_id == "shimmer_worship":
        lfo_l = 0.85 + 0.15 * np.sin(2.0 * np.pi * 0.25 * t)
        lfo_r = 0.85 + 0.15 * np.sin(2.0 * np.pi * 0.25 * t + np.pi * 0.6)
        core = 0.45 * _tone(f0 * 0.5) + 0.40 * _tone(f0, -4) + 0.30 * _tone(f0 * 1.498, 3)
        shim = (
            0.28 * _tone(f0 * 2.0, -7)
            + 0.22 * _tone(f0 * 2.0, 7)
            + 0.16 * _tone(f0 * 3.0, 5)
            + 0.12 * _tone(f0 * 4.0, -5)
        )
        left = core + shim * lfo_l
        right = core + shim * lfo_r
        cutoff = 2400.0
    elif model_id == "strings_orchestra":
        vib = 0.0025 * np.sin(2.0 * np.pi * 4.5 * t)
        # Saw suave somando os primeiros 6 harmônicos com leve desafinação coral
        harm_l = np.zeros_like(t)
        harm_r = np.zeros_like(t)
        for h in range(1, 7):
            w = 1.0 / (h ** 1.15)
            harm_l += w * np.sin(2.0 * np.pi * (f0 * h * (0.998 + vib)) * t)
            harm_r += w * np.sin(2.0 * np.pi * (f0 * h * (1.002 - vib)) * t)
        fifth = 0.35 * (_tone(f0 * 1.498, -6) + _tone(f0 * 1.498, 6))
        left = harm_l * 0.55 + fifth
        right = harm_r * 0.55 + fifth
        cutoff = 1900.0
    elif model_id == "organ_swell":
        # Drawbars clássicos (16', 8', 5 1/3', 4', 2 2/3') + tremolo suave
        trem_l = 0.90 + 0.10 * np.sin(2.0 * np.pi * 1.5 * t)
        trem_r = 0.90 + 0.10 * np.sin(2.0 * np.pi * 1.5 * t + np.pi * 0.5)
        base = (
            0.35 * _tone(f0 * 0.5)
            + 0.45 * _tone(f0)
            + 0.28 * _tone(f0 * 1.5)
            + 0.22 * _tone(f0 * 2.0)
            + 0.12 * _tone(f0 * 3.0)
        )
        left = base * trem_l
        right = base * trem_r
        cutoff = 1700.0
    elif model_id == "ambient_drone":
        breath = 0.92 + 0.08 * np.sin(2.0 * np.pi * 0.125 * t)
        left = (0.50 * _tone(f0 * 0.5) + 0.50 * _tone(f0, -3) + 0.28 * _tone(f0 * 1.498, 2)) * breath
        right = (0.50 * _tone(f0 * 0.5) + 0.50 * _tone(f0, 3) + 0.28 * _tone(f0 * 1.498, -2)) * breath
        cutoff = 950.0
    else:  # warm_analog (padrão)
        swell = 0.88 + 0.12 * np.sin(2.0 * np.pi * 0.25 * t)
        saw_l = sum((1.0 / h) * np.sin(2.0 * np.pi * (f0 * 0.996 * h) * t) for h in range(1, 6))
        saw_r = sum((1.0 / h) * np.sin(2.0 * np.pi * (f0 * 1.004 * h) * t) for h in range(1, 6))
        fifth = 0.36 * _tone(f0 * 1.498) + 0.24 * _tone(f0 * 2.0)
        left = (0.45 * _tone(f0 * 0.5) + 0.42 * saw_l + fifth) * swell
        right = (0.45 * _tone(f0 * 0.5) + 0.42 * saw_r + fifth) * swell
        cutoff = 1250.0

    sos = butter(3, cutoff, btype="low", fs=sr, output="sos")
    left_f = sosfilt(sos, left).astype(np.float32)
    right_f = sosfilt(sos, right).astype(np.float32)
    stereo = np.stack([left_f, right_f], axis=1)

    # Descarta transitório inicial (0..fade_n) e faz crossfade igual de energia usando a continuação
    # imediatamente posterior ao fim do loop (fade_n + loop_n .. 2*fade_n + loop_n) para emenda sem clique.
    body = stereo[fade_n : fade_n + loop_n].copy()
    tail_overlap = stereo[fade_n + loop_n : fade_n + loop_n + fade_n]
    win = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)[:, None]
    alpha_in = np.sin(win * np.pi * 0.5)
    alpha_out = np.cos(win * np.pi * 0.5)
    body[:fade_n] = body[:fade_n] * alpha_in + tail_overlap * alpha_out

    peak = float(np.max(np.abs(body)))
    if peak > 1e-5:
        body = body * (0.42 / peak)
    return body.astype(np.float32)


def get_pad_loop_buffer(model_id: str, musical_key: str) -> np.ndarray:
    """Retorna buffer estéreo 44.1 kHz em loop contínuo perfeito para o modelo e tom solicitados."""
    valid_ids = {m["id"] for m in PAD_MODELS}
    mid = model_id if model_id in valid_ids else "warm_analog"
    key = normalize_pad_key(musical_key)
    cache_key = (mid, key)
    if cache_key in _PAD_CACHE:
        return _PAD_CACHE[cache_key]

    custom_wav = _find_custom_pad_wav(mid, key)
    if custom_wav is not None:
        try:
            data, sr = sf.read(str(custom_wav), dtype="float32", always_2d=True)
            if sr != SAMPLE_RATE:
                ch0 = librosa.resample(data[:, 0], orig_sr=sr, target_sr=SAMPLE_RATE)
                ch1 = librosa.resample(data[:, min(1, data.shape[1] - 1)], orig_sr=sr, target_sr=SAMPLE_RATE)
                data = np.stack([ch0, ch1], axis=1).astype(np.float32)
            elif data.shape[1] == 1:
                data = np.repeat(data, 2, axis=1)
            else:
                data = data[:, :2]
            peak = float(np.max(np.abs(data)))
            if peak > 1e-5:
                data = data * (0.42 / peak)
            _PAD_CACHE[cache_key] = data
            return data
        except Exception as exc:
            logger.warning("Falha ao carregar Pad WAV %s (%s); usando síntese DSP.", custom_wav, exc)

    buf = _synthesize_seamless_pad(mid, key)
    _PAD_CACHE[cache_key] = buf
    return buf

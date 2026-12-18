"""Gerador de Metrônomo (Click) usando samples reais da Multitracks.com com fallback DSP."""
from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

from app.config import MULTITRACKS_CLICKS_DIR, SAMPLE_RATE
from app.models.project import ClickConfig, MusicalAnalysis
from app.services.audio_io import write_stereo

_TIMBRE_PREFIXES = {
    "classic": "Classic",
    "gentle": "Gentle",
    "woodblock": "Woodblock",
    "cowbell": "Cowbell",
    "digital": "Digital",
    "blip": "Blip",
    "percussive": "Percussive",
    "saw": "Saw",
}


def _find_click_sample(timbre: str, role: str) -> Path | None:
    """Localiza WAV real do Click Tracks (role: accents | quarter | eighth | sixteenth)."""
    if not MULTITRACKS_CLICKS_DIR.exists():
        return None
    title = _TIMBRE_PREFIXES.get(timbre.lower())
    if not title:
        return None
    matches = list(MULTITRACKS_CLICKS_DIR.glob(f"*{title}-{role}.wav"))
    if not matches and role in ("quarter", "eighth"):
        # Digital possui accents e sixteenth; faz fallback para accents/quarter
        matches = list(MULTITRACKS_CLICKS_DIR.glob(f"*{title}-accents.wav"))
    return matches[0] if matches else None


def _load_hit(path: Path, gain: float, sr: int = SAMPLE_RATE) -> np.ndarray | None:
    if not path or not path.exists():
        return None
    data, file_sr = sf.read(str(path), dtype="float32", always_2d=True)
    mono = np.mean(data, axis=1)
    if file_sr != sr:
        mono = librosa.resample(mono, orig_sr=file_sr, target_sr=sr).astype(np.float32)
    # Recorta cauda silenciosa mantendo ataque no sample 0
    nz = np.where(np.abs(mono) > 0.002)[0]
    if len(nz) > 0:
        end_idx = min(len(mono), int(nz[-1]) + int(0.015 * sr))
        mono = mono[:end_idx]
    peak = float(np.max(np.abs(mono))) if len(mono) else 0.0
    if peak > 1e-5:
        mono = mono * (0.85 * gain / peak)
    return mono.astype(np.float32)


def _synth_click_pulse(
    freq_hz: float,
    dur_ms: float,
    gain: float,
    timbre: str,
    sr: int = SAMPLE_RATE,
) -> np.ndarray:
    n = max(64, int(sr * dur_ms / 1000.0))
    t = np.arange(n, dtype=np.float32) / sr

    if timbre == "woodblock":
        env = np.exp(-t * 55.0)
        tone = np.sin(2 * np.pi * freq_hz * t) + 0.35 * np.sin(2 * np.pi * freq_hz * 1.52 * t)
    elif timbre == "digital":
        env = np.exp(-t * 85.0)
        tone = np.tanh(2.2 * np.sin(2 * np.pi * freq_hz * t))
    else:
        sweep = freq_hz * (1.0 + 0.35 * np.exp(-t * 120.0))
        phase = 2 * np.pi * np.cumsum(sweep) / sr
        env = np.exp(-t * 70.0)
        tone = np.sin(phase)

    sig = (tone * env * gain).astype(np.float32)
    fade = min(len(sig), max(8, int(sr * 0.001)))
    sig[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
    return sig


def _place_pulse(buf: np.ndarray, sample_idx: int, pulse: np.ndarray) -> None:
    if sample_idx < 0 or sample_idx >= len(buf):
        return
    end = min(len(buf), sample_idx + len(pulse))
    buf[sample_idx:end] += pulse[: end - sample_idx]


def get_click_pulses(
    config: ClickConfig,
    sr: int = SAMPLE_RATE,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Carrega os pulsos mono (tempo 1, tempo comum e subdivisão) do timbre selecionado."""
    timbre = config.timbre
    p_beat = _load_hit(_find_click_sample(timbre, "quarter"), config.beat_gain, sr)
    if p_beat is None:
        p_beat = _synth_click_pulse(
            1050.0 if timbre != "woodblock" else 880.0, 30.0, config.beat_gain, timbre, sr
        )

    if config.accent_first_beat:
        p_accent = _load_hit(_find_click_sample(timbre, "accents"), config.accent_gain, sr)
        if p_accent is None:
            p_accent = _synth_click_pulse(
                1650.0 if timbre != "woodblock" else 1320.0, 38.0, config.accent_gain, timbre, sr
            )
    else:
        p_accent = p_beat.copy()

    sub_role = "sixteenth" if int(config.subdivision.value) >= 4 else "eighth"
    p_sub = _load_hit(_find_click_sample(timbre, sub_role), config.sub_gain, sr)
    if p_sub is None:
        p_sub = _synth_click_pulse(760.0, 20.0, config.sub_gain, timbre, sr)
    return p_accent, p_beat, p_sub


def generate_click_track(
    analysis: MusicalAnalysis,
    config: ClickConfig,
    output_wav: Path,
    total_samples: int | None = None,
    sr: int = SAMPLE_RATE,
) -> Path:
    """Renderiza faixa de metrônomo alinhada aos beats/downbeats (usando samples Multitracks ou DSP)."""
    n_samples = total_samples or max(1, int(round(analysis.duration_sec * sr)))
    mono = np.zeros(n_samples, dtype=np.float32)

    if not config.enabled or not analysis.beats:
        write_stereo(output_wav, np.stack([mono, mono], axis=1), sr)
        return output_wav

    p_accent, p_beat, p_sub = get_click_pulses(config, sr)

    beats = np.asarray(analysis.beats, dtype=np.float64)
    downbeats = np.asarray(analysis.downbeats, dtype=np.float64)

    subdiv = int(config.subdivision.value)
    for i, beat_t in enumerate(beats):
        is_downbeat = (
            len(downbeats) > 0 and float(np.min(np.abs(downbeats - beat_t))) < 0.045
        )
        pulse = p_accent if is_downbeat else p_beat
        _place_pulse(mono, int(round(beat_t * sr)), pulse)

        if subdiv > 1 and i < len(beats) - 1:
            next_t = beats[i + 1]
            dt = next_t - beat_t
            if 0.15 < dt < 2.5:
                for s in range(1, subdiv):
                    sub_t = beat_t + (dt * s) / subdiv
                    _place_pulse(mono, int(round(sub_t * sr)), p_sub)

    mono = np.clip(mono, -0.98, 0.98)
    write_stereo(output_wav, np.stack([mono, mono], axis=1), sr)
    return output_wav

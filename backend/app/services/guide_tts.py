"""Voz Guia PT-BR: Samples reais Multitracks.com (Portugese Guides) + Piper/Kokoro fallback com cache."""
from __future__ import annotations

import hashlib
import logging
import re
import wave
from pathlib import Path
from typing import Optional

import librosa
import numpy as np
import soundfile as sf

from app.config import (
    CUES_CACHE_DIR,
    KOKORO_DIR,
    MULTITRACKS_GUIDES_DIR,
    PIPER_DIR,
    SAMPLE_RATE,
)
from app.models.project import GuideVoiceConfig, MusicalAnalysis, SectionType, SongSection
from app.services.audio_io import read_stereo, write_stereo

logger = logging.getLogger("worshipvs.guide_tts")

_kokoro_instance = None
_piper_instance = None


def _get_kokoro():
    global _kokoro_instance
    if _kokoro_instance is not None:
        return _kokoro_instance
    onnx_path = KOKORO_DIR / "kokoro-v1.0.onnx"
    voices_path = KOKORO_DIR / "voices-v1.0.bin"
    if not (onnx_path.exists() and voices_path.exists()):
        return None
    try:
        from kokoro_onnx import Kokoro

        _kokoro_instance = Kokoro(str(onnx_path), str(voices_path))
        return _kokoro_instance
    except Exception as exc:
        logger.warning("Não foi possível carregar Kokoro ONNX: %s", exc)
        return None


def _get_piper():
    global _piper_instance
    if _piper_instance is not None:
        return _piper_instance
    onnx_path = PIPER_DIR / "pt_BR-faber-medium.onnx"
    if not onnx_path.exists():
        return None
    try:
        from piper_tts import PiperVoice

        _piper_instance = PiperVoice.load(str(onnx_path))
        return _piper_instance
    except Exception as exc:
        logger.warning("Não foi possível carregar Piper PT-BR: %s", exc)
        return None


def _trim_and_normalize_mono(audio: np.ndarray, sr: int, target_sr: int = SAMPLE_RATE) -> np.ndarray:
    if audio.ndim > 1:
        audio = np.mean(audio, axis=1)
    audio = audio.astype(np.float32)
    if sr != target_sr:
        audio = librosa.resample(audio, orig_sr=sr, target_sr=target_sr).astype(np.float32)
    if len(audio) > 0:
        trimmed, _ = librosa.effects.trim(audio, top_db=36)
        if len(trimmed) > 0:
            audio = trimmed
    peak = float(np.max(np.abs(audio))) if len(audio) > 0 else 0.0
    if peak > 1e-5:
        audio = audio * (0.90 / peak)
    return audio


def _load_sample_mono(wav_path: Path) -> np.ndarray:
    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    return _trim_and_normalize_mono(data, int(sr), SAMPLE_RATE)


def _find_guide_wav(filename: str) -> Path | None:
    for sub in ("Song Sections", "Dynamic Cues"):
        p = MULTITRACKS_GUIDES_DIR / sub / filename
        if p.exists():
            return p
    return None


def _resolve_multitracks_files(cue_text: str, section: SongSection | None = None, is_loop: bool = False) -> list[Path]:
    """
    Mapeia uma seção/frase PT-BR para os arquivos reais da pasta Portugese Guides.
    Retorna lista de WAVs para concatenar (ou lista vazia se for frase livre customizada).
    """
    if not MULTITRACKS_GUIDES_DIR.exists():
        return []

    txt = cue_text.strip().lower()
    txt_clean = re.sub(r"[.,!?;:]", " ", txt)
    txt_clean = re.sub(r"\s+", " ", txt_clean).strip()

    # Contagens unitárias
    token_map = {
        "1": "Portugese - 1.wav",
        "um": "Portugese - 1.wav",
        "2": "Portugese - 2.wav",
        "dois": "Portugese - 2.wav",
        "3": "Portugese - 3.wav",
        "três": "Portugese - 3.wav",
        "tres": "Portugese - 3.wav",
        "4": "Portugese - 4.wav",
        "quatro": "Portugese - 4.wav",
        "5": "Portugese - 5.wav",
        "cinco": "Portugese - 5.wav",
        "6": "Portugese - 6.wav",
        "seis": "Portugese - 6.wav",
    }
    if txt_clean in token_map:
        p = _find_guide_wav(token_map[txt_clean])
        return [p] if p else []

    # Quando for cue de loop ("Repetindo X"), combina "Tag.wav" ("Repete.") + seção
    if is_loop or txt_clean.startswith("repetindo") or txt_clean.startswith("repete"):
        tag_wav = _find_guide_wav("Portugese - Tag.wav")
        sec_wavs = _resolve_section_wav(section, txt_clean.replace("repetindo", "").replace("repete", "").strip())
        out: list[Path] = []
        if tag_wav:
            out.append(tag_wav)
        out.extend(sec_wavs)
        return out

    # Verifica se corresponde ao nome da seção (ex: "Refrão", "Verso 2", "Introdução")
    if section is not None:
        sec_default = re.sub(r"[.,!?;:]", " ", section.name.lower()).strip()
        sec_type_l = section.type.value.lower()
        if txt_clean in (sec_default, sec_type_l, "introdução", "intro", "introdução 1 2 3 4"):
            # Prefere o nome completo numerado (ex: "Verso 2") para acionar WAVs numerados da Multitracks
            return _resolve_section_wav(section, sec_default if re.search(r"\b[1-6]\b", sec_default) else txt_clean)

    # Tentativa por palavras-chave padrão mesmo sem section object
    return _resolve_section_wav(section, txt_clean)


def _resolve_section_wav(section: SongSection | None, hint: str = "") -> list[Path]:
    h = hint.lower().strip()
    num_match = re.search(r"\b([1-6])\b", h)
    num = num_match.group(1) if num_match else ""

    if section is not None and not h:
        h = section.name.lower()
        num_match = re.search(r"\b([1-6])\b", h)
        num = num_match.group(1) if num_match else ""

    candidates: list[str] = []
    sec_type = section.type if section else None

    if "intro" in h or sec_type == SectionType.INTRO:
        candidates = ["Portugese - Intro.wav"]
    elif "pré" in h or "pre" in h or sec_type == SectionType.PRE_REFRAO:
        if num in ("1", "2", "3", "4"):
            candidates.append(f"Portugese - Pre Chorus {num}.wav")
        candidates.append("Portugese - Pre Chorus.wav")
    elif "refrão" in h or "refrao" in h or "chorus" in h or sec_type == SectionType.REFRAO:
        if num in ("1", "2", "3", "4"):
            candidates.append(f"Portugese - Chorus {num}.wav")
        candidates.append("Portugese - Chorus.wav")
    elif "verso" in h or "verse" in h or sec_type == SectionType.VERSO:
        if num in ("1", "2", "3", "4", "5", "6"):
            candidates.append(f"Portugese - Verse {num}.wav")
        candidates.append("Portugese - Verse.wav")
    elif "ponte" in h or "bridge" in h or sec_type == SectionType.PONTE:
        if num in ("1", "2", "3", "4"):
            candidates.append(f"Portugese - Bridge {num}.wav")
        candidates.append("Portugese - Bridge.wav")
    elif "solo" in h or sec_type == SectionType.SOLO:
        candidates = ["Portugese - Solo.wav"]
    elif "ministra" in h or sec_type == SectionType.MINISTRANDO:
        candidates = ["Portugese - Exhortation.wav", "Portugese - Instrumental.wav"]
    elif "final" in h or "saída" in h or "saida" in h or sec_type == SectionType.FINAL:
        candidates = ["Portugese - Ending.wav", "Portugese - Outro.wav"]
    elif "última" in h or "ultima" in h:
        candidates = ["Portugese - Last Time.wav"]

    for fname in candidates:
        p = _find_guide_wav(fname)
        if p:
            return [p]
    return []


def _normalize_ptbr_tts(text: str) -> str:
    t = text.strip()
    replacements = {
        "Pré-Refrão": "Pré refrão",
        "pré-refrão": "pré refrão",
        "Intro": "Introdução",
        "1, 2, 3, 4": "um. dois. três. quatro",
    }
    for old, new in replacements.items():
        t = t.replace(old, new)
    t = re.sub(r"\s+", " ", t)
    if t and t[-1] not in ".!?":
        t += "."
    return t


def _fallback_beep_cue(duration_sec: float = 0.35, sr: int = SAMPLE_RATE) -> np.ndarray:
    n = int(sr * duration_sec)
    t = np.arange(n, dtype=np.float32) / sr
    env = np.exp(-t * 9.0)
    return (0.45 * np.sin(2 * np.pi * 880.0 * t) * env).astype(np.float32)


def _synth_tts_token_mono(text: str, voice_id: str, speed: float) -> np.ndarray:
    """Sintetiza frase/token via Piper ou Kokoro com cache em disco."""
    CUES_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    clean_text = _normalize_ptbr_tts(text)
    key = hashlib.sha1(f"{voice_id}|{speed:.2f}|{clean_text}".encode("utf-8")).hexdigest()[:16]
    cache_wav = CUES_CACHE_DIR / f"{voice_id}_{key}.wav"
    if cache_wav.exists():
        return _load_sample_mono(cache_wav)

    mono: np.ndarray | None = None
    if voice_id in ("piper_faber", "multitracks_ptbr"):
        piper = _get_piper()
        if piper is not None:
            from piper_tts.config import SynthesisConfig

            tmp_wav = CUES_CACHE_DIR / f"_tmp_{key}.wav"
            syn_cfg = SynthesisConfig(length_scale=round(1.0 / max(speed, 0.5), 3))
            with wave.open(str(tmp_wav), "wb") as wf:
                piper.synthesize_wav(clean_text, wf, syn_config=syn_cfg)
            mono = _load_sample_mono(tmp_wav)
            tmp_wav.unlink(missing_ok=True)

    if mono is None:
        kokoro = _get_kokoro()
        k_voice = voice_id if voice_id in ("pf_dora", "pm_alex", "pm_santa") else "pf_dora"
        if kokoro is not None:
            samples, sr = kokoro.create(clean_text, voice=k_voice, speed=speed, lang="pt-br")
            mono = _trim_and_normalize_mono(np.asarray(samples, dtype=np.float32), int(sr), SAMPLE_RATE)

    if mono is None:
        mono = _fallback_beep_cue()

    write_stereo(cache_wav, np.stack([mono, mono], axis=1), SAMPLE_RATE)
    return mono


def synthesize_cue_wav(
    text: str,
    output_wav: Path,
    voice_id: str = "multitracks_ptbr",
    speed: float = 1.05,
    custom_wav: Optional[Path] = None,
    section: SongSection | None = None,
    is_loop: bool = False,
) -> Path:
    """Gera WAV estéreo 44.1kHz priorizando os samples Portugese Guides da Multitracks.com."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    if custom_wav and custom_wav.exists():
        data, sr = read_stereo(custom_wav)
        mono = _trim_and_normalize_mono(data, sr, SAMPLE_RATE)
        write_stereo(output_wav, np.stack([mono, mono], axis=1), SAMPLE_RATE)
        return output_wav

    mono: np.ndarray | None = None
    if voice_id == "multitracks_ptbr":
        sample_files = _resolve_multitracks_files(text, section=section, is_loop=is_loop)
        if sample_files:
            parts: list[np.ndarray] = []
            gap = np.zeros(int(0.08 * SAMPLE_RATE), dtype=np.float32)
            for idx, sf_path in enumerate(sample_files):
                if idx > 0:
                    parts.append(gap)
                parts.append(_load_sample_mono(sf_path))
            mono = np.concatenate(parts)

    if mono is None:
        if voice_id == "multitracks_ptbr":
            logger.warning(
                "Sample Multitracks não encontrado para '%s' (seção=%s); usando fallback TTS.",
                text,
                section.name if section else None,
            )
        # Para evitar gagueira de frases longas no TTS, separa números se houver vírgula
        if "," in text and any(d in text for d in ("1", "2", "3", "4")):
            tokens = [t.strip() for t in text.split(",") if t.strip()]
            gap = np.zeros(int(0.10 * SAMPLE_RATE), dtype=np.float32)
            parts = []
            for idx, tok in enumerate(tokens):
                if idx > 0:
                    parts.append(gap)
                parts.append(_synth_tts_token_mono(tok, voice_id, speed))
            mono = np.concatenate(parts)
        else:
            mono = _synth_tts_token_mono(text, voice_id, speed)

    write_stereo(output_wav, np.stack([mono, mono], axis=1), SAMPLE_RATE)
    return output_wav


def _place_mono(timeline: np.ndarray, start_sec: float, clip: np.ndarray) -> None:
    s0 = max(0, int(round(start_sec * SAMPLE_RATE)))
    s1 = min(len(timeline), s0 + len(clip))
    if s1 > s0:
        timeline[s0:s1] += clip[: s1 - s0]


def _compute_cue_start_sec(
    sec_start: float,
    cue_dur: float,
    analysis: MusicalAnalysis,
    lead_in_beats: float,
) -> float:
    """
    Ancora a Voz Guia no Tempo 1 real (`downbeat`) do compasso imediatamente anterior à seção.
    Se a fala for maior que aquele compasso, recua mais 1 compasso inteiro (2 compassos antes),
    mantendo a fala sempre cravada no Click 1 mesmo em músicas ao vivo com BPM variável.
    """
    dbs = analysis.downbeats or []
    if dbs:
        idx = int(np.searchsorted(dbs, sec_start - 0.05, side="left")) - 1
        if idx >= 0:
            bar_start = float(dbs[idx])
            if (sec_start - bar_start) >= (cue_dur + 0.05):
                return max(0.0, bar_start)
            if idx >= 1:
                return max(0.0, float(dbs[idx - 1]))
            return max(0.0, bar_start)
    beat_dur = 60.0 / max(analysis.bpm_mean, 40.0)
    lead_sec = max(cue_dur + 0.12, lead_in_beats * beat_dur)
    return max(0.0, sec_start - lead_sec)


def should_announce_section_cue(
    idx: int,
    sections: list[SongSection],
    analysis: MusicalAnalysis,
    lead_in_beats: float = 4.0,
) -> bool:
    """
    Regra única (Live + REAPER) decidindo se a seção `idx` deve ter anúncio de Voz Guia na timeline:
      - Seção 0 já anunciada na pré-contagem ('Introdução, 1, 2, 3, 4') quando há count_in_sec > 0.5.
      - Bloqueia anúncio prematuro de 'Verso' / 'Intro' que invadiria a contagem ou os primeiros compassos da Intro.
      - Bloqueia repetições idênticas muito próximas.
    """
    sec = sections[idx]
    beats_per_bar = (
        3 if analysis.time_signature == "3/4" else (6 if analysis.time_signature == "6/8" else 4)
    )
    beat_dur = 60.0 / max(analysis.bpm_mean, 40.0)
    bar_dur = beat_dur * beats_per_bar

    if idx == 0 and analysis.count_in_sec > 0.5:
        return False

    if analysis.count_in_sec > 0.5:
        dist_from_entry = sec.start_sec - analysis.count_in_sec
        est_cue_start = sec.start_sec - max(1.0, lead_in_beats * beat_dur)
        if sec.type == SectionType.INTRO and dist_from_entry < bar_dur * 3.0:
            return False
        if est_cue_start < analysis.count_in_sec + 0.25 or dist_from_entry < bar_dur * 3.5:
            return False

    min_lead_sec = bar_dur * 1.5
    if idx > 0 and sections[idx - 1].type == sec.type and (sec.start_sec - sections[idx - 1].start_sec) < min_lead_sec:
        return False

    return True


def render_guide_track_and_cues(
    analysis: MusicalAnalysis,
    sections: list[SongSection],
    config: GuideVoiceConfig,
    cues_dir: Path,
    output_wav: Path,
    total_samples: int | None = None,
    count_in_bars: int = 2,
) -> list[SongSection]:
    """
    Gera cues individuais e renderiza a trilha de Voz Guia:
      - Na abertura (pré-contagem de 2 compassos): Compasso 1 = 'Introdução',
        Compasso 2 = '1', '2', '3', '4' cravados em cada tempo do click antes das tracks!
      - Nas seções seguintes: cue posicionada exatamente antes da virada.
    """
    cues_dir.mkdir(parents=True, exist_ok=True)
    n_samples = total_samples or max(1, int(round(analysis.duration_sec * SAMPLE_RATE)))
    timeline = np.zeros(n_samples, dtype=np.float32)

    beats_per_bar = (
        3 if analysis.time_signature == "3/4" else (6 if analysis.time_signature == "6/8" else 4)
    )

    # Renderiza pré-contagem cravada nas batidas iniciais quando há count_in_sec > 0
    if config.enabled and analysis.count_in_sec > 0.5 and len(analysis.beats) >= beats_per_bar:
        intro_wav = cues_dir / "countin_intro.wav"
        synthesize_cue_wav(
            "Introdução",
            intro_wav,
            voice_id=config.voice_id,
            speed=config.speed,
            section=sections[0] if sections else None,
        )
        intro_clip = _load_sample_mono(intro_wav)

        count_numbers = ["1", "2", "3", "4", "5", "6"][:beats_per_bar]
        num_clips: list[np.ndarray] = []
        for num in count_numbers:
            nw = cues_dir / f"countin_{num}.wav"
            synthesize_cue_wav(num, nw, voice_id=config.voice_id, speed=config.speed)
            num_clips.append(_load_sample_mono(nw))

        if count_in_bars >= 2 and len(analysis.beats) >= beats_per_bar * 2:
            # Compasso 1 tempo 1: "Introdução" | Compasso 2 tempos 1..4: "1, 2, 3, 4"
            _place_mono(timeline, analysis.beats[0], intro_clip)
            for b_idx, clip in enumerate(num_clips):
                _place_mono(timeline, analysis.beats[beats_per_bar + b_idx], clip)
        else:
            # 1 compasso: anuncia '1, 2, 3, 4' cravado nos tempos do compasso
            logger.info("Pré-contagem configurada em 1 compasso; padrão recomendado é 2 (Intro + 1-4).")
            for b_idx, clip in enumerate(num_clips):
                _place_mono(timeline, analysis.beats[b_idx], clip)

    updated_sections: list[SongSection] = []
    for idx, sec in enumerate(sections):
        cue_rel = f"audio/cues/cue_{sec.id}.wav"
        loop_rel = f"audio/cues/loop_{sec.id}.wav"
        cue_path = cues_dir / f"cue_{sec.id}.wav"
        loop_path = cues_dir / f"loop_{sec.id}.wav"

        cue_text = sec.cue_text or ("Introdução" if idx == 0 else sec.name)
        loop_text = sec.loop_cue_text or f"Repetindo {sec.type.value}"

        custom_path = Path(sec.custom_cue_wav) if sec.custom_cue_wav else None
        synthesize_cue_wav(
            cue_text,
            cue_path,
            voice_id=config.voice_id,
            speed=config.speed,
            custom_wav=custom_path,
            section=sec,
            is_loop=False,
        )
        synthesize_cue_wav(
            loop_text,
            loop_path,
            voice_id=config.voice_id,
            speed=config.speed,
            section=sec,
            is_loop=True,
        )

        should_place_on_timeline = config.enabled and should_announce_section_cue(
            idx, sections, analysis, config.lead_in_beats
        )

        if should_place_on_timeline:
            cue_mono = _load_sample_mono(cue_path)
            cue_dur = len(cue_mono) / SAMPLE_RATE
            start_sec = (
                max(0.0, sec.start_sec)
                if (idx == 0 and sec.start_sec < 1.5)
                else _compute_cue_start_sec(sec.start_sec, cue_dur, analysis, config.lead_in_beats)
            )
            if idx > 0 and analysis.count_in_sec > 0.5:
                start_sec = max(analysis.count_in_sec + 0.25, start_sec)
            _place_mono(timeline, start_sec, cue_mono)

        updated_sections.append(
            sec.model_copy(
                update={
                    "cue_text": cue_text,
                    "loop_cue_text": loop_text,
                    "cue_file": cue_rel,
                    "loop_cue_file": loop_rel,
                }
            )
        )

    timeline = np.clip(timeline, -0.98, 0.98)
    write_stereo(output_wav, np.stack([timeline, timeline], axis=1), SAMPLE_RATE)
    return updated_sections


def build_countin_cue_sequence(
    label_text: str,
    bpm: float,
    beats_per_bar: int,
    cues_dir: Path,
    label_voice_id: str = "multitracks_ptbr",
    speed: float = 1.05,
    section: SongSection | None = None,
) -> np.ndarray:
    """
    Constrói sequência estéreo exata de 2 compassos no BPM informado:
      - Compasso 1, tempo 1: anuncia `label_text` (ex: 'Espontâneo' via Piper PT-BR offline ou Seção)
      - Compasso 2, tempos 1..N: conta '1, 2, 3, 4' em voz real Multitracks no BPM da música.
    """
    cues_dir.mkdir(parents=True, exist_ok=True)
    beat_dur = 60.0 / max(bpm, 40.0)
    bar_dur = beat_dur * beats_per_bar
    total_samples = max(1, int(round(2.0 * bar_dur * SAMPLE_RATE)))
    timeline = np.zeros(total_samples, dtype=np.float32)

    safe_tag = re.sub(r"[^a-zA-Z0-9_-]", "_", label_text.lower())[:24] or "cue"
    label_wav = cues_dir / f"spont_lbl_{label_voice_id}_{safe_tag}.wav"
    if not label_wav.exists():
        synthesize_cue_wav(
            label_text,
            label_wav,
            voice_id=label_voice_id,
            speed=speed,
            section=section,
        )
    lbl_clip = _load_sample_mono(label_wav)
    _place_mono(timeline, 0.0, lbl_clip)

    for b_idx, num in enumerate(["1", "2", "3", "4", "5", "6"][:beats_per_bar]):
        nw = cues_dir / f"countin_{num}.wav"
        if not nw.exists():
            synthesize_cue_wav(num, nw, voice_id="multitracks_ptbr", speed=speed)
        num_clip = _load_sample_mono(nw)
        _place_mono(timeline, bar_dur + (b_idx * beat_dur), num_clip)

    timeline = np.clip(timeline, -0.98, 0.98)
    return np.stack([timeline, timeline], axis=1).astype(np.float32)

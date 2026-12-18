"""Orquestrador em cascata para separação de 8 stems com máxima fidelidade e proteção de RAM."""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

import librosa
import numpy as np
from scipy.signal import butter, sosfiltfilt

from app.config import BACKEND_DIR, IS_FROZEN, IS_LOW_RAM, SAMPLE_RATE, SEPARATOR_DIR
from app.models.project import ProcessingProfile, StemId
from app.services.audio_io import free_memory, read_stereo, write_stereo

logger = logging.getLogger("worshipvs.stem_separator")

MODEL_VOCALS_MASTER = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
MODEL_KARAOKE = "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt"
MODEL_VOCALS_CPU_MDX = "UVR-MDX-NET-Inst_HQ_3.onnx"
MODEL_KARAOKE_CPU_MDX = "UVR_MDXNET_KARA_2.onnx"
MODEL_6STEMS = "htdemucs_6s.yaml"


def _match_length(audio: np.ndarray, target_len: int) -> np.ndarray:
    if audio.shape[0] == target_len:
        return audio
    if audio.shape[0] > target_len:
        return audio[:target_len]
    pad = np.zeros((target_len - audio.shape[0], audio.shape[1]), dtype=np.float32)
    return np.vstack([audio, pad])


def _run_stage_subprocess(
    input_wav: Path,
    stage_dir: Path,
    model_name: str,
    segment_size: int = 256,
    stage_label: str = "",
    stage_cb: Callable[[str], None] | None = None,
) -> list[Path]:
    """Executa cada estágio pesado em um processo filho com progresso em tempo real e liberação total de RAM."""
    import re

    stage_dir.mkdir(parents=True, exist_ok=True)
    manifest = stage_dir / "manifest.json"
    if manifest.exists():
        manifest.unlink()

    effective_segment = min(segment_size, 128) if IS_LOW_RAM else segment_size
    worker_args = [
        "--input",
        str(input_wav),
        "--output-dir",
        str(stage_dir),
        "--model",
        model_name,
        "--model-dir",
        str(SEPARATOR_DIR),
        "--segment-size",
        str(effective_segment),
        "--manifest",
        str(manifest),
    ]
    if IS_FROZEN:
        cmd = [sys.executable, "--stem-worker", *worker_args]
    else:
        cmd = [sys.executable, "-m", "app.services.stem_worker", *worker_args]

    proc = subprocess.Popen(
        cmd,
        cwd=str(BACKEND_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    tail_lines: list[str] = []
    last_pct = -1
    buf = ""
    assert proc.stdout is not None
    while True:
        ch = proc.stdout.read(1)
        if ch == "" and proc.poll() is not None:
            break
        if ch in ("\r", "\n"):
            line = buf.strip()
            buf = ""
            if line:
                tail_lines.append(line)
                if len(tail_lines) > 25:
                    tail_lines.pop(0)
                m = re.search(r"(\d{1,3})%\|", line)
                if m and stage_cb:
                    pct = int(m.group(1))
                    if pct >= last_pct + 10 or pct == 100:
                        last_pct = pct
                        stage_cb(f"{stage_label} ({pct}%)")
        else:
            buf += ch

    ret = proc.wait()
    if ret != 0 or not manifest.exists():
        raise RuntimeError(f"Falha no estágio {model_name}: " + "\n".join(tail_lines[-10:]))
    data = json.loads(manifest.read_text(encoding="utf-8"))
    return [Path(p) for p in data.get("outputs", [])]


def _pick_output(outputs: list[Path], keywords: tuple[str, ...]) -> Path | None:
    for path in outputs:
        lower = path.name.lower()
        if any(kw in lower for kw in keywords):
            return path
    return None


def _split_guitar_and_acoustic(
    guitar_wav: Path,
    out_electric: Path,
    out_acoustic: Path,
    target_samples: int,
) -> None:
    """
    Desdobra o stem de guitarras em Guitarras (elétricas) e Violão (acústico)
    preservando coerência de fase (soma exata ao stem original).
    """
    audio, sr = read_stereo(guitar_wav)
    audio = _match_length(audio, target_samples)

    # Violão acústico concentra transientes de palhetada (percussivo em STFT),
    # ressonância de corpo (85-280 Hz) e brilho de cordas (> 4.2 kHz).
    # Guitarra elétrica sustenta médios harmônicos (300 Hz - 3.8 kHz).
    acoustic_channels = []
    electric_channels = []

    sos_body = butter(2, [85, 280], btype="bandpass", fs=sr, output="sos")
    sos_air = butter(2, 4200, btype="highpass", fs=sr, output="sos")

    for ch in range(2):
        sig = audio[:, ch]
        S = librosa.stft(sig, n_fft=2048, hop_length=512)
        H, P = librosa.decompose.hpss(S, margin=(1.5, 2.5))
        mag_h = np.abs(H)
        mag_p = np.abs(P)

        # Peso espectral de guitarra elétrica no componente harmônico médio
        freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)[:, None]
        elec_band = ((freqs >= 280.0) & (freqs <= 4000.0)).astype(np.float32)
        # Suaviza bordas da máscara de frequência
        elec_weight = 0.25 + 0.70 * elec_band
        elec_num = mag_h * elec_weight
        acou_num = mag_p * 1.15 + mag_h * (1.0 - elec_weight)
        denom = elec_num + acou_num + 1e-8

        mask_elec = elec_num / denom
        mask_acou = 1.0 - mask_elec

        elec_sig = librosa.istft(S * mask_elec, hop_length=512, length=target_samples)
        acou_sig = sig - elec_sig  # Soma exata garantida

        # Reforço suave de corpo/brilho acústico transferido sem alterar soma
        body_air = 0.22 * (sosfiltfilt(sos_body, elec_sig) + sosfiltfilt(sos_air, elec_sig))
        acou_sig = acou_sig + body_air
        elec_sig = elec_sig - body_air

        acoustic_channels.append(acou_sig.astype(np.float32))
        electric_channels.append(elec_sig.astype(np.float32))

    write_stereo(out_electric, np.stack(electric_channels, axis=1), sr)
    write_stereo(out_acoustic, np.stack(acoustic_channels, axis=1), sr)
    free_memory()


def _split_keys_and_others(
    piano_wav: Path | None,
    other_wav: Path,
    out_keys: Path,
    out_others: Path,
    target_samples: int,
) -> None:
    """
    Combina Piano com a camada harmônica sustentada de Pads/Synths para Teclados e Pads,
    isolando elementos melódicos/FX/metais em Outros.
    """
    other_audio, sr = read_stereo(other_wav)
    other_audio = _match_length(other_audio, target_samples)

    if piano_wav and piano_wav.exists():
        piano_audio, _ = read_stereo(piano_wav)
        piano_audio = _match_length(piano_audio, target_samples)
    else:
        piano_audio = np.zeros_like(other_audio)

    pad_channels = []
    other_channels = []
    for ch in range(2):
        sig = other_audio[:, ch]
        S = librosa.stft(sig, n_fft=4096, hop_length=1024)
        # Pads possuem alta estabilidade temporal (margin maior para harmônico sustentado)
        H_pad, P_rem = librosa.decompose.hpss(S, margin=(2.5, 1.5))
        mag_h = np.abs(H_pad)
        mag_p = np.abs(P_rem)
        freqs = librosa.fft_frequencies(sr=sr, n_fft=4096)[:, None]
        # Pads e sintetizadores quentes concentram energia fundamental até ~3.5 kHz
        pad_band = np.exp(-0.5 * (np.maximum(0.0, freqs - 2800.0) / 1800.0) ** 2)
        pad_num = mag_h * pad_band
        rem_num = mag_p + mag_h * (1.0 - pad_band)
        mask_pad = pad_num / (pad_num + rem_num + 1e-8)

        pad_sig = librosa.istft(S * mask_pad, hop_length=1024, length=target_samples)
        rem_sig = sig - pad_sig
        pad_channels.append(pad_sig.astype(np.float32))
        other_channels.append(rem_sig.astype(np.float32))

    keys_mix = piano_audio + np.stack(pad_channels, axis=1)
    others_mix = np.stack(other_channels, axis=1)

    write_stereo(out_keys, keys_mix, sr)
    write_stereo(out_others, others_mix, sr)
    free_memory()


def _cleanup_work_artifacts(work_dir: Path) -> None:
    """Remove arquivos temporários pesados mantendo apenas os stems finais e aligned.wav."""
    for sub in ("stage1_roformer", "stage2_karaoke", "stage3_htdemucs6s", "allin1_demix", "allin1_spec"):
        p = work_dir / sub
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)
    decoded = work_dir / "decoded.wav"
    if decoded.exists():
        try:
            decoded.unlink()
        except OSError:
            pass


def separate_8_stems(
    aligned_wav: Path,
    stems_dir: Path,
    work_dir: Path,
    profile: ProcessingProfile = ProcessingProfile.MAXIMA_FIDELIDADE,
    cleanup_work: bool = True,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[StemId, Path]:
    """
    Executa a separação dos stems:
      - MAXIMA_FIDELIDADE: Cascata completa BS-RoFormer -> Karaoke -> HTDemucs 6s -> Split 8 Stems
      - RAPIDO: Passagem única HTDemucs 6s direto na faixa completa (~3-4x mais rápido em CPU)
    """
    stems_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    ref_audio, sr = read_stereo(aligned_wav)
    target_samples = ref_audio.shape[0]
    del ref_audio
    free_memory()

    final_paths: dict[StemId, Path] = {
        stem: stems_dir / f"{stem.value}.wav" for stem in StemId
    }
    if all(p.exists() for p in final_paths.values()):
        if progress_cb:
            progress_cb(100.0, "Todos os 8 stems já estão em cache.")
        return final_paths

    if profile == ProcessingProfile.RAPIDO:
        stage3_dir = work_dir / "stage3_htdemucs6s"
        vocals_raw = stage3_dir / "vocals.wav"
        drums_raw = stage3_dir / "drums.wav"
        bass_raw = stage3_dir / "bass.wav"
        guitar_raw = stage3_dir / "guitar.wav"
        piano_raw = stage3_dir / "piano.wav"
        other_raw = stage3_dir / "other.wav"

        if not (drums_raw.exists() and bass_raw.exists() and vocals_raw.exists()):
            if progress_cb:
                progress_cb(30.0, "Perfil Rápido: Separando 6 stems com HTDemucs 6s...")
            outs3 = _run_stage_subprocess(aligned_wav, stage3_dir, MODEL_6STEMS, segment_size=256)
            mapping = {
                vocals_raw: ("(vocals)", "vocals"),
                drums_raw: ("(drums)", "drums"),
                bass_raw: ("(bass)", "bass"),
                guitar_raw: ("(guitar)", "guitar"),
                piano_raw: ("(piano)", "piano"),
                other_raw: ("(other)", "other"),
            }
            for dest, kws in mapping.items():
                found = _pick_output(outs3, kws)
                if found and found.exists():
                    shutil.move(str(found), str(dest))

        if vocals_raw.exists():
            arr, _ = read_stereo(vocals_raw)
            write_stereo(final_paths[StemId.VOZ_PRINCIPAL], _match_length(arr, target_samples), sr)
        else:
            write_stereo(final_paths[StemId.VOZ_PRINCIPAL], np.zeros((target_samples, 2), dtype=np.float32), sr)
        write_stereo(final_paths[StemId.BACKINGS], np.zeros((target_samples, 2), dtype=np.float32), sr)

        # No Modo Rápido, copia piano direto para Teclados e outros para Outros sem HPSS demorado
        if drums_raw.exists():
            d_arr, _ = read_stereo(drums_raw)
            write_stereo(final_paths[StemId.BATERIA], _match_length(d_arr, target_samples), sr)
        if bass_raw.exists():
            b_arr, _ = read_stereo(bass_raw)
            write_stereo(final_paths[StemId.BAIXO], _match_length(b_arr, target_samples), sr)
        if guitar_raw.exists():
            g_arr, _ = read_stereo(guitar_raw)
            write_stereo(final_paths[StemId.GUITARRAS], _match_length(g_arr, target_samples), sr)
        write_stereo(final_paths[StemId.VIOLAO], np.zeros((target_samples, 2), dtype=np.float32), sr)

        if piano_raw.exists():
            p_arr, _ = read_stereo(piano_raw)
            write_stereo(final_paths[StemId.TECLADOS_PADS], _match_length(p_arr, target_samples), sr)
        else:
            write_stereo(final_paths[StemId.TECLADOS_PADS], np.zeros((target_samples, 2), dtype=np.float32), sr)

        if other_raw.exists():
            o_arr, _ = read_stereo(other_raw)
            write_stereo(final_paths[StemId.OUTROS], _match_length(o_arr, target_samples), sr)
        else:
            write_stereo(final_paths[StemId.OUTROS], np.zeros((target_samples, 2), dtype=np.float32), sr)

        if cleanup_work:
            _cleanup_work_artifacts(work_dir)
        free_memory()
        if progress_cb:
            progress_cb(100.0, "Separação rápida de 6 canais concluída.")
        return final_paths
    else:
        use_mdx = profile == ProcessingProfile.CPU_OTIMIZADO
        vocal_model = MODEL_VOCALS_CPU_MDX if use_mdx else MODEL_VOCALS_MASTER
        kara_model = MODEL_KARAOKE_CPU_MDX if use_mdx else MODEL_KARAOKE

        # Estágio 1: Voz Total vs Instrumental
        stage1_dir = work_dir / "stage1_roformer"
        vocals_total = stage1_dir / "vocals_total.wav"
        instrumental = stage1_dir / "instrumental.wav"
        if not (vocals_total.exists() and instrumental.exists()):
            lbl1 = (
                "Estágio 1/4: Separando Voz e Instrumental (MDX-Net ONNX)"
                if use_mdx
                else "Estágio 1/4: Separando Voz e Instrumental (BS-RoFormer)"
            )
            if progress_cb:
                progress_cb(15.0, lbl1 + "...")
            outs1 = _run_stage_subprocess(
                aligned_wav,
                stage1_dir,
                vocal_model,
                segment_size=256,
                stage_label=lbl1,
                stage_cb=(lambda msg: progress_cb(20.0, msg)) if progress_cb else None,
            )
            v_file = _pick_output(outs1, ("(vocals)", "vocals"))
            i_file = _pick_output(outs1, ("(instrumental)", "instrumental", "no_vocals"))
            if not v_file or not i_file:
                raise RuntimeError(f"Saídas inesperadas no Estágio 1: {outs1}")
            shutil.move(str(v_file), str(vocals_total))
            shutil.move(str(i_file), str(instrumental))

        # Estágio 2: Voz Principal vs Backings
        stage2_dir = work_dir / "stage2_karaoke"
        if not (final_paths[StemId.VOZ_PRINCIPAL].exists() and final_paths[StemId.BACKINGS].exists()):
            lbl2 = (
                "Estágio 2/4: Separando Voz Principal e Backings (MDX Karaoke)"
                if use_mdx
                else "Estágio 2/4: Separando Voz Principal e Backings (RoFormer Karaoke)"
            )
            if progress_cb:
                progress_cb(40.0, lbl2 + "...")
            outs2 = _run_stage_subprocess(
                vocals_total,
                stage2_dir,
                kara_model,
                segment_size=256,
                stage_label=lbl2,
                stage_cb=(lambda msg: progress_cb(48.0, msg)) if progress_cb else None,
            )
            lead_file = _pick_output(outs2, ("(vocals)", "lead", "vocals"))
            back_file = _pick_output(outs2, ("(instrumental)", "backing", "no_vocals"))
            if not lead_file or not back_file:
                raise RuntimeError(f"Saídas inesperadas no Estágio 2: {outs2}")
            lead_audio, _ = read_stereo(lead_file)
            back_audio, _ = read_stereo(back_file)
            write_stereo(final_paths[StemId.VOZ_PRINCIPAL], _match_length(lead_audio, target_samples), sr)
            write_stereo(final_paths[StemId.BACKINGS], _match_length(back_audio, target_samples), sr)
            free_memory()

        # Estágio 3: HTDemucs 6-stem sobre o Instrumental
        stage3_dir = work_dir / "stage3_htdemucs6s"
        drums_raw = stage3_dir / "drums.wav"
        bass_raw = stage3_dir / "bass.wav"
        guitar_raw = stage3_dir / "guitar.wav"
        piano_raw = stage3_dir / "piano.wav"
        other_raw = stage3_dir / "other.wav"

        if not (drums_raw.exists() and bass_raw.exists() and guitar_raw.exists() and other_raw.exists()):
            lbl3 = "Estágio 3/4: Separando Bateria, Baixo, Guitarras e Teclados (HTDemucs 6s)"
            if progress_cb:
                progress_cb(65.0, lbl3 + "...")
            outs3 = _run_stage_subprocess(
                instrumental,
                stage3_dir,
                MODEL_6STEMS,
                segment_size=256,
                stage_label=lbl3,
                stage_cb=(lambda msg: progress_cb(72.0, msg)) if progress_cb else None,
            )
            mapping = {
                drums_raw: ("(drums)", "drums"),
                bass_raw: ("(bass)", "bass"),
                guitar_raw: ("(guitar)", "guitar"),
                piano_raw: ("(piano)", "piano"),
                other_raw: ("(other)", "other"),
            }
            for dest, kws in mapping.items():
                found = _pick_output(outs3, kws)
                if found and found.exists():
                    shutil.move(str(found), str(dest))

    # Copia Bateria e Baixo com tamanho exato
    for src, stem_id in ((drums_raw, StemId.BATERIA), (bass_raw, StemId.BAIXO)):
        if src.exists() and not final_paths[stem_id].exists():
            arr, _ = read_stereo(src)
            write_stereo(final_paths[stem_id], _match_length(arr, target_samples), sr)

    # Estágio 4: Desdobramento Guitarras/Violão e Teclados/Outros
    if progress_cb:
        progress_cb(88.0, "Refinando Violão vs. Guitarras e Teclados/Pads vs. Outros...")

    if guitar_raw.exists():
        _split_guitar_and_acoustic(
            guitar_raw,
            final_paths[StemId.GUITARRAS],
            final_paths[StemId.VIOLAO],
            target_samples,
        )
    else:
        silence = np.zeros((target_samples, 2), dtype=np.float32)
        write_stereo(final_paths[StemId.GUITARRAS], silence, sr)
        write_stereo(final_paths[StemId.VIOLAO], silence, sr)

    if other_raw.exists():
        _split_keys_and_others(
            piano_raw if piano_raw.exists() else None,
            other_raw,
            final_paths[StemId.TECLADOS_PADS],
            final_paths[StemId.OUTROS],
            target_samples,
        )
    else:
        silence = np.zeros((target_samples, 2), dtype=np.float32)
        write_stereo(final_paths[StemId.TECLADOS_PADS], silence, sr)
        write_stereo(final_paths[StemId.OUTROS], silence, sr)

    if cleanup_work:
        _cleanup_work_artifacts(work_dir)

    free_memory()
    if progress_cb:
        progress_cb(100.0, "Separação dos stems concluída com sucesso.")
    return final_paths

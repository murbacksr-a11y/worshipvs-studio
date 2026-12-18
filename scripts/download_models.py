"""Download offline dos pesos dos modelos de IA, Voz Guia PT-BR e allin1_infer."""
from __future__ import annotations

import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT_DIR / "models"
KOKORO_DIR = MODELS_DIR / "kokoro"
PIPER_DIR = MODELS_DIR / "piper"
SEPARATOR_DIR = MODELS_DIR / "audio_separator"

KOKORO_FILES = {
    "kokoro-v1.0.onnx": (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
        "model-files-v1.0/kokoro-v1.0.onnx"
    ),
    "voices-v1.0.bin": (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
        "model-files-v1.0/voices-v1.0.bin"
    ),
}

ALLINONE_CHECKPOINTS = [
    "harmonix-fold0-0vra4ys2.pth",
    "harmonix-fold1-3ozjhtsj.pth",
    "harmonix-fold2-gmgo0nsy.pth",
    "harmonix-fold3-i92b7m8p.pth",
    "harmonix-fold4-1bql5qo0.pth",
    "harmonix-fold5-x4z5zeef.pth",
    "harmonix-fold6-x7t226rq.pth",
    "harmonix-fold7-qwwskhg6.pth",
]

SEPARATOR_MODELS = [
    "UVR-MDX-NET-Inst_HQ_3.onnx",
    "UVR_MDXNET_KARA_2.onnx",
    "htdemucs_6s.yaml",
    "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
    "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt",
]


def _progress_hook(name: str):
    last_pct = {"val": -1}

    def hook(block_num: int, block_size: int, total_size: int):
        if total_size <= 0:
            return
        pct = min(100, int(block_num * block_size * 100 / total_size))
        if pct >= last_pct["val"] + 10 or pct == 100:
            last_pct["val"] = pct
            print(f"  [{name}] {pct}%", flush=True)

    return hook


def download_kokoro() -> None:
    KOKORO_DIR.mkdir(parents=True, exist_ok=True)
    for filename, url in KOKORO_FILES.items():
        dest = KOKORO_DIR / filename
        if dest.exists() and dest.stat().st_size > 1_000_000:
            print(f"[OK] Kokoro já presente: {dest}")
            continue
        print(f"Baixando {filename}...")
        urllib.request.urlretrieve(url, dest, reporthook=_progress_hook(filename))
        print(f"[OK] Salvo em {dest}")


def download_piper() -> None:
    PIPER_DIR.mkdir(parents=True, exist_ok=True)
    onnx_dest = PIPER_DIR / "pt_BR-faber-medium.onnx"
    json_dest = PIPER_DIR / "pt_BR-faber-medium.onnx.json"
    if onnx_dest.exists() and json_dest.exists():
        print(f"[OK] Piper PT-BR já presente: {onnx_dest}")
        return
    print("Baixando voz Piper PT-BR (pt_BR-faber-medium)...")
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "piper.download_voices",
                "--download-dir",
                str(PIPER_DIR),
                "pt_BR-faber-medium",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            # Versões antigas usam --data-dir ou cwd
            subprocess.run(
                [sys.executable, "-m", "piper.download_voices", "pt_BR-faber-medium"],
                cwd=str(PIPER_DIR),
                check=False,
            )
    except Exception as exc:
        print(f"[AVISO] Falha ao baixar Piper PT-BR: {exc}", file=sys.stderr)


def download_allinone_sequential() -> None:
    """Baixa sequencialmente os 8 checkpoints do allin1_infer para evitar PermissionError no Windows."""
    try:
        from huggingface_hub import hf_hub_download
        from allin1_infer.cache import get_model_cache_dir
    except ImportError:
        print("[AVISO] allin1_infer ainda não instalado.", file=sys.stderr)
        return

    cache_dir = get_model_cache_dir()
    print(f"Verificando/baixando allin1_infer sequencialmente em {cache_dir}...")
    for fname in ALLINONE_CHECKPOINTS:
        try:
            hf_hub_download(
                repo_id="taejunkim/allinone",
                filename=fname,
                cache_dir=cache_dir,
            )
            print(f"  [OK] {fname}")
        except Exception as exc:
            print(f"  [AVISO] Erro ao baixar {fname}: {exc}", file=sys.stderr)


def download_separator_models() -> None:
    SEPARATOR_DIR.mkdir(parents=True, exist_ok=True)
    try:
        from audio_separator.separator import Separator
    except ImportError:
        print(
            "[AVISO] audio-separator ainda não instalado no venv; pulando modelos de stems.",
            file=sys.stderr,
        )
        return

    sep = Separator(model_file_dir=str(SEPARATOR_DIR))
    for model_name in SEPARATOR_MODELS:
        print(f"Verificando/baixando modelo: {model_name}...")
        try:
            sep.load_model(model_filename=model_name)
            print(f"[OK] Modelo pronto: {model_name}")
        except Exception as exc:
            print(f"[AVISO] Falha ao baixar {model_name}: {exc}", file=sys.stderr)


def main() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TORCH_HOME", str(MODELS_DIR / "torch"))
    os.environ.setdefault("HF_HOME", str(MODELS_DIR / "huggingface"))
    download_kokoro()
    download_piper()
    download_allinone_sequential()
    download_separator_models()


if __name__ == "__main__":
    main()

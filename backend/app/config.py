"""Configurações centrais do Criador de VS e Separador com IA."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import psutil

IS_FROZEN = bool(getattr(sys, "frozen", False))
_EXE_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else None
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
RESOURCES_DIR = Path(
    os.environ.get(
        "WORSHIPVS_RESOURCES_DIR",
        str(_EXE_DIR.parent if IS_FROZEN and _EXE_DIR else _REPO_ROOT),
    )
)
ROOT_DIR = RESOURCES_DIR if IS_FROZEN else _REPO_ROOT
BACKEND_DIR = ROOT_DIR if IS_FROZEN else (_REPO_ROOT / "backend")

_DEFAULT_PROJECTS = (
    Path.home() / "Documents" / "WorshipVS" / "Projetos"
    if IS_FROZEN
    else (ROOT_DIR / "projects")
)
_DEFAULT_MODELS = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WorshipVS" / "models"
    if IS_FROZEN
    else (ROOT_DIR / "models")
)

PROJECTS_DIR = Path(os.environ.get("WORSHIPVS_PROJECTS_DIR", str(_DEFAULT_PROJECTS)))
MODELS_DIR = Path(os.environ.get("WORSHIPVS_MODELS_DIR", str(_DEFAULT_MODELS)))

_BUNDLED_MODELS = RESOURCES_DIR / "models"
KOKORO_DIR = (
    _BUNDLED_MODELS / "kokoro"
    if (_BUNDLED_MODELS / "kokoro" / "kokoro-v1.0.onnx").exists()
    else (MODELS_DIR / "kokoro")
)
PIPER_DIR = (
    _BUNDLED_MODELS / "piper"
    if (_BUNDLED_MODELS / "piper" / "pt_BR-faber-medium.onnx").exists()
    else (MODELS_DIR / "piper")
)
CUES_CACHE_DIR = MODELS_DIR / "cues_cache"
SEPARATOR_DIR = MODELS_DIR / "audio_separator"

_SAMPLES_LOCAL = _REPO_ROOT / "Click_and_Guide_Samples" / "Click and Guide Samples"
_SAMPLES_BUNDLED = RESOURCES_DIR / "samples"
MULTITRACKS_GUIDES_DIR = (
    _SAMPLES_BUNDLED / "Portugese Guides"
    if (_SAMPLES_BUNDLED / "Portugese Guides").exists()
    else (_SAMPLES_LOCAL / "Portugese Guides")
)
MULTITRACKS_CLICKS_DIR = (
    _SAMPLES_BUNDLED / "Click Tracks"
    if (_SAMPLES_BUNDLED / "Click Tracks").exists()
    else (_SAMPLES_LOCAL / "Click Tracks")
)

REAPER_SCRIPTS_DIR = RESOURCES_DIR / "reaper" / "Scripts" / "WorshipVS"
if not REAPER_SCRIPTS_DIR.exists():
    REAPER_SCRIPTS_DIR = ROOT_DIR / "reaper" / "Scripts" / "WorshipVS"

SAMPLE_RATE = 44100
CPU_THREADS = int(os.environ.get("WORSHIPVS_CPU_THREADS", "4"))
TOTAL_RAM_GB = psutil.virtual_memory().total / (1024**3)
IS_LOW_RAM = TOTAL_RAM_GB < 7.0

# Garante que FFmpeg embutido ou instalado via WinGet esteja sempre no PATH do processo
_candidate_bins: list[Path] = [
    RESOURCES_DIR / "bin",
    _REPO_ROOT / "resources" / "bin",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links",
]
if _EXE_DIR:
    _candidate_bins.append(_EXE_DIR / "bin")
for _bin_dir in _candidate_bins:
    if _bin_dir.exists():
        os.environ["PATH"] = str(_bin_dir) + os.pathsep + os.environ.get("PATH", "")

# Configuração de ambiente para manter uso de RAM seguro em PCs de 8 GB
os.environ.setdefault("OMP_NUM_THREADS", str(CPU_THREADS))
os.environ.setdefault("MKL_NUM_THREADS", str(CPU_THREADS))
os.environ.setdefault("TORCH_HOME", str(MODELS_DIR / "torch"))
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "huggingface"))


def ensure_directories() -> None:
    """Garante a existência dos diretórios base do aplicativo."""
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    KOKORO_DIR.mkdir(parents=True, exist_ok=True)
    SEPARATOR_DIR.mkdir(parents=True, exist_ok=True)

# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, copy_metadata

packages_to_collect = [
    "app",
    "uvicorn",
    "fastapi",
    "starlette",
    "pydantic",
    "kokoro_onnx",
    "espeakng_loader",
    "language_tags",
    "phonemizer",
    "segments",
    "csvw",
    "audio_separator",
    "demucs",
    "demucs_infer",
    "allin1_infer",
    "madmom_infer",
    "beat_this",
    "pedalboard",
    "librosa",
    "sounddevice",
    "soundfile",
    "soxr",
    "onnxruntime",
    "torchvision",
    "torchaudio",
    "rotary_embedding_torch",
    "faster_whisper",
    "ctranslate2",
    "fpdf",
    "piper",
    "piper_tts",
    "spellchecker",
    "requests",
    "mido",
    "rtmidi",
    "qrcode",
]

datas = []
binaries = []

from pathlib import Path
import site

for sp_dir in [str(Path(".").resolve() / ".venv" / "Lib" / "site-packages")] + site.getsitepackages():
    soxr_libs = Path(sp_dir) / "soxr.libs"
    if soxr_libs.is_dir():
        for dll in soxr_libs.glob("*.dll"):
            binaries.append((str(dll), "soxr.libs"))
        break

# Garantia explícita dos binários nativos do torchvision (_C_stable.pyd, image_stable.pyd, DLLs de imagem)
for sp_dir in [str(Path(".").resolve() / ".venv" / "Lib" / "site-packages")] + site.getsitepackages():
    tv_dir = Path(sp_dir) / "torchvision"
    if tv_dir.is_dir():
        for ext in ("*.pyd", "*.dll"):
            for bin_file in tv_dir.glob(ext):
                binaries.append((str(bin_file), "torchvision"))
        break
hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "app.main",
    "app.services.stem_worker",
    "app.services.analysis_worker",
    "app.services.lyrics_worker",
]

for pkg in packages_to_collect:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

hiddenimports = list(set(hiddenimports))

a = Analysis(
    ["run_backend.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib.tests", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="worshipvs-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="worshipvs-backend",
)

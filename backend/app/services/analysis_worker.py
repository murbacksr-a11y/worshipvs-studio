"""Worker isolado em subprocesso para análise estrutural com allin1_infer (suporta StemsInput)."""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "4")
os.environ.setdefault("MKL_NUM_THREADS", "4")

logging.basicConfig(level=logging.INFO, format="[analysis_worker] %(message)s")

ALLINONE_FILES = [
    "harmonix-fold0-0vra4ys2.pth",
    "harmonix-fold1-3ozjhtsj.pth",
    "harmonix-fold2-gmgo0nsy.pth",
    "harmonix-fold3-i92b7m8p.pth",
    "harmonix-fold4-1bql5qo0.pth",
    "harmonix-fold5-x4z5zeef.pth",
    "harmonix-fold6-x7t226rq.pth",
    "harmonix-fold7-qwwskhg6.pth",
]


def _ensure_allinone_downloaded_sequential() -> None:
    """Garante download sequencial no Windows evitando PermissionError de concorrência no refs/main."""
    from allin1_infer.cache import get_model_cache_dir
    from huggingface_hub import hf_hub_download

    cache_dir = get_model_cache_dir()
    for fname in ALLINONE_FILES:
        hf_hub_download(repo_id="taejunkim/allinone", filename=fname, cache_dir=cache_dir)


def _prepare_4stems_from_dir(stems_dir: Path, tmp_dir: Path) -> dict[str, Path] | None:
    """Agrupa os 8 stems nos 4 stems esperados pelo allin1_infer (bass, drums, vocals, other)."""
    import numpy as np
    import soundfile as sf

    drums = stems_dir / "bateria.wav"
    bass = stems_dir / "baixo.wav"
    lead = stems_dir / "voz_principal.wav"
    if not (drums.exists() and bass.exists() and lead.exists()):
        return None

    tmp_dir.mkdir(parents=True, exist_ok=True)
    info = sf.info(str(lead))
    sr = info.samplerate
    n_frames = info.frames

    def _sum_files(files: list[Path], dest: Path) -> Path:
        acc = np.zeros((n_frames, 2), dtype=np.float32)
        for p in files:
            if p.exists():
                d, _ = sf.read(str(p), dtype="float32", always_2d=True)
                if d.shape[1] == 1:
                    d = np.repeat(d, 2, axis=1)
                m = min(n_frames, d.shape[0])
                acc[:m] += d[:m, :2]
        sf.write(str(dest), np.clip(acc, -0.99, 0.99), sr, subtype="PCM_16")
        return dest

    bass_4 = (
        bass
        if sf.info(str(bass)).subtype == "PCM_16"
        else _sum_files([bass], tmp_dir / "bass.wav")
    )
    drums_4 = (
        drums
        if sf.info(str(drums)).subtype == "PCM_16"
        else _sum_files([drums], tmp_dir / "drums.wav")
    )
    vocals_4 = _sum_files([lead, stems_dir / "backings.wav"], tmp_dir / "vocals.wav")
    other_4 = _sum_files(
        [
            stems_dir / "guitarras.wav",
            stems_dir / "violao.wav",
            stems_dir / "teclados_pads.wav",
            stems_dir / "outros.wav",
        ],
        tmp_dir / "other.wav",
    )
    return {
        "bass": bass_4,
        "drums": drums_4,
        "vocals": vocals_4,
        "other": other_4,
    }


def run_allin1(wav_path: Path, out_json: Path, stems_dir: Path | None = None) -> None:
    import allin1_infer as allin1
    import torch

    torch.set_num_threads(4)
    _ensure_allinone_downloaded_sequential()

    work_sub = wav_path.parent / "allin1_tmp"
    stems_map = _prepare_4stems_from_dir(stems_dir, work_sub) if stems_dir else None

    try:
        if stems_map:
            stems_in = allin1.StemsInput(
                bass=stems_map["bass"],
                drums=stems_map["drums"],
                vocals=stems_map["vocals"],
                other=stems_map["other"],
                identifier=wav_path.stem,
            )
            res = allin1.analyze(
                paths=stems_in,
                device="cpu",
                demix_dir=str(work_sub / "demix"),
                spec_dir=str(work_sub / "spec"),
            )
        else:
            res = allin1.analyze(
                str(wav_path),
                device="cpu",
                demix_dir=str(work_sub / "demix"),
                spec_dir=str(work_sub / "spec"),
            )

        segments = [
            {
                "start": float(seg.start),
                "end": float(seg.end),
                "label": str(seg.label).lower(),
            }
            for seg in (getattr(res, "segments", []) or [])
        ]
        beats = (
            [float(x) for x in res.beats]
            if getattr(res, "beats", None) is not None
            else None
        )
        downbeats = (
            [float(x) for x in res.downbeats]
            if getattr(res, "downbeats", None) is not None
            else None
        )
        bpm = float(res.bpm) if getattr(res, "bpm", None) else None

        out_json.write_text(
            json.dumps(
                {
                    "segments": segments,
                    "beats": beats,
                    "downbeats": downbeats,
                    "bpm": bpm,
                }
            ),
            encoding="utf-8",
        )
    finally:
        if work_sub.exists():
            shutil.rmtree(work_sub, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--stems-dir", default="")
    args = parser.parse_args(argv)
    stems_dir = Path(args.stems_dir) if args.stems_dir else None
    run_allin1(Path(args.input), Path(args.output_json), stems_dir=stems_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())

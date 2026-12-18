"""Worker isolado em subprocesso para executar modelos de separação com liberação total de RAM."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "4")
os.environ.setdefault("MKL_NUM_THREADS", "4")

logging.basicConfig(level=logging.INFO, format="[stem_worker] %(message)s")
logger = logging.getLogger("worshipvs.stem_worker")


def run_audio_separator(
    input_wav: Path,
    output_dir: Path,
    model_filename: str,
    model_dir: Path,
    segment_size: int = 256,
) -> list[str]:
    """Executa um modelo via python-audio-separator em CPU com baixo uso de RAM."""
    import torch

    torch.set_num_threads(4)
    from audio_separator.separator import Separator

    output_dir.mkdir(parents=True, exist_ok=True)
    separator = Separator(
        log_level=logging.INFO,
        model_file_dir=str(model_dir),
        output_dir=str(output_dir),
        output_format="WAV",
        sample_rate=44100,
        mdx_params={
            "hop_length": 1024,
            "segment_size": segment_size,
            "overlap": 0.25,
            "batch_size": 1,
            "enable_denoise": False,
        },
        demucs_params={
            "segment_size": "Default",
            "shifts": 1,
            "overlap": 0.25,
            "segments_enabled": True,
        },
    )
    separator.load_model(model_filename=model_filename)
    outputs = separator.separate(str(input_wav))
    return [str(Path(output_dir) / Path(p).name) for p in outputs]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--segment-size", type=int, default=256)
    parser.add_argument("--manifest", required=True)
    args = parser.parse_args()

    outputs = run_audio_separator(
        input_wav=Path(args.input),
        output_dir=Path(args.output_dir),
        model_filename=args.model,
        model_dir=Path(args.model_dir),
        segment_size=args.segment_size,
    )
    Path(args.manifest).write_text(json.dumps({"outputs": outputs}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

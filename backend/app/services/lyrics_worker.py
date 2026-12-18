"""Worker isolado em subprocesso para transcrição de letra com faster-whisper medium INT8."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "4")
os.environ.setdefault("MKL_NUM_THREADS", "4")

logging.basicConfig(level=logging.INFO, format="[lyrics_worker] %(message)s")

DEFAULT_WORSHIP_PROMPT = (
    "Letra de música gospel de louvor e adoração em português do Brasil: "
    "Deus, Jesus, Senhor, Espírito Santo, milagres, poder, multidões, "
    "adoração, glória, aleluia, esperança, vencer."
)


def transcribe_vocals(
    wav_path: Path,
    out_json: Path,
    model_dir: Path,
    model_size: str = "medium",
    language: str | None = "pt",
) -> None:
    from faster_whisper import WhisperModel

    model_dir.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(
        model_size,
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        download_root=str(model_dir),
    )
    segments, info = model.transcribe(
        str(wav_path),
        language=language or "pt",
        beam_size=5,
        condition_on_previous_text=False,
        initial_prompt=DEFAULT_WORSHIP_PROMPT,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
    )
    lines = []
    for seg in segments:
        txt = seg.text.strip()
        if txt:
            lines.append(
                {
                    "start_sec": round(float(seg.start), 3),
                    "end_sec": round(float(seg.end), 3),
                    "text": txt,
                }
            )
    out_json.write_text(
        json.dumps(
            {
                "language": getattr(info, "language", "pt"),
                "lines": lines,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--model-size", default="medium")
    parser.add_argument("--language", default="pt")
    args = parser.parse_args(argv)
    transcribe_vocals(
        wav_path=Path(args.input),
        out_json=Path(args.output_json),
        model_dir=Path(args.model_dir),
        model_size=args.model_size,
        language=args.language or "pt",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

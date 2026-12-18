"""Entrypoint local do servidor WorshipVS (e workers isolados no modo empacotado)."""
from __future__ import annotations

import multiprocessing
import os
import sys
import uvicorn


def main() -> None:
    multiprocessing.freeze_support()

    # Suporte a subprocessos isolados mesmo quando compilado em .exe (PyInstaller)
    if "--stem-worker" in sys.argv:
        idx = sys.argv.index("--stem-worker")
        from app.services.stem_worker import main as stem_main

        sys.argv = [sys.argv[0]] + sys.argv[idx + 1 :]
        raise SystemExit(stem_main())

    if "--analysis-worker" in sys.argv:
        idx = sys.argv.index("--analysis-worker")
        from app.services.analysis_worker import main as analysis_main

        sys.argv = [sys.argv[0]] + sys.argv[idx + 1 :]
        raise SystemExit(analysis_main())

    if "--lyrics-worker" in sys.argv:
        idx = sys.argv.index("--lyrics-worker")
        from app.services.lyrics_worker import main as lyrics_main

        sys.argv = [sys.argv[0]] + sys.argv[idx + 1 :]
        raise SystemExit(lyrics_main())

    if "--player-only" in sys.argv:
        os.environ["WORSHIPVS_PLAYER_ONLY"] = "1"

    port = int(os.environ.get("WORSHIPVS_PORT", "8765"))
    host = os.environ.get("WORSHIPVS_HOST", "0.0.0.0")
    uvicorn.run("app.main:app", host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()

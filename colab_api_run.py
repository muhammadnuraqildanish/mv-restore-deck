#!/usr/bin/env python3
"""Convenience top-level launcher for the Google Colab Public API runner (`pipeline.colab_api`).

Works identically on Windows, macOS, and Linux with zero third-party pip packages:
    python colab_api_run.py setup
    python colab_api_run.py auth --client-secrets client_secret.json --quota-project YOUR_PROJECT
    python colab_api_run.py specs
    python colab_api_run.py acquire --gpu G4,A100,L4 --wait-minutes 15
    python colab_api_run.py run --storage drive --input 1 --preset dvd_best_quality --gpu G4,A100,L4
    python colab_api_run.py run --storage local --input ./clip.mkv --local-dir ./out --gpu L4,A100,G4
    python colab_api_run.py stop --all
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.colab_api import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())

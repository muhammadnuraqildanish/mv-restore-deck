#!/usr/bin/env python3
"""Convenience top-level launcher for the MV Restore Studio local browser GUI (`pipeline.web_gui`).

Works identically on Windows, macOS, and Linux using only Python's standard library:
    python colab_api_gui.py
    python colab_api_gui.py --port 7860 --no-browser
    python colab_api_gui.py --host 127.0.0.1 --port 8080
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.web_gui import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())

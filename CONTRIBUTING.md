# Contributing to MV Restore Deck

Thank you for contributing! This project maintains a strict **zero third-party runtime dependency** design for local orchestration (`pipeline/colab_api.py`, `pipeline/web_gui.py`, `web_gui/`, `build_notebook.py`, and `build_executables.py`) so every user on Windows, macOS, Linux, and Android can run it out of the box with standard Python 3.10+.

## Local Development Workflow (No GPU Required)

1. Edit source modules in `pipeline/*.py` or frontend assets in `web_gui/`.
   - **Never** edit frozen snapshots in `saved_versions/v2.0/` or `saved_versions/v2.1/` (they are integrity-checked by Suite 6).
   - Keep `pipeline/colab_api.py` and `pipeline/web_gui.py` strictly Python standard library only.
   - Keep `web_gui/` strictly Vanilla HTML/CSS/JS with zero build tools.
2. Check frontend JS syntax:
   ```bash
   node --check web_gui/app.js
   node --check web_gui/sw.js
   ```
3. Rebuild the self-contained Colab notebook & cross-platform executables:
   ```bash
   python3 -W error build_notebook.py
   python3 -W error build_executables.py
   ```
4. Run the full offline validation suite (all 49 tests must pass with zero warnings):
   ```bash
   python3 -W error validate_pipeline.py
   ```

## Architecture Invariants Verified by CI
- **Self-contained Cell 1 unpack parity:** All 12 `pipeline/*.py` modules embedded in `combo_b_video_pipeline.ipynb` are unpacked into a fresh temp directory and imported in an isolated subprocess with `torch`, `google`, `numpy`, `PIL`, `requests`, and `websocket` blocked.
- **Standalone `.pyz` execution:** `dist/mv_restore_deck.pyz` is tested from an empty working directory to ensure `load_web_asset()`, `build_pipeline_tarball()`, and `detect_host_device()` work directly from the zipapp archive.
- **README & CLI parity:** Every notebook cell, `#@param` control, GPU profile, preset, model, and CLI command in `README.md` is verified programmatically against the real Python parsers.

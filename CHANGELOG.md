# Changelog

All notable changes to **MV Restore Deck / Video Restoration Pipeline** are documented in this file.

## [2.2.0] — Cross-Platform Studio Web GUI, Executables, Android Support & Colab Public API

### Added
- **Device-Aware Local Browser Studio Web GUI (`pipeline/web_gui.py`, `web_gui/`, `colab_api_gui.py`):**
  - 2000s broadcast/MV mastering aesthetic (**Studio Titanium** & **2000s Silver Deck** themes, recessed VFD glass telemetry readouts, tactile deck controls) with zero Flask/Node/pip dependencies.
  - Full device awareness across **Ultrawide, Desktop, Tablet, and Handheld Phone** (Android & iOS) with touch ergonomics, sticky VFD Mini-Bar, 5-tab Handheld Bottom Hardware Dock, Tools & Deck bottom sheets, OS quick-jump file browser shortcuts, `--lan` Wi-Fi Companion mode, and installable **PWA** (`manifest.webmanifest`, `icon.svg`, network-first `sw.js`).
  - Exposes 100% of pipeline features: all 5 quality presets, Drive/Local file browser + drag-and-drop upload, FlashVSR+ & SeedVR2 (all 9 models), GIMM-VFI / RIFE / 1× skip, H.265 10-bit / H.264 / ProRes 422 HQ, 35mm film grain, EBU R128 loudnorm, live resolution/GPU/guardrail monitor, synced CLI command generator, streaming VFD job console with detached job re-attach, checkpoint cleaner, OAuth 2.0 PKCE / ADC login, eligible GPU specs, GPU priority acquirer, and 1-click **Stop All GPUs**.
- **Cross-Platform Executables & Launchers (`build_executables.py`, `.github/workflows/build-executables.yml`):**
  - Pure-stdlib single-file universal executable `dist/mv_restore_deck.pyz` embedding all 12 `pipeline/*.py` modules + `web_gui/` (runs on Windows, macOS, Linux, and Android Termux).
  - Double-click launchers for Windows (`.bat` + `_LAN.bat`), macOS (`MV Restore Deck.app` + `.command`), Linux (`mv-restore-deck` + `.desktop`), and Android (`MV_Restore_Deck_Android_Termux.sh` + `ANDROID_QUICKSTART.txt`).
  - Optional PyInstaller `--native` build & GitHub Actions matrix workflow compiling zero-Python `.exe` / macOS / Linux executables on release tags.
- **Official Google Colab Public API Runner (`pipeline/colab_api.py`, `colab_api_run.py`):**
  - Pure-stdlib `colaboratory.googleapis.com/v1beta` client with PKCE OAuth 2.0 + `gcloud` ADC auth, server-side `operations:wait` GPU queue with idempotent UUID4 `requestId`, priority fallback ladders (`G4,H100,A100,L4,T4`), RFC 6455 TLS WebSocket + Jupyter proxy, ~1-hour proxy token auto-refresh, Drive REST API v3 mode, Local PC chunked upload/per-chunk sync/Range download mode, detached multi-hour job `attach`, and persistence-verified `DELETE /v1beta/{runtime}` teardown.
- **NVIDIA H100 (`sm_90`, 80GB HBM3) GPU Profile** in `pipeline/config.py` and `pipeline/gpu.py`.
- **Automated Verification & CI:** Expanded offline test suite to **49 tests** (`validate_pipeline.py`) + cross-OS GitHub Actions CI (`.github/workflows/ci.yml`) + frozen `v2.1.0` snapshot archive (`saved_versions/v2.1/` and `combo_b_video_pipeline_v2.1.ipynb`).

## [2.1.0] — 90s/2000s MV Restoration Suite, DVD Ripper, Film Grain, Studio Audio Sync & Batch Queue
- Added **Tool 0 (`pipeline/dvd_tools.py`)**: Lossless `VIDEO_TS`/`.iso` → `.mkv` extractor (MakeMKV, `lsdvd`+`mplayer`+`mkvmerge`, FFmpeg `dvdvideo`, pure-Python `.IFO` fallback), Greatest Hits chapter splitter, timestamp remuxer, and standalone CLI.
- Added **Tool 2 (`pipeline/mv_tools.py`)**: 6-frame/4-way cadence diagnostic, 6 analog/broadcast MV cleanup presets, logo coordinate grid + `delogo`, NTSC 7.5 IRE `signalstats` QC, black slate detection/trimming, post-scale luma-only 35mm film grain (`subtle_35mm`/`medium_35mm`/`heavy_35mm`), 2-pass EBU R128 `loudnorm`, and FFT cross-correlation studio FLAC/WAV auto-sync (with PAL 4.096% speedup fix).
- Added multi-video batch queue mode (`INPUT_VIDEO = "1,2"` or `"batch_all"`).
- Archived frozen snapshot at `saved_versions/v2.1/` and `combo_b_video_pipeline_v2.1.ipynb`.

## [2.0.0] — Modular Self-Contained Colab Architecture & Multi-GPU Auto-Tuning
- Refactored monolithic notebook into modular `pipeline/` package embedded byte-for-byte into Cell 1 via `build_notebook.py`.
- Added automatic multi-GPU profiling (`L4`, `A100_40GB`, `A100_80GB`, `G4` Blackwell, `T4`), dual upscalers (FlashVSR+ & SeedVR2), dual interpolators (GIMM-VFI with all 5 CuPy 13 / CUDA 13 / Python 3.13 patches & Practical-RIFE v4.25), Tool 1 (`720×480` inspector & pre-processor), Tool 3 (Before/After compare), and atomic chunk checkpoints.
- Archived frozen snapshot at `saved_versions/v2.0/` and `combo_b_video_pipeline_v2.0.ipynb`.

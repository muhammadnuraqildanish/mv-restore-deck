# Changelog

All notable changes to **MV Restore Deck / Video Restoration Pipeline** are documented in this file.

## [3.2.0] — Real-Time Optical GPU Glass Physics, Animated Win7 Sheen, Live VFD Polish, Aero SFX & Latest Stack

### Added & Upgraded
- **Real-Time Optical GPU Glass & Unified 3D Virtual Light Rig (`assets/shaders/aero_glass_refract.frag`, `lib/widgets/aero_light_rig.dart`, `lib/widgets/aero_glass_panel.dart`):**
  - **True Live-Pixel Backdrop Refraction (`ImageFilter.shader`):** Custom Impeller GLSL fragment shader composed over `ImageFilter.blur` that samples live pixels behind each glass frame to refract edges & rounded corners via analytical SDF bevel normals with subtle RGB chromatic dispersion and procedural etched frosted-crystal micro-grain (with seamless Skia fallback).
  - **Unified 3D Virtual Light Source:** One global light vector driven by **Android hardware gravity/tilt sensor** (`EventChannel` in `MainActivity.kt`), **Desktop mouse cursor**, and **live vertical scroll parallax** — moving every window's parallax Aero glare, directional anisotropic bevel glint, and VFD glass reflection together in unison.
  - **Z-Depth Optical Layering & Interactive Touch Caustic:** Elevated modals, slide-over drawers, and the Windows 7 Aero Glass Superbar render on a higher optical plane (`AeroGlassDepth.floating`) with deeper blur, stronger edge refraction, faster parallax, softer shadows, and local touch/cursor caustic bloom.
- **Animated Windows 7 Aero Progress Sheen (`AeroProgressBar`):**
  - Classic luminous white-emerald light sweep gliding continuously across progress bars during Drive uploads, `VIDEO_TS` staging, and active Colab chunk rendering.
- **Live VFD Broadcast Deck Polish (`lib/widgets/vfd_signal_well.dart`):**
  - Smoothly animated 20-segment VRAM/RAM/chunk LED bar meters with glowing **peak-hold** indicators, light-rig synced phosphor glass reflections, and live pulsing hardware status LEDs (`AeroStatusLed(pulse: true)`) during active GPU runs.
- **Optional 2000s Aero Glass Sound Effects (`lib/core/services/aero_sound_engine.dart`, `MainActivity.kt`):**
  - Zero-bloat synthesized 44.1 kHz 16-bit PCM crystal glass cues (`click`, `switch`, `complete`, `warn`) via native Android `AudioTrack` and pure-Dart WAV synthesis on Desktop, controlled by the **2000s Aero Glass Sound Effects** toggle in Deck Settings & Studio Rack.
- **Latest Stack & Zero Build Warnings:**
  - Patched `desktop_drop 0.8.4` (`third_party/desktop_drop`) with the upstream Built-in Kotlin `project.pluginManager.apply('kotlin-android')` fix so AGP 9.3.1 emits zero KGP warnings while retaining 100% `cross_file 0.3` compatibility with `file_picker ^13.6.3` on Android, Windows, macOS, and Linux; replaced `share_plus` with a direct native Android `FileProvider` Sharesheet + Desktop reveal/clipboard bridge; migrated state cleanly to `flutter_riverpod ^3.5.0` (`Notifier`/`NotifierProvider`); upgraded `flutter_lints ^6.0.0`; and updated GitHub Actions workflows to Node 24-native `v6`/`v7`/`v8` actions.

## [3.1.0] — True Windows 7 Aero Glass / Frutiger Aero (Zero Material Framework) & Full VIDEO_TS Folder Import

### Changed & Fixed
- **100% Pure `package:flutter/widgets.dart` UI Engine (ZERO Material Design Framework):**
  - Removed `material_ui`, `cupertino_ui`, and `uses-material-design` completely from `pubspec.yaml` and replaced `MaterialApp`/`Scaffold`/`Drawer`/`TextField`/`DropdownButton`/`Dialog`/`showModalBottomSheet`/Material Icons with a bespoke pure-widgets engine (`WidgetsApp`, `AeroThemeScope`, `EditableText`, `OverlayEntry`, custom `PageRouteBuilder` windows/drawers/sheets, and custom-painted glossy 2000s Frutiger Aero vector icons in `lib/widgets/aero_icons.dart`).
- **Authentic Windows 7 DWM Aero Glass & Vista Ultimate Smoked Aero Visual Overhaul:**
  - Rewrote `assets/shaders/aero_aurora.frag` & `AeroAmbientCanvas` with vivid Windows 7 Harmony sky/aqua/meadow silk aurora ribbons and 3D translucent water-glass spheres so frosted glass frames visibly refract bright color and light.
  - Rebuilt `AeroGlassPanel` as true Windows 7 DWM Aero Glass window chrome: low-opacity crystal `BackdropFilter` bezel wrapping recessed client panes on all 4 sides, iconic ~32° diagonal Aero glass reflection glare streaks, double-stroke outer dark hairline + inner bright white specular rim, and radiant white DWM caption halos.
  - Rebuilt mobile navigation as an authentic translucent **Windows 7 Aero Glass Superbar** taskbar with glossy glass taskbar tiles and a glowing 3D **Frutiger Aero Start Orb** for Deck Settings.
  - Made **Win7 Aero Glass (Crystal)** the default theme alongside **Vista Smoked Aero** (Dark), fixed theme/segment transition flicker, and eliminated truncated labels on mobile screens.
- **Full `VIDEO_TS` Folder Import (Desktop, Android 11+ SAF & Google Drive):**
  - Added `Import VIDEO_TS Folder` (`FilePicker.pickDirectory()`) alongside `Pick .ISO / .VOB File` in Tool 0 (DVD Ripper), with automatic detection of direct `VIDEO_TS/` directories, parent DVD folders containing `VIDEO_TS/`, and `VIDEO_TS.IFO` paths plus live `.IFO`/`.BUP`/`.VOB` file count & size verification.
  - Added native Android Storage Access Framework (`DocumentsContract`) directory staging in `MainActivity.kt` so picking a `VIDEO_TS` folder works cleanly under Android 11–16 Scoped Storage.
  - Upgraded `JobOrchestrator`, `DriveRestClient`, `DriveFileBrowserDialog`, desktop drag-and-drop, and the remote Colab driver so local `VIDEO_TS` folders recursively upload to `/content/api_work/VIDEO_TS/`, Google Drive `VIDEO_TS` folders (and nested DVD root folders) can be browsed/selected or uploaded directly from Tool 0, and dropped `VIDEO_TS` folders route automatically into Tool 0.

## [3.0.0] — Native Flutter (Dart) Rebase & 2000s-Modern Frutiger Aero Mastering Deck

### Added
- **Native Cross-Platform Flutter (Dart) App (`lib/`, `android/`, `windows/`, `macos/`, `linux/`):**
  - Rebased from Python stdlib Web GUI + Chaquopy/PyInstaller into native ARM64/x64 machine code powered by Flutter's **Impeller GPU renderer** (60/120fps, instant cold start, **zero WebView**, **zero on-device Python runtime**).
  - Keeps all **12 `pipeline/*.py` modules 100% intact** as Flutter assets, packed into an in-memory `.tar.gz` directly in Dart (`PayloadBundler`) and uploaded to Google Colab VMs with 100% checkpoint & notebook compatibility (`MyDrive/upscale/chunks/`).
- **Pure-Dart Control Plane & Domain Engine (`lib/core/`):**
  - Full pure-Dart ports of OAuth 2.0 PKCE (Desktop loopback HTTP server & Android Chrome Custom Tabs `mvrestoredeck://oauth-done`), Desktop `gcloud` ADC + `X-Goog-User-Project`, Google Colab Public API `v1beta` (`operations:wait`, idempotent UUID4 `requestId`, GPU fallback ladders), Jupyter Runtime Proxy HTTPS + RFC 6455 TLS WebSocket with ~1-hour proxy token auto-refresh, Google Drive REST API v3, 24 MiB chunked Local uploads, 32 MiB Range-resumable downloads, exact divisible-by-128 resolution math, GPU auto-tuning & L4 53 GiB RAM OOM guardrails, and strict post-verification `DELETE /v1beta/{runtime}` teardown.
- **2000s-Modern Frutiger Aero / Windows Aero Glass Design System (`lib/theme/`, `lib/widgets/`):**
  - Strictly `useMaterial3: false` — bespoke translucent frosted glass panels (`AeroGlassPanel`), Impeller GLSL aurora backdrop (`assets/shaders/aero_aurora.frag`), split-horizon glossy gel buttons (`AeroGelButton`), luminous status LEDs (`AeroStatusLed`), recessed VFD broadcast telemetry wells (`VfdSignalWell`), bundled `Inter` + `JetBrains Mono` fonts, switchable **Aero Obsidian** (dark smoked glass) & **Aero Crystal** (light sky glass) themes, and Glass Quality selector (`Full Aero Glass` / `Balanced` / `Low-GPU Solid`).
  - 4-breakpoint adaptive shell (`Ultrawide`, `Desktop`, `Tablet`, `Phone`) with all **8 Studio Modules**: Restore Workbench, Jobs & Checkpoints, Tool 0 (DVD Ripper), Tool 1 (720×480 Source Fix), Tool 2 (MV Cleanup & QC), Tool 3 (Compare), Tool 4 (Audio Studio), and Colab API & Runtimes.
- **Native Platform Integrations & GitHub Actions Release Pipeline:**
  - Android 12+ SplashScreen API, Predictive Back, Edge-to-Edge transparent bars, Kotlin `JobForegroundService` (`dataSync`) persistent chunk-progress notifications, native Sharesheet, haptics, and Launcher App Shortcuts (*Quick Restore*, *Active Jobs*, *Stop All GPUs*).
  - Desktop drag-and-drop media input, `Alt+1..8` module shortcuts, and automated GitHub Actions builds for **Android `.apk`**, **Windows x64 `.zip`**, **macOS `.app.zip`**, and **Linux x64 `.tar.gz`** alongside `combo_b_video_pipeline.ipynb` and CLI `.pyz`.

## [2.2.0] — Cross-Platform Studio Web GUI, Executables, Android Support & Colab Public API

### Added
- **Device-Aware Local Browser Studio Web GUI (`pipeline/web_gui.py`, `web_gui/`, `colab_api_gui.py`):**
  - 2000s broadcast/MV mastering aesthetic (**Studio Titanium** & **2000s Silver Deck** themes, recessed VFD glass telemetry readouts, tactile deck controls) with zero Flask/Node/pip dependencies.
  - Full device awareness across **Ultrawide, Desktop, Tablet, and Handheld Phone** (Android & iOS) with touch ergonomics, sticky VFD Mini-Bar, 5-tab Handheld Bottom Hardware Dock, Tools & Deck bottom sheets, OS quick-jump file browser shortcuts, `--lan` Wi-Fi Companion mode, and installable **PWA** (`manifest.webmanifest`, `icon.svg`, network-first `sw.js`).
  - Exposes 100% of pipeline features: all 5 quality presets, Drive/Local file browser + drag-and-drop upload, FlashVSR+ & SeedVR2 (all 9 models), GIMM-VFI / RIFE / 1× skip, H.265 10-bit / H.264 / ProRes 422 HQ, 35mm film grain, EBU R128 loudnorm, live resolution/GPU/guardrail monitor, synced CLI command generator, streaming VFD job console with detached job re-attach, checkpoint cleaner, OAuth 2.0 PKCE / ADC login, eligible GPU specs, GPU priority acquirer, and 1-click **Stop All GPUs**.
- **Native Android App (`android_app/` → `MV_Restore_Deck_Android.apk`, Zero Termux):**
  - Standalone Android `.apk` (Android 7.0–16, 64-bit `arm64-v8a` + `x86_64`, 16 KB page-size compliant) embedding CPython 3.13 via Chaquopy 17.1.0 with automatic Gradle source sync from `pipeline/` and `web_gui/`.
  - Android Foreground Service (`StudioService.kt`) keeping the local HTTP studio server, Colab GPU monitor, and `AUTO_DISCONNECT` safety net alive when backgrounded; native full-screen `WebView` (`MainActivity.kt`) with system document file picker, automatic Chrome Google OAuth 2.0 PKCE sign-in + `mvrestoredeck://oauth-done` deep-link return, theme-synced status/navigation bars, and hardware back handling.
- **Cross-Platform Executables & Launchers (`build_executables.py`, `.github/workflows/build-executables.yml`):**
  - Pure-stdlib single-file universal executable `dist/mv_restore_deck.pyz` embedding all 12 `pipeline/*.py` modules + `web_gui/`.
  - Double-click launchers for Windows (`.bat` + `_LAN.bat`), macOS (`MV Restore Deck.app` + `.command`), Linux (`mv-restore-deck` + `.desktop`), and optional Android Termux (`MV_Restore_Deck_Android_Termux.sh` + `ANDROID_QUICKSTART.txt`).
  - GitHub Actions workflow compiling & verifying **Native Android `.apk`**, Windows x64 `.exe`, macOS ARM64, macOS x64, Linux x64, and Universal `.pyz`.
- **Official Google Colab Public API Runner (`pipeline/colab_api.py`, `colab_api_run.py`):**
  - Pure-stdlib `colaboratory.googleapis.com/v1beta` client with PKCE OAuth 2.0 + `gcloud` ADC auth, server-side `operations:wait` GPU queue with idempotent UUID4 `requestId`, priority fallback ladders (`G4,H100,A100,L4,T4`), RFC 6455 TLS WebSocket + Jupyter proxy, ~1-hour proxy token auto-refresh, Drive REST API v3 mode, Local PC chunked upload/per-chunk sync/Range download mode, detached multi-hour job `attach`, `register_url_opener()` hook for native Android OAuth browser launch, and persistence-verified `DELETE /v1beta/{runtime}` teardown.
- **NVIDIA H100 (`sm_90`, 80GB HBM3) GPU Profile** in `pipeline/config.py` and `pipeline/gpu.py`.
- **Automated Verification & Cross-OS CI:** Expanded offline test suite to **50 tests** (`validate_pipeline.py`), enforced LF normalization (`.gitattributes`) for Windows CI parity, fixed macOS APFS canonical filename resolution in `resolve_input_video()`, and archived frozen `v2.1.0` snapshot (`saved_versions/v2.1/` and `combo_b_video_pipeline_v2.1.ipynb`).

## [2.1.0] — 90s/2000s MV Restoration Suite, DVD Ripper, Film Grain, Studio Audio Sync & Batch Queue
- Added **Tool 0 (`pipeline/dvd_tools.py`)**: Lossless `VIDEO_TS`/`.iso` → `.mkv` extractor (MakeMKV, `lsdvd`+`mplayer`+`mkvmerge`, FFmpeg `dvdvideo`, pure-Python `.IFO` fallback), Greatest Hits chapter splitter, timestamp remuxer, and standalone CLI.
- Added **Tool 2 (`pipeline/mv_tools.py`)**: 6-frame/4-way cadence diagnostic, 6 analog/broadcast MV cleanup presets, logo coordinate grid + `delogo`, NTSC 7.5 IRE `signalstats` QC, black slate detection/trimming, post-scale luma-only 35mm film grain (`subtle_35mm`/`medium_35mm`/`heavy_35mm`), 2-pass EBU R128 `loudnorm`, and FFT cross-correlation studio FLAC/WAV auto-sync (with PAL 4.096% speedup fix).
- Added multi-video batch queue mode (`INPUT_VIDEO = "1,2"` or `"batch_all"`).
- Archived frozen snapshot at `saved_versions/v2.1/` and `combo_b_video_pipeline_v2.1.ipynb`.

## [2.0.0] — Modular Self-Contained Colab Architecture & Multi-GPU Auto-Tuning
- Refactored monolithic notebook into modular `pipeline/` package embedded byte-for-byte into Cell 1 via `build_notebook.py`.
- Added automatic multi-GPU profiling (`L4`, `A100_40GB`, `A100_80GB`, `G4` Blackwell, `T4`), dual upscalers (FlashVSR+ & SeedVR2), dual interpolators (GIMM-VFI with all 5 CuPy 13 / CUDA 13 / Python 3.13 patches & Practical-RIFE v4.25), Tool 1 (`720×480` inspector & pre-processor), Tool 3 (Before/After compare), and atomic chunk checkpoints.
- Archived frozen snapshot at `saved_versions/v2.0/` and `combo_b_video_pipeline_v2.0.ipynb`.

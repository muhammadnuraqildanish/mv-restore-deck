# MV Restore Deck — Web GUI, Cross-Platform Executables & Android Guide

**MV Restore Deck** (`v2.2.0`) is a zero-dependency local browser mastering workstation built with pure Python standard library (`pipeline/web_gui.py`) and Vanilla HTML/CSS/JS (`web_gui/`). Its visual design draws from 2000s broadcast post-production hardware (DigiBeta VTR decks, Sony Vegas, brushed anodized metal chassis, and smoked-glass VFD telemetry displays) modernized for crisp readability across **Desktop, Ultrawide, Tablet, and Android/iOS Phones**.

---

## 1. Native Android App (`.apk` — Zero Termux Required!)

Install **MV Restore Deck** directly on your Android phone or tablet (Android 7.0–16, 64-bit `arm64-v8a` & `x86_64`, 16 KB page-size compliant) with **no Termux, no terminal, and no external Python setup**:

1. Download **`MV_Restore_Deck_Android.apk`** from **GitHub Releases** or from the latest run of **Actions → Build Native Executables & Android APK**.
2. Tap the APK on your Android device (allow *"Install unknown apps"* if prompted) and launch **MV Restore Deck** from your home screen.
3. **What's inside the Native APK ([`android_app/`](../android_app/)):**
   - **Embedded CPython 3.13 (Chaquopy 17.1.0):** Runs all 12 `pipeline/*.py` modules + `pipeline/web_gui.py` natively on-device (single source of truth synced automatically from `pipeline/` and `web_gui/` at Gradle build time).
   - **Android Foreground Service (`StudioService.kt`):** Keeps the local studio server, Google Colab Public API job monitor, and `AUTO_DISCONNECT` safety net alive even when Chrome is open or your screen locks — with a persistent silent notification and 1-tap **Stop Server** action.
   - **Automatic Chrome Google OAuth 2.0 PKCE + Deep-Link Return:** Tapping **Start Browser OAuth Sign-In** launches Chrome/system browser via Android `Intent.ACTION_VIEW` (avoiding Google's embedded WebView OAuth block) and automatically bounces back into the app via `mvrestoredeck://oauth-done` once authorized.
   - **Native System File Picker:** Selecting `client_secret.json` or staging local videos opens Android's native document picker (`ACTION_OPEN_DOCUMENT`), supporting `.json`, `.mkv`, `.mp4`, `.mov`, `.vob`, `.iso`, `.flac`, and `.wav`.
   - **Theme-Synced System Bars & Hardware Back Handling:** Switching between **Studio Titanium** and **2000s Silver Deck** updates Android's status/navigation bars live; pressing Back closes open modals/sheets before minimizing to background without interrupting active Colab GPU runs.

### Building the Android APK Yourself
```bash
# Requires JDK 17+, Android SDK 35, and Python 3.13 on PATH
cd android_app
./gradlew :app:assembleDebug
# Output APK: android_app/app/build/outputs/apk/debug/app-debug.apk
```

---

## 2. Running on Windows, macOS, Linux & Optional Companion Modes

### Build Desktop Launchers Locally (Zero Pip Dependencies)
```bash
python build_executables.py
```
This creates `dist/` containing:
- `mv_restore_deck.pyz` — Single-file cross-platform executable embedding all 12 `pipeline/*.py` modules + `web_gui/` (HTML/CSS/JS/PWA).
- `MV_Restore_Deck_Windows.bat` & `MV_Restore_Deck_Windows_LAN.bat` — Windows double-click launchers.
- `MV Restore Deck.app/` & `MV_Restore_Deck_macOS.command` — macOS app bundle & script (Apple Silicon & Intel).
- `mv-restore-deck` & `mv-restore-deck.desktop` — Linux launcher & desktop entry.
- `MV_Restore_Deck_Android_Termux.sh` & `ANDROID_QUICKSTART.txt` — Optional legacy Termux launcher & guide.
- `MV_Restore_Deck_v2.2.0_Universal.zip` — All-in-one portable bundle preserving Unix executable permissions.

### Platform Quickstart

| Platform | Recommended Launch | Notes |
| :--- | :--- | :--- |
| **Android (Native APK)** | Install `MV_Restore_Deck_Android.apk` from Releases / Actions | **Zero Termux.** Embedded Python 3.13, Foreground Service, native file picker, and Chrome OAuth deep-link return. |
| **Windows** | Double-click `dist/MV_Restore_Deck_Windows.bat` (or `MV_Restore_Deck_Windows_x64.exe`) | Use `MV_Restore_Deck_Windows_LAN.bat` to control from any phone/iPad over Wi-Fi. |
| **macOS** | Double-click `dist/MV Restore Deck.app` or `MV_Restore_Deck_macOS.command` | Supports Apple Silicon (`arm64`) and Intel (`x86_64`). Right-click → Open if Gatekeeper prompts on first run. |
| **Linux** | `./dist/mv_restore_deck.pyz` or `./dist/mv-restore-deck` | Works on Ubuntu, Fedora, Arch, WSL2 (auto-opens Windows browser via `wslview` / `cmd.exe`). |
| **Android / iPad (Wi-Fi Companion)** | Run `python dist/mv_restore_deck.pyz --lan` on your PC/Mac, then open the printed `http://192.168.x.x:7860/` URL on your device | Optional remote-control mode; uses the same Handheld Phone/Tablet touch layout. |
| **Android (Termux Fallback)** | `bash ~/storage/downloads/MV_Restore_Deck_Android_Termux.sh` | Optional CLI fallback if you prefer running `.pyz` inside Termux. |

### Compiling Zero-Python Native Desktop Executables (`.exe` / macOS / Linux ELF)
If you want a standalone native desktop binary that requires **no Python installation** on the target machine:
```bash
pip install pyinstaller
python build_executables.py --native
```
Or push a version tag (`git tag v2.2.0 && git push origin v2.2.0`) / trigger **Actions → Build Native Executables & Android APK** in GitHub to automatically build **Native Android `.apk`**, Windows x64 `.exe`, macOS ARM64, macOS x64, Linux x64, and the Universal `.pyz` bundle via [`.github/workflows/build-executables.yml`](../.github/workflows/build-executables.yml).

---

## 2. Device-Aware Adaptive Architecture

MV Restore Deck detects both the **host OS/packaging mode** (`/api/device`) and the **client viewport/pointer/standalone PWA state** automatically:

| Device Class | Viewport | Layout & Ergonomics |
| :--- | :--- | :--- |
| **Ultrawide** | `≥ 1680px` | Expanded 1720px studio deck with wide 430px sticky **Live Signal Monitor**. |
| **Desktop** | `1101–1679px` | 3-zone mastering workbench (Left Rack Rail + Center Modules + Sticky Right VFD Signal Monitor) + OS keyboard shortcuts (`Alt+1..8` views, `Ctrl+Enter` / `⌘+Enter` Dry-Run, `Esc` close modals). |
| **Tablet** | `680–1100px` | Collapsible `Rack` drawer, 3-column preset pads, touch-sized 42px+ controls. |
| **Handheld Phone** | `< 680px` | Single-line compact header, 2-cell VFD status strip, horizontal swipe-snap preset cards, `16px` non-zooming inputs, 44px+ thumb targets, safe-area inset padding, **sticky VFD Mini-Bar** (`2880×2160 · L4 · ● Run`), **5-tab Bottom Hardware Dock** (`Restore`, `Tools`, `Jobs`, `Colab`, `Deck`), and bottom sheets for **Tools** & **Deck/Device/LAN**. |

You can also override the layout manually at any time using the **Layout Mode** selector in the left rail (Desktop/Tablet) or the **Deck** bottom sheet (Phone).

---

## 3. Studio Modules Overview

1. **Restore & Upscale Workbench** — 5 mastering presets, Drive/Local storage bay with OS Quick-Folder file browser & drag-and-drop upload, FlashVSR+ & SeedVR2 (all 9 models), GIMM-VFI / RIFE / 1× Skip, H.265 10-bit / H.264 / ProRes 422 HQ, 35mm film grain, EBU R128 loudnorm, Colab GPU Priority Ladder, and live **VFD Signal Monitor** with real-time VRAM/RAM guardrails & synced CLI preview.
2. **Jobs & Checkpoints** — Live streaming VFD terminal console, detached remote job **Re-Attach**, and safe dry-run-first chunk checkpoint cleaner for both Local PC and Google Drive.
3. **DVD Ripper (Tool 0)** — Lossless `VIDEO_TS` / `.iso` → MKV, Greatest Hits chapter splitting, timestamp repair.
4. **720×480 & Source Fix (Tool 1)** — Telecine/interlacing probe, IVTC, deinterlacing, auto/manual overscan crop, Rec.601→709, square-pixel bake.
5. **MV Cleanup & QC (Tool 2)** — All 6 MV presets (`dvd_mpeg2_cleanup`, `vhs_analog_tape`, `digibeta_broadcast`, `tv_rip_delogo`, `low_bitrate_web_vcd`, `custom`), VHS bottom crop, chroma shift, rainbow fix, deband/deblock/denoise, `delogo` + coordinate grid, 7.5 IRE broadcast levels QC, 4-way cadence proof, and black slate trimming.
6. **Audio Studio (Tool 4)** — AC-3→AAC, 2-pass EBU R128 loudnorm, external studio FLAC/WAV FFT cross-correlation auto-sync, PAL 4.096% speedup fix.
7. **Before / After Compare (Tool 3)** — Side-by-side, animated split-wipe, or stacked MP4 + contact sheet PNG.
8. **Colab API & Runtimes** — Guided 3-step setup, client-side `client_secret.json` loader for browser PKCE sign-in, `gcloud` ADC verify, subscription & eligible GPU specs table, GPU priority ladder acquirer, active runtimes list with Colab browser attach URLs, and 1-click **Stop All GPUs**.

#!/usr/bin/env python3
"""Cross-platform executable & launcher packager for MV Restore Deck (v2.2.0).

Builds runnable executables for Windows, macOS, Linux, and Android:
1. Default (pure Python stdlib, zero external dependencies):
   - ``dist/mv_restore_deck.pyz``: Single-file cross-platform executable archive
     embedding all 12 ``pipeline/*.py`` modules + ``web_gui/`` (HTML/CSS/JS/PWA).
     Runs natively on Windows, macOS, Linux, and Android (Termux / Pydroid 3).
   - Double-click OS launchers in ``dist/``:
       * Windows : ``MV_Restore_Deck_Windows.bat``, ``MV_Restore_Deck_Windows_LAN.bat``
       * macOS   : ``MV Restore Deck.app/`` bundle + ``MV_Restore_Deck_macOS.command``
       * Linux   : ``mv-restore-deck`` + ``mv-restore-deck.desktop``
       * Android : ``MV_Restore_Deck_Android_Termux.sh`` + ``ANDROID_QUICKSTART.txt``
   - Portable archive ``dist/MV_Restore_Deck_v2.2.0_Universal.zip`` containing all of the above.

2. Optional native standalone zero-Python binary (``--native``, requires PyInstaller on target OS):
   - Compiles a standalone ``.exe`` (Windows), ``.app``/Mach-O (macOS), or ELF (Linux)
     that bundles Python + ``pipeline/*.py`` + ``web_gui/`` so the target machine needs
     no Python installation at all.

Usage:
    python build_executables.py
    python build_executables.py --native
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parent
PIPELINE_DIR = REPO_ROOT / "pipeline"
WEB_GUI_DIR = REPO_ROOT / "web_gui"
DEFAULT_DIST_DIR = REPO_ROOT / "dist"

PYZ_MAIN_SOURCE = '''#!/usr/bin/env python3
"""Universal executable entrypoint for MV Restore Deck (Windows / macOS / Linux / Android)."""

from __future__ import annotations

import sys


def _main() -> int:
    # Support both default Studio Web GUI and `mv_restore_deck.pyz cli <subcommand> ...`
    if len(sys.argv) >= 2 and sys.argv[1] == "cli":
        from pipeline.colab_api import main as cli_main

        return cli_main(sys.argv[2:])
    from pipeline.web_gui import main as gui_main

    return gui_main(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(_main())
'''

WINDOWS_BAT = r"""@echo off
setlocal
title MV Restore Deck (v2.2.0)
cd /d "%~dp0"

where py >nul 2>nul
if %ERRORLEVEL%==0 (
    py -3 "%~dp0mv_restore_deck.pyz" %*
    goto :done
)

where python >nul 2>nul
if %ERRORLEVEL%==0 (
    python "%~dp0mv_restore_deck.pyz" %*
    goto :done
)

echo.
echo [MV Restore Deck] Python 3.10+ was not found on PATH.
echo Install Python 3 from https://www.python.org/downloads/windows/ (check "Add python.exe to PATH")
echo or download the standalone Windows .exe from GitHub Releases.
echo.
pause
exit /b 1

:done
if not %ERRORLEVEL%==0 (
    echo.
    echo MV Restore Deck exited with code %ERRORLEVEL%.
    pause
)
endlocal
"""

WINDOWS_LAN_BAT = r"""@echo off
setlocal
title MV Restore Deck (LAN / Android Companion Mode)
call "%~dp0MV_Restore_Deck_Windows.bat" --lan %*
endlocal
"""

MACOS_COMMAND = """#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  exec python3 "$DIR/mv_restore_deck.pyz" "$@"
else
  echo "Python 3.10+ is required. Install via https://www.python.org/downloads/macos/ or Homebrew (brew install python)."
  read -r -p "Press Enter to close..."
  exit 1
fi
"""

MACOS_APP_INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>MV Restore Deck</string>
  <key>CFBundleDisplayName</key>
  <string>MV Restore Deck</string>
  <key>CFBundleIdentifier</key>
  <string>io.mvrestore.deck</string>
  <key>CFBundleVersion</key>
  <string>2.2.0</string>
  <key>CFBundleShortVersionString</key>
  <string>2.2.0</string>
  <key>CFBundleExecutable</key>
  <string>MVRestoreDeck</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
"""

MACOS_APP_LAUNCHER = """#!/usr/bin/env bash
set -euo pipefail
RES_DIR="$(cd "$(dirname "$0")/../Resources" && pwd)"
PY_BIN=""
for cand in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3 "$(command -v python3 || true)"; do
  if [ -n "$cand" ] && [ -x "$cand" ]; then
    PY_BIN="$cand"
    break
  fi
done
if [ -z "$PY_BIN" ]; then
  osascript -e 'display alert "Python 3 Required" message "Install Python 3.10+ from python.org or Homebrew to launch MV Restore Deck."'
  exit 1
fi
exec "$PY_BIN" "$RES_DIR/mv_restore_deck.pyz" "$@"
"""

LINUX_WRAPPER = """#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$DIR/mv_restore_deck.pyz" "$@"
"""

LINUX_DESKTOP = """[Desktop Entry]
Type=Application
Name=MV Restore Deck
Comment=2000s-Modern Video Restoration & Colab Public API Studio (v2.2.0)
Exec=python3 %k/../mv_restore_deck.pyz
Terminal=true
Categories=AudioVideo;Video;
"""

ANDROID_TERMUX_SH = """#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"

if ! command -v python >/dev/null 2>&1 && ! command -v python3 >/dev/null 2>&1; then
  echo "[MV Restore Deck] Installing Python inside Termux..."
  pkg update -y && pkg install -y python
fi

PY_BIN="$(command -v python3 || command -v python)"

if [ ! -d "$HOME/storage/downloads" ] && command -v termux-setup-storage >/dev/null 2>&1; then
  echo "[Tip] Run 'termux-setup-storage' once to browse Android Downloads directly."
fi

echo "Launching MV Restore Deck on Android..."
exec "$PY_BIN" "$DIR/mv_restore_deck.pyz" "$@"
"""

ANDROID_QUICKSTART = """MV RESTORE DECK (v2.2.0) — ANDROID, WINDOWS, MACOS & LINUX QUICKSTART
========================================================================

1. WINDOWS
   - Double-click:  MV_Restore_Deck_Windows.bat
   - Wi-Fi / Phone Companion mode:  MV_Restore_Deck_Windows_LAN.bat
   - Or CLI:  python mv_restore_deck.pyz --port 7860

2. MACOS (Apple Silicon & Intel)
   - Double-click:  MV Restore Deck.app  (or MV_Restore_Deck_macOS.command)
   - Tip: If macOS Gatekeeper asks on first run, right-click -> Open.

3. LINUX
   - Run directly:  ./mv_restore_deck.pyz   (or ./mv-restore-deck)

4. ANDROID — NATIVE APK (RECOMMENDED, ZERO TERMUX!)
   Way A — Install the Native Android App (No Termux, No PC needed):
     1) Download MV_Restore_Deck_Android.apk from GitHub Releases or GitHub Actions.
     2) Tap the APK to install and open "MV Restore Deck" directly from your home screen!
     3) Embedded CPython 3.13 + Foreground Service + native file picker + automatic Chrome OAuth return.

   Way B — Control from Android over Wi-Fi (PC/Mac host):
     1) Start MV Restore Deck on Windows/Mac/Linux with `--lan` (or MV_Restore_Deck_Windows_LAN.bat).
     2) Open the printed http://192.168.x.x:7860/ URL in Chrome on your Android phone/tablet.
     3) The UI automatically switches to Handheld Phone / Tablet Touch layout!

   Way C — Optional Termux CLI Fallback:
     1) Install Termux from F-Droid (https://f-droid.org/packages/com.termux/).
     2) Run: termux-setup-storage && pkg install -y python
     3) Run: bash ~/storage/downloads/MV_Restore_Deck_Android_Termux.sh

5. HEADLESS CLI VIA THE SAME EXECUTABLE
   python mv_restore_deck.pyz cli setup
   python mv_restore_deck.pyz cli run --storage drive --input 1 --preset dvd_best_quality --gpu G4,A100,L4
"""


def _make_executable(path: Path) -> None:
    try:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def build_universal_pyz(output_path: Path) -> Path:
    """Build single-file cross-platform executable ``mv_restore_deck.pyz`` (pure stdlib)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr("__main__.py", PYZ_MAIN_SOURCE.encode("utf-8"))
        for py_file in sorted(PIPELINE_DIR.glob("*.py")):
            if py_file.is_file():
                zf.write(py_file, arcname=f"pipeline/{py_file.name}")
        for asset in sorted(WEB_GUI_DIR.rglob("*")):
            if asset.is_file() and not asset.name.startswith("."):
                rel = asset.relative_to(WEB_GUI_DIR).as_posix()
                zf.write(asset, arcname=f"web_gui/{rel}")

    shebang = b"#!/usr/bin/env python3\n"
    output_path.write_bytes(shebang + buf.getvalue())
    _make_executable(output_path)
    return output_path


def build_os_launchers(dist_dir: Path, pyz_path: Path) -> dict[str, Path]:
    """Generate double-click launchers for Windows, macOS (.app + .command), Linux, and Android."""
    dist_dir.mkdir(parents=True, exist_ok=True)
    created: dict[str, Path] = {"pyz": pyz_path}

    # Windows
    win_bat = dist_dir / "MV_Restore_Deck_Windows.bat"
    win_bat.write_bytes(WINDOWS_BAT.replace("\n", "\r\n").encode("utf-8"))
    created["windows_bat"] = win_bat

    win_lan = dist_dir / "MV_Restore_Deck_Windows_LAN.bat"
    win_lan.write_bytes(WINDOWS_LAN_BAT.replace("\n", "\r\n").encode("utf-8"))
    created["windows_lan_bat"] = win_lan

    # macOS (.command + full .app bundle)
    mac_cmd = dist_dir / "MV_Restore_Deck_macOS.command"
    mac_cmd.write_text(MACOS_COMMAND, encoding="utf-8", newline="\n")
    _make_executable(mac_cmd)
    created["macos_command"] = mac_cmd

    app_dir = dist_dir / "MV Restore Deck.app"
    macos_bin_dir = app_dir / "Contents" / "MacOS"
    macos_res_dir = app_dir / "Contents" / "Resources"
    macos_bin_dir.mkdir(parents=True, exist_ok=True)
    macos_res_dir.mkdir(parents=True, exist_ok=True)
    (app_dir / "Contents" / "Info.plist").write_text(MACOS_APP_INFO_PLIST, encoding="utf-8", newline="\n")
    app_exec = macos_bin_dir / "MVRestoreDeck"
    app_exec.write_text(MACOS_APP_LAUNCHER, encoding="utf-8", newline="\n")
    _make_executable(app_exec)
    shutil.copy2(pyz_path, macos_res_dir / "mv_restore_deck.pyz")
    created["macos_app"] = app_dir

    # Linux
    linux_sh = dist_dir / "mv-restore-deck"
    linux_sh.write_text(LINUX_WRAPPER, encoding="utf-8", newline="\n")
    _make_executable(linux_sh)
    created["linux_launcher"] = linux_sh

    linux_desktop = dist_dir / "mv-restore-deck.desktop"
    linux_desktop.write_text(LINUX_DESKTOP, encoding="utf-8", newline="\n")
    created["linux_desktop"] = linux_desktop

    # Android (Termux)
    android_sh = dist_dir / "MV_Restore_Deck_Android_Termux.sh"
    android_sh.write_text(ANDROID_TERMUX_SH, encoding="utf-8", newline="\n")
    _make_executable(android_sh)
    created["android_termux"] = android_sh

    # Quickstart
    guide = dist_dir / "ANDROID_QUICKSTART.txt"
    guide.write_text(ANDROID_QUICKSTART, encoding="utf-8", newline="\n")
    created["quickstart"] = guide

    return created


def build_portable_zip(dist_dir: Path, zip_path: Path) -> Path:
    """Bundle ``mv_restore_deck.pyz`` + all 4 OS launchers into a single portable ZIP."""
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for item in sorted(dist_dir.rglob("*")):
            if item.resolve() == zip_path.resolve() or not item.is_file():
                continue
            rel = item.relative_to(dist_dir).as_posix()
            info = zipfile.ZipInfo.from_file(item, arcname=f"MV_Restore_Deck/{rel}")
            info.compress_type = zipfile.ZIP_DEFLATED
            # Preserve Unix executable permission bits for macOS/Linux/Android
            st_mode = item.stat().st_mode
            info.external_attr = (st_mode & 0xFFFF) << 16
            zf.writestr(info, item.read_bytes())
    return zip_path


def build_native_pyinstaller(dist_dir: Path) -> int:
    """Compile a standalone zero-Python native executable on the current OS via PyInstaller."""
    if shutil.which("pyinstaller") is None:
        print(
            "[ERROR] PyInstaller is not installed on this machine.\n"
            "Install it with:  pip install pyinstaller\n"
            "Then re-run:      python build_executables.py --native",
            file=sys.stderr,
        )
        return 1

    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "MV_Restore_Deck",
        "--distpath",
        str(dist_dir / "native"),
        "--collect-submodules",
        "pipeline",
        "--add-data",
        f"{WEB_GUI_DIR}{sep}web_gui",
        "--add-data",
        f"{PIPELINE_DIR}{sep}pipeline",
        str(REPO_ROOT / "colab_api_gui.py"),
    ]
    print("Running PyInstaller:", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT))
    return proc.returncode


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python build_executables.py",
        description="Build MV Restore Deck cross-platform executables (.pyz, OS launchers, and optional PyInstaller native binary).",
    )
    parser.add_argument("--dist-dir", default=str(DEFAULT_DIST_DIR), help="Output dist directory (default: ./dist)")
    parser.add_argument(
        "--native",
        action="store_true",
        help="Also compile a standalone zero-Python native binary for this OS using PyInstaller.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    dist_dir = Path(args.dist_dir).expanduser().resolve()

    pyz_path = build_universal_pyz(dist_dir / "mv_restore_deck.pyz")
    created = build_os_launchers(dist_dir, pyz_path)
    zip_path = build_portable_zip(dist_dir, dist_dir / "MV_Restore_Deck_v2.2.0_Universal.zip")

    print("=" * 72)
    print("MV RESTORE DECK — CROSS-PLATFORM EXECUTABLES BUILT")
    print("=" * 72)
    print(f"Universal Executable (.pyz): {pyz_path} ({pyz_path.stat().st_size:,} bytes)")
    print(f"Windows Launchers          : {created['windows_bat'].name}, {created['windows_lan_bat'].name}")
    print(f"macOS App & Launcher       : {created['macos_app'].name}, {created['macos_command'].name}")
    print(f"Linux Launcher             : {created['linux_launcher'].name}, {created['linux_desktop'].name}")
    print(f"Android Termux Launcher    : {created['android_termux'].name}")
    print(f"Portable All-OS Bundle ZIP : {zip_path} ({zip_path.stat().st_size:,} bytes)")
    print("=" * 72)

    if args.native:
        return build_native_pyinstaller(dist_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

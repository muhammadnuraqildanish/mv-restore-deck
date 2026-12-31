"""Local browser Studio GUI server for the Video Restoration & Colab Public API Pipeline.

Serves a full-featured, zero-dependency web workstation (``web_gui/index.html``,
``styles.css``, ``app.js``) over ``127.0.0.1`` using Python's standard library
``ThreadingHTTPServer`` — works natively on Windows, macOS, and Linux without
installing Flask, FastAPI, Node.js, or any third-party packages.

All form controls, presets, GPU tuning guardrails, and CLI previews are driven live
from ``pipeline.config``, ``pipeline.gpu``, ``pipeline.dvd_tools``, ``pipeline.mv_tools``,
and ``pipeline.colab_api`` so the GUI is always 100% functional and in sync.

Launch:
    python -m pipeline.web_gui
    python colab_api_gui.py --port 7860
"""

from __future__ import annotations

import argparse
import io
import json
import mimetypes
import os
import platform
import re
import shlex
import socket
import sys
import threading
import urllib.parse
import uuid
import zipfile
import zipimport
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Sequence

from pipeline.colab_api import (
    AUTH_MODE_OPTIONS,
    BUDGET_GPU_FALLBACK_ORDER,
    COLAB_GPU_ACCELERATORS,
    COLAB_SCOPE,
    DEFAULT_GPU_FALLBACK_ORDER,
    DEFAULT_OAUTH_SCOPES,
    DRIVE_SCOPE,
    EMAIL_SCOPE,
    REMOTE_TOOL_OPTIONS,
    STORAGE_MODE_OPTIONS,
    ColabApiClient,
    ColabApiError,
    DriveRestClient,
    GpuAcquisitionPolicy,
    OAuthCredentials,
    default_config_dir,
    format_setup_guide,
    launch_remote_job,
    load_credentials,
    load_job_record,
    mask_secrets,
    monitor_remote_job,
    open_url_cross_platform,
    parse_client_secrets_file,
    parse_gpu_ladder,
    run_oauth_pkce_login,
)
from pipeline.config import (
    AUDIO_MODE_OPTIONS,
    EXPORT_FORMAT_OPTIONS,
    FILM_GRAIN_OPTIONS,
    GPU_PROFILE_OPTIONS,
    INTERP_ENGINE_OPTIONS,
    INTERP_MULTI_OPTIONS,
    QUALITY_PRESET_OPTIONS,
    QUALITY_PRESETS,
    SEEDVR2_ALLOWED_MODELS,
    SEEDVR2_COLOR_CORRECTION_OPTIONS,
    SEEDVR2_FP8_AND_GGUF_MODELS,
    SEEDVR2_FP16_MODELS,
    TARGET_RES_OPTIONS,
    TEMPORAL_COMPRESSION_OPTIONS,
    UPSCALER_ENGINE_OPTIONS,
    VSR_MODE_OPTIONS,
    PipelineConfig,
    compute_resolution_profile,
    list_media_files,
    sanitize_filename_tag,
)
from pipeline.dvd_tools import DVD_BACKENDS
from pipeline.gpu import HardwareInfo, resolve_gpu_plan
from pipeline.media_tools import format_bytes
from pipeline.mv_tools import (
    BROADCAST_LEVEL_MODES,
    DEBLOCK_OPTIONS,
    DENOISE_STRENGTH_OPTIONS,
    MV_CLEANUP_PRESET_OPTIONS,
    MV_CLEANUP_PRESETS,
)
from pipeline.runner import list_or_clean_checkpoints

AUDIO_EXTENSIONS: frozenset[str] = frozenset({".flac", ".wav", ".m4a", ".aac", ".mp3", ".ac3", ".ogg", ".opus"})


def _int_or(val: Any, default: int) -> int:
    if val is None or val == "":
        return default
    return int(val)


def _float_or(val: Any, default: float) -> float:
    if val is None or val == "":
        return default
    return float(val)

# Reference hardware snapshots for live pre-flight GPU tuning & guardrail previews
SIMULATED_GPU_HARDWARE: dict[str, HardwareInfo] = {
    "L4": HardwareInfo("NVIDIA L4", 22.0, 8, 9, 53.0, cpu_count=12, torch_version="2.6.0+cu130", cuda_version="13.0", python_version="3.13"),
    "A100_40GB": HardwareInfo("NVIDIA A100-SXM4-40GB", 39.6, 8, 0, 83.5, cpu_count=12, torch_version="2.6.0+cu130", cuda_version="13.0", python_version="3.13"),
    "A100_80GB": HardwareInfo("NVIDIA A100-SXM4-80GB", 79.2, 8, 0, 167.0, cpu_count=12, torch_version="2.6.0+cu130", cuda_version="13.0", python_version="3.13"),
    "H100": HardwareInfo("NVIDIA H100 80GB HBM3", 79.2, 9, 0, 180.0, cpu_count=26, torch_version="2.6.0+cu130", cuda_version="13.0", python_version="3.13"),
    "G4": HardwareInfo("NVIDIA RTX PRO 6000 Blackwell Server Edition", 95.6, 12, 0, 176.5, cpu_count=48, torch_version="2.6.0+cu130", cuda_version="13.0", python_version="3.13"),
    "T4": HardwareInfo("Tesla T4", 14.7, 7, 5, 12.7, cpu_count=2, torch_version="2.6.0+cu130", cuda_version="13.0", python_version="3.13"),
}

DVD_ACTION_OPTIONS: tuple[str, ...] = (
    "inspect_only",
    "extract_mkv",
    "extract_and_split_chapters",
    "split_chapters",
    "remux_fix_timestamps",
)
SOURCE_ACTION_OPTIONS: tuple[str, ...] = (
    "inspect_only",
    "auto_fix_all",
    "ivtc_tff",
    "ivtc_bff",
    "deinterlace_tff_2x",
    "deinterlace_bff_2x",
    "deinterlace_tff_1x",
    "deinterlace_bff_1x",
    "crop_square_only",
)
MV_ACTION_OPTIONS: tuple[str, ...] = (
    "apply_cleanup",
    "cadence_diagnostic",
    "logo_grid",
    "broadcast_levels_qc",
    "detect_slate",
    "trim_slate",
)
COMPARE_MODE_OPTIONS: tuple[str, ...] = ("side_by_side", "split_wipe", "stacked")
LOUDNORM_OPTIONS: tuple[str, ...] = ("off", "-14", "-16", "-23")
CHECKPOINT_ACTION_OPTIONS: tuple[str, ...] = ("list", "delete_one", "delete_completed", "delete_all")


# ---------------------------------------------------------------------------
# Device Detection, Zipapp / Frozen Asset Loading, Schema & Live Preview
# ---------------------------------------------------------------------------


def _detect_lan_ips() -> list[str]:
    """Best-effort discovery of non-loopback LAN IPv4 addresses (pure stdlib)."""
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.2)
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def _build_quick_dirs(os_family: str) -> list[dict[str, str]]:
    """Return real existing OS-native shortcut directories for the File Browser."""
    home = Path.home()
    candidates: list[tuple[str, Path]] = []
    if os_family == "android":
        env_dl = os.environ.get("MV_RESTORE_ANDROID_DOWNLOADS_DIR", "").strip()
        env_stage = os.environ.get("MV_RESTORE_ANDROID_STAGING_DIR", "").strip()
        if env_dl:
            candidates.append(("App Downloads", Path(env_dl)))
        if env_stage:
            candidates.append(("Staged Uploads", Path(env_stage)))
        candidates.extend(
            [
                ("Android Downloads", home / "storage" / "downloads"),
                ("Shared Downloads", Path("/storage/emulated/0/Download")),
                ("DCIM / Movies", home / "storage" / "movies"),
                ("Home", home),
            ]
        )
    elif os_family == "macos":
        candidates.extend(
            [
                ("Movies", home / "Movies"),
                ("Downloads", home / "Downloads"),
                ("Desktop", home / "Desktop"),
                ("Home", home),
            ]
        )
    elif os_family == "windows":
        candidates.extend(
            [
                ("Videos", home / "Videos"),
                ("Downloads", home / "Downloads"),
                ("Desktop", home / "Desktop"),
                ("Home", home),
            ]
        )
    else:
        candidates.extend(
            [
                ("Videos", home / "Videos"),
                ("Downloads", home / "Downloads"),
                ("Desktop", home / "Desktop"),
                ("Home", home),
            ]
        )
    candidates.append(("Workspace", Path.cwd()))

    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for label, path in candidates:
        try:
            if path.is_dir():
                resolved = str(path.resolve())
                if resolved not in seen:
                    seen.add(resolved)
                    out.append({"label": label, "path": resolved})
        except OSError:
            continue
    return out


def detect_host_device(host: str = "127.0.0.1", port: int = 7860) -> dict[str, Any]:
    """Detect host OS, architecture, Android APK/Termux/WSL, packaging mode, and LAN URLs."""
    sys_name = platform.system().lower()
    arch = platform.machine() or "unknown"
    is_android_apk = os.environ.get("MV_RESTORE_ANDROID_APK") == "1"
    is_termux = bool(os.environ.get("TERMUX_VERSION") or "com.termux" in os.environ.get("PREFIX", ""))
    is_android = bool(
        is_android_apk
        or is_termux
        or os.environ.get("ANDROID_ROOT")
        or os.environ.get("ANDROID_DATA")
        or Path("/system/build.prop").is_file()
    )
    is_wsl = bool(os.environ.get("WSL_DISTRO_NAME"))
    if not is_wsl and sys_name == "linux":
        try:
            if "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower():
                is_wsl = True
        except OSError:
            pass

    if is_android:
        os_family = "android"
        if is_android_apk:
            os_label = f"Android App ({arch})"
        else:
            os_label = f"Android ({'Termux ' if is_termux else ''}{arch})"
    elif sys_name == "windows":
        os_family = "windows"
        os_label = f"Windows {platform.release()} ({arch})"
    elif sys_name == "darwin":
        os_family = "macos"
        chip = "Apple Silicon" if arch.lower() in ("arm64", "aarch64") else arch
        os_label = f"macOS ({chip})"
    else:
        os_family = "linux"
        os_label = f"{'WSL Linux' if is_wsl else 'Linux'} ({arch})"

    is_frozen = bool(getattr(sys, "frozen", False))
    loader = globals().get("__loader__")
    is_zipapp = isinstance(loader, zipimport.zipimporter) or (
        hasattr(loader, "archive") and str(getattr(loader, "archive", "")).endswith((".pyz", ".zip"))
    )
    if is_android_apk:
        packaging_mode = "android_apk"
    elif is_frozen:
        packaging_mode = "native_executable"
    elif is_zipapp:
        packaging_mode = "universal_pyz"
    else:
        packaging_mode = "source_script"

    if os_family == "android":
        env_dl = os.environ.get("MV_RESTORE_ANDROID_DOWNLOADS_DIR", "").strip()
        if env_dl:
            default_local_dir = str(Path(env_dl) / "MV_Restore_Deck")
        else:
            termux_dl = Path.home() / "storage" / "downloads"
            default_local_dir = str((termux_dl if termux_dl.is_dir() else Path.home()) / "MV_Restore_Deck")
    else:
        default_local_dir = "./colab_api_output"

    lan_enabled = host in ("0.0.0.0", "::", "")
    lan_urls = [f"http://{ip}:{port}/" for ip in _detect_lan_ips()] if lan_enabled else []

    return {
        "os_family": os_family,
        "os_label": os_label,
        "arch": arch,
        "is_android": is_android,
        "is_android_apk": is_android_apk,
        "is_termux": is_termux,
        "is_wsl": is_wsl,
        "is_frozen": is_frozen,
        "is_zipapp": is_zipapp,
        "packaging_mode": packaging_mode,
        "default_local_dir": default_local_dir,
        "quick_dirs": _build_quick_dirs(os_family),
        "cli_python": "python" if os_family == "windows" else "python3",
        "lan_enabled": lan_enabled,
        "lan_urls": lan_urls,
        "recommended_storage": "drive" if is_android else "drive",
    }


def _find_zipapp_archive() -> str | None:
    loader = globals().get("__loader__")
    if isinstance(loader, zipimport.zipimporter):
        return loader.archive
    if hasattr(loader, "archive") and isinstance(getattr(loader, "archive"), str):
        return str(getattr(loader, "archive"))
    return None


def resolve_web_assets_dir(explicit: str | Path | None = None) -> Path:
    """Locate the ``web_gui/`` static asset directory (checkout, CWD, or PyInstaller ``_MEIPASS``)."""
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(Path(explicit).expanduser())
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "web_gui")
    here = Path(__file__).resolve()
    candidates.extend([here.parent.parent / "web_gui", Path.cwd() / "web_gui"])
    for cand in candidates:
        try:
            if (cand / "index.html").is_file():
                return cand
        except OSError:
            continue
    return candidates[0]


def load_web_asset(
    rel_path: str,
    *,
    assets_dir: Path | None = None,
    zip_archive: str | None = None,
) -> tuple[bytes, str]:
    """Read a static ``web_gui/`` asset safely from disk, PyInstaller bundle, or ``.pyz`` zipapp.

    Raises ``PermissionError`` on path traversal attempts and ``FileNotFoundError`` if absent.
    """
    raw_clean = rel_path.lstrip("/") or "index.html"
    if not raw_clean or raw_clean.endswith("/"):
        raw_clean = f"{raw_clean}index.html"
    if "\x00" in raw_clean or "\\" in raw_clean:
        raise PermissionError(f"Forbidden path: /{raw_clean}")
    parts = [p for p in raw_clean.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise PermissionError(f"Forbidden path: /{raw_clean}")
    normalized = "/".join(parts)

    suffix = Path(normalized).suffix.lower()
    if suffix == ".webmanifest":
        ctype = "application/manifest+json; charset=utf-8"
    elif suffix == ".svg":
        ctype = "image/svg+xml"
    else:
        mime, _ = mimetypes.guess_type(normalized)
        ctype = mime or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype = f"{ctype}; charset=utf-8"

    if assets_dir is not None and assets_dir.is_dir():
        root_res = assets_dir.resolve()
        candidate = (root_res / normalized).resolve()
        try:
            candidate.relative_to(root_res)
        except ValueError as exc:
            raise PermissionError(f"Forbidden path: /{normalized}") from exc
        if candidate.is_file():
            return candidate.read_bytes(), ctype

    archive = zip_archive or _find_zipapp_archive()
    if archive and Path(archive).is_file():
        zkey = f"web_gui/{normalized}"
        with zipfile.ZipFile(archive, "r") as zf:
            try:
                return zf.read(zkey), ctype
            except KeyError as exc:
                raise FileNotFoundError(f"Not found in archive: /{normalized}") from exc

    raise FileNotFoundError(f"Not found: /{normalized}")


def build_schema_payload(*, host: str = "127.0.0.1", port: int = 7860) -> dict[str, Any]:
    """Return all authoritative options, presets, device info, and defaults for the Web GUI."""
    from pipeline import __version__  # noqa: PLC0415

    presets_out: dict[str, dict[str, Any]] = {}
    for name, p in QUALITY_PRESETS.items():
        presets_out[name] = {
            "name": p.name,
            "description": p.description,
            "target_res": p.target_res,
            "upscaler_engine": p.upscaler_engine,
            "vsr_mode": p.vsr_mode,
            "temporal_compression": p.temporal_compression,
            "seedvr2_model": p.seedvr2_model,
            "seedvr2_color_correction": p.seedvr2_color_correction,
            "interp_engine": p.interp_engine,
            "interp_multi": p.interp_multi,
            "export_format": p.export_format,
            "audio_mode": p.audio_mode,
            "film_grain": p.film_grain,
            "chunk_seconds": p.chunk_seconds,
            "recommended_gpus": list(p.recommended_gpus),
        }

    mv_presets_out: dict[str, dict[str, Any]] = {}
    for name, mp in MV_CLEANUP_PRESETS.items():
        mv_presets_out[name] = {
            "vhs_bottom_crop_px": mp.vhs_bottom_crop_px,
            "side_overscan_crop_px": mp.side_overscan_crop_px,
            "chroma_shift_x": mp.chroma_shift_x,
            "chroma_shift_y": mp.chroma_shift_y,
            "fix_rainbow": mp.fix_rainbow,
            "deband": mp.deband,
            "deblock": mp.deblock,
            "denoise_strength": mp.denoise_strength,
            "fix_broadcast_levels": mp.fix_broadcast_levels,
            "fix_color_601_to_709": mp.fix_color_601_to_709,
        }

    return {
        "version": __version__,
        "platform": os.name,
        "device": detect_host_device(host=host, port=port),
        "options": {
            "quality_presets": list(QUALITY_PRESET_OPTIONS),
            "target_res": list(TARGET_RES_OPTIONS),
            "upscaler_engines": list(UPSCALER_ENGINE_OPTIONS),
            "vsr_modes": list(VSR_MODE_OPTIONS),
            "temporal_compressions": list(TEMPORAL_COMPRESSION_OPTIONS),
            "seedvr2_fp16_models": list(SEEDVR2_FP16_MODELS),
            "seedvr2_fp8_gguf_models": list(SEEDVR2_FP8_AND_GGUF_MODELS),
            "seedvr2_allowed_models": list(SEEDVR2_ALLOWED_MODELS),
            "seedvr2_color_corrections": list(SEEDVR2_COLOR_CORRECTION_OPTIONS),
            "interp_engines": list(INTERP_ENGINE_OPTIONS),
            "interp_multis": list(INTERP_MULTI_OPTIONS),
            "export_formats": list(EXPORT_FORMAT_OPTIONS),
            "audio_modes": list(AUDIO_MODE_OPTIONS),
            "film_grains": list(FILM_GRAIN_OPTIONS),
            "loudnorm_targets": list(LOUDNORM_OPTIONS),
            "gpu_profiles": list(GPU_PROFILE_OPTIONS),
            "colab_accelerators": list(COLAB_GPU_ACCELERATORS),
            "default_gpu_ladder": list(DEFAULT_GPU_FALLBACK_ORDER),
            "budget_gpu_ladder": list(BUDGET_GPU_FALLBACK_ORDER),
            "storage_modes": list(STORAGE_MODE_OPTIONS),
            "auth_modes": list(AUTH_MODE_OPTIONS),
            "remote_tools": list(REMOTE_TOOL_OPTIONS),
            "dvd_backends": list(DVD_BACKENDS),
            "dvd_actions": list(DVD_ACTION_OPTIONS),
            "source_actions": list(SOURCE_ACTION_OPTIONS),
            "mv_actions": list(MV_ACTION_OPTIONS),
            "mv_presets": list(MV_CLEANUP_PRESET_OPTIONS),
            "broadcast_levels": list(BROADCAST_LEVEL_MODES),
            "deblock_options": list(DEBLOCK_OPTIONS),
            "denoise_options": list(DENOISE_STRENGTH_OPTIONS),
            "compare_modes": list(COMPARE_MODE_OPTIONS),
            "checkpoint_actions": list(CHECKPOINT_ACTION_OPTIONS),
        },
        "presets": presets_out,
        "mv_presets": mv_presets_out,
        "gpu_reference": {
            name: {
                "gpu_name": hw.gpu_name,
                "vram_gb": hw.vram_gb,
                "ram_gb": hw.ram_gb,
                "sm_tag": hw.sm_tag,
                "cpu_count": hw.cpu_count,
            }
            for name, hw in SIMULATED_GPU_HARDWARE.items()
        },
    }


def _quote_cli(val: str) -> str:
    return shlex.quote(str(val))


def build_cli_command_from_payload(data: dict[str, Any]) -> str:
    """Build the exact runnable ``python -m pipeline.colab_api run ...`` command for a form payload."""
    parts = ["python", "-m", "pipeline.colab_api", "run"]
    storage = str(data.get("storage_mode") or "drive")
    parts += ["--storage", storage]
    inp = str(data.get("input_video") or "1").strip() or "1"
    parts += ["--input", inp]

    if storage == "drive":
        wd = str(data.get("work_dir") or "MyDrive/upscale").strip()
        if wd and wd != "MyDrive/upscale":
            parts += ["--work-dir", wd]
        dl = str(data.get("download_dir") or "").strip()
        if dl:
            parts += ["--download-dir", dl]
    else:
        ld = str(data.get("local_dir") or "./colab_api_output").strip()
        if ld:
            parts += ["--local-dir", ld]

    gpu = str(data.get("gpu_ladder") or "auto").strip()
    if gpu and gpu != "auto":
        parts += ["--gpu", gpu]
    wait_m = _float_or(data.get("wait_minutes"), 20.0)
    if wait_m != 20.0:
        parts += ["--wait-minutes", f"{wait_m:g}"]
    runtime_name = str(data.get("runtime_name") or "").strip()
    if runtime_name:
        parts += ["--runtime", runtime_name]
    if data.get("no_reuse"):
        parts.append("--no-reuse")
    if data.get("standard_mem"):
        parts.append("--standard-mem")
    if data.get("keep_runtime"):
        parts.append("--keep-runtime")

    preset = str(data.get("quality_preset") or "custom")
    if preset != "custom":
        parts += ["--preset", preset]
    else:
        parts += ["--target-res", str(data.get("target_res") or "auto_4K")]
        up = str(data.get("upscaler_engine") or "flashvsr_plus")
        parts += ["--upscaler", up]
        if up == "flashvsr_plus":
            parts += ["--vsr-mode", str(data.get("vsr_mode") or "turbo")]
            parts += ["--temporal-compression", str(_int_or(data.get("temporal_compression"), 4))]
        else:
            parts += ["--seedvr2-model", str(data.get("seedvr2_model") or SEEDVR2_ALLOWED_MODELS[3])]
            parts += ["--seedvr2-color-correction", str(data.get("seedvr2_color_correction") or "lab")]
        imulti = _int_or(data.get("interp_multi"), 1)
        parts += ["--interp-multi", str(imulti)]
        if imulti > 1:
            parts += ["--interp-engine", str(data.get("interp_engine") or "gimm_vfi")]
        parts += ["--export-format", str(data.get("export_format") or "h265_10bit")]
        parts += ["--audio-mode", str(data.get("audio_mode") or "copy_original")]
        parts += ["--chunk-seconds", str(_int_or(data.get("chunk_seconds"), 30))]

    fg = str(data.get("film_grain") or "none")
    if fg != "none":
        parts += ["--film-grain", fg]
    lufs = str(data.get("normalize_lufs") or "off")
    if lufs and lufs != "off":
        parts += ["--normalize-lufs", lufs]
    if data.get("use_deinterlace"):
        parts.append("--use-deinterlace")
    ts = _int_or(data.get("test_seconds"), 0)
    if ts > 0:
        parts += ["--test-seconds", str(ts)]
        tstart = str(data.get("test_start_time") or "0").strip()
        if tstart and tstart != "0":
            parts += ["--test-start-time", tstart]
    gp = str(data.get("gpu_profile") or "auto")
    if gp != "auto":
        parts += ["--gpu-profile", gp]

    return " ".join(_quote_cli(p) for p in parts)


def compute_live_plan_preview(data: dict[str, Any]) -> dict[str, Any]:
    """Validate config & compute live resolution canvas, GPU tuning, and guardrails."""
    cfg_raw = PipelineConfig(
        work_dir="/content/api_work",
        input_video=str(data.get("input_video") or "1") or "1",
        quality_preset=str(data.get("quality_preset") or "custom"),
        target_res=str(data.get("target_res") or "auto_4K"),
        upscaler_engine=str(data.get("upscaler_engine") or "flashvsr_plus"),
        vsr_mode=str(data.get("vsr_mode") or "turbo"),
        temporal_compression=_int_or(data.get("temporal_compression"), 4),
        seedvr2_model=str(
            data.get("seedvr2_model") or "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors"
        ),
        seedvr2_color_correction=str(data.get("seedvr2_color_correction") or "lab"),
        interp_engine=str(data.get("interp_engine") or "gimm_vfi"),
        interp_multi=_int_or(data.get("interp_multi"), 2),
        export_format=str(data.get("export_format") or "h265_10bit"),
        audio_mode=str(data.get("audio_mode") or "copy_original"),
        film_grain=str(data.get("film_grain") or "none"),
        use_deinterlace=bool(data.get("use_deinterlace", False)),
        chunk_seconds=_int_or(data.get("chunk_seconds"), 30),
        test_seconds=_int_or(data.get("test_seconds"), 0),
        test_start_time=str(data.get("test_start_time") or "0"),
        gpu_profile=str(data.get("gpu_profile") or "auto"),
        auto_disconnect=not bool(data.get("keep_runtime", False)),
    )
    cfg = cfg_raw.with_preset_applied()

    # Optional user-supplied preview source aspect (default 4:3 DVD 640x480 or 16:9 1920x1080)
    src_w = _int_or(data.get("preview_src_w"), 640)
    src_h = _int_or(data.get("preview_src_h"), 480)
    profile = compute_resolution_profile(cfg.target_res, source_width=src_w, source_height=src_h)

    preview_gpu = str(data.get("preview_gpu") or "").strip()
    if preview_gpu not in SIMULATED_GPU_HARDWARE:
        # Infer preview GPU from gpu_profile or first entry of gpu_ladder
        if cfg.gpu_profile in SIMULATED_GPU_HARDWARE:
            preview_gpu = cfg.gpu_profile
        else:
            ladder = parse_gpu_ladder(str(data.get("gpu_ladder") or "auto"))
            first = ladder[0] if ladder else "L4"
            map_acc = {"G4": "G4", "H100": "H100", "A100": "A100_80GB", "L4": "L4", "T4": "T4"}
            preview_gpu = map_acc.get(first, "L4")

    hw = SIMULATED_GPU_HARDWARE[preview_gpu]
    plan = resolve_gpu_plan(cfg, hw, resolution_profile=profile)

    sample_input = str(data.get("input_video") or "video.mkv").split(",")[0].strip() or "video.mkv"
    if sample_input.isdigit() or sample_input in ("batch_all", "auto_latest_prepped", "auto_latest_cleaned"):
        sample_input = "sample_video.mkv"
    run_id = cfg.compute_run_id(sample_input, profile)
    out_filename = cfg.final_output_filename(run_id)

    return {
        "valid": True,
        "resolved_config": {
            "quality_preset": cfg.quality_preset,
            "target_res": cfg.target_res,
            "upscaler_engine": cfg.upscaler_engine,
            "vsr_mode": cfg.vsr_mode,
            "temporal_compression": cfg.temporal_compression,
            "seedvr2_model": cfg.seedvr2_model,
            "seedvr2_color_correction": cfg.seedvr2_color_correction,
            "interp_engine": cfg.interp_engine,
            "interp_multi": cfg.interp_multi,
            "export_format": cfg.export_format,
            "audio_mode": cfg.audio_mode,
            "film_grain": cfg.film_grain,
            "chunk_seconds": cfg.chunk_seconds,
            "test_seconds": cfg.test_seconds,
            "test_start_time": cfg.test_start_time,
            "use_deinterlace": cfg.use_deinterlace,
            "gpu_profile": cfg.gpu_profile,
        },
        "resolution": {
            "name": profile.name,
            "flash_w": profile.flash_w,
            "flash_h": profile.flash_h,
            "final_w": profile.final_w,
            "final_h": profile.final_h,
            "aspect_label": profile.aspect_label,
            "is_4k_tier": profile.is_4k_tier,
            "safe_tag": profile.safe_tag,
        },
        "gpu_preview": {
            "selected_gpu": preview_gpu,
            "gpu_name": hw.gpu_name,
            "vram_gb": hw.vram_gb,
            "ram_gb": hw.ram_gb,
            "profile_name": plan.profile_name,
            "architecture": plan.architecture,
            "recommended_seedvr2_precision": plan.recommended_seedvr2_precision,
            "flashvsr": {
                "attn_kernel": plan.flashvsr.attn_kernel,
                "decode_every": plan.flashvsr.decode_every,
                "cache_offload_mode": plan.flashvsr.cache_offload_mode,
                "offload_original_cache": plan.flashvsr.offload_original_cache,
                "serial_tiny_decoder": plan.flashvsr.serial_tiny_decoder,
                "ram_oom_risk": plan.flashvsr.ram_oom_risk,
            },
            "seedvr2": {
                "batch_size": plan.seedvr2.batch_size,
                "chunk_size": plan.seedvr2.chunk_size,
                "blocks_to_swap": plan.seedvr2.blocks_to_swap,
                "swap_io_components": plan.seedvr2.swap_io_components,
                "vae_decode_tiled": plan.seedvr2.vae_decode_tiled,
                "vae_tile_size": plan.seedvr2.vae_tile_size,
            },
            "gimm_vfi": {
                "ds_factor": plan.gimm_vfi.ds_factor,
                "cupy_package": plan.gimm_vfi.cupy_package,
            },
            "rife": {
                "use_uhd": plan.rife.use_uhd,
                "use_fp16": plan.rife.use_fp16,
            },
            "warnings": list(plan.warnings),
            "blocking_errors": list(plan.blocking_errors),
        },
        "run_id_preview": run_id,
        "output_filename_preview": out_filename,
        "cli_command": build_cli_command_from_payload(data),
    }


# ---------------------------------------------------------------------------
# Stateful Studio Runtime Controller (Thread-Safe Background Jobs + Auth)
# ---------------------------------------------------------------------------


@dataclass
class ManagedJob:
    """In-memory tracked job streamed live to the browser UI."""

    job_id: str
    kind: str  # "pipeline" | "tool" | "acquire" | "attach"
    title: str
    state: str = "starting"  # starting | acquiring_gpu | running | succeeded | failed | cancelled
    created_at_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    runtime_name: str = ""
    accelerator: str = ""
    remote_job_id: str = ""
    storage_mode: str = "drive"
    completed_chunks: int = 0
    outputs: list[str] = field(default_factory=list)
    outputs_verified: bool = False
    disconnected: bool = False
    error: str = ""
    _logs: list[str] = field(default_factory=list)
    _log_len: int = 0

    def append_log(self, text: str) -> None:
        if not text:
            return
        safe = mask_secrets(text)
        self._logs.append(safe)
        self._log_len += len(safe)
        self.updated_at_utc = datetime.now(timezone.utc).isoformat()

    def full_log(self) -> str:
        return "".join(self._logs)

    def to_dict(self, *, since: int = 0) -> dict[str, Any]:
        full = self.full_log()
        clamped = max(0, min(since, len(full)))
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "title": self.title,
            "state": self.state,
            "created_at_utc": self.created_at_utc,
            "updated_at_utc": self.updated_at_utc,
            "runtime_name": self.runtime_name,
            "accelerator": self.accelerator,
            "remote_job_id": self.remote_job_id,
            "storage_mode": self.storage_mode,
            "completed_chunks": self.completed_chunks,
            "outputs": list(self.outputs),
            "outputs_verified": self.outputs_verified,
            "disconnected": self.disconnected,
            "error": self.error,
            "log_chunk": full[clamped:],
            "log_offset": len(full),
        }


class _JobLogWriter(io.TextIOBase):
    """Redirect ``print()`` from background pipeline/Colab API calls straight into a ``ManagedJob``."""

    def __init__(self, job: ManagedJob, lock: threading.Lock) -> None:
        self._job = job
        self._lock = lock

    def write(self, s: str) -> int:
        if s:
            with self._lock:
                self._job.append_log(s)
        return len(s)

    def flush(self) -> None:
        return


class StudioBackend:
    """Thread-safe controller backing the Web GUI REST endpoints."""

    def __init__(
        self,
        *,
        config_dir: Path | None = None,
        staging_dir: Path | None = None,
        api_factory: Callable[[OAuthCredentials], ColabApiClient] = ColabApiClient,
        drive_factory: Callable[[ColabApiClient], DriveRestClient] | None = None,
    ) -> None:
        self.config_dir = config_dir or default_config_dir()
        self.staging_dir = staging_dir or (self.config_dir / "uploads")
        self.api_factory = api_factory
        self.drive_factory = drive_factory
        self._lock = threading.Lock()
        self._jobs: dict[str, ManagedJob] = {}
        self._quota_project_override = ""
        self._auth_mode = "auto"
        self._pkce_state: dict[str, Any] = {"status": "idle", "error": "", "email": "", "quota_project": ""}

    @property
    def token_path(self) -> Path:
        return self.config_dir / "token.json"

    def _load_creds(self, *, auto_refresh: bool = True) -> OAuthCredentials:
        return load_credentials(
            auth_mode=self._auth_mode,
            token_path=self.token_path,
            quota_project=self._quota_project_override,
            auto_refresh=auto_refresh,
        )

    def _make_api(self) -> ColabApiClient:
        return self.api_factory(self._load_creds(auto_refresh=True))

    def _make_drive(self, api: ColabApiClient) -> DriveRestClient:
        if self.drive_factory is not None:
            return self.drive_factory(api)
        return DriveRestClient(api.ensure_access_token, quota_project=api.creds.quota_project)

    # --- Auth ---

    def get_auth_status(self) -> dict[str, Any]:
        try:
            creds = self._load_creds(auto_refresh=False)
            return {
                "authenticated": True,
                "source": creds.source,
                "email": creds.email,
                "quota_project": creds.quota_project,
                "has_colab_scope": creds.has_scope(COLAB_SCOPE),
                "has_drive_scope": creds.has_scope(DRIVE_SCOPE),
                "token_path": str(creds.token_path or ""),
                "pkce": dict(self._pkce_state),
                "setup_guide": format_setup_guide(),
            }
        except Exception as exc:
            return {
                "authenticated": False,
                "source": "",
                "email": "",
                "quota_project": self._quota_project_override or os.environ.get("COLAB_QUOTA_PROJECT", ""),
                "has_colab_scope": False,
                "has_drive_scope": False,
                "token_path": str(self.token_path),
                "message": mask_secrets(str(exc)),
                "pkce": dict(self._pkce_state),
                "setup_guide": format_setup_guide(),
            }

    def start_pkce_login(self, payload: dict[str, Any]) -> dict[str, Any]:
        cid = str(payload.get("client_id") or "").strip()
        csec = str(payload.get("client_secret") or "").strip()
        qproj = str(payload.get("quota_project") or "").strip()
        raw_json = str(payload.get("client_secrets_json") or "").strip()
        secrets_path = str(payload.get("client_secrets_path") or "").strip()
        include_drive = bool(payload.get("include_drive_scope", True))

        if raw_json:
            parsed = json.loads(raw_json)
            block = parsed.get("installed") or parsed.get("web") or parsed
            cid = str(block.get("client_id") or cid).strip()
            csec = str(block.get("client_secret") or csec).strip()
            if not qproj and block.get("project_id"):
                qproj = str(block["project_id"]).strip()
        elif secrets_path:
            cid, csec, file_proj = parse_client_secrets_file(secrets_path)
            if not qproj and file_proj:
                qproj = file_proj

        if not cid:
            raise ValueError("Provide client_secret.json (paste/upload/path) or a Desktop OAuth Client ID.")

        scopes = DEFAULT_OAUTH_SCOPES if include_drive else (COLAB_SCOPE, EMAIL_SCOPE)
        with self._lock:
            self._pkce_state = {"status": "waiting_for_browser", "error": "", "email": "", "quota_project": qproj}

        def _worker() -> None:
            try:
                creds = run_oauth_pkce_login(
                    client_id=cid,
                    client_secret=csec,
                    quota_project=qproj,
                    scopes=scopes,
                    token_path=self.token_path,
                    open_browser=True,
                    manual_code_mode=False,
                )
                with self._lock:
                    self._auth_mode = "oauth2"
                    if creds.quota_project:
                        self._quota_project_override = creds.quota_project
                    self._pkce_state = {
                        "status": "succeeded",
                        "error": "",
                        "email": creds.email,
                        "quota_project": creds.quota_project,
                    }
            except Exception as exc:
                with self._lock:
                    self._pkce_state = {
                        "status": "failed",
                        "error": mask_secrets(str(exc)),
                        "email": "",
                        "quota_project": qproj,
                    }

        threading.Thread(target=_worker, daemon=True).start()
        return {"started": True, "pkce": dict(self._pkce_state)}

    def update_quota_project(self, quota_project: str) -> dict[str, Any]:
        qp = quota_project.strip()
        self._quota_project_override = qp
        if self.token_path.is_file():
            try:
                data = json.loads(self.token_path.read_text(encoding="utf-8"))
                data["quota_project_id"] = qp
                self.token_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            except OSError:
                pass
        return self.get_auth_status()

    def verify_adc(self, quota_project: str = "") -> dict[str, Any]:
        if quota_project.strip():
            self._quota_project_override = quota_project.strip()
        creds = load_credentials(
            auth_mode="adc",
            quota_project=self._quota_project_override,
            auto_refresh=True,
        )
        self._auth_mode = "adc"
        return {
            "ok": True,
            "source": creds.source,
            "quota_project": creds.quota_project,
            "email": creds.email,
        }

    def logout(self) -> dict[str, Any]:
        self.token_path.unlink(missing_ok=True)
        self._auth_mode = "auto"
        with self._lock:
            self._pkce_state = {"status": "idle", "error": "", "email": "", "quota_project": ""}
        return self.get_auth_status()

    # --- Colab API Runtimes & Specs ---

    def get_specs(self) -> dict[str, Any]:
        api = self._make_api()
        sub = api.get_subscription()
        specs = api.list_runtime_specs()
        tier = sub.get("subscriptionTier") or sub.get("tier") or sub.get("subscriptionState") or "UNKNOWN"
        return {
            "tier": tier,
            "subscription": sub,
            "specs": [
                {
                    "variant": s.key.variant,
                    "accelerator": s.key.accelerator,
                    "shape": s.key.shape,
                    "label": s.key.label,
                    "eligible": s.eligible,
                }
                for s in specs
            ],
        }

    def get_runtimes(self) -> dict[str, Any]:
        api = self._make_api()
        runtimes = api.list_runtimes()
        return {
            "runtimes": [
                {
                    "name": rt.name,
                    "runtime_id": rt.runtime_id,
                    "variant": rt.runtime_spec.variant,
                    "accelerator": rt.runtime_spec.accelerator,
                    "shape": rt.runtime_spec.shape,
                    "label": rt.runtime_spec.label,
                    "ttl_minutes": max(0, int(rt.connection_info.seconds_until_expiry() // 60)),
                    "browser_url": rt.browser_url(),
                }
                for rt in runtimes
            ]
        }

    def stop_runtimes(self, *, runtime_name: str = "", stop_all: bool = False) -> dict[str, Any]:
        api = self._make_api()
        stopped: list[str] = []
        if stop_all:
            for rt in api.list_runtimes():
                api.delete_runtime(rt.name)
                stopped.append(rt.name)
        elif runtime_name.strip():
            api.delete_runtime(runtime_name.strip())
            stopped.append(runtime_name.strip())
        else:
            raise ValueError("Specify runtime_name or stop_all=true.")
        return {"stopped": stopped}

    # --- File Browsing (Drive & Local) ---

    def list_drive_files(self, work_dir: str = "MyDrive/upscale") -> dict[str, Any]:
        api = self._make_api()
        drive = self._make_drive(api)
        media = drive.list_media_files(work_dir)
        files = []
        for idx, item in enumerate(media, start=1):
            name = str(item.get("name") or "")
            sz = int(item.get("size") or 0)
            files.append(
                {
                    "index": idx,
                    "id": str(item.get("id") or ""),
                    "name": name,
                    "size_bytes": sz,
                    "size_human": format_bytes(sz),
                    "modified_time": str(item.get("modifiedTime") or ""),
                    "is_prepped": Path(name).stem.lower().endswith("_prepped"),
                }
            )
        return {"work_dir": work_dir, "files": files}

    def list_local_files(self, directory: str = "") -> dict[str, Any]:
        base = Path(directory).expanduser() if directory.strip() else Path.cwd()
        if not base.exists():
            base.mkdir(parents=True, exist_ok=True)
        resolved = base.resolve()
        videos: list[dict[str, Any]] = []
        audios: list[dict[str, Any]] = []
        subdirs: list[dict[str, str]] = []
        if resolved.is_dir():
            for idx, p in enumerate(list_media_files(resolved), start=1):
                sz = p.stat().st_size
                videos.append(
                    {
                        "index": idx,
                        "name": p.name,
                        "path": str(p),
                        "size_bytes": sz,
                        "size_human": format_bytes(sz),
                        "is_prepped": p.stem.lower().endswith("_prepped"),
                    }
                )
            for entry in sorted(resolved.iterdir(), key=lambda x: x.name.lower()):
                if entry.name.startswith("."):
                    continue
                if entry.is_dir():
                    subdirs.append({"name": entry.name, "path": str(entry)})
                elif entry.is_file() and entry.suffix.lower() in AUDIO_EXTENSIONS:
                    sz = entry.stat().st_size
                    audios.append(
                        {
                            "name": entry.name,
                            "path": str(entry),
                            "size_bytes": sz,
                            "size_human": format_bytes(sz),
                        }
                    )
        dev = detect_host_device()
        return {
            "dir": str(resolved),
            "parent": str(resolved.parent) if resolved.parent != resolved else "",
            "quick_dirs": dev["quick_dirs"],
            "videos": videos,
            "audios": audios,
            "subdirs": subdirs[:80],
        }

    def list_or_clean_local_checkpoints(
        self,
        work_dir: str,
        *,
        action: str = "list",
        target_run_id: str = "",
        confirm_delete: bool = False,
    ) -> dict[str, Any]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            entries = list_or_clean_checkpoints(
                work_dir,
                action=action,
                target_run_id=target_run_id,
                confirm_delete=confirm_delete,
            )
        serializable = [
            {
                "index": e["index"],
                "run_id": e["run_id"],
                "done_chunks": e["done_chunks"],
                "expected_chunks": e["expected_chunks"],
                "size_bytes": e["size_bytes"],
                "size_human": format_bytes(e["size_bytes"]),
                "has_final_output": e["has_final_output"],
                "final_outputs": e["final_outputs"],
                "engine": e["engine"],
                "target_res": e["target_res"],
            }
            for e in entries
        ]
        return {"entries": serializable, "log": buf.getvalue()}

    # --- Managed Background Jobs (Acquire, Run Pipeline, Run Tool, Attach) ---

    def _register_job(self, kind: str, title: str, *, storage_mode: str = "drive") -> ManagedJob:
        jid = f"gui_{datetime.now(timezone.utc).strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}"
        job = ManagedJob(job_id=jid, kind=kind, title=title, storage_mode=storage_mode)
        with self._lock:
            self._jobs[jid] = job
        return job

    def list_jobs(self) -> dict[str, Any]:
        with self._lock:
            active = [j.to_dict(since=j._log_len) for j in reversed(list(self._jobs.values()))]
        saved: list[dict[str, Any]] = []
        jdir = self.config_dir / "jobs"
        if jdir.is_dir():
            for p in sorted(jdir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:25]:
                try:
                    saved.append(json.loads(p.read_text(encoding="utf-8")))
                except Exception:
                    pass
        return {"jobs": active, "saved_records": saved}

    def get_job(self, job_id: str, *, since: int = 0) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(f"Job not found: {job_id}")
            return job.to_dict(since=since)

    def start_acquire_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        gpu_spec = str(payload.get("gpu_ladder") or "auto")
        ladder = parse_gpu_ladder(gpu_spec)
        wait_min = max(0.5, float(payload.get("wait_minutes", 15.0)))
        policy = GpuAcquisitionPolicy(
            gpu_ladder=ladder,
            high_mem=not bool(payload.get("standard_mem", False)),
            wait_timeout_sec=wait_min * 60.0,
            reuse_existing=not bool(payload.get("no_reuse", False)),
            runtime_version=str(payload.get("runtime_version") or ""),
        )
        job = self._register_job("acquire", f"Acquire GPU ({', '.join(ladder)})")
        job.state = "acquiring_gpu"

        def _worker() -> None:
            writer = _JobLogWriter(job, self._lock)
            try:
                api = self._make_api()
                with redirect_stdout(writer):
                    rt = api.acquire_runtime(policy, on_event=print)
                    print(f"\n[OK] Runtime Ready: {rt.name} ({rt.runtime_spec.label})")
                    print(f"     Browser URL  : {rt.browser_url()}")
                with self._lock:
                    job.runtime_name = rt.name
                    job.accelerator = rt.runtime_spec.accelerator
                    job.state = "succeeded"
            except Exception as exc:
                with self._lock:
                    job.state = "failed"
                    job.error = mask_secrets(str(exc))
                    job.append_log(f"\n[ERROR] {job.error}\n")

        threading.Thread(target=_worker, daemon=True).start()
        return job.to_dict(since=0)

    def start_pipeline_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Validate configuration eagerly before spawning a thread
        preview = compute_live_plan_preview(payload)
        cfg = preview["resolved_config"]
        storage_mode = str(payload.get("storage_mode") or "drive")
        if storage_mode not in STORAGE_MODE_OPTIONS:
            raise ValueError(f"Invalid storage_mode: {storage_mode!r}")

        if payload.get("dry_run"):
            return {"dry_run": True, "preview": preview}

        gpu_ladder = parse_gpu_ladder(str(payload.get("gpu_ladder") or "auto"), preset=cfg["quality_preset"])
        local_files: list[Path] = []
        remote_input_spec = str(payload.get("input_video") or "1").strip()
        if storage_mode == "local":
            parts = [p.strip() for p in remote_input_spec.split(",") if p.strip()]
            if len(parts) == 1 and Path(remote_input_spec).expanduser().is_file():
                parts = [remote_input_spec]
            for part in parts:
                p = Path(part).expanduser()
                if not p.is_file():
                    raise FileNotFoundError(f"Local input file not found: {p}")
                local_files.append(p)
            remote_input_spec = ",".join(p.name for p in local_files)

        title = f"Restore {Path(remote_input_spec.split(',')[0]).name} ({cfg['upscaler_engine']} · {cfg['target_res']})"
        job = self._register_job("pipeline", title, storage_mode=storage_mode)
        job.state = "acquiring_gpu"

        def _worker() -> None:
            writer = _JobLogWriter(job, self._lock)
            try:
                api = self._make_api()
                with redirect_stdout(writer):
                    if payload.get("runtime_name"):
                        rt = api.get_runtime(str(payload["runtime_name"]).strip())
                    else:
                        policy = GpuAcquisitionPolicy(
                            gpu_ladder=gpu_ladder,
                            high_mem=not bool(payload.get("standard_mem", False)),
                            wait_timeout_sec=max(10.0, float(payload.get("wait_minutes", 20.0)) * 60.0),
                            reuse_existing=not bool(payload.get("no_reuse", False)),
                        )
                        rt = api.acquire_runtime(
                            policy,
                            budget_order=(cfg["quality_preset"] == "1080p_balanced"),
                            on_event=print,
                        )
                    with self._lock:
                        job.runtime_name = rt.name
                        job.accelerator = rt.runtime_spec.accelerator
                        job.state = "running"

                    remote_payload = {
                        "kind": "pipeline",
                        "storage_mode": storage_mode,
                        "drive_work_dir": str(payload.get("work_dir") or "MyDrive/upscale"),
                        "quota_project": api.creds.quota_project,
                        "gpu_profile": cfg["gpu_profile"],
                        "pipeline_params": {
                            **cfg,
                            "input_video": remote_input_spec,
                            "quality_preset": "custom",
                            "normalize_lufs": str(payload.get("normalize_lufs") or "off"),
                            "auto_disconnect": False,
                        },
                    }
                    local_dir = Path(str(payload.get("local_dir") or "./colab_api_output")).expanduser() if storage_mode == "local" else None
                    dl_dir = Path(str(payload.get("download_dir") or "")).expanduser() if str(payload.get("download_dir") or "").strip() else None

                    rec, rt_proxy = launch_remote_job(
                        api,
                        rt,
                        remote_payload,
                        storage_mode=storage_mode,
                        local_input_files=local_files,
                        local_dir=local_dir,
                        download_dir=dl_dir,
                        auto_disconnect=not bool(payload.get("keep_runtime", False)),
                        config_dir=self.config_dir,
                    )
                    with self._lock:
                        job.remote_job_id = rec.job_id

                    res = monitor_remote_job(api, rec, proxy=rt_proxy)
                with self._lock:
                    job.state = "succeeded" if res.get("state") == "succeeded" else "failed"
                    job.outputs = list(res.get("downloaded_outputs") or [])
                    if not job.outputs:
                        job.outputs = [
                            str(o.get("filename") or "") for o in ((res.get("status") or {}).get("outputs") or [])
                        ]
                    job.completed_chunks = len((res.get("status") or {}).get("completed_chunks") or [])
                    job.outputs_verified = bool(res.get("outputs_verified"))
                    job.disconnected = bool(res.get("disconnected"))
                    if job.state == "failed":
                        job.error = str((res.get("status") or {}).get("error") or "Remote pipeline failed.")
            except Exception as exc:
                with self._lock:
                    job.state = "failed"
                    job.error = mask_secrets(str(exc))
                    job.append_log(f"\n[ERROR] {job.error}\n")

        threading.Thread(target=_worker, daemon=True).start()
        return job.to_dict(since=0)

    def start_tool_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        tool_name = str(payload.get("tool_name") or "").strip()
        if tool_name not in REMOTE_TOOL_OPTIONS:
            raise ValueError(f"Unsupported tool_name: {tool_name!r}")
        storage_mode = str(payload.get("storage_mode") or "drive")
        gpu_ladder = parse_gpu_ladder(str(payload.get("gpu_ladder") or "NONE"))
        tparams = dict(payload.get("tool_params") or {})
        if tool_name in ("mv", "compare"):
            tparams.setdefault("display_inline", False)

        local_files: list[Path] = []
        if storage_mode == "local":
            for key in ("input_video", "source_path", "before_video", "after_video", "external_audio"):
                raw_v = str(tparams.get(key) or "").strip()
                if raw_v and Path(raw_v).expanduser().is_file():
                    p = Path(raw_v).expanduser()
                    if p not in local_files:
                        local_files.append(p)
                    tparams[key] = p.name

        if payload.get("dry_run"):
            cli_parts = [
                "python", "-m", "pipeline.colab_api", "tool", tool_name,
                "--storage", storage_mode,
                "--gpu", str(payload.get("gpu_ladder") or "NONE"),
                "--params-json", json.dumps(tparams, ensure_ascii=False),
            ]
            return {
                "dry_run": True,
                "tool_name": tool_name,
                "gpu_ladder": list(gpu_ladder),
                "storage_mode": storage_mode,
                "tool_params": tparams,
                "cli_command": " ".join(_quote_cli(p) for p in cli_parts),
            }

        action_lbl = str(tparams.get("action") or tparams.get("mode") or "run")
        job = self._register_job("tool", f"Tool · {tool_name} ({action_lbl})", storage_mode=storage_mode)
        job.state = "acquiring_gpu"

        def _worker() -> None:
            writer = _JobLogWriter(job, self._lock)
            try:
                api = self._make_api()
                with redirect_stdout(writer):
                    if payload.get("runtime_name"):
                        rt = api.get_runtime(str(payload["runtime_name"]).strip())
                    else:
                        policy = GpuAcquisitionPolicy(
                            gpu_ladder=gpu_ladder,
                            high_mem=True,
                            wait_timeout_sec=max(10.0, float(payload.get("wait_minutes", 10.0)) * 60.0),
                            reuse_existing=True,
                        )
                        rt = api.acquire_runtime(policy, on_event=print)
                    with self._lock:
                        job.runtime_name = rt.name
                        job.accelerator = rt.runtime_spec.accelerator
                        job.state = "running"

                    remote_payload = {
                        "kind": "tool",
                        "tool_name": tool_name,
                        "tool_params": tparams,
                        "storage_mode": storage_mode,
                        "drive_work_dir": str(payload.get("work_dir") or "MyDrive/upscale"),
                        "quota_project": api.creds.quota_project,
                    }
                    local_dir = Path(str(payload.get("local_dir") or "./colab_api_output")).expanduser() if storage_mode == "local" else None
                    dl_dir = Path(str(payload.get("download_dir") or "")).expanduser() if str(payload.get("download_dir") or "").strip() else None

                    rec, rt_proxy = launch_remote_job(
                        api,
                        rt,
                        remote_payload,
                        storage_mode=storage_mode,
                        local_input_files=local_files,
                        local_dir=local_dir,
                        download_dir=dl_dir,
                        auto_disconnect=not bool(payload.get("keep_runtime", False)),
                        config_dir=self.config_dir,
                    )
                    with self._lock:
                        job.remote_job_id = rec.job_id

                    res = monitor_remote_job(api, rec, proxy=rt_proxy)
                with self._lock:
                    job.state = "succeeded" if res.get("state") == "succeeded" else "failed"
                    job.outputs = list(res.get("downloaded_outputs") or [])
                    if not job.outputs:
                        job.outputs = [
                            str(o.get("filename") or "") for o in ((res.get("status") or {}).get("outputs") or [])
                        ]
                    job.outputs_verified = bool(res.get("outputs_verified"))
                    job.disconnected = bool(res.get("disconnected"))
                    if job.state == "failed":
                        job.error = str((res.get("status") or {}).get("error") or "Remote tool failed.")
            except Exception as exc:
                with self._lock:
                    job.state = "failed"
                    job.error = mask_secrets(str(exc))
                    job.append_log(f"\n[ERROR] {job.error}\n")

        threading.Thread(target=_worker, daemon=True).start()
        return job.to_dict(since=0)

    def start_attach_job(self, remote_job_id: str = "latest") -> dict[str, Any]:
        rec = load_job_record(remote_job_id, config_dir=self.config_dir)
        job = self._register_job("attach", f"Attach · {rec.job_id} ({rec.spec_summary})", storage_mode=rec.storage_mode)
        job.runtime_name = rec.runtime_name
        job.accelerator = rec.accelerator
        job.remote_job_id = rec.job_id
        job.state = "running"

        def _worker() -> None:
            writer = _JobLogWriter(job, self._lock)
            try:
                api = self._make_api()
                with redirect_stdout(writer):
                    res = monitor_remote_job(api, rec)
                with self._lock:
                    job.state = "succeeded" if res.get("state") == "succeeded" else "failed"
                    job.outputs = list(res.get("downloaded_outputs") or [])
                    job.outputs_verified = bool(res.get("outputs_verified"))
                    job.disconnected = bool(res.get("disconnected"))
                    if job.state == "failed":
                        job.error = str((res.get("status") or {}).get("error") or "Attached job failed.")
            except Exception as exc:
                with self._lock:
                    job.state = "failed"
                    job.error = mask_secrets(str(exc))
                    job.append_log(f"\n[ERROR] {job.error}\n")

        threading.Thread(target=_worker, daemon=True).start()
        return job.to_dict(since=0)


# ---------------------------------------------------------------------------
# Pure-Stdlib HTTP Server
# ---------------------------------------------------------------------------


def create_studio_server(
    host: str = "127.0.0.1",
    port: int = 7860,
    *,
    backend: StudioBackend | None = None,
    assets_dir: str | Path | None = None,
) -> ThreadingHTTPServer:
    """Create a configured local ``ThreadingHTTPServer`` serving the Web GUI & JSON API."""
    studio = backend or StudioBackend()
    static_root = resolve_web_assets_dir(assets_dir)

    class _StudioRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, payload: Any, status: int = 200) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            clen = int(self.headers.get("Content-Length") or 0)
            if clen <= 0:
                return {}
            if clen > 10 * 1024 * 1024:
                raise ValueError("JSON request body exceeds 10 MB limit.")
            raw = self.rfile.read(clen)
            decoded = json.loads(raw.decode("utf-8"))
            if not isinstance(decoded, dict):
                raise ValueError("Expected JSON object request body.")
            return decoded

        def _serve_static(self, rel_path: str) -> None:
            try:
                data, ctype = load_web_asset(rel_path, assets_dir=static_root)
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=403)
                return
            except FileNotFoundError as exc:
                self._send_json({"error": str(exc)}, status=404)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            bound_host, bound_port = self.server.server_address[:2]

            try:
                if path == "/api/schema":
                    self._send_json(build_schema_payload(host=str(bound_host), port=int(bound_port)))
                elif path == "/api/device":
                    self._send_json(detect_host_device(host=str(bound_host), port=int(bound_port)))
                elif path == "/api/auth/status":
                    self._send_json(studio.get_auth_status())
                elif path == "/api/colab/specs":
                    self._send_json(studio.get_specs())
                elif path == "/api/colab/runtimes":
                    self._send_json(studio.get_runtimes())
                elif path == "/api/files/drive":
                    wd = (qs.get("work_dir") or ["MyDrive/upscale"])[0]
                    self._send_json(studio.list_drive_files(wd))
                elif path == "/api/files/local":
                    d = (qs.get("dir") or [""])[0]
                    self._send_json(studio.list_local_files(d))
                elif path == "/api/checkpoints/local":
                    d = (qs.get("dir") or ["./colab_api_output"])[0]
                    self._send_json(studio.list_or_clean_local_checkpoints(d, action="list"))
                elif path == "/api/jobs":
                    self._send_json(studio.list_jobs())
                elif path.startswith("/api/jobs/"):
                    jid = urllib.parse.unquote(path[len("/api/jobs/") :])
                    since = int((qs.get("since") or ["0"])[0])
                    self._send_json(studio.get_job(jid, since=since))
                elif path.startswith("/api/"):
                    self._send_json({"error": f"Unknown API endpoint: {path}"}, status=404)
                else:
                    self._serve_static(path)
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=404)
            except (ValueError, FileNotFoundError) as exc:
                self._send_json({"error": mask_secrets(str(exc))}, status=400)
            except ColabApiError as exc:
                self._send_json({"error": mask_secrets(str(exc))}, status=exc.http_status or 502)
            except Exception as exc:
                self._send_json({"error": mask_secrets(str(exc))}, status=500)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            try:
                if path == "/api/files/upload":
                    raw_name = Path((qs.get("name") or ["upload.bin"])[0]).name
                    safe_ext = re.sub(r"[^a-zA-Z0-9._-]", "", Path(raw_name).suffix) or ".bin"
                    fname = sanitize_filename_tag(Path(raw_name).stem or "upload") + safe_ext
                    target_dir = Path((qs.get("dir") or [str(studio.staging_dir)])[0]).expanduser()
                    target_dir.mkdir(parents=True, exist_ok=True)
                    clen = int(self.headers.get("Content-Length") or 0)
                    dst = target_dir / fname
                    part = dst.with_name(dst.name + ".part")
                    remaining = clen
                    with part.open("wb") as fh:
                        while remaining > 0:
                            chunk = self.rfile.read(min(1024 * 1024, remaining))
                            if not chunk:
                                break
                            fh.write(chunk)
                            remaining -= len(chunk)
                    os.replace(part, dst)
                    sz = dst.stat().st_size
                    self._send_json({"ok": True, "name": dst.name, "path": str(dst.resolve()), "size_bytes": sz, "size_human": format_bytes(sz)})
                    return

                body = self._read_json_body()

                if path == "/api/plan-preview":
                    self._send_json(compute_live_plan_preview(body))
                elif path == "/api/auth/pkce-start":
                    self._send_json(studio.start_pkce_login(body))
                elif path == "/api/auth/save-quota-project":
                    self._send_json(studio.update_quota_project(str(body.get("quota_project") or "")))
                elif path == "/api/auth/verify-adc":
                    self._send_json(studio.verify_adc(str(body.get("quota_project") or "")))
                elif path == "/api/auth/logout":
                    self._send_json(studio.logout())
                elif path == "/api/colab/acquire":
                    self._send_json(studio.start_acquire_job(body))
                elif path == "/api/colab/stop":
                    self._send_json(
                        studio.stop_runtimes(
                            runtime_name=str(body.get("runtime_name") or ""),
                            stop_all=bool(body.get("stop_all", False)),
                        )
                    )
                elif path == "/api/jobs/run":
                    self._send_json(studio.start_pipeline_job(body))
                elif path == "/api/jobs/tool":
                    self._send_json(studio.start_tool_job(body))
                elif path == "/api/jobs/attach":
                    self._send_json(studio.start_attach_job(str(body.get("job_id") or "latest")))
                elif path == "/api/checkpoints/local/clean":
                    self._send_json(
                        studio.list_or_clean_local_checkpoints(
                            str(body.get("dir") or "./colab_api_output"),
                            action=str(body.get("action") or "list"),
                            target_run_id=str(body.get("target_run_id") or ""),
                            confirm_delete=bool(body.get("confirm_delete", False)),
                        )
                    )
                else:
                    self._send_json({"error": f"Unknown API endpoint: {path}"}, status=404)
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=404)
            except (ValueError, FileNotFoundError) as exc:
                self._send_json({"error": mask_secrets(str(exc))}, status=400)
            except ColabApiError as exc:
                self._send_json({"error": mask_secrets(str(exc))}, status=exc.http_status or 502)
            except Exception as exc:
                self._send_json({"error": f"{mask_secrets(str(exc))}"}, status=500)

    class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    return _ReusableThreadingHTTPServer((host, port), _StudioRequestHandler)


def _build_gui_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline.web_gui",
        description="Launch the device-aware MV Restore Deck Web GUI (Windows, macOS, Linux, Android).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument(
        "--lan",
        action="store_true",
        help="Bind 0.0.0.0 so Android phones, tablets, or other PCs on your Wi-Fi can open the Studio.",
    )
    parser.add_argument("--port", type=int, default=7860, help="Bind port (default: 7860)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the web browser")
    parser.add_argument("--config-dir", default="", help="Optional custom config/token directory")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_gui_parser().parse_args(list(argv) if argv is not None else None)
    bind_host = "0.0.0.0" if args.lan else args.host
    cfg_dir = Path(args.config_dir).expanduser() if args.config_dir else None
    backend = StudioBackend(config_dir=cfg_dir)
    server = create_studio_server(bind_host, args.port, backend=backend)
    actual_port = server.server_address[1]
    open_host = "127.0.0.1" if bind_host in ("0.0.0.0", "::", "") else bind_host
    url = f"http://{open_host}:{actual_port}/"
    dev = detect_host_device(host=bind_host, port=actual_port)
    print("=" * 72)
    print("MV RESTORE DECK — VIDEO RESTORATION & COLAB PUBLIC API STUDIO (v2.2.0)")
    print("=" * 72)
    print(f"Host Device: {dev['os_label']} [{dev['packaging_mode']}]")
    print(f"Studio URL : {url}")
    if dev["lan_urls"]:
        print("Wi-Fi / Android Companion URLs:")
        for lan_url in dev["lan_urls"]:
            print(f"  -> {lan_url}")
    print("Press Ctrl+C to stop the local server.")
    print("=" * 72)
    if not args.no_browser:
        threading.Timer(0.6, lambda: open_url_cross_platform(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down MV Restore Deck server...")
    finally:
        server.server_close()
    return 0


__all__ = [
    "SIMULATED_GPU_HARDWARE",
    "detect_host_device",
    "resolve_web_assets_dir",
    "load_web_asset",
    "build_schema_payload",
    "build_cli_command_from_payload",
    "compute_live_plan_preview",
    "ManagedJob",
    "StudioBackend",
    "create_studio_server",
    "_build_gui_parser",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())

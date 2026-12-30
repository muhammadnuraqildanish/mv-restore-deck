"""Build the self-contained Google Colab notebook from the modular ``pipeline/`` package.

Reads every Python module in ``pipeline/*.py``, embeds them verbatim as readable UTF-8
string literals inside a collapsed Colab form cell (Cell 1) so the user only needs to
upload ``combo_b_video_pipeline.ipynb`` to Google Colab, and generates clean, guided
user-facing cells calling ``pipeline.runner``.

Usage:
    python build_notebook.py
    python build_notebook.py --output combo_b_video_pipeline.ipynb
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
import warnings
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.config import (  # noqa: E402
    AUDIO_MODE_OPTIONS,
    EXPORT_FORMAT_OPTIONS,
    GPU_PROFILE_OPTIONS,
    INTERP_ENGINE_OPTIONS,
    INTERP_MULTI_OPTIONS,
    QUALITY_PRESET_OPTIONS,
    SEEDVR2_ALLOWED_MODELS,
    SEEDVR2_COLOR_CORRECTION_OPTIONS,
    TARGET_RES_OPTIONS,
    TEMPORAL_COMPRESSION_OPTIONS,
    UPSCALER_ENGINE_OPTIONS,
    VSR_MODE_OPTIONS,
)

PIPELINE_DIR = REPO_ROOT / "pipeline"
DEFAULT_OUTPUT = REPO_ROOT / "combo_b_video_pipeline.ipynb"

# Cell 2 (Tool 1) dropdown options matching pipeline.runner.run_source_toolbox
TOOL1_ACTION_OPTIONS: tuple[str, ...] = (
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

# Cell 6 (Tool 2) comparison modes matching pipeline.media_tools.create_comparison
COMPARE_MODE_OPTIONS: tuple[str, ...] = (
    "side_by_side",
    "split_wipe",
    "stacked",
)

# Cell 8 (Tool 4) checkpoint manager actions matching pipeline.runner.list_or_clean_checkpoints
CHECKPOINT_ACTION_OPTIONS: tuple[str, ...] = (
    "list",
    "delete_one",
    "delete_completed",
    "delete_all",
)


# ---------------------------------------------------------------------------
# Helpers for Notebook Cell & Form Generation
# ---------------------------------------------------------------------------


def _json_list(options: tuple[Any, ...]) -> str:
    """Serialize a Colab #@param option list using standard JSON double quotes."""
    return json.dumps(list(options))


def _to_source_lines(text: str) -> list[str]:
    """Convert a multiline string into Jupyter ``cell['source']`` lines."""
    clean = text.strip("\n")
    if not clean:
        return []
    raw_lines = clean.split("\n")
    return [line + "\n" for line in raw_lines[:-1]] + [raw_lines[-1]]


def _markdown_cell(cell_id: str, markdown: str) -> dict[str, Any]:
    return {
        "cell_type": "markdown",
        "metadata": {"id": cell_id},
        "source": _to_source_lines(markdown),
    }


def _code_cell(
    cell_id: str,
    code: str,
    *,
    collapsed_form: bool = False,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {"id": cell_id}
    if collapsed_form:
        metadata["cellView"] = "form"
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": metadata,
        "outputs": [],
        "source": _to_source_lines(code),
    }


def _collect_pipeline_sources(pipeline_dir: Path) -> dict[str, str]:
    """Read every ``*.py`` file in ``pipeline_dir`` preserving exact UTF-8 bytes."""
    if not pipeline_dir.is_dir():
        raise FileNotFoundError(f"Pipeline package directory not found: {pipeline_dir}")
    py_files = sorted(
        (p for p in pipeline_dir.iterdir() if p.is_file() and p.suffix == ".py"),
        key=lambda p: (0 if p.name == "__init__.py" else 1, p.name.lower()),
    )
    if not py_files:
        raise RuntimeError(f"No .py modules found in {pipeline_dir}")

    sources: dict[str, str] = {}
    for py_path in py_files:
        sources[py_path.name] = py_path.read_bytes().decode("utf-8")
    return sources


def _format_embedded_sources_dict(sources: dict[str, str]) -> str:
    """Render ``PIPELINE_SOURCES = {...}`` as readable, warning-free UTF-8 Python literals.

    Each source line is emitted with ``repr(line)`` inside parenthesized implicit string
    concatenation so every backslash/quote/newline is 100% lossless, zero SyntaxWarnings
    occur on Python 3.12+, and ``ast.literal_eval`` parses it cleanly.
    """
    out_lines: list[str] = ["PIPELINE_SOURCES: dict[str, str] = {"]
    for filename, content in sources.items():
        if not content:
            out_lines.append(f"    {filename!r}: \"\",")
            continue
        out_lines.append(f"    {filename!r}: (")
        for src_line in content.splitlines(keepends=True):
            out_lines.append(f"        {src_line!r}")
        out_lines.append("    ),")
    out_lines.append("}")
    return "\n".join(out_lines)


# ---------------------------------------------------------------------------
# Cell Content Builders
# ---------------------------------------------------------------------------


def _build_intro_markdown() -> str:
    return """\
# Video Restoration, Diffusion Upscaling & Frame Interpolation Pipeline (L4 / A100 / Colab G4)

A self-contained, resume-safe Google Colab pipeline for restoring, upscaling, and interpolating video with **automatic multi-GPU tuning** (**NVIDIA L4**, **A100 40GB / 80GB**, and **Google Colab G4**), **dual Stage 2 diffusion upscalers** (**FlashVSR+** & **SeedVR2**), **dual Stage 3 frame interpolators** (**GIMM-VFI-R-P** & **Practical-RIFE v4.25**), and a built-in **DVD / 480i / 720x480 restoration toolbox**.

> **Zero external repo required:** All modular `pipeline/*.py` source files are bundled directly inside **Cell 1** (collapsed behind its form UI) and unpacked automatically to `/content/video_pipeline/pipeline/` when you run Cell 1. Every completed chunk is saved atomically to Google Drive so disconnects never lose progress.

---

### Quick Start (3 Steps)
1. **Pick a GPU & Upload Source:** Go to **Runtime -> Change runtime type** and select **L4**, **A100**, or **G4** GPU. Upload your source video into your Google Drive folder (default: `MyDrive/upscale/`).
2. **Initialize & Inspect (Cells 1 & 2):** Run **Cell 1** to mount Drive, detect your GPU, and list all videos with index numbers (`[1]`, `[2]`, ...). If your source is a **DVD / 480i / 720x480 / broadcast capture**, run **Cell 2 (Tool 1)** once to diagnose and fix non-square pixels, telecine IVTC, interlacing, overscan bars, and Rec.601->Rec.709 color.
3. **Configure & Run (Cells 3 -> 4 -> 5):** Choose a one-click `QUALITY_PRESET` (or `custom`) in **Cell 3**, then run **Cell 4** (installs *only* the models you selected) and **Cell 5** (runs the full resume-safe pipeline).
   - **Pro Tip:** Set `TEST_SECONDS = 10` (and optionally `TEST_START_TIME = "01:15"`) on your first run to preview a tricky scene in minutes before spending compute units on the full video!

---

### Supported Google Colab GPUs (Auto-Detected & Auto-Tuned)

| Profile | Colab GPU Hardware | Arch / SM | Usable VRAM | Host RAM | FlashVSR+ Tuning | SeedVR2 Tuning & Best Precision |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`L4`** | NVIDIA L4 | Ada (`sm_89`) | ~22.0 GiB (24 GB) | ~53 GiB | 4K `turbo` (`--offload-original-cache --serial-tiny-decoder`); 1080p `base`/`turbo`. *(4K `base` auto-guarded against 53 GiB RAM OOM)* | **FP8 mixed / GGUF** (`7b_sharp_fp8_mixed` or `3b`), BlockSwap + tiled VAE |
| **`A100_40GB`** | NVIDIA A100-SXM4-40GB | Ampere (`sm_80`) | ~39.6 GiB (40 GB) | ~83.5 GiB | 4K `turbo` (no offload) **and** 4K `base` supported (KV fits safely in 83.5 GiB RAM) | **FP16** (`7b_sharp_fp16` / `3b_fp16`), light/zero BlockSwap |
| **`A100_80GB`** | NVIDIA A100-SXM4-80GB | Ampere (`sm_80`) | ~79.2 GiB (80 GB) | ~167 GiB | 4K `base` & `turbo` fit directly in VRAM (no offload, no serial decoder) | **Full FP16** (`7b_sharp_fp16`), `batch=17` (4K) / `29` (1080p), **0 BlockSwap**, untiled VAE |
| **`G4`** | NVIDIA RTX PRO 6000 Blackwell Server Edition | Blackwell (`sm_120`) | ~95.6 GiB (96 GB GDDR7) | ~176 GiB | 4K `base` & `turbo` fully in VRAM (`--cache-offload-mode never`, max speed) | **Full FP16** (`7b_sharp_fp16`), `batch=21` (4K) / `33` (1080p), **0 BlockSwap**, untiled VAE |
| **`T4`** *(fallback)* | Tesla T4 | Turing (`sm_75`) | ~14.7 GiB (16 GB) | ~12.7 GiB | 1080p `turbo` only (auto-warns on 4K or `base`) | 1080p + `3b-Q8_0.gguf` only (heavy BlockSwap + 512px VAE tiles) |

---

### Model Comparison Guide

| Stage | Engine | Strengths | Best For |
| :--- | :--- | :--- | :--- |
| **Stage 2 Upscaler** | **`flashvsr_plus`** (`turbo` / `base` / `v1`) | Streaming diffusion VSR with Triton block-sparse attention (auto SDPA fallback). Very fast, clean temporal stability, exact aspect preservation via divisible-by-128 canvas. | Fast 4K upscaling on L4 (`turbo`), clean HD/1080p -> 4K upgrades, long videos |
| **Stage 2 Upscaler** | **`seedvr2`** (`3b` / `7b` / `7b_sharp` in FP16, FP8 mixed, GGUF) | Highest fine-texture & face restoration quality; built-in color correction (`lab` / `wavelet` / `hsv`). Automatic GPU BlockSwap & tiled/untiled VAE. | Noisy/soft DVD, 480p/576p, vintage music videos, maximum-fidelity A100/G4 runs |
| **Stage 3 Interpolator** | **`gimm_vfi`** (GIMM-VFI-R-P) | Implicit neural motion modeling (RAFT optical flow + CuPy SoftSplat). Smooth cinematic 2x/4x motion (`ds_factor=0.25` at 4K, `0.5` at 1080p). | Cinematic 24p -> 48p or smooth music-video restoration |
| **Stage 3 Interpolator** | **`rife`** (Practical-RIFE v4.25) | Pure PyTorch, fast, reliable 2x/4x interpolation (`--fp16` + `--UHD` at 4K). Zero custom CUDA compile steps. | Fast 4K 2x/4x workflows, quick turnarounds |
| **Stage 3 Interpolator** | **Skip (`INTERP_MULTI = 1`)** | Preserves exact native source frame rate (e.g. true `23.976 fps` film cadence or `59.94 fps` deinterlaced broadcast). | Film purists & DVD IVTC restorations where native cadence is preferred |

---

### Tips for 480i / DVD / 720x480 & Broadcast Sources
Raw DVD rips (`720x480` NTSC, `720x576` PAL) and broadcast captures (`640x486`) frequently cause stretched faces, interlacing comb lines, 3:2 judder, black edge bars, or accidental 4:3 cropping if fed straight to an AI upscaler:
1. **Run Cell 2 (Tool 1) with `ACTION = "inspect_only"` first:** It runs multi-point `ffprobe` + `idet` + `cropdetect` to identify non-square pixels (e.g. `720x480` 4:3 -> `640x480` or anamorphic 16:9 -> `854x480`), **hard 3:2 telecine** (`29.97i -> 23.976p` via adaptive IVTC) vs **true interlacing** (`29.97i -> 59.94p` via `bwdif`), overscan/letterbox black bars, and SD Rec.601 color.
2. **Fix in one click with `ACTION = "auto_fix_all"`:** Saves a visually lossless `<name>_prepped.mp4` (or `.mkv`) with square pixels (`SAR 1:1`), clean progressive frames, cropped overscan, and Rec.709 color on Drive.
3. **Feed directly into Cell 3:** Set `INPUT_VIDEO = "auto_latest_prepped"` and `TARGET_RES = "auto_4K"` (or `"auto_1080p"`). `auto_*` automatically matches 4:3 (`2880x2160` / `1440x1080`), 16:9, or custom cinema aspect ratios with zero unwanted cropping.
4. **Audio playback note:** DVD AC-3/DTS tracks are preserved untouched with `AUDIO_MODE = "copy_original"` (best for VLC/Plex), or choose `aac_256k` / `aac_320k` (or **Cell 7 / Tool 3** afterward) for instant sound in Google Drive & web browsers."""


def _build_cell1_code(sources: dict[str, str]) -> str:
    embedded_dict = _format_embedded_sources_dict(sources)
    return f"""\
#@title Cell 1 — Setup Runtime, Mount Drive & Detect GPU (L4 / A100 / G4) + Drive Video Browser
WORK_DIR = "/content/drive/MyDrive/upscale" #@param {{type:"string"}}
GPU_PROFILE = "auto" #@param {_json_list(GPU_PROFILE_OPTIONS)}
MOUNT_DRIVE = True #@param {{type:"boolean"}}

# --- Bundled pipeline/ package sources (auto-generated by build_notebook.py) ---
PIPELINE_ROOT = "/content/video_pipeline"

{embedded_dict}


def unpack_pipeline(root_dir: str = PIPELINE_ROOT):
    \"\"\"Write the bundled pipeline/*.py package into ``root_dir`` and register on ``sys.path``.\"\"\"
    import importlib
    import sys
    from pathlib import Path

    root = Path(root_dir)
    pkg_dir = root / "pipeline"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    for filename, content in PIPELINE_SOURCES.items():
        (pkg_dir / filename).write_bytes(content.encode("utf-8"))

    root_str = str(root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)

    for mod_name in list(sys.modules):
        if mod_name == "pipeline" or mod_name.startswith("pipeline."):
            del sys.modules[mod_name]
    importlib.invalidate_caches()
    return pkg_dir


if __name__ == "__main__":
    pkg_path = unpack_pipeline(PIPELINE_ROOT)
    print(f"[Bootstrap] Unpacked {{len(PIPELINE_SOURCES)}} pipeline modules -> {{pkg_path}}")
    from pipeline import runner

    WORKSPACE = runner.init_workspace(
        work_dir=WORK_DIR,
        gpu_profile=GPU_PROFILE,
        mount_drive=MOUNT_DRIVE,
    )"""


def _build_cell2_code() -> str:
    return f"""\
#@title Cell 2 — Tool 1: Source Video Inspector & 720x480 / Telecine / Interlace / Crop Fixer
#@markdown Inspect any video (or fix 720x480 non-square pixels, hard 3:2 telecine IVTC, true interlacing, overscan bars, and Rec.601->709 color).
#@markdown Tip: Pass a filename, a 1-based index from Cell 1 (e.g. `"1"`), or `"auto_latest_prepped"`. Leave `ACTION = "inspect_only"` for a fast read-only diagnosis.
INPUT_VIDEO = "1" #@param {{type:"string"}}
ACTION = "inspect_only" #@param {_json_list(TOOL1_ACTION_OPTIONS)}
MANUAL_CROP = "" #@param {{type:"string"}}
FIX_COLOR_601_TO_709 = True #@param {{type:"boolean"}}
LIGHT_DEBLOCK = False #@param {{type:"boolean"}}

try:
    from pipeline import runner
except ImportError as exc:
    raise RuntimeError("Run Cell 1 first to unpack the pipeline package and mount Drive.") from exc

_work_dir = (
    str(WORKSPACE.work_dir)
    if "WORKSPACE" in globals()
    else globals().get("WORK_DIR", "/content/drive/MyDrive/upscale")
)

TOOL1_RESULT = runner.run_source_toolbox(
    work_dir=_work_dir,
    input_video=INPUT_VIDEO,
    action=ACTION,
    manual_crop=MANUAL_CROP,
    fix_color_601_to_709=FIX_COLOR_601_TO_709,
    light_deblock=LIGHT_DEBLOCK,
)"""


def _build_cell3_code() -> str:
    return f"""\
#@title Cell 3 — Stage 0: Pipeline Configuration & Pre-Flight Checks
#@markdown ### 1. Quality Preset, Input Video & Target Resolution
#@markdown Pick a one-click `QUALITY_PRESET` or leave `"custom"` to use your exact manual settings below.
#@markdown `INPUT_VIDEO` accepts a filename, index (`"1"`), or `"auto_latest_prepped"` (latest Tool 1 output).
QUALITY_PRESET = "custom" #@param {_json_list(QUALITY_PRESET_OPTIONS)}
INPUT_VIDEO = "1" #@param {{type:"string"}}
TARGET_RES = "auto_4K" #@param {_json_list(TARGET_RES_OPTIONS)}
GPU_PROFILE = "auto" #@param {_json_list(GPU_PROFILE_OPTIONS)}
USE_DEINTERLACE = False #@param {{type:"boolean"}}

#@markdown ### 2. Stage 2 Upscaler Engine (FlashVSR+ or SeedVR2)
UPSCALER_ENGINE = "flashvsr_plus" #@param {_json_list(UPSCALER_ENGINE_OPTIONS)}
VSR_MODE = "turbo" #@param {_json_list(VSR_MODE_OPTIONS)}
TEMPORAL_COMPRESSION = 4 #@param {_json_list(TEMPORAL_COMPRESSION_OPTIONS)} {{type:"raw"}}
SEEDVR2_MODEL = "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors" #@param {_json_list(SEEDVR2_ALLOWED_MODELS)}
SEEDVR2_COLOR_CORRECTION = "lab" #@param {_json_list(SEEDVR2_COLOR_CORRECTION_OPTIONS)}

#@markdown ### 3. Stage 3 Frame Interpolation (Set `INTERP_MULTI = 1` to keep native FPS)
INTERP_ENGINE = "gimm_vfi" #@param {_json_list(INTERP_ENGINE_OPTIONS)}
INTERP_MULTI = 2 #@param {_json_list(INTERP_MULTI_OPTIONS)} {{type:"raw"}}

#@markdown ### 4. Stage 4 Export Format, Audio, Preview Trim & Runtime Controls
#@markdown Use `TEST_SECONDS = 10` (with optional `TEST_START_TIME` like `"01:15"` or `"45"`) to preview quality fast before running the full clip.
EXPORT_FORMAT = "h265_10bit" #@param {_json_list(EXPORT_FORMAT_OPTIONS)}
AUDIO_MODE = "copy_original" #@param {_json_list(AUDIO_MODE_OPTIONS)}
TEST_START_TIME = "0" #@param {{type:"string"}}
TEST_SECONDS = 0 #@param {{type:"integer"}}
CHUNK_SECONDS = 30 #@param {{type:"integer"}}
AUTO_DISCONNECT = False #@param {{type:"boolean"}}

try:
    from pipeline import runner
except ImportError as exc:
    raise RuntimeError("Run Cell 1 first to unpack the pipeline package and mount Drive.") from exc

_work_dir = (
    str(WORKSPACE.work_dir)
    if "WORKSPACE" in globals()
    else globals().get("WORK_DIR", "/content/drive/MyDrive/upscale")
)
_detected_hw = WORKSPACE.hardware if "WORKSPACE" in globals() else None

SESSION = runner.configure_pipeline(
    work_dir=_work_dir,
    input_video=INPUT_VIDEO,
    quality_preset=QUALITY_PRESET,
    target_res=TARGET_RES,
    gpu_profile=GPU_PROFILE,
    use_deinterlace=USE_DEINTERLACE,
    upscaler_engine=UPSCALER_ENGINE,
    vsr_mode=VSR_MODE,
    temporal_compression=TEMPORAL_COMPRESSION,
    seedvr2_model=SEEDVR2_MODEL,
    seedvr2_color_correction=SEEDVR2_COLOR_CORRECTION,
    interp_engine=INTERP_ENGINE,
    interp_multi=INTERP_MULTI,
    export_format=EXPORT_FORMAT,
    audio_mode=AUDIO_MODE,
    test_start_time=TEST_START_TIME,
    test_seconds=TEST_SECONDS,
    chunk_seconds=CHUNK_SECONDS,
    auto_disconnect=AUTO_DISCONNECT,
    hardware=_detected_hw,
)"""


def _build_cell4_code() -> str:
    return """\
#@title Cell 4 — Stage 1: Install Selected Models & Smoke Test
#@markdown Idempotent setup: installs ONLY the Stage 2 upscaler and Stage 3 interpolator chosen in Cell 3 (preserving Colab's preinstalled CUDA PyTorch/Triton).
if "SESSION" not in globals() or SESSION is None:
    raise RuntimeError("No active PipelineSession found. Run Cell 1 and Cell 3 first.")

from pipeline import runner

SESSION = runner.install_models(SESSION)
print("\\n[Ready] Models installed and verified. Proceed to Cell 5 to run the pipeline.")"""


def _build_cell5_code() -> str:
    return """\
#@title Cell 5 — Stage 2: Run Full Pipeline (Upscale -> Interpolate -> Final Export)
#@markdown Resume-safe execution: every completed chunk is saved atomically to Google Drive. If Colab disconnects mid-run, reconnect and run Cells 1, 3, 4, 5 — finished chunks are skipped automatically.
if "SESSION" not in globals() or SESSION is None:
    raise RuntimeError("No active PipelineSession found. Run Cell 1, Cell 3, and Cell 4 first.")

from pipeline import runner

PIPELINE_RESULT = runner.run_pipeline(SESSION)"""


def _build_cell6_code() -> str:
    return f"""\
#@title Cell 6 — Tool 2: Side-by-Side Before/After Comparison (MP4 + Inline Contact Sheet)
#@markdown Leave `BEFORE_VIDEO` blank to automatically compare the active `SESSION` input against the latest pipeline output.
BEFORE_VIDEO = "" #@param {{type:"string"}}
AFTER_VIDEO = "auto_latest_output" #@param {{type:"string"}}
COMPARE_MODE = "side_by_side" #@param {_json_list(COMPARE_MODE_OPTIONS)}
START_TIME = "0" #@param {{type:"string"}}
SAMPLE_SECONDS = 10 #@param {{type:"integer"}}
LABEL_LEFT = "Original" #@param {{type:"string"}}
LABEL_RIGHT = "Restored" #@param {{type:"string"}}

try:
    from pipeline import runner
except ImportError as exc:
    raise RuntimeError("Run Cell 1 first to unpack the pipeline package.") from exc

_work_dir = (
    str(WORKSPACE.work_dir)
    if "WORKSPACE" in globals()
    else globals().get("WORK_DIR", "/content/drive/MyDrive/upscale")
)
_before = BEFORE_VIDEO.strip()
if not _before and "SESSION" in globals() and SESSION is not None:
    _before = str(SESSION.input_path)

_after = AFTER_VIDEO.strip() or "auto_latest_output"
if (
    _after == "auto_latest_output"
    and "PIPELINE_RESULT" in globals()
    and PIPELINE_RESULT is not None
):
    _after = str(PIPELINE_RESULT.final_output_path)

if not _before:
    print("[Tool 2 Skipped] Set BEFORE_VIDEO (filename or index like '1') or run Cell 3 first.")
else:
    COMPARISON_RESULT = runner.run_comparison_tool(
        work_dir=_work_dir,
        before_video=_before,
        after_video=_after,
        mode=COMPARE_MODE,
        start_time=START_TIME,
        sample_seconds=SAMPLE_SECONDS,
        label_left=LABEL_LEFT,
        label_right=LABEL_RIGHT,
        display_inline=True,
    )"""


def _build_cell7_code() -> str:
    return f"""\
#@title Cell 7 — Tool 3: Audio Compatibility Converter (AC-3 -> AAC) & External Audio Swapper
#@markdown Copies the restored video stream completely untouched (`-c:v copy` — instant, zero re-encoding!).
#@markdown Leave `VIDEO_FILE` blank to skip safely during **Run all**. Set to `"auto_latest_output"`, a filename, or index (`"1"`) to run.
VIDEO_FILE = "" #@param {{type:"string"}}
AUDIO_MODE = "aac_256k" #@param {_json_list(AUDIO_MODE_OPTIONS)}
EXTERNAL_AUDIO = "" #@param {{type:"string"}}
AUDIO_DELAY_MS = 0.0 #@param {{type:"number"}}
OUTPUT_NAME = "" #@param {{type:"string"}}

try:
    from pipeline import runner
except ImportError as exc:
    raise RuntimeError("Run Cell 1 first to unpack the pipeline package.") from exc

_work_dir = (
    str(WORKSPACE.work_dir)
    if "WORKSPACE" in globals()
    else globals().get("WORK_DIR", "/content/drive/MyDrive/upscale")
)

if not VIDEO_FILE.strip():
    print(
        "[Tool 3 Skipped] Set VIDEO_FILE (e.g. 'auto_latest_output', filename, or '1') "
        "to convert AC-3/DTS -> AAC or swap an external audio track."
    )
else:
    AUDIO_TOOL_OUTPUT, AUDIO_TOOL_PROBE = runner.run_audio_tool(
        work_dir=_work_dir,
        input_video=VIDEO_FILE,
        audio_mode=AUDIO_MODE,
        external_audio=EXTERNAL_AUDIO,
        audio_delay_ms=float(AUDIO_DELAY_MS),
        output_name=OUTPUT_NAME,
    )"""


def _build_cell8_code() -> str:
    return f"""\
#@title Cell 8 — Tool 4: Google Drive Checkpoint & Cache Manager
#@markdown Inspect chunk progress & Drive space used under `WORK_DIR/chunks/`. Deletion requires `CONFIRM_DELETE = True` (safe read-only listing during **Run all**).
ACTION = "list" #@param {_json_list(CHECKPOINT_ACTION_OPTIONS)}
TARGET_RUN_ID = "" #@param {{type:"string"}}
CONFIRM_DELETE = False #@param {{type:"boolean"}}

try:
    from pipeline import runner
except ImportError as exc:
    raise RuntimeError("Run Cell 1 first to unpack the pipeline package.") from exc

_work_dir = (
    str(WORKSPACE.work_dir)
    if "WORKSPACE" in globals()
    else globals().get("WORK_DIR", "/content/drive/MyDrive/upscale")
)

CHECKPOINT_RUNS = runner.list_or_clean_checkpoints(
    work_dir=_work_dir,
    action=ACTION,
    target_run_id=TARGET_RUN_ID,
    confirm_delete=CONFIRM_DELETE,
)"""


# ---------------------------------------------------------------------------
# Notebook Assembly & Verification
# ---------------------------------------------------------------------------


def build_notebook_dict(pipeline_dir: Path = PIPELINE_DIR) -> tuple[dict[str, Any], dict[str, str]]:
    """Construct the complete Jupyter Notebook v4 dictionary and return ``(nb, sources)``."""
    sources = _collect_pipeline_sources(pipeline_dir)

    cells: list[dict[str, Any]] = [
        _markdown_cell("intro_overview", _build_intro_markdown()),
        _markdown_cell(
            "cell1_header",
            "## Cell 1 — Runtime Bootstrap, Google Drive Mount & GPU Check\n\n"
            "Run this cell first in every Colab session. It unpacks the bundled `pipeline/` package, "
            "mounts Google Drive, detects your GPU (**L4 / A100 40GB / A100 80GB / G4 / T4**), "
            "and prints a numbered list of all videos in `WORK_DIR`.",
        ),
        _code_cell("cell1_bootstrap", _build_cell1_code(sources), collapsed_form=True),
        _markdown_cell(
            "cell2_header",
            "## Cell 2 (Tool 1) — Source Video Inspector & 720x480 / Telecine / Interlace / Crop Fixer\n\n"
            "Recommended for **DVDs (`720x480` / `720x576`), broadcast captures (`640x486`), interlaced clips, or letterboxed video**. "
            "Run with `ACTION = \"inspect_only\"` first to view pixel geometry, multi-point `idet` telecine/interlace telemetry, "
            "`cropdetect` overscan bars, and color matrix status — then switch to `\"auto_fix_all\"` (or an explicit mode) to save a clean `<name>_prepped.mp4` on Drive.",
        ),
        _code_cell("cell2_source_inspector", _build_cell2_code()),
        _markdown_cell(
            "cell3_header",
            "## Cell 3 (Stage 0) — Pipeline Configuration & Pre-Flight Checks\n\n"
            "Configure your upscaler (**FlashVSR+** or **SeedVR2**), frame interpolator (**GIMM-VFI** or **Practical-RIFE v4.25**, or `1x` to skip), "
            "target resolution (`auto_4K` / `auto_1080p` automatically matches 4:3, 16:9, or custom cinema aspect ratios), export codec, audio mode, "
            "and optional preview trim (`TEST_START_TIME` + `TEST_SECONDS`). Re-running this cell creates a brand-new `SESSION` with zero stale state.",
        ),
        _code_cell("cell3_pipeline_config", _build_cell3_code()),
        _markdown_cell(
            "cell4_header",
            "## Cell 4 (Stage 1) — Install Selected Models & Smoke Test\n\n"
            "Installs **only** the upscaler and interpolator chosen in Cell 3, downloads & verifies required Hugging Face checkpoints, "
            "applies all verified Colab/Python 3.13/CuPy 13+/CUDA 13 patches idempotently, and runs a quick GPU smoke test without touching Colab's PyTorch.",
        ),
        _code_cell("cell4_install_models", _build_cell4_code()),
        _markdown_cell(
            "cell5_header",
            "## Cell 5 (Stage 2) — Run Full Pipeline (Upscale -> Interpolate -> Final Export)\n\n"
            "Executes preview trimming (if `TEST_SECONDS > 0`), frame-accurate chunked **Stage 2 Upscaling** & **Stage 3 Interpolation** "
            "with immediate local SSD cleanup and atomic Google Drive checkpointing, **Stage 4 Final Encoding** (`h265_10bit`, `h264_compat`, or `prores_422_hq` + Rec.709 color tagging), "
            "and optional `AUTO_DISCONNECT` after Drive verification.",
        ),
        _code_cell("cell5_run_pipeline", _build_cell5_code()),
        _markdown_cell(
            "cell6_header",
            "## Cell 6 (Tool 2) — Before/After Visual Comparison (MP4 + Inline Contact Sheet)\n\n"
            "Generates a synchronized `side_by_side`, `split_wipe`, or `stacked` comparison clip plus a multi-frame PNG contact sheet saved to `WORK_DIR/comparisons/` and rendered inline right here in Colab.",
        ),
        _code_cell("cell6_comparison_tool", _build_cell6_code()),
        _markdown_cell(
            "cell7_header",
            "## Cell 7 (Tool 3) — Audio Compatibility Converter (AC-3 -> AAC) & External Audio Swapper\n\n"
            "Instantly convert DVD AC-3/DTS audio to browser/Drive-friendly **AAC** (`aac_256k` / `aac_320k`) or mux an external audio file with optional millisecond sync adjustment (`AUDIO_DELAY_MS`), copying the upscaled video stream bit-for-bit (`-c:v copy`).",
        ),
        _code_cell("cell7_audio_tool", _build_cell7_code()),
        _markdown_cell(
            "cell8_header",
            "## Cell 8 (Tool 4) — Google Drive Checkpoint & Cache Manager\n\n"
            "Inspect all chunk checkpoint runs stored under `WORK_DIR/chunks/`, see how much Google Drive space they occupy, and safely delete finished runs once you have verified your final exported videos.",
        ),
        _code_cell("cell8_checkpoint_manager", _build_cell8_code()),
    ]

    notebook: dict[str, Any] = {
        "cells": cells,
        "metadata": {
            "accelerator": "GPU",
            "colab": {
                "name": "combo_b_video_pipeline.ipynb",
                "provenance": [],
                "toc_visible": True,
            },
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {
                "name": "python",
                "version": "3.11",
            },
        },
        "nbformat": 4,
        "nbformat_minor": 0,
    }
    return notebook, sources


def verify_generated_notebook(notebook: dict[str, Any], expected_sources: dict[str, str]) -> None:
    """Self-verify AST validity, zero SyntaxWarnings, and byte-exact embedded sources."""
    code_cells = [c for c in notebook["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) == 8, f"Expected 8 code cells, got {len(code_cells)}"

    with warnings.catch_warnings():
        warnings.simplefilter("error", SyntaxWarning)
        for idx, cell in enumerate(code_cells, start=1):
            src = "".join(cell["source"])
            ast.parse(src, filename=f"cell_{idx}")

    # Verify Cell 1 embedded PIPELINE_SOURCES matches pipeline/*.py byte-for-byte
    cell1 = code_cells[0]
    assert cell1["metadata"].get("cellView") == "form", "Cell 1 must use collapsed cellView='form'"
    cell1_tree = ast.parse("".join(cell1["source"]), filename="cell_1")

    embedded_node = None
    for node in cell1_tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "PIPELINE_SOURCES":
            embedded_node = node.value
            break
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "PIPELINE_SOURCES":
                    embedded_node = node.value
                    break
    if embedded_node is None:
        raise RuntimeError("Cell 1 is missing PIPELINE_SOURCES definition.")

    embedded_sources = ast.literal_eval(embedded_node)
    if set(embedded_sources.keys()) != set(expected_sources.keys()):
        raise RuntimeError(
            f"Embedded module set mismatch: {sorted(embedded_sources)} vs {sorted(expected_sources)}"
        )
    for fname, orig_text in expected_sources.items():
        if embedded_sources[fname] != orig_text:
            raise RuntimeError(f"Embedded content mismatch for pipeline/{fname}")


def write_notebook(
    output_path: Path = DEFAULT_OUTPUT,
    pipeline_dir: Path = PIPELINE_DIR,
) -> Path:
    """Build, verify, and write the self-contained Colab notebook JSON."""
    notebook, sources = build_notebook_dict(pipeline_dir)
    verify_generated_notebook(notebook, sources)

    serialized = json.dumps(notebook, indent=2, ensure_ascii=False) + "\n"
    output_path.write_text(serialized, encoding="utf-8", newline="\n")

    code_count = sum(1 for c in notebook["cells"] if c["cell_type"] == "code")
    md_count = sum(1 for c in notebook["cells"] if c["cell_type"] == "markdown")
    print(
        f"[OK] Generated {output_path} | "
        f"{len(notebook['cells'])} cells ({md_count} markdown, {code_count} code) | "
        f"{len(sources)} embedded modules | {output_path.stat().st_size:,} bytes"
    )
    return output_path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Build self-contained Google Colab notebook from pipeline/*.py modules."
    )
    parser.add_argument(
        "--pipeline-dir",
        type=Path,
        default=PIPELINE_DIR,
        help="Path to pipeline/ package directory (default: ./pipeline)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output .ipynb path (default: ./combo_b_video_pipeline.ipynb)",
    )
    args = parser.parse_args(argv)
    write_notebook(output_path=args.output, pipeline_dir=args.pipeline_dir)


if __name__ == "__main__":
    main()

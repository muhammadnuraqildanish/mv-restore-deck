"""Build the self-contained Google Colab notebook from the modular ``pipeline/`` package.

Reads every Python module in ``pipeline/*.py`` (all 12 modules including ``dvd_tools.py``,
``mv_tools.py``, ``colab_api.py``, and ``web_gui.py``), embeds them verbatim as readable UTF-8 string
literals inside a collapsed Colab form cell (Cell 1) so the user only needs to upload
``combo_b_video_pipeline.ipynb`` to Google Colab, and generates clean, guided user-facing
cells calling ``pipeline.runner``.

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
    FILM_GRAIN_OPTIONS,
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
from pipeline.dvd_tools import DVD_BACKENDS  # noqa: E402
from pipeline.mv_tools import (  # noqa: E402
    BROADCAST_LEVEL_MODES,
    DEBLOCK_OPTIONS,
    DENOISE_STRENGTH_OPTIONS,
    MV_CLEANUP_PRESET_OPTIONS,
)

PIPELINE_DIR = REPO_ROOT / "pipeline"
DEFAULT_OUTPUT = REPO_ROOT / "combo_b_video_pipeline.ipynb"

# Cell 2 (Tool 0) DVD / VIDEO_TS actions matching pipeline.runner.run_dvd_tool
DVD_TOOL_ACTION_OPTIONS: tuple[str, ...] = (
    "inspect_only",
    "extract_mkv",
    "extract_and_split_chapters",
    "split_chapters",
    "remux_fix_timestamps",
)

# Cell 3 (Tool 1) Source Inspector actions matching pipeline.runner.run_source_toolbox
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

# Cell 4 (Tool 2) 90s/2000s MV Cleanup & Diagnostics actions matching pipeline.runner.run_mv_cleanup_tool
MV_TOOL_ACTION_OPTIONS: tuple[str, ...] = (
    "apply_cleanup",
    "cadence_diagnostic",
    "logo_grid",
    "broadcast_levels_qc",
    "detect_slate",
    "trim_slate",
)

# Optional EBU R128 loudness normalization targets (Stage 0 & Audio Studio)
LOUDNORM_TARGET_OPTIONS: tuple[str, ...] = (
    "off",
    "-14",
    "-16",
    "-23",
)

# Cell 8 (Tool 3) comparison modes matching pipeline.media_tools.create_comparison
COMPARE_MODE_OPTIONS: tuple[str, ...] = (
    "side_by_side",
    "split_wipe",
    "stacked",
)

# Cell 10 (Tool 5) checkpoint manager actions matching pipeline.runner.list_or_clean_checkpoints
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
# Video Restoration, Diffusion Upscaling & Frame Interpolation Pipeline (v2.2 — L4 / A100 / H100 / Colab G4 + Colab API)

A self-contained, resume-safe Google Colab studio for **90s/2000s music video & DVD restoration**, diffusion upscaling, and frame interpolation — featuring **automatic multi-GPU tuning** (**NVIDIA L4**, **A100 40GB / 80GB**, **H100 80GB**, and **Google Colab G4**), **dual Stage 2 diffusion upscalers** (**FlashVSR+** & **SeedVR2**), **dual Stage 3 frame interpolators** (**GIMM-VFI-R-P** & **Practical-RIFE v4.25**), **lossless `VIDEO_TS`/`.iso` -> MKV ripping**, **analog/broadcast MV cleanup**, **studio FLAC/WAV FFT auto-sync + 2-pass EBU R128 loudnorm**, **35mm film grain finishing**, **multi-video batch queuing**, and a **headless Google Colab Public API runner** (`python -m pipeline.colab_api`) with server-side GPU queuing & fallback ladders when Web UI GPUs are scarce.

> **Zero external repo required:** All 12 modular `pipeline/*.py` source files are bundled directly inside **Cell 1** (collapsed behind its form UI) and unpacked automatically to `/content/video_pipeline/pipeline/` when you run Cell 1. Every completed chunk is saved atomically to Google Drive so disconnects never lose progress.
>
> **Can't get a GPU in the browser right now?** Run this exact pipeline from Windows, macOS, or Linux through Google's official **Colab Public API** — either via the interactive local **Web GUI** (`python colab_api_gui.py` / `python -m pipeline.web_gui`) or the CLI (`python -m pipeline.colab_api run --storage drive --input 1 --preset dvd_best_quality --gpu G4,A100,L4`). Checkpoints in `MyDrive/upscale/chunks/` are 100% interchangeable with this notebook!

---

### Quick Start (3 Steps)
1. **Pick a GPU & Upload Source:** Go to **Runtime -> Change runtime type** and select **L4**, **A100**, **H100**, or **G4** GPU. Upload your video(s) (or a `VIDEO_TS` folder / `.iso` DVD image) into your Google Drive folder (default: `MyDrive/upscale/`).
2. **Initialize & Optional Pre-Processing (Cells 1 -> 2 -> 3 -> 4):**
   - Run **Cell 1** to mount Drive, detect your GPU, and list all videos with index numbers (`[1]`, `[2]`, ...).
   - *(Optional)* Have a raw DVD `VIDEO_TS` folder or `.iso`? Use **Cell 2 (Tool 0)** for lossless title-accurate MKV extraction & compilation chapter splitting.
   - *(Optional)* Have a `720x480` / `720x576` / `640x486` / telecined / interlaced clip? Run **Cell 3 (Tool 1)** to inspect and auto-fix non-square pixels, hard 3:2 telecine IVTC, interlacing, overscan bars, and Rec.601->Rec.709 color.
   - *(Optional)* Restoring a 90s/2000s VHS, DigiBeta, TV-rip, or MPEG-2 music video? Use **Cell 4 (Tool 2)** for cadence diagnostics (6-frame sheet + 4-way clip), chroma-bleed/rainbow/deband/delogo cleanup, broadcast 7.5 IRE levels QC, or black-slate trimming.
3. **Configure & Run (Cells 5 -> 6 -> 7):** Pick a one-click `QUALITY_PRESET` (or `custom`) in **Cell 5** — pass a single file (`"1"`, `"auto_latest_prepped"`, `"auto_latest_cleaned"`) or a **batch queue** (`"1,2"` or `"batch_all"`), optionally enable `FILM_GRAIN` (`subtle_35mm`) or `TEST_SECONDS = 10` (with `TEST_START_TIME`), then run **Cell 6** (installs *only* selected models once) and **Cell 7** (runs the full resume-safe pipeline).

---

### Supported Google Colab GPUs (Auto-Detected & Auto-Tuned)

| Profile | Colab GPU Hardware | Arch / SM | Usable VRAM | Host RAM | FlashVSR+ Tuning | SeedVR2 Tuning & Best Precision |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`L4`** | NVIDIA L4 | Ada (`sm_89`) | ~22.0 GiB (24 GB) | ~53 GiB | 4K `turbo` (`--offload-original-cache --serial-tiny-decoder`); 1080p `base`/`turbo`. *(4K `base` auto-guarded against 53 GiB RAM OOM)* | **FP8 mixed / GGUF** (`7b_sharp_fp8_mixed` or `3b`), BlockSwap + tiled VAE |
| **`A100_40GB`** | NVIDIA A100-SXM4-40GB | Ampere (`sm_80`) | ~39.6 GiB (40 GB) | ~83.5 GiB | 4K `turbo` (no offload) **and** 4K `base` supported (KV fits safely in 83.5 GiB RAM) | **FP16** (`7b_sharp_fp16` / `3b_fp16`), light/zero BlockSwap |
| **`A100_80GB`** | NVIDIA A100-SXM4-80GB | Ampere (`sm_80`) | ~79.2 GiB (80 GB) | ~167 GiB | 4K `base` & `turbo` fit directly in VRAM (no offload, no serial decoder) | **Full FP16** (`7b_sharp_fp16`), `batch=17` (4K) / `29` (1080p), **0 BlockSwap**, untiled VAE |
| **`H100`** | NVIDIA H100 80GB HBM3 | Hopper (`sm_90`) | ~79.2 GiB (80 GB HBM3) | ~167–200 GiB | 4K `base` & `turbo` fully in VRAM (`--cache-offload-mode never`, max throughput) | **Full FP16** (`7b_sharp_fp16`), `batch=17` (4K) / `29` (1080p), **0 BlockSwap**, untiled VAE |
| **`G4`** | NVIDIA RTX PRO 6000 Blackwell Server Edition | Blackwell (`sm_120`) | ~95.6 GiB (96 GB GDDR7) | ~176 GiB | 4K `base` & `turbo` fully in VRAM (`--cache-offload-mode never`, max speed) | **Full FP16** (`7b_sharp_fp16`), `batch=21` (4K) / `33` (1080p), **0 BlockSwap**, untiled VAE |
| **`T4`** *(fallback)* | Tesla T4 | Turing (`sm_75`) | ~14.7 GiB (16 GB) | ~12.7 GiB | 1080p `turbo` only (auto-warns on 4K or `base`) | 1080p + `3b-Q8_0.gguf` only (heavy BlockSwap + 512px VAE tiles) |

---

### Model Comparison Guide

| Stage | Engine | Strengths | Best For |
| :--- | :--- | :--- | :--- |
| **Stage 2 Upscaler** | **`flashvsr_plus`** (`turbo` / `base` / `v1`) | Streaming diffusion VSR with Triton block-sparse attention (auto SDPA fallback). Very fast, clean temporal stability, exact aspect preservation via divisible-by-128 canvas. | Fast 4K upscaling on L4 (`turbo`), clean HD/1080p -> 4K upgrades, long videos |
| **Stage 2 Upscaler** | **`seedvr2`** (`3b` / `7b` / `7b_sharp` in FP16, FP8 mixed, GGUF) | Highest fine-texture & face restoration quality; built-in color correction (`lab` / `wavelet` / `hsv`). Automatic GPU BlockSwap & tiled/untiled VAE. | Noisy/soft DVD, 480p/576p, 90s/2000s music videos, maximum-fidelity A100/H100/G4 runs |
| **Stage 3 Interpolator** | **`gimm_vfi`** (GIMM-VFI-R-P) | Implicit neural motion modeling (RAFT optical flow + CuPy SoftSplat). Smooth cinematic 2x/4x motion (`ds_factor=0.25` at 4K, `0.5` at 1080p). | Cinematic 24p -> 48p or smooth music-video restoration |
| **Stage 3 Interpolator** | **`rife`** (Practical-RIFE v4.25) | Pure PyTorch, fast, reliable 2x/4x interpolation (`--fp16` + `--UHD` at 4K). Zero custom CUDA compile steps. | Fast 4K 2x/4x workflows, quick turnarounds |
| **Stage 3 Interpolator** | **Skip (`INTERP_MULTI = 1`)** | Preserves exact native source frame rate (e.g. true `23.976 fps` 35mm music-video cadence or `59.94 fps` deinterlaced broadcast). | Film purists & DVD IVTC restorations where native cadence is preferred |

---

### Tips for 90s/2000s Music Videos, DVDs (`720x480`) & Analog Captures
1. **DVD `VIDEO_TS` / `.iso` rips:** Never concatenate raw `VTS_01_*.VOB` files blindly (causes timestamp corruption & cross-title audio drift). Use **Cell 2 (Tool 0)** (`extract_mkv` or `extract_and_split_chapters` for Greatest Hits compilation DVDs) to get clean lossless MKVs first.
2. **Unsure whether a 90s MV is hard-telecined 23.976p, true 59.94p TFF, or reversed BFF?** Run **Cell 3 (Tool 1)** (`inspect_only`) AND **Cell 4 (Tool 2)** (`cadence_diagnostic`) to inspect a 6-consecutive-frame contact sheet + 4-way side-by-side clip (`Raw` vs `IVTC` vs `bwdif TFF` vs `bwdif BFF`) before upscaling!
3. **Avoid the plastic "AI sheen" on 35mm music videos:** In **Cell 5 (Stage 0)**, set `FILM_GRAIN = "subtle_35mm"` to apply authentic **luma-only** monochrome grain (`noise=c0s=4:c0f=t+u`) strictly *after* final Lanczos scaling.
4. **Upgrade muffled DVD/TV audio with CD/FLAC studio audio:** After upscaling, use **Cell 9 (Tool 4 — Audio Studio)** with `EXTERNAL_AUDIO` + `AUTO_SYNC = True` (plus `FIX_PAL_SPEEDUP = True` if syncing an NTSC studio track to a PAL 25fps transfer) and `NORMALIZE_LUFS = "-14"` — copies the restored video bit-for-bit (`-c:v copy`)."""


def _build_cell1_code(sources: dict[str, str]) -> str:
    embedded_dict = _format_embedded_sources_dict(sources)
    return f"""\
#@title Cell 1 — Setup Runtime, Mount Drive & Detect GPU (L4 / A100 / H100 / G4) + Drive Video Browser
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


def _build_cell2_dvd_code() -> str:
    return f"""\
#@title Cell 2 — Tool 0 (Optional): Lossless DVD (VIDEO_TS / .iso) -> MKV Extractor & Chapter Splitter
#@markdown Leave `SOURCE_PATH` blank to skip safely during **Run all**.
#@markdown Set `SOURCE_PATH` to `"auto_find_dvd"`, a `VIDEO_TS` folder / `.iso` path inside `WORK_DIR`, or a 1-based file index (`"1"`) for `split_chapters` / `remux_fix_timestamps`.
SOURCE_PATH = "" #@param {{type:"string"}}
ACTION = "inspect_only" #@param {_json_list(DVD_TOOL_ACTION_OPTIONS)}
TITLES = "all" #@param {{type:"string"}}
MIN_DURATION_SEC = 60 #@param {{type:"integer"}}
MIN_CHAPTER_SEC = 30 #@param {{type:"integer"}}
DVD_BACKEND = "auto" #@param {_json_list(DVD_BACKENDS)}
AUDIO_TRACK_INDEX = -1 #@param {{type:"integer"}}
OUTPUT_SUBDIR = "" #@param {{type:"string"}}

try:
    from pipeline import runner
except ImportError as exc:
    raise RuntimeError("Run Cell 1 first to unpack the pipeline package and mount Drive.") from exc

_work_dir = (
    str(WORKSPACE.work_dir)
    if "WORKSPACE" in globals()
    else globals().get("WORK_DIR", "/content/drive/MyDrive/upscale")
)

if not SOURCE_PATH.strip():
    print(
        "[Tool 0 Skipped] Set SOURCE_PATH (e.g. 'auto_find_dvd', 'VIDEO_TS', 'disc.iso', or '1') "
        "to inspect/extract a DVD or split MKV chapters."
    )
else:
    DVD_TOOL_RESULT = runner.run_dvd_tool(
        work_dir=_work_dir,
        source_path=SOURCE_PATH,
        action=ACTION,
        titles=TITLES,
        min_duration_sec=int(MIN_DURATION_SEC),
        min_chapter_sec=float(MIN_CHAPTER_SEC),
        backend=DVD_BACKEND,
        audio_track_index=None if int(AUDIO_TRACK_INDEX) < 0 else int(AUDIO_TRACK_INDEX),
        output_subdir=OUTPUT_SUBDIR,
    )"""


def _build_cell3_source_inspector_code() -> str:
    return f"""\
#@title Cell 3 — Tool 1 (Optional): Source Video Inspector & 720x480 / Telecine / Interlace / Crop Fixer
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


def _build_cell4_mv_cleanup_code() -> str:
    return f"""\
#@title Cell 4 — Tool 2 (Optional): 90s/2000s Music Video Cleanup, Cadence Diagnostic, Logo Grid & Broadcast QC
#@markdown ### 1. Source & Action (Leave `INPUT_VIDEO` blank to skip safely during **Run all**)
#@markdown Tip: Pass a filename, index (`"1"`), or `"auto_latest_prepped"`. Run `"cadence_diagnostic"`, `"logo_grid"`, `"broadcast_levels_qc"`, or `"detect_slate"` before `"apply_cleanup"`.
INPUT_VIDEO = "" #@param {{type:"string"}}
ACTION = "cadence_diagnostic" #@param {_json_list(MV_TOOL_ACTION_OPTIONS)}
MV_PRESET = "dvd_mpeg2_cleanup" #@param {_json_list(MV_CLEANUP_PRESET_OPTIONS)}

#@markdown ### 2. Analog / Broadcast Cleanup Settings (used when `ACTION = "apply_cleanup"`)
VHS_BOTTOM_CROP_PX = 0 #@param {{type:"integer"}}
SIDE_OVERSCAN_CROP_PX = 0 #@param {{type:"integer"}}
CHROMA_SHIFT_X = 0.0 #@param {{type:"number"}}
CHROMA_SHIFT_Y = 0.0 #@param {{type:"number"}}
FIX_RAINBOW = False #@param {{type:"boolean"}}
DEBAND = False #@param {{type:"boolean"}}
DEBLOCK = "none" #@param {_json_list(DEBLOCK_OPTIONS)}
DENOISE_STRENGTH = "none" #@param {_json_list(DENOISE_STRENGTH_OPTIONS)}
DELOGO_RECT = "" #@param {{type:"string"}}
FIX_BROADCAST_LEVELS = "none" #@param {_json_list(BROADCAST_LEVEL_MODES)}
FIX_COLOR_601_TO_709 = False #@param {{type:"boolean"}}

#@markdown ### 3. Diagnostic, Logo Grid & Slate Trim Settings
DIAGNOSTIC_TIMESTAMP = "00:00:25" #@param {{type:"string"}}
CREATE_4WAY_CLIP = True #@param {{type:"boolean"}}
GRID_STEP = 64 #@param {{type:"integer"}}
MIN_BLACK_SEC = 0.5 #@param {{type:"number"}}
LOSSLESS_TRIM = False #@param {{type:"boolean"}}

try:
    from pipeline import runner
except ImportError as exc:
    raise RuntimeError("Run Cell 1 first to unpack the pipeline package and mount Drive.") from exc

_work_dir = (
    str(WORKSPACE.work_dir)
    if "WORKSPACE" in globals()
    else globals().get("WORK_DIR", "/content/drive/MyDrive/upscale")
)

if not INPUT_VIDEO.strip():
    print(
        "[Tool 2 Skipped] Set INPUT_VIDEO (e.g. '1', filename, or 'auto_latest_prepped') "
        "to run 90s/2000s MV cadence diagnostics, broadcast QC, logo grid, slate trim, or analog cleanup."
    )
else:
    MV_TOOL_RESULT = runner.run_mv_cleanup_tool(
        work_dir=_work_dir,
        input_video=INPUT_VIDEO,
        action=ACTION,
        preset=MV_PRESET,
        vhs_bottom_crop_px=int(VHS_BOTTOM_CROP_PX),
        side_overscan_crop_px=int(SIDE_OVERSCAN_CROP_PX),
        chroma_shift_x=float(CHROMA_SHIFT_X),
        chroma_shift_y=float(CHROMA_SHIFT_Y),
        fix_rainbow=FIX_RAINBOW,
        deband=DEBAND,
        deblock=DEBLOCK,
        denoise_strength=DENOISE_STRENGTH,
        delogo_rect=DELOGO_RECT,
        fix_broadcast_levels=FIX_BROADCAST_LEVELS,
        fix_color_601_to_709=FIX_COLOR_601_TO_709,
        diagnostic_timestamp=DIAGNOSTIC_TIMESTAMP,
        create_4way_clip=CREATE_4WAY_CLIP,
        grid_step=int(GRID_STEP),
        min_black_sec=float(MIN_BLACK_SEC),
        lossless_trim=LOSSLESS_TRIM,
        display_inline=True,
    )"""


def _build_cell5_config_code() -> str:
    return f"""\
#@title Cell 5 — Stage 0: Pipeline Configuration, 35mm Film Grain, Batch Queue & Pre-Flight Checks
#@markdown ### 1. Quality Preset, Input Video(s) & Target Resolution
#@markdown Pick a one-click `QUALITY_PRESET` or leave `"custom"` to use your exact manual settings below.
#@markdown `INPUT_VIDEO` supports a single video (`"1"`, `"video.mkv"`, `"auto_latest_prepped"`, `"auto_latest_cleaned"`) **or a batch queue** (`"1,2"`, `"song1.mkv, song2.mkv"`, `"batch_all"`).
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

#@markdown ### 4. Stage 4 Export, 35mm Film Grain, Audio Mastering & Runtime Controls
#@markdown `FILM_GRAIN` adds authentic luma-only monochrome 35mm grain *after* Lanczos scaling. Set `TEST_SECONDS = 10` (with `TEST_START_TIME`) for a fast preview.
EXPORT_FORMAT = "h265_10bit" #@param {_json_list(EXPORT_FORMAT_OPTIONS)}
FILM_GRAIN = "none" #@param {_json_list(FILM_GRAIN_OPTIONS)}
AUDIO_MODE = "copy_original" #@param {_json_list(AUDIO_MODE_OPTIONS)}
NORMALIZE_LUFS = "off" #@param {_json_list(LOUDNORM_TARGET_OPTIONS)}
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
    film_grain=FILM_GRAIN,
    audio_mode=AUDIO_MODE,
    normalize_lufs=NORMALIZE_LUFS,
    test_start_time=TEST_START_TIME,
    test_seconds=TEST_SECONDS,
    chunk_seconds=CHUNK_SECONDS,
    auto_disconnect=AUTO_DISCONNECT,
    hardware=_detected_hw,
)"""


def _build_cell6_install_code() -> str:
    return """\
#@title Cell 6 — Stage 1: Install Selected Models & Smoke Test
#@markdown Idempotent setup: installs ONLY the Stage 2 upscaler and Stage 3 interpolator chosen in Cell 5 (installed once and shared across all items in a batch queue).
if "SESSION" not in globals() or SESSION is None:
    raise RuntimeError("No active PipelineSession found. Run Cell 1 and Cell 5 first.")

from pipeline import runner

SESSION = runner.install_models(SESSION)
print("\\n[Ready] Models installed and verified. Proceed to Cell 7 to run the pipeline.")"""


def _build_cell7_run_code() -> str:
    return """\
#@title Cell 7 — Stage 2: Run Full Pipeline (Single or Batch Queue -> Final Export)
#@markdown Resume-safe execution: every completed chunk is saved atomically to Google Drive. In batch mode, all queued videos process sequentially and `AUTO_DISCONNECT` triggers only after the final video verifies on Drive.
if "SESSION" not in globals() or SESSION is None:
    raise RuntimeError("No active PipelineSession found. Run Cell 1, Cell 5, and Cell 6 first.")

from pipeline import runner

PIPELINE_RESULT = runner.run_pipeline(SESSION)"""


def _build_cell8_comparison_code() -> str:
    return f"""\
#@title Cell 8 — Tool 3: Before/After Visual Comparison (MP4 + Inline Contact Sheet)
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
    _last_session = SESSION.batch_sessions[-1] if getattr(SESSION, "batch_sessions", ()) else SESSION
    _before = str(_last_session.input_path)

_after = AFTER_VIDEO.strip() or "auto_latest_output"
if _after == "auto_latest_output" and "PIPELINE_RESULT" in globals() and PIPELINE_RESULT is not None:
    if hasattr(PIPELINE_RESULT, "final_output_path"):
        _after = str(PIPELINE_RESULT.final_output_path)
    elif getattr(PIPELINE_RESULT, "results", ()):
        _after = str(PIPELINE_RESULT.results[-1].final_output_path)

if not _before:
    print("[Tool 3 Skipped] Set BEFORE_VIDEO (filename or index like '1') or run Cell 5 first.")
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


def _build_cell9_audio_studio_code() -> str:
    return f"""\
#@title Cell 9 — Tool 4: Audio Studio (AC-3 -> AAC, 2-Pass EBU R128 Loudnorm & Studio FLAC/WAV Auto-Sync)
#@markdown Copies the restored video stream completely untouched (`-c:v copy` — instant, zero re-encoding!).
#@markdown Leave `VIDEO_FILE` blank to skip safely during **Run all**. Set to `"auto_latest_output"`, a filename, or index (`"1"`) to convert AC-3->AAC, run 2-pass `-14 LUFS` loudness normalization, or auto-sync a studio FLAC/WAV master.
VIDEO_FILE = "" #@param {{type:"string"}}
AUDIO_MODE = "aac_320k" #@param {_json_list(AUDIO_MODE_OPTIONS)}
NORMALIZE_LUFS = "off" #@param {_json_list(LOUDNORM_TARGET_OPTIONS)}
EXTERNAL_AUDIO = "" #@param {{type:"string"}}
AUTO_SYNC = False #@param {{type:"boolean"}}
FIX_PAL_SPEEDUP = False #@param {{type:"boolean"}}
PITCH_PRESERVING = True #@param {{type:"boolean"}}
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
        "[Tool 4 Skipped] Set VIDEO_FILE (e.g. 'auto_latest_output', filename, or '1') "
        "to convert AC-3/DTS -> AAC, run 2-pass loudnorm, or auto-sync an external studio audio track."
    )
else:
    AUDIO_TOOL_OUTPUT, AUDIO_TOOL_PROBE = runner.run_audio_tool(
        work_dir=_work_dir,
        input_video=VIDEO_FILE,
        audio_mode=AUDIO_MODE,
        external_audio=EXTERNAL_AUDIO,
        audio_delay_ms=float(AUDIO_DELAY_MS),
        output_name=OUTPUT_NAME,
        auto_sync=AUTO_SYNC,
        fix_pal_speedup=FIX_PAL_SPEEDUP,
        normalize_lufs=NORMALIZE_LUFS,
        pitch_preserving=PITCH_PRESERVING,
    )"""


def _build_cell10_checkpoints_code() -> str:
    return f"""\
#@title Cell 10 — Tool 5: Google Drive Checkpoint & Cache Manager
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
            "Run this cell first in every Colab session. It unpacks all 12 bundled `pipeline/*.py` modules, "
            "mounts Google Drive, detects your GPU (**L4 / A100 40GB / A100 80GB / H100 / G4 / T4**), "
            "and prints a numbered list of all videos in `WORK_DIR`.",
        ),
        _code_cell("cell1_bootstrap", _build_cell1_code(sources), collapsed_form=True),
        _markdown_cell(
            "cell2_header",
            "## Cell 2 (Tool 0 — Optional) — Lossless DVD (`VIDEO_TS` / `.iso`) -> MKV Extractor & Chapter Splitter\n\n"
            "Have a raw DVD `VIDEO_TS` folder or `.iso` image? Extract exact, lossless title-accurate `.mkv` files "
            "(preserving AC-3/LPCM/DTS audio and chapters without raw VOB corruption), split multi-MV Greatest Hits "
            "compilations into per-chapter `.mkv` tracks, or fix broken MPEG-2/broadcast timestamps via `-fflags +genpts -c copy`. "
            "Leave `SOURCE_PATH` blank to skip safely during **Run all**.",
        ),
        _code_cell("cell2_dvd_extractor", _build_cell2_dvd_code()),
        _markdown_cell(
            "cell3_header",
            "## Cell 3 (Tool 1 — Optional) — Source Video Inspector & 720x480 / Telecine / Interlace / Crop Fixer\n\n"
            "Recommended for **DVDs (`720x480` / `720x576`), broadcast captures (`640x486`), interlaced clips, or letterboxed video**. "
            "Run with `ACTION = \"inspect_only\"` first to view pixel geometry, multi-point `idet` telecine/interlace telemetry, "
            "`cropdetect` overscan bars, and color matrix status — then switch to `\"auto_fix_all\"` (or an explicit mode) to save a clean `<name>_prepped.mp4` on Drive.",
        ),
        _code_cell("cell3_source_inspector", _build_cell3_source_inspector_code()),
        _markdown_cell(
            "cell4_header",
            "## Cell 4 (Tool 2 — Optional) — 90s/2000s Music Video Cleanup, Cadence Diagnostic, Logo Grid & Broadcast QC\n\n"
            "Specialized analog & broadcast restoration toolbox: generate a **6-frame cadence sheet + 4-way clip** (`Raw` vs `IVTC` vs `bwdif TFF` vs `bwdif BFF`), "
            "overlay a **logo coordinate grid** for MTV/VH1/VIVA `delogo`, run **NTSC 7.5 IRE broadcast levels QC** (with waveform/vectorscope PNG), "
            "detect/trim leading & trailing **black slates**, or apply preset/custom analog cleanup (`chromashift`, `chromanr` rainbow removal, `deband`, `deblock`, `hqdn3d`, VHS bottom-bar crop). "
            "Leave `INPUT_VIDEO` blank to skip safely during **Run all**.",
        ),
        _code_cell("cell4_mv_cleanup", _build_cell4_mv_cleanup_code()),
        _markdown_cell(
            "cell5_header",
            "## Cell 5 (Stage 0) — Pipeline Configuration, 35mm Film Grain, Batch Queue & Pre-Flight Checks\n\n"
            "Configure your upscaler (**FlashVSR+** or **SeedVR2**), frame interpolator (**GIMM-VFI** or **Practical-RIFE v4.25**, or `1x` to skip), "
            "target resolution (`auto_4K` / `auto_1080p` automatically matches 4:3, 16:9, or custom cinema aspect ratios), export codec, optional luma-only **35mm film grain**, "
            "optional 2-pass **EBU R128 loudnorm**, and preview trim (`TEST_START_TIME` + `TEST_SECONDS`). Pass comma-separated videos (`\"1,2\"`) or `\"batch_all\"` in `INPUT_VIDEO` to queue multiple videos! "
            "Re-running this cell creates a brand-new `SESSION` with zero stale state.",
        ),
        _code_cell("cell5_pipeline_config", _build_cell5_config_code()),
        _markdown_cell(
            "cell6_header",
            "## Cell 6 (Stage 1) — Install Selected Models & Smoke Test\n\n"
            "Installs **only** the upscaler and interpolator chosen in Cell 5, downloads & verifies required Hugging Face checkpoints, "
            "applies all verified Colab/Python 3.13/CuPy 13+/CUDA 13 patches idempotently, and runs a quick GPU smoke test without touching Colab's PyTorch. "
            "In batch mode, models are installed once and reused across every queued video.",
        ),
        _code_cell("cell6_install_models", _build_cell6_install_code()),
        _markdown_cell(
            "cell7_header",
            "## Cell 7 (Stage 2) — Run Full Pipeline (Single Video or Batch Queue -> Final Export)\n\n"
            "Executes preview trimming (if `TEST_SECONDS > 0`), frame-accurate chunked **Stage 2 Upscaling** & **Stage 3 Interpolation** "
            "with immediate local SSD cleanup and atomic Google Drive checkpointing, **Stage 4 Final Encoding** (`h265_10bit`, `h264_compat`, or `prores_422_hq` + Rec.709 color tagging + optional 35mm film grain & loudnorm), "
            "and optional `AUTO_DISCONNECT` after Drive verification (triggered only after the entire batch finishes).",
        ),
        _code_cell("cell7_run_pipeline", _build_cell7_run_code()),
        _markdown_cell(
            "cell8_header",
            "## Cell 8 (Tool 3) — Before/After Visual Comparison (MP4 + Inline Contact Sheet)\n\n"
            "Generates a synchronized `side_by_side`, `split_wipe`, or `stacked` comparison clip plus a multi-frame PNG contact sheet saved to `WORK_DIR/comparisons/` and rendered inline right here in Colab.",
        ),
        _code_cell("cell8_comparison_tool", _build_cell8_comparison_code()),
        _markdown_cell(
            "cell9_header",
            "## Cell 9 (Tool 4) — Audio Studio: AC-3 -> AAC, 2-Pass Loudnorm & Studio FLAC/WAV Auto-Sync\n\n"
            "Instantly upgrade your restored video's audio while copying the video stream bit-for-bit (`-c:v copy`): convert DVD AC-3/DTS to browser/Drive-friendly **AAC**, "
            "apply **2-pass EBU R128 loudness normalization** (`-14` / `-16` / `-23` LUFS), or mux an external **studio FLAC/WAV** master using **FFT cross-correlation auto-sync** "
            "and optional **PAL 4.096% speed correction** (`25fps <-> 23.976fps`). Leave `VIDEO_FILE` blank to skip safely during **Run all**.",
        ),
        _code_cell("cell9_audio_studio", _build_cell9_audio_studio_code()),
        _markdown_cell(
            "cell10_header",
            "## Cell 10 (Tool 5) — Google Drive Checkpoint & Cache Manager\n\n"
            "Inspect all chunk checkpoint runs stored under `WORK_DIR/chunks/`, see how much Google Drive space they occupy, and safely delete finished runs once you have verified your final exported videos.",
        ),
        _code_cell("cell10_checkpoint_manager", _build_cell10_checkpoints_code()),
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
    assert len(code_cells) == 10, f"Expected 10 code cells, got {len(code_cells)}"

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

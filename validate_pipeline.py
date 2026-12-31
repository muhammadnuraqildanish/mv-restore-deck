#!/usr/bin/env python3
"""Comprehensive automated verification suite for the refactored video restoration pipeline (v2.1).

Verifies:
1. Notebook Schema & UX Integrity (Cells 1-10):
   - Valid Jupyter Notebook v4 JSON, Colab GPU metadata, valid #@param syntax across all
     form cells, all required form parameters & dropdown lists synced with pipeline.config /
     pipeline.dvd_tools / pipeline.mv_tools.
   - ast.parse() passes on EVERY code cell in combo_b_video_pipeline.ipynb, EVERY
     pipeline/*.py module (all 10), build_notebook.py, validate_pipeline.py, and embedded
     scripts (run_gimmvfi_clean.py, Triton smoke snippets, CuPy softsplat patch) with zero
     SyntaxWarnings.
   - True self-contained unpack test: extracts and executes ONLY Cell 1's embedded unpacker
     into a temp directory, verifies byte-for-byte parity with all 10 pipeline/*.py files,
     imports all 10 unpacked modules in a fresh isolated subprocess with torch/google/numpy/PIL
     blocked, and verifies `python -W error -m pipeline.dvd_tools --help`.
2. Multi-GPU Profile Tests (mocked HardwareInfo):
   - L4, A100 40GB, A100 80GB, Colab G4 (RTX PRO 6000 Blackwell 96GB SM 12.0), T4, Generic.
3. 720x480 Debacle & Media Tools Tests (mocked ffprobe/ffmpeg outputs):
   - NTSC DVD 720x480 4:3 (SAR 8:9 & 10:11) hard telecine + overscan crop, Anamorphic 16:9
     DVD, PAL DVD 720x576, broadcast 640x486 MOV, true interlaced TFF/BFF, progressive 1080p,
     letterboxed 16:9 inside 4:3, auto_1080p/auto_4K div-by-128 canvas, Drive file resolver
     with typo suggestions, timestamps, comparison filtergraphs, and atomic Drive copy.
4. Upstream Patch, CLI Flag, Chunking, Export & Audio Regression Checks:
   - FlashVSR+, SeedVR2, GIMM-VFI (all 5 idempotent patches + CUDA 13 CCCL), Practical-RIFE
     v4.25, compute_segment_times(), export formats, audio modes, and runner guardrails.
5. README.md Code Review Audit:
   - Verifies README.md matches real Cells 1-10, every #@param control, presets, models, GPU
     table, v2.0 archive links, and parses every `python -m pipeline.dvd_tools` CLI example
     through the real argparse CLI parser.
6. Frozen v2.0 Release Archive Integrity:
   - Verifies combo_b_video_pipeline_v2.0.ipynb and saved_versions/v2.0/ are complete,
     byte-identical, free of __pycache__, and pass saved_versions/v2.0/validate_pipeline.py.
7. Phase 2 DVD / VIDEO_TS Tools (`pipeline/dvd_tools.py`):
   - Source normalization, lsdvd XML parser, MakeMKV robot parser, pure-Python binary IFO
     parser, OGM chapters, mocked extraction backends (MakeMKV, mplayer+mkvmerge, dvdvideo),
     chapter splitting (mkvmerge & FFmpeg fallback), timestamp remuxing, and CLI.
8. Phase 2 90s/2000s MV Restoration, Film Grain, Studio Audio Sync & Batch Queue:
   - Luma-only 35mm film grain (placed strictly after Lanczos scale), 4-way cadence diagnostic,
     all 6 MV cleanup presets & verified FFmpeg 4.4-7.x filters (chromashift, chromanr, deband,
     deblock, hqdn3d, 7.5 IRE lutyuv, strictly clamped delogo), broadcast signalstats QC,
     blackdetect slate trimming, 2-pass EBU R128 loudnorm (-ar 48000, -inf guard), FFT audio
     cross-correlation sync (+offset / -offset / PAL 4.096% speedup + lazy numpy guard), and
     multi-video batch queue mode.

Run:
    python f:\\Upscale\\Colab\\validate_pipeline.py
"""

from __future__ import annotations

import ast
import cmath
import io
import json
import math
import os
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import warnings
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent
PIPELINE_DIR = REPO_ROOT / "pipeline"
NOTEBOOK_PATH = REPO_ROOT / "combo_b_video_pipeline.ipynb"
V20_NOTEBOOK_PATH = REPO_ROOT / "combo_b_video_pipeline_v2.0.ipynb"
V20_ARCHIVE_DIR = REPO_ROOT / "saved_versions" / "v2.0"
V21_NOTEBOOK_PATH = REPO_ROOT / "combo_b_video_pipeline_v2.1.ipynb"
V21_ARCHIVE_DIR = REPO_ROOT / "saved_versions" / "v2.1"
COLAB_API_LAUNCHER_PATH = REPO_ROOT / "colab_api_run.py"
COLAB_API_GUI_LAUNCHER_PATH = REPO_ROOT / "colab_api_gui.py"
WEB_GUI_DIR = REPO_ROOT / "web_gui"
BUILD_SCRIPT_PATH = REPO_ROOT / "build_notebook.py"
BUILD_EXECUTABLES_PATH = REPO_ROOT / "build_executables.py"
README_PATH = REPO_ROOT / "README.md"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


# ---------------------------------------------------------------------------
# Helpers for Mocked Hardware, FFprobe/FFmpeg Payloads & Syntax Checks
# ---------------------------------------------------------------------------


def assert_parses_no_syntax_warnings(test: unittest.TestCase, source: str, filename: str) -> ast.AST:
    """Parse ``source`` with ``ast.parse`` and fail if any ``SyntaxWarning`` is emitted."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", SyntaxWarning)
        tree = ast.parse(source, filename=filename)
    syntax_warns = [w for w in caught if issubclass(w.category, SyntaxWarning)]
    test.assertEqual(
        syntax_warns,
        [],
        f"SyntaxWarning(s) in {filename}: {[str(w.message) for w in syntax_warns]}",
    )
    return tree


def parse_colab_param_lines(code_source: str) -> dict[str, tuple[object, list | None, str | None]]:
    """Parse Colab ``VAR = <literal> #@param ...`` lines into ``{var: (default, options, type_tag)}``."""
    param_re = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*#@param\s+(.+)$")
    type_re = re.compile(r'^\{type:"(string|boolean|integer|number|raw)"\}$')
    raw_list_re = re.compile(r'^(\[.+\])\s+\{type:"raw"\}$')
    results: dict[str, tuple[object, list | None, str | None]] = {}

    for line_no, raw_line in enumerate(code_source.splitlines(), start=1):
        if "#@param" not in raw_line:
            continue
        m = param_re.match(raw_line.strip())
        if not m:
            raise AssertionError(f"Malformed #@param syntax on line {line_no}: {raw_line!r}")
        var_name, default_expr, spec = m.group(1), m.group(2), m.group(3).strip()
        default_val = ast.literal_eval(default_expr)

        m_type = type_re.match(spec)
        if m_type:
            results[var_name] = (default_val, None, m_type.group(1))
            continue

        m_raw_list = raw_list_re.match(spec)
        if m_raw_list:
            options = json.loads(m_raw_list.group(1))
            if not isinstance(options, list) or not options:
                raise AssertionError(f"Empty/invalid raw #@param list for {var_name}: {spec!r}")
            results[var_name] = (default_val, options, "raw")
            continue

        if spec.startswith("[") and spec.endswith("]"):
            options = json.loads(spec)
            if not isinstance(options, list) or not options:
                raise AssertionError(f"Empty/invalid #@param dropdown list for {var_name}: {spec!r}")
            results[var_name] = (default_val, options, None)
            continue

        raise AssertionError(f"Unrecognized Colab #@param spec for {var_name}: {spec!r}")

    return results


def make_hw(
    gpu_name: str,
    vram_gb: float,
    sm_major: int,
    sm_minor: int,
    ram_gb: float,
    *,
    cuda_version: str = "13.0",
    torch_version: str = "2.14.1+cu130",
    cpu_count: int = 12,
):
    from pipeline.gpu import HardwareInfo

    return HardwareInfo(
        gpu_name=gpu_name,
        vram_gb=vram_gb,
        sm_major=sm_major,
        sm_minor=sm_minor,
        ram_gb=ram_gb,
        cpu_count=cpu_count,
        torch_version=torch_version,
        cuda_version=cuda_version,
        python_version="3.13.2",
        cuda_available=True,
    )


def make_ffprobe_json(
    width: int,
    height: int,
    *,
    sar: str = "1:1",
    dar: str = "",
    avg_fps: str = "30000/1001",
    r_fps: str | None = None,
    duration: str = "180.0",
    nb_frames: str | None = None,
    codec: str = "mpeg2video",
    pix_fmt: str = "yuv420p",
    field_order: str = "tt",
    color_space: str = "unknown",
    audio_codec: str | None = "ac3",
    audio_channels: int = 2,
    size_bytes: int = 50_000_000,
) -> dict:
    v_stream: dict = {
        "index": 0,
        "codec_type": "video",
        "codec_name": codec,
        "width": width,
        "height": height,
        "sample_aspect_ratio": sar,
        "avg_frame_rate": avg_fps,
        "r_frame_rate": r_fps or avg_fps,
        "duration": duration,
        "pix_fmt": pix_fmt,
        "field_order": field_order,
    }
    if dar:
        v_stream["display_aspect_ratio"] = dar
    if nb_frames is not None:
        v_stream["nb_frames"] = nb_frames
    if color_space and color_space != "unknown":
        v_stream["color_space"] = color_space

    streams = [v_stream]
    if audio_codec:
        streams.append(
            {
                "index": 1,
                "codec_type": "audio",
                "codec_name": audio_codec,
                "channels": audio_channels,
                "sample_rate": "48000",
                "bit_rate": "192000",
            }
        )
    return {
        "streams": streams,
        "format": {"duration": duration, "size": str(size_bytes)},
    }


def make_idet_crop_stderr(
    *,
    rep_neither: int = 420,
    rep_top: int = 69,
    rep_bottom: int = 71,
    single_tff: int = 561,
    single_bff: int = 0,
    single_prog: int = 0,
    single_und: int = 0,
    multi_tff: int = 561,
    multi_bff: int = 0,
    multi_prog: int = 0,
    multi_und: int = 0,
    crop_str: str = "704:480:10:0",
    crop_repeats: int = 20,
) -> str:
    lines = [
        f"[Parsed_cropdetect_1 @ 0x1] x1:10 x2:713 y1:0 y2:479 w:704 h:480 x:10 y:0 pts:100 t:0.1 crop={crop_str}"
        for _ in range(crop_repeats)
    ]
    lines.extend(
        [
            f"[Parsed_idet_0 @ 0x1] Repeated Fields: Neither: {rep_neither} Top: {rep_top} Bottom: {rep_bottom}",
            f"[Parsed_idet_0 @ 0x1] Single frame detection: TFF: {single_tff} BFF: {single_bff} Progressive: {single_prog} Undetermined: {single_und}",
            f"[Parsed_idet_0 @ 0x1] Multi frame detection: TFF: {multi_tff} BFF: {multi_bff} Progressive: {multi_prog} Undetermined: {multi_und}",
        ]
    )
    return "\n".join(lines)


def build_synthetic_dvd_ifos(video_ts_dir: Path) -> None:
    """Create minimal spec-valid binary VIDEO_TS.IFO + VTS_01_0.IFO files for offline IFO tests."""
    video_ts_dir.mkdir(parents=True, exist_ok=True)

    # VTS_01_0.IFO: 2 sectors (4096 bytes), PGCIT at sector 1 (offset 2048)
    vts = bytearray(4096)
    vts[0:12] = b"DVDVIDEO-VTS"
    struct.pack_into(">I", vts, 0xCC, 1)  # VTS_PGCI sector = 1
    # Video attr: NTSC (0<<12), 4:3 (0<<10), 720x480 (0<<3)
    struct.pack_into(">H", vts, 0x200, 0x0000)
    # 2 audio tracks: AC-3 2ch en, LPCM 2ch en
    struct.pack_into(">H", vts, 0x202, 2)
    # Track 0: coding=0 (ac3), lang_type=1 (0x04), channels=2 (1), lang='en'
    vts[0x204:0x208] = bytes([0x04, 0x01, ord("e"), ord("n")])
    # Track 1: coding=4 (pcm -> 4<<5=0x80), lang_type=1 (0x04), channels=2 (1), lang='en'
    vts[0x20C:0x210] = bytes([0x84, 0x01, ord("e"), ord("n")])

    # PGCIT at offset 2048: 2 PGCs
    pgcit = 2048
    struct.pack_into(">H", vts, pgcit, 2)
    # SRP 0 -> PGC at rel 32 (4 min 15 sec = 255s, 3 chapters, NTSC 29.97 fps_code=3 -> 0xC0)
    struct.pack_into(">I", vts, pgcit + 8 + 4, 32)
    # SRP 1 -> PGC at rel 64 (3 min 30 sec = 210s, 2 chapters, NTSC 29.97)
    struct.pack_into(">I", vts, pgcit + 16 + 4, 64)

    vts[pgcit + 32 + 2] = 3  # 3 chapters
    vts[pgcit + 32 + 4 : pgcit + 32 + 8] = bytes([0x00, 0x04, 0x15, 0xC0])
    vts[pgcit + 64 + 2] = 2  # 2 chapters
    vts[pgcit + 64 + 4 : pgcit + 64 + 8] = bytes([0x00, 0x03, 0x30, 0xC0])
    (video_ts_dir / "VTS_01_0.IFO").write_bytes(bytes(vts))

    # VIDEO_TS.IFO: 2 sectors (4096 bytes), TT_SRPT at sector 1 (offset 2048)
    vmg = bytearray(4096)
    vmg[0:12] = b"DVDVIDEO-VMG"
    struct.pack_into(">I", vmg, 0xC4, 1)  # TT_SRPT sector = 1
    tt = 2048
    struct.pack_into(">H", vmg, tt, 2)  # 2 global titles
    # Title 1 -> 3 chapters, VTS 1, VTS_TTN 1
    struct.pack_into(">H", vmg, tt + 8 + 2, 3)
    vmg[tt + 8 + 6] = 1
    vmg[tt + 8 + 7] = 1
    # Title 2 -> 2 chapters, VTS 1, VTS_TTN 2
    struct.pack_into(">H", vmg, tt + 20 + 2, 2)
    vmg[tt + 20 + 6] = 1
    vmg[tt + 20 + 7] = 2
    (video_ts_dir / "VIDEO_TS.IFO").write_bytes(bytes(vmg))


def _make_stdlib_numpy_shim() -> types.ModuleType:
    """Minimal pure-stdlib Cooley-Tukey FFT shim so correlate_audio_arrays runs without numpy."""

    def _fft_radix2(vals: list[complex], inverse: bool = False) -> list[complex]:
        n = len(vals)
        if n <= 1:
            return list(vals)
        even = _fft_radix2(vals[0::2], inverse=inverse)
        odd = _fft_radix2(vals[1::2], inverse=inverse)
        sign = 2.0 * math.pi / n if inverse else -2.0 * math.pi / n
        out = [0j] * n
        for k in range(n // 2):
            tw = cmath.exp(complex(0.0, sign * k)) * odd[k]
            out[k] = even[k] + tw
            out[k + n // 2] = even[k] - tw
        return out

    class _Arr:
        def __init__(self, data):
            self._data = list(data)

        @property
        def size(self) -> int:
            return len(self._data)

        def ravel(self):
            return self

        def __len__(self) -> int:
            return len(self._data)

        def __iter__(self):
            return iter(self._data)

        def __getitem__(self, item):
            if isinstance(item, slice):
                return _Arr(self._data[item])
            return self._data[item]

        def __sub__(self, other):
            if isinstance(other, _Arr):
                return _Arr([a - b for a, b in zip(self._data, other._data)])
            return _Arr([a - other for a in self._data])

        def __add__(self, other):
            if isinstance(other, _Arr):
                return _Arr([a + b for a, b in zip(self._data, other._data)])
            return _Arr([a + other for a in self._data])

        def __mul__(self, other):
            if isinstance(other, _Arr):
                return _Arr([a * b for a, b in zip(self._data, other._data)])
            return _Arr([a * other for a in self._data])

        def __truediv__(self, other):
            if isinstance(other, _Arr):
                return _Arr([a / b for a, b in zip(self._data, other._data)])
            return _Arr([a / other for a in self._data])

    mod = types.ModuleType("numpy")
    mod.float64 = float  # type: ignore[attr-defined]
    mod.float32 = float  # type: ignore[attr-defined]
    mod.asarray = lambda x, dtype=None: _Arr([float(v) for v in x])  # type: ignore[attr-defined]
    mod.mean = lambda a: sum(a._data) / len(a._data)  # type: ignore[attr-defined]

    def _std(a: _Arr) -> float:
        m = sum(a._data) / len(a._data)
        return math.sqrt(sum((v - m) ** 2 for v in a._data) / len(a._data))

    mod.std = _std  # type: ignore[attr-defined]
    mod.conj = lambda a: _Arr([complex(v).conjugate() for v in a._data])  # type: ignore[attr-defined]
    mod.abs = lambda a: _Arr([abs(v) for v in a._data])  # type: ignore[attr-defined]
    mod.power = lambda a, p: _Arr([v ** p for v in a._data])  # type: ignore[attr-defined]
    mod.argmax = lambda a: max(range(len(a._data)), key=lambda i: a._data[i])  # type: ignore[attr-defined]
    mod.concatenate = lambda arrs: _Arr([v for a in arrs for v in a._data])  # type: ignore[attr-defined]

    def _linspace(start: float, stop: float, num: int, endpoint: bool = True) -> _Arr:
        if num <= 1:
            return _Arr([start] * num)
        denom = (num - 1) if endpoint else num
        step = (stop - start) / denom
        return _Arr([start + i * step for i in range(num)])

    def _interp(x_new: _Arr, x_old: _Arr, y_old: _Arr) -> _Arr:
        xo = x_old._data
        yo = y_old._data
        out = []
        j = 0
        n = len(xo)
        for x in x_new._data:
            if x <= xo[0]:
                out.append(yo[0])
                continue
            if x >= xo[-1]:
                out.append(yo[-1])
                continue
            while j + 1 < n and xo[j + 1] < x:
                j += 1
            t = (x - xo[j]) / max(1e-12, xo[j + 1] - xo[j])
            out.append(yo[j] * (1.0 - t) + yo[j + 1] * t)
        return _Arr(out)

    mod.linspace = _linspace  # type: ignore[attr-defined]
    mod.interp = _interp  # type: ignore[attr-defined]

    fft_mod = types.ModuleType("numpy.fft")

    def _rfft(a: _Arr, n: int) -> _Arr:
        padded = [complex(v) for v in a._data[:n]] + [0j] * max(0, n - len(a._data))
        spec = _fft_radix2(padded, inverse=False)
        return _Arr(spec[: n // 2 + 1])

    def _irfft(a: _Arr, n: int) -> _Arr:
        half = list(a._data)
        full = half + [half[k].conjugate() for k in range(n - len(half), 0, -1)]
        time_dom = _fft_radix2(full, inverse=True)
        return _Arr([v.real / n for v in time_dom])

    fft_mod.rfft = _rfft  # type: ignore[attr-defined]
    fft_mod.irfft = _irfft  # type: ignore[attr-defined]
    mod.fft = fft_mod  # type: ignore[attr-defined]
    return mod


# ---------------------------------------------------------------------------
# Suite 1: Notebook Schema, UX, AST Cleanliness & Self-Contained Unpack Test
# ---------------------------------------------------------------------------


class TestNotebookAndPackaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.nb_raw = NOTEBOOK_PATH.read_text(encoding="utf-8")
        cls.nb = json.loads(cls.nb_raw)
        cls.code_cells = [c for c in cls.nb["cells"] if c["cell_type"] == "code"]
        cls.md_cells = [c for c in cls.nb["cells"] if c["cell_type"] == "markdown"]

    def test_notebook_v4_schema_and_colab_metadata(self) -> None:
        self.assertEqual(self.nb.get("nbformat"), 4)
        self.assertGreaterEqual(self.nb.get("nbformat_minor", -1), 0)
        self.assertEqual(len(self.code_cells), 10, "Expected 10 guided code cells (Cells 1-10)")
        self.assertGreaterEqual(len(self.md_cells), 10)

        meta = self.nb.get("metadata", {})
        self.assertEqual(meta.get("accelerator"), "GPU")
        self.assertIn("colab", meta)
        self.assertNotEqual(meta["colab"].get("gpuType"), "L4")
        self.assertEqual(meta.get("kernelspec", {}).get("language"), "python")

        # Cell 1 must be collapsed behind Colab form view
        self.assertEqual(self.code_cells[0].get("metadata", {}).get("cellView"), "form")

        # Every user-facing cell after Cell 1 must stay clean & concise (calling pipeline.runner)
        for idx, cell in enumerate(self.code_cells[1:], start=2):
            src = "".join(cell["source"])
            lines = src.splitlines()
            self.assertLessEqual(
                len(lines),
                85,
                f"Code Cell {idx} should stay concise/user-friendly, found {len(lines)} lines",
            )
            self.assertIn("from pipeline import runner", src, f"Code Cell {idx} must delegate to pipeline.runner")
            self.assertTrue(
                lines[0].startswith("#@title "),
                f"Code Cell {idx} must begin with a #@title header",
            )

    def test_colab_param_syntax_and_required_form_controls(self) -> None:
        from pipeline import config as cfg_mod
        from pipeline import dvd_tools as dvd_mod
        from pipeline import mv_tools as mv_mod

        all_params_by_cell: list[dict[str, tuple[object, list | None, str | None]]] = []
        for idx, cell in enumerate(self.code_cells, start=1):
            src = "".join(cell["source"])
            parsed = parse_colab_param_lines(src)
            for var_name, (default_val, options, type_tag) in parsed.items():
                if options is not None:
                    self.assertIn(
                        default_val,
                        options,
                        f"Cell {idx} param {var_name}={default_val!r} not in options {options!r}",
                    )
                if type_tag == "string":
                    self.assertIsInstance(default_val, str)
                elif type_tag == "boolean":
                    self.assertIsInstance(default_val, bool)
                elif type_tag == "integer":
                    self.assertIsInstance(default_val, int)
                    self.assertNotIsInstance(default_val, bool)
                elif type_tag == "number":
                    self.assertIsInstance(default_val, (int, float))
                    self.assertNotIsInstance(default_val, bool)
            all_params_by_cell.append(parsed)

        # Cell 1: Bootstrap & GPU Check
        c1 = all_params_by_cell[0]
        self.assertTrue({"WORK_DIR", "GPU_PROFILE", "MOUNT_DRIVE"}.issubset(c1))
        self.assertEqual(tuple(c1["GPU_PROFILE"][1]), cfg_mod.GPU_PROFILE_OPTIONS)

        # Cell 2: Tool 0 (DVD / VIDEO_TS -> MKV Extractor) — Run-all safe default
        c2 = all_params_by_cell[1]
        self.assertTrue(
            {
                "SOURCE_PATH", "ACTION", "TITLES", "MIN_DURATION_SEC",
                "MIN_CHAPTER_SEC", "DVD_BACKEND", "AUDIO_TRACK_INDEX", "OUTPUT_SUBDIR",
            }.issubset(c2)
        )
        self.assertEqual(c2["SOURCE_PATH"][0], "", "Cell 2 SOURCE_PATH must default blank for Run-all safety")
        self.assertEqual(tuple(c2["DVD_BACKEND"][1]), dvd_mod.DVD_BACKENDS)

        # Cell 3: Tool 1 (720x480 Inspector & Pre-Processor)
        c3 = all_params_by_cell[2]
        self.assertTrue(
            {"INPUT_VIDEO", "ACTION", "MANUAL_CROP", "FIX_COLOR_601_TO_709", "LIGHT_DEBLOCK"}.issubset(c3)
        )
        for req_action in (
            "inspect_only",
            "auto_fix_all",
            "ivtc_tff",
            "ivtc_bff",
            "deinterlace_tff_2x",
            "deinterlace_bff_2x",
            "crop_square_only",
        ):
            self.assertIn(req_action, c3["ACTION"][1])

        # Cell 4: Tool 2 (90s/2000s MV Cleanup & Diagnostics) — Run-all safe default
        c4 = all_params_by_cell[3]
        self.assertTrue(
            {
                "INPUT_VIDEO", "ACTION", "MV_PRESET", "VHS_BOTTOM_CROP_PX", "SIDE_OVERSCAN_CROP_PX",
                "CHROMA_SHIFT_X", "CHROMA_SHIFT_Y", "FIX_RAINBOW", "DEBAND", "DEBLOCK",
                "DENOISE_STRENGTH", "DELOGO_RECT", "FIX_BROADCAST_LEVELS", "FIX_COLOR_601_TO_709",
                "DIAGNOSTIC_TIMESTAMP", "CREATE_4WAY_CLIP", "GRID_STEP", "MIN_BLACK_SEC", "LOSSLESS_TRIM",
            }.issubset(c4)
        )
        self.assertEqual(c4["INPUT_VIDEO"][0], "", "Cell 4 INPUT_VIDEO must default blank for Run-all safety")
        self.assertEqual(tuple(c4["MV_PRESET"][1]), mv_mod.MV_CLEANUP_PRESET_OPTIONS)
        self.assertEqual(tuple(c4["DEBLOCK"][1]), mv_mod.DEBLOCK_OPTIONS)
        self.assertEqual(tuple(c4["DENOISE_STRENGTH"][1]), mv_mod.DENOISE_STRENGTH_OPTIONS)
        self.assertEqual(tuple(c4["FIX_BROADCAST_LEVELS"][1]), mv_mod.BROADCAST_LEVEL_MODES)

        # Cell 5: Stage 0 Pipeline Configuration (20 params incl. FILM_GRAIN & NORMALIZE_LUFS)
        c5 = all_params_by_cell[4]
        required_c5 = {
            "QUALITY_PRESET": cfg_mod.QUALITY_PRESET_OPTIONS,
            "TARGET_RES": cfg_mod.TARGET_RES_OPTIONS,
            "GPU_PROFILE": cfg_mod.GPU_PROFILE_OPTIONS,
            "UPSCALER_ENGINE": cfg_mod.UPSCALER_ENGINE_OPTIONS,
            "VSR_MODE": cfg_mod.VSR_MODE_OPTIONS,
            "TEMPORAL_COMPRESSION": cfg_mod.TEMPORAL_COMPRESSION_OPTIONS,
            "SEEDVR2_MODEL": cfg_mod.SEEDVR2_ALLOWED_MODELS,
            "SEEDVR2_COLOR_CORRECTION": cfg_mod.SEEDVR2_COLOR_CORRECTION_OPTIONS,
            "INTERP_ENGINE": cfg_mod.INTERP_ENGINE_OPTIONS,
            "INTERP_MULTI": cfg_mod.INTERP_MULTI_OPTIONS,
            "EXPORT_FORMAT": cfg_mod.EXPORT_FORMAT_OPTIONS,
            "FILM_GRAIN": cfg_mod.FILM_GRAIN_OPTIONS,
            "AUDIO_MODE": cfg_mod.AUDIO_MODE_OPTIONS,
        }
        for var_name, expected_opts in required_c5.items():
            self.assertIn(var_name, c5, f"Cell 5 missing #@param {var_name}")
            self.assertEqual(tuple(c5[var_name][1]), expected_opts, f"Cell 5 {var_name} options drifted from config.py")
        for var_name in (
            "INPUT_VIDEO",
            "USE_DEINTERLACE",
            "NORMALIZE_LUFS",
            "TEST_START_TIME",
            "TEST_SECONDS",
            "CHUNK_SECONDS",
            "AUTO_DISCONNECT",
        ):
            self.assertIn(var_name, c5, f"Cell 5 missing #@param {var_name}")

        # Cell 8: Tool 3 (Before/After Comparison)
        c8 = all_params_by_cell[7]
        self.assertTrue(
            {"BEFORE_VIDEO", "AFTER_VIDEO", "COMPARE_MODE", "START_TIME", "SAMPLE_SECONDS", "LABEL_LEFT", "LABEL_RIGHT"}.issubset(c8)
        )
        self.assertEqual(set(c8["COMPARE_MODE"][1]), {"side_by_side", "split_wipe", "stacked"})

        # Cell 9: Tool 4 (Audio Studio: AAC, Loudnorm, Studio FLAC Auto-Sync) — Run-all safe default
        c9 = all_params_by_cell[8]
        self.assertTrue(
            {
                "VIDEO_FILE", "AUDIO_MODE", "NORMALIZE_LUFS", "EXTERNAL_AUDIO",
                "AUTO_SYNC", "FIX_PAL_SPEEDUP", "PITCH_PRESERVING", "AUDIO_DELAY_MS", "OUTPUT_NAME",
            }.issubset(c9)
        )
        self.assertEqual(c9["VIDEO_FILE"][0], "", "Cell 9 VIDEO_FILE must default blank for Run-all safety")
        self.assertEqual(tuple(c9["AUDIO_MODE"][1]), cfg_mod.AUDIO_MODE_OPTIONS)

        # Cell 10: Tool 5 (Drive Checkpoint & Cache Manager)
        c10 = all_params_by_cell[9]
        self.assertTrue({"ACTION", "TARGET_RUN_ID", "CONFIRM_DELETE"}.issubset(c10))
        self.assertEqual(c10["CONFIRM_DELETE"][0], False, "Cell 10 CONFIRM_DELETE must default to False for Run-all safety")

    def test_ast_parse_zero_syntax_warnings_everywhere(self) -> None:
        from pipeline import colab_api as capi_mod
        from pipeline import interpolators as interp_mod
        from pipeline import upscalers as up_mod

        for idx, cell in enumerate(self.code_cells, start=1):
            assert_parses_no_syntax_warnings(self, "".join(cell["source"]), f"notebook_cell_{idx}.py")

        py_files = sorted(PIPELINE_DIR.glob("*.py"))
        self.assertEqual(len(py_files), 12, f"Expected 12 pipeline/*.py modules, found {[p.name for p in py_files]}")
        for py_path in py_files + [
            BUILD_SCRIPT_PATH,
            BUILD_EXECUTABLES_PATH,
            COLAB_API_LAUNCHER_PATH,
            COLAB_API_GUI_LAUNCHER_PATH,
            Path(__file__),
        ]:
            assert_parses_no_syntax_warnings(self, py_path.read_text(encoding="utf-8"), str(py_path))

        assert_parses_no_syntax_warnings(self, interp_mod.CLEAN_GIMMVFI_RUNNER, "run_gimmvfi_clean.py")
        assert_parses_no_syntax_warnings(self, interp_mod._SOFTSPLAT_PATCHED_CUDA_LAUNCH, "softsplat_patch.py")
        assert_parses_no_syntax_warnings(self, up_mod._FLASHVSR_TRITON_LIVE_SMOKE_SNIPPET, "flashvsr_triton_smoke.py")
        assert_parses_no_syntax_warnings(self, up_mod._FLASHVSR_TRITON_IMPORT_SNIPPET, "flashvsr_triton_import.py")
        assert_parses_no_syntax_warnings(self, capi_mod.generate_remote_driver_script(), "video_pipeline_remote_driver.py")

    def test_self_contained_cell1_unpack_and_fresh_subprocess_import(self) -> None:
        """Extract & execute ONLY Cell 1's unpacker into a temp dir, verify byte parity for all 12
        modules, and import all 12 in an isolated subprocess with torch/google/numpy/PIL blocked."""
        cell1_src = "".join(self.code_cells[0]["source"])
        ns: dict = {"__name__": "unpack_verification_only"}
        exec(compile(cell1_src, "cell1_bootstrap.py", "exec"), ns)
        self.assertIn("PIPELINE_SOURCES", ns)
        self.assertIn("unpack_pipeline", ns)

        with tempfile.TemporaryDirectory() as td:
            unpacked_pkg = ns["unpack_pipeline"](td)
            self.assertEqual(unpacked_pkg, Path(td) / "pipeline")

            disk_files = sorted(p.name for p in PIPELINE_DIR.glob("*.py"))
            unpacked_files = sorted(p.name for p in unpacked_pkg.glob("*.py"))
            self.assertEqual(len(disk_files), 12)
            self.assertEqual(unpacked_files, disk_files)
            for fname in disk_files:
                self.assertEqual(
                    (unpacked_pkg / fname).read_bytes(),
                    (PIPELINE_DIR / fname).read_bytes(),
                    f"Byte-for-byte mismatch for unpacked pipeline/{fname}",
                )

            probe_script = f"""
import importlib, sys
from pathlib import Path

class _BlockOptionalDeps:
    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split(".", 1)[0]
        if root in ("torch", "google", "numpy", "PIL", "requests", "websocket"):
            raise ImportError(f"Blocked optional runtime dependency {{fullname!r}} in unpack test")
        return None

sys.meta_path.insert(0, _BlockOptionalDeps())
sys.path.insert(0, {str(Path(td))!r})

modules = [
    "pipeline",
    "pipeline.config",
    "pipeline.gpu",
    "pipeline.media_tools",
    "pipeline.dvd_tools",
    "pipeline.mv_tools",
    "pipeline.colab_api",
    "pipeline.web_gui",
    "pipeline.upscalers",
    "pipeline.interpolators",
    "pipeline.encoding",
    "pipeline.runner",
]
for mod_name in modules:
    mod = importlib.import_module(mod_name)
    mod_file = Path(mod.__file__).resolve()
    assert str(mod_file).startswith(str(Path({str(Path(td))!r}).resolve())), f"Wrong import origin: {{mod_file}}"

import pipeline
assert pipeline.__version__ == "2.2.0"
assert pipeline.build_film_grain_filter("subtle_35mm") == "noise=c0s=4:c0f=t+u"
from pipeline.config import PipelineConfig
from pipeline.gpu import HardwareInfo, resolve_gpu_plan
cfg = PipelineConfig(target_res="auto_4K", upscaler_engine="seedvr2", film_grain="subtle_35mm")
hw = HardwareInfo("NVIDIA RTX PRO 6000 Blackwell Server Edition", 95.6, 12, 0, 176.5)
plan = resolve_gpu_plan(cfg, hw)
assert plan.profile_name == "G4" and plan.seedvr2.blocks_to_swap == 0
print("UNPACK_ISOLATED_IMPORT_OK", len(modules))
"""
            proc = subprocess.run(
                [sys.executable, "-I", "-W", "error", "-c", probe_script],
                cwd=td,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Isolated unpacked import failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("UNPACK_ISOLATED_IMPORT_OK 12", proc.stdout)

            # Confirm standalone `python -W error -m pipeline.dvd_tools --help` works from unpacked dir
            cli_proc = subprocess.run(
                [sys.executable, "-W", "error", "-m", "pipeline.dvd_tools", "--help"],
                cwd=td,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(
                cli_proc.returncode,
                0,
                f"Unpacked dvd_tools CLI failed:\nSTDOUT:\n{cli_proc.stdout}\nSTDERR:\n{cli_proc.stderr}",
            )
            gui_proc = subprocess.run(
                [sys.executable, "-W", "error", "-m", "pipeline.web_gui", "--help"],
                cwd=td,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(
                gui_proc.returncode,
                0,
                f"Unpacked web_gui CLI failed:\nSTDOUT:\n{gui_proc.stdout}\nSTDERR:\n{gui_proc.stderr}",
            )
            self.assertIn("split-chapters", cli_proc.stdout)

            # Confirm standalone `python -W error -m pipeline.colab_api --help` works from unpacked dir
            capi_proc = subprocess.run(
                [sys.executable, "-W", "error", "-m", "pipeline.colab_api", "--help"],
                cwd=td,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(
                capi_proc.returncode,
                0,
                f"Unpacked colab_api CLI failed:\nSTDOUT:\n{capi_proc.stdout}\nSTDERR:\n{capi_proc.stderr}",
            )
            self.assertIn("acquire", capi_proc.stdout)

    def test_notebook_in_sync_with_build_notebook_generator(self) -> None:
        import build_notebook

        rebuilt_nb, rebuilt_sources = build_notebook.build_notebook_dict(PIPELINE_DIR)
        build_notebook.verify_generated_notebook(rebuilt_nb, rebuilt_sources)
        self.assertEqual(
            rebuilt_nb,
            self.nb,
            "combo_b_video_pipeline.ipynb is out of sync with build_notebook.py / pipeline/*.py; re-run build_notebook.py",
        )


# ---------------------------------------------------------------------------
# Suite 2: Multi-GPU Hardware Profiles & Execution Planning
# ---------------------------------------------------------------------------


class TestMultiGpuProfiles(unittest.TestCase):
    def setUp(self) -> None:
        from pipeline.config import (
            SEEDVR2_ALLOWED_MODELS,
            SEEDVR2_FP16_MODELS,
            PipelineConfig,
            compute_resolution_profile,
        )
        from pipeline.gpu import classify_gpu_profile, format_hardware_report, resolve_gpu_plan

        self.PipelineConfig = PipelineConfig
        self.SEEDVR2_ALLOWED_MODELS = SEEDVR2_ALLOWED_MODELS
        self.SEEDVR2_FP16_MODELS = SEEDVR2_FP16_MODELS
        self.compute_resolution_profile = compute_resolution_profile
        self.classify_gpu_profile = classify_gpu_profile
        self.resolve_gpu_plan = resolve_gpu_plan
        self.format_hardware_report = format_hardware_report

        self.hw_l4 = make_hw("NVIDIA L4", 22.0, 8, 9, 53.0)
        self.hw_a100_40 = make_hw("NVIDIA A100-SXM4-40GB", 39.6, 8, 0, 83.5)
        self.hw_a100_80 = make_hw("NVIDIA A100-SXM4-80GB", 79.2, 8, 0, 167.0)
        self.hw_h100 = make_hw("NVIDIA H100 80GB HBM3", 79.2, 9, 0, 180.0, cpu_count=26)
        self.hw_g4 = make_hw(
            "NVIDIA RTX PRO 6000 Blackwell Server Edition", 95.6, 12, 0, 176.5, cpu_count=48
        )
        self.hw_t4 = make_hw("Tesla T4", 14.7, 7, 5, 12.7)
        self.hw_unknown_high = make_hw("NVIDIA H200 SXM", 141.0, 9, 0, 200.0)
        self.hw_unknown_low = make_hw("NVIDIA GeForce RTX 3060", 12.0, 8, 6, 32.0)

    def test_gpu_classification_all_targets(self) -> None:
        self.assertEqual(self.classify_gpu_profile(self.hw_l4)[0], "L4")
        self.assertEqual(self.classify_gpu_profile(self.hw_a100_40)[0], "A100_40GB")
        self.assertEqual(self.classify_gpu_profile(self.hw_a100_80)[0], "A100_80GB")
        self.assertEqual(self.classify_gpu_profile(self.hw_h100), ("H100", "Hopper (SM 9.0)"))
        self.assertEqual(self.classify_gpu_profile(self.hw_g4)[0], "G4")
        self.assertEqual(self.classify_gpu_profile(self.hw_t4)[0], "T4")
        self.assertEqual(self.classify_gpu_profile(self.hw_unknown_low)[0], "GENERIC")
        self.assertTrue(self.hw_g4.is_blackwell)
        self.assertFalse(self.hw_l4.is_blackwell)
        cfg_h100 = self.PipelineConfig(
            target_res="4K",
            upscaler_engine="seedvr2",
            seedvr2_model="seedvr2_ema_7b_sharp_fp16.safetensors",
        )
        plan_h100 = self.resolve_gpu_plan(cfg_h100, self.hw_h100)
        self.assertEqual(plan_h100.profile_name, "H100")
        self.assertEqual(plan_h100.seedvr2.blocks_to_swap, 0)
        self.assertFalse(plan_h100.seedvr2.vae_decode_tiled)
        self.assertEqual(plan_h100.flashvsr.cache_offload_mode, "never")

    def test_l4_flashvsr_4k_turbo_and_base_guardrail(self) -> None:
        cfg_turbo = self.PipelineConfig(
            target_res="4K",
            upscaler_engine="flashvsr_plus",
            vsr_mode="turbo",
        )
        plan_turbo = self.resolve_gpu_plan(cfg_turbo, self.hw_l4)
        self.assertEqual(plan_turbo.profile_name, "L4")
        self.assertEqual(plan_turbo.blocking_errors, ())
        self.assertFalse(plan_turbo.flashvsr.ram_oom_risk)
        self.assertTrue(plan_turbo.flashvsr.offload_original_cache)
        self.assertTrue(plan_turbo.flashvsr.serial_tiny_decoder)
        self.assertEqual(plan_turbo.flashvsr.decode_every, 16)
        cli_args = plan_turbo.flashvsr.build_tuning_cli_args()
        self.assertIn("--offload-original-cache", cli_args)
        self.assertIn("--serial-tiny-decoder", cli_args)
        self.assertEqual(
            plan_turbo.flashvsr.env.get("PYTORCH_CUDA_ALLOC_CONF"),
            "expandable_segments:True",
        )

        cfg_base = self.PipelineConfig(
            target_res="4K",
            upscaler_engine="flashvsr_plus",
            vsr_mode="base",
        )
        plan_base = self.resolve_gpu_plan(cfg_base, self.hw_l4)
        self.assertTrue(plan_base.flashvsr.ram_oom_risk)
        self.assertTrue(len(plan_base.blocking_errors) >= 1)
        combined_err = " ".join(plan_base.blocking_errors).lower()
        self.assertIn("turbo", combined_err)
        self.assertIn("ram", combined_err)

        cfg_1080_base = self.PipelineConfig(
            target_res="1080p",
            upscaler_engine="flashvsr_plus",
            vsr_mode="base",
        )
        plan_1080 = self.resolve_gpu_plan(cfg_1080_base, self.hw_l4)
        self.assertEqual(plan_1080.blocking_errors, ())
        self.assertFalse(plan_1080.flashvsr.offload_original_cache)
        self.assertFalse(plan_1080.flashvsr.serial_tiny_decoder)

    def test_l4_seedvr2_7b_4k(self) -> None:
        cfg = self.PipelineConfig(
            target_res="4K",
            upscaler_engine="seedvr2",
            seedvr2_model="seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
        )
        self.assertFalse(cfg.seedvr2_is_fp16)
        self.assertTrue(cfg.seedvr2_is_7b)

        plan = self.resolve_gpu_plan(cfg, self.hw_l4)
        sv = plan.seedvr2
        self.assertGreater(sv.blocks_to_swap, 0)
        self.assertTrue(sv.swap_io_components)
        self.assertEqual(sv.dit_offload_device, "cpu")
        self.assertTrue(sv.vae_encode_tiled and sv.vae_decode_tiled)
        self.assertLessEqual(sv.chunk_size, 63)
        self.assertEqual(sv.batch_size, 5)
        self.assertEqual((sv.batch_size - 1) % 4, 0)

    def test_a100_40gb_and_80gb_profiles(self) -> None:
        cfg_fp16 = self.PipelineConfig(
            target_res="4K",
            upscaler_engine="seedvr2",
            seedvr2_model="seedvr2_ema_7b_sharp_fp16.safetensors",
        )
        self.assertTrue(cfg_fp16.seedvr2_is_fp16)

        plan_40_sv = self.resolve_gpu_plan(cfg_fp16, self.hw_a100_40)
        self.assertEqual(plan_40_sv.profile_name, "A100_40GB")
        self.assertEqual(plan_40_sv.recommended_seedvr2_precision, "fp16")
        self.assertGreater(plan_40_sv.seedvr2.chunk_size, 45)
        self.assertLess(plan_40_sv.seedvr2.blocks_to_swap, 32)
        self.assertEqual(plan_40_sv.seedvr2.dit_offload_device, "cpu")

        cfg_fv_turbo = self.PipelineConfig(target_res="4K", upscaler_engine="flashvsr_plus", vsr_mode="turbo")
        plan_40_fv_t = self.resolve_gpu_plan(cfg_fv_turbo, self.hw_a100_40)
        self.assertFalse(plan_40_fv_t.flashvsr.offload_original_cache)
        self.assertFalse(plan_40_fv_t.flashvsr.serial_tiny_decoder)

        cfg_fv_base = self.PipelineConfig(target_res="4K", upscaler_engine="flashvsr_plus", vsr_mode="base")
        plan_40_fv_b = self.resolve_gpu_plan(cfg_fv_base, self.hw_a100_40)
        self.assertEqual(plan_40_fv_b.blocking_errors, ())

        plan_80_sv = self.resolve_gpu_plan(cfg_fp16, self.hw_a100_80)
        self.assertEqual(plan_80_sv.profile_name, "A100_80GB")
        self.assertEqual(plan_80_sv.recommended_seedvr2_precision, "fp16")
        self.assertGreaterEqual(plan_80_sv.seedvr2.batch_size, 17)
        self.assertEqual(plan_80_sv.seedvr2.blocks_to_swap, 0)
        self.assertFalse(plan_80_sv.seedvr2.swap_io_components)
        self.assertEqual(plan_80_sv.seedvr2.dit_offload_device, "none")
        self.assertEqual(plan_80_sv.seedvr2.vae_offload_device, "none")
        self.assertFalse(plan_80_sv.seedvr2.vae_decode_tiled)

        plan_80_fv_b = self.resolve_gpu_plan(cfg_fv_base, self.hw_a100_80)
        self.assertEqual(plan_80_fv_b.blocking_errors, ())
        self.assertFalse(plan_80_fv_b.flashvsr.offload_original_cache)
        self.assertFalse(plan_80_fv_b.flashvsr.serial_tiny_decoder)
        self.assertGreaterEqual(plan_80_fv_b.flashvsr.decode_every, 24)

    def test_g4_blackwell_profile(self) -> None:
        cfg_sv = self.PipelineConfig(
            target_res="4K",
            upscaler_engine="seedvr2",
            seedvr2_model="seedvr2_ema_7b_sharp_fp16.safetensors",
        )
        plan_sv = self.resolve_gpu_plan(cfg_sv, self.hw_g4)
        self.assertEqual(plan_sv.profile_name, "G4")
        self.assertIn("Blackwell", plan_sv.architecture)
        self.assertEqual(plan_sv.recommended_seedvr2_precision, "fp16")
        self.assertEqual(plan_sv.blocking_errors, ())
        self.assertGreaterEqual(plan_sv.seedvr2.batch_size, 21)
        self.assertEqual(plan_sv.seedvr2.blocks_to_swap, 0)
        self.assertFalse(plan_sv.seedvr2.swap_io_components)
        self.assertEqual(plan_sv.seedvr2.dit_offload_device, "none")
        self.assertEqual(plan_sv.seedvr2.vae_offload_device, "none")
        self.assertFalse(plan_sv.seedvr2.vae_encode_tiled)
        self.assertFalse(plan_sv.seedvr2.vae_decode_tiled)
        self.assertTrue(plan_sv.flashvsr.live_kernel_smoke_test)
        self.assertTrue(plan_sv.gimm_vfi.include_cccl_header)
        self.assertEqual(plan_sv.gimm_vfi.cupy_package, "cupy-cuda13x")
        self.assertEqual(plan_sv.gimm_vfi.ds_factor, 0.25)

        cfg_fv = self.PipelineConfig(target_res="4K", upscaler_engine="flashvsr_plus", vsr_mode="base")
        plan_fv = self.resolve_gpu_plan(cfg_fv, self.hw_g4)
        self.assertEqual(plan_fv.blocking_errors, ())
        self.assertEqual(plan_fv.flashvsr.cache_offload_mode, "never")
        self.assertFalse(plan_fv.flashvsr.offload_original_cache)
        self.assertFalse(plan_fv.flashvsr.serial_tiny_decoder)
        self.assertGreaterEqual(plan_fv.flashvsr.decode_every, 28)

    def test_t4_and_unknown_gpu_fallback(self) -> None:
        cfg_4k = self.PipelineConfig(target_res="4K", upscaler_engine="flashvsr_plus", vsr_mode="turbo")
        plan_t4_4k = self.resolve_gpu_plan(cfg_4k, self.hw_t4)
        self.assertEqual(plan_t4_4k.profile_name, "T4")
        self.assertTrue(len(plan_t4_4k.blocking_errors) >= 1)

        cfg_1080 = self.PipelineConfig(target_res="1080p", upscaler_engine="flashvsr_plus", vsr_mode="turbo")
        plan_t4_1080 = self.resolve_gpu_plan(cfg_1080, self.hw_t4)
        self.assertEqual(plan_t4_1080.blocking_errors, ())

        plan_unk_low = self.resolve_gpu_plan(cfg_1080, self.hw_unknown_low)
        self.assertEqual(plan_unk_low.profile_name, "GENERIC")
        self.assertTrue(any("Unrecognized GPU" in w for w in plan_unk_low.warnings))

        plan_unk_hi = self.resolve_gpu_plan(cfg_4k, self.hw_unknown_high)
        self.assertEqual(plan_unk_hi.profile_name, "GENERIC")
        self.assertEqual(plan_unk_hi.blocking_errors, ())
        self.assertFalse(plan_unk_hi.flashvsr.offload_original_cache)

        report = self.format_hardware_report(self.hw_g4, plan_unk_hi, cfg_4k)
        self.assertIn("HARDWARE & GPU EXECUTION PLAN", report)

    def test_invariants_across_all_gpu_model_res_combinations(self) -> None:
        all_hws = [self.hw_l4, self.hw_a100_40, self.hw_a100_80, self.hw_g4, self.hw_t4, self.hw_unknown_low]
        for hw in all_hws:
            for target_res in ("4K", "1080p"):
                for model in (
                    "seedvr2_ema_7b_sharp_fp16.safetensors",
                    "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
                    "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
                ):
                    cfg = self.PipelineConfig(
                        target_res=target_res,
                        upscaler_engine="seedvr2",
                        seedvr2_model=model,
                    )
                    plan = self.resolve_gpu_plan(cfg, hw)
                    sv = plan.seedvr2
                    self.assertGreaterEqual(sv.batch_size, 5)
                    self.assertEqual((sv.batch_size - 1) % 4, 0)
                    if sv.blocks_to_swap > 0:
                        self.assertEqual(sv.dit_offload_device, "cpu")
                    self.assertEqual(plan.flashvsr.decode_every % 4, 0)
                    self.assertGreater(plan.flashvsr.decode_every, 0)
                    self.assertEqual(plan.gimm_vfi.ds_factor, 0.25 if target_res == "4K" else 0.5)


# ---------------------------------------------------------------------------
# Suite 3: 720x480 Debacle, Media Tools, Auto-Canvas & Drive Resolution
# ---------------------------------------------------------------------------


class TestMediaToolsAnd720x480(unittest.TestCase):
    def setUp(self) -> None:
        from pipeline import config as cfg_mod
        from pipeline import media_tools as mt

        self.cfg_mod = cfg_mod
        self.mt = mt

    def test_ntsc_dvd_4_3_hard_telecine_overscan(self) -> None:
        for sar in ("8:9", "10:11"):
            probe = self.mt.parse_ffprobe_json(
                make_ffprobe_json(720, 480, sar=sar, avg_fps="30000/1001", field_order="tt"),
                path="/content/drive/MyDrive/upscale/Complicated.mkv",
            )
            stderr = make_idet_crop_stderr(
                rep_neither=421,
                rep_top=69,
                rep_bottom=71,
                single_tff=561,
                multi_tff=561,
                crop_str="704:480:10:0",
            )
            idet = self.mt.parse_idet_output(stderr)
            crops = self.mt.parse_cropdetect_output(stderr, 720, 480)
            diag = self.mt.diagnose_source(probe, idet, crops)

            self.assertEqual(diag.scan_type, "hard_telecine")
            self.assertAlmostEqual(diag.output_fps_hint, 23.976, places=2)
            self.assertTrue(diag.is_non_square_pixels)
            self.assertTrue(diag.crop_needed)
            self.assertEqual(diag.detected_crop, self.mt.CropRect(704, 480, 10, 0))
            self.assertEqual(diag.square_width, 640)
            self.assertEqual(diag.square_height, 480)
            self.assertEqual(diag.aspect_label, "4:3")
            self.assertEqual(diag.recommended_preprocess_mode, "ivtc_tff")
            self.assertEqual(diag.recommended_target_res, "4K_4:3")
            self.assertEqual(diag.recommended_target_res_1080p, "1080p_4:3")
            self.assertTrue(diag.color_matrix_needs_709)

            filters, meta = self.mt.build_preprocess_filtergraph(
                diag, mode="auto", fix_color_601_to_709=True, light_deblock=True
            )
            vf = ",".join(filters)
            self.assertIn("fieldmatch=order=tff", vf)
            self.assertIn("decimate", vf)
            self.assertIn("crop=704:480:10:0", vf)
            self.assertIn("scale=640:480", vf)
            self.assertIn("out_color_matrix=bt709", vf)
            self.assertIn("setsar=1", vf)
            self.assertLess(vf.index("fieldmatch"), vf.index("crop=704:480:10:0"))
            self.assertLess(vf.index("crop=704:480:10:0"), vf.index("scale=640:480"))
            self.assertEqual(meta["output_width"], 640)
            self.assertEqual(meta["output_height"], 480)

    def test_anamorphic_16_9_dvd_720x480(self) -> None:
        probe = self.mt.parse_ffprobe_json(
            make_ffprobe_json(720, 480, sar="32:27", dar="16:9", avg_fps="24000/1001", field_order="progressive"),
            path="movie_anamorphic.mkv",
        )
        stderr = make_idet_crop_stderr(
            rep_neither=500, rep_top=0, rep_bottom=0,
            single_tff=0, single_prog=500, multi_tff=0, multi_prog=500,
            crop_str="720:480:0:0",
        )
        diag = self.mt.diagnose_source(
            probe,
            self.mt.parse_idet_output(stderr),
            self.mt.parse_cropdetect_output(stderr, 720, 480),
        )
        self.assertTrue(diag.is_non_square_pixels)
        self.assertEqual(diag.square_width, 854)
        self.assertEqual(diag.square_height, 480)
        self.assertEqual(diag.aspect_label, "16:9")
        self.assertEqual(diag.recommended_target_res, "4K")
        self.assertEqual(diag.recommended_target_res_1080p, "1080p")
        self.assertEqual(diag.recommended_preprocess_mode, "crop_square_only")

    def test_pal_dvd_broadcast_486_interlaced_progressive_letterbox(self) -> None:
        pal_probe = self.mt.parse_ffprobe_json(
            make_ffprobe_json(720, 576, sar="16:15", avg_fps="25/1", field_order="tt")
        )
        pal_idet = self.mt.IdetStats(rep_neither=500, multi_tff=480, multi_bff=5, multi_prog=15)
        pal_diag = self.mt.diagnose_source(pal_probe, pal_idet, [])
        self.assertEqual(pal_diag.scan_type, "interlaced_tff")
        self.assertEqual(pal_diag.square_width, 768)
        self.assertEqual(pal_diag.square_height, 576)
        self.assertEqual(pal_diag.recommended_preprocess_mode, "deinterlace_tff_2x")
        self.assertEqual(pal_diag.recommended_target_res, "4K_4:3")
        self.assertEqual(pal_diag.color_source_matrix, "bt470bg")

        pal16_probe = self.mt.parse_ffprobe_json(
            make_ffprobe_json(720, 576, sar="64:45", dar="16:9", avg_fps="25/1", field_order="progressive")
        )
        pal16_diag = self.mt.diagnose_source(
            pal16_probe, self.mt.IdetStats(rep_neither=500, multi_prog=500), []
        )
        self.assertEqual(pal16_diag.square_width, 1024)
        self.assertEqual(pal16_diag.square_height, 576)
        self.assertEqual(pal16_diag.recommended_target_res, "4K")

        bcast_probe = self.mt.parse_ffprobe_json(
            make_ffprobe_json(640, 486, sar="1:1", avg_fps="30000/1001", field_order="bb", codec="prores", audio_codec="pcm_s16le")
        )
        bcast_idet = self.mt.IdetStats(rep_neither=500, multi_tff=5, multi_bff=490, multi_prog=5)
        bcast_diag = self.mt.diagnose_source(bcast_probe, bcast_idet, [])
        self.assertEqual(bcast_diag.scan_type, "interlaced_bff")
        self.assertTrue(bcast_diag.crop_needed)
        self.assertEqual(bcast_diag.detected_crop, self.mt.CropRect(640, 480, 0, 2))
        self.assertEqual(bcast_diag.square_width, 640)
        self.assertEqual(bcast_diag.square_height, 480)
        self.assertEqual(bcast_diag.recommended_preprocess_mode, "deinterlace_bff_2x")
        self.assertFalse(bcast_diag.audio_mp4_copy_compat)

        hd_probe = self.mt.parse_ffprobe_json(
            make_ffprobe_json(1920, 1080, sar="1:1", avg_fps="24000/1001", field_order="progressive", color_space="bt709", audio_codec="aac")
        )
        hd_diag = self.mt.diagnose_source(
            hd_probe, self.mt.IdetStats(rep_neither=500, multi_prog=500), []
        )
        self.assertEqual(hd_diag.scan_type, "progressive")
        self.assertFalse(hd_diag.needs_preprocess)
        self.assertEqual(hd_diag.recommended_preprocess_mode, "none")
        self.assertFalse(hd_diag.color_matrix_needs_709)
        self.assertTrue(hd_diag.audio_browser_compat)

        lb_probe = self.mt.parse_ffprobe_json(
            make_ffprobe_json(720, 480, sar="8:9", avg_fps="24000/1001", field_order="progressive")
        )
        lb_crops = [self.mt.CropRect(704, 360, 8, 60)] * 15
        lb_diag = self.mt.diagnose_source(
            lb_probe, self.mt.IdetStats(rep_neither=500, multi_prog=500), lb_crops
        )
        self.assertIn("letterbox", lb_diag.crop_kind)
        self.assertEqual(lb_diag.square_width, 640)
        self.assertEqual(lb_diag.square_height, 360)
        self.assertEqual(lb_diag.aspect_label, "16:9")
        self.assertEqual(lb_diag.recommended_target_res, "4K")

    def test_inspect_source_video_mocked_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_vid = Path(td) / "Complicated.mkv"
            fake_vid.write_bytes(b"fake_video_bytes" * 64)
            ffprobe_payload = json.dumps(
                make_ffprobe_json(720, 480, sar="8:9", avg_fps="30000/1001", duration="240.0", field_order="tt")
            )
            ffmpeg_stderr = make_idet_crop_stderr(
                rep_neither=140, rep_top=23, rep_bottom=24,
                single_tff=187, multi_tff=187, crop_str="704:480:10:0",
            )

            def fake_run(cmd, **_kwargs):
                if cmd[0] == "ffprobe":
                    return subprocess.CompletedProcess(cmd, 0, stdout=ffprobe_payload, stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=ffmpeg_stderr)

            with mock.patch("pipeline.media_tools.subprocess.run", side_effect=fake_run):
                diag = self.mt.inspect_source_video(fake_vid)
            self.assertEqual(diag.scan_type, "hard_telecine")
            self.assertEqual(diag.idet.rep_top, 69)
            self.assertEqual(diag.idet.rep_bottom, 72)
            self.assertEqual(diag.idet.multi_tff, 561)
            self.assertEqual(diag.detected_crop, self.mt.CropRect(704, 480, 10, 0))
            self.assertEqual(diag.recommended_preprocess_mode, "ivtc_tff")

    def test_auto_canvas_calculation_divisible_by_128(self) -> None:
        cases = [
            ("auto_4K", 640, 480, 1, 1, 2880, 2160),
            ("auto_1080p", 640, 480, 1, 1, 1440, 1080),
            ("auto_4K", 1920, 1080, 1, 1, 3840, 2160),
            ("auto_1080p", 1920, 1080, 1, 1, 1920, 1080),
            ("auto_4K", 720, 480, 8, 9, 2880, 2160),
            ("auto_4K", 720, 480, 32, 27, 3840, 2160),
            ("auto_4K", 1920, 804, 1, 1, 3840, 1608),
            ("auto_1080p", 1080, 1920, 1, 1, 1080, 1920),
        ]
        for target_res, sw, sh, sn, sd, exp_fw, exp_fh in cases:
            prof = self.cfg_mod.compute_resolution_profile(
                target_res, source_width=sw, source_height=sh, sar_num=sn, sar_den=sd
            )
            self.assertEqual(prof.flash_w % 128, 0)
            self.assertEqual(prof.flash_h % 128, 0)
            self.assertGreaterEqual(prof.flash_w, prof.final_w)
            self.assertGreaterEqual(prof.flash_h, prof.final_h)
            self.assertEqual((prof.final_w, prof.final_h), (exp_fw, exp_fh))
            self.assertLess(prof.aspect_distortion_pct, 10.0)
            self.assertNotIn(":", prof.safe_tag)

    def test_drive_file_resolution_and_typo_suggestions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f1 = root / "Complicated.mkv"
            f2 = root / "Nobodys_Home.mov"
            f3 = root / "Complicated_prepped.mp4"
            f1.write_bytes(b"a" * 100)
            f2.write_bytes(b"b" * 100)
            f3.write_bytes(b"c" * 100)
            os.utime(f3, (2_000_000_000, 2_000_000_000))

            self.assertEqual(self.cfg_mod.resolve_input_video(root, "Complicated.mkv"), f1)
            self.assertEqual(self.cfg_mod.resolve_input_video(root, "complicated.mkv"), f1)
            listed = self.cfg_mod.list_media_files(root)
            self.assertEqual(self.cfg_mod.resolve_input_video(root, "1"), listed[0])
            self.assertEqual(self.cfg_mod.resolve_input_video(root, "#2"), listed[1])
            self.assertEqual(self.cfg_mod.resolve_input_video(root, "auto_latest_prepped"), f3)
            with self.assertRaises(FileNotFoundError) as ctx:
                self.cfg_mod.resolve_input_video(root, "Complicated.mpv")
            self.assertIn("Complicated.mkv", str(ctx.exception))
            self.assertIn("Did you mean", str(ctx.exception))

    def test_timestamps_presets_comparisons_and_atomic_copy(self) -> None:
        self.assertEqual(self.mt.parse_timestamp_seconds("0"), 0.0)
        self.assertEqual(self.mt.parse_timestamp_seconds("45"), 45.0)
        self.assertEqual(self.mt.parse_timestamp_seconds("1:30"), 90.0)
        self.assertEqual(self.mt.parse_timestamp_seconds("01:02:03.5"), 3723.5)
        self.assertEqual(self.mt.parse_timestamp_seconds("2m15s"), 135.0)
        with self.assertRaises(ValueError):
            self.mt.parse_timestamp_seconds("not_a_time")

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.mp4"
            dst = Path(td) / "drive" / "chunk_0000.mp4"
            src.write_bytes(b"hello_video_bytes")
            self.mt.atomic_copy_to_drive(src, dst)
            self.assertEqual(dst.read_bytes(), b"hello_video_bytes")
            self.assertFalse(dst.with_name(dst.name + ".part").exists())

        for preset_name in self.cfg_mod.QUALITY_PRESET_OPTIONS:
            cfg = self.cfg_mod.PipelineConfig(quality_preset=preset_name).with_preset_applied()
            cfg.validate()

        custom = self.cfg_mod.PipelineConfig(
            quality_preset="custom",
            upscaler_engine="seedvr2",
            seedvr2_model="seedvr2_ema_3b-Q8_0.gguf",
            interp_engine="rife",
            interp_multi=4,
        ).with_preset_applied()
        self.assertEqual(custom.seedvr2_model, "seedvr2_ema_3b-Q8_0.gguf")
        self.assertEqual(custom.interp_multi, 4)

        max_fid = self.cfg_mod.PipelineConfig(quality_preset="a100_g4_max_fidelity").with_preset_applied()
        self.assertEqual(max_fid.upscaler_engine, "seedvr2")
        self.assertTrue(max_fid.seedvr2_is_fp16)

        for mode, expected_token in (
            ("side_by_side", "hstack=inputs=2"),
            ("stacked", "vstack=inputs=2"),
            ("split_wipe", "overlay=0:0:shortest=1"),
        ):
            fc = self.mt.build_comparison_filter_complex(1920, 1080, mode=mode)
            self.assertIn(expected_token, fc)
            self.assertIn("drawtext=", fc)
            fc_nolabel = self.mt.build_comparison_filter_complex(1920, 1080, mode=mode, use_labels=False)
            self.assertNotIn("drawtext=", fc_nolabel)


# ---------------------------------------------------------------------------
# Suite 4: Upstream Patch, CLI Flag, Chunking, Export, Audio & Runner Checks
# ---------------------------------------------------------------------------


class TestUpstreamPatchesAndEncoding(unittest.TestCase):
    def setUp(self) -> None:
        from pipeline import config as cfg_mod
        from pipeline import encoding as enc_mod
        from pipeline import gpu as gpu_mod
        from pipeline import interpolators as interp_mod
        from pipeline import media_tools as mt_mod
        from pipeline import runner as run_mod
        from pipeline import upscalers as up_mod

        self.cfg_mod = cfg_mod
        self.enc = enc_mod
        self.gpu = gpu_mod
        self.interp = interp_mod
        self.mt = mt_mod
        self.runner = run_mod
        self.up = up_mod

        self.hw_l4 = make_hw("NVIDIA L4", 22.0, 8, 9, 53.0)
        self.hw_a100_80 = make_hw("NVIDIA A100-SXM4-80GB", 79.2, 8, 0, 167.0)
        self.hw_g4 = make_hw("NVIDIA RTX PRO 6000 Blackwell Server Edition", 95.6, 12, 0, 176.5)

    def test_flashvsr_repo_weights_flags_and_oom_guard(self) -> None:
        self.assertEqual(self.up.FLASHVSR_REPO_URL, "https://github.com/OpenImagingLab/FlashVSR_Plus.git")
        self.assertEqual(self.up.FLASHVSR_HF_REPO, "ruchangyao/FlashVSR_plus")
        self.assertEqual(self.up.FLASHVSR_V1_HF_REPO, "JunhaoZhuang/FlashVSR-v1.1")

        with tempfile.TemporaryDirectory() as td:
            req_in = Path(td) / "requirements.txt"
            req_out = Path(td) / "filtered.txt"
            req_in.write_text(
                "torch>=2.5.0\ntorchvision==0.20\ntorchaudio\ntriton>=3.0\neinops>=0.7\nsafetensors\n# comment\n",
                encoding="utf-8",
            )
            with redirect_stdout(io.StringIO()):
                kept = self.up.filter_requirements_no_torch(req_in, req_out)
            self.assertEqual(kept, ["einops>=0.7", "safetensors"])

        cfg_l4 = self.cfg_mod.PipelineConfig(target_res="4K", upscaler_engine="flashvsr_plus", vsr_mode="turbo")
        prof_4k = self.cfg_mod.compute_resolution_profile("4K")
        plan_l4 = self.gpu.resolve_gpu_plan(cfg_l4, self.hw_l4, resolution_profile=prof_4k)
        cmd_l4 = self.up.build_flashvsr_cmd("in.mp4", "out.mp4", cfg_l4, prof_4k, plan_l4)
        self.assertIn("inference.run_stream", cmd_l4)
        self.assertIn("--offload-original-cache", cmd_l4)
        self.assertIn("--serial-tiny-decoder", cmd_l4)
        self.assertIn("--attn-kernel", cmd_l4)
        self.assertIn("triton_block_sparse", cmd_l4)

        cfg_g4 = self.cfg_mod.PipelineConfig(target_res="4K", upscaler_engine="flashvsr_plus", vsr_mode="base")
        plan_g4 = self.gpu.resolve_gpu_plan(cfg_g4, self.hw_g4, resolution_profile=prof_4k)
        cmd_g4 = self.up.build_flashvsr_cmd("in.mp4", "out.mp4", cfg_g4, prof_4k, plan_g4)
        self.assertNotIn("--offload-original-cache", cmd_g4)
        self.assertNotIn("--serial-tiny-decoder", cmd_g4)
        self.assertIn("never", cmd_g4)

        rt = self.up.UpscalerRuntime(
            engine="flashvsr_plus",
            repo_dir=Path("/content/FlashVSR_Plus"),
            models_dir=Path("/content/FlashVSR_Plus/ckpts"),
            attn_args=("--attn-kernel", "triton_block_sparse"),
            attn_label="Triton Block-Sparse (flashvsr_attn)",
            flashvsr_mode="turbo",
        )
        for oom_err, expected_msg in (
            ("FAILED (exit code -9)", "Linux OOM"),
            ("FAILED (exit code 137)", "Linux OOM"),
            ("torch.OutOfMemoryError: CUDA out of memory", "CUDA Out of Memory"),
        ):
            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.upscalers.run_cmd", side_effect=RuntimeError(oom_err)) as m_run:
                with self.assertRaises(RuntimeError) as ctx:
                    self.up.run_flashvsr_plus("in.mp4", "out.mp4", cfg_l4, prof_4k, plan_l4, rt)
                self.assertIn(expected_msg, str(ctx.exception))
                self.assertEqual(m_run.call_count, 1)
                self.assertEqual(rt.attn_args, ("--attn-kernel", "triton_block_sparse"))

    def test_seedvr2_repo_models_flags_and_oom_fallback(self) -> None:
        self.assertEqual(self.up.SEEDVR2_REPO_URL, "https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler.git")
        self.assertEqual(self.up.SEEDVR2_DEFAULT_VAE, "ema_vae_fp16.safetensors")

        expected_models = {
            "seedvr2_ema_7b_sharp_fp16.safetensors",
            "seedvr2_ema_7b_fp16.safetensors",
            "seedvr2_ema_3b_fp16.safetensors",
            "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
            "seedvr2_ema_3b-Q8_0.gguf",
            "seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors",
            "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
            "seedvr2_ema_7b_sharp-Q4_K_M.gguf",
            "seedvr2_ema_7b-Q4_K_M.gguf",
        }
        self.assertTrue(expected_models.issubset(set(self.cfg_mod.SEEDVR2_ALLOWED_MODELS)))

        prof_4k = self.cfg_mod.compute_resolution_profile("4K")
        cfg_l4 = self.cfg_mod.PipelineConfig(
            target_res="4K",
            upscaler_engine="seedvr2",
            seedvr2_model="seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
            seedvr2_color_correction="lab",
        )
        plan_l4 = self.gpu.resolve_gpu_plan(cfg_l4, self.hw_l4, resolution_profile=prof_4k)
        cmd_l4 = self.up.build_seedvr2_cmd("in.mp4", "out.mp4", cfg_l4, prof_4k, plan_l4, "/models")
        for flag in (
            "inference_cli.py", "--output_format", "--video_backend", "--dit_model",
            "--resolution", "--max_resolution", "--batch_size", "--chunk_size",
            "--temporal_overlap", "--color_correction", "--attention_mode",
            "--dit_offload_device", "--vae_encode_tiled", "--vae_decode_tiled",
            "--blocks_to_swap", "--swap_io_components", "--cache_dit", "--cache_vae",
        ):
            self.assertIn(flag, cmd_l4)

        cfg_g4 = self.cfg_mod.PipelineConfig(
            target_res="4K",
            upscaler_engine="seedvr2",
            seedvr2_model="seedvr2_ema_7b_sharp_fp16.safetensors",
        )
        plan_g4 = self.gpu.resolve_gpu_plan(cfg_g4, self.hw_g4, resolution_profile=prof_4k)
        cmd_g4 = self.up.build_seedvr2_cmd("in.mp4", "out.mp4", cfg_g4, prof_4k, plan_g4, "/models")
        self.assertNotIn("--blocks_to_swap", cmd_g4)
        self.assertNotIn("--swap_io_components", cmd_g4)
        self.assertNotIn("--vae_decode_tiled", cmd_g4)
        self.assertEqual(cmd_g4[cmd_g4.index("--dit_offload_device") + 1], "none")

        rt = self.up.UpscalerRuntime(
            engine="seedvr2",
            repo_dir=Path("/content/SeedVR2"),
            models_dir=Path("/content/SeedVR2/models/SEEDVR2"),
            seedvr2_model=cfg_g4.seedvr2_model,
        )
        calls: list[list[str]] = []

        def fake_run(cmd, **_kw):
            calls.append(list(cmd))
            if len(calls) == 1:
                raise RuntimeError("torch.OutOfMemoryError: CUDA out of memory")
            return "ok"

        fake_probe = self.mt.parse_ffprobe_json(make_ffprobe_json(3840, 2160, codec="h264"))
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "vsr.mp4"
            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.upscalers.run_cmd", side_effect=fake_run), \
                 mock.patch("pipeline.upscalers.probe_valid_video", return_value=fake_probe):
                new_rt = self.up.run_seedvr2("in.mp4", out_file, cfg_g4, prof_4k, plan_g4, rt)
            self.assertEqual(len(calls), 2)
            self.assertTrue(new_rt.fallback_used)
            fb_cmd = calls[1]
            self.assertEqual(fb_cmd[fb_cmd.index("--batch_size") + 1], "5")
            self.assertEqual(fb_cmd[fb_cmd.index("--blocks_to_swap") + 1], "36")
            self.assertEqual(fb_cmd[fb_cmd.index("--vae_decode_tile_size") + 1], "512")
            self.assertEqual(fb_cmd[fb_cmd.index("--dit_offload_device") + 1], "cpu")
            self.assertIn("--swap_io_components", fb_cmd)

    def test_gimm_vfi_all_patches_idempotent_and_clean_runner(self) -> None:
        self.assertEqual(self.interp.GIMMVFI_REPO_URL, "https://github.com/GSeanCDAT/GIMM-VFI.git")
        self.assertEqual(self.interp.GIMMVFI_HF_REPO, "GSean/GIMM-VFI")
        self.assertEqual(
            self.interp.GIMMVFI_WEIGHT_FILES,
            ("gimmvfi_r_arb_lpips.pt", "raft-things.pth", "gimm.pt"),
        )
        self.assertIn("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", self.interp.CLEAN_GIMMVFI_RUNNER)
        self.assertIn("--match-chunk-duration", self.interp.CLEAN_GIMMVFI_RUNNER)
        self.assertIn("< 1e-4", self.interp.CLEAN_GIMMVFI_RUNNER)
        self.assertIn("rawvideo", self.interp.CLEAN_GIMMVFI_RUNNER)

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "GIMM-VFI"
            inr = repo / "src" / "models" / "generalizable_INR"
            mods = inr / "modules"
            mods.mkdir(parents=True, exist_ok=True)

            (mods / "softsplat.py").write_text(
                'import cupy, os\n'
                '@cupy.memoize(for_each_device=True)\n'
                'def cuda_launch(strKey: str):\n'
                '    return cupy.cuda.compile_with_cache(objCudacache[strKey]["strKernel"]).get_function(objCudacache[strKey]["strFunction"])\n',
                encoding="utf-8",
            )
            (mods / "fi_utils.py").write_text(
                "def norm(flows, flow_scaler):\n"
                "    flows = flows / flow_scaler  # [-1,1]\n"
                "    return flows\n",
                encoding="utf-8",
            )
            (inr / "__init__.py").write_text(
                "from .gimmvfi_r import GIMMVFI_R\nfrom .gimmvfi_f import GIMMVFI_F\n",
                encoding="utf-8",
            )
            (mods / "module_config.py").write_text(
                "from dataclasses import dataclass\n"
                "@dataclass\nclass HypoNetActivationConfig: pass\n"
                "@dataclass\nclass HypoNetInitConfig: pass\n"
                "@dataclass\nclass HypoNetConfig:\n"
                "    activation: HypoNetActivationConfig = HypoNetActivationConfig()\n"
                "    initialization: HypoNetInitConfig = HypoNetInitConfig()\n",
                encoding="utf-8",
            )
            (inr / "configs.py").write_text(
                "from dataclasses import dataclass\n"
                "class HypoNetConfig: pass\n"
                "@dataclass\nclass GIMMConfig:\n"
                "    hyponet: HypoNetConfig = HypoNetConfig()\n",
                encoding="utf-8",
            )

            with redirect_stdout(io.StringIO()):
                res1 = self.interp.apply_all_gimmvfi_patches(repo)
            self.assertTrue(all(res1.values()))

            softsplat_txt = (mods / "softsplat.py").read_text(encoding="utf-8")
            self.assertIn("cupy.RawKernel", softsplat_txt)
            self.assertIn("cupy.cuda.ExternalStream", softsplat_txt)
            self.assertIn("cccl", softsplat_txt)
            assert_parses_no_syntax_warnings(self, softsplat_txt, "softsplat.py")

            fi_txt = (mods / "fi_utils.py").read_text(encoding="utf-8")
            self.assertIn("torch.clamp(flow_scaler, min=1e-6)", fi_txt)
            assert_parses_no_syntax_warnings(self, fi_txt, "fi_utils.py")

            init_txt = (inr / "__init__.py").read_text(encoding="utf-8")
            self.assertIn("GIMMVFI_F = None", init_txt)
            assert_parses_no_syntax_warnings(self, init_txt, "inr_init.py")

            ns_mod: dict = {}
            exec((mods / "module_config.py").read_text(encoding="utf-8"), ns_mod)
            self.assertIsNotNone(ns_mod["HypoNetConfig"]().activation)
            ns_cfg: dict = {}
            exec((inr / "configs.py").read_text(encoding="utf-8"), ns_cfg)
            self.assertIsNotNone(ns_cfg["GIMMConfig"]().hyponet)

            self.assertTrue((repo / "src" / "run_gimmvfi_clean.py").is_file())

            with redirect_stdout(io.StringIO()):
                res2 = self.interp.apply_all_gimmvfi_patches(repo)
            self.assertFalse(res2["softsplat"])
            self.assertFalse(res2["fi_utils"])
            self.assertFalse(res2["inr_init"])
            self.assertFalse(res2["module_config"])
            self.assertFalse(res2["configs"])

    def test_practical_rife_v425_patches_weights_cli_and_fp32_fallback(self) -> None:
        self.assertEqual(self.interp.RIFE_REPO_URL, "https://github.com/Isi-dev/Practical-RIFE.git")
        self.assertEqual(
            self.interp.RIFE_SKVIDEO_URL,
            "git+https://github.com/rk-exxec/scikit-video.git@numpy_deprecation",
        )
        self.assertEqual(self.interp.RIFE_HF_REPO, "Isi99999/Frame_Interpolation_Models")
        self.assertEqual(
            [hf for hf, _ in self.interp.RIFE_425_FILES],
            [
                "4.25/train_log/IFNet_HDv3.py",
                "4.25/train_log/RIFE_HDv3.py",
                "4.25/train_log/refine.py",
                "4.25/train_log/flownet.pkl",
            ],
        )

        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "inference_video.py"
            script.write_text("import os\nimport moviepy.editor\nimport torch\n", encoding="utf-8")
            self.assertTrue(self.interp.patch_rife_moviepy(script))
            patched_txt = script.read_text(encoding="utf-8")
            self.assertIn("# import moviepy.editor", patched_txt)
            assert_parses_no_syntax_warnings(self, patched_txt, "inference_video.py")
            self.assertFalse(self.interp.patch_rife_moviepy(script))

        cfg_4k = self.cfg_mod.PipelineConfig(target_res="4K", interp_engine="rife", interp_multi=2)
        plan_4k = self.gpu.resolve_gpu_plan(cfg_4k, self.hw_l4)
        cmd_4k = self.interp.build_rife_cmd("in.mp4", "out.mp4", cfg_4k, plan_4k)
        self.assertIn("--multi=2", cmd_4k)
        self.assertIn("--fp16", cmd_4k)
        self.assertIn("--UHD", cmd_4k)

        cfg_1080 = self.cfg_mod.PipelineConfig(target_res="1080p", interp_engine="rife", interp_multi=4)
        plan_1080 = self.gpu.resolve_gpu_plan(cfg_1080, self.hw_l4)
        cmd_1080 = self.interp.build_rife_cmd("in.mp4", "out.mp4", cfg_1080, plan_1080)
        self.assertIn("--multi=4", cmd_1080)
        self.assertNotIn("--UHD", cmd_1080)

        rife_rt = self.interp.InterpRuntime(engine="rife", multi=2, repo_dir=Path("/content/Practical-RIFE"))
        fake_clip = self.mt.parse_ffprobe_json(make_ffprobe_json(3840, 2176, avg_fps="24000/1001"))
        calls: list[list[str]] = []

        def fake_rife_run(cmd, **_kw):
            calls.append(list(cmd))
            if len(calls) == 1:
                raise RuntimeError("Half precision failure")
            return "ok"

        with tempfile.TemporaryDirectory() as td:
            out_p = Path(td) / "interp.mp4"
            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.interpolators.ffprobe_video", return_value=fake_clip), \
                 mock.patch("pipeline.interpolators.run_cmd", side_effect=fake_rife_run), \
                 mock.patch("pipeline.interpolators.probe_valid_video", return_value=fake_clip):
                self.interp.run_rife("in.mp4", out_p, cfg_4k, plan_4k, rife_rt)
            self.assertEqual(len(calls), 2)
            self.assertIn("--fp16", calls[0])
            self.assertNotIn("--fp16", calls[1])

    def test_compute_segment_times_export_formats_and_audio_modes(self) -> None:
        self.assertEqual(self.enc.compute_segment_times(120.0, 0), [])
        self.assertEqual(self.enc.compute_segment_times(30.0, 30), [])
        self.assertEqual(self.enc.compute_segment_times(34.9, 30), [])
        self.assertEqual(self.enc.compute_segment_times(35.1, 30), [30])
        self.assertEqual(self.enc.compute_segment_times(64.0, 30), [30])
        self.assertEqual(self.enc.compute_segment_times(66.0, 30), [30, 60])
        self.assertEqual(self.enc.compute_segment_times(12.0, 8), [])
        self.assertEqual(self.enc.compute_segment_times(20.0, 8), [8, 16])

        cmd_265 = self.enc.build_final_encode_cmd(
            ["-i", "c.mp4"], "src.mkv", "out.mp4", 3840, 2160, export_format="h265_10bit", audio_mode="copy_original"
        )
        self.assertIn("libx265", cmd_265)
        self.assertIn("yuv420p10le", cmd_265)
        self.assertIn("hvc1", cmd_265)
        self.assertIn("-movflags", cmd_265)
        self.assertIn("bt709", cmd_265)
        self.assertIn("copy", cmd_265)

        cmd_264 = self.enc.build_final_encode_cmd(
            ["-i", "c.mp4"], "src.mkv", "out.mp4", 1920, 1080, export_format="h264_compat", audio_mode="aac_256k"
        )
        self.assertIn("libx264", cmd_264)
        self.assertIn("yuv420p", cmd_264)
        self.assertIn("aac", cmd_264)
        self.assertIn("256k", cmd_264)

        cmd_prores = self.enc.build_final_encode_cmd(
            ["-i", "c.mp4"], "src.mkv", "out.mov", 2880, 2160, export_format="prores_422_hq", audio_mode="aac_320k"
        )
        self.assertIn("prores_ks", cmd_prores)
        self.assertIn("yuv422p10le", cmd_prores)
        self.assertIn("320k", cmd_prores)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            chunk = root / "chunk_0000.mp4"
            chunk.write_bytes(b"chunk")
            src_probe = self.mt.parse_ffprobe_json(
                make_ffprobe_json(720, 480, audio_codec="pcm_s16le")
            )
            cfg = self.cfg_mod.PipelineConfig(
                work_dir=str(root),
                target_res="4K_4:3",
                export_format="h265_10bit",
                audio_mode="copy_original",
                local_tmp_dir=str(root / "tmp"),
            )
            prof = self.cfg_mod.compute_resolution_profile("4K_4:3")
            run_calls: list[list[str]] = []

            def fake_enc_run(cmd, **_kw):
                run_calls.append(list(cmd))
                out_p = Path(cmd[-1])
                if len(run_calls) == 1:
                    raise RuntimeError("Could not find tag for codec pcm_s16le in stream #1")
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_bytes(b"mkv_encoded_bytes")
                return "ok"

            fake_hevc = self.mt.parse_ffprobe_json(
                make_ffprobe_json(2880, 2160, codec="hevc", pix_fmt="yuv420p10le", audio_codec="pcm_s16le", size_bytes=17)
            )
            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.encoding.run_cmd", side_effect=fake_enc_run), \
                 mock.patch("pipeline.encoding.probe_valid_video", return_value=fake_hevc):
                final_path, _ = self.enc.finalize_video_export(
                    [chunk], root / "src.mov", src_probe, root / "final.mp4", cfg, prof, local_tmp_dir=root / "tmp"
                )
            self.assertEqual(len(run_calls), 2)
            self.assertEqual(final_path.suffix, ".mkv")
            self.assertNotIn("hvc1", run_calls[1])
            self.assertNotIn("-movflags", run_calls[1])

        swap_cmd = self.enc.build_audio_tool_cmd(
            "video.mp4", "out.mp4", audio_mode="aac_320k", external_audio_path="master.flac", audio_delay_ms=-150.0
        )
        self.assertEqual(swap_cmd[swap_cmd.index("-c:v") + 1], "copy")
        self.assertIn("-itsoffset", swap_cmd)
        self.assertIn("-0.1500", swap_cmd)
        self.assertIn("master.flac", swap_cmd)
        self.assertIn("320k", swap_cmd)
        self.assertIn("-shortest", swap_cmd)

    def test_runner_preflight_guardrails_and_checkpoint_manager(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = root / "Complicated_prepped.mp4"
            vid.write_bytes(b"video" * 100)
            fake_probe = self.mt.parse_ffprobe_json(
                make_ffprobe_json(640, 480, sar="1:1", avg_fps="24000/1001", field_order="progressive")
            )

            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.runner._check_ffmpeg_binaries"), \
                 mock.patch("pipeline.runner.ffprobe_video", return_value=fake_probe):
                with self.assertRaises(RuntimeError) as ctx:
                    self.runner.configure_pipeline(
                        work_dir=root,
                        input_video="auto_latest_prepped",
                        target_res="auto_4K",
                        upscaler_engine="flashvsr_plus",
                        vsr_mode="base",
                        local_tmp_dir=root / "tmp",
                        hardware=self.hw_l4,
                    )
                self.assertIn("guardrail", str(ctx.exception).lower())

                session = self.runner.configure_pipeline(
                    work_dir=root,
                    input_video="auto_latest_prepped",
                    target_res="auto_4K",
                    upscaler_engine="flashvsr_plus",
                    vsr_mode="base",
                    local_tmp_dir=root / "tmp",
                    hardware=self.hw_g4,
                )
                self.assertEqual(session.gpu_plan.profile_name, "G4")
                self.assertEqual((session.resolution_profile.final_w, session.resolution_profile.final_h), (2880, 2160))
                self.assertEqual((session.resolution_profile.flash_w, session.resolution_profile.flash_h), (2944, 2176))

            run_dir = root / "chunks" / "old_run_01"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "chunk_0000.mp4").write_bytes(b"0" * 512)
            (run_dir / "manifest.json").write_text(json.dumps({"num_chunks": 1}), encoding="utf-8")

            with redirect_stdout(io.StringIO()):
                listed = self.runner.list_or_clean_checkpoints(root, action="delete_one", target_run_id="old_run_01", confirm_delete=False)
                self.assertTrue(run_dir.exists())
                self.assertTrue(any(e["run_id"] == "old_run_01" for e in listed))

                self.runner.list_or_clean_checkpoints(root, action="delete_one", target_run_id="old_run_01", confirm_delete=True)
                self.assertFalse(run_dir.exists())


# ---------------------------------------------------------------------------
# Suite 5: README.md Documentation & Code Review Audit
# ---------------------------------------------------------------------------


class TestReadmeAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = README_PATH.read_text(encoding="utf-8")
        cls.nb = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
        cls.code_cells = [c for c in cls.nb["cells"] if c["cell_type"] == "code"]

    def test_readme_matches_all_10_cells_and_params(self) -> None:
        last_pos = -1
        for cell_num in range(1, 11):
            marker = f"### Cell {cell_num}"
            pos = self.readme.find(marker)
            self.assertNotEqual(pos, -1, f"README.md missing documentation section '{marker}'")
            self.assertGreater(pos, last_pos, f"README.md section '{marker}' out of order")
            last_pos = pos

        all_param_names: set[str] = set()
        for cell in self.code_cells:
            all_param_names.update(parse_colab_param_lines("".join(cell["source"])).keys())
        for pname in sorted(all_param_names):
            self.assertIn(f"`{pname}`", self.readme, f"README.md missing parameter `{pname}`")

    def test_readme_gpu_table_models_presets_v20_and_cli_examples(self) -> None:
        from pipeline import colab_api as capi_mod
        from pipeline import config as cfg_mod
        from pipeline import dvd_tools as dvd_mod

        for token in (
            "L4",
            "A100_40GB",
            "A100_80GB",
            "H100",
            "sm_90",
            "G4",
            "T4",
            "RTX PRO 6000 Blackwell",
            "sm_120",
            "96 GB",
            "53 GiB",
            "83.5 GiB",
            "167 GiB",
            "176 GiB",
            "combo_b_video_pipeline_v2.0.ipynb",
            "saved_versions/v2.0/",
            "combo_b_video_pipeline_v2.1.ipynb",
            "saved_versions/v2.1/",
            "dvd_tools.py",
            "mv_tools.py",
            "colab_api.py",
            "colaboratory.googleapis.com/v1beta",
        ):
            self.assertIn(token, self.readme, f"README.md missing verified detail: {token!r}")

        for preset in cfg_mod.QUALITY_PRESET_OPTIONS:
            self.assertIn(preset, self.readme)
        for model in cfg_mod.SEEDVR2_ALLOWED_MODELS:
            self.assertIn(model, self.readme)
        for fmt in cfg_mod.EXPORT_FORMAT_OPTIONS:
            self.assertIn(fmt, self.readme)
        for amode in cfg_mod.AUDIO_MODE_OPTIONS:
            self.assertIn(amode, self.readme)
        for grain in cfg_mod.FILM_GRAIN_OPTIONS:
            self.assertIn(grain, self.readme)

        # Parse EVERY `python -m pipeline.dvd_tools ...` CLI example in README.md through the real CLI parser!
        parser = dvd_mod._build_cli_parser()
        cli_lines = [
            line.strip()
            for line in self.readme.splitlines()
            if line.strip().startswith("python -m pipeline.dvd_tools ")
        ]
        self.assertGreaterEqual(len(cli_lines), 4, "Expected >= 4 dvd_tools CLI examples in README.md")
        for cli_line in cli_lines:
            raw_after = cli_line[len("python -m pipeline.dvd_tools ") :]
            tokens = shlex.split(raw_after, posix=False)
            cleaned = [t[1:-1] if (len(t) >= 2 and t[0] == '"' and t[-1] == '"') else t for t in tokens]
            err_buf = io.StringIO()
            try:
                with mock.patch("sys.stderr", err_buf):
                    parser.parse_args(cleaned)
            except SystemExit as exc:
                self.fail(
                    f"README.md dvd_tools CLI example failed argparse validation!\n"
                    f"  Line: {cli_line}\n  Args: {cleaned}\n  Error: {err_buf.getvalue().strip()} (rc={exc.code})"
                )

        # Parse EVERY `python -m pipeline.colab_api ...` CLI example in README.md through the real CLI parser!
        capi_parser = capi_mod._build_cli_parser()
        capi_lines = [
            line.strip()
            for line in self.readme.splitlines()
            if line.strip().startswith("python -m pipeline.colab_api ")
        ]
        self.assertGreaterEqual(len(capi_lines), 8, "Expected >= 8 colab_api CLI examples in README.md")
        for cli_line in capi_lines:
            raw_after = cli_line[len("python -m pipeline.colab_api ") :]
            tokens = shlex.split(raw_after, posix=False)
            cleaned = [t[1:-1] if (len(t) >= 2 and t[0] == '"' and t[-1] == '"') else t for t in tokens]
            err_buf = io.StringIO()
            try:
                with mock.patch("sys.stderr", err_buf):
                    capi_parser.parse_args(cleaned)
            except SystemExit as exc:
                self.fail(
                    f"README.md colab_api CLI example failed argparse validation!\n"
                    f"  Line: {cli_line}\n  Args: {cleaned}\n  Error: {err_buf.getvalue().strip()} (rc={exc.code})"
                )


# ---------------------------------------------------------------------------
# Suite 6: Frozen v2.0 & v2.1 Release Archive Integrity
# ---------------------------------------------------------------------------


class TestFrozenV20Snapshot(unittest.TestCase):
    def test_v20_archive_files_complete_and_byte_identical(self) -> None:
        self.assertTrue(V20_NOTEBOOK_PATH.is_file(), "Missing frozen combo_b_video_pipeline_v2.0.ipynb")
        self.assertTrue(V20_ARCHIVE_DIR.is_dir(), "Missing saved_versions/v2.0/ directory")

        archived_nb = V20_ARCHIVE_DIR / "combo_b_video_pipeline.ipynb"
        self.assertTrue(archived_nb.is_file())
        self.assertEqual(
            V20_NOTEBOOK_PATH.read_bytes(),
            archived_nb.read_bytes(),
            "combo_b_video_pipeline_v2.0.ipynb differs from saved_versions/v2.0/combo_b_video_pipeline.ipynb",
        )

        # Ensure zero __pycache__ dirs inside saved_versions/v2.0
        pycaches = list(V20_ARCHIVE_DIR.rglob("__pycache__"))
        self.assertEqual(pycaches, [], f"Unexpected __pycache__ in frozen v2.0 archive: {pycaches}")

        expected_top = {"combo_b_video_pipeline.ipynb", "build_notebook.py", "validate_pipeline.py", "README.md"}
        actual_top = {p.name for p in V20_ARCHIVE_DIR.iterdir() if p.is_file()}
        self.assertTrue(expected_top.issubset(actual_top), f"Missing v2.0 top-level files: {expected_top - actual_top}")

        expected_v20_mods = {
            "__init__.py", "config.py", "gpu.py", "media_tools.py",
            "upscalers.py", "interpolators.py", "encoding.py", "runner.py",
        }
        actual_v20_mods = {p.name for p in (V20_ARCHIVE_DIR / "pipeline").glob("*.py")}
        self.assertEqual(actual_v20_mods, expected_v20_mods)

    def test_v20_archive_validate_pipeline_passes(self) -> None:
        if sys.platform == "darwin":
            # Frozen v2.0 predates the v2.2.0 macOS APFS canonical-case fix in
            # resolve_input_video(); skip only that single legacy assertion in-memory
            # without modifying any file inside saved_versions/v2.0/.
            darwin_runner = (
                "import sys, unittest\n"
                "sys.dont_write_bytecode = True\n"
                "import validate_pipeline as vp\n"
                "vp.TestMediaToolsAnd720x480.test_drive_file_resolution_and_typo_suggestions = "
                "unittest.skip('macOS APFS case-insensitive PosixPath quirk fixed in v2.2.0')"
                "(vp.TestMediaToolsAnd720x480.test_drive_file_resolution_and_typo_suggestions)\n"
                "suite = unittest.defaultTestLoader.loadTestsFromModule(vp)\n"
                "res = unittest.TextTestRunner(verbosity=2).run(suite)\n"
                "sys.exit(0 if res.wasSuccessful() else 1)\n"
            )
            cmd = [sys.executable, "-B", "-W", "error", "-c", darwin_runner]
        else:
            cmd = [sys.executable, "-B", "-W", "error", str(V20_ARCHIVE_DIR / "validate_pipeline.py")]

        proc = subprocess.run(
            cmd,
            cwd=str(V20_ARCHIVE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Frozen v2.0 validate_pipeline.py failed!\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("OK", proc.stderr)


class TestFrozenV21Snapshot(unittest.TestCase):
    def test_v21_archive_files_complete_byte_identical_and_unpacks(self) -> None:
        self.assertTrue(V21_NOTEBOOK_PATH.is_file(), "Missing frozen combo_b_video_pipeline_v2.1.ipynb")
        self.assertTrue(V21_ARCHIVE_DIR.is_dir(), "Missing saved_versions/v2.1/ directory")

        archived_nb = V21_ARCHIVE_DIR / "combo_b_video_pipeline.ipynb"
        self.assertTrue(archived_nb.is_file())
        self.assertEqual(
            V21_NOTEBOOK_PATH.read_bytes(),
            archived_nb.read_bytes(),
            "combo_b_video_pipeline_v2.1.ipynb differs from saved_versions/v2.1/combo_b_video_pipeline.ipynb",
        )

        pycaches = list(V21_ARCHIVE_DIR.rglob("__pycache__"))
        self.assertEqual(pycaches, [], f"Unexpected __pycache__ in frozen v2.1 archive: {pycaches}")

        expected_top = {"combo_b_video_pipeline.ipynb", "build_notebook.py", "validate_pipeline.py", "README.md"}
        actual_top = {p.name for p in V21_ARCHIVE_DIR.iterdir() if p.is_file()}
        self.assertTrue(expected_top.issubset(actual_top), f"Missing v2.1 top-level files: {expected_top - actual_top}")

        expected_v21_mods = {
            "__init__.py", "config.py", "gpu.py", "media_tools.py", "dvd_tools.py",
            "mv_tools.py", "upscalers.py", "interpolators.py", "encoding.py", "runner.py",
        }
        actual_v21_mods = {p.name for p in (V21_ARCHIVE_DIR / "pipeline").glob("*.py")}
        self.assertEqual(actual_v21_mods, expected_v21_mods)

        # Verify frozen v2.1 notebook unpacks and imports cleanly as version 2.1.0
        nb = json.loads(archived_nb.read_text(encoding="utf-8"))
        cell1_src = "".join([c for c in nb["cells"] if c["cell_type"] == "code"][0]["source"])
        ns: dict = {"__name__": "v21_unpack_check"}
        exec(compile(cell1_src, "v21_cell1.py", "exec"), ns)
        with tempfile.TemporaryDirectory() as td:
            pkg = ns["unpack_pipeline"](td)
            self.assertEqual({p.name for p in pkg.glob("*.py")}, expected_v21_mods)
            proc = subprocess.run(
                [sys.executable, "-I", "-W", "error", "-c", f"import sys; sys.path.insert(0, {td!r}); import pipeline; assert pipeline.__version__ == '2.1.0'"],
                cwd=td,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"v2.1 isolated import failed:\n{proc.stderr}")


# ---------------------------------------------------------------------------
# Suite 7: Phase 2 DVD / VIDEO_TS Tools (`pipeline/dvd_tools.py`)
# ---------------------------------------------------------------------------


class TestDvdToolsPhase2(unittest.TestCase):
    def setUp(self) -> None:
        from pipeline import dvd_tools as dvd
        from pipeline import media_tools as mt

        self.dvd = dvd
        self.mt = mt

    def test_normalize_dvd_source_variants(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vts_dir = root / "MY_DVD" / "VIDEO_TS"
            build_synthetic_dvd_ifos(vts_dir)
            iso_file = root / "disc.iso"
            iso_file.write_bytes(b"ISO9660")

            self.assertEqual(self.dvd.normalize_dvd_source(vts_dir), (vts_dir, "video_ts"))
            self.assertEqual(self.dvd.normalize_dvd_source(root / "MY_DVD"), (vts_dir, "video_ts"))
            self.assertEqual(self.dvd.normalize_dvd_source(vts_dir / "VIDEO_TS.IFO"), (vts_dir, "video_ts"))
            self.assertEqual(self.dvd.normalize_dvd_source(iso_file), (iso_file, "iso"))

    def test_lsdvd_xml_makemkv_robot_and_offline_ifo_parsers(self) -> None:
        # 1. lsdvd XML (with leading libdvdread warning noise)
        xml_sample = """libdvdread: Can't open file VIDEO_TS.BUP.
<?xml version="1.0" encoding="UTF-8"?>
<lsdvd>
  <track>
    <ix>1</ix>
    <length>245.500</length>
    <vts>1</vts>
    <width>720</width>
    <height>480</height>
    <aspect>4/3</aspect>
    <fps>29.970</fps>
    <chapter><ix>1</ix><length>120.5</length></chapter>
    <chapter><ix>2</ix><length>125.0</length></chapter>
    <audio><ix>1</ix><langcode>en</langcode><format>ac3</format><channels>2</channels></audio>
    <audio><ix>2</ix><langcode>en</langcode><format>lpcm</format><channels>2</channels></audio>
  </track>
</lsdvd>"""
        insp_ls = self.dvd.parse_lsdvd_xml(xml_sample, source_path="/tmp/VIDEO_TS")
        self.assertEqual(insp_ls.backend_used, "lsdvd")
        self.assertEqual(len(insp_ls.titles), 1)
        t1 = insp_ls.titles[0]
        self.assertEqual((t1.title_id, t1.chapters, t1.resolution), (1, 2, "720x480"))
        self.assertEqual(len(t1.audio_tracks), 2)
        ogm = self.dvd.format_ogm_chapters(t1.chapter_list)
        self.assertIn("CHAPTER01=00:00:00.000", ogm)
        self.assertIn("CHAPTER02=00:02:00.500", ogm)

        # 2. MakeMKV robot output
        mkv_sample = (
            'TINFO:0,2,0,"Greatest Hits Vol 1"\n'
            'TINFO:0,8,0,"12"\n'
            'TINFO:0,9,0,"0:48:15"\n'
            'TINFO:0,10,0,"3.2 GB"\n'
            'SINFO:0,0,1,6201,"Video"\n'
            'SINFO:0,0,19,0,"720x480"\n'
            'SINFO:0,0,20,0,"4:3"\n'
            'SINFO:0,0,21,0,"29.97 (30000/1001)"\n'
            'SINFO:0,1,1,6202,"Audio"\n'
            'SINFO:0,1,3,0,"eng"\n'
            'SINFO:0,1,6,0,"DD Stereo"\n'
            'SINFO:0,1,30,0,"2"\n'
        )
        insp_mk = self.dvd.parse_makemkv_info(mkv_sample, source_path="D:/disc.iso")
        self.assertEqual(insp_mk.backend_used, "makemkv")
        self.assertEqual(insp_mk.source_kind, "iso")
        self.assertEqual(len(insp_mk.titles), 1)
        self.assertEqual(insp_mk.titles[0].duration_sec, 2895.0)
        self.assertEqual(insp_mk.titles[0].chapters, 12)
        self.assertEqual(insp_mk.titles[0].makemkv_title_id, 0)

        # 3. Pure-Python offline binary IFO parser
        with tempfile.TemporaryDirectory() as td:
            vts_dir = Path(td) / "VIDEO_TS"
            build_synthetic_dvd_ifos(vts_dir)
            with mock.patch("pipeline.dvd_tools.find_makemkvcon", return_value=None), \
                 mock.patch("pipeline.dvd_tools.shutil.which", return_value=None):
                insp_ifo = self.dvd.inspect_dvd_source(vts_dir)
            self.assertEqual(insp_ifo.backend_used, "python_ifo")
            self.assertEqual(len(insp_ifo.titles), 2)
            self.assertEqual(insp_ifo.titles[0].duration_sec, 255.0)
            self.assertEqual(insp_ifo.titles[0].chapters, 3)
            self.assertEqual(insp_ifo.titles[0].resolution, "720x480")
            self.assertEqual(insp_ifo.titles[0].aspect_ratio, "4:3")
            self.assertEqual(insp_ifo.titles[0].audio_tracks[0].codec, "ac3")
            self.assertEqual(insp_ifo.titles[0].audio_tracks[1].codec, "pcm")
            self.assertEqual(insp_ifo.titles[1].duration_sec, 210.0)

    def test_extract_backends_chapter_split_and_remux(self) -> None:
        fake_probe = self.mt.parse_ffprobe_json(make_ffprobe_json(720, 480, duration="255.0"))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vts_dir = root / "MY_MV_DVD" / "VIDEO_TS"
            build_synthetic_dvd_ifos(vts_dir)
            out_dir = root / "out"

            # 1. Mocked Linux mplayer + dvdxchap + mkvmerge extraction
            cmds: list[list[str]] = []

            def fake_run_cmd(cmd, **_kw):
                str_cmd = [str(c) for c in cmd]
                cmds.append(str_cmd)
                if str_cmd[0] == "mplayer":
                    Path(str_cmd[str_cmd.index("-dumpfile") + 1]).write_bytes(b"vob_data")
                elif str_cmd[0] == "mkvmerge":
                    Path(str_cmd[str_cmd.index("-o") + 1]).write_bytes(b"mkv_data")
                return "ok"

            def fake_which(name: str):
                return f"/usr/bin/{name}" if name in ("mplayer", "mkvmerge", "dvdxchap") else None

            fake_chap_proc = subprocess.CompletedProcess(
                ["dvdxchap"], 0, stdout="CHAPTER01=00:00:00.000\nCHAPTER01NAME=Chapter 01\n", stderr=""
            )
            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.dvd_tools.find_makemkvcon", return_value=None), \
                 mock.patch("pipeline.dvd_tools.shutil.which", side_effect=fake_which), \
                 mock.patch("pipeline.dvd_tools.subprocess.run", return_value=fake_chap_proc), \
                 mock.patch("pipeline.dvd_tools.run_cmd", side_effect=fake_run_cmd), \
                 mock.patch("pipeline.dvd_tools.probe_valid_video", return_value=fake_probe):
                extracted = self.dvd.extract_dvd_to_mkv(
                    vts_dir, out_dir, titles="1", backend="mplayer_mkvmerge", auto_install_colab=False
                )
            self.assertEqual(len(extracted), 1)
            self.assertTrue(extracted[0].is_file())
            self.assertEqual(cmds[0][0], "mplayer")
            self.assertIn("-dumpstream", cmds[0])
            self.assertIn("dvd://1", cmds[0])
            self.assertEqual(cmds[1][0], "mkvmerge")
            self.assertIn("--chapters", cmds[1])

            # 2. Mocked MakeMKV extraction (checks file: vs iso: specifier)
            iso_p = root / "greatest_hits.iso"
            iso_p.write_bytes(b"iso_bytes")
            mk_cmds: list[list[str]] = []

            def fake_mk_run(cmd, **_kw):
                str_cmd = [str(c) for c in cmd]
                mk_cmds.append(str_cmd)
                Path(str_cmd[-1], "title_t00.mkv").write_bytes(b"makemkv_out")
                return "ok"

            mk_info = subprocess.CompletedProcess(
                ["makemkvcon64.exe"], 0, stdout='TINFO:0,8,0,"5"\nTINFO:0,9,0,"0:04:00"\n', stderr=""
            )
            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.dvd_tools.find_makemkvcon", return_value="makemkvcon64.exe"), \
                 mock.patch("pipeline.dvd_tools.subprocess.run", return_value=mk_info), \
                 mock.patch("pipeline.dvd_tools.run_cmd", side_effect=fake_mk_run), \
                 mock.patch("pipeline.dvd_tools.probe_valid_video", return_value=fake_probe):
                mk_out = self.dvd.extract_dvd_to_mkv(
                    iso_p, root / "mk_out", titles="all", min_duration_sec=60, backend="makemkv", auto_install_colab=False
                )
            self.assertEqual(len(mk_out), 1)
            self.assertIn(f"iso:{iso_p}", mk_cmds[0])
            self.assertIn("--minlength=60", mk_cmds[0])

            # 3. Chapter splitter (mkvmerge path drops short <30s chapter)
            comp_mkv = root / "compilation.mkv"
            comp_mkv.write_bytes(b"comp")
            split_dir = root / "chapters"

            def fake_split_run(cmd, **_kw):
                (split_dir / "compilation_ch001.mkv").write_bytes(b"ch1")
                (split_dir / "compilation_ch002.mkv").write_bytes(b"ch2")
                return "ok"

            long_probe = self.mt.parse_ffprobe_json(make_ffprobe_json(720, 480, duration="215.0"))
            short_probe = self.mt.parse_ffprobe_json(make_ffprobe_json(720, 480, duration="5.0"))

            def fake_probe_split(path, *_a, **_kw):
                return long_probe if "ch001" in str(path) else short_probe

            with mock.patch("pipeline.dvd_tools.shutil.which", side_effect=lambda n: "/usr/bin/mkvmerge" if n == "mkvmerge" else None), \
                 mock.patch("pipeline.dvd_tools.run_cmd", side_effect=fake_split_run), \
                 mock.patch("pipeline.dvd_tools.probe_valid_video", side_effect=fake_probe_split):
                parts = self.dvd.split_mkv_by_chapters(comp_mkv, split_dir, min_chapter_sec=30.0)
            self.assertEqual(len(parts), 1)
            self.assertEqual(parts[0].name, "compilation_ch001.mkv")
            self.assertFalse((split_dir / "compilation_ch002.mkv").exists())

            # 4. Remux command builder
            remux_cmd = self.dvd.build_remux_cmd("raw.vob", "fixed.mp4", audio_track_index=1, fix_pts=True)
            self.assertIn("-fflags", remux_cmd)
            self.assertIn("+genpts", remux_cmd)
            self.assertIn("0:a:1", remux_cmd)
            self.assertIn("copy", remux_cmd)
            self.assertIn("-movflags", remux_cmd)


# ---------------------------------------------------------------------------
# Suite 8: Phase 2 90s/2000s MV Tools, Film Grain, Studio Audio Sync & Batch
# ---------------------------------------------------------------------------


class TestMvToolsAndBatchPhase2(unittest.TestCase):
    def setUp(self) -> None:
        from pipeline import config as cfg_mod
        from pipeline import encoding as enc_mod
        from pipeline import media_tools as mt_mod
        from pipeline import mv_tools as mv_mod
        from pipeline import runner as run_mod

        self.cfg_mod = cfg_mod
        self.enc = enc_mod
        self.mt = mt_mod
        self.mv = mv_mod
        self.runner = run_mod
        self.hw_g4 = make_hw("NVIDIA RTX PRO 6000 Blackwell Server Edition", 95.6, 12, 0, 176.5)

    def test_film_grain_luma_only_and_stage4_order(self) -> None:
        self.assertIsNone(self.mv.build_film_grain_filter("none"))
        for strength, c0s in (("subtle_35mm", 4), ("medium_35mm", 7), ("heavy_35mm", 11)):
            flt = self.mv.build_film_grain_filter(strength)
            self.assertEqual(flt, f"noise=c0s={c0s}:c0f=t+u")
            self.assertNotIn("alls=", flt)
            self.assertNotIn("allf=", flt)

        # Stage 4 must apply grain strictly AFTER scale=W:H:flags=lanczos
        cmd = self.enc.build_final_encode_cmd(
            ["-i", "c.mp4"],
            "src.mkv",
            "out.mp4",
            2880,
            2160,
            export_format="h265_10bit",
            audio_mode="copy_original",
            film_grain="subtle_35mm",
            loudnorm_filter="loudnorm=I=-14.0:TP=-1.0:LRA=11.0:measured_I=-18.0:measured_TP=-2.0:measured_LRA=8.0:measured_thresh=-28.0:offset=0.5:linear=true:print_format=summary",
            audio_sample_rate=48000,
        )
        vf = cmd[cmd.index("-vf") + 1]
        self.assertEqual(vf, "scale=2880:2160:flags=lanczos,noise=c0s=4:c0f=t+u")
        self.assertLess(vf.index("scale=2880:2160"), vf.index("noise=c0s=4"))
        # Loudnorm enforces -ar 48000 and auto-switches away from -c:a copy to aac
        self.assertEqual(cmd[cmd.index("-ar") + 1], "48000")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")

        # Default film_grain="none" preserves exact v2.0 RUN_ID backward compatibility
        prof = self.cfg_mod.compute_resolution_profile("4K_4:3")
        cfg = self.cfg_mod.PipelineConfig(
            target_res="4K_4:3",
            upscaler_engine="flashvsr_plus",
            vsr_mode="turbo",
            temporal_compression=4,
            interp_engine="gimm_vfi",
            interp_multi=2,
            chunk_seconds=30,
        )
        self.assertEqual(cfg.film_grain, "none")
        self.assertEqual(
            cfg.compute_run_id("Complicated.mkv", prof),
            "Complicated_4K_4x3_turbo_tc4_gimm_vfi_2x_prog_c30s",
        )

    def test_mv_cleanup_presets_verified_filters_and_delogo_clamping(self) -> None:
        # All 6 presets build valid filtergraphs
        for preset in self.mv.MV_CLEANUP_PRESET_OPTIONS:
            filters, _ = self.mv.build_mv_cleanup_filtergraph(720, 480, preset=preset)
            if preset == "custom":
                self.assertEqual(filters, [])
            else:
                self.assertGreater(len(filters), 0)

        # VHS preset checks: 7.5 IRE lutyuv, bottom+side crop, chromashift, chromanr, hqdn3d, deband, 601->709
        vhs_filters, vhs_meta = self.mv.build_mv_cleanup_filtergraph(
            720, 480, preset="vhs_analog_tape", delogo_rect="0:0:900:900"
        )
        vf = ",".join(vhs_filters)
        self.assertIn("lutyuv=y='clip(16+(val-32)*219/203,16,235)'", vf)
        self.assertIn("crop=704:468:8:0", vf)
        self.assertIn("chromashift=cbh=-2:cbv=0:crh=-2:crv=0:edge=smear", vf)
        self.assertIn("chromanr=thres=30:", vf)
        self.assertIn("hqdn3d=3:2:5:4", vf)
        self.assertIn("deband=1thr=0.02:", vf)
        self.assertIn("out_color_matrix=bt709", vf)
        # delogo MUST be strictly clamped inside [1..W-1] & NEVER include removed band/t options
        self.assertIn("delogo=x=1:y=1:w=702:h=466:show=0", vf)
        self.assertNotIn(":band=", vf)
        self.assertNotIn(":t=", vf)
        self.assertEqual((vhs_meta["output_width"], vhs_meta["output_height"]), (704, 468))

        # Cadence 4-way comparison filtergraph
        fc = self.mv.build_cadence_4way_filter_complex(640, 480, 59.94, use_labels=True)
        for tok in ("split=4", "fieldmatch=order=tff", "bwdif=mode=send_field:parity=tff", "bwdif=mode=send_field:parity=bff", "xstack=inputs=4"):
            self.assertIn(tok, fc)

    def test_broadcast_signalstats_blackdetect_and_loudnorm_parsers(self) -> None:
        # 1. NTSC 7.5 IRE pedestal detection
        pedestal_log = (
            "lavfi.signalstats.YMIN=29\nlavfi.signalstats.YLOW=32\n"
            "lavfi.signalstats.YAVG=118\nlavfi.signalstats.YHIGH=224\n"
            "lavfi.signalstats.YMAX=233\nlavfi.signalstats.SATMAX=110\nlavfi.signalstats.BRNG=0.0\n"
        )
        rep = self.mv.parse_signalstats_output(pedestal_log)
        self.assertTrue(rep.ntsc_pedestal_suspected)
        self.assertEqual(rep.recommended_fix, "ntsc_pedestal_7_5_ire")

        # Healthy studio 16-235 levels
        ok_log = (
            "lavfi.signalstats.YMIN=16\nlavfi.signalstats.YLOW=18\n"
            "lavfi.signalstats.YAVG=110\nlavfi.signalstats.YHIGH=230\n"
            "lavfi.signalstats.YMAX=235\nlavfi.signalstats.BRNG=0.0\n"
        )
        rep_ok = self.mv.parse_signalstats_output(ok_log)
        self.assertFalse(rep_ok.ntsc_pedestal_suspected)
        self.assertEqual(rep_ok.recommended_fix, "none")

        # 2. blackdetect leading & trailing slates
        bd_log = (
            "[blackdetect @ 0x1] black_start:0 black_end:4.25 black_duration:4.25\n"
            "[blackdetect @ 0x1] black_start:102.0 black_end:103.0 black_duration:1.0\n"
            "[blackdetect @ 0x1] black_start:218.5 black_end:225.0 black_duration:6.5\n"
        )
        slate = self.mv.parse_blackdetect_output(bd_log, total_duration=225.0)
        self.assertTrue(slate.has_trim_suggestion)
        self.assertAlmostEqual(slate.recommended_trim_start, 4.25, places=2)
        self.assertAlmostEqual(slate.recommended_trim_end, 218.5, places=2)

        # 3. 2-pass loudnorm JSON parsing & -inf guard
        ln_stderr = """[Parsed_loudnorm_0 @ 0x1]
{
    "input_i" : "-18.42",
    "input_tp" : "-1.85",
    "input_lra" : "7.60",
    "input_thresh" : "-28.90",
    "output_i" : "-14.01",
    "output_tp" : "-1.00",
    "output_lra" : "7.10",
    "output_thresh" : "-24.50",
    "normalization_type" : "dynamic",
    "target_offset" : "0.41"
}"""
        stats = self.mv.parse_loudnorm_json(ln_stderr)
        af2 = self.mv.build_loudnorm_pass2_filter(stats, target_lufs=-14.0)
        self.assertIn("measured_I=-18.42", af2)
        self.assertIn("offset=0.41", af2)
        self.assertIn("linear=true", af2)

        silent_stderr = '{"input_i":"-inf","input_tp":"-inf","input_lra":"0.00","input_thresh":"-inf","target_offset":"0.00"}'
        with self.assertRaises(RuntimeError):
            self.mv.parse_loudnorm_json(silent_stderr)

    def test_audio_sync_fft_pal_detection_and_lazy_numpy_guard(self) -> None:
        # 1. Clean ImportError when numpy is unavailable
        with mock.patch.dict(sys.modules, {"numpy": None}):
            with self.assertRaises(ImportError) as ctx:
                self.mv.correlate_audio_arrays([0.0] * 4000, [0.0] * 4000, sample_rate=8000)
            self.assertIn("numpy", str(ctx.exception).lower())

        # 2. PAL tempo filter syntax
        self.assertIn("atempo=1.042708", self.mv.build_pal_tempo_filter(self.mv.PAL_SPEEDUP_RATIO, pitch_preserving=True))
        self.assertIn("asetrate=", self.mv.build_pal_tempo_filter(self.mv.PAL_SPEEDUP_RATIO, pitch_preserving=False))

        # 3. Real FFT cross-correlation sign convention (+offset_ms & -offset_ms) using stdlib FFT shim
        fake_np = _make_stdlib_numpy_shim()
        sr = 1000
        # Deterministic broadband pseudo-random impulse burst
        base_sig = [math.sin(0.07 * i * i + 0.3 * i) * (1.0 if 200 <= i < 800 else 0.05) for i in range(1024)]
        # Positive offset (+80 ms): music starts 80 samples LATER in video than external studio track
        delayed_vid = [0.0] * 80 + base_sig[:-80]
        # Negative offset (-60 ms): video starts 60 samples FURTHER into the song than external track
        advanced_vid = base_sig[60:] + [0.0] * 60

        with mock.patch.dict(sys.modules, {"numpy": fake_np, "numpy.fft": fake_np.fft}):
            rep_pos = self.mv.correlate_audio_arrays(delayed_vid, base_sig, sample_rate=sr, check_pal_speedup=False)
            self.assertAlmostEqual(rep_pos.offset_ms, 80.0, delta=3.0)
            self.assertGreater(rep_pos.confidence, 0.5)

            rep_neg = self.mv.correlate_audio_arrays(advanced_vid, base_sig, sample_rate=sr, check_pal_speedup=False)
            self.assertAlmostEqual(rep_neg.offset_ms, -60.0, delta=3.0)
            self.assertGreater(rep_neg.confidence, 0.5)

    def test_batch_queue_resolution_and_runner_flow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s1 = root / "01_Complicated.mkv"
            s2 = root / "02_Sk8er_Boi.mkv"
            s3 = root / "03_Im_With_You_cleaned.mp4"
            s_comma = root / "Me, Myself & I.mp4"
            for f in (s1, s2, s3, s_comma):
                f.write_bytes(b"video" * 100)

            self.assertEqual(self.cfg_mod.resolve_batch_inputs(root, "batch_all"), [s1, s2, s3, s_comma])
            self.assertEqual(self.cfg_mod.resolve_batch_inputs(root, "1,2"), [s1, s2])
            self.assertEqual(self.cfg_mod.resolve_batch_inputs(root, "02_Sk8er_Boi.mkv, 01_Complicated.mkv"), [s2, s1])
            self.assertEqual(self.cfg_mod.resolve_batch_inputs(root, "Me, Myself & I.mp4"), [s_comma])

            fake_probe = self.mt.parse_ffprobe_json(make_ffprobe_json(640, 480, sar="1:1", avg_fps="24000/1001", field_order="progressive"))
            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.runner._check_ffmpeg_binaries"), \
                 mock.patch("pipeline.runner.ffprobe_video", return_value=fake_probe):
                batch_session = self.runner.configure_pipeline(
                    work_dir=root,
                    input_video="1,2",
                    target_res="auto_4K",
                    upscaler_engine="flashvsr_plus",
                    vsr_mode="turbo",
                    film_grain="subtle_35mm",
                    normalize_lufs="-14",
                    auto_disconnect=True,
                    local_tmp_dir=root / "tmp",
                    hardware=self.hw_g4,
                )
            self.assertTrue(batch_session.is_batch)
            self.assertEqual(len(batch_session.batch_sessions), 2)
            self.assertEqual(batch_session.config.film_grain, "subtle_35mm")
            self.assertEqual(batch_session.normalize_lufs, -14.0)

            # Verify run_batch_pipeline installs models ONCE and defers AUTO_DISCONNECT until the end
            fake_up_rt = mock.MagicMock()
            fake_in_rt = mock.MagicMock()
            single_calls: list[tuple[str, bool]] = []

            def fake_single(sub, *, allow_auto_install=True, defer_disconnect=False):
                single_calls.append((sub.input_path.name, defer_disconnect))
                out_p = root / f"{sub.run_id}_h265_10bit.mp4"
                out_p.write_bytes(b"final_video")
                return self.runner.PipelineResult(
                    run_id=sub.run_id,
                    final_output_path=out_p,
                    final_probe=fake_probe,
                    chunks_dir=sub.chunks_dir,
                    num_chunks=1,
                    elapsed_seconds=1.0,
                    resumed_chunks=0,
                    processed_chunks=1,
                )

            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.runner.setup_upscaler", return_value=fake_up_rt) as m_up, \
                 mock.patch("pipeline.runner.setup_interpolator", return_value=fake_in_rt) as m_in, \
                 mock.patch("pipeline.runner._run_single_pipeline", side_effect=fake_single), \
                 mock.patch("pipeline.runner._safe_auto_disconnect") as m_disc:
                self.runner.install_models(batch_session)
                res = self.runner.run_pipeline(batch_session)
            self.assertEqual(m_up.call_count, 1, "Models must be installed ONCE for entire batch")
            self.assertEqual(m_in.call_count, 1)
            self.assertEqual(single_calls, [("01_Complicated.mkv", True), ("02_Sk8er_Boi.mkv", True)])
            self.assertEqual(m_disc.call_count, 1, "AUTO_DISCONNECT must fire once after final batch item")
            self.assertEqual(len(res.results), 2)

    def test_convert_or_swap_audio_honors_loudnorm_with_delay(self) -> None:
        """Verify normalize_lufs is NOT silently dropped when audio_delay_ms != 0 without external audio."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = root / "clip.mp4"
            vid.write_bytes(b"clip_bytes")
            fake_probe = self.mt.parse_ffprobe_json(make_ffprobe_json(1920, 1080, codec="h264", audio_codec="ac3"))
            ln_stderr = '{"input_i":"-18.0","input_tp":"-2.0","input_lra":"7.0","input_thresh":"-28.0","target_offset":"0.4"}'
            ran_cmds: list[list[str]] = []

            def fake_run(cmd, **_kw):
                str_cmd = [str(c) for c in cmd]
                ran_cmds.append(str_cmd)
                Path(str_cmd[-1]).write_bytes(b"out_bytes")
                return "ok"

            with redirect_stdout(io.StringIO()), \
                 mock.patch("pipeline.encoding.ffprobe_video", return_value=fake_probe), \
                 mock.patch("pipeline.mv_tools.ffprobe_video", return_value=fake_probe), \
                 mock.patch("pipeline.encoding.probe_valid_video", return_value=fake_probe), \
                 mock.patch("pipeline.mv_tools.probe_valid_video", return_value=fake_probe), \
                 mock.patch("pipeline.encoding.subprocess.run", return_value=subprocess.CompletedProcess(["ffmpeg"], 0, stdout="", stderr=ln_stderr)), \
                 mock.patch("pipeline.mv_tools.subprocess.run", return_value=subprocess.CompletedProcess(["ffmpeg"], 0, stdout="", stderr=ln_stderr)), \
                 mock.patch("pipeline.encoding.run_cmd", side_effect=fake_run), \
                 mock.patch("pipeline.mv_tools.run_cmd", side_effect=fake_run):
                self.enc.convert_or_swap_audio(
                    vid,
                    root / "out.mp4",
                    audio_mode="aac_320k",
                    audio_delay_ms=120.0,
                    normalize_lufs=-14.0,
                )
            self.assertTrue(
                any("-af" in c and any("loudnorm=" in tok for tok in c) for c in ran_cmds),
                f"Expected loudnorm filter to be applied even when audio_delay_ms=120.0, got cmds: {ran_cmds}",
            )


# ---------------------------------------------------------------------------
# Suite 9: Google Colab Public API Edition (`pipeline/colab_api.py`, v2.2.0)
# ---------------------------------------------------------------------------


class TestColabPublicApiV22(unittest.TestCase):
    def setUp(self) -> None:
        from pipeline import colab_api as capi

        self.capi = capi

    def test_credentials_pkce_refresh_adc_and_secret_masking(self) -> None:
        capi = self.capi
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. Parse Desktop OAuth client_secret.json
            csec_file = root / "client_secret.json"
            csec_file.write_text(
                json.dumps(
                    {
                        "installed": {
                            "client_id": "12345.apps.googleusercontent.com",
                            "client_secret": "GOCSPX-test-secret",
                            "project_id": "demo-colab-proj",
                        }
                    }
                ),
                encoding="utf-8",
            )
            cid, csec, pid = capi.parse_client_secrets_file(csec_file)
            self.assertEqual((cid, csec, pid), ("12345.apps.googleusercontent.com", "GOCSPX-test-secret", "demo-colab-proj"))

            # 2. Expired saved token triggers pure-stdlib refresh and updates token file
            tok_file = root / "token.json"
            tok_file.write_text(
                json.dumps(
                    {
                        "type": "authorized_user",
                        "client_id": cid,
                        "client_secret": csec,
                        "refresh_token": "1//fake-refresh-token-xyz",
                        "access_token": "ya29.expired-token",
                        "expires_at": 100.0,
                        "scopes": [capi.COLAB_SCOPE, capi.DRIVE_SCOPE],
                        "quota_project_id": "demo-colab-proj",
                        "email": "tester@example.com",
                    }
                ),
                encoding="utf-8",
            )
            seen_refresh: list[tuple[str, str]] = []

            def fake_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
                seen_refresh.append((method, url))
                return capi.HttpResponse(
                    status=200,
                    headers={"content-type": "application/json"},
                    body=json.dumps({"access_token": "ya29.fresh-access-token", "expires_in": 3600}).encode("utf-8"),
                )

            with mock.patch.dict(os.environ, {"COLAB_API_ACCESS_TOKEN": "", "COLAB_QUOTA_PROJECT": ""}, clear=False):
                creds = capi.load_credentials(auth_mode="oauth2", token_path=tok_file, transport=fake_transport)
            self.assertEqual(creds.access_token, "ya29.fresh-access-token")
            self.assertEqual(creds.quota_project, "demo-colab-proj")
            self.assertEqual(len(seen_refresh), 1)
            self.assertEqual(seen_refresh[0][1], capi.OAUTH_TOKEN_URL)

            # 3. Direct env token mode
            with mock.patch.dict(os.environ, {"COLAB_API_ACCESS_TOKEN": "ya29.env-tok", "COLAB_QUOTA_PROJECT": "qp-99"}, clear=False):
                env_creds = capi.load_credentials(auth_mode="env", auto_refresh=False)
            self.assertEqual(env_creds.access_token, "ya29.env-tok")
            self.assertEqual(env_creds.quota_project, "qp-99")

        # 4. Secret masking redacts all token types
        raw = "Authorization: Bearer ya29.abc123XYZ | refresh=1//0gSECRET | X-Colab-Runtime-Proxy-Token: ptok_999"
        masked = capi.mask_secrets(raw)
        self.assertNotIn("ya29.abc123XYZ", masked)
        self.assertNotIn("1//0gSECRET", masked)
        self.assertNotIn("ptok_999", masked)
        self.assertIn("[REDACTED]", masked)

    def test_gpu_ladder_selection_server_queue_wait_idempotent_retry_and_fallback(self) -> None:
        capi = self.capi
        specs = [
            capi.RuntimeSpec(capi.RuntimeSpecKey("VARIANT_GPU", "G4", "SHAPE_STANDARD"), eligible=True),
            capi.RuntimeSpec(capi.RuntimeSpecKey("VARIANT_GPU", "A100", "SHAPE_STANDARD"), eligible=True),
            capi.RuntimeSpec(capi.RuntimeSpecKey("VARIANT_GPU", "A100", "SHAPE_HIGHMEM"), eligible=True),
            capi.RuntimeSpec(capi.RuntimeSpecKey("VARIANT_GPU", "L4", "SHAPE_STANDARD"), eligible=True),
            capi.RuntimeSpec(capi.RuntimeSpecKey("VARIANT_GPU", "H100", "SHAPE_STANDARD"), eligible=False),
            capi.RuntimeSpec(capi.RuntimeSpecKey("VARIANT_GPU", "T4", "SHAPE_HIGHMEM"), eligible=True),
        ]
        policy = capi.GpuAcquisitionPolicy(gpu_ladder=capi.parse_gpu_ladder("G4,H100,A100,L4"), high_mem=True)
        chosen = capi.select_candidate_specs(specs, policy)
        # H100 ineligible -> omitted; G4/L4 keep SHAPE_STANDARD; A100 picks SHAPE_HIGHMEM
        self.assertEqual(
            [(c.accelerator, c.shape) for c in chosen],
            [("G4", "SHAPE_STANDARD"), ("A100", "SHAPE_HIGHMEM"), ("L4", "SHAPE_STANDARD")],
        )

        # Simulate: G4 capacity FAILED_PRECONDITION -> A100 POST 504 DEADLINE_EXCEEDED (reattached with SAME requestId!)
        # -> Operation(done=False) -> operations:wait -> Operation(done=True, Runtime)
        creds = capi.OAuthCredentials(access_token="ya29.tok", quota_project="my-proj")
        a100_request_ids: list[str] = []
        calls: list[tuple[str, str]] = []
        wait_count = {"n": 0}
        fake_clock = {"t": 0.0}

        def fake_monotonic() -> float:
            return fake_clock["t"]

        def fake_sleep(sec: float) -> None:
            fake_clock["t"] += sec

        def fake_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
            calls.append((method, url))
            self.assertEqual(headers.get("x-goog-user-project"), "my-proj")
            if method == "GET" and url.endswith("/v1beta/runtimes"):
                return capi.HttpResponse(200, {}, json.dumps({"runtimes": []}).encode())
            if method == "GET" and url.endswith("/v1beta/runtimespecs"):
                payload = {"runtimeSpecs": [{"key": s.key.to_api_dict(), "eligible": s.eligible} for s in specs]}
                return capi.HttpResponse(200, {}, json.dumps(payload).encode())
            if method == "POST" and "/v1beta/runtimes?" in url:
                req_body = json.loads((body or b"{}").decode())
                acc = req_body["runtimeSpec"]["accelerator"]
                req_id = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["requestId"][0]
                if acc == "G4":
                    return capi.HttpResponse(
                        200,
                        {},
                        json.dumps(
                            {
                                "name": "operations/op-g4",
                                "done": True,
                                "error": {
                                    "code": 9,
                                    "message": "No live G4 capacity in region",
                                    "details": [{"reason": "CAPACITY_UNAVAILABLE"}],
                                },
                            }
                        ).encode(),
                    )
                if acc == "A100":
                    a100_request_ids.append(req_id)
                    if len(a100_request_ids) == 1:
                        return capi.HttpResponse(504, {}, b'{"error":{"code":4,"message":"DEADLINE_EXCEEDED"}}')
                    return capi.HttpResponse(200, {}, json.dumps({"name": "operations/op-a100", "done": False}).encode())
            if method == "GET" and "/v1beta/operations/op-a100:wait" in url:
                wait_count["n"] += 1
                if wait_count["n"] == 1:
                    return capi.HttpResponse(200, {}, json.dumps({"name": "operations/op-a100", "done": False}).encode())
                return capi.HttpResponse(
                    200,
                    {},
                    json.dumps(
                        {
                            "name": "operations/op-a100",
                            "done": True,
                            "response": {
                                "name": "runtimes/rt-a100-77",
                                "runtimeSpec": {"variant": "VARIANT_GPU", "accelerator": "A100", "shape": "SHAPE_HIGHMEM"},
                                "connectionInfo": {
                                    "url": "https://rt-a100.prod.colab.dev",
                                    "token": "proxy-tok-1",
                                    "expireTime": "2099-01-01T00:00:00Z",
                                },
                            },
                        }
                    ).encode(),
                )
            raise AssertionError(f"Unexpected call: {method} {url}")

        import urllib.parse  # noqa: PLC0415

        api = capi.ColabApiClient(creds, transport=fake_transport, sleep_fn=fake_sleep, monotonic_fn=fake_monotonic)
        events: list[str] = []
        rt = api.acquire_runtime(policy, on_event=events.append)
        self.assertEqual(rt.name, "runtimes/rt-a100-77")
        self.assertEqual(rt.runtime_spec.accelerator, "A100")
        self.assertEqual(rt.runtime_spec.shape, "SHAPE_HIGHMEM")
        self.assertEqual(len(a100_request_ids), 2)
        self.assertEqual(a100_request_ids[0], a100_request_ids[1], "DEADLINE_EXCEEDED retry must reuse identical UUID4 requestId")
        self.assertEqual(wait_count["n"], 2)

        # Verify reuse_existing=True reuses active runtime without calling POST /v1beta/runtimes
        def reuse_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
            rt_obj = {
                "name": "runtimes/rt-g4-existing",
                "runtimeSpec": {"variant": "VARIANT_GPU", "accelerator": "G4", "shape": "SHAPE_STANDARD"},
                "connectionInfo": {
                    "url": "https://rt-g4.prod.colab.dev",
                    "token": "refreshed-tok",
                    "expireTime": "2099-01-01T00:00:00Z",
                },
            }
            if method == "GET" and url.endswith("/v1beta/runtimes"):
                return capi.HttpResponse(200, {}, json.dumps({"runtimes": [rt_obj]}).encode())
            if method == "GET" and url.endswith("/v1beta/runtimes/rt-g4-existing"):
                return capi.HttpResponse(200, {}, json.dumps(rt_obj).encode())
            raise AssertionError(f"Should not allocate when reusing: {method} {url}")

        api_reuse = capi.ColabApiClient(creds, transport=reuse_transport, sleep_fn=fake_sleep, monotonic_fn=fake_monotonic)
        reused = api_reuse.acquire_runtime(policy)
        self.assertEqual(reused.name, "runtimes/rt-g4-existing")
        self.assertEqual(reused.connection_info.token, "refreshed-tok")

    def test_jupyter_proxy_chunked_upload_resumable_download_and_token_refresh(self) -> None:
        capi = self.capi
        creds = capi.OAuthCredentials(access_token="ya29.tok", quota_project="p1")
        remote_fs: dict[str, bytearray] = {}
        chunk_numbers: list[int] = []
        refreshes = {"n": 0}

        def fake_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
            if url.endswith("/v1beta/runtimes/rt-1"):
                refreshes["n"] += 1
                return capi.HttpResponse(
                    200,
                    {},
                    json.dumps(
                        {
                            "name": "runtimes/rt-1",
                            "runtimeSpec": {"variant": "VARIANT_GPU", "accelerator": "L4", "shape": "SHAPE_STANDARD"},
                            "connectionInfo": {
                                "url": "https://rt-1.prod.colab.dev",
                                "token": "fresh-proxy-tok",
                                "expireTime": "2099-01-01T00:00:00Z",
                            },
                        }
                    ).encode(),
                )
            if headers.get("X-Colab-Runtime-Proxy-Token") != "fresh-proxy-tok":
                return capi.HttpResponse(404, {}, b"expired token")

            if method == "PUT" and "/api/contents/" in url:
                rel = url.split("/api/contents/", 1)[1]
                payload = json.loads((body or b"{}").decode())
                if payload.get("type") == "directory":
                    return capi.HttpResponse(201, {}, b"{}")
                import base64  # noqa: PLC0415

                raw = base64.b64decode(payload["content"]) if payload.get("format") == "base64" else payload["content"].encode()
                ck = payload.get("chunk")
                if ck is not None:
                    chunk_numbers.append(int(ck))
                    if ck == 1:
                        remote_fs[rel] = bytearray(raw)
                    else:
                        remote_fs.setdefault(rel, bytearray()).extend(raw)
                else:
                    remote_fs[rel] = bytearray(raw)
                return capi.HttpResponse(201, {}, json.dumps({"size": len(remote_fs[rel])}).encode())

            if method == "GET" and "/api/contents/" in url:
                rel = url.split("/api/contents/", 1)[1].split("?", 1)[0]
                if rel not in remote_fs:
                    return capi.HttpResponse(404, {}, b"not found")
                return capi.HttpResponse(200, {}, json.dumps({"size": len(remote_fs[rel])}).encode())

            if method == "GET" and "/files/" in url:
                rel = url.split("/files/", 1)[1]
                if rel not in remote_fs:
                    return capi.HttpResponse(404, {}, b"not found")
                data = bytes(remote_fs[rel])
                rng = headers.get("Range", "")
                if rng.startswith("bytes="):
                    start_s, end_s = rng[6:].split("-", 1)
                    start = int(start_s)
                    end = int(end_s) if end_s else len(data) - 1
                    if start >= len(data):
                        return capi.HttpResponse(416, {}, b"")
                    end = min(end, len(data) - 1)
                    return capi.HttpResponse(
                        206,
                        {"content-range": f"bytes {start}-{end}/{len(data)}"},
                        data[start : end + 1],
                    )
                return capi.HttpResponse(200, {}, data)

            raise AssertionError(f"Unhandled mock proxy call: {method} {url}")

        api = capi.ColabApiClient(creds, transport=fake_transport)
        expired_rt = capi.ColabRuntime(
            name="runtimes/rt-1",
            runtime_spec=capi.RuntimeSpecKey("VARIANT_GPU", "L4", "SHAPE_STANDARD"),
            connection_info=capi.ConnectionInfo("https://rt-1.prod.colab.dev", "stale-tok", "2020-01-01T00:00:00Z"),
        )
        proxy = capi.JupyterRuntimeClient(api, expired_rt)

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "sample.bin"
            payload = os.urandom(1024 * 25 + 17)
            src.write_bytes(payload)
            proxy.upload_file(src, "content/api_work/sample.bin", chunk_bytes=1024 * 10)
            self.assertEqual(refreshes["n"], 1, "Expired proxy token should auto-refresh via runtimes.get")
            self.assertEqual(chunk_numbers, [1, 2, -1])
            self.assertEqual(bytes(remote_fs["content/api_work/sample.bin"]), payload)

            # Resumable chunked download
            dst = Path(td) / "downloaded.bin"
            proxy.download_file("content/api_work/sample.bin", dst, chunk_bytes=8192)
            self.assertEqual(dst.read_bytes(), payload)

            # Incremental log tailing
            proxy.upload_text("line1\n", "content/job.log")
            b1, off1 = proxy.read_remote_bytes("content/job.log", start_byte=0)
            self.assertEqual(b1, b"line1\n")
            b_empty, off2 = proxy.read_remote_bytes("content/job.log", start_byte=off1)
            self.assertEqual((b_empty, off2), (b"", off1))

    def test_minimal_websocket_and_kernel_execute_over_real_loopback_socket(self) -> None:
        import base64  # noqa: PLC0415
        import hashlib  # noqa: PLC0415
        import socket  # noqa: PLC0415
        import threading  # noqa: PLC0415

        capi = self.capi
        received_headers: dict[str, str] = {}

        def _send_server_frame(conn: socket.socket, opcode: int, data: bytes) -> None:
            head = bytearray([0x80 | opcode])
            n = len(data)
            if n < 126:
                head.append(n)
            elif n < 65536:
                head.append(126)
                head.extend(struct.pack("!H", n))
            else:
                head.append(127)
                head.extend(struct.pack("!Q", n))
            conn.sendall(bytes(head) + data)

        def _read_exact(conn: socket.socket, n: int) -> bytes:
            out = bytearray()
            while len(out) < n:
                chunk = conn.recv(n - len(out))
                if not chunk:
                    raise EOFError()
                out.extend(chunk)
            return bytes(out)

        def _read_client_frame(conn: socket.socket) -> tuple[int, bytes]:
            b1, b2 = _read_exact(conn, 2)
            op = b1 & 0x0F
            masked = bool(b2 & 0x80)
            ln = b2 & 0x7F
            if ln == 126:
                (ln,) = struct.unpack("!H", _read_exact(conn, 2))
            elif ln == 127:
                (ln,) = struct.unpack("!Q", _read_exact(conn, 8))
            mkey = _read_exact(conn, 4) if masked else b""
            data = _read_exact(conn, ln) if ln else b""
            if masked:
                data = bytes(b ^ mkey[i & 3] for i, b in enumerate(data))
            return op, data

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]
        srv.listen(4)

        def _serve_two_connections() -> None:
            for _ in range(2):
                conn, _ = srv.accept()
                try:
                    raw_req = b""
                    while b"\r\n\r\n" not in raw_req:
                        raw_req += conn.recv(4096)
                    for line in raw_req.decode("utf-8").split("\r\n")[1:]:
                        if ":" in line:
                            k, v = line.split(":", 1)
                            received_headers[k.strip().lower()] = v.strip()
                    accept = base64.b64encode(
                        hashlib.sha1((received_headers["sec-websocket-key"] + capi._WS_GUID).encode()).digest()
                    ).decode()
                    conn.sendall(
                        (
                            "HTTP/1.1 101 Switching Protocols\r\n"
                            "Upgrade: websocket\r\n"
                            "Connection: Upgrade\r\n"
                            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                        ).encode()
                    )
                    op, payload = _read_client_frame(conn)
                    assert op == 0x1
                    req_msg = json.loads(payload.decode())
                    msg_id = req_msg["header"]["msg_id"]
                    # Send PING first to verify automatic PONG
                    _send_server_frame(conn, 0x9, b"hb")
                    pong_op, pong_data = _read_client_frame(conn)
                    assert pong_op == 0xA and pong_data == b"hb"
                    # Send custom colab_request (must be ignored) + busy + stream + reply + idle
                    _send_server_frame(conn, 0x1, json.dumps({"msg_type": "colab_request", "parent_header": {"msg_id": msg_id}, "content": {}}).encode())
                    _send_server_frame(conn, 0x1, json.dumps({"msg_type": "status", "parent_header": {"msg_id": msg_id}, "content": {"execution_state": "busy"}}).encode())
                    _send_server_frame(conn, 0x1, json.dumps({"msg_type": "stream", "parent_header": {"msg_id": msg_id}, "content": {"name": "stdout", "text": "GPU OK\n"}}).encode())
                    _send_server_frame(conn, 0x1, json.dumps({"msg_type": "execute_reply", "parent_header": {"msg_id": msg_id}, "content": {"status": "ok"}}).encode())
                    _send_server_frame(conn, 0x1, json.dumps({"msg_type": "status", "parent_header": {"msg_id": msg_id}, "content": {"execution_state": "idle"}}).encode())
                except Exception:
                    pass
                finally:
                    conn.close()
            srv.close()

        t = threading.Thread(target=_serve_two_connections, daemon=True)
        t.start()

        creds = capi.OAuthCredentials(access_token="ya29.tok")
        api = capi.ColabApiClient(creds)
        rt = capi.ColabRuntime(
            name="runtimes/rt-ws",
            runtime_spec=capi.RuntimeSpecKey("VARIANT_GPU", "L4", "SHAPE_STANDARD"),
            connection_info=capi.ConnectionInfo(f"http://127.0.0.1:{port}", "ws-proxy-token", "2099-01-01T00:00:00Z"),
        )
        proxy = capi.JupyterRuntimeClient(api, rt)

        res = proxy.execute_code("k-123", "print('GPU OK')", timeout_sec=10.0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["stdout"], "GPU OK\n")
        self.assertEqual(received_headers.get("x-colab-runtime-proxy-token"), "ws-proxy-token")

        mid = proxy.launch_detached_cell("k-123", "long_job()", confirm_busy_timeout=10.0)
        self.assertTrue(bool(mid))
        t.join(timeout=5.0)

    def test_drive_rest_client_paths_listing_download_and_resumable_upload(self) -> None:
        capi = self.capi
        self.assertEqual(capi.normalize_drive_folder_path("/content/drive/MyDrive/upscale/sub"), ["upscale", "sub"])
        self.assertEqual(capi.normalize_drive_folder_path("MyDrive/upscale"), ["upscale"])
        self.assertEqual(capi.normalize_drive_folder_path("My Drive"), [])

        uploaded_bytes = bytearray()
        put_ranges: list[str] = []

        def fake_drive_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
            if method == "GET" and "/drive/v3/files?" in url and "mimeType+%3D" in url:
                return capi.HttpResponse(
                    200,
                    {},
                    json.dumps({"files": [{"id": "fld-upscale", "name": "upscale", "mimeType": "application/vnd.google-apps.folder"}]}).encode(),
                )
            if method == "GET" and "/drive/v3/files?" in url and "in+parents" in url and "name+%3D" not in url:
                return capi.HttpResponse(
                    200,
                    {},
                    json.dumps(
                        {
                            "files": [
                                {"id": "f2", "name": "B_clip.mp4", "mimeType": "video/mp4", "size": "2048"},
                                {"id": "f1", "name": "A_Complicated.mkv", "mimeType": "video/x-matroska", "size": "4096"},
                                {"id": "f3", "name": "notes.txt", "mimeType": "text/plain", "size": "120"},
                            ]
                        }
                    ).encode(),
                )
            if method == "GET" and "/drive/v3/files?" in url and "name+%3D" in url:
                return capi.HttpResponse(200, {}, json.dumps({"files": []}).encode())
            if method == "GET" and "/drive/v3/files/f1?alt=media" in url:
                return capi.HttpResponse(200, {}, b"FAKE_MKV_DATA")
            if method == "POST" and "uploadType=resumable" in url:
                return capi.HttpResponse(200, {"location": "https://upload.drive.mock/session/1"}, b"")
            if method == "PUT" and url == "https://upload.drive.mock/session/1":
                cr = headers["Content-Range"]
                put_ranges.append(cr)
                uploaded_bytes.extend(body or b"")
                total = int(cr.rsplit("/", 1)[-1])
                if len(uploaded_bytes) < total:
                    return capi.HttpResponse(308, {}, b"")
                return capi.HttpResponse(
                    200,
                    {},
                    json.dumps({"id": "new-file-id", "name": "chunk_0000.mp4", "size": str(len(uploaded_bytes))}).encode(),
                )
            raise AssertionError(f"Unhandled Drive call: {method} {url}")

        drive = capi.DriveRestClient(lambda: "ya29.drive-tok", quota_project="qp", transport=fake_drive_transport)
        media = drive.list_media_files("/content/drive/MyDrive/upscale")
        self.assertEqual([m["name"] for m in media], ["A_Complicated.mkv", "B_clip.mp4"])

        with tempfile.TemporaryDirectory() as td:
            dl = drive.download_file("f1", Path(td) / "A_Complicated.mkv")
            self.assertEqual(dl.read_bytes(), b"FAKE_MKV_DATA")

            src = Path(td) / "chunk_0000.mp4"
            big = os.urandom(300 * 1024)  # > 256 KiB -> 2 resumable PUTs (308 then 200)
            src.write_bytes(big)
            meta = drive.upload_file_resumable(src, "fld-upscale", chunk_bytes=256 * 1024)
            self.assertEqual(meta["id"], "new-file-id")
            self.assertEqual(bytes(uploaded_bytes), big)
            self.assertEqual(len(put_ranges), 2)

    def test_remote_driver_tarball_launch_monitor_local_and_drive_safe_disconnect(self) -> None:
        import tarfile  # noqa: PLC0415

        capi = self.capi
        # 1. Tarball includes all 12 pipeline/*.py modules cleanly
        tar_bytes = capi.build_pipeline_tarball(PIPELINE_DIR)
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
            names = sorted(tf.getnames())
        self.assertEqual(len(names), 12)
        self.assertIn("pipeline/colab_api.py", names)
        self.assertIn("pipeline/web_gui.py", names)
        self.assertIn("pipeline/runner.py", names)

        # 2. End-to-end local mode: launch -> sync chunk -> download output -> verified DELETE runtime
        creds = capi.OAuthCredentials(access_token="ya29.short-lived", refresh_token="1//NEVER_SENT")
        deleted_runtimes: list[str] = []
        uploaded_texts: dict[str, str] = {}

        class _FakeProxy:
            def __init__(self, remote_files: dict[str, bytes], status_seq: list[dict]) -> None:
                self.remote_files = remote_files
                self.status_seq = list(status_seq)
                self.idx = 0
                self.deleted_files: list[str] = []

            def ensure_fresh_connection(self, *, force: bool = False):
                return capi.ConnectionInfo("https://mock.colab.dev", "ptok", "2099-01-01T00:00:00Z")

            def ensure_remote_dir(self, remote_dir: str) -> None:
                return

            def upload_bytes(self, data: bytes, remote_path: str, **_kw) -> None:
                self.remote_files[remote_path] = data

            def upload_text(self, text: str, remote_path: str) -> None:
                uploaded_texts[remote_path] = text
                self.remote_files[remote_path] = text.encode("utf-8")

            def upload_file(self, local_path: Path, remote_path: str, **_kw) -> int:
                b = Path(local_path).read_bytes()
                self.remote_files[remote_path] = b
                return len(b)

            def create_kernel(self, name: str = "python3") -> str:
                return "kern-1"

            def launch_detached_cell(self, kernel_id: str, code: str, **_kw) -> str:
                return "msg-1"

            def read_remote_bytes(self, remote_path: str, *, start_byte: int = 0) -> tuple[bytes, int]:
                if remote_path == capi.REMOTE_STATUS_REL:
                    st = self.status_seq[min(self.idx, len(self.status_seq) - 1)]
                    self.idx += 1
                    b = json.dumps(st).encode("utf-8")
                    return b, len(b)
                data = self.remote_files.get(remote_path, b"")
                return data[start_byte:], len(data)

            def get_kernel(self, kernel_id: str):
                return {"id": kernel_id, "execution_state": "busy"}

            def download_file(self, remote_path: str, local_path: Path, **_kw) -> Path:
                dst = Path(local_path)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(self.remote_files[remote_path])
                return dst

            def delete_remote_file(self, remote_path: str) -> None:
                self.deleted_files.append(remote_path)
                self.remote_files.pop(remote_path, None)

        def del_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
            if method == "DELETE" and "/v1beta/runtimes/" in url:
                deleted_runtimes.append(url.split("/v1beta/", 1)[1])
                return capi.HttpResponse(200, {}, b"{}")
            raise AssertionError(f"Unexpected API call: {method} {url}")

        api = capi.ColabApiClient(creds, transport=del_transport)
        rt = capi.ColabRuntime(
            name="runtimes/rt-local-1",
            runtime_spec=capi.RuntimeSpecKey("VARIANT_GPU", "L4", "SHAPE_STANDARD"),
            connection_info=capi.ConnectionInfo("https://mock.colab.dev", "ptok", "2099-01-01T00:00:00Z"),
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "clip.mkv"
            src.write_bytes(b"SRC_VIDEO")
            local_out = root / "out"
            cfg_dir = root / "cfg"
            fake_proxy = _FakeProxy(
                remote_files={
                    capi.REMOTE_LOG_REL: b"Processing chunk 1...\nDone!\n",
                    "content/api_work/chunks/run1/chunk_0000.mp4": b"CHUNK0_BYTES",
                    "content/api_work/chunks/run1/manifest.json": b'{"run_id":"run1"}',
                    "content/api_work/run1_h265_10bit.mp4": b"FINAL_4K_OUTPUT_BYTES",
                },
                status_seq=[
                    {
                        "state": "running",
                        "completed_chunks": [
                            {
                                "run_id": "run1",
                                "filename": "chunk_0000.mp4",
                                "remote_path": "content/api_work/chunks/run1/chunk_0000.mp4",
                                "manifest_remote_path": "content/api_work/chunks/run1/manifest.json",
                                "size_bytes": 12,
                            }
                        ],
                        "outputs": [],
                    },
                    {
                        "state": "succeeded",
                        "completed_chunks": [
                            {
                                "run_id": "run1",
                                "filename": "chunk_0000.mp4",
                                "remote_path": "content/api_work/chunks/run1/chunk_0000.mp4",
                                "manifest_remote_path": "content/api_work/chunks/run1/manifest.json",
                                "size_bytes": 12,
                            }
                        ],
                        "outputs": [
                            {
                                "run_id": "run1",
                                "filename": "run1_h265_10bit.mp4",
                                "remote_path": "content/api_work/run1_h265_10bit.mp4",
                                "size_bytes": 21,
                            }
                        ],
                    },
                ],
            )
            with redirect_stdout(io.StringIO()):
                rec, _ = capi.launch_remote_job(
                    api,
                    rt,
                    {"kind": "pipeline", "storage_mode": "local"},
                    storage_mode="local",
                    local_input_files=[src],
                    local_dir=local_out,
                    auto_disconnect=True,
                    pipeline_dir=PIPELINE_DIR,
                    config_dir=cfg_dir,
                    proxy=fake_proxy,  # type: ignore[arg-type]
                )
                mon = capi.monitor_remote_job(
                    api,
                    rec,
                    proxy=fake_proxy,  # type: ignore[arg-type]
                    poll_interval_sec=0.0,
                    stream_output=False,
                    sleep_fn=lambda _: None,
                )
            self.assertEqual(mon["state"], "succeeded")
            self.assertTrue(mon["outputs_verified"])
            self.assertTrue(mon["disconnected"])
            self.assertEqual(deleted_runtimes, ["runtimes/rt-local-1"])
            self.assertEqual((local_out / "chunks" / "run1" / "chunk_0000.mp4").read_bytes(), b"CHUNK0_BYTES")
            self.assertEqual((local_out / "run1_h265_10bit.mp4").read_bytes(), b"FINAL_4K_OUTPUT_BYTES")
            loaded = capi.load_job_record("latest", config_dir=cfg_dir)
            self.assertEqual(loaded.job_id, rec.job_id)

            # 3. Drive mode safety: ONLY short-lived access token pushed (never refresh_token), token deleted on exit,
            #    and AUTO_DISCONNECT aborts if drive_verified_outputs is missing!
            deleted_runtimes.clear()
            uploaded_texts.clear()
            drive_proxy = _FakeProxy(
                remote_files={capi.REMOTE_LOG_REL: b"drive job\n"},
                status_seq=[
                    {
                        "state": "succeeded",
                        "outputs": [{"filename": "out.mp4", "remote_path": "content/api_work/out.mp4", "size_bytes": 10}],
                        "drive_verified_outputs": [],  # Unverified! Must abort auto_disconnect!
                    }
                ],
            )
            with redirect_stdout(io.StringIO()):
                drec, _ = capi.launch_remote_job(
                    api,
                    rt,
                    {"kind": "pipeline", "storage_mode": "drive", "drive_work_dir": "MyDrive/upscale"},
                    storage_mode="drive",
                    auto_disconnect=True,
                    pipeline_dir=PIPELINE_DIR,
                    config_dir=cfg_dir,
                    proxy=drive_proxy,  # type: ignore[arg-type]
                )
                dmon = capi.monitor_remote_job(
                    api,
                    drec,
                    proxy=drive_proxy,  # type: ignore[arg-type]
                    poll_interval_sec=0.0,
                    stream_output=False,
                    sleep_fn=lambda _: None,
                )
            self.assertEqual(uploaded_texts.get(capi.REMOTE_DRIVE_TOKEN_REL), "ya29.short-lived")
            self.assertNotIn("1//NEVER_SENT", json.dumps(uploaded_texts))
            self.assertIn(capi.REMOTE_DRIVE_TOKEN_REL, drive_proxy.deleted_files)
            self.assertFalse(dmon["outputs_verified"])
            self.assertFalse(dmon["disconnected"])
            self.assertEqual(deleted_runtimes, [], "AUTO_DISCONNECT must NOT delete runtime if Drive output is unverified")

    def test_cli_dry_run_and_launcher_script(self) -> None:
        capi = self.capi
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = capi.main(
                [
                    "run",
                    "--storage",
                    "drive",
                    "--input",
                    "1",
                    "--preset",
                    "dvd_best_quality",
                    "--film-grain",
                    "subtle_35mm",
                    "--gpu",
                    "G4,H100,A100,L4",
                    "--dry-run",
                ]
            )
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("COLAB API DRY-RUN PLAN", out)
        self.assertIn("seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors", out)
        self.assertIn("subtle_35mm", out)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = capi.main(["tool", "source", "--storage", "drive", "--input", "1", "--action", "auto_fix_all", "--dry-run"])
        self.assertEqual(rc2, 0)
        self.assertIn("auto_fix_all", buf2.getvalue())

        proc = subprocess.run(
            [sys.executable, "-W", "error", str(COLAB_API_LAUNCHER_PATH), "--help"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("acquire", proc.stdout)


# ===========================================================================
# Suite 10: Local Browser Studio Web GUI (`pipeline/web_gui.py` + `web_gui/`)
# ===========================================================================


class TestWebGuiV22(unittest.TestCase):
    """End-to-end HTTP tests for the zero-dependency Studio Web GUI & REST endpoints."""

    @classmethod
    def setUpClass(cls) -> None:
        import pipeline.colab_api as capi_mod
        import pipeline.web_gui as gui_mod

        cls.capi = capi_mod
        cls.gui = gui_mod

    def _http_req(
        self,
        base_url: str,
        method: str,
        path: str,
        *,
        json_body: dict | None = None,
        raw_body: bytes | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        import urllib.error
        import urllib.request

        data = raw_body
        headers: dict[str, str] = {}
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers.items()), err.read()

    def test_web_gui_static_assets_schema_and_live_guardrails(self) -> None:
        import threading

        gui = self.gui
        capi = self.capi
        self.assertTrue((WEB_GUI_DIR / "index.html").is_file())
        self.assertTrue((WEB_GUI_DIR / "styles.css").is_file())
        self.assertTrue((WEB_GUI_DIR / "app.js").is_file())

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            backend = gui.StudioBackend(config_dir=root / "cfg", staging_dir=root / "uploads")
            server = gui.create_studio_server("127.0.0.1", 0, backend=backend, assets_dir=WEB_GUI_DIR)
            port = server.server_address[1]
            base_url = f"http://127.0.0.1:{port}"
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                # 1. Static HTML/CSS/JS + traversal rejection
                st, hdrs, body = self._http_req(base_url, "GET", "/")
                self.assertEqual(st, 200)
                self.assertIn("text/html", hdrs.get("Content-Type", ""))
                html_text = body.decode("utf-8")
                self.assertIn("MV Restore Deck", html_text)
                self.assertIn("preset-dvd_best_quality", html_text)
                self.assertIn("preset-a100_g4_max_fidelity", html_text)
                self.assertIn("btn-hdr-stop-all", html_text)

                st_css, _, css_bytes = self._http_req(base_url, "GET", "/styles.css")
                self.assertEqual(st_css, 200)
                self.assertIn(b'[data-theme="silver"]', css_bytes)

                st_js, _, js_bytes = self._http_req(base_url, "GET", "/app.js")
                self.assertEqual(st_js, 200)
                self.assertIn(b"/api/plan-preview", js_bytes)

                st_trav, _, _ = self._http_req(base_url, "GET", "/../README.md")
                self.assertIn(st_trav, (403, 404))

                # 2. Schema endpoint exposes all v2.2 options, presets & 9 SeedVR2 models
                st_s, _, s_raw = self._http_req(base_url, "GET", "/api/schema")
                self.assertEqual(st_s, 200)
                schema = json.loads(s_raw.decode("utf-8"))
                self.assertEqual(schema["version"], "2.2.0")
                self.assertEqual(len(schema["options"]["seedvr2_allowed_models"]), 9)
                self.assertEqual(len(schema["options"]["quality_presets"]), 5)
                self.assertEqual(len(schema["options"]["mv_presets"]), 6)
                self.assertIn("H100", schema["options"]["gpu_profiles"])

                # 3. Live plan preview: G4 Max Fidelity -> 2880x2160, FP16, 0 BlockSwap, 0 blocking errors
                st_p1, _, p1_raw = self._http_req(
                    base_url,
                    "POST",
                    "/api/plan-preview",
                    json_body={
                        "quality_preset": "a100_g4_max_fidelity",
                        "preview_gpu": "G4",
                        "preview_src_w": 640,
                        "preview_src_h": 480,
                        "film_grain": "subtle_35mm",
                        "normalize_lufs": "-14",
                    },
                )
                self.assertEqual(st_p1, 200)
                p1 = json.loads(p1_raw.decode("utf-8"))
                self.assertEqual(p1["resolution"]["final_w"], 2880)
                self.assertEqual(p1["resolution"]["final_h"], 2160)
                self.assertEqual(p1["gpu_preview"]["selected_gpu"], "G4")
                self.assertEqual(p1["gpu_preview"]["seedvr2"]["blocks_to_swap"], 0)
                self.assertEqual(p1["gpu_preview"]["blocking_errors"], [])
                # Synced CLI command must parse cleanly through real colab_api CLI parser
                cli_tokens = shlex.split(p1["cli_command"])
                self.assertEqual(cli_tokens[:4], ["python", "-m", "pipeline.colab_api", "run"])
                parsed = capi._build_cli_parser().parse_args(cli_tokens[3:])
                self.assertEqual(parsed.preset, "a100_g4_max_fidelity")
                self.assertEqual(parsed.film_grain, "subtle_35mm")
                self.assertEqual(parsed.normalize_lufs, "-14")

                # 4. Live guardrail check: L4 + FlashVSR+ base + auto_4K triggers blocking RAM OOM error
                st_p2, _, p2_raw = self._http_req(
                    base_url,
                    "POST",
                    "/api/plan-preview",
                    json_body={
                        "quality_preset": "custom",
                        "upscaler_engine": "flashvsr_plus",
                        "vsr_mode": "base",
                        "target_res": "auto_4K",
                        "preview_gpu": "L4",
                    },
                )
                self.assertEqual(st_p2, 200)
                p2 = json.loads(p2_raw.decode("utf-8"))
                self.assertTrue(len(p2["gpu_preview"]["blocking_errors"]) >= 1)
                self.assertIn("L4", p2["gpu_preview"]["blocking_errors"][0])

                # 5. Local file browse, streaming binary upload, dry-run pipeline/tools, local checkpoints
                st_up, _, up_raw = self._http_req(
                    base_url,
                    "POST",
                    f"/api/files/upload?name=test_mv.mkv&dir={root / 'uploads'}",
                    raw_body=b"FAKE_MKV_BYTES_12345",
                )
                self.assertEqual(st_up, 200)
                up = json.loads(up_raw.decode("utf-8"))
                self.assertTrue(Path(up["path"]).is_file())
                self.assertEqual(Path(up["path"]).read_bytes(), b"FAKE_MKV_BYTES_12345")

                st_ls, _, ls_raw = self._http_req(base_url, "GET", f"/api/files/local?dir={root / 'uploads'}")
                self.assertEqual(st_ls, 200)
                ls_data = json.loads(ls_raw.decode("utf-8"))
                self.assertEqual(len(ls_data["videos"]), 1)

                st_dr, _, dr_raw = self._http_req(
                    base_url,
                    "POST",
                    "/api/jobs/run",
                    json_body={"quality_preset": "4k_fast_turbo", "dry_run": True},
                )
                self.assertEqual(st_dr, 200)
                self.assertTrue(json.loads(dr_raw.decode("utf-8"))["dry_run"])

                for tname in ("dvd", "source", "mv", "audio", "compare", "checkpoints"):
                    st_tdr, _, tdr_raw = self._http_req(
                        base_url,
                        "POST",
                        "/api/jobs/tool",
                        json_body={"tool_name": tname, "dry_run": True, "tool_params": {}},
                    )
                    self.assertEqual(st_tdr, 200, f"Dry-run failed for tool {tname}")
                    tdr = json.loads(tdr_raw.decode("utf-8"))
                    self.assertTrue(tdr["dry_run"])
                    self.assertIn(f"tool {tname}", tdr["cli_command"])

                st_cp, _, cp_raw = self._http_req(base_url, "GET", f"/api/checkpoints/local?dir={root / 'cp_work'}")
                self.assertEqual(st_cp, 200)
                self.assertEqual(json.loads(cp_raw.decode("utf-8"))["entries"], [])
            finally:
                server.shutdown()
                server.server_close()

    def test_web_gui_mocked_stop_and_launcher_cli(self) -> None:
        import threading

        gui = self.gui
        capi = self.capi
        stopped_names: list[str] = []

        class _FakeApi:
            def __init__(self, _creds):
                self.creds = _creds

            def list_runtimes(self):
                return [
                    capi.ColabRuntime(
                        name="runtimes/rt-gui-1",
                        runtime_spec=capi.RuntimeSpecKey("VARIANT_GPU", "L4", "SHAPE_STANDARD"),
                        connection_info=capi.ConnectionInfo("https://mock.colab.dev", "tok", "2099-01-01T00:00:00Z"),
                    )
                ]

            def delete_runtime(self, name: str) -> None:
                stopped_names.append(name)

        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "cfg"
            cfg_dir.mkdir()
            (cfg_dir / "token.json").write_text(
                json.dumps(
                    {
                        "access_token": "ya29.test",
                        "expires_at_utc": "2099-01-01T00:00:00+00:00",
                        "quota_project_id": "proj-1",
                        "email": "studio@example.com",
                        "scopes": [capi.COLAB_SCOPE, capi.DRIVE_SCOPE],
                    }
                ),
                encoding="utf-8",
            )
            backend = gui.StudioBackend(config_dir=cfg_dir, api_factory=_FakeApi)
            server = gui.create_studio_server("127.0.0.1", 0, backend=backend, assets_dir=WEB_GUI_DIR)
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                st_a, _, a_raw = self._http_req(base_url, "GET", "/api/auth/status")
                self.assertEqual(st_a, 200)
                auth = json.loads(a_raw.decode("utf-8"))
                self.assertTrue(auth["authenticated"])
                self.assertEqual(auth["email"], "studio@example.com")

                st_rt, _, rt_raw = self._http_req(base_url, "GET", "/api/colab/runtimes")
                self.assertEqual(st_rt, 200)
                self.assertEqual(len(json.loads(rt_raw.decode("utf-8"))["runtimes"]), 1)

                st_stop, _, stop_raw = self._http_req(base_url, "POST", "/api/colab/stop", json_body={"stop_all": True})
                self.assertEqual(st_stop, 200)
                self.assertEqual(json.loads(stop_raw.decode("utf-8"))["stopped"], ["runtimes/rt-gui-1"])
                self.assertEqual(stopped_names, ["runtimes/rt-gui-1"])
            finally:
                server.shutdown()
                server.server_close()

        proc = subprocess.run(
            [sys.executable, "-W", "error", str(COLAB_API_GUI_LAUNCHER_PATH), "--help"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--port", proc.stdout)
        self.assertIn("--lan", proc.stdout)

    def test_device_awareness_pwa_and_cross_platform_pyz_executables(self) -> None:
        import threading

        gui = self.gui
        # 1. Verify /api/device, PWA manifest/icon/sw, and Android env detection
        with mock.patch.dict(os.environ, {"TERMUX_VERSION": "0.118.1", "ANDROID_ROOT": "/system"}, clear=False):
            adev = gui.detect_host_device(host="0.0.0.0", port=7860)
            self.assertEqual(adev["os_family"], "android")
            self.assertTrue(adev["is_android"])
            self.assertTrue(adev["is_termux"])
            self.assertTrue(adev["lan_enabled"])

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            backend = gui.StudioBackend(config_dir=root / "cfg", staging_dir=root / "uploads")
            server = gui.create_studio_server("127.0.0.1", 0, backend=backend, assets_dir=WEB_GUI_DIR)
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                st_d, _, d_raw = self._http_req(base_url, "GET", "/api/device")
                self.assertEqual(st_d, 200)
                dev = json.loads(d_raw.decode("utf-8"))
                self.assertIn(dev["os_family"], ("windows", "macos", "linux", "android"))
                self.assertIn("quick_dirs", dev)

                st_mf, mf_hdrs, mf_raw = self._http_req(base_url, "GET", "/manifest.webmanifest")
                self.assertEqual(st_mf, 200)
                self.assertIn("manifest+json", mf_hdrs.get("Content-Type", ""))
                self.assertEqual(json.loads(mf_raw.decode("utf-8"))["short_name"], "MV Restore")

                st_ic, ic_hdrs, _ = self._http_req(base_url, "GET", "/icon.svg")
                self.assertEqual(st_ic, 200)
                self.assertIn("image/svg+xml", ic_hdrs.get("Content-Type", ""))

                st_sw, _, sw_raw = self._http_req(base_url, "GET", "/sw.js")
                self.assertEqual(st_sw, 200)
                self.assertIn(b"/api/", sw_raw)
            finally:
                server.shutdown()
                server.server_close()

            # 2. Build universal .pyz + Windows/macOS/Linux/Android launchers & verify isolated execution
            dist_tmp = root / "dist"
            bproc = subprocess.run(
                [sys.executable, "-W", "error", str(BUILD_EXECUTABLES_PATH), "--dist-dir", str(dist_tmp)],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(bproc.returncode, 0, bproc.stderr)
            pyz = dist_tmp / "mv_restore_deck.pyz"
            self.assertTrue(pyz.is_file())
            self.assertTrue((dist_tmp / "MV_Restore_Deck_Windows.bat").is_file())
            self.assertTrue((dist_tmp / "MV_Restore_Deck_Windows_LAN.bat").is_file())
            self.assertTrue((dist_tmp / "MV_Restore_Deck_macOS.command").is_file())
            self.assertTrue((dist_tmp / "MV Restore Deck.app" / "Contents" / "Info.plist").is_file())
            self.assertTrue((dist_tmp / "MV Restore Deck.app" / "Contents" / "MacOS" / "MVRestoreDeck").is_file())
            self.assertTrue((dist_tmp / "mv-restore-deck").is_file())
            self.assertTrue((dist_tmp / "mv-restore-deck.desktop").is_file())
            self.assertTrue((dist_tmp / "MV_Restore_Deck_Android_Termux.sh").is_file())
            self.assertTrue((dist_tmp / "MV_Restore_Deck_v2.2.0_Universal.zip").is_file())

            empty_cwd = root / "isolated_run"
            empty_cwd.mkdir()
            h1 = subprocess.run([sys.executable, "-W", "error", str(pyz), "--help"], cwd=str(empty_cwd), capture_output=True, text=True)
            self.assertEqual(h1.returncode, 0, h1.stderr)
            self.assertIn("--lan", h1.stdout)
            h2 = subprocess.run([sys.executable, "-W", "error", str(pyz), "cli", "--help"], cwd=str(empty_cwd), capture_output=True, text=True)
            self.assertEqual(h2.returncode, 0, h2.stderr)
            self.assertIn("acquire", h2.stdout)

            # Verify load_web_asset + build_pipeline_tarball + detect_host_device running strictly from the .pyz archive
            probe_code = (
                f"import io, sys, tarfile; sys.path.insert(0, {str(pyz)!r})\n"
                "from pipeline.colab_api import build_pipeline_tarball\n"
                "from pipeline.web_gui import detect_host_device, load_web_asset\n"
                "tb = build_pipeline_tarball()\n"
                "with tarfile.open(fileobj=io.BytesIO(tb), mode='r:gz') as tf:\n"
                "    names = sorted(tf.getnames())\n"
                "assert len(names) == 12, names\n"
                "html, ct = load_web_asset('/')\n"
                "assert b'MV Restore Deck' in html and 'text/html' in ct\n"
                "mf, mct = load_web_asset('/manifest.webmanifest')\n"
                "assert b'MV Restore' in mf and 'manifest+json' in mct\n"
                "try:\n"
                "    load_web_asset('/../README.md')\n"
                "    raise AssertionError('Expected PermissionError')\n"
                "except PermissionError:\n"
                "    pass\n"
                "dev = detect_host_device()\n"
                "assert dev['is_zipapp'] and dev['packaging_mode'] == 'universal_pyz', dev\n"
                "print('PYZ_ISOLATED_VERIFY_OK', len(names))\n"
            )
            pproc = subprocess.run(
                [sys.executable, "-I", "-W", "error", "-c", probe_code],
                cwd=str(empty_cwd),
                capture_output=True,
                text=True,
            )
            self.assertEqual(pproc.returncode, 0, f"STDOUT:\n{pproc.stdout}\nSTDERR:\n{pproc.stderr}")
            self.assertIn("PYZ_ISOLATED_VERIFY_OK 12", pproc.stdout)

    def test_native_android_apk_project_and_bootstrap(self) -> None:
        from pipeline import colab_api as capi

        gui = self.gui
        android_root = REPO_ROOT / "android_app"
        self.assertTrue(android_root.is_dir(), "Missing android_app/ native Android project directory")

        required_files = [
            android_root / "settings.gradle.kts",
            android_root / "build.gradle.kts",
            android_root / "gradle.properties",
            android_root / "gradlew",
            android_root / "gradle" / "wrapper" / "gradle-wrapper.properties",
            android_root / "gradle" / "wrapper" / "gradle-wrapper.jar",
            android_root / "app" / "build.gradle.kts",
            android_root / "app" / "proguard-rules.pro",
            android_root / "app" / "src" / "main" / "AndroidManifest.xml",
            android_root / "app" / "src" / "main" / "python" / "android_bootstrap.py",
            android_root / "app" / "src" / "main" / "java" / "io" / "mvrestore" / "deck" / "StudioService.kt",
            android_root / "app" / "src" / "main" / "java" / "io" / "mvrestore" / "deck" / "MainActivity.kt",
            android_root / "app" / "src" / "main" / "res" / "xml" / "network_security_config.xml",
            android_root / "app" / "src" / "main" / "res" / "xml" / "shortcuts.xml",
            android_root / "app" / "src" / "main" / "res" / "layout" / "activity_main.xml",
            android_root / "app" / "src" / "main" / "res" / "layout" / "dialog_android_controls.xml",
        ]
        for req in required_files:
            self.assertTrue(req.is_file(), f"Missing Android project file: {req}")

        manifest_text = (android_root / "app" / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn("mvrestoredeck", manifest_text)
        self.assertIn("FOREGROUND_SERVICE_DATA_SYNC", manifest_text)
        self.assertIn("network_security_config", manifest_text)
        self.assertIn('android:enableOnBackInvokedCallback="true"', manifest_text)
        self.assertIn("android.app.shortcuts", manifest_text)

        gradle_text = (android_root / "app" / "build.gradle.kts").read_text(encoding="utf-8")
        self.assertIn("com.chaquo.python", gradle_text)
        self.assertIn('extractPackages("pipeline")', gradle_text)
        self.assertIn("arm64-v8a", gradle_text)
        self.assertIn("com.google.android.material:material", gradle_text)
        self.assertIn("androidx.core:core-splashscreen", gradle_text)
        self.assertIn("androidx.browser:browser", gradle_text)
        self.assertIn("androidx.dynamicanimation:dynamicanimation", gradle_text)

        main_kt = (
            android_root / "app" / "src" / "main" / "java" / "io" / "mvrestore" / "deck" / "MainActivity.kt"
        ).read_text(encoding="utf-8")
        for token in (
            "installSplashScreen",
            "enableEdgeToEdge",
            "handleOnBackProgressed",
            "SpringAnimation",
            "BottomSheetDialog",
            "MaterialAlertDialogBuilder",
            "Snackbar",
        ):
            self.assertIn(token, main_kt, f"Missing Material 3 feature '{token}' in MainActivity.kt")

        svc_kt = (
            android_root / "app" / "src" / "main" / "java" / "io" / "mvrestore" / "deck" / "StudioService.kt"
        ).read_text(encoding="utf-8")
        self.assertIn("CustomTabsIntent", svc_kt)
        self.assertIn("setProgress(", svc_kt)

        css_text = (WEB_GUI_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn('html[data-android-apk="true"]', css_text)

        # Verify register_url_opener custom Android Intent hook
        opened_urls: list[str] = []
        capi.register_url_opener(lambda u: (opened_urls.append(u), True)[1])
        try:
            self.assertTrue(capi.open_url_cross_platform("https://accounts.google.com/o/oauth2/v2/auth"))
            self.assertEqual(opened_urls, ["https://accounts.google.com/o/oauth2/v2/auth"])
        finally:
            capi.register_url_opener(None)

        # Verify MV_RESTORE_ANDROID_APK host detection & android_bootstrap server lifecycle
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dl_dir = root / "dl"
            stage_dir = root / "stage"
            cfg_dir = root / "cfg"
            dl_dir.mkdir()
            stage_dir.mkdir()

            with mock.patch.dict(
                os.environ,
                {
                    "MV_RESTORE_ANDROID_APK": "1",
                    "MV_RESTORE_ANDROID_DOWNLOADS_DIR": str(dl_dir),
                    "MV_RESTORE_ANDROID_STAGING_DIR": str(stage_dir),
                },
                clear=False,
            ):
                dev = gui.detect_host_device(host="127.0.0.1", port=7860)
                self.assertEqual(dev["os_family"], "android")
                self.assertTrue(dev["is_android_apk"])
                self.assertEqual(dev["packaging_mode"], "android_apk")
                self.assertIn("MV_Restore_Deck", dev["default_local_dir"])
                qlabels = [q["label"] for q in dev["quick_dirs"]]
                self.assertIn("App Downloads", qlabels)

            # Import android_bootstrap and boot a real local server with fake Kotlin url_opener bridge
            import importlib.util

            spec = importlib.util.spec_from_file_location(
                "android_bootstrap_test",
                str(android_root / "app" / "src" / "main" / "python" / "android_bootstrap.py"),
            )
            assert spec is not None and spec.loader is not None
            boot = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(boot)

            class _FakeAndroidBridge:
                def __init__(self) -> None:
                    self.urls: list[str] = []

                def openExternalUrl(self, url: str) -> bool:
                    self.urls.append(url)
                    return True

            bridge = _FakeAndroidBridge()
            prev_env = {
                k: os.environ.get(k)
                for k in ("MV_RESTORE_ANDROID_APK", "MV_RESTORE_ANDROID_DOWNLOADS_DIR", "MV_RESTORE_ANDROID_STAGING_DIR")
            }
            try:
                url = boot.start_server(str(cfg_dir), str(stage_dir), str(dl_dir), port=0, url_opener=bridge)
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                self.assertEqual(boot.get_server_url(), url)
                st_d, _, d_raw = self._http_req(url.rstrip("/"), "GET", "/api/device")
                self.assertEqual(st_d, 200)
                self.assertEqual(json.loads(d_raw.decode("utf-8"))["packaging_mode"], "android_apk")
                self.assertTrue(capi.open_url_cross_platform("https://colab.research.google.com/"))
                self.assertEqual(bridge.urls, ["https://colab.research.google.com/"])
            finally:
                boot.stop_server()
                capi.register_url_opener(None)
                for k, v in prev_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v


if __name__ == "__main__":
    unittest.main(verbosity=2)

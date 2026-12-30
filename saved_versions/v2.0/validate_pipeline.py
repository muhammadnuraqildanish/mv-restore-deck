#!/usr/bin/env python3
"""Comprehensive automated verification suite for the refactored video restoration pipeline.

Verifies:
1. Notebook Schema & UX Integrity:
   - Valid Jupyter Notebook v4 JSON, Colab GPU metadata, valid #@param syntax across all
     form cells, all required form parameters & dropdown lists synced with pipeline.config.
   - ast.parse() passes on EVERY code cell in combo_b_video_pipeline.ipynb, EVERY
     pipeline/*.py module, build_notebook.py, and embedded scripts (run_gimmvfi_clean.py,
     Triton smoke snippet, CuPy softsplat patch) with zero SyntaxWarnings.
   - True self-contained unpack test: extracts and executes ONLY Cell 1's embedded unpacker
     into a temp directory, verifies byte-for-byte parity with f:\\Upscale\\Colab\\pipeline/,
     and imports all unpacked modules in a fresh isolated subprocess with torch/google.colab
     blocked.
2. Multi-GPU Profile Tests (mocked HardwareInfo):
   - L4, A100 40GB, A100 80GB, Colab G4 (RTX PRO 6000 Blackwell 96GB SM 12.0), T4, Generic.
3. 720x480 Debacle & Media Tools Tests (mocked ffprobe/ffmpeg outputs):
   - NTSC DVD 720x480 4:3 (SAR 8:9 & 10:11) hard telecine + overscan crop, Anamorphic 16:9
     DVD, PAL DVD 720x576, broadcast 640x486 MOV, true interlaced TFF/BFF, progressive 1080p,
     letterboxed 16:9 inside 4:3, auto_1080p/auto_4K div-by-128 canvas, Drive file resolver
     with typo suggestions, timestamps, comparison filtergraphs, and atomic Drive copy.
4. Upstream Patch, CLI Flag, Chunking, Export & Audio Regression Checks:
   - FlashVSR+ (repos, base/turbo/v1 weights, CLI flags, OOM -9/137 Triton preservation,
     Blackwell live kernel smoke test), SeedVR2 (repo, FP16+FP8+GGUF models, CLI flags, OOM
     retry fallback), GIMM-VFI (all 5 idempotent patches + CUDA 13 CCCL + clean runner +
     NVRTC recovery), Practical-RIFE v4.25 (repo, scikit-video fork, moviepy patch, v4.25 HF
     files, FP32 fallback), compute_segment_times(), export formats, audio modes, and runner
     preflight/checkpoint safeguards.
5. README.md Code Review Audit:
   - Verifies README.md matches real cell numbers, form parameters, presets, models, and GPU
     support matrix.

Run:
    python f:\\Upscale\\Colab\\validate_pipeline.py
"""

from __future__ import annotations

import ast
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import warnings
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent
PIPELINE_DIR = REPO_ROOT / "pipeline"
NOTEBOOK_PATH = REPO_ROOT / "combo_b_video_pipeline.ipynb"
BUILD_SCRIPT_PATH = REPO_ROOT / "build_notebook.py"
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
        self.assertEqual(len(self.code_cells), 8, "Expected 8 guided code cells (Cells 1-8)")
        self.assertGreaterEqual(len(self.md_cells), 8)

        meta = self.nb.get("metadata", {})
        self.assertEqual(meta.get("accelerator"), "GPU")
        self.assertIn("colab", meta)
        # Ensure notebook is NOT locked to L4-only gpuType so users can select A100/G4 cleanly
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
                75,
                f"Code Cell {idx} should stay concise/user-friendly, found {len(lines)} lines",
            )
            self.assertIn("from pipeline import runner", src, f"Code Cell {idx} must delegate to pipeline.runner")
            self.assertTrue(
                lines[0].startswith("#@title "),
                f"Code Cell {idx} must begin with a #@title header",
            )

    def test_colab_param_syntax_and_required_form_controls(self) -> None:
        from pipeline import config as cfg_mod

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

        # Cell 2: Tool 1 (720x480 Inspector & Pre-Processor)
        c2 = all_params_by_cell[1]
        self.assertTrue(
            {"INPUT_VIDEO", "ACTION", "MANUAL_CROP", "FIX_COLOR_601_TO_709", "LIGHT_DEBLOCK"}.issubset(c2)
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
            self.assertIn(req_action, c2["ACTION"][1])

        # Cell 3: Stage 0 Pipeline Configuration (all 18 required form controls)
        c3 = all_params_by_cell[2]
        required_c3 = {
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
            "AUDIO_MODE": cfg_mod.AUDIO_MODE_OPTIONS,
        }
        for var_name, expected_opts in required_c3.items():
            self.assertIn(var_name, c3, f"Cell 3 missing #@param {var_name}")
            self.assertEqual(tuple(c3[var_name][1]), expected_opts, f"Cell 3 {var_name} options drifted from config.py")
        for var_name in (
            "INPUT_VIDEO",
            "USE_DEINTERLACE",
            "TEST_START_TIME",
            "TEST_SECONDS",
            "CHUNK_SECONDS",
            "AUTO_DISCONNECT",
        ):
            self.assertIn(var_name, c3, f"Cell 3 missing #@param {var_name}")

        # Cell 6: Tool 2 (Before/After Comparison)
        c6 = all_params_by_cell[5]
        self.assertTrue(
            {"BEFORE_VIDEO", "AFTER_VIDEO", "COMPARE_MODE", "START_TIME", "SAMPLE_SECONDS", "LABEL_LEFT", "LABEL_RIGHT"}.issubset(c6)
        )
        self.assertEqual(set(c6["COMPARE_MODE"][1]), {"side_by_side", "split_wipe", "stacked"})

        # Cell 7: Tool 3 (Audio Converter & Swapper)
        c7 = all_params_by_cell[6]
        self.assertTrue(
            {"VIDEO_FILE", "AUDIO_MODE", "EXTERNAL_AUDIO", "AUDIO_DELAY_MS", "OUTPUT_NAME"}.issubset(c7)
        )
        self.assertEqual(tuple(c7["AUDIO_MODE"][1]), cfg_mod.AUDIO_MODE_OPTIONS)

        # Cell 8: Tool 4 (Drive Checkpoint & Cache Manager)
        c8 = all_params_by_cell[7]
        self.assertTrue({"ACTION", "TARGET_RUN_ID", "CONFIRM_DELETE"}.issubset(c8))
        self.assertEqual(c8["CONFIRM_DELETE"][0], False, "Cell 8 CONFIRM_DELETE must default to False for Run-All safety")

    def test_ast_parse_zero_syntax_warnings_everywhere(self) -> None:
        from pipeline import interpolators as interp_mod
        from pipeline import upscalers as up_mod

        # 1. Every code cell in combo_b_video_pipeline.ipynb
        for idx, cell in enumerate(self.code_cells, start=1):
            assert_parses_no_syntax_warnings(self, "".join(cell["source"]), f"notebook_cell_{idx}.py")

        # 2. Every pipeline/*.py module + build_notebook.py + validate_pipeline.py
        py_targets = sorted(PIPELINE_DIR.glob("*.py")) + [BUILD_SCRIPT_PATH, Path(__file__)]
        self.assertGreaterEqual(len(list(PIPELINE_DIR.glob("*.py"))), 8)
        for py_path in py_targets:
            assert_parses_no_syntax_warnings(self, py_path.read_text(encoding="utf-8"), str(py_path))

        # 3. Embedded runtime scripts & patches
        assert_parses_no_syntax_warnings(self, interp_mod.CLEAN_GIMMVFI_RUNNER, "run_gimmvfi_clean.py")
        assert_parses_no_syntax_warnings(self, interp_mod._SOFTSPLAT_PATCHED_CUDA_LAUNCH, "softsplat_patch.py")
        assert_parses_no_syntax_warnings(self, up_mod._FLASHVSR_TRITON_LIVE_SMOKE_SNIPPET, "flashvsr_triton_smoke.py")
        assert_parses_no_syntax_warnings(self, up_mod._FLASHVSR_TRITON_IMPORT_SNIPPET, "flashvsr_triton_import.py")

    def test_self_contained_cell1_unpack_and_fresh_subprocess_import(self) -> None:
        """Extract & execute ONLY Cell 1's unpacker into a temp dir, verify byte parity,
        and import every unpacked module in an isolated subprocess with torch/colab blocked."""
        cell1_src = "".join(self.code_cells[0]["source"])
        ns: dict = {"__name__": "unpack_verification_only"}
        exec(compile(cell1_src, "cell1_bootstrap.py", "exec"), ns)
        self.assertIn("PIPELINE_SOURCES", ns)
        self.assertIn("unpack_pipeline", ns)

        with tempfile.TemporaryDirectory() as td:
            unpacked_pkg = ns["unpack_pipeline"](td)
            self.assertEqual(unpacked_pkg, Path(td) / "pipeline")

            # Verify exact file list & byte-for-byte match against f:\Upscale\Colab\pipeline/
            disk_files = sorted(p.name for p in PIPELINE_DIR.glob("*.py"))
            unpacked_files = sorted(p.name for p in unpacked_pkg.glob("*.py"))
            self.assertEqual(
                unpacked_files,
                disk_files,
                f"Unpacked module list differs from {PIPELINE_DIR}",
            )
            for fname in disk_files:
                expected_bytes = (PIPELINE_DIR / fname).read_bytes()
                actual_bytes = (unpacked_pkg / fname).read_bytes()
                self.assertEqual(
                    actual_bytes,
                    expected_bytes,
                    f"Byte-for-byte mismatch between unpacked pipeline/{fname} and workspace copy!",
                )

            # Spawn isolated fresh Python subprocess (-I ignores cwd/PYTHONPATH) that blocks
            # torch and google.colab and imports EVERY unpacked module with -W error!
            probe_script = f"""
import importlib, sys
from pathlib import Path

class _BlockColabAndTorch:
    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split(".", 1)[0]
        if root in ("torch", "google"):
            raise ImportError(f"Blocked optional runtime dependency {{fullname!r}} in unpack test")
        return None

sys.meta_path.insert(0, _BlockColabAndTorch())
sys.path.insert(0, {str(Path(td))!r})

modules = [
    "pipeline",
    "pipeline.config",
    "pipeline.gpu",
    "pipeline.media_tools",
    "pipeline.upscalers",
    "pipeline.interpolators",
    "pipeline.encoding",
    "pipeline.runner",
]
for mod_name in modules:
    mod = importlib.import_module(mod_name)
    mod_file = Path(mod.__file__).resolve()
    assert str(mod_file).startswith(str(Path({str(Path(td))!r}).resolve())), f"Wrong import origin: {{mod_file}}"

from pipeline.config import PipelineConfig
from pipeline.gpu import HardwareInfo, resolve_gpu_plan
cfg = PipelineConfig(target_res="auto_4K", upscaler_engine="seedvr2")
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
            self.assertIn("UNPACK_ISOLATED_IMPORT_OK 8", proc.stdout)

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
        self.assertEqual(self.classify_gpu_profile(self.hw_g4)[0], "G4")
        self.assertEqual(self.classify_gpu_profile(self.hw_t4)[0], "T4")
        self.assertEqual(self.classify_gpu_profile(self.hw_unknown_low)[0], "GENERIC")
        self.assertTrue(self.hw_g4.is_blackwell)
        self.assertFalse(self.hw_l4.is_blackwell)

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

        # L4 4K base: must trigger clear RAM OOM guardrail (~44 GB KV offload vs 53 GB RAM)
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

        # L4 1080p base: allowed with no OOM guardrail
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
        self.assertFalse(cfg.seedvr2_is_fp16, "FP8 mixed block35 model must NOT be misclassified as pure FP16")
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
                    self.assertEqual((sv.batch_size - 1) % 4, 0, f"batch_size not 4n+1 for {hw.gpu_name} {model}")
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

            self.assertEqual(diag.scan_type, "hard_telecine", f"Failed for SAR {sar}")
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
        # 1. PAL DVD 720x576 4:3 true interlaced TFF (25i -> 50p)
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

        # 2. PAL DVD 720x576 anamorphic 16:9
        pal16_probe = self.mt.parse_ffprobe_json(
            make_ffprobe_json(720, 576, sar="64:45", dar="16:9", avg_fps="25/1", field_order="progressive")
        )
        pal16_diag = self.mt.diagnose_source(
            pal16_probe, self.mt.IdetStats(rep_neither=500, multi_prog=500), []
        )
        self.assertEqual(pal16_diag.square_width, 1024)
        self.assertEqual(pal16_diag.square_height, 576)
        self.assertEqual(pal16_diag.recommended_target_res, "4K")

        # 3. Broadcast 640x486 MOV (true interlaced BFF + PCM audio)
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

        # 4. Clean progressive 1080p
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

        # 5. Letterboxed 16:9 inside 4:3 NTSC DVD 720x480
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
            ("auto_4K", 1920, 804, 1, 1, 3840, 1608),   # 2.39:1 cinemascope
            ("auto_1080p", 1080, 1920, 1, 1, 1080, 1920),  # 9:16 portrait
        ]
        for target_res, sw, sh, sn, sd, exp_fw, exp_fh in cases:
            prof = self.cfg_mod.compute_resolution_profile(
                target_res, source_width=sw, source_height=sh, sar_num=sn, sar_den=sd
            )
            self.assertEqual(prof.flash_w % 128, 0, f"{target_res} flash_w not div-by-128")
            self.assertEqual(prof.flash_h % 128, 0, f"{target_res} flash_h not div-by-128")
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

        # Linux OOM (-9 / 137) and CUDA OOM MUST NEVER poison Triton or silently switch to SDPA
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

            # Live execute patched dataclasses on Python 3.13/3.14 (fails unpatched with ValueError)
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

        # Verify automatic FP32 retry when --fp16 fails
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
                # L4 + FlashVSR+ 4K base must fail fast in configure_pipeline preflight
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

                # G4 + FlashVSR+ 4K base succeeds cleanly & computes 4:3 auto_4K (2880x2160)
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

            # Checkpoint manager: dry-run preserves directory; confirm_delete=True removes it
            run_dir = root / "chunks" / "old_run_01"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "chunk_0000.mp4").write_bytes(b"0" * 512)
            (run_dir / "manifest.json").write_text(json.dumps({"num_chunks": 1}), encoding="utf-8")

            with redirect_stdout(io.StringIO()):
                listed = self.runner.list_or_clean_checkpoints(root, action="delete_one", target_run_id="old_run_01", confirm_delete=False)
                self.assertTrue(run_dir.exists(), "Dry-run must not delete checkpoint directory")
                self.assertTrue(any(e["run_id"] == "old_run_01" for e in listed))

                self.runner.list_or_clean_checkpoints(root, action="delete_one", target_run_id="old_run_01", confirm_delete=True)
                self.assertFalse(run_dir.exists(), "confirm_delete=True must delete checkpoint directory")


# ---------------------------------------------------------------------------
# Suite 5: README.md Documentation & Code Review Audit
# ---------------------------------------------------------------------------


class TestReadmeAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = README_PATH.read_text(encoding="utf-8")
        cls.nb = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
        cls.code_cells = [c for c in cls.nb["cells"] if c["cell_type"] == "code"]

    def test_readme_matches_all_cells_and_params(self) -> None:
        # Every Cell 1..8 heading must be documented in README.md in order
        last_pos = -1
        for cell_num in range(1, 9):
            marker = f"### Cell {cell_num}"
            pos = self.readme.find(marker)
            self.assertNotEqual(pos, -1, f"README.md missing documentation section '{marker}'")
            self.assertGreater(pos, last_pos, f"README.md section '{marker}' out of order")
            last_pos = pos

        # Every #@param name across Cells 1-8 must appear in README.md
        all_param_names: set[str] = set()
        for cell in self.code_cells:
            all_param_names.update(parse_colab_param_lines("".join(cell["source"])).keys())
        for pname in sorted(all_param_names):
            self.assertIn(f"`{pname}`", self.readme, f"README.md missing parameter `{pname}`")

    def test_readme_gpu_table_models_presets_and_tools(self) -> None:
        from pipeline import config as cfg_mod

        # GPU profiles & verified specs
        for token in (
            "L4",
            "A100_40GB",
            "A100_80GB",
            "G4",
            "T4",
            "RTX PRO 6000 Blackwell",
            "sm_120",
            "96 GB",
            "53 GiB",
            "83.5 GiB",
            "167 GiB",
            "176 GiB",
        ):
            self.assertIn(token, self.readme, f"README.md missing verified GPU detail: {token!r}")

        # All presets, all SeedVR2 models, export formats, audio modes, and engines
        for preset in cfg_mod.QUALITY_PRESET_OPTIONS:
            self.assertIn(preset, self.readme, f"README.md missing preset {preset!r}")
        for model in cfg_mod.SEEDVR2_ALLOWED_MODELS:
            self.assertIn(model, self.readme, f"README.md missing SeedVR2 model {model!r}")
        for fmt in cfg_mod.EXPORT_FORMAT_OPTIONS:
            self.assertIn(fmt, self.readme, f"README.md missing export format {fmt!r}")
        for amode in cfg_mod.AUDIO_MODE_OPTIONS:
            self.assertIn(amode, self.readme, f"README.md missing audio mode {amode!r}")
        for token in ("FlashVSR+", "SeedVR2", "GIMM-VFI", "Practical-RIFE v4.25", "720x480", "build_notebook.py", "validate_pipeline.py"):
            self.assertIn(token, self.readme, f"README.md missing key topic {token!r}")


if __name__ == "__main__":
    unittest.main(verbosity=2)

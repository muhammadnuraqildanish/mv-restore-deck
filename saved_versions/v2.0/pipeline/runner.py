"""High-level notebook orchestration API for the Colab video restoration & upscaling pipeline.

Provides concise, user-friendly entrypoints for every Colab notebook cell while keeping
all state inside explicit ``PipelineSession`` / result objects (zero mutable module globals)
and lazy-importing Colab/PyTorch/IPython so tests run cleanly on Windows without a GPU.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline.config import (
    PipelineConfig,
    ResolutionProfile,
    compute_resolution_profile,
    format_media_file_listing,
    list_media_files,
    resolve_input_video,
    sanitize_filename_tag,
)
from pipeline.encoding import (
    check_fast_resume_chunks,
    compute_segment_times,
    convert_or_swap_audio,
    discover_completed_chunks,
    finalize_video_export,
    prepare_source_chunks,
    save_verified_chunk_to_drive,
    write_chunk_manifest,
)
from pipeline.gpu import (
    GpuExecutionPlan,
    HardwareInfo,
    detect_hardware,
    format_hardware_report,
    resolve_gpu_plan,
)
from pipeline.interpolators import (
    DEFAULT_GIMMVFI_DIR,
    DEFAULT_RIFE_DIR,
    InterpRuntime,
    run_interpolator,
    setup_interpolator,
)
from pipeline.media_tools import (
    SourceDiagnosis,
    VideoProbe,
    atomic_copy_to_drive,
    create_comparison,
    ffprobe_video,
    fmt_duration,
    format_bytes,
    free_gpu_memory,
    inspect_source_video,
    preprocess_source_video,
    print_disk_status,
    probe_valid_video,
    run_cmd,
    trim_preview_clip,
)
from pipeline.upscalers import (
    DEFAULT_FLASHVSR_DIR,
    DEFAULT_SEEDVR2_DIR,
    UpscalerRuntime,
    run_upscaler,
    setup_upscaler,
)

# ---------------------------------------------------------------------------
# Session & Result Data Types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WorkspaceContext:
    """Returned by ``init_workspace`` (Cell 1)."""

    work_dir: Path
    chunks_root: Path
    hardware: HardwareInfo
    default_plan: GpuExecutionPlan
    media_files: tuple[Path, ...]
    drive_mounted: bool


@dataclass(frozen=True)
class SourceToolboxResult:
    """Returned by ``run_source_toolbox`` (Cell 2 — Tool 1)."""

    input_path: Path
    output_path: Path
    diagnosis: SourceDiagnosis
    action: str
    did_preprocess: bool


@dataclass
class PipelineSession:
    """Self-contained session created fresh by ``configure_pipeline`` (Cell 3).

    Re-running Cell 3 constructs a brand-new ``PipelineSession`` with fresh runtimes
    and config so changing upscalers, interpolators, presets, or videos never leaves
    stale state behind.
    """

    config: PipelineConfig
    hardware: HardwareInfo
    resolution_profile: ResolutionProfile
    gpu_plan: GpuExecutionPlan
    input_path: Path
    source_probe: VideoProbe
    run_id: str
    chunks_dir: Path
    final_output_path: Path
    upscaler_runtime: UpscalerRuntime | None = None
    interp_runtime: InterpRuntime | None = None

    @property
    def intermediate_expected_dims(self) -> tuple[int | None, int | None]:
        """FlashVSR+ enforces exact div-by-128 canvas; SeedVR2 preserves exact source aspect."""
        if self.config.upscaler_engine == "flashvsr_plus":
            return self.resolution_profile.flash_w, self.resolution_profile.flash_h
        return None, None


@dataclass(frozen=True)
class PipelineResult:
    """Returned by ``run_pipeline`` (Cell 5) after Stage 4 Drive verification."""

    run_id: str
    final_output_path: Path
    final_probe: VideoProbe
    chunks_dir: Path
    num_chunks: int
    elapsed_seconds: float
    resumed_chunks: int
    processed_chunks: int


# ---------------------------------------------------------------------------
# Cell 1 — Workspace Init, Drive Mount, Hardware Dashboard & File Browser
# ---------------------------------------------------------------------------


def _mount_google_drive_if_available(mount_point: str = "/content/drive") -> bool:
    try:
        from google.colab import drive  # noqa: PLC0415
    except ImportError:
        return False
    drive.mount(mount_point, force_remount=False)
    return True


def _check_ffmpeg_binaries() -> None:
    missing = [b for b in ("ffmpeg", "ffprobe") if shutil.which(b) is None]
    if missing:
        raise RuntimeError(
            f"Required media binaries not found in PATH: {', '.join(missing)}. "
            "Install FFmpeg (e.g. apt-get install ffmpeg) before running."
        )


def init_workspace(
    work_dir: str | Path = "/content/drive/MyDrive/upscale",
    gpu_profile: str = "auto",
    mount_drive: bool = True,
) -> WorkspaceContext:
    """Mount Google Drive (in Colab), inspect GPU/RAM, and print a numbered Drive video listing."""
    print("=" * 72)
    print("CELL 1: WORKSPACE INITIALIZATION & HARDWARE CHECK")
    print("=" * 72)

    if shutil.which("nvidia-smi"):
        subprocess.run(["nvidia-smi"], check=False)

    drive_mounted = False
    if mount_drive:
        drive_mounted = _mount_google_drive_if_available("/content/drive")
        if drive_mounted:
            print("[OK] Google Drive mounted at /content/drive")
        else:
            print("[Info] google.colab not detected — using local filesystem directly.")

    work_path = Path(work_dir).expanduser()
    work_path.mkdir(parents=True, exist_ok=True)
    chunks_root = work_path / "chunks"
    chunks_root.mkdir(parents=True, exist_ok=True)

    hw = detect_hardware()
    preview_cfg = PipelineConfig(work_dir=str(work_path), gpu_profile=gpu_profile)
    default_plan = resolve_gpu_plan(preview_cfg, hw)
    print("\n" + format_hardware_report(hw, default_plan))

    if not hw.cuda_available:
        print(
            "[WARNING] No CUDA GPU detected! In Google Colab go to: "
            "Runtime -> Change runtime type -> select L4, A100, or G4 GPU."
        )

    files = list_media_files(work_path)
    print("\n" + format_media_file_listing(work_path, files))

    disk_target = "/content" if Path("/content").exists() else str(work_path)
    print_disk_status(path=disk_target)

    return WorkspaceContext(
        work_dir=work_path,
        chunks_root=chunks_root,
        hardware=hw,
        default_plan=default_plan,
        media_files=tuple(files),
        drive_mounted=drive_mounted,
    )


# ---------------------------------------------------------------------------
# Cell 2 — Tool 1: Source Inspector & 720x480 / Telecine / Interlace / Crop Fixer
# ---------------------------------------------------------------------------


def run_source_toolbox(
    work_dir: str | Path,
    input_video: str,
    action: str = "inspect_only",
    *,
    manual_crop: str = "",
    fix_color_601_to_709: bool = True,
    light_deblock: bool = False,
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
) -> SourceToolboxResult:
    """Inspect a source video and optionally fix 720x480 SAR, telecine IVTC, deinterlace, or crop."""
    _check_ffmpeg_binaries()
    work_path = Path(work_dir).expanduser()
    src_path = resolve_input_video(work_path, input_video)

    print("=" * 72)
    print(f"TOOL 1: SOURCE INSPECTOR & RESTORATION PRE-PROCESSOR (action={action})")
    print("=" * 72)
    print(f"Inspecting: {src_path} ...")

    diagnosis = inspect_source_video(src_path)
    print("\n" + diagnosis.report)

    norm_action = str(action or "inspect_only").strip()
    if norm_action == "inspect_only":
        print(
            "\n[Inspect Only] No file was modified. "
            f"Recommended action: '{diagnosis.recommended_preprocess_mode}' | "
            f"Recommended TARGET_RES: '{diagnosis.recommended_target_res}' (or 'auto_4K' / 'auto_1080p')."
        )
        return SourceToolboxResult(
            input_path=src_path,
            output_path=src_path,
            diagnosis=diagnosis,
            action=norm_action,
            did_preprocess=False,
        )

    dst_path = work_path / f"{src_path.stem}_prepped.mp4"
    use_tmp = Path(local_tmp_dir) if Path(local_tmp_dir).parent.exists() else None
    out_path, diagnosis = preprocess_source_video(
        src_path,
        dst_path,
        mode=norm_action,
        manual_crop=manual_crop,
        fix_color_601_to_709=fix_color_601_to_709,
        light_deblock=light_deblock,
        diagnosis=diagnosis,
        local_tmp_dir=use_tmp,
    )

    did_preprocess = out_path.resolve() != src_path.resolve()
    if did_preprocess:
        out_probe = ffprobe_video(out_path)
        print("\n" + "=" * 72)
        print("[OK] PRE-PROCESSED VIDEO SAVED TO DRIVE")
        print("=" * 72)
        print(f"Saved Path : {out_path}")
        print(
            f"Output     : {out_probe.width}x{out_probe.height} (SAR {out_probe.sar_num}:{out_probe.sar_den}) | "
            f"{out_probe.fps:.4f} fps | {fmt_duration(out_probe.duration)} | {format_bytes(out_probe.size_bytes)}"
        )
        print(
            f"Next Step  : In Stage 0, set INPUT_VIDEO = 'auto_latest_prepped' "
            f"(or '{out_path.name}') and TARGET_RES = 'auto_4K' / 'auto_1080p'."
        )

    return SourceToolboxResult(
        input_path=src_path,
        output_path=out_path,
        diagnosis=diagnosis,
        action=norm_action,
        did_preprocess=did_preprocess,
    )


# ---------------------------------------------------------------------------
# Cell 3 — Stage 0: Pipeline Configuration & Pre-Flight Checks
# ---------------------------------------------------------------------------


def configure_pipeline(
    *,
    work_dir: str | Path = "/content/drive/MyDrive/upscale",
    input_video: str = "1",
    quality_preset: str = "custom",
    target_res: str = "auto_4K",
    gpu_profile: str = "auto",
    use_deinterlace: bool = False,
    upscaler_engine: str = "flashvsr_plus",
    vsr_mode: str = "turbo",
    temporal_compression: int = 4,
    seedvr2_model: str = "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
    seedvr2_color_correction: str = "lab",
    interp_engine: str = "gimm_vfi",
    interp_multi: int = 2,
    export_format: str = "h265_10bit",
    audio_mode: str = "copy_original",
    test_start_time: str = "0",
    test_seconds: int = 0,
    chunk_seconds: int = 30,
    auto_disconnect: bool = False,
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
    hardware: HardwareInfo | None = None,
    strict_preflight: bool = True,
) -> PipelineSession:
    """Resolve preset, input video, auto aspect profile, and GPU plan into a fresh ``PipelineSession``."""
    _check_ffmpeg_binaries()

    raw_cfg = PipelineConfig(
        work_dir=str(work_dir),
        input_video=str(input_video),
        quality_preset=quality_preset,
        target_res=target_res,
        gpu_profile=gpu_profile,
        use_deinterlace=bool(use_deinterlace),
        upscaler_engine=upscaler_engine,
        vsr_mode=vsr_mode,
        temporal_compression=int(temporal_compression),
        seedvr2_model=seedvr2_model,
        seedvr2_color_correction=seedvr2_color_correction,
        interp_engine=interp_engine,
        interp_multi=int(interp_multi),
        export_format=export_format,
        audio_mode=audio_mode,
        test_start_time=str(test_start_time),
        test_seconds=int(test_seconds),
        chunk_seconds=int(chunk_seconds),
        auto_disconnect=bool(auto_disconnect),
        local_tmp_dir=str(local_tmp_dir),
    )
    cfg = raw_cfg.with_preset_applied()

    cfg.work_path.mkdir(parents=True, exist_ok=True)
    (cfg.work_path / "chunks").mkdir(parents=True, exist_ok=True)
    cfg.local_tmp_path.mkdir(parents=True, exist_ok=True)

    input_path = resolve_input_video(cfg.work_path, cfg.input_video)
    source_probe = ffprobe_video(input_path)
    profile = compute_resolution_profile(cfg.target_res, source_probe=source_probe)
    hw = hardware if hardware is not None else detect_hardware()
    plan = resolve_gpu_plan(cfg, hw, resolution_profile=profile)

    run_id = cfg.compute_run_id(input_path, profile)
    chunks_dir = cfg.work_path / "chunks" / run_id
    chunks_dir.mkdir(parents=True, exist_ok=True)
    final_output_path = cfg.work_path / cfg.final_output_filename(run_id)

    # Print crystal-clear configuration & pre-flight dashboard
    print(format_hardware_report(hw, plan, cfg))
    print("\n" + "=" * 72)
    print("STAGE 0: PIPELINE CONFIGURATION SUMMARY")
    print("=" * 72)
    if cfg.quality_preset != "custom":
        print(f"Quality Preset       : {cfg.quality_preset} (preset defaults applied)")
    else:
        print("Quality Preset       : custom (manual form values)")
    print(f"Input Video          : {input_path}")
    print(
        f"Source Stream        : {source_probe.width}x{source_probe.height} "
        f"(SAR {source_probe.sar_num}:{source_probe.sar_den}, DAR {source_probe.dar_str or f'{source_probe.dar:.2f}'}) | "
        f"{source_probe.fps:.4f} fps ({source_probe.fps_frac}) | "
        f"{fmt_duration(source_probe.duration)} (~{source_probe.nb_frames} frames) | "
        f"codec={source_probe.codec_name} | field_order={source_probe.field_order}"
    )
    print(
        f"Source Audio         : "
        f"{source_probe.audio_codec if source_probe.has_audio else 'None (video-only)'}"
    )
    if cfg.test_seconds > 0:
        print(
            f"Test Preview Trim    : {cfg.test_seconds}s starting at "
            f"{fmt_duration(cfg.test_start_seconds)} ({cfg.test_start_time})"
        )
    else:
        print("Test Preview Trim    : Full video")
    print(f"Inline Deinterlace   : {'ON (bwdif=mode=send_field)' if cfg.use_deinterlace else 'OFF'}")
    print(
        f"Target Resolution    : {cfg.target_res} -> final {profile.final_w}x{profile.final_h} "
        f"({profile.aspect_label}) | FlashVSR+ canvas {profile.flash_w}x{profile.flash_h}"
    )
    if cfg.upscaler_engine == "flashvsr_plus":
        fv = plan.flashvsr
        print(
            f"Stage 2 Upscaler     : FlashVSR+ (mode={cfg.vsr_mode} | "
            f"decode_every={fv.decode_every} | tc={cfg.temporal_compression} | "
            f"offload={fv.cache_offload_mode})"
        )
    else:
        sv = plan.seedvr2
        print(
            f"Stage 2 Upscaler     : SeedVR2 ({cfg.seedvr2_model} | "
            f"batch={sv.batch_size} | chunk={sv.chunk_size} | swap={sv.blocks_to_swap} | "
            f"tiled_vae={'ON' if sv.vae_decode_tiled else 'OFF'} | color={cfg.seedvr2_color_correction})"
        )
    if cfg.interp_multi == 1:
        print("Stage 3 Interpolation: SKIPPED (INTERP_MULTI=1)")
    else:
        detail = (
            f"ds_factor={plan.gimm_vfi.ds_factor}"
            if cfg.interp_engine == "gimm_vfi"
            else f"RIFE v4.25{' + --UHD' if plan.rife.use_uhd else ''}"
        )
        print(f"Stage 3 Interpolation: {cfg.interp_engine} | {cfg.interp_multi}x ({detail})")
    print(f"Stage 4 Export       : {cfg.export_format} | audio={cfg.audio_mode} | Lanczos + Rec.709")
    print(
        f"Chunking             : "
        f"{'Disabled (whole video)' if cfg.chunk_seconds == 0 else f'{cfg.chunk_seconds}s resume-safe chunks'}"
    )
    print(f"Run ID               : {run_id}")
    print(f"Chunks Directory     : {chunks_dir}")
    print(f"Final Drive Output   : {final_output_path}")
    print(
        f"Auto-Disconnect      : "
        f"{'ENABLED (unassigns GPU after Drive verification)' if cfg.auto_disconnect else 'DISABLED'}"
    )

    disk_target = "/content" if Path("/content").exists() else str(cfg.local_tmp_path)
    print_disk_status(path=disk_target)

    # Helpful source restoration nudges
    if not source_probe.is_square_pixels and not input_path.stem.lower().endswith("_prepped"):
        print(
            f"[HINT] Source has non-square pixels (SAR {source_probe.sar_num}:{source_probe.sar_den}, "
            f"{source_probe.width}x{source_probe.height}). Consider running Cell 2 (Tool 1) first!"
        )
    if source_probe.field_order in ("tt", "bb", "tb", "bt") and not cfg.use_deinterlace:
        print(
            f"[HINT] Source field_order is '{source_probe.field_order}' (interlaced/telecined). "
            "Run Cell 2 (Tool 1) to check if IVTC or deinterlacing is needed."
        )

    # Pre-flight validation: test start time bounds
    if cfg.test_seconds > 0 and source_probe.duration > 0 and cfg.test_start_seconds >= source_probe.duration:
        raise ValueError(
            f"TEST_START_TIME ({cfg.test_start_time} = {cfg.test_start_seconds:.1f}s) is past "
            f"the end of {input_path.name} ({fmt_duration(source_probe.duration)})."
        )

    # Pre-flight RAM/VRAM guardrail (e.g. FlashVSR+ 4K base on L4 53GB RAM)
    if strict_preflight and plan.blocking_errors:
        joined = "\n".join(f"  - {e}" for e in plan.blocking_errors)
        raise RuntimeError(
            "Pre-flight GPU/RAM safety guardrail stopped this configuration before running:\n"
            f"{joined}\n"
            "Adjust your Stage 0 settings above (or pass strict_preflight=False to force anyway)."
        )

    return PipelineSession(
        config=cfg,
        hardware=hw,
        resolution_profile=profile,
        gpu_plan=plan,
        input_path=input_path,
        source_probe=source_probe,
        run_id=run_id,
        chunks_dir=chunks_dir,
        final_output_path=final_output_path,
    )


# ---------------------------------------------------------------------------
# Cell 4 — Stage 1: Install Selected Models & Smoke Test
# ---------------------------------------------------------------------------


def install_models(
    session: PipelineSession,
    *,
    flashvsr_dir: str | Path = DEFAULT_FLASHVSR_DIR,
    seedvr2_dir: str | Path = DEFAULT_SEEDVR2_DIR,
    gimm_dir: str | Path = DEFAULT_GIMMVFI_DIR,
    rife_dir: str | Path = DEFAULT_RIFE_DIR,
) -> PipelineSession:
    """Install ONLY the upscaler and interpolator selected in ``session.config``."""
    cfg = session.config
    plan = session.gpu_plan
    hw = session.hardware

    session.upscaler_runtime = setup_upscaler(
        cfg,
        plan,
        flashvsr_dir=flashvsr_dir,
        seedvr2_dir=seedvr2_dir,
        initial_torch_version=hw.torch_version,
        initial_cuda_version=hw.cuda_version,
    )
    session.interp_runtime = setup_interpolator(
        cfg,
        plan,
        gimm_dir=gimm_dir,
        rife_dir=rife_dir,
    )
    disk_target = "/content" if Path("/content").exists() else str(cfg.local_tmp_path)
    print_disk_status(path=disk_target)
    return session


# ---------------------------------------------------------------------------
# Cell 5 — Full Pipeline Runner (Preview -> Deint -> Chunks -> Stage 4 -> Auto-Disconnect)
# ---------------------------------------------------------------------------


def _run_stage1_preview_and_deinterlace(session: PipelineSession) -> tuple[Path, VideoProbe]:
    cfg = session.config
    stage0_source = session.input_path

    # Step 1A: Optional TEST_SECONDS preview trim (with custom TEST_START_TIME)
    if cfg.test_seconds > 0:
        start_s = cfg.test_start_seconds
        start_suffix = f"_at{int(round(start_s))}s" if start_s > 0 else ""
        preview_name = f"stage0_preview_{cfg.test_seconds}s{start_suffix}.mp4"
        preview_drive = session.chunks_dir / preview_name
        if probe_valid_video(preview_drive, "Stage 0 Preview Cache", raise_on_error=False):
            print(f"[RESUME SKIP] Preview clip already cached on Drive: {preview_drive}")
        else:
            local_preview = cfg.local_tmp_path / preview_name
            print(
                f"[Stage 1A] Trimming {cfg.test_seconds}s preview clip starting at "
                f"{fmt_duration(start_s)}..."
            )
            trim_preview_clip(
                session.input_path,
                local_preview,
                start_time=cfg.test_start_time,
                duration_sec=cfg.test_seconds,
                include_audio=False,
            )
            atomic_copy_to_drive(local_preview, preview_drive)
            local_preview.unlink(missing_ok=True)
            print(f"[OK] Saved preview clip to Drive: {preview_drive}")
        stage0_source = preview_drive

    # Step 1B: Optional inline bwdif deinterlace
    if cfg.use_deinterlace:
        deint_drive = session.chunks_dir / "stage1_deinterlaced.mp4"
        if probe_valid_video(deint_drive, "Stage 1 Deinterlace Cache", raise_on_error=False):
            print(f"[RESUME SKIP] Deinterlaced clip already cached on Drive: {deint_drive}")
        else:
            local_deint = cfg.local_tmp_path / "stage1_deinterlaced.mp4"
            print("[Stage 1B] Running CPU FFmpeg bwdif=mode=send_field (visually lossless CRF 14)...")
            deint_cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(stage0_source),
                "-vf",
                "bwdif=mode=send_field",
                "-c:v",
                "libx264",
                "-crf",
                "14",
                "-preset",
                "fast",
                "-c:a",
                "copy",
                str(local_deint),
            ]
            try:
                run_cmd(deint_cmd, label="Stage 1B Deinterlace (bwdif)")
            except RuntimeError as exc:
                print(
                    f"[WARNING] -c:a copy failed during MP4 deinterlace intermediate ({exc}). "
                    "Retrying video-only (-an); original audio is still muxed in Stage 4."
                )
                local_deint.unlink(missing_ok=True)
                run_cmd(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        str(stage0_source),
                        "-vf",
                        "bwdif=mode=send_field",
                        "-c:v",
                        "libx264",
                        "-crf",
                        "14",
                        "-preset",
                        "fast",
                        "-an",
                        str(local_deint),
                    ],
                    label="Stage 1B Deinterlace (video-only fallback)",
                )
            probe_valid_video(local_deint, "Stage 1B Deinterlace")
            atomic_copy_to_drive(local_deint, deint_drive)
            local_deint.unlink(missing_ok=True)
            print(f"[OK] Saved deinterlaced intermediate to Drive: {deint_drive}")
        stage1_out = deint_drive
    else:
        stage1_out = stage0_source

    active_info = probe_valid_video(stage1_out, "Stage 1 Active Input")
    assert active_info is not None
    print(
        f"\n[Stage 1 Ready] {stage1_out.name} -> {active_info.width}x{active_info.height} | "
        f"{active_info.fps:.4f} fps ({active_info.fps_frac}) | "
        f"{fmt_duration(active_info.duration)} (~{active_info.nb_frames} frames)"
    )
    return stage1_out, active_info


def _safe_auto_disconnect(final_drive_path: Path, expected_size: int) -> None:
    """Safely unassign Colab GPU runtime ONLY after confirming the Drive output exists & matches."""
    if not final_drive_path.is_file():
        print(f"[AUTO_DISCONNECT ABORTED] Expected Drive output missing: {final_drive_path}")
        return
    actual_size = final_drive_path.stat().st_size
    if actual_size <= 0 or (expected_size > 0 and actual_size != expected_size):
        print(
            f"[AUTO_DISCONNECT ABORTED] Drive file size mismatch "
            f"(actual={actual_size}, expected={expected_size}): {final_drive_path}"
        )
        return

    print(
        "\n[AUTO_DISCONNECT] Final output verified on Google Drive "
        f"({format_bytes(actual_size)}). Flushing buffers and unassigning GPU runtime..."
    )
    try:
        os.sync()
    except AttributeError:
        pass
    time.sleep(5)
    try:
        from google.colab import runtime  # noqa: PLC0415

        runtime.unassign()
    except ImportError:
        print("[AUTO_DISCONNECT] google.colab.runtime not available (non-Colab environment).")


def run_pipeline(
    session: PipelineSession,
    *,
    allow_auto_install: bool = True,
) -> PipelineResult:
    """Execute the complete resume-safe pipeline: Stage 1 -> Chunks (Stage 2+3) -> Stage 4 Export."""
    _check_ffmpeg_binaries()
    t_total_start = time.time()

    cfg = session.config
    profile = session.resolution_profile
    plan = session.gpu_plan

    if session.upscaler_runtime is None or session.interp_runtime is None:
        if allow_auto_install:
            print("[Info] Models not yet installed in this session — running install_models() first...")
            install_models(session)
        else:
            raise RuntimeError("Models not installed in PipelineSession; run install_models(session) first.")

    assert session.upscaler_runtime is not None
    assert session.interp_runtime is not None

    if not session.hardware.cuda_available:
        raise RuntimeError(
            "No CUDA GPU available! Switch to an L4, A100, or G4 runtime in Google Colab."
        )

    print("=" * 72)
    print(f"RUNNING PIPELINE: {session.run_id}")
    print("=" * 72)

    stage1_output, active_info = _run_stage1_preview_and_deinterlace(session)
    expected_w, expected_h = session.intermediate_expected_dims

    src_chunks_dir = cfg.local_tmp_path / "src_chunks"
    work_chunk_dir = cfg.local_tmp_path / "chunk_work"
    gimm_frames_root = cfg.local_tmp_path / "gimm_frames"
    for d in (src_chunks_dir, work_chunk_dir, gimm_frames_root):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    split_times = compute_segment_times(active_info.duration, cfg.chunk_seconds)
    is_chunked = len(split_times) > 0
    expected_total_chunks = (len(split_times) + 1) if is_chunked else 1

    resumed_chunks = 0
    processed_chunks = 0

    pre_verified = check_fast_resume_chunks(
        session.chunks_dir,
        session.run_id,
        expected_total_chunks,
        expected_w=expected_w,
        expected_h=expected_h,
    )

    if pre_verified is not None:
        completed_chunks = pre_verified
        num_chunks = expected_total_chunks
        resumed_chunks = num_chunks
        source_chunks: list[Path] = []
        print(f"[FAST RESUME] All {num_chunks} chunk(s) already verified on Drive — skipping Stages 2 & 3!")
    else:
        source_chunks, split_times, is_chunked = prepare_source_chunks(
            stage1_output,
            active_info,
            src_chunks_dir,
            cfg.chunk_seconds,
        )
        num_chunks = len(source_chunks)
        write_chunk_manifest(
            session.chunks_dir,
            {
                "run_id": session.run_id,
                "num_chunks": num_chunks,
                "chunk_seconds": cfg.chunk_seconds,
                "target_res": cfg.target_res,
                "final_w": profile.final_w,
                "final_h": profile.final_h,
                "gpu_profile": plan.profile_name,
                "upscaler_engine": cfg.upscaler_engine,
                "vsr_mode": cfg.vsr_mode if cfg.upscaler_engine == "flashvsr_plus" else None,
                "seedvr2_model": cfg.seedvr2_model if cfg.upscaler_engine == "seedvr2" else None,
                "temporal_compression": cfg.temporal_compression,
                "interp_engine": cfg.interp_engine if cfg.interp_multi > 1 else "none",
                "interp_multi": cfg.interp_multi,
                "use_deinterlace": cfg.use_deinterlace,
                "export_format": cfg.export_format,
                "audio_mode": cfg.audio_mode,
                "test_start_time": cfg.test_start_time,
                "test_seconds": cfg.test_seconds,
                "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            },
        )
        print(f"[Plan] Total chunks to process: {num_chunks} | Checkpoint dir: {session.chunks_dir}")

        if (
            cfg.interp_multi > 1
            and cfg.interp_engine == "gimm_vfi"
            and not is_chunked
            and profile.is_4k_tier
            and active_info.nb_frames > 2500
        ):
            print(
                f"[WARNING] Unchunked 4K GIMM-VFI with ~{active_info.nb_frames} PNG frames may use "
                "substantial local SSD space. Setting CHUNK_SECONDS=30 or 60 is strongly recommended."
            )
        completed_chunks = []

    t_chunks_start = time.time()
    disk_target = "/content" if Path("/content").exists() else str(cfg.local_tmp_path)

    for idx, src_chunk in enumerate(source_chunks):
        drive_chunk = session.chunks_dir / f"chunk_{idx:04d}.mp4"
        print("\n" + "-" * 72)
        print(f"CHUNK {idx + 1}/{num_chunks} -> {drive_chunk.name}")
        print("-" * 72)

        existing_info = probe_valid_video(
            drive_chunk,
            f"Resume Check chunk_{idx:04d}",
            expected_w=expected_w,
            expected_h=expected_h,
            raise_on_error=False,
        )
        if existing_info is not None:
            print(
                f"[RESUME SKIP] Verified on Drive ({format_bytes(existing_info.size_bytes)}, "
                f"{existing_info.fps:.3f} fps, {fmt_duration(existing_info.duration)})."
            )
            completed_chunks.append(drive_chunk)
            resumed_chunks += 1
            continue

        t_chunk = time.time()
        local_vsr = work_chunk_dir / f"chunk_{idx:04d}_vsr.mp4"
        local_interp = work_chunk_dir / f"chunk_{idx:04d}_interp.mp4"

        try:
            # Stage 2: Diffusion Upscaling
            session.upscaler_runtime = run_upscaler(
                src_chunk,
                local_vsr,
                cfg,
                profile,
                plan,
                session.upscaler_runtime,
            )
            free_gpu_memory()

            # Stage 3: Selectable Frame Interpolation
            if cfg.interp_multi == 1:
                print("  [Stage 3] Skipped (INTERP_MULTI=1).")
                local_ready = local_vsr
            else:
                run_interpolator(
                    local_vsr,
                    local_interp,
                    cfg,
                    plan,
                    session.interp_runtime,
                    chunk_idx=idx,
                    is_chunked=is_chunked,
                    frames_root=gimm_frames_root,
                    expected_w=expected_w,
                    expected_h=expected_h,
                )
                local_vsr.unlink(missing_ok=True)
                free_gpu_memory()
                local_ready = local_interp

            # Atomically persist chunk to Drive
            print(f"  [Drive Save] Copying verified chunk to {drive_chunk} ...")
            saved_info = save_verified_chunk_to_drive(
                local_ready,
                drive_chunk,
                f"Drive Chunk {idx + 1}/{num_chunks}",
                expected_w=expected_w,
                expected_h=expected_h,
            )
            completed_chunks.append(drive_chunk)

            processed_chunks += 1
            chunk_elapsed = time.time() - t_chunk
            avg_chunk = (time.time() - t_chunks_start) / processed_chunks
            remaining = num_chunks - (idx + 1)
            print(
                f"[OK] Chunk {idx + 1}/{num_chunks} complete in {fmt_duration(chunk_elapsed)} | "
                f"{format_bytes(saved_info.size_bytes)} | {saved_info.fps:.3f} fps | "
                f"Est. remaining: {fmt_duration(avg_chunk * remaining)}"
            )
        finally:
            local_vsr.unlink(missing_ok=True)
            local_interp.unlink(missing_ok=True)
            leftover = gimm_frames_root / f"chunk_{idx:04d}"
            if leftover.exists():
                shutil.rmtree(leftover, ignore_errors=True)
            free_gpu_memory()
            print_disk_status(prefix=" ", path=disk_target)

    if src_chunks_dir.exists():
        shutil.rmtree(src_chunks_dir, ignore_errors=True)

    # Re-validate all Drive chunks before Stage 4
    verified_chunks = discover_completed_chunks(
        session.chunks_dir,
        expected_w=expected_w,
        expected_h=expected_h,
        fallback_count=len(completed_chunks),
    )

    print("\n" + "=" * 72)
    print(f"STAGE 4: FINAL ENCODE ({cfg.export_format} / {cfg.audio_mode})")
    print("=" * 72)
    t_stage4 = time.time()
    final_path, final_probe = finalize_video_export(
        verified_chunks,
        session.input_path,
        session.source_probe,
        session.final_output_path,
        cfg,
        profile,
        local_tmp_dir=cfg.local_tmp_path,
    )

    total_elapsed = time.time() - t_total_start
    print("\n" + "=" * 72)
    print("PIPELINE COMPLETE — FINAL OUTPUT VERIFIED ON GOOGLE DRIVE")
    print("=" * 72)
    print(f"Saved Path   : {final_path}")
    print(f"File Size    : {format_bytes(final_probe.size_bytes)}")
    print(f"Resolution   : {final_probe.width}x{final_probe.height} ({profile.aspect_label})")
    print(f"Codec / Pix  : {final_probe.codec_name} / {final_probe.pix_fmt} ({cfg.export_format})")
    print(f"Frame Rate   : {final_probe.fps:.4f} fps ({final_probe.fps_frac})")
    print(f"Duration     : {fmt_duration(final_probe.duration)} (~{final_probe.nb_frames} frames)")
    audio_desc = (
        f"{final_probe.audio_codec} ({cfg.audio_mode})" if final_probe.has_audio else "None"
    )
    print(f"Audio Track  : {audio_desc}")
    print(
        f"Chunks       : {len(verified_chunks)} total "
        f"({processed_chunks} processed, {resumed_chunks} resumed)"
    )
    print(f"Stage 4 Time : {fmt_duration(time.time() - t_stage4)} | Total: {fmt_duration(total_elapsed)}")
    print(f"Chunk Cache  : {session.chunks_dir} (kept safely; manage via Tool 4)")

    if cfg.auto_disconnect:
        _safe_auto_disconnect(final_path, final_probe.size_bytes)
    else:
        print(
            "\n[Note] AUTO_DISCONNECT=False — remember to disconnect your GPU runtime "
            "when done to save Colab compute units."
        )

    return PipelineResult(
        run_id=session.run_id,
        final_output_path=final_path,
        final_probe=final_probe,
        chunks_dir=session.chunks_dir,
        num_chunks=len(verified_chunks),
        elapsed_seconds=total_elapsed,
        resumed_chunks=resumed_chunks,
        processed_chunks=processed_chunks,
    )


# ---------------------------------------------------------------------------
# Cell 6 — Tool 2: Side-by-Side / Split-Wipe Comparison Generator
# ---------------------------------------------------------------------------


def _resolve_comparison_video(work_path: Path, spec: str | Path) -> Path:
    raw = str(spec or "").strip()
    if raw.lower() == "auto_latest_output":
        media = list_media_files(work_path)
        outputs = [
            p
            for p in media
            if any(
                tag in p.stem.lower()
                for tag in ("_h265_10bit", "_h264_compat", "_prores_422_hq")
            )
        ]
        if not outputs:
            raise FileNotFoundError(
                f"No final pipeline output (*_h265_10bit / *_h264_compat / *_prores_422_hq) found in {work_path}.\n"
                f"{format_media_file_listing(work_path, media)}"
            )
        outputs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return outputs[0]
    return resolve_input_video(work_path, raw)


def run_comparison_tool(
    work_dir: str | Path,
    before_video: str | Path,
    after_video: str | Path = "auto_latest_output",
    *,
    mode: str = "side_by_side",
    start_time: str | int | float = "0",
    sample_seconds: float = 10,
    label_left: str = "Original",
    label_right: str = "Restored",
    output_name: str = "",
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
    display_inline: bool = True,
) -> dict[str, Any]:
    """Create a before/after comparison MP4 + PNG contact sheet and optionally display inline."""
    _check_ffmpeg_binaries()
    work_path = Path(work_dir).expanduser()
    before_path = _resolve_comparison_video(work_path, before_video)
    after_path = _resolve_comparison_video(work_path, after_video)

    comp_dir = work_path / "comparisons"
    comp_dir.mkdir(parents=True, exist_ok=True)

    if output_name and output_name.strip():
        stem = sanitize_filename_tag(Path(output_name.strip()).stem)
    else:
        stem = sanitize_filename_tag(f"compare_{after_path.stem}_{mode}")

    drive_mp4 = comp_dir / f"{stem}.mp4"
    drive_png = comp_dir / f"{stem}_sheet.png"

    tmp_root = Path(local_tmp_dir)
    use_local = tmp_root.parent.exists()
    if use_local:
        tmp_root.mkdir(parents=True, exist_ok=True)
        render_mp4 = tmp_root / drive_mp4.name
        render_png = tmp_root / drive_png.name
    else:
        render_mp4 = drive_mp4
        render_png = drive_png

    print("=" * 72)
    print(f"TOOL 2: BEFORE/AFTER VISUAL COMPARISON ({mode})")
    print("=" * 72)
    print(f"Before : {before_path.name}")
    print(f"After  : {after_path.name}")

    result = create_comparison(
        before_path,
        after_path,
        render_mp4,
        render_png,
        mode=mode,
        label_left=label_left,
        label_right=label_right,
        sample_seconds=sample_seconds,
        start_time=start_time,
    )

    if use_local:
        atomic_copy_to_drive(render_mp4, drive_mp4)
        render_mp4.unlink(missing_ok=True)
        final_png: Path | None = None
        if result.get("out_png") is not None and Path(result["out_png"]).is_file():
            atomic_copy_to_drive(render_png, drive_png)
            render_png.unlink(missing_ok=True)
            final_png = drive_png
        result["out_mp4"] = drive_mp4
        result["out_png"] = final_png

    print(f"[OK] Comparison MP4 saved : {result['out_mp4']}")
    if result.get("out_png"):
        print(f"[OK] Contact sheet PNG    : {result['out_png']}")
        if display_inline:
            try:
                from IPython.display import Image, display  # noqa: PLC0415

                display(Image(filename=str(result["out_png"])))
            except Exception:
                pass
    return result


# ---------------------------------------------------------------------------
# Cell 7 — Tool 3: Audio Compatibility Converter & External Audio Swapper
# ---------------------------------------------------------------------------


def _resolve_external_audio(work_path: Path, spec: str | Path) -> Path:
    raw = str(spec or "").strip()
    candidate = Path(raw).expanduser()
    if candidate.is_file() and candidate.stat().st_size > 0:
        return candidate
    in_work = work_path / raw
    if in_work.is_file() and in_work.stat().st_size > 0:
        return in_work
    # Fall back to video resolver in case user passed an index or video file
    return resolve_input_video(work_path, raw)


def run_audio_tool(
    work_dir: str | Path,
    input_video: str | Path,
    *,
    audio_mode: str = "aac_256k",
    external_audio: str | Path = "",
    audio_delay_ms: float = 0.0,
    output_name: str = "",
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
) -> tuple[Path, VideoProbe]:
    """Convert audio (e.g. AC-3 -> AAC) or swap external audio while keeping video untouched."""
    _check_ffmpeg_binaries()
    work_path = Path(work_dir).expanduser()
    video_path = _resolve_comparison_video(work_path, input_video)

    ext_audio_path: Path | None = None
    if external_audio and str(external_audio).strip():
        ext_audio_path = _resolve_external_audio(work_path, external_audio)

    out_path: Path | None = None
    if output_name and output_name.strip():
        out_path = work_path / output_name.strip()

    use_tmp = Path(local_tmp_dir) if Path(local_tmp_dir).parent.exists() else None

    print("=" * 72)
    print(f"TOOL 3: AUDIO CONVERTER / SWAPPER (mode={audio_mode}, video=-c:v copy)")
    print("=" * 72)
    print(f"Video Source   : {video_path.name}")
    if ext_audio_path is not None:
        print(f"External Audio : {ext_audio_path.name} (delay={audio_delay_ms:+.1f} ms)")
    elif abs(audio_delay_ms) >= 0.1:
        print(f"Audio Delay    : {audio_delay_ms:+.1f} ms")

    saved_path, out_probe = convert_or_swap_audio(
        video_path,
        out_path,
        audio_mode=audio_mode,
        external_audio_path=ext_audio_path,
        audio_delay_ms=audio_delay_ms,
        local_tmp_dir=use_tmp,
    )
    print(f"[OK] Saved: {saved_path}")
    print(
        f"     Video: {out_probe.codec_name} {out_probe.width}x{out_probe.height} (untouched) | "
        f"Audio: {out_probe.audio_codec or 'none'} | Size: {format_bytes(out_probe.size_bytes)}"
    )
    return saved_path, out_probe


# ---------------------------------------------------------------------------
# Cell 8 — Tool 4: Google Drive Checkpoint & Cache Manager
# ---------------------------------------------------------------------------


def _dir_size_bytes(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def list_or_clean_checkpoints(
    work_dir: str | Path,
    *,
    action: str = "list",
    target_run_id: str = "",
    confirm_delete: bool = False,
) -> list[dict[str, Any]]:
    """Inspect or safely delete Drive chunk checkpoint runs under ``work_dir/chunks/``."""
    allowed_actions = ("list", "delete_one", "delete_completed", "delete_all")
    if action not in allowed_actions:
        raise ValueError(f"action must be one of {allowed_actions}, got {action!r}")

    work_path = Path(work_dir).expanduser()
    chunks_root = work_path / "chunks"
    print("=" * 72)
    print(f"TOOL 4: DRIVE CHECKPOINT & CACHE MANAGER (action={action})")
    print("=" * 72)

    if not chunks_root.is_dir():
        print(f"[Info] No chunks directory found at {chunks_root}.")
        return []

    run_dirs = sorted(
        (d for d in chunks_root.iterdir() if d.is_dir()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not run_dirs:
        print(f"[Info] No checkpoint runs found in {chunks_root}.")
        return []

    entries: list[dict[str, Any]] = []
    total_bytes = 0
    for idx, rdir in enumerate(run_dirs, start=1):
        manifest_path = rdir / "manifest.json"
        manifest: dict[str, Any] = {}
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                manifest = {}

        done_chunks = len(list(rdir.glob("chunk_*.mp4")))
        expected_chunks = manifest.get("num_chunks")
        size_b = _dir_size_bytes(rdir)
        total_bytes += size_b

        # Check if a matching final output exists in work_dir
        matching_outputs = [
            p
            for p in work_path.glob(f"{rdir.name}_*")
            if p.is_file() and p.stat().st_size > 0
        ]
        entries.append(
            {
                "index": idx,
                "run_id": rdir.name,
                "path": rdir,
                "done_chunks": done_chunks,
                "expected_chunks": expected_chunks,
                "size_bytes": size_b,
                "has_final_output": len(matching_outputs) > 0,
                "final_outputs": [p.name for p in matching_outputs],
                "engine": manifest.get("upscaler_engine", "?"),
                "target_res": manifest.get("target_res", "?"),
            }
        )

    print(f"Found {len(entries)} checkpoint run(s) using {format_bytes(total_bytes)} total:")
    for e in entries:
        exp = e["expected_chunks"] if e["expected_chunks"] is not None else "?"
        done_tag = " [FINAL OUTPUT EXISTS]" if e["has_final_output"] else ""
        print(
            f"  [{e['index']}] {e['run_id']}\n"
            f"      chunks: {e['done_chunks']}/{exp} | size: {format_bytes(e['size_bytes'])} | "
            f"engine: {e['engine']} | res: {e['target_res']}{done_tag}"
        )

    if action == "list":
        return entries

    # Resolve deletion targets
    to_delete: list[dict[str, Any]] = []
    if action == "delete_all":
        to_delete = list(entries)
    elif action == "delete_completed":
        to_delete = [e for e in entries if e["has_final_output"]]
    elif action == "delete_one":
        raw_target = str(target_run_id or "").strip()
        if not raw_target:
            print("\n[Safe No-Op] Provide target_run_id (exact run_id or index number like '1').")
            return entries
        idx_str = raw_target[1:].strip() if raw_target.startswith("#") else raw_target
        if idx_str.isdigit():
            idx_val = int(idx_str)
            to_delete = [e for e in entries if e["index"] == idx_val]
        else:
            to_delete = [e for e in entries if e["run_id"] == raw_target]
        if not to_delete:
            print(f"\n[Not Found] No checkpoint run matches {target_run_id!r}.")
            return entries

    if not to_delete:
        print(f"\n[Info] Nothing matched action='{action}'.")
        return entries

    reclaim_bytes = sum(e["size_bytes"] for e in to_delete)
    if not confirm_delete:
        print(
            f"\n[Safe Dry-Run] Would delete {len(to_delete)} run(s) "
            f"({format_bytes(reclaim_bytes)}): {[e['run_id'] for e in to_delete]}"
        )
        print("Set CONFIRM_DELETE = True to actually delete these checkpoint directories.")
        return entries

    for e in to_delete:
        shutil.rmtree(e["path"])
        print(f"  [Deleted] {e['run_id']} ({format_bytes(e['size_bytes'])})")
    print(f"[OK] Reclaimed {format_bytes(reclaim_bytes)} on Google Drive.")
    return entries


__all__ = [
    "WorkspaceContext",
    "SourceToolboxResult",
    "PipelineSession",
    "PipelineResult",
    "init_workspace",
    "run_source_toolbox",
    "configure_pipeline",
    "install_models",
    "run_pipeline",
    "run_comparison_tool",
    "run_audio_tool",
    "list_or_clean_checkpoints",
]

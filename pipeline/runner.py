"""High-level notebook orchestration API for the Colab video restoration & upscaling pipeline.

Provides concise, user-friendly entrypoints for every Colab notebook cell — including
Phase 2 tools (lossless DVD/VIDEO_TS extraction, 90s/2000s MV restoration & QC, studio
audio FFT auto-sync & 2-pass loudnorm, 35mm film grain finishing, and multi-video batch
queue mode) — while keeping all state inside explicit session/result objects (zero mutable
module globals) and lazy-importing Colab/PyTorch/NumPy/IPython.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from pipeline.config import (
    PipelineConfig,
    ResolutionProfile,
    compute_resolution_profile,
    format_media_file_listing,
    list_media_files,
    resolve_batch_inputs,
    resolve_input_video,
    sanitize_filename_tag,
)
from pipeline.dvd_tools import (
    DvdInspection,
    extract_dvd_to_mkv,
    inspect_dvd_source,
    normalize_dvd_source,
    remux_and_fix_timestamps,
    split_mkv_by_chapters,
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
from pipeline.mv_tools import (
    AudioSyncReport,
    analyze_broadcast_levels,
    apply_mv_cleanup,
    create_cadence_diagnostic,
    detect_black_slate,
    generate_logo_grid_overlay,
    normalize_audio_loudness,
    sync_and_mux_studio_audio,
    trim_dead_slate,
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
class DvdToolboxResult:
    """Returned by ``run_dvd_tool`` (DVD / VIDEO_TS / ISO extractor & chapter splitter)."""

    source_path: Path
    action: str
    inspection: DvdInspection | None = None
    output_files: tuple[Path, ...] = ()
    summary: str = ""


@dataclass(frozen=True)
class SourceToolboxResult:
    """Returned by ``run_source_toolbox`` (Source Inspector & 720x480 / IVTC / Crop Fixer)."""

    input_path: Path
    output_path: Path
    diagnosis: SourceDiagnosis
    action: str
    did_preprocess: bool


@dataclass(frozen=True)
class MvToolboxResult:
    """Returned by ``run_mv_cleanup_tool`` (90s/2000s MV restoration, cadence & broadcast QC)."""

    input_path: Path
    action: str
    output_path: Path | None = None
    artifacts: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


@dataclass
class PipelineSession:
    """Self-contained session created fresh by ``configure_pipeline``.

    Re-running Stage 0 constructs a brand-new ``PipelineSession`` with fresh runtimes
    and config so changing upscalers, interpolators, presets, or videos never leaves
    stale state behind. When ``INPUT_VIDEO`` specifies multiple videos (e.g. ``"1,2"``
    or ``"batch_all"``), ``batch_sessions`` holds all queued sessions transparently.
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
    normalize_lufs: float | None = None
    batch_sessions: tuple[PipelineSession, ...] = ()

    @property
    def is_batch(self) -> bool:
        return len(self.batch_sessions) > 1

    @property
    def intermediate_expected_dims(self) -> tuple[int | None, int | None]:
        """FlashVSR+ enforces exact div-by-128 canvas; SeedVR2 preserves exact source aspect."""
        if self.config.upscaler_engine == "flashvsr_plus":
            return self.resolution_profile.flash_w, self.resolution_profile.flash_h
        return None, None


@dataclass(frozen=True)
class PipelineResult:
    """Returned by ``run_pipeline`` for a single video after Stage 4 Drive verification."""

    run_id: str
    final_output_path: Path
    final_probe: VideoProbe
    chunks_dir: Path
    num_chunks: int
    elapsed_seconds: float
    resumed_chunks: int
    processed_chunks: int


@dataclass
class BatchPipelineSession:
    """Explicit multi-video batch queue created by ``configure_batch_pipeline``."""

    work_dir: Path
    batch_spec: str
    sessions: list[PipelineSession]

    @property
    def config(self) -> PipelineConfig:
        return self.sessions[0].config

    @property
    def hardware(self) -> HardwareInfo:
        return self.sessions[0].hardware

    @property
    def gpu_plan(self) -> GpuExecutionPlan:
        return self.sessions[0].gpu_plan


@dataclass(frozen=True)
class BatchPipelineResult:
    """Aggregated result returned by ``run_batch_pipeline`` (or ``run_pipeline`` on a batch session)."""

    total_inputs: int
    results: tuple[PipelineResult, ...]
    failed: tuple[tuple[Path, str], ...]
    elapsed_seconds: float


# ---------------------------------------------------------------------------
# Internal Helpers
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


def _parse_optional_lufs(value: float | int | str | None) -> float | None:
    """Parse an optional LUFS loudness target (accepts None, 'off', 0, -14, '-14 LUFS')."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return None if v == 0.0 else v
    raw = str(value).strip().lower()
    if not raw or raw in ("off", "none", "disabled", "0", "0.0"):
        return None
    token = raw.replace("lufs", "").strip()
    val = float(token)
    return None if val == 0.0 else val


def _display_png_inline(png_path: Path | None) -> None:
    if png_path is None or not png_path.is_file():
        return
    try:
        from IPython.display import Image, display  # noqa: PLC0415

        display(Image(filename=str(png_path)))
    except Exception:
        pass


def _resolve_tool_video(work_path: Path, spec: str | Path) -> Path:
    """Resolve video input with extra keywords: ``auto_latest_output`` and ``auto_latest_cleaned``."""
    raw = str(spec or "").strip()
    low = raw.lower()
    if low == "auto_latest_output":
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

    if low == "auto_latest_cleaned":
        media = list_media_files(work_path)
        cleaned = [
            p
            for p in media
            if p.stem.lower().endswith(("_cleaned", "_trimmed", "_prepped"))
        ]
        if not cleaned:
            raise FileNotFoundError(
                f"No '*_cleaned.*' / '*_trimmed.*' / '*_prepped.*' video found in {work_path}.\n"
                f"{format_media_file_listing(work_path, media)}"
            )
        cleaned.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return cleaned[0]

    return resolve_input_video(work_path, raw)


def _resolve_dvd_path(work_path: Path, source_path: str | Path, *, allow_file_index: bool = False) -> Path:
    raw = str(source_path or "").strip()
    if not raw or raw.lower() == "auto_find_dvd":
        # Auto-discover VIDEO_TS directory or .iso inside work_path
        candidates: list[Path] = []
        if (work_path / "VIDEO_TS").is_dir():
            candidates.append(work_path / "VIDEO_TS")
        for child in sorted(work_path.iterdir()) if work_path.is_dir() else []:
            if child.is_file() and child.suffix.lower() in (".iso", ".img"):
                candidates.append(child)
            elif child.is_dir():
                if (child / "VIDEO_TS.IFO").is_file():
                    candidates.append(child)
                elif (child / "VIDEO_TS").is_dir():
                    candidates.append(child / "VIDEO_TS")
        if candidates:
            return candidates[0]
        raise FileNotFoundError(
            f"No VIDEO_TS folder or .iso image found automatically inside {work_path}. "
            "Pass the folder or .iso path explicitly."
        )

    direct = Path(raw).expanduser()
    if direct.exists():
        return direct
    rel = work_path / raw
    if rel.exists():
        return rel
    if allow_file_index:
        return _resolve_tool_video(work_path, raw)
    raise FileNotFoundError(
        f"DVD source not found: {raw!r} (checked {direct} and {rel})."
    )


# ---------------------------------------------------------------------------
# Cell 1 — Workspace Init, Drive Mount, Hardware Dashboard & File Browser
# ---------------------------------------------------------------------------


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
# Phase 2 Tool — Lossless VIDEO_TS / DVD ISO Extractor & Chapter Splitter
# ---------------------------------------------------------------------------


def run_dvd_tool(
    work_dir: str | Path,
    source_path: str | Path = "auto_find_dvd",
    action: str = "inspect_only",
    *,
    titles: str | int | Sequence[int] = "all",
    min_duration_sec: int = 60,
    min_chapter_sec: float = 30.0,
    backend: str = "auto",
    container: str = "mkv",
    audio_track_index: int | None = None,
    output_subdir: str = "",
    auto_install_colab: bool = True,
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
) -> DvdToolboxResult:
    """High-level DVD / VIDEO_TS / ISO lossless MKV extractor, chapter splitter & remuxer."""
    allowed_actions = (
        "inspect_only",
        "extract_mkv",
        "extract_and_split_chapters",
        "split_chapters",
        "remux_fix_timestamps",
    )
    if action not in allowed_actions:
        raise ValueError(f"DVD tool action must be one of {allowed_actions}, got {action!r}")

    work_path = Path(work_dir).expanduser()
    work_path.mkdir(parents=True, exist_ok=True)
    out_dir = (work_path / output_subdir.strip()) if output_subdir and output_subdir.strip() else work_path
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 72)
    print(f"DVD / VIDEO_TS TOOLBOX (action={action})")
    print("=" * 72)

    if action in ("inspect_only", "extract_mkv", "extract_and_split_chapters"):
        raw_src = _resolve_dvd_path(work_path, source_path, allow_file_index=False)
        resolved_src, _ = normalize_dvd_source(raw_src)
        insp = inspect_dvd_source(
            resolved_src,
            min_duration_sec=0,
            backend=backend,
            auto_install_colab=auto_install_colab,
        )
        print(insp.report)
        if action == "inspect_only":
            return DvdToolboxResult(
                source_path=resolved_src,
                action=action,
                inspection=insp,
                summary=f"Inspected {len(insp.titles)} title(s) via {insp.backend_used}",
            )

        use_tmp = Path(local_tmp_dir) if Path(local_tmp_dir).parent.exists() else None
        extracted = extract_dvd_to_mkv(
            resolved_src,
            out_dir,
            titles=titles,
            min_duration_sec=int(min_duration_sec),
            backend=backend,
            auto_install_colab=auto_install_colab,
            local_tmp_dir=use_tmp,
        )
        outputs = list(extracted)
        if action == "extract_and_split_chapters":
            split_outputs: list[Path] = []
            for mkv in extracted:
                try:
                    parts = split_mkv_by_chapters(
                        mkv,
                        out_dir,
                        min_chapter_sec=float(min_chapter_sec),
                    )
                    split_outputs.extend(parts)
                except RuntimeError as exc:
                    print(f"[Info] Chapter split skipped for {mkv.name}: {exc}")
            if split_outputs:
                outputs = split_outputs

        print(f"\n[OK] Created {len(outputs)} lossless MKV file(s) in {out_dir}:")
        for p in outputs:
            print(f"  - {p.name} ({format_bytes(p.stat().st_size)})")
        print("Next Step: Run Source Inspector (720x480 / IVTC tool) on your extracted MKV!")
        return DvdToolboxResult(
            source_path=resolved_src,
            action=action,
            inspection=insp,
            output_files=tuple(outputs),
            summary=f"Created {len(outputs)} lossless MKV file(s)",
        )

    if action == "split_chapters":
        _check_ffmpeg_binaries()
        src_mkv = _resolve_dvd_path(work_path, source_path, allow_file_index=True)
        parts = split_mkv_by_chapters(src_mkv, out_dir, min_chapter_sec=float(min_chapter_sec))
        print(f"\n[OK] Split {src_mkv.name} into {len(parts)} chapter MKV file(s):")
        for p in parts:
            print(f"  - {p.name} ({format_bytes(p.stat().st_size)})")
        return DvdToolboxResult(
            source_path=src_mkv,
            action=action,
            output_files=tuple(parts),
            summary=f"Split into {len(parts)} chapter MKV(s)",
        )

    # remux_fix_timestamps
    _check_ffmpeg_binaries()
    src_file = _resolve_dvd_path(work_path, source_path, allow_file_index=True)
    ext = container.lower().lstrip(".")
    dst_file = out_dir / f"{src_file.stem}_remux.{ext}"
    norm_track: int | None = None
    if audio_track_index is not None and str(audio_track_index).strip() != "":
        t_idx = int(audio_track_index)
        if t_idx >= 0:
            norm_track = t_idx
    out_file = remux_and_fix_timestamps(
        src_file,
        dst_file,
        container=ext,
        audio_track_index=norm_track,
        fix_pts=True,
    )
    print(f"[OK] Lossless remux complete -> {out_file} ({format_bytes(out_file.stat().st_size)})")
    return DvdToolboxResult(
        source_path=src_file,
        action=action,
        output_files=(out_file,),
        summary=f"Remuxed to {out_file.name}",
    )


# ---------------------------------------------------------------------------
# Tool 1 — Source Video Inspector & 720x480 / Telecine / Interlace / Crop Fixer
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
    src_path = _resolve_tool_video(work_path, input_video)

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
# Phase 2 Tool — 90s/2000s Music Video Restoration, Cadence & Broadcast QC
# ---------------------------------------------------------------------------


def run_mv_cleanup_tool(
    work_dir: str | Path,
    input_video: str | Path,
    action: str = "apply_cleanup",
    *,
    preset: str = "dvd_mpeg2_cleanup",
    vhs_bottom_crop_px: int = 0,
    side_overscan_crop_px: int = 0,
    chroma_shift_x: float = 0.0,
    chroma_shift_y: float = 0.0,
    fix_rainbow: bool = False,
    deband: bool = False,
    deblock: str | bool = "none",
    denoise_strength: str = "none",
    delogo_rect: str = "",
    fix_broadcast_levels: str = "none",
    fix_color_601_to_709: bool = False,
    diagnostic_timestamp: str | int | float = "00:00:25",
    create_4way_clip: bool = True,
    grid_step: int = 64,
    min_black_sec: float = 0.5,
    lossless_trim: bool = False,
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
    display_inline: bool = True,
) -> MvToolboxResult:
    """Run 90s/2000s MV cleanup, cadence diagnostics, logo coordinate grid, broadcast QC, or slate trim."""
    allowed_actions = (
        "apply_cleanup",
        "cadence_diagnostic",
        "logo_grid",
        "broadcast_levels_qc",
        "detect_slate",
        "trim_slate",
    )
    if action not in allowed_actions:
        raise ValueError(f"MV cleanup tool action must be one of {allowed_actions}, got {action!r}")

    _check_ffmpeg_binaries()
    work_path = Path(work_dir).expanduser()
    src_path = _resolve_tool_video(work_path, input_video)
    diag_dir = work_path / "diagnostics"
    safe_stem = sanitize_filename_tag(src_path.stem)
    use_tmp = Path(local_tmp_dir) if Path(local_tmp_dir).parent.exists() else None

    print("=" * 72)
    print(f"90s/2000s MUSIC VIDEO RESTORATION TOOLBOX (action={action})")
    print("=" * 72)
    print(f"Source : {src_path.name}")

    if action == "apply_cleanup":
        dst_path = work_path / f"{src_path.stem}_cleaned.mp4"
        out_path, meta = apply_mv_cleanup(
            src_path,
            dst_path,
            preset=preset,
            vhs_bottom_crop_px=vhs_bottom_crop_px,
            side_overscan_crop_px=side_overscan_crop_px,
            chroma_shift_x=chroma_shift_x,
            chroma_shift_y=chroma_shift_y,
            fix_rainbow=fix_rainbow,
            deband=deband,
            deblock=deblock,
            denoise_strength=denoise_strength,
            delogo_rect=delogo_rect,
            fix_broadcast_levels=fix_broadcast_levels,
            fix_color_601_to_709=fix_color_601_to_709,
            local_tmp_dir=use_tmp,
        )
        print(f"[OK] Saved cleaned video -> {out_path}")
        print(f"Next Step: Set INPUT_VIDEO = '{out_path.name}' (or 'auto_latest_cleaned') in Stage 0.")
        return MvToolboxResult(
            input_path=src_path,
            action=action,
            output_path=out_path,
            artifacts=meta,
            summary=f"Cleaned video saved to {out_path.name}",
        )

    if action == "cadence_diagnostic":
        diag_dir.mkdir(parents=True, exist_ok=True)
        out_png = diag_dir / f"{safe_stem}_cadence_6frames.png"
        out_mp4 = (diag_dir / f"{safe_stem}_cadence_4way.mp4") if create_4way_clip else None
        res = create_cadence_diagnostic(
            src_path,
            out_png,
            timestamp=diagnostic_timestamp,
            out_4way_mp4=out_mp4,
        )
        print(f"[OK] 6-frame cadence sheet : {res['out_png']}")
        if res.get("out_4way_mp4"):
            print(f"[OK] 4-way comparison clip : {res['out_4way_mp4']}")
        if display_inline:
            _display_png_inline(Path(res["out_png"]))
        return MvToolboxResult(
            input_path=src_path,
            action=action,
            output_path=res.get("out_4way_mp4") or Path(res["out_png"]),
            artifacts=res,
            summary="Generated 6-frame cadence sheet" + (" + 4-way clip" if out_mp4 else ""),
        )

    if action == "logo_grid":
        diag_dir.mkdir(parents=True, exist_ok=True)
        out_png = diag_dir / f"{safe_stem}_logo_grid_{int(grid_step)}px.png"
        grid_png = generate_logo_grid_overlay(
            src_path,
            out_png,
            timestamp=diagnostic_timestamp,
            grid_step=int(grid_step),
        )
        print(f"[OK] Logo coordinate grid saved -> {grid_png}")
        print("Read the X:Y:W:H coordinates around the TV watermark and paste into DELOGO_RECT='x:y:w:h'.")
        if display_inline:
            _display_png_inline(grid_png)
        return MvToolboxResult(
            input_path=src_path,
            action=action,
            output_path=grid_png,
            artifacts={"grid_png": grid_png},
            summary=f"Saved coordinate grid to {grid_png.name}",
        )

    if action == "broadcast_levels_qc":
        diag_dir.mkdir(parents=True, exist_ok=True)
        scope_png = diag_dir / f"{safe_stem}_scopes.png"
        levels = analyze_broadcast_levels(
            src_path,
            start_time=diagnostic_timestamp,
            out_scope_png=scope_png,
        )
        print(levels.report)
        if display_inline:
            _display_png_inline(levels.scope_png)
        return MvToolboxResult(
            input_path=src_path,
            action=action,
            output_path=levels.scope_png,
            artifacts={"levels_report": levels},
            summary=f"Broadcast QC recommended fix: {levels.recommended_fix}",
        )

    if action == "detect_slate":
        slate = detect_black_slate(src_path, min_black_sec=float(min_black_sec))
        print(slate.report)
        return MvToolboxResult(
            input_path=src_path,
            action=action,
            artifacts={"slate_report": slate},
            summary=(
                f"Trim suggested: {slate.recommended_trim_start:.2f}s -> {slate.recommended_trim_end:.2f}s"
                if slate.has_trim_suggestion
                else "No leading/trailing dead black detected"
            ),
        )

    # trim_slate
    slate = detect_black_slate(src_path, min_black_sec=float(min_black_sec))
    print(slate.report)
    if not slate.has_trim_suggestion:
        print("[Skip] No leading or trailing black slate detected — file unchanged.")
        return MvToolboxResult(
            input_path=src_path,
            action=action,
            output_path=src_path,
            artifacts={"slate_report": slate},
            summary="No slate trim needed",
        )

    dst_ext = src_path.suffix if lossless_trim and src_path.suffix else ".mp4"
    dst_drive = work_path / f"{src_path.stem}_trimmed{dst_ext}"
    if use_tmp is not None:
        use_tmp.mkdir(parents=True, exist_ok=True)
        local_trim = use_tmp / dst_drive.name
        actual_local = trim_dead_slate(
            src_path,
            local_trim,
            start_sec=slate.recommended_trim_start,
            end_sec=slate.recommended_trim_end,
            lossless_copy=lossless_trim,
        )
        dst_drive = dst_drive.with_suffix(actual_local.suffix)
        atomic_copy_to_drive(actual_local, dst_drive)
        actual_local.unlink(missing_ok=True)
        out_path = dst_drive
    else:
        out_path = trim_dead_slate(
            src_path,
            dst_drive,
            start_sec=slate.recommended_trim_start,
            end_sec=slate.recommended_trim_end,
            lossless_copy=lossless_trim,
        )
    print(f"[OK] Trimmed dead slate -> {out_path}")
    return MvToolboxResult(
        input_path=src_path,
        action=action,
        output_path=out_path,
        artifacts={"slate_report": slate},
        summary=f"Trimmed slate to {out_path.name}",
    )


# ---------------------------------------------------------------------------
# Stage 0 — Pipeline Configuration & Pre-Flight Checks (Single & Batch Queue)
# ---------------------------------------------------------------------------


def _build_single_session(
    cfg: PipelineConfig,
    input_path: Path,
    hw: HardwareInfo,
    *,
    normalize_lufs: float | None = None,
    strict_preflight: bool = True,
    verbose: bool = True,
) -> PipelineSession:
    source_probe = ffprobe_video(input_path)
    profile = compute_resolution_profile(cfg.target_res, source_probe=source_probe)
    plan = resolve_gpu_plan(cfg, hw, resolution_profile=profile)

    run_id = cfg.compute_run_id(input_path, profile)
    chunks_dir = cfg.work_path / "chunks" / run_id
    chunks_dir.mkdir(parents=True, exist_ok=True)
    final_output_path = cfg.work_path / cfg.final_output_filename(run_id)

    if verbose:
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
        grain_str = f" | grain={cfg.film_grain}" if cfg.film_grain != "none" else ""
        ln_str = f" | loudnorm={float(normalize_lufs):.1f} LUFS" if normalize_lufs is not None else ""
        print(
            f"Stage 4 Export       : {cfg.export_format} | audio={cfg.audio_mode}"
            f"{grain_str}{ln_str} | Lanczos + Rec.709"
        )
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

        if not source_probe.is_square_pixels and not input_path.stem.lower().endswith("_prepped"):
            print(
                f"[HINT] Source has non-square pixels (SAR {source_probe.sar_num}:{source_probe.sar_den}, "
                f"{source_probe.width}x{source_probe.height}). Consider running the Source Inspector / 720x480 tool first!"
            )
        if source_probe.field_order in ("tt", "bb", "tb", "bt") and not cfg.use_deinterlace:
            print(
                f"[HINT] Source field_order is '{source_probe.field_order}' (interlaced/telecined). "
                "Run the Source Inspector / Cadence Diagnostic tool to check if IVTC or deinterlacing is needed."
            )

    if cfg.test_seconds > 0 and source_probe.duration > 0 and cfg.test_start_seconds >= source_probe.duration:
        raise ValueError(
            f"TEST_START_TIME ({cfg.test_start_time} = {cfg.test_start_seconds:.1f}s) is past "
            f"the end of {input_path.name} ({fmt_duration(source_probe.duration)})."
        )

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
        normalize_lufs=normalize_lufs,
    )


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
    film_grain: str = "none",
    normalize_lufs: float | str | None = None,
    test_start_time: str = "0",
    test_seconds: int = 0,
    chunk_seconds: int = 30,
    auto_disconnect: bool = False,
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
    hardware: HardwareInfo | None = None,
    strict_preflight: bool = True,
) -> PipelineSession:
    """Resolve preset, input video(s), auto aspect profile, and GPU plan into a fresh ``PipelineSession``.

    Supports single inputs (``"1"``, ``"video.mkv"``, ``"auto_latest_prepped"``,
    ``"auto_latest_cleaned"``) as well as multi-video batch specs (``"1,2"`` or
    ``"batch_all"``), automatically attaching ``batch_sessions`` when 2+ videos match.
    """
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
        film_grain=film_grain,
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

    raw_spec = str(cfg.input_video or "").strip()
    if raw_spec.lower() in ("auto_latest_output", "auto_latest_cleaned"):
        resolved_inputs = [_resolve_tool_video(cfg.work_path, raw_spec)]
    else:
        resolved_inputs = resolve_batch_inputs(cfg.work_path, raw_spec)

    hw = hardware if hardware is not None else detect_hardware()
    parsed_lufs = _parse_optional_lufs(normalize_lufs)

    if len(resolved_inputs) == 1:
        return _build_single_session(
            cfg,
            resolved_inputs[0],
            hw,
            normalize_lufs=parsed_lufs,
            strict_preflight=strict_preflight,
            verbose=True,
        )

    # Multi-video batch queue
    sessions: list[PipelineSession] = []
    for idx, vid_path in enumerate(resolved_inputs):
        sub_session = _build_single_session(
            cfg,
            vid_path,
            hw,
            normalize_lufs=parsed_lufs,
            strict_preflight=strict_preflight,
            verbose=(idx == 0),
        )
        sessions.append(sub_session)

    print("\n" + "=" * 72)
    print(f"BATCH QUEUE CONFIGURED: {len(sessions)} VIDEO(S) ({raw_spec})")
    print("=" * 72)
    for i, s in enumerate(sessions, start=1):
        print(
            f"  [{i}/{len(sessions)}] {s.input_path.name} -> "
            f"{s.resolution_profile.final_w}x{s.resolution_profile.final_h} ({s.resolution_profile.aspect_label}) "
            f"| {fmt_duration(s.source_probe.duration)} -> {s.final_output_path.name}"
        )
    if cfg.auto_disconnect:
        print("  [Note] AUTO_DISCONNECT will trigger ONLY after ALL queued videos complete.")
    print("=" * 72)

    primary = sessions[0]
    primary.batch_sessions = tuple(sessions)
    return primary


def configure_batch_pipeline(
    *,
    work_dir: str | Path = "/content/drive/MyDrive/upscale",
    input_video: str = "batch_all",
    **kwargs: Any,
) -> BatchPipelineSession:
    """Explicitly configure a multi-video ``BatchPipelineSession`` for ``batch_all`` or ``'1,2'``."""
    session = configure_pipeline(work_dir=work_dir, input_video=input_video, **kwargs)
    items = list(session.batch_sessions) if session.batch_sessions else [session]
    return BatchPipelineSession(
        work_dir=Path(work_dir).expanduser(),
        batch_spec=str(input_video),
        sessions=items,
    )


# ---------------------------------------------------------------------------
# Stage 1 — Install Selected Models & Smoke Test
# ---------------------------------------------------------------------------


def install_models(
    session: PipelineSession | BatchPipelineSession,
    *,
    flashvsr_dir: str | Path = DEFAULT_FLASHVSR_DIR,
    seedvr2_dir: str | Path = DEFAULT_SEEDVR2_DIR,
    gimm_dir: str | Path = DEFAULT_GIMMVFI_DIR,
    rife_dir: str | Path = DEFAULT_RIFE_DIR,
) -> PipelineSession | BatchPipelineSession:
    """Install ONLY the upscaler and interpolator selected in ``session`` (shared across batch items)."""
    if isinstance(session, BatchPipelineSession):
        if not session.sessions:
            raise ValueError("BatchPipelineSession contains no sessions.")
        primary = session.sessions[0]
        targets = session.sessions
    else:
        primary = session
        targets = list(session.batch_sessions) if session.batch_sessions else [session]

    cfg = primary.config
    plan = primary.gpu_plan
    hw = primary.hardware

    upscaler_rt = setup_upscaler(
        cfg,
        plan,
        flashvsr_dir=flashvsr_dir,
        seedvr2_dir=seedvr2_dir,
        initial_torch_version=hw.torch_version,
        initial_cuda_version=hw.cuda_version,
    )
    interp_rt = setup_interpolator(
        cfg,
        plan,
        gimm_dir=gimm_dir,
        rife_dir=rife_dir,
    )

    for s in targets:
        s.upscaler_runtime = upscaler_rt
        s.interp_runtime = interp_rt

    disk_target = "/content" if Path("/content").exists() else str(cfg.local_tmp_path)
    print_disk_status(path=disk_target)
    return session


# ---------------------------------------------------------------------------
# Stage 2 — Full Pipeline Runner (Single & Batch Queue)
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


def _run_single_pipeline(
    session: PipelineSession,
    *,
    allow_auto_install: bool = True,
    defer_disconnect: bool = False,
    on_chunk_saved: Callable[[Path, int, int, str], None] | None = None,
    on_output_saved: Callable[[Path, str], None] | None = None,
) -> PipelineResult:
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
            "No CUDA GPU available! Switch to an L4, A100, H100, or G4 runtime in Google Colab."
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
                "film_grain": cfg.film_grain,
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

            # Atomically persist chunk to checkpoint directory
            print(f"  [Drive Save] Copying verified chunk to {drive_chunk} ...")
            saved_info = save_verified_chunk_to_drive(
                local_ready,
                drive_chunk,
                f"Drive Chunk {idx + 1}/{num_chunks}",
                expected_w=expected_w,
                expected_h=expected_h,
            )
            completed_chunks.append(drive_chunk)
            if on_chunk_saved is not None:
                on_chunk_saved(drive_chunk, idx, num_chunks, session.run_id)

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

    verified_chunks = discover_completed_chunks(
        session.chunks_dir,
        expected_w=expected_w,
        expected_h=expected_h,
        fallback_count=len(completed_chunks),
    )

    print("\n" + "=" * 72)
    print(
        f"STAGE 4: FINAL ENCODE ({cfg.export_format} / {cfg.audio_mode}"
        + (f" / grain={cfg.film_grain}" if cfg.film_grain != "none" else "")
        + ")"
    )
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
        normalize_lufs=session.normalize_lufs,
    )
    if on_output_saved is not None:
        on_output_saved(final_path, session.run_id)

    total_elapsed = time.time() - t_total_start
    print("\n" + "=" * 72)
    print("PIPELINE COMPLETE — FINAL OUTPUT VERIFIED ON GOOGLE DRIVE")
    print("=" * 72)
    print(f"Saved Path   : {final_path}")
    print(f"File Size    : {format_bytes(final_probe.size_bytes)}")
    print(f"Resolution   : {final_probe.width}x{final_probe.height} ({profile.aspect_label})")
    print(f"Codec / Pix  : {final_probe.codec_name} / {final_probe.pix_fmt} ({cfg.export_format})")
    if cfg.film_grain != "none":
        print(f"Film Grain   : {cfg.film_grain} (luma-only 35mm)")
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

    if cfg.auto_disconnect and not defer_disconnect:
        _safe_auto_disconnect(final_path, final_probe.size_bytes)
    elif not defer_disconnect:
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


def run_batch_pipeline(
    batch: BatchPipelineSession | PipelineSession,
    *,
    allow_auto_install: bool = True,
    continue_on_error: bool = True,
    on_chunk_saved: Callable[[Path, int, int, str], None] | None = None,
    on_output_saved: Callable[[Path, str], None] | None = None,
) -> BatchPipelineResult:
    """Run a multi-video batch queue sequentially, reusing installed models & disconnecting only at the end."""
    if isinstance(batch, BatchPipelineSession):
        sessions = list(batch.sessions)
    else:
        sessions = list(batch.batch_sessions) if batch.batch_sessions else [batch]

    if not sessions:
        raise ValueError("Batch queue is empty.")

    t_batch = time.time()
    # Install models ONCE and share runtimes across all items in the queue
    primary = sessions[0]
    if primary.upscaler_runtime is None or primary.interp_runtime is None:
        if allow_auto_install:
            install_models(batch)
        else:
            raise RuntimeError("Models not installed; run install_models() before run_batch_pipeline().")
    else:
        for s in sessions[1:]:
            if s.upscaler_runtime is None:
                s.upscaler_runtime = primary.upscaler_runtime
            if s.interp_runtime is None:
                s.interp_runtime = primary.interp_runtime

    results: list[PipelineResult] = []
    failed: list[tuple[Path, str]] = []

    print("=" * 72)
    print(f"BATCH PIPELINE START: {len(sessions)} VIDEO(S) QUEUED")
    print("=" * 72)

    for idx, sub in enumerate(sessions, start=1):
        print("\n" + "#" * 72)
        print(f"[BATCH {idx}/{len(sessions)}] {sub.input_path.name}")
        print("#" * 72)
        try:
            cb_kwargs: dict[str, Any] = {}
            if on_chunk_saved is not None:
                cb_kwargs["on_chunk_saved"] = on_chunk_saved
            if on_output_saved is not None:
                cb_kwargs["on_output_saved"] = on_output_saved
            res = _run_single_pipeline(
                sub,
                allow_auto_install=False,
                defer_disconnect=True,
                **cb_kwargs,
            )
            results.append(res)
            # Propagate any updated runtime (e.g. SDPA fallback) cleanly to subsequent items
            for nxt in sessions[idx:]:
                nxt.upscaler_runtime = sub.upscaler_runtime
                nxt.interp_runtime = sub.interp_runtime
        except Exception as exc:
            print(f"[BATCH ERROR] {sub.input_path.name} failed: {exc}")
            failed.append((sub.input_path, str(exc)))
            free_gpu_memory()
            if not continue_on_error:
                raise

    elapsed = time.time() - t_batch
    print("\n" + "=" * 72)
    print(
        f"BATCH COMPLETE: {len(results)}/{len(sessions)} SUCCEEDED | "
        f"{len(failed)} FAILED | Total time: {fmt_duration(elapsed)}"
    )
    print("=" * 72)
    for r in results:
        print(f"  [OK] {r.final_output_path.name} ({format_bytes(r.final_probe.size_bytes)})")
    for p, err in failed:
        print(f"  [FAILED] {p.name}: {err}")

    if primary.config.auto_disconnect:
        if results:
            last_res = results[-1]
            _safe_auto_disconnect(last_res.final_output_path, last_res.final_probe.size_bytes)
        else:
            print("[AUTO_DISCONNECT ABORTED] No videos succeeded in batch queue.")
    else:
        print(
            "\n[Note] AUTO_DISCONNECT=False — remember to disconnect your GPU runtime "
            "when done to save Colab compute units."
        )

    return BatchPipelineResult(
        total_inputs=len(sessions),
        results=tuple(results),
        failed=tuple(failed),
        elapsed_seconds=elapsed,
    )


def run_pipeline(
    session: PipelineSession | BatchPipelineSession,
    *,
    allow_auto_install: bool = True,
    continue_on_error: bool = True,
    on_chunk_saved: Callable[[Path, int, int, str], None] | None = None,
    on_output_saved: Callable[[Path, str], None] | None = None,
) -> PipelineResult | BatchPipelineResult:
    """Execute the complete resume-safe pipeline for a single video or a configured batch queue."""
    cb_kwargs: dict[str, Any] = {}
    if on_chunk_saved is not None:
        cb_kwargs["on_chunk_saved"] = on_chunk_saved
    if on_output_saved is not None:
        cb_kwargs["on_output_saved"] = on_output_saved
    if isinstance(session, BatchPipelineSession) or session.is_batch:
        return run_batch_pipeline(
            session,
            allow_auto_install=allow_auto_install,
            continue_on_error=continue_on_error,
            **cb_kwargs,
        )
    return _run_single_pipeline(
        session,
        allow_auto_install=allow_auto_install,
        defer_disconnect=False,
        **cb_kwargs,
    )


# ---------------------------------------------------------------------------
# Tool 2 — Side-by-Side / Split-Wipe Comparison Generator
# ---------------------------------------------------------------------------


def _resolve_comparison_video(work_path: Path, spec: str | Path) -> Path:
    return _resolve_tool_video(work_path, spec)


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
    before_path = _resolve_tool_video(work_path, before_video)
    after_path = _resolve_tool_video(work_path, after_video)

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
            _display_png_inline(Path(result["out_png"]))
    return result


# ---------------------------------------------------------------------------
# Tool 3 — Audio Studio (AC-3->AAC, 2-Pass Loudnorm, Studio FLAC/WAV Auto-Sync)
# ---------------------------------------------------------------------------


def _resolve_external_audio(work_path: Path, spec: str | Path) -> Path:
    raw = str(spec or "").strip()
    candidate = Path(raw).expanduser()
    if candidate.is_file() and candidate.stat().st_size > 0:
        return candidate
    in_work = work_path / raw
    if in_work.is_file() and in_work.stat().st_size > 0:
        return in_work
    return resolve_input_video(work_path, raw)


def run_studio_audio_sync(
    work_dir: str | Path,
    input_video: str | Path,
    external_audio: str | Path,
    *,
    auto_sync: bool = True,
    manual_delay_ms: float | None = None,
    fix_pal_speedup: bool = False,
    normalize_lufs: float | str | None = None,
    audio_mode: str = "aac_320k",
    pitch_preserving: bool = True,
    output_name: str = "",
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
) -> tuple[Path, VideoProbe, AudioSyncReport | None]:
    """Auto-sync & mux an external studio FLAC/WAV onto video with ``-c:v copy`` + optional loudnorm."""
    _check_ffmpeg_binaries()
    parsed_lufs = _parse_optional_lufs(normalize_lufs)
    work_path = Path(work_dir).expanduser()
    video_path = _resolve_tool_video(work_path, input_video)
    ext_audio_path = _resolve_external_audio(work_path, external_audio)

    if audio_mode == "copy_original":
        audio_codec, bitrate = "copy", "320k"
    elif audio_mode == "aac_256k":
        audio_codec, bitrate = "aac", "256k"
    else:
        audio_codec, bitrate = "aac", "320k"

    if output_name and output_name.strip():
        target_drive = work_path / output_name.strip()
    else:
        suffix = video_path.suffix if video_path.suffix else ".mp4"
        target_drive = work_path / f"{video_path.stem}_studio_synced{suffix}"

    use_tmp = Path(local_tmp_dir) if Path(local_tmp_dir).parent.exists() else None
    print("=" * 72)
    print("TOOL 3: STUDIO AUDIO AUTO-SYNC & MASTERING (-c:v copy)")
    print("=" * 72)
    print(f"Video Source   : {video_path.name}")
    print(f"Studio Audio   : {ext_audio_path.name}")
    print(
        f"Mode           : auto_sync={auto_sync} | fix_pal={fix_pal_speedup} | "
        f"loudnorm={parsed_lufs if parsed_lufs is not None else 'OFF'} | audio={audio_mode}"
    )

    if use_tmp is not None:
        use_tmp.mkdir(parents=True, exist_ok=True)
        staging_out = use_tmp / target_drive.name
        actual_local, sync_report = sync_and_mux_studio_audio(
            video_path,
            ext_audio_path,
            staging_out,
            auto_offset=auto_sync,
            manual_delay_ms=manual_delay_ms,
            fix_pal_speedup=fix_pal_speedup,
            normalize_lufs=parsed_lufs,
            audio_codec=audio_codec,
            bitrate=bitrate,
            pitch_preserving=pitch_preserving,
        )
        target_drive = target_drive.with_suffix(actual_local.suffix)
        atomic_copy_to_drive(actual_local, target_drive)
        actual_local.unlink(missing_ok=True)
        saved_path = target_drive
    else:
        saved_path, sync_report = sync_and_mux_studio_audio(
            video_path,
            ext_audio_path,
            target_drive,
            auto_offset=auto_sync,
            manual_delay_ms=manual_delay_ms,
            fix_pal_speedup=fix_pal_speedup,
            normalize_lufs=parsed_lufs,
            audio_codec=audio_codec,
            bitrate=bitrate,
            pitch_preserving=pitch_preserving,
        )

    out_probe = probe_valid_video(saved_path, "Studio Audio Sync Output")
    assert out_probe is not None
    if sync_report is not None:
        print(f"[Auto-Sync] {sync_report.summary}")
    print(f"[OK] Saved: {saved_path}")
    print(
        f"     Video: {out_probe.codec_name} {out_probe.width}x{out_probe.height} (untouched) | "
        f"Audio: {out_probe.audio_codec or 'none'} | Size: {format_bytes(out_probe.size_bytes)}"
    )
    return saved_path, out_probe, sync_report


def run_audio_tool(
    work_dir: str | Path,
    input_video: str | Path,
    *,
    audio_mode: str = "aac_256k",
    external_audio: str | Path = "",
    audio_delay_ms: float = 0.0,
    output_name: str = "",
    auto_sync: bool = False,
    fix_pal_speedup: bool = False,
    normalize_lufs: float | str | None = None,
    pitch_preserving: bool = True,
    local_tmp_dir: str | Path = "/content/combo_b_tmp",
) -> tuple[Path, VideoProbe]:
    """Convert audio (AC-3->AAC), run 2-pass loudnorm, or auto-sync/swap external studio audio (-c:v copy)."""
    _check_ffmpeg_binaries()
    parsed_lufs = _parse_optional_lufs(normalize_lufs)
    work_path = Path(work_dir).expanduser()
    has_ext = bool(external_audio and str(external_audio).strip())

    # Route studio auto-sync / PAL speed correction / external+loudnorm through mv_tools studio engine
    if has_ext and (auto_sync or fix_pal_speedup or parsed_lufs is not None):
        manual_override = None if (auto_sync and abs(float(audio_delay_ms)) < 0.01) else float(audio_delay_ms)
        saved_path, out_probe, _ = run_studio_audio_sync(
            work_path,
            input_video,
            external_audio,
            auto_sync=auto_sync,
            manual_delay_ms=manual_override,
            fix_pal_speedup=fix_pal_speedup,
            normalize_lufs=parsed_lufs,
            audio_mode=audio_mode,
            pitch_preserving=pitch_preserving,
            output_name=output_name,
            local_tmp_dir=local_tmp_dir,
        )
        return saved_path, out_probe

    video_path = _resolve_tool_video(work_path, input_video)
    ext_audio_path: Path | None = _resolve_external_audio(work_path, external_audio) if has_ext else None
    out_path: Path | None = (work_path / output_name.strip()) if (output_name and output_name.strip()) else None
    use_tmp = Path(local_tmp_dir) if Path(local_tmp_dir).parent.exists() else None

    print("=" * 72)
    print(
        f"TOOL 3: AUDIO CONVERTER / MASTERING (mode={audio_mode}, video=-c:v copy"
        + (f", loudnorm={parsed_lufs:.1f} LUFS" if parsed_lufs is not None else "")
        + ")"
    )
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
        normalize_lufs=parsed_lufs,
        local_tmp_dir=use_tmp,
    )
    print(f"[OK] Saved: {saved_path}")
    print(
        f"     Video: {out_probe.codec_name} {out_probe.width}x{out_probe.height} (untouched) | "
        f"Audio: {out_probe.audio_codec or 'none'} | Size: {format_bytes(out_probe.size_bytes)}"
    )
    return saved_path, out_probe


# ---------------------------------------------------------------------------
# Tool 4 — Google Drive Checkpoint & Cache Manager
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
    "DvdToolboxResult",
    "SourceToolboxResult",
    "MvToolboxResult",
    "PipelineSession",
    "PipelineResult",
    "BatchPipelineSession",
    "BatchPipelineResult",
    "init_workspace",
    "run_dvd_tool",
    "run_source_toolbox",
    "run_mv_cleanup_tool",
    "configure_pipeline",
    "configure_batch_pipeline",
    "install_models",
    "run_pipeline",
    "run_batch_pipeline",
    "run_comparison_tool",
    "run_studio_audio_sync",
    "run_audio_tool",
    "list_or_clean_checkpoints",
]

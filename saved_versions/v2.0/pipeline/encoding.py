"""Chunk segmentation, resume-safe Drive checkpointing, Stage 4 finalizer, and audio tools.

Supports selectable export formats (``h265_10bit``, ``h264_compat``, ``prores_422_hq``),
selectable audio modes (``copy_original`` with automatic ``.mkv`` fallback, ``aac_256k``,
``aac_320k``), Rec.709 color tagging for HD/4K outputs, and standalone lossless video-copy
audio conversion / external audio swapping.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Sequence

from pipeline.config import (
    AUDIO_MODE_OPTIONS,
    EXPORT_FORMAT_OPTIONS,
    PipelineConfig,
    ResolutionProfile,
)
from pipeline.media_tools import (
    VideoProbe,
    atomic_copy_to_drive,
    ffprobe_video,
    fmt_duration,
    probe_valid_video,
    run_cmd,
)

# ---------------------------------------------------------------------------
# Deterministic Chunk Segmentation & Checkpointing
# ---------------------------------------------------------------------------


def compute_segment_times(duration: float, chunk_seconds: int) -> list[int]:
    """Build deterministic split timestamps, folding any tiny trailing tail into the last chunk.

    Preserves exact short-tail merging behavior:
    - Returns ``[]`` if ``chunk_seconds <= 0`` or ``duration <= chunk_seconds + 5.0``.
    - Uses ``min_tail = min(5.0, chunk_seconds * 0.25)`` so frame interpolation always has
      sufficient frames in the final segment.
    """
    if chunk_seconds <= 0 or duration <= chunk_seconds + 5.0:
        return []
    min_tail = min(5.0, chunk_seconds * 0.25)
    times: list[int] = []
    t = chunk_seconds
    while t < duration - min_tail:
        times.append(t)
        t += chunk_seconds
    return times


def check_fast_resume_chunks(
    chunks_dir: str | Path,
    run_id: str,
    expected_total_chunks: int,
    *,
    expected_w: int | None = None,
    expected_h: int | None = None,
) -> list[Path] | None:
    """Return verified Drive chunks if a matching manifest shows all chunks already complete."""
    cdir = Path(chunks_dir)
    manifest_path = cdir / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        prev_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if prev_manifest.get("run_id") != run_id or prev_manifest.get("num_chunks") != expected_total_chunks:
        return None

    verified: list[Path] = []
    for idx in range(expected_total_chunks):
        drive_chunk = cdir / f"chunk_{idx:04d}.mp4"
        info = probe_valid_video(
            drive_chunk,
            f"Fast-Resume chunk_{idx:04d}",
            expected_w=expected_w,
            expected_h=expected_h,
            raise_on_error=False,
        )
        if info is None:
            return None
        verified.append(drive_chunk)
    return verified


def write_chunk_manifest(chunks_dir: str | Path, manifest_data: dict[str, Any]) -> Path:
    """Atomically write ``manifest.json`` inside ``chunks_dir``."""
    cdir = Path(chunks_dir)
    cdir.mkdir(parents=True, exist_ok=True)
    manifest_path = cdir / "manifest.json"
    part_path = cdir / "manifest.json.part"
    part_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
    os.replace(part_path, manifest_path)
    return manifest_path


def prepare_source_chunks(
    stage1_video: str | Path,
    stage1_info: VideoProbe,
    src_chunks_dir: str | Path,
    chunk_seconds: int,
) -> tuple[list[Path], list[int], bool]:
    """Split ``stage1_video`` into frame-accurate keyframe-aligned video-only segments.

    When ``chunk_seconds == 0`` or the clip is too short to split, returns a single
    video-only working clip (stripping audio so exotic codecs never break Stage 2/3;
    Stage 4 always remuxes audio directly from the original source file).
    """
    src_path = Path(stage1_video)
    out_dir = Path(src_chunks_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    split_times = compute_segment_times(stage1_info.duration, chunk_seconds)
    is_chunked = len(split_times) > 0

    if is_chunked:
        times_csv = ",".join(str(t) for t in split_times)
        print(
            f"[Chunking] Splitting {fmt_duration(stage1_info.duration)} video "
            f"at timestamps: {times_csv}s"
        )
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(src_path),
                "-c:v",
                "libx264",
                "-crf",
                "14",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                "-an",
                "-force_key_frames",
                times_csv,
                "-f",
                "segment",
                "-segment_times",
                times_csv,
                "-reset_timestamps",
                "1",
                str(out_dir / "src_%04d.mp4"),
            ],
            label="Split video into resume-safe segments",
        )
        chunks = sorted(out_dir.glob("src_*.mp4"))
        if not chunks:
            raise RuntimeError("FFmpeg segmentation produced 0 chunks!")
        return chunks, split_times, True

    print("[Chunking] Processing as a single clip (CHUNK_SECONDS=0 or clip shorter than chunk size).")
    if stage1_info.has_audio:
        video_only_src = out_dir / "src_0000.mp4"
        try:
            run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(src_path),
                    "-c:v",
                    "copy",
                    "-an",
                    str(video_only_src),
                ],
                label="Prepare video-only working copy",
            )
        except RuntimeError:
            video_only_src.unlink(missing_ok=True)
            run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(src_path),
                    "-c:v",
                    "libx264",
                    "-crf",
                    "14",
                    "-preset",
                    "fast",
                    "-pix_fmt",
                    "yuv420p",
                    "-an",
                    str(video_only_src),
                ],
                label="Prepare video-only working copy (transcode fallback)",
            )
        probe_valid_video(video_only_src, "Video-Only Working Source")
        return [video_only_src], split_times, False

    return [src_path], split_times, False


def save_verified_chunk_to_drive(
    local_chunk: str | Path,
    drive_chunk: str | Path,
    stage_label: str,
    *,
    expected_w: int | None = None,
    expected_h: int | None = None,
) -> VideoProbe:
    """Atomically persist a completed local chunk to Google Drive and verify it."""
    atomic_copy_to_drive(local_chunk, drive_chunk)
    saved = probe_valid_video(
        drive_chunk,
        stage_label,
        expected_w=expected_w,
        expected_h=expected_h,
        raise_on_error=True,
    )
    assert saved is not None
    return saved


def discover_completed_chunks(
    chunks_dir: str | Path,
    *,
    expected_w: int | None = None,
    expected_h: int | None = None,
    fallback_count: int | None = None,
) -> list[Path]:
    """Discover and strictly validate all expected completed chunks in ``chunks_dir``."""
    cdir = Path(chunks_dir)
    manifest_path = cdir / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_chunks = int(manifest["num_chunks"])
    elif fallback_count is not None:
        expected_chunks = int(fallback_count)
    else:
        existing = sorted(cdir.glob("chunk_*.mp4"))
        expected_chunks = len(existing)

    chunk_files = [cdir / f"chunk_{i:04d}.mp4" for i in range(expected_chunks)]
    if not chunk_files:
        raise RuntimeError(f"No completed chunks found in {cdir}")

    for idx, cf in enumerate(chunk_files):
        probe_valid_video(
            cf,
            f"Stage 4 Pre-Check chunk_{idx:04d}",
            expected_w=expected_w,
            expected_h=expected_h,
        )
    return chunk_files


# ---------------------------------------------------------------------------
# Stage 4 Finalizer (Concat -> Lanczos Scale -> Color Tag -> Encode -> Remux)
# ---------------------------------------------------------------------------


def build_concat_list(chunk_files: Sequence[str | Path], list_path: str | Path) -> Path:
    """Generate an FFmpeg concat demuxer input list file with properly escaped paths."""
    dst = Path(list_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for cf in chunk_files:
        escaped = str(Path(cf)).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dst


def build_final_encode_cmd(
    video_input_args: Sequence[str],
    audio_source_path: str | Path,
    out_path: str | Path,
    final_w: int,
    final_h: int,
    *,
    export_format: str = "h265_10bit",
    audio_mode: str = "copy_original",
    is_mkv: bool = False,
    tag_rec709: bool = True,
    audio_start_seconds: float = 0.0,
    use_shortest: bool = False,
) -> list[str]:
    """Construct the Stage 4 FFmpeg command for concat, Lanczos scale, encode, and audio mux."""
    if export_format not in EXPORT_FORMAT_OPTIONS:
        raise ValueError(
            f"EXPORT_FORMAT must be one of {EXPORT_FORMAT_OPTIONS}, got {export_format!r}"
        )
    if audio_mode not in AUDIO_MODE_OPTIONS:
        raise ValueError(
            f"AUDIO_MODE must be one of {AUDIO_MODE_OPTIONS}, got {audio_mode!r}"
        )

    cmd: list[str] = ["ffmpeg", "-y", *video_input_args]

    # Align preview-mode audio when TEST_START_TIME > 0
    if audio_start_seconds > 0:
        cmd.extend(["-ss", f"{audio_start_seconds:.3f}"])
    cmd.extend(["-i", str(audio_source_path)])

    # Lanczos scale to exact target dimensions
    cmd.extend(["-vf", f"scale={final_w}:{final_h}:flags=lanczos"])

    # Export codec profile
    if export_format == "h265_10bit":
        cmd.extend(
            [
                "-c:v",
                "libx265",
                "-crf",
                "16",
                "-preset",
                "medium",
                "-pix_fmt",
                "yuv420p10le",
            ]
        )
        if not is_mkv:
            cmd.extend(["-tag:v", "hvc1"])
    elif export_format == "h264_compat":
        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-preset",
                "medium",
                "-pix_fmt",
                "yuv420p",
            ]
        )
    elif export_format == "prores_422_hq":
        cmd.extend(
            [
                "-c:v",
                "prores_ks",
                "-profile:v",
                "3",
                "-pix_fmt",
                "yuv422p10le",
            ]
        )

    # Tag Rec.709 colorimetry for HD / 4K masters
    if tag_rec709:
        cmd.extend(
            [
                "-colorspace",
                "bt709",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
            ]
        )

    # Stream mapping & audio mode
    cmd.extend(["-map", "0:v:0", "-map", "1:a?"])
    if audio_mode == "copy_original":
        cmd.extend(["-c:a", "copy"])
    elif audio_mode == "aac_256k":
        cmd.extend(["-c:a", "aac", "-b:a", "256k"])
    elif audio_mode == "aac_320k":
        cmd.extend(["-c:a", "aac", "-b:a", "320k"])

    if use_shortest:
        cmd.append("-shortest")

    if not is_mkv:
        cmd.extend(["-movflags", "+faststart"])

    cmd.append(str(out_path))
    return cmd


def _verify_export_codec(probe: VideoProbe, export_format: str) -> None:
    if export_format == "h265_10bit":
        if probe.codec_name != "hevc":
            raise RuntimeError(f"Expected HEVC/H.265 output codec, got {probe.codec_name!r}")
        if probe.pix_fmt != "yuv420p10le":
            raise RuntimeError(f"Expected 10-bit yuv420p10le output, got {probe.pix_fmt!r}")
    elif export_format == "h264_compat":
        if probe.codec_name != "h264":
            raise RuntimeError(f"Expected H.264 output codec, got {probe.codec_name!r}")
    elif export_format == "prores_422_hq":
        if probe.codec_name != "prores":
            raise RuntimeError(f"Expected ProRes output codec, got {probe.codec_name!r}")


def finalize_video_export(
    chunk_files: Sequence[str | Path],
    audio_source_path: str | Path,
    source_probe: VideoProbe,
    target_drive_output: str | Path,
    cfg: PipelineConfig,
    profile: ResolutionProfile,
    *,
    local_tmp_dir: str | Path | None = None,
) -> tuple[Path, VideoProbe]:
    """Concat chunks, scale to exact ``(final_w, final_h)``, encode, remux audio, and save to Drive."""
    if not chunk_files:
        raise ValueError("chunk_files must contain at least one completed chunk")

    tmp_dir = Path(local_tmp_dir) if local_tmp_dir is not None else cfg.local_tmp_path
    tmp_dir.mkdir(parents=True, exist_ok=True)

    concat_list_path = tmp_dir / "concat_list.txt"
    if len(chunk_files) > 1:
        build_concat_list(chunk_files, concat_list_path)
        video_input_args = ["-f", "concat", "-safe", "0", "-i", str(concat_list_path)]
        print(f"[Concat] Generated concat list for {len(chunk_files)} chunks.")
    else:
        video_input_args = ["-i", str(chunk_files[0])]

    drive_target = Path(target_drive_output)
    # Enforce .mov container for ProRes 422 HQ
    if cfg.export_format == "prores_422_hq" and drive_target.suffix.lower() != ".mov":
        drive_target = drive_target.with_suffix(".mov")

    local_final = tmp_dir / drive_target.name
    is_hd_or_4k = max(profile.final_w, profile.final_h) >= 1280 or profile.final_h >= 720
    audio_start_s = cfg.test_start_seconds if cfg.test_seconds > 0 else 0.0
    use_shortest = cfg.test_seconds > 0

    try:
        cmd = build_final_encode_cmd(
            video_input_args,
            audio_source_path,
            local_final,
            profile.final_w,
            profile.final_h,
            export_format=cfg.export_format,
            audio_mode=cfg.audio_mode,
            is_mkv=False,
            tag_rec709=is_hd_or_4k,
            audio_start_seconds=audio_start_s,
            use_shortest=use_shortest,
        )
        try:
            run_cmd(cmd, label=f"Stage 4 Final Encode ({cfg.export_format} / {cfg.audio_mode})")
        except RuntimeError as exc:
            if cfg.audio_mode == "copy_original" and source_probe.has_audio:
                print(
                    f"\n[WARNING] {drive_target.suffix} muxing with untouched audio "
                    f"(-c:a copy, codec={source_probe.audio_codec}) failed:\n{exc}\n"
                    "[FALLBACK] Retrying with .mkv container to preserve untouched original audio..."
                )
                local_final.unlink(missing_ok=True)
                local_final = local_final.with_suffix(".mkv")
                drive_target = drive_target.with_suffix(".mkv")
                mkv_cmd = build_final_encode_cmd(
                    video_input_args,
                    audio_source_path,
                    local_final,
                    profile.final_w,
                    profile.final_h,
                    export_format=cfg.export_format,
                    audio_mode=cfg.audio_mode,
                    is_mkv=True,
                    tag_rec709=is_hd_or_4k,
                    audio_start_seconds=audio_start_s,
                    use_shortest=use_shortest,
                )
                run_cmd(
                    mkv_cmd,
                    label=f"Stage 4 Final Encode ({cfg.export_format}, MKV audio-copy fallback)",
                )
            else:
                raise

        local_info = probe_valid_video(
            local_final,
            "Stage 4 Final Local Video",
            expected_w=profile.final_w,
            expected_h=profile.final_h,
        )
        assert local_info is not None
        _verify_export_codec(local_info, cfg.export_format)

        print(f"\n[Drive Save] Saving verified final video to Google Drive: {drive_target} ...")
        atomic_copy_to_drive(local_final, drive_target)
        drive_info = probe_valid_video(
            drive_target,
            "Stage 4 Final Google Drive Output",
            expected_w=profile.final_w,
            expected_h=profile.final_h,
        )
        assert drive_info is not None
        if drive_info.size_bytes != local_info.size_bytes:
            raise RuntimeError(
                f"Final Google Drive file size mismatch: "
                f"local={local_info.size_bytes} vs drive={drive_info.size_bytes}"
            )
        return drive_target, drive_info
    finally:
        local_final.unlink(missing_ok=True)
        concat_list_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Standalone Audio Converter & External Audio Swapper (-c:v copy)
# ---------------------------------------------------------------------------


def build_audio_tool_cmd(
    video_path: str | Path,
    out_path: str | Path,
    *,
    audio_mode: str = "aac_256k",
    external_audio_path: str | Path | None = None,
    audio_delay_ms: float = 0.0,
    is_mkv: bool = False,
) -> list[str]:
    """Build FFmpeg command that copies video untouched (``-c:v copy``) and converts/swaps audio."""
    if audio_mode not in AUDIO_MODE_OPTIONS:
        raise ValueError(
            f"audio_mode must be one of {AUDIO_MODE_OPTIONS}, got {audio_mode!r}"
        )

    delay_sec = float(audio_delay_ms) / 1000.0
    use_second_input = external_audio_path is not None or abs(delay_sec) >= 1e-4

    cmd: list[str] = ["ffmpeg", "-y", "-i", str(video_path)]
    if use_second_input:
        audio_src = external_audio_path if external_audio_path is not None else video_path
        if abs(delay_sec) >= 1e-4:
            cmd.extend(["-itsoffset", f"{delay_sec:.4f}"])
        cmd.extend(["-i", str(audio_src)])
        cmd.extend(["-map", "0:v:0", "-map", "1:a:0?"])
    else:
        cmd.extend(["-map", "0:v:0", "-map", "0:a?"])

    cmd.extend(["-c:v", "copy"])

    if audio_mode == "copy_original":
        cmd.extend(["-c:a", "copy"])
    elif audio_mode == "aac_256k":
        cmd.extend(["-c:a", "aac", "-b:a", "256k"])
    elif audio_mode == "aac_320k":
        cmd.extend(["-c:a", "aac", "-b:a", "320k"])

    if external_audio_path is not None:
        cmd.append("-shortest")

    if not is_mkv and Path(out_path).suffix.lower() in (".mp4", ".mov", ".m4v"):
        cmd.extend(["-movflags", "+faststart"])

    cmd.append(str(out_path))
    return cmd


def convert_or_swap_audio(
    video_path: str | Path,
    output_path: str | Path | None = None,
    *,
    audio_mode: str = "aac_256k",
    external_audio_path: str | Path | None = None,
    audio_delay_ms: float = 0.0,
    local_tmp_dir: str | Path | None = None,
) -> tuple[Path, VideoProbe]:
    """Convert audio (e.g. AC-3 -> AAC) or swap in an external track while copying video untouched."""
    if audio_mode not in AUDIO_MODE_OPTIONS:
        raise ValueError(
            f"audio_mode must be one of {AUDIO_MODE_OPTIONS}, got {audio_mode!r}"
        )

    v_path = Path(video_path)
    video_info = ffprobe_video(v_path)

    ext_audio: Path | None = None
    if external_audio_path is not None and str(external_audio_path).strip():
        ext_audio = Path(external_audio_path)
        if not ext_audio.is_file() or ext_audio.stat().st_size == 0:
            raise FileNotFoundError(f"External audio file not found or empty: {ext_audio}")

    if output_path is not None:
        target = Path(output_path)
    else:
        suffix = v_path.suffix if v_path.suffix else ".mp4"
        tag = "swapped_" + audio_mode if ext_audio is not None else audio_mode
        target = v_path.with_name(f"{v_path.stem}_{tag}{suffix}")

    if target.resolve() == v_path.resolve():
        target = v_path.with_name(f"{v_path.stem}_{audio_mode}{v_path.suffix or '.mp4'}")

    target.parent.mkdir(parents=True, exist_ok=True)
    use_local = local_tmp_dir is not None
    staging_dir = Path(local_tmp_dir) if use_local else target.parent
    staging_dir.mkdir(parents=True, exist_ok=True)

    is_mkv_target = target.suffix.lower() == ".mkv"
    staging_out = (
        staging_dir / target.name
        if use_local
        else target.with_name(target.stem + ".tmp_audio" + target.suffix)
    )

    try:
        cmd = build_audio_tool_cmd(
            v_path,
            staging_out,
            audio_mode=audio_mode,
            external_audio_path=ext_audio,
            audio_delay_ms=audio_delay_ms,
            is_mkv=is_mkv_target,
        )
        try:
            run_cmd(cmd, label=f"Audio Tool ({audio_mode}, video stream copy)")
        except RuntimeError as exc:
            if audio_mode == "copy_original" and not is_mkv_target:
                print(
                    f"[WARNING] Container {target.suffix} rejected -c:a copy ({exc}). "
                    "Falling back to .mkv container..."
                )
                staging_out.unlink(missing_ok=True)
                target = target.with_suffix(".mkv")
                staging_out = (
                    staging_dir / target.name
                    if use_local
                    else target.with_name(target.stem + ".tmp_audio.mkv")
                )
                mkv_cmd = build_audio_tool_cmd(
                    v_path,
                    staging_out,
                    audio_mode=audio_mode,
                    external_audio_path=ext_audio,
                    audio_delay_ms=audio_delay_ms,
                    is_mkv=True,
                )
                run_cmd(mkv_cmd, label="Audio Tool (MKV audio-copy fallback)")
            else:
                raise

        out_info = probe_valid_video(
            staging_out,
            "Audio Tool Output",
            expected_w=video_info.width,
            expected_h=video_info.height,
        )
        assert out_info is not None

        if use_local:
            atomic_copy_to_drive(staging_out, target)
            staging_out.unlink(missing_ok=True)
            out_info = probe_valid_video(
                target,
                "Audio Tool Drive Output",
                expected_w=video_info.width,
                expected_h=video_info.height,
            )
            assert out_info is not None
        else:
            os.replace(staging_out, target)

        return target, out_info
    finally:
        if staging_out.exists() and staging_out != target:
            staging_out.unlink(missing_ok=True)


__all__ = [
    "compute_segment_times",
    "check_fast_resume_chunks",
    "write_chunk_manifest",
    "prepare_source_chunks",
    "save_verified_chunk_to_drive",
    "discover_completed_chunks",
    "build_concat_list",
    "build_final_encode_cmd",
    "finalize_video_export",
    "build_audio_tool_cmd",
    "convert_or_swap_audio",
]

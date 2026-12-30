"""90s/2000s music video restoration, broadcast QC, cadence diagnostics, and audio mastering.

Every FFmpeg filter and parameter in this module is verified compatible across Ubuntu
FFmpeg 4.4.2 through 7.x. Heavy optional libraries (``numpy``, ``PIL``) are imported
lazily so the entire module imports cleanly on pure-stdlib Windows/Linux environments.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pipeline.config import FILM_GRAIN_OPTIONS
from pipeline.media_tools import (
    VideoProbe,
    atomic_copy_to_drive,
    ffprobe_video,
    fmt_duration,
    parse_timestamp_seconds,
    probe_valid_video,
    run_cmd,
)

# Exact PAL 25 fps <-> NTSC film 23.976 fps (24000/1001) speed ratios
PAL_SPEEDUP_RATIO: float = 25.0 / (24000.0 / 1001.0)      # ~1.042708333 (+4.2708%)
PAL_SLOWDOWN_RATIO: float = (24000.0 / 1001.0) / 25.0     # ~0.959040959 (-4.0959%)

BROADCAST_LEVEL_MODES: tuple[str, ...] = (
    "none",
    "ntsc_pedestal_7_5_ire",
    "full_to_tv",
    "tv_to_full",
)

DENOISE_STRENGTH_OPTIONS: tuple[str, ...] = ("none", "light", "medium")
DEBLOCK_OPTIONS: tuple[str, ...] = ("none", "weak", "strong")

MV_CLEANUP_PRESET_OPTIONS: tuple[str, ...] = (
    "custom",
    "dvd_mpeg2_cleanup",
    "vhs_analog_tape",
    "digibeta_broadcast",
    "tv_rip_delogo",
    "low_bitrate_web_vcd",
)

_FILM_GRAIN_C0S_MAP: dict[str, int | None] = {
    "none": None,
    "subtle_35mm": 4,
    "medium_35mm": 7,
    "heavy_35mm": 11,
}

_DELOGO_RE = re.compile(r"^\s*(\d+)\s*:\s*(\d+)\s*:\s*(\d+)\s*:\s*(\d+)\s*$")
_BLACKDETECT_RE = re.compile(
    r"black_start:\s*([0-9.]+)\s+black_end:\s*([0-9.]+)\s+black_duration:\s*([0-9.]+)"
)
_SIGNALSTAT_RE = re.compile(
    r"lavfi\.signalstats\.(YMIN|YMAX|YLOW|YHIGH|YAVG|SATMAX|TOUT|VREP|BRNG)=([+-]?[0-9.]+)"
)


def _round_even(val: float, minimum: int = 2) -> int:
    return max(minimum, int(round(val / 2.0)) * 2)


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )


# ---------------------------------------------------------------------------
# 1. Post-Upscale 35mm Film Grain Finishing (Luma-Only Monochrome Grain)
# ---------------------------------------------------------------------------


def build_film_grain_filter(strength: str = "none") -> str | None:
    """Return verified luma-only 35mm film grain FFmpeg filter (apply AFTER Lanczos scale).

    Uses ``noise=c0s=<N>:c0f=t+u`` (luma channel only) rather than ``alls`` so authentic
    monochrome film texture is restored without injecting digital RGB/chroma speckle.
    """
    if strength not in FILM_GRAIN_OPTIONS:
        raise ValueError(
            f"film_grain must be one of {FILM_GRAIN_OPTIONS}, got {strength!r}"
        )
    c0s = _FILM_GRAIN_C0S_MAP[strength]
    if c0s is None:
        return None
    return f"noise=c0s={c0s}:c0f=t+u"


# ---------------------------------------------------------------------------
# 2. Cadence & Field-Order Visual Diagnostic (6-Frame Sheet + 4-Way Video)
# ---------------------------------------------------------------------------


def build_cadence_4way_filter_complex(
    pane_w: int,
    pane_h: int,
    out_fps: float,
    *,
    use_labels: bool = True,
) -> str:
    """Build 2x2 quad-split FFmpeg filtergraph comparing Raw, IVTC, bwdif TFF, and bwdif BFF."""
    pw = _round_even(pane_w)
    ph = _round_even(pane_h)
    fps_s = f"{max(1.0, out_fps):.4f}"

    def _lbl(text: str) -> str:
        if not use_labels:
            return ""
        esc = _escape_drawtext(text)
        return (
            f",drawtext=text='{esc}':x=12:y=12:fontsize=20:fontcolor=white:"
            "box=1:boxcolor=black@0.65:boxborderw=6"
        )

    return (
        f"[0:v]split=4[s_raw][s_ivtc][s_tff][s_bff];"
        f"[s_raw]scale={pw}:{ph}:flags=lanczos,setsar=1,fps={fps_s}{_lbl('1. Raw Source')}[q0];"
        f"[s_ivtc]fieldmatch=order=tff:combmatch=full,"
        f"bwdif=mode=send_frame:parity=tff:deint=interlaced,decimate,"
        f"scale={pw}:{ph}:flags=lanczos,setsar=1,fps={fps_s}{_lbl('2. IVTC 23.976p (TFF)')}[q1];"
        f"[s_tff]bwdif=mode=send_field:parity=tff:deint=all,"
        f"scale={pw}:{ph}:flags=lanczos,setsar=1,fps={fps_s}{_lbl('3. bwdif TFF 2x (59.94p/50p)')}[q2];"
        f"[s_bff]bwdif=mode=send_field:parity=bff:deint=all,"
        f"scale={pw}:{ph}:flags=lanczos,setsar=1,fps={fps_s}{_lbl('4. bwdif BFF 2x (59.94p/50p)')}[q3];"
        "[q0][q1][q2][q3]xstack=inputs=4:layout=0_0|w0_0|0_h0|w0_h0[v]"
    )


def create_cadence_diagnostic(
    video_path: str | Path,
    out_png: str | Path,
    *,
    timestamp: str | int | float = "00:00:25",
    out_4way_mp4: str | Path | None = None,
    clip_seconds: float = 5.0,
    max_width: int = 1280,
) -> dict[str, Any]:
    """Generate a 6-consecutive-frame cadence contact sheet PNG + optional 4-way test MP4.

    Inspecting 6 consecutive raw frames lets you visually distinguish 3:2 hard telecine
    (3 clean + 2 combed frames), true interlacing (all frames combed), reversed field
    order (jitter/back-and-forth stutter in bwdif TFF vs BFF), and PAL-NTSC field blending.
    """
    src = Path(video_path)
    png_dst = Path(out_png)
    probe = ffprobe_video(src)
    start_s = parse_timestamp_seconds(timestamp)
    if probe.duration > 0 and start_s >= probe.duration:
        start_s = max(0.0, probe.duration * 0.25)

    aspect = probe.dar if probe.dar > 0 else (probe.width / max(1, probe.height))
    cell_w = _round_even(min(max_width / 3.0, max(320, probe.display_width)))
    cell_h = _round_even(cell_w / max(0.2, aspect))

    png_dst.parent.mkdir(parents=True, exist_ok=True)
    vf_labeled = (
        f"scale={cell_w}:{cell_h}:flags=lanczos,setsar=1,"
        "drawtext=text='Frame %{n}':x=10:y=10:fontsize=20:fontcolor=yellow:"
        "box=1:boxcolor=black@0.7:boxborderw=5,"
        "tile=3x2"
    )
    vf_plain = f"scale={cell_w}:{cell_h}:flags=lanczos,setsar=1,tile=3x2"

    def _run_sheet(vf: str) -> None:
        cmd = ["ffmpeg", "-y"]
        if start_s > 0:
            cmd.extend(["-ss", f"{start_s:.3f}"])
        cmd.extend(
            [
                "-i",
                str(src),
                "-frames:v",
                "6",
                "-vf",
                vf,
                "-update",
                "1",
                str(png_dst),
            ]
        )
        run_cmd(cmd, label="Cadence 6-Frame Contact Sheet")

    try:
        _run_sheet(vf_labeled)
    except RuntimeError:
        png_dst.unlink(missing_ok=True)
        _run_sheet(vf_plain)

    generated_mp4: Path | None = None
    if out_4way_mp4 is not None:
        mp4_dst = Path(out_4way_mp4)
        mp4_dst.parent.mkdir(parents=True, exist_ok=True)
        pane_w = _round_even(min(max_width / 2.0, max(320, probe.display_width)))
        pane_h = _round_even(pane_w / max(0.2, aspect))
        out_fps = max(24.0, probe.fps * 2.0)

        def _run_4way(with_labels: bool) -> None:
            fc = build_cadence_4way_filter_complex(pane_w, pane_h, out_fps, use_labels=with_labels)
            cmd = ["ffmpeg", "-y"]
            if start_s > 0:
                cmd.extend(["-ss", f"{start_s:.3f}"])
            cmd.extend(
                [
                    "-t",
                    f"{float(clip_seconds):.3f}",
                    "-i",
                    str(src),
                    "-filter_complex",
                    fc,
                    "-map",
                    "[v]",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "16",
                    "-preset",
                    "fast",
                    "-pix_fmt",
                    "yuv420p",
                    "-an",
                    "-movflags",
                    "+faststart",
                    str(mp4_dst),
                ]
            )
            run_cmd(cmd, label="Cadence 4-Way Comparison Clip")

        try:
            _run_4way(with_labels=True)
        except RuntimeError:
            mp4_dst.unlink(missing_ok=True)
            _run_4way(with_labels=False)
        probe_valid_video(mp4_dst, "Cadence 4-Way Comparison Clip")
        generated_mp4 = mp4_dst

    return {
        "out_png": png_dst,
        "out_4way_mp4": generated_mp4,
        "timestamp_sec": start_s,
        "source_fps": probe.fps,
    }


# ---------------------------------------------------------------------------
# 3. 90s/2000s Analog & Broadcast Cleanup Presets + Filtergraph Builder
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MvCleanupOptions:
    """Typed cleanup configuration for 90s/2000s DVD, VHS, DigiBeta, TV-rip, and VCD sources."""

    preset: str = "custom"
    description: str = ""
    vhs_bottom_crop_px: int = 0
    side_overscan_crop_px: int = 0
    chroma_shift_x: float = 0.0
    chroma_shift_y: float = 0.0
    fix_rainbow: bool = False
    deband: bool = False
    deblock: str = "none"
    denoise_strength: str = "none"
    delogo_rect: str = ""
    fix_broadcast_levels: str = "none"
    fix_color_601_to_709: bool = False


MV_CLEANUP_PRESETS: dict[str, MvCleanupOptions] = {
    "custom": MvCleanupOptions(
        preset="custom",
        description="Use exact manual cleanup parameters with no preset overrides.",
    ),
    "dvd_mpeg2_cleanup": MvCleanupOptions(
        preset="dvd_mpeg2_cleanup",
        description=(
            "Gentle MPEG-2 DVD polish: weak 8x8 deblock + 8-bit fade deband + light denoise "
            "+ Rec.601->Rec.709 color fix (preserves film grain for diffusion upscaling)."
        ),
        deblock="weak",
        deband=True,
        denoise_strength="light",
        fix_color_601_to_709=True,
    ),
    "vhs_analog_tape": MvCleanupOptions(
        preset="vhs_analog_tape",
        description=(
            "Analog VHS/S-VHS capture rescue: 12px bottom head-switching crop, 8px side overscan crop, "
            "-2px horizontal chroma-bleed realignment, chroma rainbow NR, 7.5 IRE pedestal fix, "
            "medium denoise, deband, Rec.601->709."
        ),
        vhs_bottom_crop_px=12,
        side_overscan_crop_px=8,
        chroma_shift_x=-2.0,
        chroma_shift_y=0.0,
        fix_rainbow=True,
        deband=True,
        deblock="none",
        denoise_strength="medium",
        fix_broadcast_levels="ntsc_pedestal_7_5_ire",
        fix_color_601_to_709=True,
    ),
    "digibeta_broadcast": MvCleanupOptions(
        preset="digibeta_broadcast",
        description=(
            "Clean broadcast DigiBeta/D1 tape master: 8px side blanking crop, gentle deband + "
            "light denoise + Rec.601->Rec.709 color fix."
        ),
        side_overscan_crop_px=8,
        deband=True,
        denoise_strength="light",
        fix_color_601_to_709=True,
    ),
    "tv_rip_delogo": MvCleanupOptions(
        preset="tv_rip_delogo",
        description=(
            "MTV/VH1/MuchMusic/VIVA TV broadcast rip: weak deblock, rainbow NR, deband, "
            "light denoise, Rec.601->709 (pair with delogo_rect='x:y:w:h' from Logo Grid)."
        ),
        fix_rainbow=True,
        deblock="weak",
        deband=True,
        denoise_strength="light",
        fix_color_601_to_709=True,
    ),
    "low_bitrate_web_vcd": MvCleanupOptions(
        preset="low_bitrate_web_vcd",
        description=(
            "Heavy MPEG-1 VCD / early-2000s web rip cleanup: strong macroblock deblock, "
            "deband, medium temporal-spatial denoise, Rec.601->709."
        ),
        deblock="strong",
        deband=True,
        denoise_strength="medium",
        fix_color_601_to_709=True,
    ),
}


def _normalize_deblock(val: str | bool) -> str:
    if isinstance(val, bool):
        return "weak" if val else "none"
    s = str(val or "none").strip().lower()
    if s not in DEBLOCK_OPTIONS:
        raise ValueError(f"deblock must be one of {DEBLOCK_OPTIONS} (or bool), got {val!r}")
    return s


def parse_delogo_rect(rect_spec: str, frame_w: int, frame_h: int) -> tuple[int, int, int, int]:
    """Parse ``'x:y:w:h'`` and clamp safely inside ``[1 .. frame-1]`` as required by FFmpeg ``delogo``."""
    m = _DELOGO_RE.match(rect_spec)
    if not m:
        raise ValueError(
            f"Invalid delogo_rect {rect_spec!r}. Expected 'x:y:w:h' (e.g. '560:40:120:48')."
        )
    x, y, w, h = (int(g) for g in m.groups())
    if w <= 0 or h <= 0:
        raise ValueError(f"delogo width and height must be positive, got {rect_spec!r}")
    if frame_w < 4 or frame_h < 4:
        raise ValueError(f"Frame too small for delogo: {frame_w}x{frame_h}")

    # FFmpeg delogo strictly requires x >= 1, y >= 1, x + w <= W - 1, y + h <= H - 1
    x = max(1, min(x, frame_w - 3))
    y = max(1, min(y, frame_h - 3))
    w = max(2, min(w, frame_w - 1 - x))
    h = max(2, min(h, frame_h - 1 - y))
    return x, y, w, h


def resolve_mv_cleanup_options(
    *,
    preset: str = "custom",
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
) -> MvCleanupOptions:
    """Resolve preset defaults (preserving ``delogo_rect`` even when a preset is selected)."""
    if preset not in MV_CLEANUP_PRESET_OPTIONS:
        raise ValueError(
            f"MV cleanup preset must be one of {MV_CLEANUP_PRESET_OPTIONS}, got {preset!r}"
        )
    if preset != "custom":
        base = MV_CLEANUP_PRESETS[preset]
        if delogo_rect and delogo_rect.strip():
            return replace(base, delogo_rect=delogo_rect.strip())
        return base

    deblock_norm = _normalize_deblock(deblock)
    if denoise_strength not in DENOISE_STRENGTH_OPTIONS:
        raise ValueError(
            f"denoise_strength must be one of {DENOISE_STRENGTH_OPTIONS}, got {denoise_strength!r}"
        )
    if fix_broadcast_levels not in BROADCAST_LEVEL_MODES:
        raise ValueError(
            f"fix_broadcast_levels must be one of {BROADCAST_LEVEL_MODES}, got {fix_broadcast_levels!r}"
        )
    if not (0 <= int(vhs_bottom_crop_px) <= 24):
        raise ValueError(f"vhs_bottom_crop_px must be in 0..24, got {vhs_bottom_crop_px!r}")
    if not (0 <= int(side_overscan_crop_px) <= 32):
        raise ValueError(f"side_overscan_crop_px must be in 0..32, got {side_overscan_crop_px!r}")
    if not (-255 <= float(chroma_shift_x) <= 255) or not (-255 <= float(chroma_shift_y) <= 255):
        raise ValueError("chroma_shift_x/y must be in -255..255")

    return MvCleanupOptions(
        preset="custom",
        vhs_bottom_crop_px=int(vhs_bottom_crop_px),
        side_overscan_crop_px=int(side_overscan_crop_px),
        chroma_shift_x=float(chroma_shift_x),
        chroma_shift_y=float(chroma_shift_y),
        fix_rainbow=bool(fix_rainbow),
        deband=bool(deband),
        deblock=deblock_norm,
        denoise_strength=denoise_strength,
        delogo_rect=str(delogo_rect or "").strip(),
        fix_broadcast_levels=fix_broadcast_levels,
        fix_color_601_to_709=bool(fix_color_601_to_709),
    )


def build_mv_cleanup_filtergraph(
    width: int,
    height: int,
    *,
    preset: str = "custom",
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
    source_color_matrix: str = "smpte170m",
) -> tuple[list[str], dict[str, Any]]:
    """Build a verified FFmpeg 4.4–7.x video filter list for 90s/2000s MV cleanup."""
    opts = resolve_mv_cleanup_options(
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
    )

    filters: list[str] = []
    cur_w = int(width)
    cur_h = int(height)

    # 1. Broadcast luma levels correction (pure YUV, zero RGB round-trip!)
    if opts.fix_broadcast_levels == "ntsc_pedestal_7_5_ire":
        filters.append("lutyuv=y='clip(16+(val-32)*219/203,16,235)'")
    elif opts.fix_broadcast_levels == "full_to_tv":
        filters.append("scale=in_range=full:out_range=tv,setparams=range=tv")
    elif opts.fix_broadcast_levels == "tv_to_full":
        filters.append("scale=in_range=tv:out_range=full,setparams=range=full")

    # 2. VHS head-switching bottom crop & horizontal overscan crop (even dimensions)
    crop_x = (opts.side_overscan_crop_px // 2) * 2
    crop_bottom = (opts.vhs_bottom_crop_px // 2) * 2
    if crop_x > 0 or crop_bottom > 0:
        new_w = max(16, ((cur_w - 2 * crop_x) // 2) * 2)
        new_h = max(16, ((cur_h - crop_bottom) // 2) * 2)
        filters.append(f"crop={new_w}:{new_h}:{crop_x}:0")
        cur_w, cur_h = new_w, new_h

    # 3. TV bug/watermark removal (no deprecated `band`/`t`; strictly clamped inside [1..W-1])
    if opts.delogo_rect:
        raw_x, raw_y, raw_w, raw_h = parse_delogo_rect(opts.delogo_rect, width, height)
        adj_x = max(1, raw_x - crop_x)
        dx, dy, dw, dh = parse_delogo_rect(f"{adj_x}:{raw_y}:{raw_w}:{raw_h}", cur_w, cur_h)
        filters.append(f"delogo=x={dx}:y={dy}:w={dw}:h={dh}:show=0")

    # 4. Analog chroma bleed realignment (FFmpeg >= 4.3)
    if abs(opts.chroma_shift_x) > 1e-6 or abs(opts.chroma_shift_y) > 1e-6:
        cx = int(round(opts.chroma_shift_x))
        cy = int(round(opts.chroma_shift_y))
        if cx != 0 or cy != 0:
            filters.append(f"chromashift=cbh={cx}:cbv={cy}:crh={cx}:crv={cy}:edge=smear")

    # 5. Rainbow / analog chroma noise reduction (leaves luma untouched; FFmpeg >= 4.4)
    if opts.fix_rainbow:
        filters.append(
            "chromanr=thres=30:sizew=5:sizeh=5:stepw=1:steph=1:"
            "threy=200:threu=200:threv=200:distance=manhattan"
        )

    # 6. MPEG-2 / VCD macroblock deblocking
    if opts.deblock in ("weak", "strong"):
        filters.append(
            f"deblock=filter={opts.deblock}:block=8:"
            "alpha=0.098:beta=0.05:gamma=0.05:delta=0.05"
        )

    # 7. Light / medium spatial-temporal denoising
    if opts.denoise_strength == "light":
        filters.append("hqdn3d=1.5:1.5:3:3")
    elif opts.denoise_strength == "medium":
        filters.append("hqdn3d=3:2:5:4")

    # 8. 8-bit sky / fade gradient debanding
    if opts.deband:
        filters.append("deband=1thr=0.02:2thr=0.02:3thr=0.02:range=16:blur=1:coupling=0")

    # 9. Rec.601 -> Rec.709 color matrix fix
    if opts.fix_color_601_to_709:
        in_mat = source_color_matrix if source_color_matrix in ("smpte170m", "bt470bg") else "smpte170m"
        filters.append(f"scale=in_color_matrix={in_mat}:out_color_matrix=bt709")

    meta = {
        "options": opts,
        "output_width": cur_w,
        "output_height": cur_h,
        "apply_color_709": opts.fix_color_601_to_709,
    }
    return filters, meta


def apply_mv_cleanup(
    src_path: str | Path,
    dst_path: str | Path | None = None,
    *,
    preset: str = "custom",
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
    local_tmp_dir: str | Path | None = None,
    crf: int = 14,
    x264_preset: str = "fast",
) -> tuple[Path, dict[str, Any]]:
    """Run 90s/2000s analog/broadcast cleanup into a visually lossless intermediate."""
    src = Path(src_path)
    probe = ffprobe_video(src)
    src_matrix = "bt470bg" if (probe.color_space == "bt470bg" or probe.height == 576) else "smpte170m"

    filters, meta = build_mv_cleanup_filtergraph(
        probe.width,
        probe.height,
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
        source_color_matrix=src_matrix,
    )

    if not filters:
        print(f"[MV Cleanup] No cleanup filters selected — returning {src.name} unchanged.")
        return src, meta

    target = Path(dst_path) if dst_path is not None else src.with_name(f"{src.stem}_cleaned.mp4")
    target.parent.mkdir(parents=True, exist_ok=True)
    vf_str = ",".join(filters)

    def _build_cmd(out_file: Path, *, is_mkv: bool) -> list[str]:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-vf",
            vf_str,
            "-c:v",
            "libx264",
            "-crf",
            str(crf),
            "-preset",
            x264_preset,
            "-pix_fmt",
            "yuv420p",
        ]
        if meta["apply_color_709"]:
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
        cmd.extend(["-map", "0:v:0", "-map", "0:a?", "-c:a", "copy"])
        if not is_mkv:
            cmd.extend(["-movflags", "+faststart"])
        cmd.append(str(out_file))
        return cmd

    use_local = local_tmp_dir is not None
    staging_dir = Path(local_tmp_dir) if use_local else target.parent
    staging_dir.mkdir(parents=True, exist_ok=True)
    is_mkv_target = target.suffix.lower() == ".mkv"
    staging_out = (
        staging_dir / target.name
        if use_local
        else target.with_name(target.stem + ".tmp_clean" + target.suffix)
    )

    print(f"[MV Cleanup] preset={preset} | vf='{vf_str}'")
    try:
        run_cmd(_build_cmd(staging_out, is_mkv=is_mkv_target), label="90s/2000s MV Cleanup")
    except RuntimeError:
        if not is_mkv_target and probe.has_audio:
            staging_out.unlink(missing_ok=True)
            target = target.with_suffix(".mkv")
            staging_out = (
                staging_dir / target.name
                if use_local
                else target.with_name(target.stem + ".tmp_clean.mkv")
            )
            run_cmd(_build_cmd(staging_out, is_mkv=True), label="90s/2000s MV Cleanup (MKV fallback)")
        else:
            staging_out.unlink(missing_ok=True)
            raise

    probe_valid_video(
        staging_out,
        "90s/2000s MV Cleanup",
        expected_w=meta["output_width"],
        expected_h=meta["output_height"],
    )
    if use_local:
        atomic_copy_to_drive(staging_out, target)
        staging_out.unlink(missing_ok=True)
    else:
        os.replace(staging_out, target)

    meta["filtergraph"] = vf_str
    return target, meta


# ---------------------------------------------------------------------------
# 4. Logo Coordinate Grid Overlay (for MTV/VH1/VIVA Delogo Selection)
# ---------------------------------------------------------------------------


def generate_logo_grid_overlay(
    video_path: str | Path,
    out_png: str | Path,
    *,
    timestamp: str | int | float = "00:00:30",
    grid_step: int = 64,
) -> Path:
    """Export a single frame overlaid with a labeled pixel coordinate grid for ``delogo_rect``."""
    step = max(16, int(grid_step))
    src = Path(video_path)
    dst = Path(out_png)
    probe = ffprobe_video(src)
    start_s = parse_timestamp_seconds(timestamp)
    if probe.duration > 0 and start_s >= probe.duration:
        start_s = max(0.0, probe.duration * 0.25)

    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y"]
    if start_s > 0:
        cmd.extend(["-ss", f"{start_s:.3f}"])
    cmd.extend(
        [
            "-i",
            str(src),
            "-vf",
            f"drawgrid=x=0:y=0:w={step}:h={step}:t=1:c=yellow@0.6",
            "-frames:v",
            "1",
            "-update",
            "1",
            str(dst),
        ]
    )
    run_cmd(cmd, label="Generate Delogo Coordinate Grid")

    # Optionally paint crisp X/Y axis numbers with Pillow if installed (safe skip otherwise)
    try:
        from PIL import Image, ImageDraw  # noqa: PLC0415

        with Image.open(dst) as img:
            rgb = img.convert("RGB")
            draw = ImageDraw.Draw(rgb)
            w, h = rgb.size
            for x in range(0, w, step):
                draw.rectangle([x + 1, 1, min(w - 1, x + 32), 14], fill=(0, 0, 0))
                draw.text((x + 3, 2), str(x), fill=(255, 255, 0))
            for y in range(step, h, step):
                draw.rectangle([1, y + 1, 34, min(h - 1, y + 14)], fill=(0, 0, 0))
                draw.text((3, y + 2), str(y), fill=(255, 255, 0))
            rgb.save(dst)
    except Exception:
        pass

    return dst


# ---------------------------------------------------------------------------
# 5. Broadcast Levels QC (signalstats + waveform/vectorscope)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BroadcastLevelsReport:
    """Broadcast luma/chroma levels diagnostics parsed from FFmpeg ``signalstats``."""

    frames_analyzed: int
    ymin_min: float
    ymax_max: float
    ylow_avg: float
    yhigh_avg: float
    yavg_mean: float
    satmax_max: float
    brng_avg: float
    ntsc_pedestal_suspected: bool
    crushed_blacks: bool
    clipped_whites: bool
    recommended_fix: str
    scope_png: Path | None = None
    report: str = ""


def parse_signalstats_output(text: str, *, scope_png: Path | None = None) -> BroadcastLevelsReport:
    """Parse ``signalstats=stat=tout+vrep+brng,metadata=mode=print`` output."""
    buckets: dict[str, list[float]] = {
        "YMIN": [],
        "YMAX": [],
        "YLOW": [],
        "YHIGH": [],
        "YAVG": [],
        "SATMAX": [],
        "TOUT": [],
        "VREP": [],
        "BRNG": [],
    }
    for key, val_s in _SIGNALSTAT_RE.findall(text):
        try:
            buckets[key].append(float(val_s))
        except ValueError:
            continue

    n_frames = max((len(v) for v in buckets.values()), default=0)
    ymin_min = min(buckets["YMIN"]) if buckets["YMIN"] else 16.0
    ymax_max = max(buckets["YMAX"]) if buckets["YMAX"] else 235.0
    ylow_avg = (sum(buckets["YLOW"]) / len(buckets["YLOW"])) if buckets["YLOW"] else ymin_min
    yhigh_avg = (sum(buckets["YHIGH"]) / len(buckets["YHIGH"])) if buckets["YHIGH"] else ymax_max
    yavg_mean = (sum(buckets["YAVG"]) / len(buckets["YAVG"])) if buckets["YAVG"] else 128.0
    satmax_max = max(buckets["SATMAX"]) if buckets["SATMAX"] else 0.0
    brng_avg = (sum(buckets["BRNG"]) / len(buckets["BRNG"])) if buckets["BRNG"] else 0.0

    # 7.5 IRE NTSC analog pedestal places black at Y ~= 32 instead of 16
    ntsc_pedestal = (n_frames > 0) and (ylow_avg >= 28.0) and (ymin_min >= 24.0)
    crushed_blacks = (n_frames > 0) and (ylow_avg <= 12.0 or ymin_min <= 4.0)
    clipped_whites = (n_frames > 0) and (yhigh_avg >= 242.0 or ymax_max >= 252.0)

    if ntsc_pedestal:
        rec_fix = "ntsc_pedestal_7_5_ire"
        verdict = "ELEVATED BLACKS (NTSC 7.5 IRE setup pedestal suspected: YLOW>=28, YMIN>=24)"
    elif crushed_blacks and clipped_whites and brng_avg > 0.05:
        rec_fix = "full_to_tv"
        verdict = "FULL-RANGE (0-255) LEVELS IN TV STREAM (blacks < 16 & whites > 235)"
    elif crushed_blacks:
        rec_fix = "none"
        verdict = "LOW/CRUSHED BLACKS detected (YMIN<=4 or YLOW<=12; inspect waveform before boosting)"
    elif clipped_whites:
        rec_fix = "none"
        verdict = "BRIGHT/CLIPPED WHITES detected (YHIGH>=242; avoid extra contrast boost)"
    else:
        rec_fix = "none"
        verdict = "Healthy broadcast levels (standard 16-235 studio range)"

    lines = [
        "=" * 72,
        "BROADCAST LEVELS QC (FFmpeg signalstats)",
        "=" * 72,
        f"Frames Analyzed  : {n_frames}",
        f"Luma Range       : YMIN={ymin_min:.1f} | YLOW(avg)={ylow_avg:.1f} | "
        f"YAVG={yavg_mean:.1f} | YHIGH(avg)={yhigh_avg:.1f} | YMAX={ymax_max:.1f}",
        f"Chroma / Range   : SATMAX={satmax_max:.1f} | Out-of-Broadcast BRNG(avg)={brng_avg:.4f}",
        f"Verdict          : {verdict}",
        f"Recommended Fix  : {rec_fix}",
    ]
    if scope_png is not None:
        lines.append(f"Scope PNG        : {scope_png}")
    lines.append("=" * 72)

    return BroadcastLevelsReport(
        frames_analyzed=n_frames,
        ymin_min=round(ymin_min, 2),
        ymax_max=round(ymax_max, 2),
        ylow_avg=round(ylow_avg, 2),
        yhigh_avg=round(yhigh_avg, 2),
        yavg_mean=round(yavg_mean, 2),
        satmax_max=round(satmax_max, 2),
        brng_avg=round(brng_avg, 5),
        ntsc_pedestal_suspected=ntsc_pedestal,
        crushed_blacks=crushed_blacks,
        clipped_whites=clipped_whites,
        recommended_fix=rec_fix,
        scope_png=scope_png,
        report="\n".join(lines),
    )


def analyze_broadcast_levels(
    video_path: str | Path,
    *,
    sample_seconds: float = 10.0,
    start_time: str | int | float = "00:00:20",
    out_scope_png: str | Path | None = None,
) -> BroadcastLevelsReport:
    """Inspect studio/broadcast luma/chroma levels with ``signalstats`` and optional scope PNG."""
    src = Path(video_path)
    probe = ffprobe_video(src)
    start_s = parse_timestamp_seconds(start_time)
    if probe.duration > 0 and start_s >= probe.duration:
        start_s = max(0.0, probe.duration * 0.2)

    cmd = ["ffmpeg", "-hide_banner", "-nostats"]
    if start_s > 0:
        cmd.extend(["-ss", f"{start_s:.3f}"])
    cmd.extend(
        [
            "-t",
            f"{float(sample_seconds):.3f}",
            "-i",
            str(src),
            "-vf",
            "signalstats=stat=tout+vrep+brng,metadata=mode=print",
            "-an",
            "-f",
            "null",
            "-",
        ]
    )
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    combined = (proc.stderr or "") + "\n" + (proc.stdout or "")

    generated_scope: Path | None = None
    if out_scope_png is not None:
        scope_dst = Path(out_scope_png)
        scope_dst.parent.mkdir(parents=True, exist_ok=True)
        mid_t = start_s + min(float(sample_seconds) * 0.5, max(0.0, probe.duration - start_s) * 0.5)
        fc = (
            "[0:v]split=2[a][b];"
            "[a]waveform=mode=column:graticule=green:components=1:display=overlay,scale=640:384[wf];"
            "[b]vectorscope=mode=color3:graticule=green,scale=384:384[vs];"
            "[wf][vs]hstack=inputs=2[v]"
        )
        scope_cmd = ["ffmpeg", "-y"]
        if mid_t > 0:
            scope_cmd.extend(["-ss", f"{mid_t:.3f}"])
        scope_cmd.extend(
            [
                "-i",
                str(src),
                "-filter_complex",
                fc,
                "-map",
                "[v]",
                "-frames:v",
                "1",
                "-update",
                "1",
                str(scope_dst),
            ]
        )
        run_cmd(scope_cmd, label="Generate Waveform + Vectorscope PNG")
        if scope_dst.is_file() and scope_dst.stat().st_size > 0:
            generated_scope = scope_dst

    return parse_signalstats_output(combined, scope_png=generated_scope)


# ---------------------------------------------------------------------------
# 6. Dead-Black / Broadcast Slate Detection & Trimming
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BlackInterval:
    """Single black/slate interval reported by FFmpeg ``blackdetect``."""

    start: float
    end: float
    duration: float


@dataclass(frozen=True)
class SlateDetectionReport:
    """Summary of leading/trailing dead-black or broadcast slate intervals."""

    total_duration: float
    intervals: tuple[BlackInterval, ...]
    leading_black_end: float
    trailing_black_start: float | None
    recommended_trim_start: float
    recommended_trim_end: float
    has_trim_suggestion: bool
    report: str = ""


def parse_blackdetect_output(stderr_text: str, total_duration: float) -> SlateDetectionReport:
    """Parse ``blackdetect`` stderr lines into a ``SlateDetectionReport``."""
    intervals: list[BlackInterval] = []
    for s_str, e_str, d_str in _BLACKDETECT_RE.findall(stderr_text):
        intervals.append(
            BlackInterval(
                start=round(float(s_str), 3),
                end=round(float(e_str), 3),
                duration=round(float(d_str), 3),
            )
        )

    lead_end = 0.0
    if intervals and intervals[0].start <= 0.25:
        lead_end = intervals[0].end

    trail_start: float | None = None
    if intervals and total_duration > 0 and intervals[-1].end >= total_duration - 0.35:
        if intervals[-1].start > lead_end + 1.0:
            trail_start = intervals[-1].start

    rec_start = lead_end
    rec_end = trail_start if trail_start is not None else total_duration
    has_trim = (rec_start > 0.25) or (trail_start is not None and total_duration - trail_start > 0.25)

    lines = [
        "=" * 72,
        "BLACK / SLATE DETECTION (FFmpeg blackdetect)",
        "=" * 72,
        f"Clip Duration    : {fmt_duration(total_duration)} ({total_duration:.2f}s)",
        f"Black Intervals  : {len(intervals)} detected",
        f"Leading Black    : {lead_end:.2f}s" if lead_end > 0 else "Leading Black    : None",
        f"Trailing Black   : starts at {trail_start:.2f}s" if trail_start is not None else "Trailing Black   : None",
        f"Recommended Trim : {rec_start:.2f}s -> {rec_end:.2f}s"
        + (" (TRIM RECOMMENDED)" if has_trim else " (CLEAN — NO TRIM NEEDED)"),
        "=" * 72,
    ]
    return SlateDetectionReport(
        total_duration=round(total_duration, 3),
        intervals=tuple(intervals),
        leading_black_end=round(lead_end, 3),
        trailing_black_start=round(trail_start, 3) if trail_start is not None else None,
        recommended_trim_start=round(rec_start, 3),
        recommended_trim_end=round(rec_end, 3),
        has_trim_suggestion=has_trim,
        report="\n".join(lines),
    )


def detect_black_slate(
    video_path: str | Path,
    *,
    min_black_sec: float = 0.5,
    pix_th: float = 0.10,
) -> SlateDetectionReport:
    """Detect leading/trailing dead black or broadcast tape slates via ``blackdetect``."""
    src = Path(video_path)
    probe = ffprobe_video(src)
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(src),
            "-vf",
            f"blackdetect=d={float(min_black_sec):.3f}:pic_th=0.98:pix_th={float(pix_th):.3f}",
            "-an",
            "-f",
            "null",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    )
    combined = (proc.stderr or "") + "\n" + (proc.stdout or "")
    return parse_blackdetect_output(combined, total_duration=probe.duration)


def trim_dead_slate(
    src_path: str | Path,
    dst_path: str | Path,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
    lossless_copy: bool = False,
    crf: int = 14,
    preset: str = "fast",
) -> Path:
    """Trim leading/trailing slate or dead black from a clip (auto-detecting if omitted)."""
    src = Path(src_path)
    dst = Path(dst_path)
    probe = ffprobe_video(src)

    if start_sec is None and end_sec is None:
        slate = detect_black_slate(src)
        s_val = slate.recommended_trim_start
        e_val = slate.recommended_trim_end
    else:
        s_val = float(start_sec) if start_sec is not None else 0.0
        e_val = float(end_sec) if end_sec is not None else probe.duration

    if s_val < 0 or (e_val > 0 and e_val <= s_val):
        raise ValueError(f"Invalid trim range: start_sec={s_val}, end_sec={e_val}")

    dst.parent.mkdir(parents=True, exist_ok=True)
    is_mkv = dst.suffix.lower() == ".mkv"

    def _build_cmd(out_file: Path, *, mkv_mode: bool) -> list[str]:
        cmd = ["ffmpeg", "-y"]
        if s_val > 0:
            cmd.extend(["-ss", f"{s_val:.3f}"])
        if e_val > 0 and (probe.duration <= 0 or e_val < probe.duration - 0.05):
            cmd.extend(["-to", f"{e_val:.3f}"])
        cmd.extend(["-i", str(src), "-map", "0:v:0", "-map", "0:a?"])
        if lossless_copy:
            cmd.extend(["-c", "copy"])
        else:
            cmd.extend(
                [
                    "-c:v",
                    "libx264",
                    "-crf",
                    str(crf),
                    "-preset",
                    preset,
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                ]
            )
        if not mkv_mode:
            cmd.extend(["-movflags", "+faststart"])
        cmd.append(str(out_file))
        return cmd

    try:
        run_cmd(_build_cmd(dst, mkv_mode=is_mkv), label="Trim Dead Slate")
    except RuntimeError:
        if not is_mkv and probe.has_audio:
            dst.unlink(missing_ok=True)
            dst = dst.with_suffix(".mkv")
            run_cmd(_build_cmd(dst, mkv_mode=True), label="Trim Dead Slate (MKV fallback)")
        else:
            raise

    probe_valid_video(dst, "Trim Dead Slate")
    return dst


# ---------------------------------------------------------------------------
# 7. 90s/2000s MV Audio Mastering (2-Pass EBU R128 loudnorm) & Studio Auto-Sync
# ---------------------------------------------------------------------------


def parse_loudnorm_json(stderr_text: str) -> dict[str, str]:
    """Parse pass-1 ``loudnorm=print_format=json`` statistics from FFmpeg stderr."""
    # Match the last JSON object containing "input_i"
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr_text, flags=re.DOTALL)
    if not matches:
        raise RuntimeError(
            "Failed to parse loudnorm pass-1 JSON stats from FFmpeg output."
        )
    data = json.loads(matches[-1])
    required = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    missing = [k for k in required if k not in data]
    if missing:
        raise RuntimeError(f"loudnorm pass-1 JSON missing keys: {missing}")

    stats = {k: str(data[k]).strip() for k in required}
    # Guard against silent clips where FFmpeg reports "-inf"
    for key in ("input_i", "input_tp", "input_thresh"):
        val_low = stats[key].lower()
        if "inf" in val_low or "nan" in val_low:
            raise RuntimeError(
                f"Cannot apply 2-pass loudnorm to silent/near-silent audio track ({key}={stats[key]!r})."
            )
    return stats


def build_loudnorm_pass2_filter(
    stats: dict[str, str],
    *,
    target_lufs: float = -14.0,
    true_peak: float = -1.0,
    lra: float = 11.0,
) -> str:
    """Build exact pass-2 linear ``loudnorm`` filter string from pass-1 JSON measurements."""
    return (
        f"loudnorm=I={float(target_lufs):.1f}:TP={float(true_peak):.1f}:LRA={float(lra):.1f}:"
        f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
        f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
        f"offset={stats['target_offset']}:linear=true:print_format=summary"
    )


def _measure_loudnorm_pass1(
    audio_input: Path,
    *,
    target_lufs: float,
    true_peak: float,
    lra: float,
    prefix_filters: list[str] | None = None,
) -> dict[str, str]:
    af_parts = list(prefix_filters or [])
    af_parts.append(
        f"loudnorm=I={float(target_lufs):.1f}:TP={float(true_peak):.1f}:LRA={float(lra):.1f}:print_format=json"
    )
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(audio_input),
            "-vn",
            "-af",
            ",".join(af_parts),
            "-f",
            "null",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"loudnorm pass-1 failed (rc={proc.returncode}): {proc.stderr[-600:]}")
    return parse_loudnorm_json((proc.stderr or "") + "\n" + (proc.stdout or ""))


def normalize_audio_loudness(
    video_path: str | Path,
    out_path: str | Path,
    *,
    target_lufs: float = -14.0,
    true_peak: float = -1.0,
    lra: float = 11.0,
    audio_codec: str = "aac",
    bitrate: str = "320k",
    sample_rate: int | None = None,
) -> tuple[Path, dict[str, str]]:
    """Run 2-pass EBU R128 loudness normalization while keeping video untouched (``-c:v copy``).

    Explicitly sets ``-ar`` (source sample rate or 48000 Hz) because FFmpeg ``loudnorm``
    internally upsamples to 192 kHz.
    """
    src = Path(video_path)
    dst = Path(out_path)
    probe = ffprobe_video(src)
    if not probe.has_audio:
        raise RuntimeError(f"Cannot normalize loudness: {src.name} has no audio stream.")

    sr = int(sample_rate) if sample_rate else (
        probe.audio_streams[0].sample_rate if probe.audio_streams[0].sample_rate > 0 else 48000
    )
    stats = _measure_loudnorm_pass1(src, target_lufs=target_lufs, true_peak=true_peak, lra=lra)
    af_pass2 = build_loudnorm_pass2_filter(stats, target_lufs=target_lufs, true_peak=true_peak, lra=lra)

    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c:v",
        "copy",
        "-af",
        af_pass2,
        "-ar",
        str(sr),
        "-c:a",
        audio_codec,
    ]
    if audio_codec.lower() not in ("flac", "pcm_s16le", "pcm_s24le", "alac"):
        cmd.extend(["-b:a", bitrate])
    if dst.suffix.lower() == ".mp4":
        cmd.extend(["-movflags", "+faststart"])
    cmd.append(str(dst))

    run_cmd(cmd, label="2-Pass EBU R128 loudnorm")
    probe_valid_video(dst, "2-Pass EBU R128 loudnorm")
    return dst, stats


@dataclass(frozen=True)
class AudioSyncReport:
    """Result of FFT audio cross-correlation between a video track and external studio audio."""

    offset_ms: float
    confidence: float
    peak_ratio: float
    pal_speedup_suspected: bool
    recommended_tempo: float
    summary: str


def correlate_audio_arrays(
    video_audio: Any,
    external_audio: Any,
    sample_rate: int = 8000,
    *,
    check_pal_speedup: bool = True,
) -> AudioSyncReport:
    """Compute exact sync offset (ms) & PAL 4.096% speed mismatch via FFT cross-correlation.

    Sign convention:
    - ``offset_ms > 0``: delay ``external_audio`` by ``+offset_ms`` ms (``-itsoffset +sec``)
      because the music starts later in the video than in the studio file.
    - ``offset_ms < 0``: advance/trim ``external_audio`` by ``|offset_ms|`` ms because the
      video starts further into the song than the studio file.
    """
    try:
        import numpy as np  # noqa: PLC0415
    except ImportError as exc:
        raise ImportError(
            "Audio auto-sync cross-correlation requires 'numpy'. "
            "Install numpy (`pip install numpy`) or specify manual_delay_ms explicitly."
        ) from exc

    v = np.asarray(video_audio, dtype=np.float64).ravel()
    e = np.asarray(external_audio, dtype=np.float64).ravel()
    if v.size < sample_rate // 4 or e.size < sample_rate // 4:
        raise ValueError("Audio clips are too short for reliable cross-correlation (< 0.25s).")

    v = v - float(np.mean(v))
    e = e - float(np.mean(e))
    v_std = float(np.std(v))
    e_std = float(np.std(e))
    if v_std < 1e-8 or e_std < 1e-8:
        raise ValueError("One of the audio tracks is silent (zero variance); cannot auto-sync.")
    v = v / v_std
    e = e / e_std

    def _xcorr_best(sig_v: Any, sig_e: Any) -> tuple[float, float]:
        n_total = sig_v.size + sig_e.size - 1
        n_fft = 1 << (n_total - 1).bit_length()
        fv = np.fft.rfft(sig_v, n=n_fft)
        fe = np.fft.rfft(sig_e, n=n_fft)
        # Generalized cross-correlation (PHAT-blended whitened + standard) resists EQ/mastering shifts
        cross = fv * np.conj(fe)
        mag = np.abs(cross)
        # Blend lightly with amplitude weighting so quiet noise bins don't dominate
        denom = np.power(mag, 0.75) + 1e-8
        corr = np.fft.irfft(cross / denom, n=n_fft)

        # Restrict search to valid overlap lags
        max_pos = sig_v.size - 1
        max_neg = sig_e.size - 1
        valid_pos = corr[: max_pos + 1]
        valid_neg = corr[n_fft - max_neg :]

        idx_p = int(np.argmax(valid_pos))
        val_p = float(valid_pos[idx_p])
        idx_n = int(np.argmax(valid_neg))
        val_n = float(valid_neg[idx_n])

        if val_p >= val_n:
            peak_idx = idx_p
            signed_lag = float(idx_p)
            peak_val = val_p
        else:
            peak_idx = n_fft - max_neg + idx_n
            signed_lag = float(idx_n - max_neg)
            peak_val = val_n

        # Sub-sample parabolic refinement around peak
        prev_v = float(corr[(peak_idx - 1) % n_fft])
        next_v = float(corr[(peak_idx + 1) % n_fft])
        denom_p = prev_v - 2.0 * peak_val + next_v
        if abs(denom_p) > 1e-12:
            delta = 0.5 * (prev_v - next_v) / denom_p
            if abs(delta) <= 0.5:
                signed_lag += delta

        # Peak-to-noise ratio over valid correlation lags
        noise_std = float(np.std(np.concatenate([valid_pos, valid_neg]))) + 1e-12
        peak_ratio = max(0.0, peak_val / noise_std)
        return (signed_lag / float(sample_rate)) * 1000.0, peak_ratio

    def _resample_speed(sig: Any, speed_ratio: float) -> Any:
        # Speeding up audio by ratio > 1 shortens duration by 1/ratio
        new_len = max(16, int(round(sig.size / speed_ratio)))
        x_old = np.linspace(0.0, 1.0, sig.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
        return np.interp(x_new, x_old, sig)

    best_offset_ms, best_ratio = _xcorr_best(v, e)
    base_ratio = best_ratio
    best_tempo = 1.0
    pal_suspected = False

    if check_pal_speedup:
        for tempo_cand in (PAL_SPEEDUP_RATIO, PAL_SLOWDOWN_RATIO):
            e_resamp = _resample_speed(e, tempo_cand)
            cand_offset_ms, cand_ratio = _xcorr_best(v, e_resamp)
            # Require a decisive improvement over 1.0x so normal synced clips never false-trigger PAL
            if cand_ratio > best_ratio and cand_ratio >= base_ratio * 1.25 and cand_ratio >= 6.0:
                best_offset_ms = cand_offset_ms
                best_ratio = cand_ratio
                best_tempo = tempo_cand
                pal_suspected = True

    # Smooth [0..1] confidence mapping from peak-to-noise z-score
    confidence = max(0.0, min(1.0, (best_ratio - 3.0) / 15.0))
    pal_note = (
        f" | PAL SPEED MISMATCH DETECTED (recommended atempo={best_tempo:.6f})"
        if pal_suspected
        else " | Tempo match 1.000x (no PAL speedup drift)"
    )
    direction = (
        f"delay external audio by +{best_offset_ms:.1f} ms"
        if best_offset_ms >= 0
        else f"advance external audio by {best_offset_ms:.1f} ms"
    )
    summary = (
        f"Sync offset: {best_offset_ms:+.1f} ms ({direction}) | "
        f"confidence={confidence:.2f} (peak_ratio={best_ratio:.1f}x){pal_note}"
    )
    return AudioSyncReport(
        offset_ms=round(best_offset_ms, 2),
        confidence=round(confidence, 3),
        peak_ratio=round(best_ratio, 2),
        pal_speedup_suspected=pal_suspected,
        recommended_tempo=round(best_tempo, 6),
        summary=summary,
    )


def _extract_mono_f32_pcm(path: Path, sample_rate: int, max_seconds: float) -> Any:
    try:
        import numpy as np  # noqa: PLC0415
    except ImportError as exc:
        raise ImportError(
            "Audio auto-sync requires 'numpy'. Install numpy or supply manual_delay_ms."
        ) from exc

    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-t",
            f"{float(max_seconds):.3f}",
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(int(sample_rate)),
            "-f",
            "f32le",
            "pipe:1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Failed to decode audio from {path.name} for sync analysis: {err}")
    return np.frombuffer(proc.stdout, dtype=np.float32)


def detect_audio_sync_offset(
    video_path: str | Path,
    external_audio_path: str | Path,
    *,
    sample_rate: int = 8000,
    max_analyze_sec: float = 90.0,
    check_pal_speedup: bool = True,
) -> AudioSyncReport:
    """Measure exact sync offset (ms) between a video's audio track and a studio FLAC/WAV."""
    v_path = Path(video_path)
    e_path = Path(external_audio_path)
    if not v_path.is_file() or v_path.stat().st_size == 0:
        raise FileNotFoundError(f"Video file missing or empty: {v_path}")
    if not e_path.is_file() or e_path.stat().st_size == 0:
        raise FileNotFoundError(f"External audio file missing or empty: {e_path}")

    v_pcm = _extract_mono_f32_pcm(v_path, sample_rate=sample_rate, max_seconds=max_analyze_sec)
    e_pcm = _extract_mono_f32_pcm(e_path, sample_rate=sample_rate, max_seconds=max_analyze_sec)
    return correlate_audio_arrays(
        v_pcm,
        e_pcm,
        sample_rate=sample_rate,
        check_pal_speedup=check_pal_speedup,
    )


def build_pal_tempo_filter(
    tempo_ratio: float,
    *,
    pitch_preserving: bool = True,
    sample_rate: int = 48000,
) -> str:
    """Return FFmpeg audio tempo filter for PAL 25 <-> 23.976 sync."""
    ratio = float(tempo_ratio)
    if not (0.5 <= ratio <= 2.0):
        raise ValueError(f"tempo_ratio must be in [0.5, 2.0], got {tempo_ratio!r}")
    if pitch_preserving:
        return f"atempo={ratio:.6f}"
    target_rate = int(round(sample_rate * ratio))
    return f"asetrate={target_rate},aresample={sample_rate}"


def sync_and_mux_studio_audio(
    video_path: str | Path,
    external_audio_path: str | Path,
    output_path: str | Path,
    *,
    auto_offset: bool = True,
    manual_delay_ms: float | None = None,
    fix_pal_speedup: bool = False,
    normalize_lufs: float | None = None,
    audio_codec: str = "aac",
    bitrate: str = "320k",
    pitch_preserving: bool = True,
    sample_rate: int = 48000,
) -> tuple[Path, AudioSyncReport | None]:
    """Sync and mux a lossless studio FLAC/WAV onto video with ``-c:v copy``.

    Supports automatic FFT cross-correlation sync, manual ms override, PAL 25<->23.976
    speed correction (``atempo`` or analog ``asetrate``), and optional 2-pass ``loudnorm``.
    """
    v_path = Path(video_path)
    e_path = Path(external_audio_path)
    dst = Path(output_path)

    if not v_path.is_file() or v_path.stat().st_size == 0:
        raise FileNotFoundError(f"Video file missing or empty: {v_path}")
    if not e_path.is_file() or e_path.stat().st_size == 0:
        raise FileNotFoundError(f"External audio file missing or empty: {e_path}")

    sync_report: AudioSyncReport | None = None
    if manual_delay_ms is not None:
        delay_ms = float(manual_delay_ms)
        tempo = PAL_SPEEDUP_RATIO if fix_pal_speedup else 1.0
    elif auto_offset:
        sync_report = detect_audio_sync_offset(
            v_path,
            e_path,
            check_pal_speedup=True,
        )
        delay_ms = sync_report.offset_ms
        if fix_pal_speedup:
            tempo = sync_report.recommended_tempo if sync_report.pal_speedup_suspected else PAL_SPEEDUP_RATIO
        else:
            tempo = sync_report.recommended_tempo if sync_report.pal_speedup_suspected else 1.0
    else:
        delay_ms = 0.0
        tempo = PAL_SPEEDUP_RATIO if fix_pal_speedup else 1.0

    af_chain: list[str] = []
    if abs(tempo - 1.0) > 1e-4:
        af_chain.append(
            build_pal_tempo_filter(
                tempo,
                pitch_preserving=pitch_preserving,
                sample_rate=sample_rate,
            )
        )

    if normalize_lufs is not None:
        stats = _measure_loudnorm_pass1(
            e_path,
            target_lufs=float(normalize_lufs),
            true_peak=-1.0,
            lra=11.0,
            prefix_filters=af_chain,
        )
        af_chain.append(
            build_loudnorm_pass2_filter(
                stats,
                target_lufs=float(normalize_lufs),
                true_peak=-1.0,
                lra=11.0,
            )
        )

    codec_eff = audio_codec.lower()
    if af_chain and codec_eff == "copy":
        # Audio filters require re-encoding; default to lossless FLAC if MKV else AAC 320k
        codec_eff = "flac" if dst.suffix.lower() == ".mkv" else "aac"

    dst.parent.mkdir(parents=True, exist_ok=True)
    is_mkv = dst.suffix.lower() == ".mkv"

    def _build_mux_cmd(out_file: Path, *, mkv_mode: bool) -> list[str]:
        cmd = ["ffmpeg", "-y", "-i", str(v_path)]
        if abs(delay_ms) >= 0.5:
            cmd.extend(["-itsoffset", f"{delay_ms / 1000.0:.4f}"])
        cmd.extend(["-i", str(e_path), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy"])
        if af_chain:
            cmd.extend(["-af", ",".join(af_chain), "-ar", str(int(sample_rate))])
        cmd.extend(["-c:a", codec_eff])
        if codec_eff not in ("copy", "flac", "pcm_s16le", "pcm_s24le", "alac"):
            cmd.extend(["-b:a", bitrate])
        cmd.append("-shortest")
        if not mkv_mode:
            cmd.extend(["-movflags", "+faststart"])
        cmd.append(str(out_file))
        return cmd

    try:
        run_cmd(_build_mux_cmd(dst, mkv_mode=is_mkv), label="Sync & Mux Studio Audio")
    except RuntimeError:
        if not is_mkv and codec_eff in ("copy", "flac", "pcm_s16le", "pcm_s24le"):
            dst.unlink(missing_ok=True)
            dst = dst.with_suffix(".mkv")
            run_cmd(_build_mux_cmd(dst, mkv_mode=True), label="Sync & Mux Studio Audio (MKV fallback)")
        else:
            raise

    probe_valid_video(dst, "Sync & Mux Studio Audio")
    return dst, sync_report


__all__ = [
    "FILM_GRAIN_OPTIONS",
    "PAL_SPEEDUP_RATIO",
    "PAL_SLOWDOWN_RATIO",
    "BROADCAST_LEVEL_MODES",
    "DENOISE_STRENGTH_OPTIONS",
    "DEBLOCK_OPTIONS",
    "MV_CLEANUP_PRESET_OPTIONS",
    "build_film_grain_filter",
    "build_cadence_4way_filter_complex",
    "create_cadence_diagnostic",
    "MvCleanupOptions",
    "MV_CLEANUP_PRESETS",
    "parse_delogo_rect",
    "resolve_mv_cleanup_options",
    "build_mv_cleanup_filtergraph",
    "apply_mv_cleanup",
    "generate_logo_grid_overlay",
    "BroadcastLevelsReport",
    "parse_signalstats_output",
    "analyze_broadcast_levels",
    "BlackInterval",
    "SlateDetectionReport",
    "parse_blackdetect_output",
    "detect_black_slate",
    "trim_dead_slate",
    "parse_loudnorm_json",
    "build_loudnorm_pass2_filter",
    "normalize_audio_loudness",
    "AudioSyncReport",
    "correlate_audio_arrays",
    "detect_audio_sync_offset",
    "build_pal_tempo_filter",
    "sync_and_mux_studio_audio",
]

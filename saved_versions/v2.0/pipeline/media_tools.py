"""Low-level media probing, source inspection, pre-processing, trimming, and comparison tools.

All functions use the Python standard library (plus FFmpeg/FFprobe subprocesses) and
lazy-import ``torch`` only where GPU cache cleanup is requested, so every helper can be
imported and unit-tested cleanly on Windows/Linux without PyTorch or CUDA installed.
"""

from __future__ import annotations

import gc
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

VIDEO_EXTENSIONS: tuple[str, ...] = (
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".webm",
    ".m4v",
    ".mpg",
    ".mpeg",
    ".vob",
    ".ts",
    ".m2ts",
    ".mts",
    ".wmv",
    ".flv",
)

BROWSER_FRIENDLY_AUDIO_CODECS: frozenset[str] = frozenset({"aac", "mp3", "opus", "vorbis"})
MP4_COPY_SAFE_AUDIO_CODECS: frozenset[str] = frozenset(
    {"aac", "mp3", "ac3", "eac3", "mp2", "alac"}
)

PREPROCESS_MODES: tuple[str, ...] = (
    "auto",
    "ivtc_tff",
    "ivtc_bff",
    "deinterlace_tff_2x",
    "deinterlace_bff_2x",
    "deinterlace_tff_1x",
    "deinterlace_bff_1x",
    "crop_square_only",
    "none",
)

_IDET_REPEATED_RE = re.compile(
    r"Repeated\s+Fields:\s*Neither:\s*(\d+)\s+Top:\s*(\d+)\s+Bottom:\s*(\d+)",
    re.IGNORECASE,
)
_IDET_SINGLE_RE = re.compile(
    r"Single\s+frame\s+detection:\s*TFF:\s*(\d+)\s+BFF:\s*(\d+)\s+"
    r"Progressive:\s*(\d+)\s+Undetermined:\s*(\d+)",
    re.IGNORECASE,
)
_IDET_MULTI_RE = re.compile(
    r"Multi\s+frame\s+detection:\s*TFF:\s*(\d+)\s+BFF:\s*(\d+)\s+"
    r"Progressive:\s*(\d+)\s+Undetermined:\s*(\d+)",
    re.IGNORECASE,
)
_CROPDETECT_RE = re.compile(r"crop=(\d+):(\d+):(\d+):(\d+)")
_MANUAL_CROP_RE = re.compile(r"^(?:crop=)?(\d+):(\d+):(\d+):(\d+)$")
_HMS_PARTS_RE = re.compile(
    r"^(?:(?P<h>\d+(?:\.\d+)?)h)?(?:(?P<m>\d+(?:\.\d+)?)m)?(?:(?P<s>\d+(?:\.\d+)?)s)?$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Structured Data Types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AudioStreamInfo:
    """Metadata for a single audio stream reported by ffprobe."""

    index: int
    codec_name: str
    channels: int = 0
    sample_rate: int = 0
    bit_rate: int | None = None
    language: str | None = None
    title: str | None = None


@dataclass(frozen=True)
class VideoProbe:
    """Structured ffprobe metadata for a media file."""

    path: str
    size_bytes: int
    width: int
    height: int
    sar_num: int = 1
    sar_den: int = 1
    dar: float = 0.0
    dar_str: str = ""
    fps_frac: Fraction = Fraction(24, 1)
    fps: float = 24.0
    r_fps_frac: Fraction = Fraction(24, 1)
    duration: float = 0.0
    nb_frames: int = 0
    pix_fmt: str = "unknown"
    color_space: str = "unknown"
    color_primaries: str = "unknown"
    color_transfer: str = "unknown"
    color_range: str = "unknown"
    field_order: str = "unknown"
    codec_name: str = "unknown"
    bit_rate: int | None = None
    audio_streams: tuple[AudioStreamInfo, ...] = ()

    @property
    def sar(self) -> float:
        return (self.sar_num / self.sar_den) if self.sar_den > 0 else 1.0

    @property
    def is_square_pixels(self) -> bool:
        return abs(self.sar - 1.0) <= 0.015

    @property
    def has_audio(self) -> bool:
        return len(self.audio_streams) > 0

    @property
    def audio_codec(self) -> str | None:
        return self.audio_streams[0].codec_name if self.audio_streams else None

    @property
    def display_width(self) -> int:
        return max(2, int(round(self.width * self.sar)))

    @property
    def display_height(self) -> int:
        return self.height

    @property
    def r_fps(self) -> float:
        return float(self.r_fps_frac)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size_bytes": self.size_bytes,
            "width": self.width,
            "height": self.height,
            "sar_num": self.sar_num,
            "sar_den": self.sar_den,
            "dar": round(self.dar, 5),
            "dar_str": self.dar_str,
            "fps": round(self.fps, 4),
            "fps_frac": f"{self.fps_frac.numerator}/{self.fps_frac.denominator}",
            "r_fps_frac": f"{self.r_fps_frac.numerator}/{self.r_fps_frac.denominator}",
            "duration": round(self.duration, 3),
            "nb_frames": self.nb_frames,
            "pix_fmt": self.pix_fmt,
            "color_space": self.color_space,
            "color_primaries": self.color_primaries,
            "color_transfer": self.color_transfer,
            "color_range": self.color_range,
            "field_order": self.field_order,
            "codec_name": self.codec_name,
            "bit_rate": self.bit_rate,
            "has_audio": self.has_audio,
            "audio_codec": self.audio_codec,
        }


@dataclass(frozen=True)
class IdetStats:
    """Aggregated counts parsed from FFmpeg's ``idet`` filter."""

    rep_neither: int = 0
    rep_top: int = 0
    rep_bottom: int = 0
    single_tff: int = 0
    single_bff: int = 0
    single_prog: int = 0
    single_und: int = 0
    multi_tff: int = 0
    multi_bff: int = 0
    multi_prog: int = 0
    multi_und: int = 0

    def merge(self, other: IdetStats) -> IdetStats:
        return IdetStats(
            rep_neither=self.rep_neither + other.rep_neither,
            rep_top=self.rep_top + other.rep_top,
            rep_bottom=self.rep_bottom + other.rep_bottom,
            single_tff=self.single_tff + other.single_tff,
            single_bff=self.single_bff + other.single_bff,
            single_prog=self.single_prog + other.single_prog,
            single_und=self.single_und + other.single_und,
            multi_tff=self.multi_tff + other.multi_tff,
            multi_bff=self.multi_bff + other.multi_bff,
            multi_prog=self.multi_prog + other.multi_prog,
            multi_und=self.multi_und + other.multi_und,
        )

    @property
    def repeated_fields_total(self) -> int:
        return self.rep_top + self.rep_bottom


@dataclass(frozen=True)
class CropRect:
    """FFmpeg crop rectangle ``crop=w:h:x:y``."""

    w: int
    h: int
    x: int
    y: int

    def as_ffmpeg_filter(self) -> str:
        return f"crop={self.w}:{self.h}:{self.x}:{self.y}"

    def as_str(self) -> str:
        return f"{self.w}:{self.h}:{self.x}:{self.y}"


@dataclass(frozen=True)
class SourceDiagnosis:
    """Complete source analysis produced by ``inspect_source_video``."""

    probe: VideoProbe
    idet: IdetStats
    pixel_geometry_verdict: str
    is_non_square_pixels: bool
    source_standard: str
    detected_crop: CropRect | None
    crop_needed: bool
    crop_kind: str
    square_width: int
    square_height: int
    active_dar: float
    aspect_label: str
    scan_type: str
    dominant_field_order: str
    output_fps_hint: float
    color_matrix_needs_709: bool
    color_source_matrix: str
    audio_browser_compat: bool
    audio_mp4_copy_compat: bool
    audio_compat_note: str
    needs_preprocess: bool
    recommended_preprocess_mode: str
    recommended_target_res: str
    recommended_target_res_1080p: str
    warnings: tuple[str, ...] = ()
    report: str = ""


# ---------------------------------------------------------------------------
# Low-Level Shared Helpers
# ---------------------------------------------------------------------------


def fmt_duration(seconds: float) -> str:
    """Format seconds as ``MM:SS`` or ``HH:MM:SS``."""
    total = max(0, int(round(seconds)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def format_bytes(num_bytes: int | float) -> str:
    """Format a byte count cleanly (B / KiB / MiB / GiB)."""
    val = float(max(0, num_bytes))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TiB"


def get_disk_usage_gb(path: str | Path = "/content") -> tuple[float, float]:
    """Return ``(free_gib, total_gib)`` for the filesystem hosting ``path``."""
    target = Path(path)
    if not target.exists():
        target = Path.cwd()
    usage = shutil.disk_usage(target)
    return usage.free / (1024 ** 3), usage.total / (1024 ** 3)


def print_disk_status(prefix: str = "", path: str | Path = "/content") -> None:
    """Print free / total disk capacity for ``path``."""
    free_gb, total_gb = get_disk_usage_gb(path)
    tag = f"{prefix} " if prefix else ""
    print(f"{tag}[Disk {path}] Free: {free_gb:.1f} GiB / {total_gb:.1f} GiB")


def parse_timestamp_seconds(value: str | int | float | None) -> float:
    """Parse flexible timestamp formats into non-negative seconds.

    Supported inputs: ``None`` / ``""`` -> ``0.0``, numeric seconds (``45``, ``12.5``,
    ``"45s"``), ``MM:SS`` / ``HH:MM:SS(.ms)`` (``"1:30"``, ``"00:01:30.5"``), or
    compact unit strings (``"1m30s"``, ``"1h2m3s"``).
    """
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise ValueError(f"Invalid timestamp (boolean): {value!r}")
    if isinstance(value, (int, float)):
        secs = float(value)
        if not math.isfinite(secs) or secs < 0:
            raise ValueError(f"Timestamp must be a finite non-negative number, got {value!r}")
        return secs

    raw = str(value).strip()
    if not raw:
        return 0.0

    # Plain float/int string (optionally ending in 's')
    plain = raw[:-1].strip() if raw.lower().endswith("s") and ":" not in raw else raw
    try:
        secs = float(plain)
    except ValueError:
        secs = -1.0
    else:
        if not math.isfinite(secs) or secs < 0:
            raise ValueError(f"Timestamp must be >= 0, got {value!r}")
        return secs

    # Colon-separated MM:SS or HH:MM:SS(.ms)
    if ":" in raw:
        parts = raw.split(":")
        if len(parts) not in (2, 3):
            raise ValueError(f"Invalid colon timestamp format: {value!r}")
        try:
            nums = [float(p) for p in parts]
        except ValueError as exc:
            raise ValueError(f"Invalid numeric field in timestamp: {value!r}") from exc
        if any(not math.isfinite(n) or n < 0 for n in nums):
            raise ValueError(f"Negative or invalid field in timestamp: {value!r}")
        if len(nums) == 2:
            return nums[0] * 60.0 + nums[1]
        return nums[0] * 3600.0 + nums[1] * 60.0 + nums[2]

    # Unit-suffix format e.g. "1m30s", "1h2m3.5s"
    m = _HMS_PARTS_RE.match(raw)
    if m and any(m.group(k) is not None for k in ("h", "m", "s")):
        h = float(m.group("h") or 0.0)
        mins = float(m.group("m") or 0.0)
        s = float(m.group("s") or 0.0)
        return h * 3600.0 + mins * 60.0 + s

    raise ValueError(
        f"Unrecognized timestamp {value!r}. Expected seconds (e.g. '45'), "
        "'MM:SS' (e.g. '1:30'), 'HH:MM:SS', or '1m30s'."
    )


def run_cmd(
    cmd: list[str | Path],
    *,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    label: str = "command",
    quiet: bool = False,
    capture_all: bool = False,
) -> str:
    """Execute a subprocess with live output streaming and loud failure reporting."""
    str_cmd = [str(x) for x in cmd]
    cmd_str = " ".join(shlex.quote(x) for x in str_cmd)
    if not quiet:
        print(f"  $ {cmd_str}")
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)

    proc = subprocess.Popen(
        str_cmd,
        cwd=str(cwd) if cwd else None,
        env=merged_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        errors="replace",
    )
    lines: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        if not quiet:
            sys.stdout.write(line)
            sys.stdout.flush()
        lines.append(line.rstrip("\n"))
        if not capture_all and len(lines) > 80:
            lines.pop(0)
    rc = proc.wait()
    if rc != 0:
        snippet = "\n".join(lines[-30:])
        raise RuntimeError(
            f"[{label}] FAILED (exit code {rc}).\n"
            f"Command: {cmd_str}\n"
            f"--- Last output lines ---\n{snippet}"
        )
    return "\n".join(lines)


def _parse_ratio_pair(raw: str | None) -> tuple[int, int] | None:
    if not raw or raw in ("0:1", "0:0", "N/A", "unknown"):
        return None
    sep = ":" if ":" in raw else ("/" if "/" in raw else None)
    if not sep:
        return None
    left, right = raw.split(sep, 1)
    try:
        num = int(left.strip())
        den = int(right.strip())
    except ValueError:
        return None
    if num <= 0 or den <= 0:
        return None
    return num, den


def _parse_fraction_fps(raw: str | None) -> Fraction | None:
    if not raw or raw in ("0/0", "0/1", "N/A", "unknown"):
        return None
    try:
        frac = Fraction(raw)
    except (ValueError, ZeroDivisionError):
        return None
    return frac if frac > 0 else None


def parse_ffprobe_json(
    data: dict[str, Any],
    path: str | Path = "",
    size_bytes: int = 0,
) -> VideoProbe:
    """Parse raw ``ffprobe -print_format json`` dict into a ``VideoProbe``."""
    streams = data.get("streams", []) or []
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams_raw = [s for s in streams if s.get("codec_type") == "audio"]
    if not v_streams:
        raise RuntimeError(f"No video stream found in {path or '<ffprobe data>'}")

    # Prefer non-attached-pic video stream (skip embedded MP3/MKV cover art)
    vs = next(
        (
            s
            for s in v_streams
            if not (s.get("disposition", {}) or {}).get("attached_pic")
        ),
        v_streams[0],
    )

    width = int(vs.get("width") or 0)
    height = int(vs.get("height") or 0)

    sar_pair = _parse_ratio_pair(vs.get("sample_aspect_ratio"))
    dar_str = str(vs.get("display_aspect_ratio") or "")
    dar_pair = _parse_ratio_pair(dar_str)

    if sar_pair is not None:
        sar_num, sar_den = sar_pair
    elif dar_pair is not None and width > 0 and height > 0:
        inferred = Fraction(dar_pair[0] * height, dar_pair[1] * width)
        sar_num, sar_den = inferred.numerator, inferred.denominator
    else:
        sar_num, sar_den = 1, 1

    if width > 0 and height > 0:
        dar = (width * (sar_num / sar_den)) / height
        if not dar_str or dar_str in ("0:1", "N/A"):
            dar_frac = Fraction(width * sar_num, height * sar_den).limit_denominator(100)
            dar_str = f"{dar_frac.numerator}:{dar_frac.denominator}"
    elif dar_pair is not None:
        dar = dar_pair[0] / dar_pair[1]
    else:
        dar = 0.0

    avg_fps = _parse_fraction_fps(vs.get("avg_frame_rate"))
    r_fps = _parse_fraction_fps(vs.get("r_frame_rate"))
    fps_frac = avg_fps or r_fps or Fraction(24, 1)
    r_fps_frac = r_fps or fps_frac

    fmt = data.get("format", {}) or {}
    duration_raw = vs.get("duration") or fmt.get("duration") or "0"
    try:
        duration = float(duration_raw)
    except (TypeError, ValueError):
        duration = 0.0
    if not math.isfinite(duration) or duration < 0:
        duration = 0.0

    nb_frames_raw = vs.get("nb_frames")
    if nb_frames_raw is not None and str(nb_frames_raw).isdigit():
        nb_frames = int(nb_frames_raw)
    else:
        nb_frames = max(0, int(round(duration * float(fps_frac))))

    bit_rate_raw = vs.get("bit_rate") or fmt.get("bit_rate")
    try:
        bit_rate = int(bit_rate_raw) if bit_rate_raw is not None else None
    except (TypeError, ValueError):
        bit_rate = None

    if size_bytes <= 0:
        fmt_size = fmt.get("size")
        try:
            size_bytes = int(fmt_size) if fmt_size is not None else 0
        except (TypeError, ValueError):
            size_bytes = 0

    audio_streams: list[AudioStreamInfo] = []
    for idx, a_s in enumerate(a_streams_raw):
        tags = a_s.get("tags", {}) or {}
        try:
            sr = int(a_s.get("sample_rate") or 0)
        except (TypeError, ValueError):
            sr = 0
        try:
            abr = int(a_s.get("bit_rate")) if a_s.get("bit_rate") is not None else None
        except (TypeError, ValueError):
            abr = None
        audio_streams.append(
            AudioStreamInfo(
                index=int(a_s.get("index", idx)),
                codec_name=str(a_s.get("codec_name") or "unknown").lower(),
                channels=int(a_s.get("channels") or 0),
                sample_rate=sr,
                bit_rate=abr,
                language=tags.get("language"),
                title=tags.get("title"),
            )
        )

    return VideoProbe(
        path=str(path),
        size_bytes=size_bytes,
        width=width,
        height=height,
        sar_num=sar_num,
        sar_den=sar_den,
        dar=dar,
        dar_str=dar_str,
        fps_frac=fps_frac,
        fps=float(fps_frac),
        r_fps_frac=r_fps_frac,
        duration=duration,
        nb_frames=nb_frames,
        pix_fmt=str(vs.get("pix_fmt") or "unknown"),
        color_space=str(vs.get("color_space") or "unknown").lower(),
        color_primaries=str(vs.get("color_primaries") or "unknown").lower(),
        color_transfer=str(vs.get("color_transfer") or "unknown").lower(),
        color_range=str(vs.get("color_range") or "unknown").lower(),
        field_order=str(vs.get("field_order") or "unknown").lower(),
        codec_name=str(vs.get("codec_name") or "unknown").lower(),
        bit_rate=bit_rate,
        audio_streams=tuple(audio_streams),
    )


def ffprobe_video(path: str | Path) -> VideoProbe:
    """Inspect video and audio streams via ``ffprobe`` and return a ``VideoProbe``."""
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        raise FileNotFoundError(f"Video file missing or empty: {p}")
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(p),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {p}: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    return parse_ffprobe_json(data, path=p, size_bytes=p.stat().st_size)


def probe_valid_video(
    path: str | Path,
    stage_name: str = "video",
    *,
    expected_w: int | None = None,
    expected_h: int | None = None,
    raise_on_error: bool = True,
) -> VideoProbe | None:
    """Verify a file is a valid, non-empty video matching optional expected dimensions."""
    try:
        info = ffprobe_video(path)
        if info.size_bytes <= 0:
            raise RuntimeError(f"{stage_name}: output file is 0 bytes ({path})")
        if info.width <= 0 or info.height <= 0:
            raise RuntimeError(f"{stage_name}: invalid dimensions in {path}")
        if info.duration <= 0 and info.nb_frames <= 0:
            raise RuntimeError(f"{stage_name}: output has 0 frames/duration ({path})")
        if expected_w is not None and info.width != expected_w:
            raise RuntimeError(
                f"{stage_name}: expected width {expected_w}, got {info.width} ({path})"
            )
        if expected_h is not None and info.height != expected_h:
            raise RuntimeError(
                f"{stage_name}: expected height {expected_h}, got {info.height} ({path})"
            )
        return info
    except Exception as exc:
        if raise_on_error:
            raise RuntimeError(f"[{stage_name}] Validation failed: {exc}") from exc
        return None


def atomic_copy_to_drive(src_local: str | Path, dst_drive: str | Path) -> Path:
    """Copy a verified local file to Drive atomically via a ``.part`` staging file."""
    src_path = Path(src_local)
    dst_path = Path(dst_drive)
    if not src_path.is_file() or src_path.stat().st_size == 0:
        raise FileNotFoundError(f"Source file missing or empty: {src_path}")
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dst_path.with_name(dst_path.name + ".part")
    if part_path.exists():
        part_path.unlink()
    shutil.copy2(src_path, part_path)
    src_size = src_path.stat().st_size
    part_size = part_path.stat().st_size
    if part_size != src_size or part_size == 0:
        part_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Drive copy size mismatch for {dst_path.name}: "
            f"local={src_size} bytes vs drive_part={part_size} bytes"
        )
    os.replace(part_path, dst_path)
    return dst_path


def free_gpu_memory() -> None:
    """Run Python GC and release cached CUDA memory if PyTorch + CUDA are available."""
    gc.collect()
    try:
        import torch  # noqa: PLC0415
    except ImportError:
        return
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            if hasattr(torch.cuda, "ipc_collect"):
                torch.cuda.ipc_collect()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Source Inspector ("720x480 Debacle" Analyzer)
# ---------------------------------------------------------------------------


def _round_even(value: float, minimum: int = 2) -> int:
    return max(minimum, int(round(value / 2.0)) * 2)


def parse_idet_output(stderr_text: str) -> IdetStats:
    """Parse FFmpeg ``idet`` summary lines from stderr into ``IdetStats``."""
    rep_matches = _IDET_REPEATED_RE.findall(stderr_text)
    single_matches = _IDET_SINGLE_RE.findall(stderr_text)
    multi_matches = _IDET_MULTI_RE.findall(stderr_text)

    # Take the final summary lines emitted for this ffmpeg invocation
    rep_n, rep_t, rep_b = (int(x) for x in rep_matches[-1]) if rep_matches else (0, 0, 0)
    s_tff, s_bff, s_p, s_u = (
        (int(x) for x in single_matches[-1]) if single_matches else (0, 0, 0, 0)
    )
    m_tff, m_bff, m_p, m_u = (
        (int(x) for x in multi_matches[-1]) if multi_matches else (0, 0, 0, 0)
    )
    return IdetStats(
        rep_neither=rep_n,
        rep_top=rep_t,
        rep_bottom=rep_b,
        single_tff=s_tff,
        single_bff=s_bff,
        single_prog=s_p,
        single_und=s_u,
        multi_tff=m_tff,
        multi_bff=m_bff,
        multi_prog=m_p,
        multi_und=m_u,
    )


def parse_cropdetect_output(stderr_text: str, src_w: int, src_h: int) -> list[CropRect]:
    """Extract valid non-degenerate ``crop=w:h:x:y`` samples from FFmpeg stderr."""
    rects: list[CropRect] = []
    min_w = max(16, int(src_w * 0.4))
    min_h = max(16, int(src_h * 0.4))
    for w_s, h_s, x_s, y_s in _CROPDETECT_RE.findall(stderr_text):
        w, h, x, y = int(w_s), int(h_s), int(x_s), int(y_s)
        if w < min_w or h < min_h:
            continue
        if x < 0 or y < 0 or x + w > src_w or y + h > src_h:
            continue
        rects.append(CropRect(w=w, h=h, x=x, y=y))
    return rects


def parse_manual_crop(crop_spec: str, src_w: int | None = None, src_h: int | None = None) -> CropRect:
    """Validate and parse a manual crop string like ``'704:480:10:0'`` or ``'crop=704:480:10:0'``."""
    raw = crop_spec.strip()
    m = _MANUAL_CROP_RE.match(raw)
    if not m:
        raise ValueError(
            f"Invalid MANUAL_CROP {crop_spec!r}. Expected 'W:H:X:Y' (e.g. '704:480:10:0')."
        )
    w, h, x, y = (int(g) for g in m.groups())
    if w <= 0 or h <= 0:
        raise ValueError(f"Crop width and height must be positive, got {crop_spec!r}")
    if src_w is not None and x + w > src_w:
        raise ValueError(f"Crop {crop_spec!r} exceeds source width {src_w}")
    if src_h is not None and y + h > src_h:
        raise ValueError(f"Crop {crop_spec!r} exceeds source height {src_h}")
    return CropRect(w=w, h=h, x=x, y=y)


def _aggregate_crop_samples(
    samples: list[CropRect],
    src_w: int,
    src_h: int,
) -> CropRect | None:
    """Safely aggregate cropdetect samples without cropping away active picture content."""
    if not samples:
        return None
    counts = Counter(samples)
    top_rect, top_count = counts.most_common(1)[0]
    if top_count / len(samples) >= 0.70:
        return top_rect

    # Conservative 95% outer bounding box so dark fades don't eat into active picture
    xs = sorted(r.x for r in samples)
    ys = sorted(r.y for r in samples)
    x2s = sorted(r.x + r.w for r in samples)
    y2s = sorted(r.y + r.h for r in samples)
    lo_idx = max(0, int(len(samples) * 0.05))
    hi_idx = min(len(samples) - 1, int(math.ceil(len(samples) * 0.95)) - 1)

    x = (xs[lo_idx] // 2) * 2
    y = (ys[lo_idx] // 2) * 2
    x2 = min(src_w, ((x2s[hi_idx] + 1) // 2) * 2)
    y2 = min(src_h, ((y2s[hi_idx] + 1) // 2) * 2)
    w = max(2, ((x2 - x) // 2) * 2)
    h = max(2, ((y2 - y) // 2) * 2)
    if x + w > src_w:
        w = ((src_w - x) // 2) * 2
    if y + h > src_h:
        h = ((src_h - y) // 2) * 2
    return CropRect(w=w, h=h, x=x, y=y)


def _classify_scan_type(probe: VideoProbe, idet: IdetStats) -> tuple[str, str, float]:
    """Classify scan type, dominant field order, and expected progressive FPS."""
    multi_classified = idet.multi_tff + idet.multi_bff + idet.multi_prog
    single_classified = idet.single_tff + idet.single_bff + idet.single_prog

    if multi_classified > 0:
        tff, bff, prog = idet.multi_tff, idet.multi_bff, idet.multi_prog
        classified = multi_classified
    else:
        tff, bff, prog = idet.single_tff, idet.single_bff, idet.single_prog
        classified = single_classified

    interlaced = tff + bff
    interlaced_ratio = (interlaced / classified) if classified > 0 else 0.0

    rep_fields = idet.rep_top + idet.rep_bottom
    rep_denom = (idet.rep_neither + rep_fields) if (idet.rep_neither + rep_fields) > 0 else classified
    rep_ratio = (rep_fields / rep_denom) if rep_denom > 0 else 0.0

    # Determine dominant field parity
    if tff > bff:
        parity = "tff"
    elif bff > tff:
        parity = "bff"
    elif probe.field_order in ("bb", "bt"):
        parity = "bff"
    elif probe.field_order in ("tt", "tb"):
        parity = "tff"
    else:
        parity = "tff"

    is_ntsc_30 = 28.5 <= probe.fps <= 30.5
    is_film_24 = 23.4 <= probe.fps <= 24.5

    # Soft telecine: ~23.976 avg fps with 29.97 r_frame_rate or interlaced container flags, low actual combing
    if is_film_24 and (probe.r_fps >= 28.5 or probe.field_order in ("tt", "bb", "tb", "bt")):
        if interlaced_ratio < 0.20:
            return "soft_telecine", parity, probe.fps

    # Hard 3:2 telecine (NTSC 29.97i with repeated Top+Bottom fields from 3:2 pulldown)
    if is_ntsc_30 and (interlaced_ratio >= 0.15 or interlaced >= 10):
        both_fields = idet.rep_top > 0 and idet.rep_bottom > 0
        balance = (
            min(idet.rep_top, idet.rep_bottom) / max(idet.rep_top, idet.rep_bottom)
            if both_fields
            else 0.0
        )
        if rep_fields >= 8 and rep_ratio >= 0.08 and (not both_fields or balance >= 0.15):
            if both_fields or rep_ratio >= 0.12:
                return "hard_telecine", parity, 24000.0 / 1001.0
        if rep_fields >= 4 and rep_ratio >= 0.03:
            return "hybrid_telecine", parity, 24000.0 / 1001.0

    # True interlaced video (29.97i -> 59.94p, 25i -> 50p, etc.)
    if interlaced_ratio >= 0.20 or (
        classified == 0 and probe.field_order in ("tt", "tb", "bb", "bt")
    ):
        scan = "interlaced_bff" if parity == "bff" else "interlaced_tff"
        return scan, parity, probe.fps * 2.0

    # Check single-frame fallback if multi-frame missed brief combing on pure interlaced flags
    if single_classified > 0 and (idet.single_tff + idet.single_bff) / single_classified >= 0.35:
        s_parity = "bff" if idet.single_bff > idet.single_tff else "tff"
        if is_ntsc_30 and rep_fields >= 8 and rep_ratio >= 0.08:
            return "hard_telecine", s_parity, 24000.0 / 1001.0
        scan = "interlaced_bff" if s_parity == "bff" else "interlaced_tff"
        return scan, s_parity, probe.fps * 2.0

    return "progressive", "progressive", probe.fps


def diagnose_source(
    probe: VideoProbe,
    idet: IdetStats,
    crop_samples: list[CropRect],
) -> SourceDiagnosis:
    """Pure diagnosis engine combining ``VideoProbe``, ``IdetStats``, and ``cropdetect`` samples."""
    src_w, src_h = probe.width, probe.height
    warnings: list[str] = []

    # 1. Scan type / interlacing / telecine classification
    scan_type, dominant_field_order, output_fps_hint = _classify_scan_type(probe, idet)

    # 2. Crop aggregation + broadcast 640x486 handling
    detected_crop = _aggregate_crop_samples(crop_samples, src_w, src_h)
    is_broadcast_486 = src_h == 486 and src_w in (640, 704, 720)

    if detected_crop is not None:
        dx = src_w - detected_crop.w
        dy = src_h - detected_crop.h
        crop_needed = (dx >= 4) or (dy >= 4)
        if not crop_needed:
            detected_crop = None
    else:
        crop_needed = False

    if is_broadcast_486 and (detected_crop is None or detected_crop.h > 480):
        # NTSC D1 640x486 / 720x486 broadcast MOV has 6 extra vertical blanking/overscan lines
        crop_w = detected_crop.w if detected_crop is not None else src_w
        crop_x = detected_crop.x if detected_crop is not None else 0
        detected_crop = CropRect(w=crop_w, h=480, x=crop_x, y=2)
        crop_needed = True

    active_w = detected_crop.w if detected_crop is not None else src_w
    active_h = detected_crop.h if detected_crop is not None else src_h

    # 3. Identify source video standard & non-square pixel geometry ("720x480 debacle")
    is_ntsc_dvd = src_w in (704, 720) and src_h in (480, 486)
    is_pal_dvd = src_w in (704, 720) and src_h == 576
    is_non_square = not probe.is_square_pixels

    # Determine uncropped DAR and active post-crop DAR
    uncropped_dar = probe.dar if probe.dar > 0 else (src_w / max(1, src_h))
    raw_active_dar = (active_w * probe.sar) / max(1, active_h)

    # Classify crop kind (overscan vs letterbox vs pillarbox)
    dx_total = src_w - active_w
    dy_total = src_h - active_h
    if not crop_needed:
        crop_kind = "none"
    elif dy_total >= 24 and raw_active_dar >= 1.55 and uncropped_dar < 1.50:
        crop_kind = "letterbox+overscan" if dx_total >= 6 else "letterbox"
    elif dx_total >= 40 and raw_active_dar <= 1.45 and uncropped_dar > 1.55:
        crop_kind = "pillarbox"
    else:
        crop_kind = "overscan"

    # Compute exact square-pixel output dimensions & human verdict
    is_4_3_uncropped = 1.25 <= uncropped_dar <= 1.42
    is_16_9_uncropped = 1.68 <= uncropped_dar <= 1.88

    if is_broadcast_486 and src_w == 640:
        source_standard = "NTSC D1 Broadcast 640x486"
        if crop_kind.startswith("letterbox"):
            square_w = _round_even(active_w * probe.sar)
            square_h = _round_even(active_h)
            pixel_verdict = (
                f"Broadcast 640x486 with letterbox bars -> crop {detected_crop.as_str()} "
                f"to {square_w}x{square_h} square pixels"
            )
        else:
            square_w, square_h = 640, 480
            pixel_verdict = (
                "Broadcast 640x486 (6 extra NTSC D1 vertical blanking lines) -> "
                "crop to exact 640x480 4:3 square pixels"
            )
    elif is_ntsc_dvd:
        if is_16_9_uncropped:
            source_standard = "NTSC DVD Anamorphic 16:9 (720x480)"
            if crop_kind in ("none", "overscan") and active_h >= 472 and active_w >= 696:
                square_w, square_h = 854, 480
            else:
                square_w = _round_even(active_w * probe.sar)
                square_h = _round_even(active_h)
            pixel_verdict = (
                f"Non-square anamorphic 16:9 NTSC DVD ({src_w}x{src_h}, "
                f"SAR {probe.sar_num}:{probe.sar_den}) -> scale to {square_w}x{square_h} square pixels"
            )
            is_non_square = True
        elif is_4_3_uncropped or (src_w == 720 and src_h == 480 and abs(probe.sar - 1.0) <= 0.015):
            source_standard = "NTSC DVD 4:3 (720x480)"
            if crop_kind.startswith("letterbox"):
                # Letterboxed widescreen inside 4:3 NTSC DVD
                eff_sar = probe.sar if not probe.is_square_pixels else (8.0 / 9.0)
                if active_w == 704 and abs(eff_sar - 8.0 / 9.0) < 0.02:
                    # 704 active pixels in ITU-601 correspond to 640 square px
                    square_w = 640
                else:
                    square_w = _round_even(active_w * eff_sar)
                square_h = _round_even(active_h)
                pixel_verdict = (
                    f"Letterboxed widescreen inside 4:3 NTSC DVD ({src_w}x{src_h}, "
                    f"SAR {probe.sar_num}:{probe.sar_den}) -> crop black bars & scale to "
                    f"{square_w}x{square_h} square pixels"
                )
                is_non_square = True
            else:
                square_w, square_h = 640, 480
                if probe.is_square_pixels:
                    pixel_verdict = (
                        f"NTSC 720x480 stored with missing/1:1 SAR (classic DVD 3:2 stretch) -> "
                        f"normalize to 640x480 (4:3) square pixels"
                    )
                    is_non_square = True
                else:
                    pixel_verdict = (
                        f"Non-square 4:3 NTSC DVD ({src_w}x{src_h}, "
                        f"SAR {probe.sar_num}:{probe.sar_den}) -> normalize to 640x480 square pixels"
                    )
                    is_non_square = True
        else:
            source_standard = f"NTSC SD ({src_w}x{src_h})"
            square_w = _round_even(active_w * probe.sar)
            square_h = _round_even(active_h)
            pixel_verdict = (
                f"SD {src_w}x{src_h} (SAR {probe.sar_num}:{probe.sar_den}) -> "
                f"{square_w}x{square_h} square pixels"
            )
    elif is_pal_dvd:
        if is_16_9_uncropped:
            source_standard = "PAL DVD Anamorphic 16:9 (720x576)"
            if crop_kind in ("none", "overscan") and active_h >= 568 and active_w >= 696:
                square_w, square_h = 1024, 576
            else:
                square_w = _round_even(active_w * probe.sar)
                square_h = _round_even(active_h)
            pixel_verdict = (
                f"Non-square anamorphic 16:9 PAL DVD ({src_w}x{src_h}, "
                f"SAR {probe.sar_num}:{probe.sar_den}) -> scale to {square_w}x{square_h} square pixels"
            )
            is_non_square = True
        elif is_4_3_uncropped or probe.is_square_pixels:
            source_standard = "PAL DVD 4:3 (720x576)"
            if crop_kind.startswith("letterbox"):
                eff_sar = probe.sar if not probe.is_square_pixels else (16.0 / 15.0)
                square_w = 768 if active_w in (704, 720) else _round_even(active_w * eff_sar)
                square_h = _round_even(active_h)
                pixel_verdict = (
                    f"Letterboxed widescreen inside 4:3 PAL DVD ({src_w}x{src_h}) -> "
                    f"crop black bars & scale to {square_w}x{square_h} square pixels"
                )
            else:
                square_w, square_h = 768, 576
                pixel_verdict = (
                    f"Non-square 4:3 PAL DVD ({src_w}x{src_h}, "
                    f"SAR {probe.sar_num}:{probe.sar_den}) -> normalize to 768x576 square pixels"
                )
            is_non_square = True
        else:
            source_standard = f"PAL SD ({src_w}x{src_h})"
            square_w = _round_even(active_w * probe.sar)
            square_h = _round_even(active_h)
            pixel_verdict = (
                f"PAL SD {src_w}x{src_h} (SAR {probe.sar_num}:{probe.sar_den}) -> "
                f"{square_w}x{square_h} square pixels"
            )
    else:
        source_standard = (
            f"HD/4K ({src_w}x{src_h})" if src_h >= 720 else f"Standard ({src_w}x{src_h})"
        )
        square_w = _round_even(active_w * probe.sar)
        square_h = _round_even(active_h)
        if is_non_square:
            pixel_verdict = (
                f"Non-square pixels ({src_w}x{src_h}, SAR {probe.sar_num}:{probe.sar_den}) -> "
                f"normalize to {square_w}x{square_h} square pixels"
            )
        elif crop_needed:
            pixel_verdict = (
                f"Square pixels ({src_w}x{src_h}) with {crop_kind} bars -> "
                f"crop to {square_w}x{square_h}"
            )
        else:
            pixel_verdict = f"Clean square pixels ({src_w}x{src_h}, SAR 1:1) — no geometry fix needed"

    active_dar = square_w / max(1, square_h)

    # 4. Recommended aspect label & target resolution
    if abs(active_dar - (4.0 / 3.0)) / (4.0 / 3.0) <= 0.045:
        aspect_label = "4:3"
        rec_4k = "4K_4:3"
        rec_1080p = "1080p_4:3"
    elif abs(active_dar - (16.0 / 9.0)) / (16.0 / 9.0) <= 0.045:
        aspect_label = "16:9"
        rec_4k = "4K"
        rec_1080p = "1080p"
    else:
        aspect_label = f"{active_dar:.2f}:1"
        rec_4k = "auto_4K"
        rec_1080p = "auto_1080p"

    # 5. Color matrix analysis (Rec.601 SD -> Rec.709 HD/4K)
    is_sd = src_h <= 576 and src_w <= 768
    if probe.color_space in ("bt470bg",):
        color_matrix_needs_709 = True
        color_source_matrix = "bt470bg"
    elif probe.color_space in ("smpte170m", "fcc"):
        color_matrix_needs_709 = True
        color_source_matrix = "smpte170m"
    elif is_sd and probe.color_space in ("unknown", "", "unspecified", "reserved"):
        color_matrix_needs_709 = True
        color_source_matrix = "bt470bg" if is_pal_dvd or src_h == 576 else "smpte170m"
    else:
        color_matrix_needs_709 = False
        color_source_matrix = probe.color_space if probe.color_space != "unknown" else "bt709"

    # 6. Audio compatibility analysis
    if not probe.has_audio:
        audio_browser_compat = True
        audio_mp4_copy_compat = True
        audio_compat_note = "No audio track (video-only)"
    else:
        acodec = probe.audio_codec or "unknown"
        audio_browser_compat = acodec in BROWSER_FRIENDLY_AUDIO_CODECS
        audio_mp4_copy_compat = acodec in MP4_COPY_SAFE_AUDIO_CODECS
        if audio_browser_compat:
            audio_compat_note = f"{acodec.upper()} — browser & MP4 compatible"
        elif audio_mp4_copy_compat:
            audio_compat_note = (
                f"{acodec.upper()} — copies into MP4/MKV, but silent in Chrome/Drive web preview "
                "(use AUDIO_MODE='aac_256k' or Tool 3 for browser playback)"
            )
            warnings.append(
                f"Audio codec '{acodec}' may have no sound in browser/Drive previews; "
                "use AUDIO_MODE='aac_256k' or keep 'copy_original' for VLC/Plex."
            )
        else:
            audio_compat_note = (
                f"{acodec.upper()} — incompatible with MP4 stream-copy; pipeline will auto-fallback "
                "to .mkv container (or pick AUDIO_MODE='aac_320k' for MP4)."
            )
            warnings.append(
                f"Audio codec '{acodec}' cannot be stream-copied into MP4; "
                "automatic .mkv fallback will preserve it losslessly."
            )

    # 7. Recommended pre-processing mode
    if scan_type in ("hard_telecine", "hybrid_telecine"):
        rec_mode = "ivtc_bff" if dominant_field_order == "bff" else "ivtc_tff"
    elif scan_type == "interlaced_tff":
        rec_mode = "deinterlace_tff_2x"
    elif scan_type == "interlaced_bff":
        rec_mode = "deinterlace_bff_2x"
    elif is_non_square or crop_needed or is_broadcast_486:
        rec_mode = "crop_square_only"
    else:
        rec_mode = "none"

    needs_preprocess = rec_mode != "none"

    if scan_type == "hard_telecine":
        warnings.append(
            "Hard 3:2 telecine detected (29.97i -> 23.976p). Run IVTC BEFORE upscaling — "
            "do NOT use plain bob deinterlacing (bwdif 2x), which causes 3:2 judder!"
        )
    elif scan_type == "hybrid_telecine":
        warnings.append(
            "Hybrid telecine detected. Adaptive IVTC (fieldmatch + bwdif fallback + decimate) "
            "is recommended to restore 23.976p cleanly."
        )
    if aspect_label == "4:3":
        warnings.append(
            "4:3 aspect ratio detected. Use TARGET_RES='auto_4K' or '4K_4:3' ('auto_1080p'/'1080p_4:3') "
            "so FlashVSR+ does NOT center-crop the top & bottom of your 4:3 frame!"
        )
    if color_matrix_needs_709:
        warnings.append(
            f"SD Rec.601 color matrix ({color_source_matrix}) detected. Enable Rec.601->Rec.709 "
            "conversion when upscaling to HD/4K to prevent subtle skin-tone/green color shifts."
        )

    # Build human-readable report
    crop_desc = (
        f"{detected_crop.as_ffmpeg_filter()} ({crop_kind})"
        if detected_crop is not None
        else "None needed"
    )
    scan_labels = {
        "progressive": "Progressive (clean frames)",
        "hard_telecine": f"Hard 3:2 Telecine ({dominant_field_order.upper()}, 29.97i -> 23.976p)",
        "soft_telecine": "Soft Telecine (MPEG-2 RFF flags, decodes as 23.976p)",
        "hybrid_telecine": f"Hybrid Telecine ({dominant_field_order.upper()}, adaptive IVTC)",
        "interlaced_tff": "True Interlaced (TFF -> 2x bob deinterlace)",
        "interlaced_bff": "True Interlaced (BFF -> 2x bob deinterlace)",
    }
    lines = [
        "=" * 72,
        "SOURCE VIDEO DIAGNOSIS (720x480 / TELECINE / CROP / COLOR ANALYZER)",
        "=" * 72,
        f"File               : {Path(probe.path).name} ({format_bytes(probe.size_bytes)})",
        f"Stream             : {probe.width}x{probe.height} | SAR {probe.sar_num}:{probe.sar_den} "
        f"| DAR {probe.dar_str} ({probe.dar:.3f}) | {probe.codec_name} ({probe.pix_fmt})",
        f"Frame Rate / Len   : {probe.fps:.4f} fps ({probe.fps_frac}) | "
        f"{fmt_duration(probe.duration)} (~{probe.nb_frames} frames)",
        f"Source Standard    : {source_standard}",
        f"Pixel Geometry     : {pixel_verdict}",
        f"Crop / Overscan    : {crop_desc}",
        f"Square Output Size : {square_w}x{square_h} (aspect {aspect_label})",
        f"Scan Type          : {scan_labels.get(scan_type, scan_type)} "
        f"[field_order={probe.field_order}]",
        f"IDET Telemetry     : Rep(N={idet.rep_neither}, T={idet.rep_top}, B={idet.rep_bottom}) | "
        f"Multi(TFF={idet.multi_tff}, BFF={idet.multi_bff}, Prog={idet.multi_prog}) | "
        f"Single(TFF={idet.single_tff}, BFF={idet.single_bff}, Prog={idet.single_prog})",
        f"Color Matrix       : {probe.color_space} -> "
        f"{'Convert ' + color_source_matrix + ' -> bt709 (recommended)' if color_matrix_needs_709 else 'OK (no 601->709 fix needed)'}",
        f"Audio              : {audio_compat_note}",
        "-" * 72,
        f"Recommended Action : {rec_mode} "
        f"({'PRE-PROCESS RECOMMENDED' if needs_preprocess else 'READY AS-IS'})",
        f"Recommended Target : {rec_4k} (or {rec_1080p}; auto_4K/auto_1080p also auto-matches)",
    ]
    if warnings:
        lines.append("-" * 72)
        for w in warnings:
            lines.append(f"  [!] {w}")
    lines.append("=" * 72)

    return SourceDiagnosis(
        probe=probe,
        idet=idet,
        pixel_geometry_verdict=pixel_verdict,
        is_non_square_pixels=is_non_square,
        source_standard=source_standard,
        detected_crop=detected_crop,
        crop_needed=crop_needed,
        crop_kind=crop_kind,
        square_width=square_w,
        square_height=square_h,
        active_dar=active_dar,
        aspect_label=aspect_label,
        scan_type=scan_type,
        dominant_field_order=dominant_field_order,
        output_fps_hint=output_fps_hint,
        color_matrix_needs_709=color_matrix_needs_709,
        color_source_matrix=color_source_matrix,
        audio_browser_compat=audio_browser_compat,
        audio_mp4_copy_compat=audio_mp4_copy_compat,
        audio_compat_note=audio_compat_note,
        needs_preprocess=needs_preprocess,
        recommended_preprocess_mode=rec_mode,
        recommended_target_res=rec_4k,
        recommended_target_res_1080p=rec_1080p,
        warnings=tuple(warnings),
        report="\n".join(lines),
    )


def _compute_sample_offsets(duration: float, num_windows: int = 3, window_sec: float = 6.0) -> list[float]:
    """Choose up to ``num_windows`` representative start timestamps across a clip."""
    if duration <= 0 or duration <= window_sec * 1.5:
        return [0.0]
    if duration <= window_sec * num_windows:
        mid = max(0.0, (duration - window_sec) / 2.0)
        return [0.0, round(mid, 2)] if mid > 1.0 else [0.0]
    fracs = (0.15, 0.45, 0.75) if num_windows == 3 else tuple(
        (i + 0.5) / num_windows for i in range(num_windows)
    )
    max_start = max(0.0, duration - window_sec)
    offsets: list[float] = []
    for f in fracs:
        t = round(min(max_start, duration * f), 2)
        if not offsets or t - offsets[-1] >= 1.0:
            offsets.append(t)
    return offsets or [0.0]


def inspect_source_video(
    video_path: str | Path,
    *,
    num_windows: int = 3,
    window_frames: int = 180,
    window_seconds: float = 6.0,
) -> SourceDiagnosis:
    """Analyze a source video with ``ffprobe`` + multi-point FFmpeg ``idet`` & ``cropdetect``.

    Samples up to 3 windows across the clip so dark intros/outros cannot fool cropdetect
    or telecine cadence detection.
    """
    p = Path(video_path)
    probe = ffprobe_video(p)
    offsets = _compute_sample_offsets(probe.duration, num_windows=num_windows, window_sec=window_seconds)

    total_idet = IdetStats()
    crop_samples: list[CropRect] = []

    for offset in offsets:
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-ss",
            f"{offset:.2f}",
            "-i",
            str(p),
            "-vf",
            "idet,cropdetect=limit=24:round=2:reset=0",
            "-frames:v",
            str(window_frames),
            "-an",
            "-f",
            "null",
            "-",
        ]
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
        )
        # Note: ffmpeg may write filter output to stderr; combine both for mock resilience
        combined = (proc.stderr or "") + "\n" + (proc.stdout or "")
        total_idet = total_idet.merge(parse_idet_output(combined))
        crop_samples.extend(parse_cropdetect_output(combined, probe.width, probe.height))

    return diagnose_source(probe, total_idet, crop_samples)


# ---------------------------------------------------------------------------
# Source Pre-Processor (IVTC / Deinterlace / Crop / Square Pixels / 601->709)
# ---------------------------------------------------------------------------


def build_preprocess_filtergraph(
    diagnosis: SourceDiagnosis,
    *,
    mode: str = "auto",
    manual_crop: str = "",
    fix_color_601_to_709: bool = True,
    light_deblock: bool = False,
) -> tuple[list[str], dict[str, Any]]:
    """Construct an ordered FFmpeg ``-vf`` filter chain and metadata summary.

    Enforces safe restoration ordering:
    1. IVTC or Deinterlace (BEFORE vertical crop/scale to preserve field integrity)
    2. Crop (manual override or auto-detected overscan/letterbox)
    3. Optional gentle MPEG-2 deblock + light spatial/temporal denoise
    4. Square-pixel Lanczos scale (+ Rec.601 -> Rec.709 color matrix fix) + ``setsar=1``
    """
    norm_mode = "auto" if mode == "auto_fix_all" else mode
    if norm_mode not in PREPROCESS_MODES:
        raise ValueError(f"Invalid preprocess mode {mode!r}. Expected one of {PREPROCESS_MODES}")

    effective_mode = diagnosis.recommended_preprocess_mode if norm_mode == "auto" else norm_mode
    probe = diagnosis.probe

    filters: list[str] = []

    # Step 1: Field processing (IVTC / deinterlace)
    if effective_mode == "ivtc_tff":
        filters.append(
            "fieldmatch=order=tff:combmatch=full,"
            "bwdif=mode=send_frame:parity=tff:deint=interlaced,"
            "decimate"
        )
    elif effective_mode == "ivtc_bff":
        filters.append(
            "fieldmatch=order=bff:combmatch=full,"
            "bwdif=mode=send_frame:parity=bff:deint=interlaced,"
            "decimate"
        )
    elif effective_mode == "deinterlace_tff_2x":
        filters.append("bwdif=mode=send_field:parity=tff:deint=all")
    elif effective_mode == "deinterlace_bff_2x":
        filters.append("bwdif=mode=send_field:parity=bff:deint=all")
    elif effective_mode == "deinterlace_tff_1x":
        filters.append("bwdif=mode=send_frame:parity=tff:deint=all")
    elif effective_mode == "deinterlace_bff_1x":
        filters.append("bwdif=mode=send_frame:parity=bff:deint=all")

    # Step 2: Crop (manual override takes priority over auto-detected crop)
    crop_rect: CropRect | None = None
    if manual_crop and manual_crop.strip():
        crop_rect = parse_manual_crop(manual_crop, src_w=probe.width, src_h=probe.height)
    elif effective_mode != "none" and diagnosis.crop_needed and diagnosis.detected_crop is not None:
        crop_rect = diagnosis.detected_crop

    if crop_rect is not None:
        filters.append(crop_rect.as_ffmpeg_filter())

    # Step 3: Optional gentle MPEG-2 deblock / denoise (preserves grain for diffusion upscalers)
    if light_deblock and effective_mode != "none":
        filters.append("deblock=filter=weak:block=8")
        filters.append("hqdn3d=1.5:1.2:3.0:2.5")

    # Step 4: Square-pixel geometry normalization & Rec.601 -> Rec.709 color conversion
    if crop_rect is not None and manual_crop and manual_crop.strip():
        # Recompute target square-pixel dimensions from manual crop
        if probe.width in (704, 720) and probe.height in (480, 486) and crop_rect.w >= 696 and crop_rect.h >= 472:
            out_w = 854 if diagnosis.aspect_label == "16:9" else 640
            out_h = 480
        else:
            out_w = _round_even(crop_rect.w * probe.sar)
            out_h = _round_even(crop_rect.h)
    else:
        out_w = diagnosis.square_width
        out_h = diagnosis.square_height

    cur_w = crop_rect.w if crop_rect is not None else probe.width
    cur_h = crop_rect.h if crop_rect is not None else probe.height
    needs_scale = (out_w != cur_w) or (out_h != cur_h) or diagnosis.is_non_square_pixels
    apply_709 = bool(fix_color_601_to_709 and diagnosis.color_matrix_needs_709 and effective_mode != "none")

    if effective_mode != "none" and (needs_scale or apply_709):
        scale_opts = [f"{out_w}:{out_h}", "flags=lanczos"]
        if apply_709:
            scale_opts.append(f"in_color_matrix={diagnosis.color_source_matrix}")
            scale_opts.append("out_color_matrix=bt709")
        filters.append("scale=" + ":".join(scale_opts))
        filters.append("setsar=1")
    elif effective_mode != "none" and filters:
        filters.append("setsar=1")

    meta = {
        "effective_mode": effective_mode,
        "crop_rect": crop_rect,
        "output_width": out_w if effective_mode != "none" else probe.width,
        "output_height": out_h if effective_mode != "none" else probe.height,
        "apply_color_709": apply_709,
        "light_deblock": bool(light_deblock and effective_mode != "none"),
    }
    return filters, meta


def preprocess_source_video(
    src_path: str | Path,
    dst_path: str | Path | None = None,
    *,
    mode: str = "auto",
    manual_crop: str = "",
    fix_color_601_to_709: bool = True,
    light_deblock: bool = False,
    diagnosis: SourceDiagnosis | None = None,
    local_tmp_dir: str | Path | None = None,
    crf: int = 14,
    preset: str = "fast",
) -> tuple[Path, SourceDiagnosis]:
    """Pre-process a source video (IVTC / deinterlace / crop / square pixels / 601->709).

    Encodes visually lossless H.264 (``libx264 -crf 14``) with untouched original audio
    (automatically falling back to ``.mkv`` if the MP4 container rejects the source audio
    codec). Returns ``(output_path, diagnosis)``.
    """
    src = Path(src_path)
    diag = diagnosis if diagnosis is not None else inspect_source_video(src)
    filters, meta = build_preprocess_filtergraph(
        diag,
        mode=mode,
        manual_crop=manual_crop,
        fix_color_601_to_709=fix_color_601_to_709,
        light_deblock=light_deblock,
    )

    if not filters:
        print(f"[Pre-Process] No filters needed (mode={meta['effective_mode']}) — keeping {src.name} untouched.")
        return src, diag

    target = Path(dst_path) if dst_path is not None else src.with_name(f"{src.stem}_prepped.mp4")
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
            preset,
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
        else target.with_name(target.stem + ".tmp_prep" + target.suffix)
    )

    print(
        f"[Pre-Process] mode={meta['effective_mode']} | "
        f"{diag.probe.width}x{diag.probe.height} -> {meta['output_width']}x{meta['output_height']} | "
        f"vf='{vf_str}'"
    )

    try:
        run_cmd(_build_cmd(staging_out, is_mkv=is_mkv_target), label="Source Pre-Process")
    except RuntimeError as exc:
        if not is_mkv_target and diag.probe.has_audio:
            print(
                f"[WARNING] MP4 audio copy failed (codec={diag.probe.audio_codec}): {exc}\n"
                "[FALLBACK] Retrying with .mkv container to preserve untouched original audio..."
            )
            staging_out.unlink(missing_ok=True)
            target = target.with_suffix(".mkv")
            staging_out = (
                staging_dir / target.name
                if use_local
                else target.with_name(target.stem + ".tmp_prep.mkv")
            )
            run_cmd(_build_cmd(staging_out, is_mkv=True), label="Source Pre-Process (MKV fallback)")
        else:
            staging_out.unlink(missing_ok=True)
            raise

    probe_valid_video(
        staging_out,
        "Source Pre-Process",
        expected_w=meta["output_width"],
        expected_h=meta["output_height"],
    )

    if use_local:
        atomic_copy_to_drive(staging_out, target)
        staging_out.unlink(missing_ok=True)
    else:
        os.replace(staging_out, target)

    return target, diag


# ---------------------------------------------------------------------------
# Preview Trimmer (Custom Start Time + Duration)
# ---------------------------------------------------------------------------


def trim_preview_clip(
    src: str | Path,
    dst: str | Path,
    start_time: str | int | float = 0,
    duration_sec: float = 10,
    *,
    include_audio: bool = False,
    crf: int = 14,
    preset: str = "fast",
) -> Path:
    """Trim a visually lossless preview clip starting at ``start_time`` for ``duration_sec`` seconds."""
    src_path = Path(src)
    dst_path = Path(dst)
    start_s = parse_timestamp_seconds(start_time)
    dur_s = float(duration_sec)
    if dur_s <= 0:
        raise ValueError(f"duration_sec must be > 0, got {duration_sec!r}")

    probe = ffprobe_video(src_path)
    if probe.duration > 0 and start_s >= probe.duration:
        raise ValueError(
            f"TEST_START_TIME ({fmt_duration(start_s)} / {start_s:.1f}s) is at or past "
            f"source video duration ({fmt_duration(probe.duration)} / {probe.duration:.1f}s)."
        )

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y"]
    if start_s > 0:
        cmd.extend(["-ss", f"{start_s:.3f}"])
    cmd.extend(
        [
            "-i",
            str(src_path),
            "-t",
            f"{dur_s:.3f}",
            "-c:v",
            "libx264",
            "-crf",
            str(crf),
            "-preset",
            preset,
            "-pix_fmt",
            "yuv420p",
        ]
    )
    if include_audio and probe.has_audio:
        cmd.extend(["-map", "0:v:0", "-map", "0:a?", "-c:a", "copy"])
    else:
        cmd.append("-an")
    cmd.append(str(dst_path))

    try:
        run_cmd(cmd, label="Preview Trim")
    except RuntimeError:
        if include_audio and probe.has_audio:
            dst_path.unlink(missing_ok=True)
            fallback_cmd = [arg for arg in cmd if arg not in ("-c:a", "copy")]
            fallback_cmd.insert(-1, "-c:a")
            fallback_cmd.insert(-1, "aac")
            fallback_cmd.insert(-1, "-b:a")
            fallback_cmd.insert(-1, "256k")
            run_cmd(fallback_cmd, label="Preview Trim (AAC fallback)")
        else:
            raise

    probe_valid_video(dst_path, "Preview Trim")
    return dst_path


# ---------------------------------------------------------------------------
# Visual Comparison Generator (Side-by-Side / Split-Wipe / Stacked + Contact Sheet)
# ---------------------------------------------------------------------------


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )


def build_comparison_filter_complex(
    target_w: int,
    target_h: int,
    *,
    mode: str = "side_by_side",
    label_left: str = "Original",
    label_right: str = "Restored",
    use_labels: bool = True,
) -> str:
    """Build FFmpeg ``-filter_complex`` string for before/after video comparisons."""
    if mode not in ("side_by_side", "split_wipe", "stacked"):
        raise ValueError(f"Unsupported comparison mode {mode!r}. Use 'side_by_side', 'split_wipe', or 'stacked'.")

    lbl_l = _escape_drawtext(label_left)
    lbl_r = _escape_drawtext(label_right)
    draw_l = (
        f",drawtext=text='{lbl_l}':x=20:y=20:fontsize=28:fontcolor=white:"
        "box=1:boxcolor=black@0.6:boxborderw=8"
        if use_labels and label_left
        else ""
    )
    draw_r = (
        f",drawtext=text='{lbl_r}':x=20:y=20:fontsize=28:fontcolor=white:"
        "box=1:boxcolor=black@0.6:boxborderw=8"
        if use_labels and label_right
        else ""
    )

    if mode == "side_by_side":
        pane_w = _round_even(target_w / 2.0)
        pane_h = _round_even(target_h)
        return (
            f"[0:v]scale={pane_w}:{pane_h}:flags=lanczos,setsar=1{draw_l}[left];"
            f"[1:v]scale={pane_w}:{pane_h}:flags=lanczos,setsar=1{draw_r}[right];"
            "[left][right]hstack=inputs=2[v]"
        )

    if mode == "stacked":
        pane_w = _round_even(target_w)
        pane_h = _round_even(target_h / 2.0)
        return (
            f"[0:v]scale={pane_w}:{pane_h}:flags=lanczos,setsar=1{draw_l}[top];"
            f"[1:v]scale={pane_w}:{pane_h}:flags=lanczos,setsar=1{draw_r}[bot];"
            "[top][bot]vstack=inputs=2[v]"
        )

    # split_wipe: smooth horizontal reveal sweeping between Original (left) and Restored (right)
    w = _round_even(target_w)
    h = _round_even(target_h)
    draw_r_wipe = (
        f",drawtext=text='{lbl_r}':x=w-tw-20:y=20:fontsize=28:fontcolor=white:"
        "box=1:boxcolor=black@0.6:boxborderw=8"
        if use_labels and label_right
        else ""
    )
    return (
        f"[0:v]scale={w}:{h}:flags=lanczos,setsar=1{draw_l}[orig];"
        f"[1:v]scale={w}:{h}:flags=lanczos,setsar=1{draw_r_wipe}[rest];"
        "[orig]crop=w='max(2,min(iw-2,iw*(0.5+0.42*sin(t*1.2))))':h=ih:x=0:y=0[orig_wipe];"
        "[rest][orig_wipe]overlay=0:0:shortest=1[v]"
    )


def create_comparison(
    before_path: str | Path,
    after_path: str | Path,
    out_mp4: str | Path,
    out_png: str | Path | None = None,
    *,
    mode: str = "side_by_side",
    label_left: str = "Original",
    label_right: str = "Restored",
    sample_seconds: float = 10,
    start_time: str | int | float = 0,
    max_width: int = 1920,
    crf: int = 18,
) -> dict[str, Any]:
    """Generate a before/after comparison MP4 and optional 3-frame PNG contact sheet."""
    before = Path(before_path)
    after = Path(after_path)
    mp4_dst = Path(out_mp4)
    png_dst = Path(out_png) if out_png is not None else None

    before_info = ffprobe_video(before)
    after_info = ffprobe_video(after)

    start_s = parse_timestamp_seconds(start_time)
    min_dur = min(
        d for d in (before_info.duration, after_info.duration) if d > 0
    ) if (before_info.duration > 0 or after_info.duration > 0) else float(sample_seconds)
    clip_dur = min(float(sample_seconds), max(1.0, min_dur - start_s)) if sample_seconds > 0 else max(1.0, min_dur - start_s)

    # Match aspect ratio of the restored ("after") video cleanly within max_width
    aspect = after_info.dar if after_info.dar > 0 else (after_info.width / max(1, after_info.height))
    if mode == "side_by_side":
        pane_w = _round_even(min(max_width / 2.0, after_info.width))
        pane_h = _round_even(pane_w / max(0.2, aspect))
        target_w, target_h = pane_w * 2, pane_h
    elif mode == "stacked":
        pane_w = _round_even(min(max_width, after_info.width))
        pane_h = _round_even(pane_w / max(0.2, aspect))
        target_w, target_h = pane_w, pane_h * 2
    else:
        target_w = _round_even(min(max_width, after_info.width))
        target_h = _round_even(target_w / max(0.2, aspect))

    mp4_dst.parent.mkdir(parents=True, exist_ok=True)

    def _run_mp4(with_labels: bool) -> None:
        fc = build_comparison_filter_complex(
            target_w,
            target_h,
            mode=mode,
            label_left=label_left,
            label_right=label_right,
            use_labels=with_labels,
        )
        cmd = ["ffmpeg", "-y"]
        if start_s > 0:
            cmd.extend(["-ss", f"{start_s:.3f}"])
        cmd.extend(["-t", f"{clip_dur:.3f}", "-i", str(before)])
        if start_s > 0:
            cmd.extend(["-ss", f"{start_s:.3f}"])
        cmd.extend(["-t", f"{clip_dur:.3f}", "-i", str(after)])
        cmd.extend(
            [
                "-filter_complex",
                fc,
                "-map",
                "[v]",
                "-c:v",
                "libx264",
                "-crf",
                str(crf),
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
        run_cmd(cmd, label=f"Create Comparison MP4 ({mode})")

    try:
        _run_mp4(with_labels=True)
    except RuntimeError:
        # Fallback cleanly if FFmpeg was compiled without libfreetype / drawtext
        mp4_dst.unlink(missing_ok=True)
        _run_mp4(with_labels=False)

    mp4_info = probe_valid_video(mp4_dst, "Comparison MP4")

    # Optional 3-row contact sheet PNG sampled across the comparison clip
    generated_png: Path | None = None
    if png_dst is not None:
        png_dst.parent.mkdir(parents=True, exist_ok=True)
        sheet_w = _round_even(min(1600, max(640, target_w)))
        step = max(0.5, clip_dur / 3.0)
        sheet_fc = (
            f"fps=1/{step:.3f},scale={sheet_w}:-2:flags=lanczos,tile=1x3"
        )
        try:
            run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(mp4_dst),
                    "-vf",
                    sheet_fc,
                    "-frames:v",
                    "1",
                    str(png_dst),
                ],
                label="Create Comparison Contact Sheet PNG",
            )
            if png_dst.is_file() and png_dst.stat().st_size > 0:
                generated_png = png_dst
        except RuntimeError:
            # Fallback to single middle-frame PNG if clip is very short
            mid_t = clip_dur * 0.5
            run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    f"{mid_t:.3f}",
                    "-i",
                    str(mp4_dst),
                    "-frames:v",
                    "1",
                    str(png_dst),
                ],
                label="Create Comparison Snapshot PNG (fallback)",
            )
            if png_dst.is_file() and png_dst.stat().st_size > 0:
                generated_png = png_dst

    return {
        "out_mp4": mp4_dst,
        "out_png": generated_png,
        "mode": mode,
        "duration": mp4_info.duration if mp4_info else clip_dur,
        "width": mp4_info.width if mp4_info else target_w,
        "height": mp4_info.height if mp4_info else target_h,
    }


__all__ = [
    "VIDEO_EXTENSIONS",
    "BROWSER_FRIENDLY_AUDIO_CODECS",
    "MP4_COPY_SAFE_AUDIO_CODECS",
    "PREPROCESS_MODES",
    "AudioStreamInfo",
    "VideoProbe",
    "IdetStats",
    "CropRect",
    "SourceDiagnosis",
    "fmt_duration",
    "format_bytes",
    "get_disk_usage_gb",
    "print_disk_status",
    "parse_timestamp_seconds",
    "run_cmd",
    "parse_ffprobe_json",
    "ffprobe_video",
    "probe_valid_video",
    "atomic_copy_to_drive",
    "free_gpu_memory",
    "parse_idet_output",
    "parse_cropdetect_output",
    "parse_manual_crop",
    "diagnose_source",
    "inspect_source_video",
    "build_preprocess_filtergraph",
    "preprocess_source_video",
    "trim_preview_clip",
    "build_comparison_filter_complex",
    "create_comparison",
]

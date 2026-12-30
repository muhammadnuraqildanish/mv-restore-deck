"""Lossless VIDEO_TS / DVD ISO to MKV extraction, chapter splitting, and timestamp remuxing.

Works cleanly both inside Google Colab Linux (using verified Ubuntu apt packages
``lsdvd`` + ``mplayer`` + ``mkvtoolnix`` + ``ogmtools``, with optional FFmpeg 7+
``dvdvideo`` support) and as a standalone CLI on Windows/Linux (using MakeMKV
``makemkvcon64.exe`` / ``makemkvcon`` when installed, plus an offline pure-Python
``VIDEO_TS.IFO`` / ``VTS_XX_0.IFO`` binary parser).

Usage as standalone CLI::

    python -m pipeline.dvd_tools inspect "D:\\MyDVD\\VIDEO_TS"
    python -m pipeline.dvd_tools extract "D:\\MyDVD\\VIDEO_TS" "D:\\Rips" --titles all
    python -m pipeline.dvd_tools split-chapters "D:\\Rips\\title_01.mkv" "D:\\Clips"
    python -m pipeline.dvd_tools remux "D:\\Captures\\clip.vob" --container mkv
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from pipeline.config import sanitize_filename_tag
from pipeline.media_tools import (
    atomic_copy_to_drive,
    fmt_duration,
    probe_valid_video,
    run_cmd,
)

DVD_BACKENDS: tuple[str, ...] = (
    "auto",
    "makemkv",
    "mplayer_mkvmerge",
    "ffmpeg_dvdvideo",
)

_WINDOWS_MAKEMKV_PATHS: tuple[Path, ...] = (
    Path(r"C:\Program Files (x86)\MakeMKV\makemkvcon64.exe"),
    Path(r"C:\Program Files\MakeMKV\makemkvcon64.exe"),
    Path(r"C:\Program Files (x86)\MakeMKV\makemkvcon.exe"),
    Path(r"C:\Program Files\MakeMKV\makemkvcon.exe"),
)

_IFO_AUDIO_CODECS: dict[int, str] = {
    0: "ac3",
    2: "mp2",
    3: "mp2",
    4: "pcm",
    6: "dts",
}

_IFO_RES_NTSC: dict[int, str] = {
    0: "720x480",
    1: "704x480",
    2: "352x480",
    3: "352x240",
}

_IFO_RES_PAL: dict[int, str] = {
    0: "720x576",
    1: "704x576",
    2: "352x576",
    3: "352x288",
}

_VTS_IFO_RE = re.compile(r"^VTS_(\d{2})_0\.IFO$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Structured Data Types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DvdAudioTrack:
    """Audio stream metadata for a single DVD title."""

    index: int
    codec: str
    language: str = "und"
    channels: int = 2
    format_desc: str = ""


@dataclass(frozen=True)
class DvdChapter:
    """Single chapter timing entry within a DVD title."""

    index: int
    start_sec: float
    duration_sec: float


@dataclass(frozen=True)
class DvdTitle:
    """Metadata for a single DVD title (1-based ``title_id``)."""

    title_id: int
    duration_sec: float
    chapters: int
    resolution: str = "720x480"
    aspect_ratio: str = "4:3"
    fps: float = 29.97
    audio_tracks: tuple[DvdAudioTrack, ...] = ()
    chapter_list: tuple[DvdChapter, ...] = ()
    source_vts: int | None = None
    makemkv_title_id: int | None = None
    name: str = ""
    size_str: str = ""


@dataclass(frozen=True)
class DvdInspection:
    """Complete DVD structure report returned by :func:`inspect_dvd_source`."""

    source_path: str
    source_kind: str
    backend_used: str
    titles: tuple[DvdTitle, ...]
    report: str = ""
    warnings: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Source Resolution & Tool Discovery
# ---------------------------------------------------------------------------


def normalize_dvd_source(source_path: str | Path) -> tuple[Path, str]:
    """Resolve a ``VIDEO_TS`` directory, DVD root folder, or ``.iso`` image.

    Returns ``(resolved_path, source_kind)`` where ``source_kind`` is ``'iso'`` or
    ``'video_ts'``. When passed a parent folder containing ``VIDEO_TS/``, returns the
    ``VIDEO_TS`` directory path so IFO parsers, ``lsdvd``, ``mplayer``, and MakeMKV
    all receive a consistent, valid target.
    """
    p = Path(source_path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"DVD source not found: {p}")

    if p.is_file():
        if p.suffix.lower() in (".iso", ".img"):
            return p, "iso"
        if p.name.upper() == "VIDEO_TS.IFO":
            return p.parent, "video_ts"
        raise ValueError(
            f"Unsupported DVD file {p.name!r}. Pass a VIDEO_TS folder, parent DVD folder, or .iso image."
        )

    # Directory: either VIDEO_TS itself or parent containing VIDEO_TS
    if (p / "VIDEO_TS.IFO").is_file() or any(
        _VTS_IFO_RE.match(child.name) for child in p.iterdir() if child.is_file()
    ):
        return p, "video_ts"

    for child_name in ("VIDEO_TS", "video_ts"):
        sub = p / child_name
        if sub.is_dir():
            return sub, "video_ts"

    raise FileNotFoundError(
        f"No VIDEO_TS folder or .IFO files found inside directory: {p}"
    )


def find_makemkvcon() -> str | None:
    """Locate ``makemkvcon64.exe`` / ``makemkvcon`` on PATH or standard Windows install dirs."""
    for exe in ("makemkvcon64", "makemkvcon64.exe", "makemkvcon", "makemkvcon.exe"):
        found = shutil.which(exe)
        if found:
            return found
    if platform.system() == "Windows":
        for candidate in _WINDOWS_MAKEMKV_PATHS:
            if candidate.is_file():
                return str(candidate)
    return None


def ffmpeg_supports_dvdvideo() -> bool:
    """Return True if the installed ``ffmpeg`` binary includes FFmpeg 7.0+ ``dvdvideo`` demuxer."""
    if shutil.which("ffmpeg") is None:
        return False
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-demuxers"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=10,
        )
    except Exception:
        return False
    return bool(re.search(r"\bdvdvideo\b", proc.stdout or ""))


def _is_linux_colab() -> bool:
    return platform.system() == "Linux" and (
        "COLAB_GPU" in os.environ
        or "COLAB_RELEASE_TAG" in os.environ
        or Path("/content").is_dir()
    )


def ensure_colab_dvd_tools(*, force_install: bool = False) -> dict[str, bool]:
    """Ensure ``lsdvd``, ``mplayer``, ``mkvmerge``, and ``dvdxchap`` are installed on Colab Linux."""
    bins = ("lsdvd", "mplayer", "mkvmerge", "dvdxchap")
    status = {b: shutil.which(b) is not None for b in bins}
    if all(status.values()) and not force_install:
        return status
    if platform.system() != "Linux" or shutil.which("apt-get") is None:
        return status

    print("[DVD Tools] Installing verified Linux DVD packages: lsdvd, mplayer, mkvtoolnix, ogmtools...")
    run_cmd(["apt-get", "update", "-qq"], label="apt-get update")
    run_cmd(
        ["apt-get", "install", "-y", "-qq", "lsdvd", "mplayer", "mkvtoolnix", "ogmtools"],
        label="Install lsdvd, mplayer, mkvtoolnix, ogmtools",
    )
    return {b: shutil.which(b) is not None for b in bins}


# ---------------------------------------------------------------------------
# Pure Parsers: lsdvd XML, MakeMKV Robot Output, Pure-Python IFO Parser
# ---------------------------------------------------------------------------


def _parse_hms_to_seconds(hms: str) -> float:
    parts = [p.strip() for p in str(hms or "").split(":")]
    if len(parts) == 3:
        try:
            return float(parts[0]) * 3600.0 + float(parts[1]) * 60.0 + float(parts[2])
        except ValueError:
            return 0.0
    if len(parts) == 2:
        try:
            return float(parts[0]) * 60.0 + float(parts[1])
        except ValueError:
            return 0.0
    try:
        return float(hms)
    except (TypeError, ValueError):
        return 0.0


def parse_lsdvd_xml(xml_text: str, source_path: str = "") -> DvdInspection:
    """Parse ``lsdvd -x -Ox`` XML safely with ``xml.etree.ElementTree`` (never ``exec``)."""
    # Strip any non-XML warning lines printed before <?xml or <lsdvd>
    start_idx = xml_text.find("<?xml")
    if start_idx < 0:
        start_idx = xml_text.find("<lsdvd")
    if start_idx < 0:
        raise ValueError("No <lsdvd> XML document found in lsdvd output.")
    clean_xml = xml_text[start_idx:].strip()
    root = ET.fromstring(clean_xml)

    titles: list[DvdTitle] = []
    for track in root.findall("track"):
        ix_text = track.findtext("ix")
        if not ix_text or not ix_text.strip().isdigit():
            continue
        title_id = int(ix_text.strip())
        try:
            length_sec = float(track.findtext("length") or 0.0)
        except ValueError:
            length_sec = 0.0

        width = (track.findtext("width") or "720").strip()
        height = (track.findtext("height") or "480").strip()
        aspect = (track.findtext("aspect") or "4:3").strip()
        try:
            fps = float(track.findtext("fps") or 29.97)
        except ValueError:
            fps = 29.97

        vts_raw = track.findtext("vts")
        source_vts = int(vts_raw) if (vts_raw and vts_raw.strip().isdigit()) else None

        chapters: list[DvdChapter] = []
        cursor = 0.0
        for ch_el in track.findall("chapter"):
            ch_ix_raw = ch_el.findtext("ix")
            ch_ix = int(ch_ix_raw) if (ch_ix_raw and ch_ix_raw.strip().isdigit()) else (len(chapters) + 1)
            try:
                ch_len = float(ch_el.findtext("length") or 0.0)
            except ValueError:
                ch_len = 0.0
            chapters.append(DvdChapter(index=ch_ix, start_sec=round(cursor, 3), duration_sec=round(ch_len, 3)))
            cursor += max(0.0, ch_len)

        audio_tracks: list[DvdAudioTrack] = []
        for a_el in track.findall("audio"):
            a_ix_raw = a_el.findtext("ix")
            a_ix = int(a_ix_raw) if (a_ix_raw and a_ix_raw.strip().isdigit()) else (len(audio_tracks) + 1)
            lang = (a_el.findtext("langcode") or "und").strip() or "und"
            fmt = (a_el.findtext("format") or "unknown").strip().lower()
            ch_raw = a_el.findtext("channels")
            try:
                ch_cnt = int(ch_raw) if ch_raw else 2
            except ValueError:
                ch_cnt = 2
            audio_tracks.append(
                DvdAudioTrack(
                    index=a_ix,
                    codec=fmt,
                    language=lang,
                    channels=ch_cnt,
                    format_desc=f"{fmt.upper()} {ch_cnt}ch ({lang})",
                )
            )

        titles.append(
            DvdTitle(
                title_id=title_id,
                duration_sec=round(length_sec, 3),
                chapters=len(chapters) if chapters else 1,
                resolution=f"{width}x{height}",
                aspect_ratio=aspect,
                fps=fps,
                audio_tracks=tuple(audio_tracks),
                chapter_list=tuple(chapters),
                source_vts=source_vts,
                name=f"Title {title_id:02d}",
            )
        )

    titles.sort(key=lambda t: t.title_id)
    kind = "iso" if str(source_path).lower().endswith((".iso", ".img")) else "video_ts"
    insp = DvdInspection(
        source_path=str(source_path),
        source_kind=kind,
        backend_used="lsdvd",
        titles=tuple(titles),
    )
    return DvdInspection(
        source_path=insp.source_path,
        source_kind=insp.source_kind,
        backend_used=insp.backend_used,
        titles=insp.titles,
        report=format_dvd_inspection_report(insp),
    )


def parse_makemkv_info(output_text: str, source_path: str = "") -> DvdInspection:
    """Parse ``makemkvcon64.exe -r info`` robot-mode lines (``TINFO`` / ``SINFO``)."""
    tinfo: dict[int, dict[int, str]] = {}
    sinfo: dict[int, dict[int, dict[int, str]]] = {}

    for raw_line in output_text.splitlines():
        line = raw_line.strip()
        if line.startswith("TINFO:"):
            row = next(csv.reader(io.StringIO(line[6:])))
            if len(row) >= 4:
                try:
                    tid = int(row[0])
                    attr = int(row[1])
                except ValueError:
                    continue
                tinfo.setdefault(tid, {})[attr] = row[3]
        elif line.startswith("SINFO:"):
            row = next(csv.reader(io.StringIO(line[6:])))
            if len(row) >= 5:
                try:
                    tid = int(row[0])
                    sid = int(row[1])
                    attr = int(row[2])
                except ValueError:
                    continue
                sinfo.setdefault(tid, {}).setdefault(sid, {})[attr] = row[4]

    titles: list[DvdTitle] = []
    for mkv_tid in sorted(tinfo):
        attrs = tinfo[mkv_tid]
        name = attrs.get(2, f"Title {mkv_tid + 1:02d}")
        chapters = int(attrs.get(8, "1")) if str(attrs.get(8, "1")).isdigit() else 1
        duration_sec = _parse_hms_to_seconds(attrs.get(9, "0:00:00"))
        size_str = attrs.get(10, "")

        resolution = "720x480"
        aspect_ratio = "4:3"
        fps = 29.97
        audio_tracks: list[DvdAudioTrack] = []

        for sid in sorted(sinfo.get(mkv_tid, {})):
            sa = sinfo[mkv_tid][sid]
            stype = sa.get(1, "").strip().lower()
            if stype == "video":
                resolution = sa.get(19, resolution) or resolution
                aspect_ratio = sa.get(20, aspect_ratio) or aspect_ratio
                fps_raw = sa.get(21, "")
                m_fps = re.search(r"(\d+(?:\.\d+)?)", fps_raw)
                if m_fps:
                    fps = float(m_fps.group(1))
            elif stype == "audio":
                lang = sa.get(3, "und") or "und"
                codec = (sa.get(6) or sa.get(5) or "unknown").lower()
                ch_raw = sa.get(30, "2")
                ch_cnt = int(ch_raw) if str(ch_raw).isdigit() else 2
                audio_tracks.append(
                    DvdAudioTrack(
                        index=len(audio_tracks) + 1,
                        codec=codec,
                        language=lang,
                        channels=ch_cnt,
                        format_desc=f"{codec.upper()} {ch_cnt}ch ({lang})",
                    )
                )

        titles.append(
            DvdTitle(
                title_id=mkv_tid + 1,
                duration_sec=round(duration_sec, 3),
                chapters=chapters,
                resolution=resolution,
                aspect_ratio=aspect_ratio,
                fps=fps,
                audio_tracks=tuple(audio_tracks),
                makemkv_title_id=mkv_tid,
                name=name,
                size_str=size_str,
            )
        )

    kind = "iso" if str(source_path).lower().endswith((".iso", ".img")) else "video_ts"
    insp = DvdInspection(
        source_path=str(source_path),
        source_kind=kind,
        backend_used="makemkv",
        titles=tuple(titles),
    )
    return DvdInspection(
        source_path=insp.source_path,
        source_kind=insp.source_kind,
        backend_used=insp.backend_used,
        titles=insp.titles,
        report=format_dvd_inspection_report(insp),
    )


def _bcd_byte(val: int) -> int:
    return ((val >> 4) & 0xF) * 10 + (val & 0xF)


def _decode_dvd_bcd_time(raw4: bytes) -> tuple[float, float]:
    """Decode 4-byte DVD-Video BCD playback time ``HH:MM:SS:FF`` -> ``(seconds, fps)``."""
    hh = _bcd_byte(raw4[0])
    mm = _bcd_byte(raw4[1])
    ss = _bcd_byte(raw4[2])
    fps_code = (raw4[3] >> 6) & 0x3
    ff = _bcd_byte(raw4[3] & 0x3F)
    fps = 25.0 if fps_code == 1 else (30000.0 / 1001.0)
    total = hh * 3600.0 + mm * 60.0 + ss + (ff / fps)
    return round(total, 3), round(fps, 3)


def parse_vts_ifo_bytes(data: bytes, vts_number: int = 1) -> list[DvdTitle]:
    """Pure-Python binary parser for a single ``VTS_XX_0.IFO`` file."""
    if len(data) < 0x244 or data[:12] != b"DVDVIDEO-VTS":
        return []

    vts_pgcit_sector = struct.unpack(">I", data[0xCC:0xD0])[0]
    video_attr = struct.unpack(">H", data[0x200:0x202])[0]
    video_std = (video_attr >> 12) & 0x3  # 0=NTSC, 1=PAL
    aspect_bits = (video_attr >> 10) & 0x3  # 0=4:3, 3=16:9
    res_bits = (video_attr >> 3) & 0x7

    is_pal = video_std == 1
    resolution = (_IFO_RES_PAL if is_pal else _IFO_RES_NTSC).get(
        res_bits, "720x576" if is_pal else "720x480"
    )
    aspect_ratio = "16:9" if aspect_bits == 3 else "4:3"
    default_fps = 25.0 if is_pal else 29.97

    num_audio = min(8, struct.unpack(">H", data[0x202:0x204])[0])
    audio_tracks: list[DvdAudioTrack] = []
    for i in range(num_audio):
        off = 0x204 + i * 8
        if off + 8 > len(data):
            break
        b0, b1, l0, l1 = data[off], data[off + 1], data[off + 2], data[off + 3]
        coding = (b0 >> 5) & 0x7
        lang_type = (b0 >> 2) & 0x3
        channels = (b1 & 0x7) + 1
        codec = _IFO_AUDIO_CODECS.get(coding, "unknown")
        if lang_type == 1 and 32 <= l0 < 127 and 32 <= l1 < 127:
            lang = bytes((l0, l1)).decode("ascii", errors="ignore").lower() or "und"
        else:
            lang = "und"
        audio_tracks.append(
            DvdAudioTrack(
                index=i + 1,
                codec=codec,
                language=lang,
                channels=channels,
                format_desc=f"{codec.upper()} {channels}ch ({lang})",
            )
        )

    pgcit_off = vts_pgcit_sector * 2048
    if vts_pgcit_sector == 0 or pgcit_off + 8 > len(data):
        return []

    num_pgcs = struct.unpack(">H", data[pgcit_off : pgcit_off + 2])[0]
    titles: list[DvdTitle] = []
    for idx in range(num_pgcs):
        srp_off = pgcit_off + 8 + idx * 8
        if srp_off + 8 > len(data):
            break
        pgc_rel = struct.unpack(">I", data[srp_off + 4 : srp_off + 8])[0]
        pgc_off = pgcit_off + pgc_rel
        if pgc_off + 8 > len(data):
            continue
        nr_programs = max(1, data[pgc_off + 2])
        duration_sec, fps = _decode_dvd_bcd_time(data[pgc_off + 4 : pgc_off + 8])
        if fps <= 0:
            fps = default_fps
        titles.append(
            DvdTitle(
                title_id=idx + 1,
                duration_sec=duration_sec,
                chapters=nr_programs,
                resolution=resolution,
                aspect_ratio=aspect_ratio,
                fps=fps,
                audio_tracks=tuple(audio_tracks),
                source_vts=vts_number,
                name=f"VTS_{vts_number:02d} PGC {idx + 1:02d}",
            )
        )
    return titles


def parse_ifo_directory(source_path: str | Path) -> DvdInspection:
    """Offline pure-Python fallback inspector reading ``VIDEO_TS.IFO`` / ``VTS_XX_0.IFO``."""
    resolved, kind = normalize_dvd_source(source_path)
    if kind != "video_ts":
        raise RuntimeError(
            f"Offline IFO parser requires an extracted VIDEO_TS directory, got ISO: {resolved}. "
            "Install lsdvd/mplayer (Linux) or MakeMKV (Windows) to inspect .iso files directly."
        )

    vts_files: list[tuple[int, Path]] = []
    for child in resolved.iterdir():
        if child.is_file():
            m = _VTS_IFO_RE.match(child.name)
            if m:
                vts_files.append((int(m.group(1)), child))
    vts_files.sort(key=lambda pair: pair[0])

    vts_pgcs: dict[int, list[DvdTitle]] = {}
    for vts_num, ifo_path in vts_files:
        vts_pgcs[vts_num] = parse_vts_ifo_bytes(ifo_path.read_bytes(), vts_number=vts_num)

    # Read VIDEO_TS.IFO TT_SRPT (Global Title Search Pointer Table) if available
    global_titles: list[DvdTitle] = []
    vmg_path = resolved / "VIDEO_TS.IFO"
    if not vmg_path.is_file():
        vmg_path = next(
            (c for c in resolved.iterdir() if c.name.upper() == "VIDEO_TS.IFO"),
            vmg_path,
        )
    if vmg_path.is_file():
        vmg = vmg_path.read_bytes()
        if len(vmg) >= 0xC8 and vmg[:12] == b"DVDVIDEO-VMG":
            tt_srpt_sector = struct.unpack(">I", vmg[0xC4:0xC8])[0]
            tt_off = tt_srpt_sector * 2048
            if tt_srpt_sector > 0 and tt_off + 8 <= len(vmg):
                num_titles = struct.unpack(">H", vmg[tt_off : tt_off + 2])[0]
                for t_idx in range(num_titles):
                    ent_off = tt_off + 8 + t_idx * 12
                    if ent_off + 12 > len(vmg):
                        break
                    nr_ch = max(1, struct.unpack(">H", vmg[ent_off + 2 : ent_off + 4])[0])
                    vts_nr = vmg[ent_off + 6]
                    vts_ttn = max(1, vmg[ent_off + 7])
                    pgc_list = vts_pgcs.get(vts_nr, [])
                    base = pgc_list[vts_ttn - 1] if (1 <= vts_ttn <= len(pgc_list)) else (pgc_list[0] if pgc_list else None)
                    if base is not None:
                        global_titles.append(
                            DvdTitle(
                                title_id=t_idx + 1,
                                duration_sec=base.duration_sec,
                                chapters=nr_ch,
                                resolution=base.resolution,
                                aspect_ratio=base.aspect_ratio,
                                fps=base.fps,
                                audio_tracks=base.audio_tracks,
                                source_vts=vts_nr,
                                name=f"Title {t_idx + 1:02d} (VTS_{vts_nr:02d})",
                            )
                        )

    if not global_titles:
        # Flatten VTS PGCs sequentially when VIDEO_TS.IFO is missing or stripped
        next_tid = 1
        for vts_num in sorted(vts_pgcs):
            for pgc in vts_pgcs[vts_num]:
                global_titles.append(
                    DvdTitle(
                        title_id=next_tid,
                        duration_sec=pgc.duration_sec,
                        chapters=pgc.chapters,
                        resolution=pgc.resolution,
                        aspect_ratio=pgc.aspect_ratio,
                        fps=pgc.fps,
                        audio_tracks=pgc.audio_tracks,
                        source_vts=vts_num,
                        name=pgc.name,
                    )
                )
                next_tid += 1

    warnings = (
        "Using pure-Python offline IFO parser (external lsdvd/MakeMKV not found). "
        "Install lsdvd+mplayer+mkvtoolnix on Linux or MakeMKV on Windows to extract lossless MKVs.",
    )
    insp = DvdInspection(
        source_path=str(resolved),
        source_kind=kind,
        backend_used="python_ifo",
        titles=tuple(global_titles),
        warnings=warnings,
    )
    return DvdInspection(
        source_path=insp.source_path,
        source_kind=insp.source_kind,
        backend_used=insp.backend_used,
        titles=insp.titles,
        warnings=insp.warnings,
        report=format_dvd_inspection_report(insp),
    )


def format_ogm_chapters(chapters: Sequence[DvdChapter]) -> str:
    """Build OGM-format chapter text accepted by ``mkvmerge --chapters``."""
    lines: list[str] = []
    for i, ch in enumerate(chapters, start=1):
        t = max(0.0, ch.start_sec)
        hh = int(t // 3600)
        rem = t - hh * 3600
        mm = int(rem // 60)
        ss = rem - mm * 60
        lines.append(f"CHAPTER{i:02d}={hh:02d}:{mm:02d}:{ss:06.3f}")
        lines.append(f"CHAPTER{i:02d}NAME=Chapter {i:02d}")
    return "\n".join(lines) + ("\n" if lines else "")


def format_dvd_inspection_report(insp: DvdInspection) -> str:
    """Format a user-friendly DVD title/chapter/audio inventory table."""
    lines = [
        "=" * 76,
        f"DVD / VIDEO_TS INSPECTION  [backend={insp.backend_used} | type={insp.source_kind}]",
        "=" * 76,
        f"Source : {insp.source_path}",
        f"Titles : {len(insp.titles)} found",
        "-" * 76,
    ]
    if not insp.titles:
        lines.append("  (No titles matched.)")
    for t in insp.titles:
        audio_summary = (
            ", ".join(a.format_desc or f"{a.codec.upper()} {a.channels}ch ({a.language})" for a in t.audio_tracks)
            if t.audio_tracks
            else "none/unknown"
        )
        vts_tag = f" | VTS_{t.source_vts:02d}" if t.source_vts is not None else ""
        lines.append(
            f"  Title {t.title_id:02d} | {fmt_duration(t.duration_sec):>8} | "
            f"{t.chapters:2d} ch | {t.resolution} ({t.aspect_ratio}) @ {t.fps:.2f}fps{vts_tag}"
        )
        lines.append(f"           Audio: {audio_summary}")
    if insp.warnings:
        lines.append("-" * 76)
        for w in insp.warnings:
            lines.append(f"  [!] {w}")
    lines.append("=" * 76)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Public High-Level DVD Inspection & Lossless Extraction
# ---------------------------------------------------------------------------


def _makemkv_source_arg(resolved: Path, kind: str) -> str:
    if kind == "iso":
        return f"iso:{resolved}"
    return f"file:{resolved}"


def inspect_dvd_source(
    source_path: str | Path,
    *,
    min_duration_sec: int = 0,
    backend: str = "auto",
    auto_install_colab: bool = False,
) -> DvdInspection:
    """Inspect a ``VIDEO_TS`` folder, parent DVD folder, or ``.iso`` image."""
    if backend not in DVD_BACKENDS:
        raise ValueError(f"DVD backend must be one of {DVD_BACKENDS}, got {backend!r}")
    resolved, kind = normalize_dvd_source(source_path)

    makemkv_bin = find_makemkvcon()
    if backend in ("auto", "makemkv") and makemkv_bin:
        cmd = [
            makemkv_bin,
            "-r",
            f"--minlength={int(min_duration_sec)}",
            "info",
            _makemkv_source_arg(resolved, kind),
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        if proc.returncode == 0 and ("TINFO:" in proc.stdout or "CINFO:" in proc.stdout):
            return parse_makemkv_info(proc.stdout, source_path=str(resolved))
        if backend == "makemkv":
            raise RuntimeError(f"MakeMKV inspection failed (rc={proc.returncode}): {proc.stderr or proc.stdout}")

    if backend in ("auto", "mplayer_mkvmerge"):
        if shutil.which("lsdvd") is None and auto_install_colab and _is_linux_colab():
            ensure_colab_dvd_tools()
        if shutil.which("lsdvd") is not None:
            proc = subprocess.run(
                ["lsdvd", "-x", "-Ox", str(resolved)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
            )
            if proc.returncode == 0 and "<lsdvd" in proc.stdout:
                insp = parse_lsdvd_xml(proc.stdout, source_path=str(resolved))
                if min_duration_sec > 0:
                    kept = tuple(t for t in insp.titles if t.duration_sec >= min_duration_sec)
                    insp = DvdInspection(
                        source_path=insp.source_path,
                        source_kind=insp.source_kind,
                        backend_used=insp.backend_used,
                        titles=kept,
                        warnings=insp.warnings,
                    )
                    insp = DvdInspection(
                        source_path=insp.source_path,
                        source_kind=insp.source_kind,
                        backend_used=insp.backend_used,
                        titles=insp.titles,
                        warnings=insp.warnings,
                        report=format_dvd_inspection_report(insp),
                    )
                return insp
            if backend == "mplayer_mkvmerge":
                raise RuntimeError(f"lsdvd inspection failed: {proc.stderr.strip()}")

    # Offline pure-Python IFO parser fallback (works on Windows/Linux with zero external tools)
    insp = parse_ifo_directory(resolved)
    if min_duration_sec > 0:
        kept = tuple(t for t in insp.titles if t.duration_sec >= min_duration_sec)
        insp = DvdInspection(
            source_path=insp.source_path,
            source_kind=insp.source_kind,
            backend_used=insp.backend_used,
            titles=kept,
            warnings=insp.warnings,
        )
        insp = DvdInspection(
            source_path=insp.source_path,
            source_kind=insp.source_kind,
            backend_used=insp.backend_used,
            titles=insp.titles,
            warnings=insp.warnings,
            report=format_dvd_inspection_report(insp),
        )
    return insp


def _parse_title_selection(
    titles: str | int | Sequence[int],
    available: Sequence[DvdTitle],
    min_duration_sec: int,
) -> list[DvdTitle]:
    if isinstance(titles, str):
        raw = titles.strip().lower()
        if raw in ("", "all"):
            selected = [t for t in available if t.duration_sec >= min_duration_sec]
            if not selected and available:
                # If everything was shorter than min_duration_sec, fall back to the longest title
                selected = [max(available, key=lambda t: t.duration_sec)]
            return selected
        wanted_ids = [int(tok.strip()) for tok in raw.split(",") if tok.strip().isdigit()]
    elif isinstance(titles, int):
        wanted_ids = [titles]
    else:
        wanted_ids = [int(x) for x in titles]

    if not wanted_ids:
        raise ValueError(f"Invalid DVD title selection: {titles!r}. Use 'all' or 1-based IDs like '1,2'.")
    by_id = {t.title_id: t for t in available}
    result: list[DvdTitle] = []
    for tid in wanted_ids:
        if tid not in by_id:
            raise ValueError(
                f"DVD title {tid} not found. Available title IDs: {[t.title_id for t in available]}"
            )
        result.append(by_id[tid])
    return result


def extract_dvd_to_mkv(
    source_path: str | Path,
    output_dir: str | Path,
    *,
    titles: str | int | Sequence[int] = "all",
    min_duration_sec: int = 60,
    backend: str = "auto",
    auto_install_colab: bool = True,
    local_tmp_dir: str | Path | None = None,
) -> list[Path]:
    """Losslessly extract title-accurate MKV files from a ``VIDEO_TS`` folder or ``.iso``.

    Never blindly concatenates raw VOBs across titles. Supports MakeMKV CLI
    (``makemkvcon64.exe`` / ``makemkvcon``), Colab Linux ``mplayer -dumpstream`` +
    ``dvdxchap`` + ``mkvmerge``, and optional FFmpeg 7+ ``-f dvdvideo``.
    """
    if backend not in DVD_BACKENDS:
        raise ValueError(f"DVD backend must be one of {DVD_BACKENDS}, got {backend!r}")

    resolved, kind = normalize_dvd_source(source_path)
    out_root = Path(output_dir).expanduser()
    out_root.mkdir(parents=True, exist_ok=True)
    disc_stem = sanitize_filename_tag(
        resolved.parent.name if resolved.name.upper() == "VIDEO_TS" else resolved.stem
    )

    makemkv_bin = find_makemkvcon()

    # Select extraction backend
    chosen = backend
    if chosen == "auto":
        if makemkv_bin:
            chosen = "makemkv"
        else:
            if auto_install_colab and _is_linux_colab():
                ensure_colab_dvd_tools()
            if shutil.which("mplayer") is not None:
                chosen = "mplayer_mkvmerge"
            elif ffmpeg_supports_dvdvideo():
                chosen = "ffmpeg_dvdvideo"
            else:
                raise RuntimeError(
                    "No lossless DVD extraction backend available.\n"
                    "- On Windows: install MakeMKV (makemkvcon64.exe) from https://www.makemkv.com/\n"
                    "- On Linux/Colab: run `apt-get install -y lsdvd mplayer mkvtoolnix ogmtools`."
                )

    insp = inspect_dvd_source(
        resolved,
        min_duration_sec=0,
        backend=chosen if chosen in ("makemkv", "mplayer_mkvmerge") else "auto",
        auto_install_colab=auto_install_colab,
    )
    selected = _parse_title_selection(titles, insp.titles, min_duration_sec=min_duration_sec)
    if not selected:
        raise RuntimeError(f"No DVD titles selected from {resolved}")

    created: list[Path] = []
    use_staging = local_tmp_dir is not None
    staging_root = Path(local_tmp_dir) / "dvd_extract_tmp" if use_staging else Path(tempfile.mkdtemp(prefix="dvd_extract_"))
    staging_root.mkdir(parents=True, exist_ok=True)

    try:
        if chosen == "makemkv":
            if not makemkv_bin:
                raise RuntimeError("MakeMKV backend requested, but makemkvcon64.exe / makemkvcon was not found.")
            src_arg = _makemkv_source_arg(resolved, kind)
            before_files = set(out_root.glob("*.mkv"))
            if isinstance(titles, str) and titles.strip().lower() == "all":
                run_cmd(
                    [
                        makemkv_bin,
                        "-r",
                        f"--minlength={int(min_duration_sec)}",
                        "mkv",
                        src_arg,
                        "all",
                        str(out_root),
                    ],
                    label="MakeMKV Extract All Titles",
                )
            else:
                for t in selected:
                    mkv_tid = t.makemkv_title_id if t.makemkv_title_id is not None else (t.title_id - 1)
                    run_cmd(
                        [
                            makemkv_bin,
                            "-r",
                            "--minlength=0",
                            "mkv",
                            src_arg,
                            str(mkv_tid),
                            str(out_root),
                        ],
                        label=f"MakeMKV Extract Title {t.title_id}",
                    )
            after_files = sorted(set(out_root.glob("*.mkv")) - before_files)
            for mkv in after_files:
                probe_valid_video(mkv, f"DVD Extract ({mkv.name})")
                created.append(mkv)
            return created

        if chosen == "mplayer_mkvmerge":
            if shutil.which("mplayer") is None:
                if auto_install_colab and _is_linux_colab():
                    ensure_colab_dvd_tools()
                if shutil.which("mplayer") is None:
                    raise RuntimeError("mplayer is required for Linux DVD extraction (apt install mplayer).")
            has_mkvmerge = shutil.which("mkvmerge") is not None
            has_dvdxchap = shutil.which("dvdxchap") is not None

            for t in selected:
                tmp_vob = staging_root / f"{disc_stem}_t{t.title_id:02d}.vob"
                tmp_chap = staging_root / f"{disc_stem}_t{t.title_id:02d}_chapters.txt"
                tmp_mkv = staging_root / f"{disc_stem}_title_{t.title_id:02d}.mkv"
                final_mkv = out_root / tmp_mkv.name

                print(f"[DVD Extract] Title {t.title_id:02d} ({fmt_duration(t.duration_sec)}) -> {final_mkv.name}")
                run_cmd(
                    [
                        "mplayer",
                        "-nocache",
                        "-really-quiet",
                        f"dvd://{t.title_id}",
                        "-dvd-device",
                        str(resolved),
                        "-dumpstream",
                        "-dumpfile",
                        str(tmp_vob),
                    ],
                    label=f"mplayer dumpstream Title {t.title_id}",
                )

                # Extract chapters via dvdxchap or synthesize from lsdvd chapter durations
                chap_file: Path | None = None
                if has_dvdxchap:
                    proc = subprocess.run(
                        ["dvdxchap", "-t", str(t.title_id), str(resolved)],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        errors="replace",
                    )
                    if proc.returncode == 0 and "CHAPTER01=" in proc.stdout:
                        tmp_chap.write_text(proc.stdout, encoding="utf-8")
                        chap_file = tmp_chap
                if chap_file is None and t.chapter_list:
                    tmp_chap.write_text(format_ogm_chapters(t.chapter_list), encoding="utf-8")
                    chap_file = tmp_chap

                if has_mkvmerge:
                    mux_cmd: list[str | Path] = ["mkvmerge", "-o", tmp_mkv]
                    if chap_file is not None:
                        mux_cmd.extend(["--chapters", chap_file])
                    mux_cmd.append(tmp_vob)
                    run_cmd(mux_cmd, label=f"mkvmerge wrap Title {t.title_id}")
                else:
                    run_cmd(
                        [
                            "ffmpeg",
                            "-y",
                            "-fflags",
                            "+genpts",
                            "-i",
                            str(tmp_vob),
                            "-map",
                            "0:v:0",
                            "-map",
                            "0:a?",
                            "-c",
                            "copy",
                            str(tmp_mkv),
                        ],
                        label=f"FFmpeg lossless MKV wrap Title {t.title_id}",
                    )

                probe_valid_video(tmp_mkv, f"DVD Extract Title {t.title_id}")
                atomic_copy_to_drive(tmp_mkv, final_mkv)
                tmp_vob.unlink(missing_ok=True)
                tmp_mkv.unlink(missing_ok=True)
                tmp_chap.unlink(missing_ok=True)
                created.append(final_mkv)
            return created

        # Optional FFmpeg 7.0+ dvdvideo demuxer backend
        if not ffmpeg_supports_dvdvideo():
            raise RuntimeError("FFmpeg 'dvdvideo' demuxer is not available in this FFmpeg build.")
        for t in selected:
            tmp_mkv = staging_root / f"{disc_stem}_title_{t.title_id:02d}.mkv"
            final_mkv = out_root / tmp_mkv.name
            run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "dvdvideo",
                    "-title",
                    str(t.title_id),
                    "-i",
                    str(resolved),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a?",
                    "-c",
                    "copy",
                    str(tmp_mkv),
                ],
                label=f"FFmpeg dvdvideo Extract Title {t.title_id}",
            )
            probe_valid_video(tmp_mkv, f"DVD Extract Title {t.title_id}")
            atomic_copy_to_drive(tmp_mkv, final_mkv)
            tmp_mkv.unlink(missing_ok=True)
            created.append(final_mkv)
        return created
    finally:
        if not use_staging:
            shutil.rmtree(staging_root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Multi-MV Chapter Splitter & Lossless Timestamp Remuxer
# ---------------------------------------------------------------------------


def split_mkv_by_chapters(
    mkv_path: str | Path,
    output_dir: str | Path,
    *,
    min_chapter_sec: float = 30.0,
) -> list[Path]:
    """Split a multi-video compilation MKV into per-chapter lossless MKVs.

    Uses ``mkvmerge -o "<dir>/<stem>_ch%03d.mkv" --split chapters:all`` when available
    and falls back cleanly to ``ffprobe -show_chapters`` + ``ffmpeg -c copy``.
    """
    src = Path(mkv_path)
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError(f"MKV file missing or empty: {src}")
    out_root = Path(output_dir).expanduser()
    out_root.mkdir(parents=True, exist_ok=True)
    stem = sanitize_filename_tag(src.stem)

    kept: list[Path] = []
    if shutil.which("mkvmerge") is not None:
        pattern = str(out_root / f"{stem}_ch%03d.mkv")
        run_cmd(
            ["mkvmerge", "-o", pattern, "--split", "chapters:all", str(src)],
            label="mkvmerge Split Chapters",
        )
        candidates = sorted(out_root.glob(f"{stem}_ch*.mkv"))
        for part in candidates:
            info = probe_valid_video(part, f"Chapter Split ({part.name})", raise_on_error=False)
            if info is None or info.duration < min_chapter_sec:
                part.unlink(missing_ok=True)
                continue
            kept.append(part)
        return kept

    # FFmpeg fallback via ffprobe -show_chapters
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_chapters",
            str(src),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe -show_chapters failed on {src}: {proc.stderr.strip()}")
    chapters = json.loads(proc.stdout).get("chapters", []) or []
    if not chapters:
        raise RuntimeError(f"No chapters found in {src} to split.")

    for idx, ch in enumerate(chapters, start=1):
        start_s = float(ch.get("start_time") or 0.0)
        end_s = float(ch.get("end_time") or 0.0)
        if end_s - start_s < min_chapter_sec:
            continue
        dst = out_root / f"{stem}_ch{idx:03d}.mkv"
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{start_s:.3f}",
                "-to",
                f"{end_s:.3f}",
                "-i",
                str(src),
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c",
                "copy",
                str(dst),
            ],
            label=f"FFmpeg Chapter Split {idx:03d}",
        )
        probe_valid_video(dst, f"Chapter Split {idx:03d}")
        kept.append(dst)
    return kept


def build_remux_cmd(
    src_path: str | Path,
    dst_path: str | Path,
    *,
    audio_track_index: int | None = None,
    fix_pts: bool = True,
) -> list[str]:
    """Build lossless FFmpeg remux command with optional PTS regeneration & track selection."""
    cmd = ["ffmpeg", "-y"]
    if fix_pts:
        cmd.extend(["-fflags", "+genpts"])
    cmd.extend(["-i", str(src_path), "-map", "0:v:0"])
    if audio_track_index is not None:
        if int(audio_track_index) < 0:
            raise ValueError(f"audio_track_index must be >= 0, got {audio_track_index!r}")
        cmd.extend(["-map", f"0:a:{int(audio_track_index)}"])
    else:
        cmd.extend(["-map", "0:a?"])
    cmd.extend(["-c", "copy"])
    if str(dst_path).lower().endswith(".mp4"):
        cmd.extend(["-movflags", "+faststart"])
    cmd.append(str(dst_path))
    return cmd


def remux_and_fix_timestamps(
    src_path: str | Path,
    dst_path: str | Path | None = None,
    *,
    container: str = "mkv",
    audio_track_index: int | None = None,
    fix_pts: bool = True,
) -> Path:
    """Losslessly remux ``.vob/.ts/.m2ts/.mpg/.mkv/.mov`` and regenerate broken PTS."""
    ext = container.lower().lstrip(".")
    if ext not in ("mkv", "mp4", "mov"):
        raise ValueError(f"container must be 'mkv', 'mp4', or 'mov', got {container!r}")
    src = Path(src_path)
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError(f"Source file missing or empty: {src}")

    target = Path(dst_path) if dst_path is not None else src.with_name(f"{src.stem}_remux.{ext}")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(target.stem + ".tmp_remux" + target.suffix)
    cmd = build_remux_cmd(
        src,
        staging,
        audio_track_index=audio_track_index,
        fix_pts=fix_pts,
    )
    try:
        run_cmd(cmd, label="Lossless Timestamp Remux")
    except Exception:
        staging.unlink(missing_ok=True)
        raise

    probe_valid_video(staging, "Lossless Timestamp Remux")
    os.replace(staging, target)
    return target


# ---------------------------------------------------------------------------
# Standalone CLI (Windows & Linux)
# ---------------------------------------------------------------------------


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline.dvd_tools",
        description="Lossless VIDEO_TS / DVD ISO to MKV extractor, chapter splitter & timestamp remuxer",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_insp = sub.add_parser("inspect", help="Inspect titles, chapters, and audio tracks in VIDEO_TS or .iso")
    p_insp.add_argument("source", help="Path to VIDEO_TS folder, DVD root folder, or .iso file")
    p_insp.add_argument("--min-duration", type=int, default=0, help="Filter titles shorter than N seconds")
    p_insp.add_argument("--backend", choices=DVD_BACKENDS, default="auto")

    p_ext = sub.add_parser("extract", help="Losslessly extract DVD titles to MKV")
    p_ext.add_argument("source", help="Path to VIDEO_TS folder, DVD root folder, or .iso file")
    p_ext.add_argument("output_dir", help="Destination directory for extracted .mkv files")
    p_ext.add_argument("--titles", default="all", help="'all' or comma-separated 1-based title IDs e.g. '1,2'")
    p_ext.add_argument("--min-duration", type=int, default=60, help="Minimum title length in seconds when titles=all")
    p_ext.add_argument("--backend", choices=DVD_BACKENDS, default="auto")

    p_split = sub.add_parser("split-chapters", help="Split multi-MV compilation MKV by chapters (lossless)")
    p_split.add_argument("mkv", help="Path to input .mkv file")
    p_split.add_argument("output_dir", help="Destination directory for per-chapter .mkv files")
    p_split.add_argument("--min-chapter", type=float, default=30.0, help="Drop chapters shorter than N seconds")

    p_remux = sub.add_parser("remux", help="Lossless remux with +genpts timestamp repair")
    p_remux.add_argument("src", help="Path to .vob/.ts/.m2ts/.mpg/.mkv/.mov file")
    p_remux.add_argument("--output", default=None, help="Output file path")
    p_remux.add_argument("--container", choices=("mkv", "mp4", "mov"), default="mkv")
    p_remux.add_argument("--audio-track", type=int, default=None, help="0-based audio track index to keep")
    p_remux.add_argument("--no-fix-pts", action="store_true", help="Disable -fflags +genpts")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_cli_parser()
    args = parser.parse_args(argv)

    if args.command == "inspect":
        insp = inspect_dvd_source(
            args.source,
            min_duration_sec=args.min_duration,
            backend=args.backend,
        )
        print(insp.report)
        return 0

    if args.command == "extract":
        outputs = extract_dvd_to_mkv(
            args.source,
            args.output_dir,
            titles=args.titles,
            min_duration_sec=args.min_duration,
            backend=args.backend,
            auto_install_colab=False,
        )
        print(f"Extracted {len(outputs)} lossless MKV file(s):")
        for p in outputs:
            print(f"  - {p}")
        return 0

    if args.command == "split-chapters":
        outputs = split_mkv_by_chapters(
            args.mkv,
            args.output_dir,
            min_chapter_sec=args.min_chapter,
        )
        print(f"Created {len(outputs)} chapter MKV file(s):")
        for p in outputs:
            print(f"  - {p}")
        return 0

    if args.command == "remux":
        out = remux_and_fix_timestamps(
            args.src,
            args.output,
            container=args.container,
            audio_track_index=args.audio_track,
            fix_pts=not args.no_fix_pts,
        )
        print(f"Remuxed cleanly -> {out}")
        return 0

    return 1


__all__ = [
    "DVD_BACKENDS",
    "DvdAudioTrack",
    "DvdChapter",
    "DvdTitle",
    "DvdInspection",
    "normalize_dvd_source",
    "find_makemkvcon",
    "ffmpeg_supports_dvdvideo",
    "ensure_colab_dvd_tools",
    "parse_lsdvd_xml",
    "parse_makemkv_info",
    "parse_vts_ifo_bytes",
    "parse_ifo_directory",
    "format_ogm_chapters",
    "format_dvd_inspection_report",
    "inspect_dvd_source",
    "extract_dvd_to_mkv",
    "split_mkv_by_chapters",
    "build_remux_cmd",
    "remux_and_fix_timestamps",
]

if __name__ == "__main__":
    raise SystemExit(main())

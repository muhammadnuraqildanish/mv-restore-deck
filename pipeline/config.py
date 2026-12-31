"""Typed configuration, resolution math, quality presets, and Drive file discovery.

Zero mutable module-level pipeline state: every setting lives in immutable dataclasses
passed explicitly between stages so changing notebook form values never leaves stale state.
"""

from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pipeline.media_tools import (
    VIDEO_EXTENSIONS,
    format_bytes,
    parse_timestamp_seconds,
)

if TYPE_CHECKING:
    from pipeline.media_tools import VideoProbe

# ---------------------------------------------------------------------------
# Allowed Option Enumerations
# ---------------------------------------------------------------------------

TARGET_RES_OPTIONS: tuple[str, ...] = (
    "auto_4K",
    "auto_1080p",
    "4K",
    "1080p",
    "4K_4:3",
    "1080p_4:3",
)

QUALITY_PRESET_OPTIONS: tuple[str, ...] = (
    "custom",
    "dvd_best_quality",
    "4k_fast_turbo",
    "1080p_balanced",
    "a100_g4_max_fidelity",
)

UPSCALER_ENGINE_OPTIONS: tuple[str, ...] = ("flashvsr_plus", "seedvr2")
VSR_MODE_OPTIONS: tuple[str, ...] = ("turbo", "base", "v1")
TEMPORAL_COMPRESSION_OPTIONS: tuple[int, ...] = (4, 2, 1)

# Verified SeedVR2 checkpoints (FP16 for A100/G4 + FP8 mixed & GGUF for L4/T4)
SEEDVR2_FP16_MODELS: tuple[str, ...] = (
    "seedvr2_ema_7b_sharp_fp16.safetensors",
    "seedvr2_ema_7b_fp16.safetensors",
    "seedvr2_ema_3b_fp16.safetensors",
)
SEEDVR2_FP8_AND_GGUF_MODELS: tuple[str, ...] = (
    "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
    "seedvr2_ema_3b-Q8_0.gguf",
    "seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors",
    "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
    "seedvr2_ema_7b_sharp-Q4_K_M.gguf",
    "seedvr2_ema_7b-Q4_K_M.gguf",
)
SEEDVR2_ALLOWED_MODELS: tuple[str, ...] = (
    *SEEDVR2_FP8_AND_GGUF_MODELS,
    *SEEDVR2_FP16_MODELS,
)

SEEDVR2_COLOR_CORRECTION_OPTIONS: tuple[str, ...] = (
    "lab",
    "wavelet",
    "wavelet_adaptive",
    "hsv",
    "adain",
    "none",
)

INTERP_ENGINE_OPTIONS: tuple[str, ...] = ("gimm_vfi", "rife")
INTERP_MULTI_OPTIONS: tuple[int, ...] = (1, 2, 4)

EXPORT_FORMAT_OPTIONS: tuple[str, ...] = (
    "h265_10bit",
    "h264_compat",
    "prores_422_hq",
)
AUDIO_MODE_OPTIONS: tuple[str, ...] = (
    "copy_original",
    "aac_256k",
    "aac_320k",
)
FILM_GRAIN_OPTIONS: tuple[str, ...] = (
    "none",
    "subtle_35mm",
    "medium_35mm",
    "heavy_35mm",
)
GPU_PROFILE_OPTIONS: tuple[str, ...] = (
    "auto",
    "L4",
    "A100_40GB",
    "A100_80GB",
    "H100",
    "G4",
    "T4",
)

_UNSAFE_FS_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")


# ---------------------------------------------------------------------------
# Resolution Profiles & Auto-Aspect Divisible-by-128 Canvas Math
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ResolutionProfile:
    """Resolved target & intermediate FlashVSR+ canvas geometry."""

    name: str
    flash_w: int
    flash_h: int
    final_w: int
    final_h: int
    decode_every: int
    ds_scale: float
    is_4k_tier: bool
    aspect_label: str
    safe_tag: str

    def __post_init__(self) -> None:
        if self.flash_w <= 0 or self.flash_h <= 0:
            raise ValueError(f"Invalid FlashVSR+ canvas dimensions: {self.flash_w}x{self.flash_h}")
        if self.flash_w % 128 != 0 or self.flash_h % 128 != 0:
            raise ValueError(
                f"FlashVSR+ requires width & height divisible by 128, got {self.flash_w}x{self.flash_h}"
            )
        if self.final_w <= 0 or self.final_h <= 0 or self.final_w % 2 != 0 or self.final_h % 2 != 0:
            raise ValueError(f"Final dimensions must be positive even integers: {self.final_w}x{self.final_h}")
        if self.decode_every <= 0 or self.decode_every % 4 != 0:
            raise ValueError(f"decode_every must be a positive multiple of 4, got {self.decode_every}")

    @property
    def flash_pixels(self) -> int:
        return self.flash_w * self.flash_h

    @property
    def final_aspect(self) -> float:
        return self.final_w / self.final_h

    @property
    def flash_aspect(self) -> float:
        return self.flash_w / self.flash_h

    @property
    def aspect_distortion_pct(self) -> float:
        return abs(self.flash_aspect - self.final_aspect) / self.final_aspect * 100.0


EXPLICIT_RESOLUTION_PROFILES: dict[str, ResolutionProfile] = {
    "4K": ResolutionProfile(
        name="4K",
        flash_w=3840,
        flash_h=2176,
        final_w=3840,
        final_h=2160,
        decode_every=16,
        ds_scale=0.25,
        is_4k_tier=True,
        aspect_label="16:9",
        safe_tag="4K",
    ),
    "1080p": ResolutionProfile(
        name="1080p",
        flash_w=1920,
        flash_h=1024,
        final_w=1920,
        final_h=1080,
        decode_every=28,
        ds_scale=0.5,
        is_4k_tier=False,
        aspect_label="16:9",
        safe_tag="1080p",
    ),
    "4K_4:3": ResolutionProfile(
        name="4K_4:3",
        flash_w=2944,
        flash_h=2176,
        final_w=2880,
        final_h=2160,
        decode_every=16,
        ds_scale=0.25,
        is_4k_tier=True,
        aspect_label="4:3",
        safe_tag="4K_4x3",
    ),
    "1080p_4:3": ResolutionProfile(
        name="1080p_4:3",
        flash_w=1536,
        flash_h=1152,
        final_w=1440,
        final_h=1080,
        decode_every=28,
        ds_scale=0.5,
        is_4k_tier=False,
        aspect_label="4:3",
        safe_tag="1080p_4x3",
    ),
}


def sanitize_filename_tag(tag: str) -> str:
    """Make a tag Windows/Google Drive safe (replaces ``:`` with ``x`` and strips unsafe chars)."""
    replaced = tag.replace(":", "x")
    cleaned = _UNSAFE_FS_CHARS_RE.sub("_", replaced)
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._")
    return cleaned or "run"


def _ceil_128(val: int) -> int:
    return max(128, int(math.ceil(val / 128.0)) * 128)


def _round_even(val: float) -> int:
    return max(2, int(round(val / 2.0)) * 2)


def _choose_oversampled_canvas(
    final_w: int,
    final_h: int,
    target_dar: float,
    *,
    is_4k_tier: bool,
) -> tuple[int, int]:
    """Compute a divisible-by-128 FlashVSR+ canvas >= ``(final_w, final_h)`` with minimal aspect error."""
    base_w = _ceil_128(final_w)
    base_h = _ceil_128(final_h)
    max_pixels = (3840 * 2176) if is_4k_tier else (2048 * 1152)

    candidates: list[tuple[float, int, int, int]] = []
    for dw in (0, 128, 256):
        for dh in (0, 128, 256):
            w = base_w + dw
            h = base_h + dh
            area = w * h
            # Always include the minimum base candidate; bound extra padding to tier VRAM budget
            if (dw > 0 or dh > 0) and area > max_pixels:
                continue
            ratio_err = abs((w / h) - target_dar) / max(1e-6, target_dar)
            candidates.append((ratio_err, area, w, h))

    candidates.sort(key=lambda item: (round(item[0], 5), item[1]))
    _, _, best_w, best_h = candidates[0]
    return best_w, best_h


def compute_resolution_profile(
    target_res: str,
    *,
    source_probe: VideoProbe | None = None,
    source_width: int | None = None,
    source_height: int | None = None,
    sar_num: int = 1,
    sar_den: int = 1,
    dar: float | None = None,
) -> ResolutionProfile:
    """Resolve explicit or ``auto_1080p`` / ``auto_4K`` target into a ``ResolutionProfile``."""
    if target_res not in TARGET_RES_OPTIONS:
        raise ValueError(
            f"TARGET_RES must be one of {TARGET_RES_OPTIONS}, got {target_res!r}"
        )

    if target_res in EXPLICIT_RESOLUTION_PROFILES:
        return EXPLICIT_RESOLUTION_PROFILES[target_res]

    is_4k = target_res == "auto_4K"
    decode_every = 16 if is_4k else 28
    ds_scale = 0.25 if is_4k else 0.5
    tier_prefix = "4K" if is_4k else "1080p"

    # Determine effective display aspect ratio (DAR) from probe or explicit dimensions/SAR
    eff_dar: float | None = dar if (dar is not None and dar > 0) else None
    if eff_dar is None and source_probe is not None:
        if source_probe.dar > 0:
            eff_dar = source_probe.dar
        elif source_probe.width > 0 and source_probe.height > 0:
            eff_dar = (source_probe.width * source_probe.sar) / source_probe.height
    if eff_dar is None and source_width and source_height and source_width > 0 and source_height > 0:
        eff_sar = (sar_num / sar_den) if sar_den > 0 else 1.0
        eff_dar = (source_width * eff_sar) / source_height
    if eff_dar is None or not math.isfinite(eff_dar) or eff_dar <= 0:
        eff_dar = 16.0 / 9.0

    # Snap near-standard 4:3 (~1.333) and 16:9 (~1.778) cleanly
    if abs(eff_dar - (4.0 / 3.0)) / (4.0 / 3.0) <= 0.045:
        base = EXPLICIT_RESOLUTION_PROFILES["4K_4:3" if is_4k else "1080p_4:3"]
        return replace(base, name=target_res)

    if abs(eff_dar - (16.0 / 9.0)) / (16.0 / 9.0) <= 0.045:
        if is_4k:
            base = EXPLICIT_RESOLUTION_PROFILES["4K"]
            return replace(base, name=target_res)
        # 2048x1152 is exact 16:9, divisible by 128, and strictly oversamples >= 1920x1080
        return ResolutionProfile(
            name=target_res,
            flash_w=2048,
            flash_h=1152,
            final_w=1920,
            final_h=1080,
            decode_every=28,
            ds_scale=0.5,
            is_4k_tier=False,
            aspect_label="16:9",
            safe_tag="1080p",
        )

    # Custom aspect ratio (2.39:1 cinemascope, 1.85:1, 1:1 square, 9:16 portrait, etc.)
    if eff_dar >= 1.0:
        box_w, box_h = (3840, 2160) if is_4k else (1920, 1080)
    else:
        box_w, box_h = (2160, 3840) if is_4k else (1080, 1920)

    if eff_dar >= (box_w / box_h):
        final_w = box_w
        final_h = _round_even(box_w / eff_dar)
    else:
        final_h = box_h
        final_w = _round_even(box_h * eff_dar)

    flash_w, flash_h = _choose_oversampled_canvas(
        final_w, final_h, eff_dar, is_4k_tier=is_4k
    )
    aspect_label = f"{eff_dar:.2f}:1"
    safe_tag = sanitize_filename_tag(f"{tier_prefix}_{final_w}x{final_h}")
    return ResolutionProfile(
        name=target_res,
        flash_w=flash_w,
        flash_h=flash_h,
        final_w=final_w,
        final_h=final_h,
        decode_every=decode_every,
        ds_scale=ds_scale,
        is_4k_tier=is_4k,
        aspect_label=aspect_label,
        safe_tag=safe_tag,
    )


# ---------------------------------------------------------------------------
# Quality Presets & PipelineConfig
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QualityPreset:
    """Named high-level preset that fills recommended defaults for common workflows."""

    name: str
    description: str
    target_res: str | None = None
    upscaler_engine: str | None = None
    vsr_mode: str | None = None
    temporal_compression: int | None = None
    seedvr2_model: str | None = None
    seedvr2_color_correction: str | None = None
    interp_engine: str | None = None
    interp_multi: int | None = None
    export_format: str | None = None
    audio_mode: str | None = None
    film_grain: str | None = None
    chunk_seconds: int | None = None
    recommended_gpus: tuple[str, ...] = ()


QUALITY_PRESETS: dict[str, QualityPreset] = {
    "custom": QualityPreset(
        name="custom",
        description="Use your exact manual form settings without preset overrides.",
        recommended_gpus=("L4", "A100_40GB", "A100_80GB", "G4", "T4"),
    ),
    "dvd_best_quality": QualityPreset(
        name="dvd_best_quality",
        description=(
            "Best DVD/SD restoration quality on L4/A100/G4: SeedVR2 7B Sharp (FP8 mixed), "
            "auto 4K aspect-preserving canvas, native film cadence (no forced 2x), 10-bit H.265."
        ),
        target_res="auto_4K",
        upscaler_engine="seedvr2",
        seedvr2_model="seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
        seedvr2_color_correction="lab",
        interp_engine="gimm_vfi",
        interp_multi=1,
        export_format="h265_10bit",
        audio_mode="copy_original",
        chunk_seconds=30,
        recommended_gpus=("L4", "A100_40GB", "A100_80GB", "G4"),
    ),
    "4k_fast_turbo": QualityPreset(
        name="4k_fast_turbo",
        description=(
            "Fast 4K streaming upscale + smooth 2x motion: FlashVSR+ Turbo + RIFE v4.25 2x "
            "(safe on Colab L4 22 GiB VRAM & super fast on A100/G4)."
        ),
        target_res="auto_4K",
        upscaler_engine="flashvsr_plus",
        vsr_mode="turbo",
        temporal_compression=4,
        interp_engine="rife",
        interp_multi=2,
        export_format="h265_10bit",
        audio_mode="copy_original",
        chunk_seconds=30,
        recommended_gpus=("L4", "A100_40GB", "A100_80GB", "G4"),
    ),
    "1080p_balanced": QualityPreset(
        name="1080p_balanced",
        description=(
            "Balanced 1080p quality & speed: FlashVSR+ Base + GIMM-VFI 2x + 10-bit H.265 "
            "(fits comfortably in L4 22 GiB VRAM and 53 GB RAM)."
        ),
        target_res="auto_1080p",
        upscaler_engine="flashvsr_plus",
        vsr_mode="base",
        temporal_compression=4,
        interp_engine="gimm_vfi",
        interp_multi=2,
        export_format="h265_10bit",
        audio_mode="copy_original",
        chunk_seconds=30,
        recommended_gpus=("L4", "A100_40GB", "A100_80GB", "G4"),
    ),
    "a100_g4_max_fidelity": QualityPreset(
        name="a100_g4_max_fidelity",
        description=(
            "Uncompromised 4K fidelity for A100-80GB / G4 (96 GB): SeedVR2 7B Sharp full FP16 "
            "+ GIMM-VFI 2x + 60s chunks + 10-bit H.265."
        ),
        target_res="auto_4K",
        upscaler_engine="seedvr2",
        seedvr2_model="seedvr2_ema_7b_sharp_fp16.safetensors",
        seedvr2_color_correction="lab",
        interp_engine="gimm_vfi",
        interp_multi=2,
        export_format="h265_10bit",
        audio_mode="copy_original",
        chunk_seconds=60,
        recommended_gpus=("A100_80GB", "G4", "A100_40GB"),
    ),
}


@dataclass(frozen=True)
class PipelineConfig:
    """Immutable, validated configuration for a single video pipeline run."""

    work_dir: str = "/content/drive/MyDrive/upscale"
    input_video: str = "input.mp4"
    quality_preset: str = "custom"
    target_res: str = "auto_4K"
    gpu_profile: str = "auto"
    use_deinterlace: bool = False
    upscaler_engine: str = "flashvsr_plus"
    vsr_mode: str = "turbo"
    temporal_compression: int = 4
    seedvr2_model: str = "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors"
    seedvr2_color_correction: str = "lab"
    interp_engine: str = "gimm_vfi"
    interp_multi: int = 2
    export_format: str = "h265_10bit"
    audio_mode: str = "copy_original"
    film_grain: str = "none"
    test_start_time: str = "0"
    test_seconds: int = 0
    chunk_seconds: int = 30
    auto_disconnect: bool = False
    local_tmp_dir: str = "/content/combo_b_tmp"

    def __post_init__(self) -> None:
        # Normalize integer/string inputs safely without mutating external globals
        object.__setattr__(self, "work_dir", str(self.work_dir))
        object.__setattr__(self, "local_tmp_dir", str(self.local_tmp_dir))
        object.__setattr__(self, "temporal_compression", int(self.temporal_compression))
        object.__setattr__(self, "interp_multi", int(self.interp_multi))
        object.__setattr__(self, "test_seconds", int(self.test_seconds))
        object.__setattr__(self, "chunk_seconds", int(self.chunk_seconds))
        object.__setattr__(self, "test_start_time", str(self.test_start_time))
        self.validate()

    def validate(self) -> None:
        if self.quality_preset not in QUALITY_PRESET_OPTIONS:
            raise ValueError(
                f"QUALITY_PRESET must be one of {QUALITY_PRESET_OPTIONS}, got {self.quality_preset!r}"
            )
        if self.target_res not in TARGET_RES_OPTIONS:
            raise ValueError(
                f"TARGET_RES must be one of {TARGET_RES_OPTIONS}, got {self.target_res!r}"
            )
        if self.gpu_profile not in GPU_PROFILE_OPTIONS:
            raise ValueError(
                f"GPU_PROFILE must be one of {GPU_PROFILE_OPTIONS}, got {self.gpu_profile!r}"
            )
        if self.upscaler_engine not in UPSCALER_ENGINE_OPTIONS:
            raise ValueError(
                f"UPSCALER_ENGINE must be one of {UPSCALER_ENGINE_OPTIONS}, got {self.upscaler_engine!r}"
            )
        if self.vsr_mode not in VSR_MODE_OPTIONS:
            raise ValueError(
                f"VSR_MODE must be one of {VSR_MODE_OPTIONS}, got {self.vsr_mode!r}"
            )
        if self.temporal_compression not in TEMPORAL_COMPRESSION_OPTIONS:
            raise ValueError(
                f"TEMPORAL_COMPRESSION must be one of {TEMPORAL_COMPRESSION_OPTIONS}, "
                f"got {self.temporal_compression!r}"
            )
        if self.seedvr2_model not in SEEDVR2_ALLOWED_MODELS:
            raise ValueError(
                f"SEEDVR2_MODEL must be one of {SEEDVR2_ALLOWED_MODELS}, got {self.seedvr2_model!r}"
            )
        if self.seedvr2_color_correction not in SEEDVR2_COLOR_CORRECTION_OPTIONS:
            raise ValueError(
                f"SEEDVR2_COLOR_CORRECTION must be one of {SEEDVR2_COLOR_CORRECTION_OPTIONS}, "
                f"got {self.seedvr2_color_correction!r}"
            )
        if self.interp_engine not in INTERP_ENGINE_OPTIONS:
            raise ValueError(
                f"INTERP_ENGINE must be one of {INTERP_ENGINE_OPTIONS}, got {self.interp_engine!r}"
            )
        if self.interp_multi not in INTERP_MULTI_OPTIONS:
            raise ValueError(
                f"INTERP_MULTI must be one of {INTERP_MULTI_OPTIONS}, got {self.interp_multi!r}"
            )
        if self.export_format not in EXPORT_FORMAT_OPTIONS:
            raise ValueError(
                f"EXPORT_FORMAT must be one of {EXPORT_FORMAT_OPTIONS}, got {self.export_format!r}"
            )
        if self.audio_mode not in AUDIO_MODE_OPTIONS:
            raise ValueError(
                f"AUDIO_MODE must be one of {AUDIO_MODE_OPTIONS}, got {self.audio_mode!r}"
            )
        if self.film_grain not in FILM_GRAIN_OPTIONS:
            raise ValueError(
                f"FILM_GRAIN must be one of {FILM_GRAIN_OPTIONS}, got {self.film_grain!r}"
            )
        if self.chunk_seconds < 0:
            raise ValueError(f"CHUNK_SECONDS must be >= 0, got {self.chunk_seconds!r}")
        if self.test_seconds < 0:
            raise ValueError(f"TEST_SECONDS must be >= 0, got {self.test_seconds!r}")
        # Validate timestamp string syntax eagerly
        parse_timestamp_seconds(self.test_start_time)

    @property
    def work_path(self) -> Path:
        return Path(self.work_dir).expanduser()

    @property
    def local_tmp_path(self) -> Path:
        return Path(self.local_tmp_dir).expanduser()

    @property
    def test_start_seconds(self) -> float:
        return parse_timestamp_seconds(self.test_start_time)

    @property
    def seedvr2_is_7b(self) -> bool:
        return "7b" in self.seedvr2_model.lower()

    @property
    def seedvr2_is_fp16(self) -> bool:
        name = self.seedvr2_model.lower()
        return "_fp16.safetensors" in name and "fp8" not in name and "mixed" not in name

    def with_preset_applied(self) -> PipelineConfig:
        """Return a new ``PipelineConfig`` with ``quality_preset`` defaults applied.

        When ``quality_preset == 'custom'``, all explicit settings are preserved verbatim.
        """
        if self.quality_preset == "custom":
            return self
        preset = QUALITY_PRESETS[self.quality_preset]
        updates: dict[str, Any] = {}
        for field_name in (
            "target_res",
            "upscaler_engine",
            "vsr_mode",
            "temporal_compression",
            "seedvr2_model",
            "seedvr2_color_correction",
            "interp_engine",
            "interp_multi",
            "export_format",
            "audio_mode",
            "film_grain",
            "chunk_seconds",
        ):
            val = getattr(preset, field_name)
            if val is not None:
                updates[field_name] = val
        return replace(self, **updates)

    def compute_run_id(self, input_path: str | Path, profile: ResolutionProfile) -> str:
        """Generate a deterministic, Windows/Drive-safe, backward-compatible run ID."""
        p = Path(input_path)
        safe_stem = _SAFE_STEM_RE.sub("_", p.stem).strip("_") or "video"
        res_tag = sanitize_filename_tag(profile.safe_tag)
        interp_tag = "nointerp" if self.interp_multi == 1 else f"{self.interp_engine}_{self.interp_multi}x"
        deint_tag = "deint" if self.use_deinterlace else "prog"
        chunk_tag = f"c{self.chunk_seconds}s" if self.chunk_seconds > 0 else "full"

        if self.test_seconds > 0:
            start_s = self.test_start_seconds
            if start_s > 0:
                start_tag = f"_at{int(round(start_s))}s"
            else:
                start_tag = ""
            test_tag = f"_test{self.test_seconds}s{start_tag}"
        else:
            test_tag = ""

        if self.upscaler_engine == "flashvsr_plus":
            upscaler_tag = f"{self.vsr_mode}_tc{self.temporal_compression}"
        else:
            seed_short = (
                Path(self.seedvr2_model)
                .stem.replace("seedvr2_ema_", "")
                .replace("_e4m3fn_mixed_block35_fp16", "")
                .replace("_e4m3fn", "")
                .replace("-", "_")
            )
            upscaler_tag = f"seedvr2_{seed_short}"

        return sanitize_filename_tag(
            f"{safe_stem}_{res_tag}_{upscaler_tag}_{interp_tag}_{deint_tag}_{chunk_tag}{test_tag}"
        )

    def final_output_filename(self, run_id: str) -> str:
        """Return the Windows/Drive-safe final output filename for ``export_format``."""
        ext = ".mov" if self.export_format == "prores_422_hq" else ".mp4"
        return sanitize_filename_tag(f"{run_id}_{self.export_format}") + ext


# ---------------------------------------------------------------------------
# Drive File Discovery & Friendly Input Resolution
# ---------------------------------------------------------------------------


def list_media_files(work_dir: str | Path) -> list[Path]:
    """List non-empty video files in ``work_dir`` sorted deterministically by name."""
    root = Path(work_dir).expanduser()
    if not root.is_dir():
        return []
    files: list[Path] = []
    for entry in root.iterdir():
        if not entry.is_file():
            continue
        name = entry.name
        if name.startswith(".") or name.endswith(".part"):
            continue
        if entry.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        try:
            if entry.stat().st_size <= 0:
                continue
        except OSError:
            continue
        files.append(entry)
    files.sort(key=lambda p: p.name.lower())
    return files


def format_media_file_listing(work_dir: str | Path, files: list[Path] | None = None) -> str:
    """Format a friendly 1-based numbered listing of Drive media files."""
    media = files if files is not None else list_media_files(work_dir)
    if not media:
        return f"No video files found in {work_dir}. Upload a video to this folder and re-run."
    lines = [f"Available videos in {work_dir} (pass filename OR index number e.g. '1'):"]
    for idx, p in enumerate(media, start=1):
        try:
            size_str = format_bytes(p.stat().st_size)
        except OSError:
            size_str = "?"
        tag = " [PREPPED]" if p.stem.lower().endswith("_prepped") else ""
        lines.append(f"  [{idx}] {p.name}  ({size_str}){tag}")
    return "\n".join(lines)


def resolve_input_video(work_dir: str | Path, spec: str) -> Path:
    """Resolve ``INPUT_VIDEO`` flexibly with helpful typo suggestions.

    Supports:
    - Exact filename in ``work_dir`` (or an existing absolute path)
    - 1-based index string (``"1"``, ``"#1"``) into ``list_media_files(work_dir)``
    - ``"auto_latest_prepped"`` -> most recently modified ``*_prepped.*`` video in ``work_dir``
    - Case-insensitive filename match (or unambiguous extension-less stem match)
    - Actionable ``FileNotFoundError`` with ``difflib`` "Did you mean..." suggestions
    """
    root = Path(work_dir).expanduser()
    raw = str(spec or "").strip()
    if not raw:
        raise FileNotFoundError(
            f"INPUT_VIDEO is empty.\n{format_media_file_listing(root)}"
        )

    # 1. Special keyword: auto_latest_prepped
    if raw.lower() == "auto_latest_prepped":
        media = list_media_files(root)
        prepped = [p for p in media if p.stem.lower().endswith("_prepped")]
        if not prepped:
            raise FileNotFoundError(
                f"INPUT_VIDEO='auto_latest_prepped' found no '*_prepped.*' video in {root}.\n"
                "Run Tool 1 (Source Inspector & Pre-Processor) first, or pick a file below:\n"
                f"{format_media_file_listing(root, media)}"
            )
        prepped.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return prepped[0]

    # 2. Direct absolute path
    candidate_abs = Path(raw).expanduser()
    if candidate_abs.is_absolute() and candidate_abs.is_file() and candidate_abs.stat().st_size > 0:
        return candidate_abs

    media = list_media_files(root)

    # 3. 1-based numeric index ("1", "#1")
    idx_str = raw[1:].strip() if raw.startswith("#") else raw
    if idx_str.isdigit():
        idx = int(idx_str)
        if 1 <= idx <= len(media):
            return media[idx - 1]
        raise FileNotFoundError(
            f"Video index '{raw}' is out of range (found {len(media)} video(s) in {root}).\n"
            f"{format_media_file_listing(root, media)}"
        )

    # 4. Exact and case-insensitive filename match via directory listing first
    #    (ensures canonical on-disk casing on case-insensitive filesystems such as macOS APFS)
    all_files = sorted(
        (p for p in root.iterdir() if p.is_file() and not p.name.startswith(".") and p.stat().st_size > 0),
        key=lambda p: p.name.lower(),
    ) if root.is_dir() else []

    for p in all_files:
        if p.name == raw:
            return p

    raw_lower = raw.lower()
    for p in all_files:
        if p.name.lower() == raw_lower:
            return p

    # 4b. Relative path / hidden file fallback inside work_dir
    exact = root / raw
    if exact.is_file() and exact.stat().st_size > 0:
        return exact

    # 5b. Unambiguous stem match when user omitted the file extension
    stem_matches = [p for p in media if p.stem.lower() == raw_lower]
    if len(stem_matches) == 1:
        return stem_matches[0]

    # 6. Friendly "Did you mean..." suggestion via difflib
    candidate_names = [p.name for p in (media or all_files)]
    lower_to_real = {name.lower(): name for name in candidate_names}
    close_lower = difflib.get_close_matches(raw_lower, list(lower_to_real.keys()), n=3, cutoff=0.5)
    suggestions = [lower_to_real[c] for c in close_lower]

    msg_parts = [f"INPUT_VIDEO not found or empty: {root / raw}"]
    if suggestions:
        quoted = ", ".join(repr(s) for s in suggestions)
        msg_parts.append(f"Did you mean: {quoted}?")
    msg_parts.append(format_media_file_listing(root, media))
    raise FileNotFoundError("\n".join(msg_parts))


def resolve_batch_inputs(work_dir: str | Path, spec: str) -> list[Path]:
    """Resolve a single input, comma-separated names/indices, or ``'batch_all'``.

    Supported specs:
    - ``"batch_all"`` -> all top-level videos in ``work_dir`` sorted alphabetically
    - ``"1,2"`` / ``"song1.mp4, song2.mp4"`` -> ordered, deduplicated list of resolved paths
    - Any single spec accepted by :func:`resolve_input_video` -> 1-element list
    """
    root = Path(work_dir).expanduser()
    raw = str(spec or "").strip()
    if not raw:
        raise FileNotFoundError(
            f"INPUT_VIDEO is empty.\n{format_media_file_listing(root)}"
        )

    if raw.lower() == "batch_all":
        media = list_media_files(root)
        if not media:
            raise FileNotFoundError(
                f"INPUT_VIDEO='batch_all' found no video files in {root}.\n"
                f"{format_media_file_listing(root, media)}"
            )
        return media

    # Check if raw is an exact filename that happens to contain a comma before splitting
    if "," in raw:
        exact = root / raw
        if exact.is_file() and exact.stat().st_size > 0:
            return [exact]
        tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
        if not tokens:
            raise FileNotFoundError(
                f"INPUT_VIDEO batch specification is empty: {spec!r}\n"
                f"{format_media_file_listing(root)}"
            )
        resolved: list[Path] = []
        seen: set[Path] = set()
        for tok in tokens:
            path = resolve_input_video(root, tok)
            key = path.resolve()
            if key not in seen:
                seen.add(key)
                resolved.append(path)
        return resolved

    return [resolve_input_video(root, raw)]


__all__ = [
    "TARGET_RES_OPTIONS",
    "QUALITY_PRESET_OPTIONS",
    "UPSCALER_ENGINE_OPTIONS",
    "VSR_MODE_OPTIONS",
    "TEMPORAL_COMPRESSION_OPTIONS",
    "SEEDVR2_FP16_MODELS",
    "SEEDVR2_FP8_AND_GGUF_MODELS",
    "SEEDVR2_ALLOWED_MODELS",
    "SEEDVR2_COLOR_CORRECTION_OPTIONS",
    "INTERP_ENGINE_OPTIONS",
    "INTERP_MULTI_OPTIONS",
    "EXPORT_FORMAT_OPTIONS",
    "AUDIO_MODE_OPTIONS",
    "FILM_GRAIN_OPTIONS",
    "GPU_PROFILE_OPTIONS",
    "ResolutionProfile",
    "EXPLICIT_RESOLUTION_PROFILES",
    "sanitize_filename_tag",
    "compute_resolution_profile",
    "QualityPreset",
    "QUALITY_PRESETS",
    "PipelineConfig",
    "list_media_files",
    "format_media_file_listing",
    "resolve_input_video",
    "resolve_batch_inputs",
]

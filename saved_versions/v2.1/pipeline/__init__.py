"""Modular video restoration, diffusion upscaling, and frame interpolation pipeline."""

from __future__ import annotations

import importlib
from typing import Any

from pipeline.config import (
    AUDIO_MODE_OPTIONS,
    EXPLICIT_RESOLUTION_PROFILES,
    EXPORT_FORMAT_OPTIONS,
    FILM_GRAIN_OPTIONS,
    GPU_PROFILE_OPTIONS,
    INTERP_ENGINE_OPTIONS,
    INTERP_MULTI_OPTIONS,
    QUALITY_PRESET_OPTIONS,
    QUALITY_PRESETS,
    SEEDVR2_ALLOWED_MODELS,
    SEEDVR2_COLOR_CORRECTION_OPTIONS,
    SEEDVR2_FP8_AND_GGUF_MODELS,
    SEEDVR2_FP16_MODELS,
    TARGET_RES_OPTIONS,
    TEMPORAL_COMPRESSION_OPTIONS,
    UPSCALER_ENGINE_OPTIONS,
    VSR_MODE_OPTIONS,
    PipelineConfig,
    QualityPreset,
    ResolutionProfile,
    compute_resolution_profile,
    format_media_file_listing,
    list_media_files,
    resolve_batch_inputs,
    resolve_input_video,
    sanitize_filename_tag,
)
from pipeline.gpu import (
    FlashVSRPlan,
    GimmVfiPlan,
    GpuExecutionPlan,
    HardwareInfo,
    RifePlan,
    SeedVR2FallbackPlan,
    SeedVR2Plan,
    classify_gpu_profile,
    detect_hardware,
    format_hardware_report,
    resolve_gpu_plan,
)
from pipeline.media_tools import (
    BROWSER_FRIENDLY_AUDIO_CODECS,
    MP4_COPY_SAFE_AUDIO_CODECS,
    PREPROCESS_MODES,
    VIDEO_EXTENSIONS,
    AudioStreamInfo,
    CropRect,
    IdetStats,
    SourceDiagnosis,
    VideoProbe,
    atomic_copy_to_drive,
    build_comparison_filter_complex,
    build_preprocess_filtergraph,
    create_comparison,
    diagnose_source,
    ffprobe_video,
    fmt_duration,
    format_bytes,
    free_gpu_memory,
    get_disk_usage_gb,
    inspect_source_video,
    parse_cropdetect_output,
    parse_ffprobe_json,
    parse_idet_output,
    parse_manual_crop,
    parse_timestamp_seconds,
    preprocess_source_video,
    print_disk_status,
    probe_valid_video,
    run_cmd,
    trim_preview_clip,
)

__version__ = "2.1.0"

# Lazy-exported symbols from dvd_tools & mv_tools (PEP 562) so running
# `python -W error -m pipeline.dvd_tools` never triggers runpy's duplicate-import RuntimeWarning.
_DVD_EXPORTS: tuple[str, ...] = (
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
)

_MV_EXPORTS: tuple[str, ...] = (
    "PAL_SPEEDUP_RATIO",
    "PAL_SLOWDOWN_RATIO",
    "BROADCAST_LEVEL_MODES",
    "DENOISE_STRENGTH_OPTIONS",
    "DEBLOCK_OPTIONS",
    "MV_CLEANUP_PRESET_OPTIONS",
    "MV_CLEANUP_PRESETS",
    "build_film_grain_filter",
    "build_cadence_4way_filter_complex",
    "create_cadence_diagnostic",
    "MvCleanupOptions",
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
)

_LAZY_SYMBOL_MAP: dict[str, str] = {
    **{name: "pipeline.dvd_tools" for name in _DVD_EXPORTS},
    **{name: "pipeline.mv_tools" for name in _MV_EXPORTS},
}


def __getattr__(name: str) -> Any:
    mod_name = _LAZY_SYMBOL_MAP.get(name)
    if mod_name is not None:
        mod = importlib.import_module(mod_name)
        val = getattr(mod, name)
        globals()[name] = val
        return val
    raise AttributeError(f"module 'pipeline' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


__all__ = [
    "__version__",
    # config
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
    # gpu
    "HardwareInfo",
    "FlashVSRPlan",
    "SeedVR2FallbackPlan",
    "SeedVR2Plan",
    "GimmVfiPlan",
    "RifePlan",
    "GpuExecutionPlan",
    "detect_hardware",
    "classify_gpu_profile",
    "resolve_gpu_plan",
    "format_hardware_report",
    # media_tools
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
    # dvd_tools (lazy PEP 562)
    *_DVD_EXPORTS,
    # mv_tools (lazy PEP 562)
    *_MV_EXPORTS,
]

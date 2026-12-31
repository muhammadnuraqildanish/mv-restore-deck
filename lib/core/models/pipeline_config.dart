import 'package:path/path.dart' as p;

import '../constants/pipeline_constants.dart';
import '../domain/resolution_math.dart';

final RegExp _safeStemRe = RegExp(r'[^A-Za-z0-9._-]+');
final RegExp _trimUnderscoreRe = RegExp(r'^_+|_+$');

/// Resolved target & intermediate FlashVSR+ canvas geometry.
class ResolutionProfile {
  ResolutionProfile({
    required this.name,
    required this.flashW,
    required this.flashH,
    required this.finalW,
    required this.finalH,
    required this.decodeEvery,
    required this.dsScale,
    required this.is4kTier,
    required this.aspectLabel,
    required this.safeTag,
  }) {
    if (flashW <= 0 || flashH <= 0) {
      throw ArgumentError('Invalid FlashVSR+ canvas dimensions: ${flashW}x$flashH');
    }
    if (flashW % 128 != 0 || flashH % 128 != 0) {
      throw ArgumentError(
        'FlashVSR+ requires width & height divisible by 128, got ${flashW}x$flashH',
      );
    }
    if (finalW <= 0 || finalH <= 0 || finalW % 2 != 0 || finalH % 2 != 0) {
      throw ArgumentError(
        'Final dimensions must be positive even integers: ${finalW}x$finalH',
      );
    }
    if (decodeEvery <= 0 || decodeEvery % 4 != 0) {
      throw ArgumentError(
        'decodeEvery must be a positive multiple of 4, got $decodeEvery',
      );
    }
  }

  final String name;
  final int flashW;
  final int flashH;
  final int finalW;
  final int finalH;
  final int decodeEvery;
  final double dsScale;
  final bool is4kTier;
  final String aspectLabel;
  final String safeTag;

  int get flashPixels => flashW * flashH;
  double get finalAspect => finalW / finalH;
  double get flashAspect => flashW / flashH;
  double get aspectDistortionPct =>
      ((flashAspect - finalAspect).abs() / finalAspect) * 100.0;

  ResolutionProfile copyWith({String? name}) => ResolutionProfile(
        name: name ?? this.name,
        flashW: flashW,
        flashH: flashH,
        finalW: finalW,
        finalH: finalH,
        decodeEvery: decodeEvery,
        dsScale: dsScale,
        is4kTier: is4kTier,
        aspectLabel: aspectLabel,
        safeTag: safeTag,
      );
}

final Map<String, ResolutionProfile> explicitResolutionProfiles =
    <String, ResolutionProfile>{
  '4K': ResolutionProfile(
    name: '4K',
    flashW: 3840,
    flashH: 2176,
    finalW: 3840,
    finalH: 2160,
    decodeEvery: 16,
    dsScale: 0.25,
    is4kTier: true,
    aspectLabel: '16:9',
    safeTag: '4K',
  ),
  '1080p': ResolutionProfile(
    name: '1080p',
    flashW: 1920,
    flashH: 1024,
    finalW: 1920,
    finalH: 1080,
    decodeEvery: 28,
    dsScale: 0.5,
    is4kTier: false,
    aspectLabel: '16:9',
    safeTag: '1080p',
  ),
  '4K_4:3': ResolutionProfile(
    name: '4K_4:3',
    flashW: 2944,
    flashH: 2176,
    finalW: 2880,
    finalH: 2160,
    decodeEvery: 16,
    dsScale: 0.25,
    is4kTier: true,
    aspectLabel: '4:3',
    safeTag: '4K_4x3',
  ),
  '1080p_4:3': ResolutionProfile(
    name: '1080p_4:3',
    flashW: 1536,
    flashH: 1152,
    finalW: 1440,
    finalH: 1080,
    decodeEvery: 28,
    dsScale: 0.5,
    is4kTier: false,
    aspectLabel: '4:3',
    safeTag: '1080p_4x3',
  ),
};

/// Named high-level quality preset matching `QUALITY_PRESETS` in `pipeline/config.py`.
class QualityPreset {
  const QualityPreset({
    required this.name,
    required this.title,
    required this.subtitle,
    required this.description,
    this.targetRes,
    this.upscalerEngine,
    this.vsrMode,
    this.temporalCompression,
    this.seedvr2Model,
    this.seedvr2ColorCorrection,
    this.interpEngine,
    this.interpMulti,
    this.exportFormat,
    this.audioMode,
    this.filmGrain,
    this.chunkSeconds,
    this.recommendedGpus = const <String>[],
  });

  final String name;
  final String title;
  final String subtitle;
  final String description;
  final String? targetRes;
  final String? upscalerEngine;
  final String? vsrMode;
  final int? temporalCompression;
  final String? seedvr2Model;
  final String? seedvr2ColorCorrection;
  final String? interpEngine;
  final int? interpMulti;
  final String? exportFormat;
  final String? audioMode;
  final String? filmGrain;
  final int? chunkSeconds;
  final List<String> recommendedGpus;
}

const Map<String, QualityPreset> qualityPresets = <String, QualityPreset>{
  'custom': QualityPreset(
    name: 'custom',
    title: 'Custom Manual',
    subtitle: 'Full direct control',
    description:
        'Use your exact manual form settings without preset overrides.',
    recommendedGpus: <String>['L4', 'A100_40GB', 'A100_80GB', 'G4', 'T4'],
  ),
  'dvd_best_quality': QualityPreset(
    name: 'dvd_best_quality',
    title: 'DVD Best Quality',
    subtitle: 'SeedVR2 7B Sharp · 4K · 1×',
    description:
        'Best DVD/SD restoration quality on L4/A100/G4: SeedVR2 7B Sharp (FP8 mixed), '
        'auto 4K aspect-preserving canvas, native film cadence (no forced 2x), 10-bit H.265.',
    targetRes: 'auto_4K',
    upscalerEngine: 'seedvr2',
    seedvr2Model: 'seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors',
    seedvr2ColorCorrection: 'lab',
    interpEngine: 'gimm_vfi',
    interpMulti: 1,
    exportFormat: 'h265_10bit',
    audioMode: 'copy_original',
    chunkSeconds: 30,
    recommendedGpus: <String>['L4', 'A100_40GB', 'A100_80GB', 'G4'],
  ),
  '4k_fast_turbo': QualityPreset(
    name: '4k_fast_turbo',
    title: '4K Fast Turbo',
    subtitle: 'FlashVSR+ Turbo · RIFE 2×',
    description:
        'Fast 4K streaming upscale + smooth 2x motion: FlashVSR+ Turbo + RIFE v4.25 2x '
        '(safe on Colab L4 22 GiB VRAM & super fast on A100/G4).',
    targetRes: 'auto_4K',
    upscalerEngine: 'flashvsr_plus',
    vsrMode: 'turbo',
    temporalCompression: 4,
    interpEngine: 'rife',
    interpMulti: 2,
    exportFormat: 'h265_10bit',
    audioMode: 'copy_original',
    chunkSeconds: 30,
    recommendedGpus: <String>['L4', 'A100_40GB', 'A100_80GB', 'G4'],
  ),
  '1080p_balanced': QualityPreset(
    name: '1080p_balanced',
    title: '1080p Balanced',
    subtitle: 'FlashVSR+ Base · GIMM-VFI 2×',
    description:
        'Balanced 1080p quality & speed: FlashVSR+ Base + GIMM-VFI 2x + 10-bit H.265 '
        '(fits comfortably in L4 22 GiB VRAM and 53 GB RAM).',
    targetRes: 'auto_1080p',
    upscalerEngine: 'flashvsr_plus',
    vsrMode: 'base',
    temporalCompression: 4,
    interpEngine: 'gimm_vfi',
    interpMulti: 2,
    exportFormat: 'h265_10bit',
    audioMode: 'copy_original',
    chunkSeconds: 30,
    recommendedGpus: <String>['L4', 'A100_40GB', 'A100_80GB', 'G4'],
  ),
  'a100_g4_max_fidelity': QualityPreset(
    name: 'a100_g4_max_fidelity',
    title: 'A100 / G4 Max Fidelity',
    subtitle: 'SeedVR2 7B FP16 · GIMM 2× · 60s',
    description:
        'Uncompromised 4K fidelity for A100-80GB / G4 (96 GB): SeedVR2 7B Sharp full FP16 '
        '+ GIMM-VFI 2x + 60s chunks + 10-bit H.265.',
    targetRes: 'auto_4K',
    upscalerEngine: 'seedvr2',
    seedvr2Model: 'seedvr2_ema_7b_sharp_fp16.safetensors',
    seedvr2ColorCorrection: 'lab',
    interpEngine: 'gimm_vfi',
    interpMulti: 2,
    exportFormat: 'h265_10bit',
    audioMode: 'copy_original',
    chunkSeconds: 60,
    recommendedGpus: <String>['A100_80GB', 'G4', 'A100_40GB'],
  ),
};

/// Immutable, validated configuration mirroring `PipelineConfig` in `pipeline/config.py`.
class PipelineConfig {
  PipelineConfig({
    this.workDir = '/content/drive/MyDrive/upscale',
    this.inputVideo = '1',
    this.qualityPreset = 'custom',
    this.targetRes = 'auto_4K',
    this.gpuProfile = 'auto',
    this.useDeinterlace = false,
    this.upscalerEngine = 'flashvsr_plus',
    this.vsrMode = 'turbo',
    this.temporalCompression = 4,
    this.seedvr2Model =
        'seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors',
    this.seedvr2ColorCorrection = 'lab',
    this.interpEngine = 'gimm_vfi',
    this.interpMulti = 2,
    this.exportFormat = 'h265_10bit',
    this.audioMode = 'copy_original',
    this.filmGrain = 'none',
    this.normalizeLufs = 'off',
    this.testStartTime = '0',
    this.testSeconds = 0,
    this.chunkSeconds = 30,
    this.autoDisconnect = true,
    this.localTmpDir = '/content/combo_b_tmp',
  }) {
    validate();
  }

  final String workDir;
  final String inputVideo;
  final String qualityPreset;
  final String targetRes;
  final String gpuProfile;
  final bool useDeinterlace;
  final String upscalerEngine;
  final String vsrMode;
  final int temporalCompression;
  final String seedvr2Model;
  final String seedvr2ColorCorrection;
  final String interpEngine;
  final int interpMulti;
  final String exportFormat;
  final String audioMode;
  final String filmGrain;
  final String normalizeLufs;
  final String testStartTime;
  final int testSeconds;
  final int chunkSeconds;
  final bool autoDisconnect;
  final String localTmpDir;

  void validate() {
    if (!qualityPresetOptions.contains(qualityPreset)) {
      throw ArgumentError('Invalid QUALITY_PRESET: $qualityPreset');
    }
    if (!targetResOptions.contains(targetRes)) {
      throw ArgumentError('Invalid TARGET_RES: $targetRes');
    }
    if (!gpuProfileOptions.contains(gpuProfile)) {
      throw ArgumentError('Invalid GPU_PROFILE: $gpuProfile');
    }
    if (!upscalerEngineOptions.contains(upscalerEngine)) {
      throw ArgumentError('Invalid UPSCALER_ENGINE: $upscalerEngine');
    }
    if (!vsrModeOptions.contains(vsrMode)) {
      throw ArgumentError('Invalid VSR_MODE: $vsrMode');
    }
    if (!temporalCompressionOptions.contains(temporalCompression)) {
      throw ArgumentError('Invalid TEMPORAL_COMPRESSION: $temporalCompression');
    }
    if (!seedvr2AllowedModels.contains(seedvr2Model)) {
      throw ArgumentError('Invalid SEEDVR2_MODEL: $seedvr2Model');
    }
    if (!seedvr2ColorCorrectionOptions.contains(seedvr2ColorCorrection)) {
      throw ArgumentError(
        'Invalid SEEDVR2_COLOR_CORRECTION: $seedvr2ColorCorrection',
      );
    }
    if (!interpEngineOptions.contains(interpEngine)) {
      throw ArgumentError('Invalid INTERP_ENGINE: $interpEngine');
    }
    if (!interpMultiOptions.contains(interpMulti)) {
      throw ArgumentError('Invalid INTERP_MULTI: $interpMulti');
    }
    if (!exportFormatOptions.contains(exportFormat)) {
      throw ArgumentError('Invalid EXPORT_FORMAT: $exportFormat');
    }
    if (!audioModeOptions.contains(audioMode)) {
      throw ArgumentError('Invalid AUDIO_MODE: $audioMode');
    }
    if (!filmGrainOptions.contains(filmGrain)) {
      throw ArgumentError('Invalid FILM_GRAIN: $filmGrain');
    }
    if (!loudnormOptions.contains(normalizeLufs)) {
      throw ArgumentError('Invalid NORMALIZE_LUFS: $normalizeLufs');
    }
    if (chunkSeconds < 0) {
      throw ArgumentError('CHUNK_SECONDS must be >= 0, got $chunkSeconds');
    }
    if (testSeconds < 0) {
      throw ArgumentError('TEST_SECONDS must be >= 0, got $testSeconds');
    }
    parseTimestampSeconds(testStartTime);
  }

  double get testStartSeconds => parseTimestampSeconds(testStartTime);
  bool get seedvr2Is7b => seedvr2Model.toLowerCase().contains('7b');
  bool get seedvr2IsFp16 {
    final name = seedvr2Model.toLowerCase();
    return name.contains('_fp16.safetensors') &&
        !name.contains('fp8') &&
        !name.contains('mixed');
  }

  PipelineConfig copyWith({
    String? workDir,
    String? inputVideo,
    String? qualityPreset,
    String? targetRes,
    String? gpuProfile,
    bool? useDeinterlace,
    String? upscalerEngine,
    String? vsrMode,
    int? temporalCompression,
    String? seedvr2Model,
    String? seedvr2ColorCorrection,
    String? interpEngine,
    int? interpMulti,
    String? exportFormat,
    String? audioMode,
    String? filmGrain,
    String? normalizeLufs,
    String? testStartTime,
    int? testSeconds,
    int? chunkSeconds,
    bool? autoDisconnect,
    String? localTmpDir,
  }) {
    return PipelineConfig(
      workDir: workDir ?? this.workDir,
      inputVideo: inputVideo ?? this.inputVideo,
      qualityPreset: qualityPreset ?? this.qualityPreset,
      targetRes: targetRes ?? this.targetRes,
      gpuProfile: gpuProfile ?? this.gpuProfile,
      useDeinterlace: useDeinterlace ?? this.useDeinterlace,
      upscalerEngine: upscalerEngine ?? this.upscalerEngine,
      vsrMode: vsrMode ?? this.vsrMode,
      temporalCompression: temporalCompression ?? this.temporalCompression,
      seedvr2Model: seedvr2Model ?? this.seedvr2Model,
      seedvr2ColorCorrection:
          seedvr2ColorCorrection ?? this.seedvr2ColorCorrection,
      interpEngine: interpEngine ?? this.interpEngine,
      interpMulti: interpMulti ?? this.interpMulti,
      exportFormat: exportFormat ?? this.exportFormat,
      audioMode: audioMode ?? this.audioMode,
      filmGrain: filmGrain ?? this.filmGrain,
      normalizeLufs: normalizeLufs ?? this.normalizeLufs,
      testStartTime: testStartTime ?? this.testStartTime,
      testSeconds: testSeconds ?? this.testSeconds,
      chunkSeconds: chunkSeconds ?? this.chunkSeconds,
      autoDisconnect: autoDisconnect ?? this.autoDisconnect,
      localTmpDir: localTmpDir ?? this.localTmpDir,
    );
  }

  /// Apply named [qualityPreset] overrides (no-op for `'custom'`).
  PipelineConfig withPresetApplied() {
    if (qualityPreset == 'custom') return this;
    final preset = qualityPresets[qualityPreset]!;
    return copyWith(
      targetRes: preset.targetRes ?? targetRes,
      upscalerEngine: preset.upscalerEngine ?? upscalerEngine,
      vsrMode: preset.vsrMode ?? vsrMode,
      temporalCompression: preset.temporalCompression ?? temporalCompression,
      seedvr2Model: preset.seedvr2Model ?? seedvr2Model,
      seedvr2ColorCorrection:
          preset.seedvr2ColorCorrection ?? seedvr2ColorCorrection,
      interpEngine: preset.interpEngine ?? interpEngine,
      interpMulti: preset.interpMulti ?? interpMulti,
      exportFormat: preset.exportFormat ?? exportFormat,
      audioMode: preset.audioMode ?? audioMode,
      filmGrain: preset.filmGrain ?? filmGrain,
      chunkSeconds: preset.chunkSeconds ?? chunkSeconds,
    );
  }

  /// Generate deterministic, Windows/Drive-safe, notebook-compatible run ID.
  String computeRunId(String inputPath, ResolutionProfile profile) {
    final stem = p.basenameWithoutExtension(inputPath);
    final safeStem =
        stem.replaceAll(_safeStemRe, '_').replaceAll(_trimUnderscoreRe, '');
    final effStem = safeStem.isEmpty ? 'video' : safeStem;
    final resTag = sanitizeFilenameTag(profile.safeTag);
    final interpTag =
        interpMulti == 1 ? 'nointerp' : '${interpEngine}_${interpMulti}x';
    final deintTag = useDeinterlace ? 'deint' : 'prog';
    final chunkTag = chunkSeconds > 0 ? 'c${chunkSeconds}s' : 'full';

    var testTag = '';
    if (testSeconds > 0) {
      final startS = testStartSeconds;
      final startTag = startS > 0 ? '_at${startS.round()}s' : '';
      testTag = '_test${testSeconds}s$startTag';
    }

    final String upscalerTag;
    if (upscalerEngine == 'flashvsr_plus') {
      upscalerTag = '${vsrMode}_tc$temporalCompression';
    } else {
      final seedShort = p
          .basenameWithoutExtension(seedvr2Model)
          .replaceAll('seedvr2_ema_', '')
          .replaceAll('_e4m3fn_mixed_block35_fp16', '')
          .replaceAll('_e4m3fn', '')
          .replaceAll('-', '_');
      upscalerTag = 'seedvr2_$seedShort';
    }

    return sanitizeFilenameTag(
      '${effStem}_${resTag}_${upscalerTag}_${interpTag}_${deintTag}_$chunkTag$testTag',
    );
  }

  String finalOutputFilename(String runId) {
    final ext = exportFormat == 'prores_422_hq' ? '.mov' : '.mp4';
    return '${sanitizeFilenameTag('${runId}_$exportFormat')}$ext';
  }

  Map<String, dynamic> toRemotePipelineParams(String remoteInputSpec) {
    return <String, dynamic>{
      'input_video': remoteInputSpec,
      'quality_preset': 'custom', // Already resolved locally
      'target_res': targetRes,
      'upscaler_engine': upscalerEngine,
      'vsr_mode': vsrMode,
      'temporal_compression': temporalCompression,
      'seedvr2_model': seedvr2Model,
      'seedvr2_color_correction': seedvr2ColorCorrection,
      'interp_engine': interpEngine,
      'interp_multi': interpMulti,
      'export_format': exportFormat,
      'audio_mode': audioMode,
      'film_grain': filmGrain,
      'normalize_lufs': normalizeLufs,
      'use_deinterlace': useDeinterlace,
      'chunk_seconds': chunkSeconds,
      'test_seconds': testSeconds,
      'test_start_time': testStartTime,
      'gpu_profile': gpuProfile,
      'auto_disconnect': false,
    };
  }
}

/// Typed MV Cleanup preset matching `MV_CLEANUP_PRESETS` in `pipeline/mv_tools.py`.
class MvCleanupOptions {
  const MvCleanupOptions({
    this.preset = 'custom',
    this.description = '',
    this.vhsBottomCropPx = 0,
    this.sideOverscanCropPx = 0,
    this.chromaShiftX = 0.0,
    this.chromaShiftY = 0.0,
    this.fixRainbow = false,
    this.deband = false,
    this.deblock = 'none',
    this.denoiseStrength = 'none',
    this.delogoRect = '',
    this.fixBroadcastLevels = 'none',
    this.fixColor601To709 = false,
  });

  final String preset;
  final String description;
  final int vhsBottomCropPx;
  final int sideOverscanCropPx;
  final double chromaShiftX;
  final double chromaShiftY;
  final bool fixRainbow;
  final bool deband;
  final String deblock;
  final String denoiseStrength;
  final String delogoRect;
  final String fixBroadcastLevels;
  final bool fixColor601To709;
}

const Map<String, MvCleanupOptions> mvCleanupPresets =
    <String, MvCleanupOptions>{
  'custom': MvCleanupOptions(
    preset: 'custom',
    description:
        'Use exact manual cleanup parameters with no preset overrides.',
  ),
  'dvd_mpeg2_cleanup': MvCleanupOptions(
    preset: 'dvd_mpeg2_cleanup',
    description:
        'Gentle MPEG-2 DVD polish: weak 8x8 deblock + 8-bit fade deband + light denoise '
        '+ Rec.601->Rec.709 color fix (preserves film grain for diffusion upscaling).',
    deblock: 'weak',
    deband: true,
    denoiseStrength: 'light',
    fixColor601To709: true,
  ),
  'vhs_analog_tape': MvCleanupOptions(
    preset: 'vhs_analog_tape',
    description:
        'Analog VHS/S-VHS capture rescue: 12px bottom head-switching crop, 8px side overscan crop, '
        '-2px horizontal chroma-bleed realignment, chroma rainbow NR, 7.5 IRE pedestal fix, '
        'medium denoise, deband, Rec.601->709.',
    vhsBottomCropPx: 12,
    sideOverscanCropPx: 8,
    chromaShiftX: -2.0,
    chromaShiftY: 0.0,
    fixRainbow: true,
    deband: true,
    deblock: 'none',
    denoiseStrength: 'medium',
    fixBroadcastLevels: 'ntsc_pedestal_7_5_ire',
    fixColor601To709: true,
  ),
  'digibeta_broadcast': MvCleanupOptions(
    preset: 'digibeta_broadcast',
    description:
        'Clean broadcast DigiBeta/D1 tape master: 8px side blanking crop, gentle deband + '
        'light denoise + Rec.601->Rec.709 color fix.',
    sideOverscanCropPx: 8,
    deband: true,
    denoiseStrength: 'light',
    fixColor601To709: true,
  ),
  'tv_rip_delogo': MvCleanupOptions(
    preset: 'tv_rip_delogo',
    description:
        'MTV/VH1/MuchMusic/VIVA TV broadcast rip: weak deblock, rainbow NR, deband, '
        'light denoise, Rec.601->709 (pair with delogo_rect from Logo Grid).',
    fixRainbow: true,
    deblock: 'weak',
    deband: true,
    denoiseStrength: 'light',
    fixColor601To709: true,
  ),
  'low_bitrate_web_vcd': MvCleanupOptions(
    preset: 'low_bitrate_web_vcd',
    description:
        'Heavy MPEG-1 VCD / early-2000s web rip cleanup: strong macroblock deblock, '
        'deband, medium temporal-spatial denoise, Rec.601->709.',
    deblock: 'strong',
    deband: true,
    denoiseStrength: 'medium',
    fixColor601To709: true,
  ),
};

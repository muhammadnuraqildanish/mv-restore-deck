import '../constants/pipeline_constants.dart';
import '../models/colab_models.dart';
import '../models/gpu_plan.dart';
import '../models/pipeline_config.dart';
import 'cli_builder.dart';
import 'resolution_math.dart';

/// Identify the Colab GPU profile and architecture string from [HardwareInfo].
(String, String) classifyGpuProfile(HardwareInfo hw) {
  final nameUp = hw.gpuName.toUpperCase();

  if (nameUp.contains('RTX PRO 6000') ||
      nameUp.contains('BLACKWELL') ||
      (hw.smMajor >= 12 && hw.vramGb >= 85.0)) {
    return ('G4', 'Blackwell (SM 12.0)');
  }
  if (nameUp.contains('H100')) {
    return ('H100', 'Hopper (SM 9.0)');
  }
  if (nameUp.contains('A100')) {
    if (hw.vramGb >= 70.0 || nameUp.contains('80GB')) {
      return ('A100_80GB', 'Ampere (SM 8.0)');
    }
    return ('A100_40GB', 'Ampere (SM 8.0)');
  }
  if (nameUp.contains('NVIDIA L4') ||
      nameUp.trim() == 'L4' ||
      nameUp.contains(' L4')) {
    return ('L4', 'Ada Lovelace (SM 8.9)');
  }
  if (nameUp.contains('T4')) {
    return ('T4', 'Turing (SM 7.5)');
  }

  final arch = switch (hw.smMajor) {
    12 || 10 => 'Blackwell (${hw.smTag})',
    9 => 'Hopper (${hw.smTag})',
    8 => hw.smMinor >= 9
        ? 'Ada Lovelace (${hw.smTag})'
        : 'Ampere (${hw.smTag})',
    7 => 'Turing/Volta (${hw.smTag})',
    _ => hw.smMajor > 0 ? 'Generic (${hw.smTag})' : 'Unknown / CPU',
  };
  return ('GENERIC', arch);
}

String _effectiveTierForGeneric(HardwareInfo hw) {
  if (hw.vramGb >= 85.0 && (hw.ramGb == 0 || hw.ramGb >= 120.0)) return 'G4';
  if (hw.vramGb >= 70.0 && (hw.ramGb == 0 || hw.ramGb >= 100.0)) {
    return 'A100_80GB';
  }
  if (hw.vramGb >= 36.0 && (hw.ramGb == 0 || hw.ramGb >= 64.0)) {
    return 'A100_40GB';
  }
  if (hw.vramGb >= 20.0) return 'L4';
  return 'T4';
}

(FlashVSRPlan, List<String>, List<String>) _resolveFlashVsrPlan(
  String tier,
  PipelineConfig cfg,
  HardwareInfo hw,
  bool is4k,
) {
  final warnings = <String>[];
  final blocking = <String>[];

  final isBaseLike = cfg.vsrMode == 'base' || cfg.vsrMode == 'v1';
  final liveSmoke = hw.isBlackwell || hw.cudaMajor >= 13 || tier == 'G4';

  var ramOomRisk = false;
  var ramOomMessage = '';
  int decodeEvery;
  String cacheOffloadMode;
  bool offloadOriginalCache;
  bool serialTinyDecoder;

  switch (tier) {
    case 'G4':
      decodeEvery = is4k ? (isBaseLike ? 28 : 32) : 48;
      cacheOffloadMode = 'never';
      offloadOriginalCache = false;
      serialTinyDecoder = false;
    case 'H100':
      decodeEvery = is4k ? (isBaseLike ? 28 : 32) : 44;
      cacheOffloadMode = 'never';
      offloadOriginalCache = false;
      serialTinyDecoder = false;
    case 'A100_80GB':
      decodeEvery = is4k ? (isBaseLike ? 24 : 32) : 40;
      cacheOffloadMode = (is4k && isBaseLike) ? 'auto' : 'never';
      offloadOriginalCache = false;
      serialTinyDecoder = false;
    case 'A100_40GB':
      if (is4k) {
        if (isBaseLike) {
          decodeEvery = 16;
          cacheOffloadMode = 'auto';
          offloadOriginalCache = true;
          serialTinyDecoder = true;
          if (hw.ramGb > 0 && hw.ramGb < 64.0) {
            ramOomRisk = true;
            ramOomMessage =
                "FlashVSR+ 4K '${cfg.vsrMode}' offloads ~44 GiB of KV cache to host RAM, "
                'but only ${hw.ramGb.toStringAsFixed(1)} GiB RAM was detected. '
                "Enable High-RAM or switch to VSR_MODE='turbo'.";
          }
        } else {
          decodeEvery = 20;
          cacheOffloadMode = 'auto';
          offloadOriginalCache = false;
          serialTinyDecoder = false;
        }
      } else {
        decodeEvery = 32;
        cacheOffloadMode = 'never';
        offloadOriginalCache = false;
        serialTinyDecoder = false;
      }
    case 'L4':
      if (is4k) {
        decodeEvery = 16;
        cacheOffloadMode = 'auto';
        offloadOriginalCache = true;
        serialTinyDecoder = true;
        if (isBaseLike && (hw.ramGb == 0 || hw.ramGb < 64.0)) {
          ramOomRisk = true;
          final ramDesc =
              hw.ramGb > 0 ? '${hw.ramGb.toStringAsFixed(1)} GiB' : '~53 GiB';
          ramOomMessage =
              "[RAM OOM GUARDRAIL] FlashVSR+ 4K with VSR_MODE='${cfg.vsrMode}' requires ~44 GiB "
              "KV-cache offload (30 global layers), which exhausts Colab L4's $ramDesc host RAM "
              'and triggers Linux SIGKILL (exit code -9 / 137). '
              "Switch to VSR_MODE='turbo' for 4K on L4, use TARGET_RES='1080p'/'auto_1080p' for "
              'base mode, or upgrade runtime to A100-40GB/80GB or G4.';
        }
      } else {
        decodeEvery = 28;
        cacheOffloadMode = 'auto';
        offloadOriginalCache = false;
        serialTinyDecoder = false;
      }
    default:
      // T4 / low-VRAM (< 20 GiB)
      decodeEvery = 16;
      cacheOffloadMode = 'always';
      offloadOriginalCache = true;
      serialTinyDecoder = true;
      if (is4k || isBaseLike) {
        ramOomRisk = true;
        ramOomMessage =
            '[LOW VRAM/RAM GUARDRAIL] Detected low-VRAM tier (${hw.gpuName}, '
            '${hw.vramGb.toStringAsFixed(1)} GiB VRAM, ${hw.ramGb.toStringAsFixed(1)} GiB RAM). '
            "FlashVSR+ 4K or '${cfg.vsrMode}' mode is likely to OOM; "
            "use TARGET_RES='1080p' + VSR_MODE='turbo' on T4, or switch to L4/A100/G4.";
      }
  }

  if (ramOomRisk && cfg.upscalerEngine == 'flashvsr_plus') {
    warnings.add(ramOomMessage);
    blocking.add(ramOomMessage);
  }

  return (
    FlashVSRPlan(
      attnKernel: 'triton_block_sparse',
      fallbackHardwareProfile: 'generic',
      decodeEvery: decodeEvery,
      cacheOffloadMode: cacheOffloadMode,
      offloadOriginalCache: offloadOriginalCache,
      serialTinyDecoder: serialTinyDecoder,
      liveKernelSmokeTest: liveSmoke,
      ramOomRisk: ramOomRisk,
      ramOomMessage: ramOomMessage,
    ),
    warnings,
    blocking,
  );
}

(SeedVR2Plan, List<String>, List<String>) _resolveSeedVr2Plan(
  String tier,
  PipelineConfig cfg,
  HardwareInfo hw,
  bool is4k,
) {
  final warnings = <String>[];
  final blocking = <String>[];

  final is7b = cfg.seedvr2Is7b;
  final isFp16 = cfg.seedvr2IsFp16;
  final isFp8 = cfg.seedvr2Model.toLowerCase().contains('fp8');
  final isGguf = cfg.seedvr2Model.toLowerCase().endsWith('.gguf');

  final fallback = SeedVR2FallbackPlan(
    batchSize: 5,
    blocksToSwap: is7b ? 36 : 32,
    swapIoComponents: true,
    ditOffloadDevice: 'cpu',
    vaeOffloadDevice: 'cpu',
    tensorOffloadDevice: 'cpu',
    vaeEncodeTiled: true,
    vaeDecodeTiled: true,
    vaeTileSize: 512,
    vaeTileOverlap: 128,
  );

  int batchSize;
  int chunkSize;
  int blocksToSwap;
  bool swapIo;
  String ditOffload;
  String vaeOffload;
  String tensorOffload;
  bool vaeTiled;
  int tileSize;

  switch (tier) {
    case 'G4':
      if (is4k) {
        batchSize = is7b ? 21 : 25;
        chunkSize = is7b ? 189 : 225;
        tensorOffload = 'cpu';
      } else {
        batchSize = 33;
        chunkSize = 297;
        tensorOffload = 'none';
      }
      blocksToSwap = 0;
      swapIo = false;
      ditOffload = 'none';
      vaeOffload = 'none';
      vaeTiled = false;
      tileSize = 1024;
    case 'H100' || 'A100_80GB':
      if (is4k) {
        batchSize = is7b ? 17 : 21;
        chunkSize = is7b ? 153 : 189;
        tensorOffload = 'cpu';
      } else {
        batchSize = is7b ? 29 : 33;
        chunkSize = is7b ? 261 : 297;
        tensorOffload = 'none';
      }
      blocksToSwap = 0;
      swapIo = false;
      ditOffload = 'none';
      vaeOffload = 'none';
      vaeTiled = false;
      tileSize = 1024;
    case 'A100_40GB':
      if (is4k) {
        if (is7b) {
          batchSize = isFp16 ? 5 : 9;
          chunkSize = 81;
          blocksToSwap = isFp16 ? 12 : 0;
        } else {
          batchSize = 13;
          chunkSize = 117;
          blocksToSwap = 0;
        }
        swapIo = false;
        ditOffload = blocksToSwap > 0 ? 'cpu' : 'none';
        vaeOffload = 'cpu';
        tensorOffload = 'cpu';
        vaeTiled = true;
        tileSize = 1024;
      } else {
        if (is7b) {
          batchSize = isFp16 ? 17 : 21;
          chunkSize = 153;
          tensorOffload = 'cpu';
        } else {
          batchSize = 25;
          chunkSize = 225;
          tensorOffload = 'none';
        }
        blocksToSwap = 0;
        swapIo = false;
        ditOffload = 'none';
        vaeOffload = 'none';
        vaeTiled = false;
        tileSize = 1024;
      }
    case 'L4':
      if (is4k) {
        if (is7b) {
          batchSize = 5;
          chunkSize = 45;
          blocksToSwap = isFp16 ? 36 : 32;
          swapIo = true;
          tileSize = isFp16 ? 512 : 1024;
        } else {
          batchSize = 9;
          chunkSize = 63;
          blocksToSwap = isFp16 ? 24 : 20;
          swapIo = true;
          tileSize = 1024;
        }
        ditOffload = 'cpu';
        vaeOffload = 'cpu';
        tensorOffload = 'cpu';
        vaeTiled = true;
      } else {
        if (is7b) {
          batchSize = 13;
          chunkSize = 117;
          blocksToSwap = isFp16 ? 32 : 24;
          swapIo = true;
          ditOffload = 'cpu';
        } else {
          batchSize = 21;
          chunkSize = 165;
          blocksToSwap = isFp16 ? 12 : 0;
          swapIo = false;
          ditOffload = blocksToSwap > 0 ? 'cpu' : 'none';
        }
        vaeOffload = 'cpu';
        tensorOffload = 'cpu';
        vaeTiled = true;
        tileSize = 1024;
      }
    default:
      // T4 / low-VRAM
      batchSize = 5;
      chunkSize = 45;
      blocksToSwap = is7b ? 36 : ((!is4k && !isFp16) ? 24 : 32);
      swapIo = true;
      ditOffload = 'cpu';
      vaeOffload = 'cpu';
      tensorOffload = 'cpu';
      vaeTiled = true;
      tileSize = 512;
  }

  if (cfg.upscalerEngine == 'seedvr2') {
    if (tier == 'L4' && isFp16 && is7b) {
      warnings.add(
        'SeedVR2 7B FP16 (${cfg.seedvr2Model}, ~16.5 GB weights) is heavy for Colab L4 (22 GiB VRAM); '
        'using maximum BlockSwap + 512px VAE tiles. For faster L4 runs, prefer '
        "'seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors'.",
      );
    } else if ((tier == 'A100_40GB' || tier == 'A100_80GB') && isFp8) {
      warnings.add(
        'A100 (Ampere sm_80) has no native FP8 tensor cores; full FP16 '
        "('seedvr2_ema_7b_sharp_fp16.safetensors') gives higher fidelity and native speed on $tier.",
      );
    } else if (tier == 'H100' && isGguf) {
      warnings.add(
        'Colab H100 (80 GB HBM3 VRAM) easily fits full FP16 SeedVR2 with zero BlockSwap — '
        "consider 'seedvr2_ema_7b_sharp_fp16.safetensors' for maximum quality.",
      );
    } else if (tier == 'G4' && (isFp8 || isGguf)) {
      warnings.add(
        'Colab G4 (96 GB VRAM) easily fits full FP16 SeedVR2 with zero BlockSwap — '
        "consider 'seedvr2_ema_7b_sharp_fp16.safetensors' for maximum quality.",
      );
    } else if (tier == 'T4' && (is4k || is7b || isFp16)) {
      warnings.add(
        'Low-VRAM GPU (${hw.gpuName}, ${hw.vramGb.toStringAsFixed(1)} GiB) with SeedVR2 '
        "${cfg.seedvr2Model} ${is4k ? '4K' : '1080p'} is very tight; prefer 1080p + "
        "'seedvr2_ema_3b-Q8_0.gguf' or upgrade runtime to L4/A100/H100/G4.",
      );
    }
  }

  return (
    SeedVR2Plan(
      batchSize: batchSize,
      chunkSize: chunkSize,
      temporalOverlap: 3,
      blocksToSwap: blocksToSwap,
      swapIoComponents: swapIo,
      ditOffloadDevice: ditOffload,
      vaeOffloadDevice: vaeOffload,
      tensorOffloadDevice: tensorOffload,
      vaeEncodeTiled: vaeTiled,
      vaeDecodeTiled: vaeTiled,
      vaeTileSize: tileSize,
      vaeTileOverlap: 128,
      attentionMode: 'sdpa',
      cacheDit: true,
      cacheVae: true,
      oomFallback: fallback,
    ),
    warnings,
    blocking,
  );
}

/// Compute a deterministic, hardware-tuned [GpuExecutionPlan] mirroring `pipeline/gpu.py`.
GpuExecutionPlan resolveGpuPlan(
  PipelineConfig cfg,
  HardwareInfo hw, {
  ResolutionProfile? resolutionProfile,
}) {
  final is4k = resolutionProfile != null
      ? resolutionProfile.is4kTier
      : cfg.targetRes.toLowerCase().contains('4k');

  final (detectedProfile, arch) = classifyGpuProfile(hw);
  final warnings = <String>[];
  final blocking = <String>[];

  final String profileName;
  final String profileSource;
  if (cfg.gpuProfile == 'auto') {
    profileName = detectedProfile;
    profileSource = 'auto';
  } else {
    profileName = cfg.gpuProfile;
    profileSource = 'override';
    if (detectedProfile != 'GENERIC' && detectedProfile != profileName) {
      warnings.add(
        "GPU_PROFILE is manually overridden to '$profileName', while detected GPU is "
        "'${hw.gpuName}' ($detectedProfile, ${hw.vramGb.toStringAsFixed(1)} GiB VRAM).",
      );
    }
  }

  final String tuningTier;
  if (profileName == 'GENERIC') {
    tuningTier = _effectiveTierForGeneric(hw);
    warnings.add(
      "Unrecognized GPU '${hw.gpuName}' (${hw.vramGb.toStringAsFixed(1)} GiB VRAM, ${hw.smTag}); "
      "applying safe '$tuningTier'-equivalent memory profile.",
    );
  } else {
    tuningTier = profileName;
  }

  const recPrecisionMap = <String, String>{
    'G4': 'fp16',
    'H100': 'fp16',
    'A100_80GB': 'fp16',
    'A100_40GB': 'fp16',
    'L4': 'fp8_mixed',
    'T4': 'gguf_3b',
  };
  final recommendedPrecision = recPrecisionMap[tuningTier] ?? 'fp8_mixed';

  final (flashPlan, flashWarns, flashBlocks) =
      _resolveFlashVsrPlan(tuningTier, cfg, hw, is4k);
  final (seedPlan, seedWarns, seedBlocks) =
      _resolveSeedVr2Plan(tuningTier, cfg, hw, is4k);
  warnings
    ..addAll(flashWarns)
    ..addAll(seedWarns);
  blocking
    ..addAll(flashBlocks)
    ..addAll(seedBlocks);

  final dsFactor =
      resolutionProfile != null ? resolutionProfile.dsScale : (is4k ? 0.25 : 0.5);
  final cudaMajor = hw.cudaMajor;
  final cupyPkg =
      (cudaMajor == 11 || cudaMajor == 12 || cudaMajor == 13)
          ? 'cupy-cuda${cudaMajor}x'
          : 'cupy-cuda12x';

  return GpuExecutionPlan(
    profileName: profileName,
    profileSource: profileSource,
    architecture: arch,
    recommendedSeedvr2Precision: recommendedPrecision,
    is4kTier: is4k,
    flashvsr: flashPlan,
    seedvr2: seedPlan,
    gimmVfi: GimmVfiPlan(
      dsFactor: dsFactor,
      cupyPackage: cupyPkg,
      includeCcclHeader: cudaMajor >= 13 || hw.isBlackwell,
    ),
    rife: RifePlan(useUhd: is4k, useFp16: true),
    warnings: warnings,
    blockingErrors: blocking,
  );
}

/// Parse `--gpu` ladder spec (`'auto'`, `'G4,A100,L4'`, `'NONE'`/`'CPU'`).
List<String> parseGpuLadder(String spec) {
  final raw = spec.trim();
  if (raw.isEmpty || raw.toLowerCase() == 'auto') {
    return const <String>['auto'];
  }
  final tokens = <String>[];
  final seen = <String>{};
  for (final part in raw.split(',')) {
    var tok = part.trim().toUpperCase();
    if (tok.isEmpty) continue;
    if (tok == 'CPU' || tok == 'NONE') {
      tok = 'NONE';
    } else if (tok == 'A100_40GB' || tok == 'A100_80GB') {
      tok = 'A100';
    } else if (tok != 'AUTO' && !colabGpuAccelerators.contains(tok)) {
      throw ArgumentError(
        'Unknown Colab accelerator "$part". Supported: auto, NONE/CPU, '
        '${colabGpuAccelerators.join(', ')}',
      );
    }
    if (seen.add(tok)) {
      tokens.add(tok);
    }
  }
  return tokens.isEmpty ? const <String>['auto'] : tokens;
}

/// Build ordered list of eligible [RuntimeSpecKey] candidates matching [policy].
List<RuntimeSpecKey> selectCandidateSpecs(
  List<RuntimeSpec> availableSpecs,
  GpuAcquisitionPolicy policy, {
  bool budgetOrder = false,
}) {
  final byAcc = <String, List<RuntimeSpecKey>>{};
  for (final spec in availableSpecs) {
    if (!spec.eligible) continue;
    byAcc.putIfAbsent(spec.key.accelerator.toUpperCase(), () => <RuntimeSpecKey>[]).add(spec.key);
  }

  RuntimeSpecKey pickShape(List<RuntimeSpecKey> accKeys) {
    final preferred = policy.highMem ? 'SHAPE_HIGHMEM' : 'SHAPE_STANDARD';
    for (final k in accKeys) {
      if (k.shape == preferred) return k;
    }
    for (final k in accKeys) {
      if (k.shape == 'SHAPE_STANDARD') return k;
    }
    return accKeys.first;
  }

  final order = (policy.gpuLadder.length == 1 && policy.gpuLadder.first == 'auto')
      ? (budgetOrder ? budgetGpuFallbackOrder : defaultGpuFallbackOrder)
      : policy.gpuLadder;

  final chosen = <RuntimeSpecKey>[];
  for (final acc in order) {
    final accUp =
        (acc.toUpperCase() == 'CPU' || acc.toUpperCase() == 'NONE')
            ? 'NONE'
            : acc.toUpperCase();
    final matches = byAcc[accUp];
    if (matches == null || matches.isEmpty) continue;
    if (accUp == 'NONE') {
      final cpuMatches = matches.where((k) => k.variant == 'VARIANT_CPU').toList();
      chosen.add(pickShape(cpuMatches.isNotEmpty ? cpuMatches : matches));
    } else {
      final gpuMatches = matches.where((k) => k.variant == 'VARIANT_GPU').toList();
      chosen.add(pickShape(gpuMatches.isNotEmpty ? gpuMatches : matches));
    }
  }
  return chosen;
}

/// Live pre-flight telemetry computed instantaneously for the VFD Signal Monitor.
class LivePlanPreview {
  const LivePlanPreview({
    required this.resolvedConfig,
    required this.resolution,
    required this.selectedPreviewGpu,
    required this.hardware,
    required this.gpuPlan,
    required this.runIdPreview,
    required this.outputFilenamePreview,
    required this.cliCommand,
  });

  final PipelineConfig resolvedConfig;
  final ResolutionProfile resolution;
  final String selectedPreviewGpu;
  final HardwareInfo hardware;
  final GpuExecutionPlan gpuPlan;
  final String runIdPreview;
  final String outputFilenamePreview;
  final String cliCommand;
}

/// Validate config and compute live resolution canvas, GPU tuning, guardrails, and CLI command.
LivePlanPreview computeLivePlanPreview({
  required PipelineConfig rawConfig,
  required String storageMode,
  required String workDir,
  required String localDir,
  required String downloadDir,
  required String gpuLadder,
  required double waitMinutes,
  required String runtimeName,
  required bool noReuse,
  required bool standardMem,
  required bool keepRuntime,
  int previewSrcW = 640,
  int previewSrcH = 480,
  String previewGpuOverride = '',
}) {
  final cfg = rawConfig.withPresetApplied();
  final profile = computeResolutionProfile(
    cfg.targetRes,
    sourceWidth: previewSrcW,
    sourceHeight: previewSrcH,
  );

  var previewGpu = previewGpuOverride.trim();
  if (!simulatedGpuHardware.containsKey(previewGpu)) {
    if (simulatedGpuHardware.containsKey(cfg.gpuProfile)) {
      previewGpu = cfg.gpuProfile;
    } else {
      List<String> ladder;
      try {
        ladder = parseGpuLadder(gpuLadder);
      } catch (_) {
        ladder = const <String>['L4'];
      }
      final first = ladder.isNotEmpty ? ladder.first : 'L4';
      const mapAcc = <String, String>{
        'G4': 'G4',
        'H100': 'H100',
        'A100': 'A100_80GB',
        'L4': 'L4',
        'T4': 'T4',
      };
      previewGpu = mapAcc[first] ?? 'L4';
    }
  }

  final hw = simulatedGpuHardware[previewGpu]!;
  final plan = resolveGpuPlan(cfg, hw, resolutionProfile: profile);

  var sampleInput = cfg.inputVideo.split(',').first.trim();
  if (sampleInput.isEmpty ||
      RegExp(r'^\d+$').hasMatch(sampleInput) ||
      sampleInput == 'batch_all' ||
      sampleInput == 'auto_latest_prepped' ||
      sampleInput == 'auto_latest_cleaned') {
    sampleInput = 'sample_video.mkv';
  }
  final runId = cfg.computeRunId(sampleInput, profile);
  final outFilename = cfg.finalOutputFilename(runId);

  final cli = buildRestoreCliCommand(
    config: rawConfig,
    storageMode: storageMode,
    workDir: workDir,
    localDir: localDir,
    downloadDir: downloadDir,
    gpuLadder: gpuLadder,
    waitMinutes: waitMinutes,
    runtimeName: runtimeName,
    noReuse: noReuse,
    standardMem: standardMem,
    keepRuntime: keepRuntime,
  );

  return LivePlanPreview(
    resolvedConfig: cfg,
    resolution: profile,
    selectedPreviewGpu: previewGpu,
    hardware: hw,
    gpuPlan: plan,
    runIdPreview: runId,
    outputFilenamePreview: outFilename,
    cliCommand: cli,
  );
}

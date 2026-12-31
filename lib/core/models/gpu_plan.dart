/// Hardware snapshots and GPU auto-tuning execution plans mirroring `pipeline/gpu.py`.
library;

class HardwareInfo {
  const HardwareInfo({
    required this.gpuName,
    required this.vramGb,
    required this.smMajor,
    required this.smMinor,
    required this.ramGb,
    this.cpuCount = 12,
    this.torchVersion = '2.6.0+cu130',
    this.cudaVersion = '13.0',
    this.pythonVersion = '3.13',
  });

  final String gpuName;
  final double vramGb;
  final int smMajor;
  final int smMinor;
  final double ramGb;
  final int cpuCount;
  final String torchVersion;
  final String cudaVersion;
  final String pythonVersion;

  String get smTag => 'sm_$smMajor$smMinor';
  bool get isBlackwell =>
      smMajor >= 10 ||
      gpuName.toUpperCase().contains('BLACKWELL') ||
      gpuName.toUpperCase().contains('RTX PRO 6000');

  int get cudaMajor {
    final seg = cudaVersion.split('.').first;
    return int.tryParse(seg) ?? 12;
  }
}

/// Reference hardware snapshots for live pre-flight GPU tuning & guardrail previews.
const Map<String, HardwareInfo> simulatedGpuHardware = <String, HardwareInfo>{
  'L4': HardwareInfo(
    gpuName: 'NVIDIA L4',
    vramGb: 22.0,
    smMajor: 8,
    smMinor: 9,
    ramGb: 53.0,
    cpuCount: 12,
  ),
  'A100_40GB': HardwareInfo(
    gpuName: 'NVIDIA A100-SXM4-40GB',
    vramGb: 39.6,
    smMajor: 8,
    smMinor: 0,
    ramGb: 83.5,
    cpuCount: 12,
  ),
  'A100_80GB': HardwareInfo(
    gpuName: 'NVIDIA A100-SXM4-80GB',
    vramGb: 79.2,
    smMajor: 8,
    smMinor: 0,
    ramGb: 167.0,
    cpuCount: 12,
  ),
  'H100': HardwareInfo(
    gpuName: 'NVIDIA H100 80GB HBM3',
    vramGb: 79.2,
    smMajor: 9,
    smMinor: 0,
    ramGb: 180.0,
    cpuCount: 26,
  ),
  'G4': HardwareInfo(
    gpuName: 'NVIDIA RTX PRO 6000 Blackwell Server Edition',
    vramGb: 95.6,
    smMajor: 12,
    smMinor: 0,
    ramGb: 176.5,
    cpuCount: 48,
  ),
  'T4': HardwareInfo(
    gpuName: 'Tesla T4',
    vramGb: 14.7,
    smMajor: 7,
    smMinor: 5,
    ramGb: 12.7,
    cpuCount: 2,
  ),
};

class FlashVSRPlan {
  const FlashVSRPlan({
    required this.attnKernel,
    required this.fallbackHardwareProfile,
    required this.decodeEvery,
    required this.cacheOffloadMode,
    required this.offloadOriginalCache,
    required this.serialTinyDecoder,
    required this.liveKernelSmokeTest,
    required this.ramOomRisk,
    required this.ramOomMessage,
  });

  final String attnKernel;
  final String fallbackHardwareProfile;
  final int decodeEvery;
  final String cacheOffloadMode;
  final bool offloadOriginalCache;
  final bool serialTinyDecoder;
  final bool liveKernelSmokeTest;
  final bool ramOomRisk;
  final String ramOomMessage;
}

class SeedVR2FallbackPlan {
  const SeedVR2FallbackPlan({
    required this.batchSize,
    required this.blocksToSwap,
    required this.swapIoComponents,
    required this.ditOffloadDevice,
    required this.vaeOffloadDevice,
    required this.tensorOffloadDevice,
    required this.vaeEncodeTiled,
    required this.vaeDecodeTiled,
    required this.vaeTileSize,
    required this.vaeTileOverlap,
  });

  final int batchSize;
  final int blocksToSwap;
  final bool swapIoComponents;
  final String ditOffloadDevice;
  final String vaeOffloadDevice;
  final String tensorOffloadDevice;
  final bool vaeEncodeTiled;
  final bool vaeDecodeTiled;
  final int vaeTileSize;
  final int vaeTileOverlap;
}

class SeedVR2Plan {
  SeedVR2Plan({
    required this.batchSize,
    required this.chunkSize,
    required this.temporalOverlap,
    required this.blocksToSwap,
    required this.swapIoComponents,
    required this.ditOffloadDevice,
    required this.vaeOffloadDevice,
    required this.tensorOffloadDevice,
    required this.vaeEncodeTiled,
    required this.vaeDecodeTiled,
    required this.vaeTileSize,
    required this.vaeTileOverlap,
    required this.attentionMode,
    required this.cacheDit,
    required this.cacheVae,
    required this.oomFallback,
  }) {
    if (batchSize < 1 || (batchSize - 1) % 4 != 0) {
      throw ArgumentError(
        'SeedVR2 batchSize must satisfy 4n+1, got $batchSize',
      );
    }
    if (blocksToSwap < 0) {
      throw ArgumentError(
        'SeedVR2 blocksToSwap must be >= 0, got $blocksToSwap',
      );
    }
    if (blocksToSwap > 0 && ditOffloadDevice != 'cpu') {
      throw ArgumentError(
        'SeedVR2 invariant violated: blocksToSwap=$blocksToSwap requires ditOffloadDevice="cpu", got "$ditOffloadDevice"',
      );
    }
  }

  final int batchSize;
  final int chunkSize;
  final int temporalOverlap;
  final int blocksToSwap;
  final bool swapIoComponents;
  final String ditOffloadDevice;
  final String vaeOffloadDevice;
  final String tensorOffloadDevice;
  final bool vaeEncodeTiled;
  final bool vaeDecodeTiled;
  final int vaeTileSize;
  final int vaeTileOverlap;
  final String attentionMode;
  final bool cacheDit;
  final bool cacheVae;
  final SeedVR2FallbackPlan oomFallback;
}

class GimmVfiPlan {
  const GimmVfiPlan({
    required this.dsFactor,
    required this.cupyPackage,
    required this.includeCcclHeader,
  });

  final double dsFactor;
  final String cupyPackage;
  final bool includeCcclHeader;
}

class RifePlan {
  const RifePlan({
    required this.useUhd,
    required this.useFp16,
  });

  final bool useUhd;
  final bool useFp16;
}

class GpuExecutionPlan {
  const GpuExecutionPlan({
    required this.profileName,
    required this.profileSource,
    required this.architecture,
    required this.recommendedSeedvr2Precision,
    required this.is4kTier,
    required this.flashvsr,
    required this.seedvr2,
    required this.gimmVfi,
    required this.rife,
    this.warnings = const <String>[],
    this.blockingErrors = const <String>[],
  });

  final String profileName;
  final String profileSource;
  final String architecture;
  final String recommendedSeedvr2Precision;
  final bool is4kTier;
  final FlashVSRPlan flashvsr;
  final SeedVR2Plan seedvr2;
  final GimmVfiPlan gimmVfi;
  final RifePlan rife;
  final List<String> warnings;
  final List<String> blockingErrors;
}

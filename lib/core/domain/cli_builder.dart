import 'dart:convert';

import '../models/pipeline_config.dart';

final RegExp _safeShellTokenRe = RegExp(r'^[A-Za-z0-9_@%+=:,./-]+$');

/// POSIX shell-quote matching Python's `shlex.quote`.
String quoteCliArg(String val) {
  if (val.isEmpty) return "''";
  if (_safeShellTokenRe.hasMatch(val)) return val;
  return "'${val.replaceAll("'", "'\"'\"'")}'";
}

/// Build the exact runnable `python -m pipeline.colab_api run ...` CLI command.
String buildRestoreCliCommand({
  required PipelineConfig config,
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
}) {
  final parts = <String>[
    'python',
    '-m',
    'pipeline.colab_api',
    'run',
    '--storage',
    storageMode,
    '--input',
    config.inputVideo.trim().isEmpty ? '1' : config.inputVideo.trim(),
  ];

  if (storageMode == 'drive') {
    final wd = workDir.trim();
    if (wd.isNotEmpty && wd != 'MyDrive/upscale') {
      parts.addAll(<String>['--work-dir', wd]);
    }
    final dl = downloadDir.trim();
    if (dl.isNotEmpty) {
      parts.addAll(<String>['--download-dir', dl]);
    }
  } else {
    final ld = localDir.trim();
    if (ld.isNotEmpty) {
      parts.addAll(<String>['--local-dir', ld]);
    }
  }

  final gpu = gpuLadder.trim();
  if (gpu.isNotEmpty && gpu != 'auto') {
    parts.addAll(<String>['--gpu', gpu]);
  }
  if ((waitMinutes - 20.0).abs() > 1e-6) {
    final formatted = waitMinutes == waitMinutes.roundToDouble()
        ? waitMinutes.round().toString()
        : waitMinutes.toString();
    parts.addAll(<String>['--wait-minutes', formatted]);
  }
  if (runtimeName.trim().isNotEmpty) {
    parts.addAll(<String>['--runtime', runtimeName.trim()]);
  }
  if (noReuse) parts.add('--no-reuse');
  if (standardMem) parts.add('--standard-mem');
  if (keepRuntime) parts.add('--keep-runtime');

  if (config.qualityPreset != 'custom') {
    parts.addAll(<String>['--preset', config.qualityPreset]);
  } else {
    parts.addAll(<String>['--target-res', config.targetRes]);
    parts.addAll(<String>['--upscaler', config.upscalerEngine]);
    if (config.upscalerEngine == 'flashvsr_plus') {
      parts.addAll(<String>['--vsr-mode', config.vsrMode]);
      parts.addAll(<String>[
        '--temporal-compression',
        config.temporalCompression.toString(),
      ]);
    } else {
      parts.addAll(<String>['--seedvr2-model', config.seedvr2Model]);
      parts.addAll(<String>[
        '--seedvr2-color-correction',
        config.seedvr2ColorCorrection,
      ]);
    }
    parts.addAll(<String>['--interp-multi', config.interpMulti.toString()]);
    if (config.interpMulti > 1) {
      parts.addAll(<String>['--interp-engine', config.interpEngine]);
    }
    parts.addAll(<String>['--export-format', config.exportFormat]);
    parts.addAll(<String>['--audio-mode', config.audioMode]);
    parts.addAll(<String>['--chunk-seconds', config.chunkSeconds.toString()]);
  }

  if (config.filmGrain != 'none') {
    parts.addAll(<String>['--film-grain', config.filmGrain]);
  }
  if (config.normalizeLufs != 'off') {
    parts.addAll(<String>['--normalize-lufs', config.normalizeLufs]);
  }
  if (config.useDeinterlace) {
    parts.add('--use-deinterlace');
  }
  if (config.testSeconds > 0) {
    parts.addAll(<String>['--test-seconds', config.testSeconds.toString()]);
    final ts = config.testStartTime.trim();
    if (ts.isNotEmpty && ts != '0') {
      parts.addAll(<String>['--test-start-time', ts]);
    }
  }
  if (config.gpuProfile != 'auto') {
    parts.addAll(<String>['--gpu-profile', config.gpuProfile]);
  }

  return parts.map(quoteCliArg).join(' ');
}

/// Build the runnable `python -m pipeline.colab_api tool <name> ...` command.
String buildToolCliCommand({
  required String toolName,
  required String storageMode,
  required String gpuLadder,
  required Map<String, dynamic> toolParams,
}) {
  final parts = <String>[
    'python',
    '-m',
    'pipeline.colab_api',
    'tool',
    toolName,
    '--storage',
    storageMode,
    '--gpu',
    gpuLadder.trim().isEmpty ? 'NONE' : gpuLadder.trim(),
    '--params-json',
    jsonEncode(toolParams),
  ];
  return parts.map(quoteCliArg).join(' ');
}

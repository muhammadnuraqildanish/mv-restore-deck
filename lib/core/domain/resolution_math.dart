import 'dart:math' as math;

import '../constants/pipeline_constants.dart';
import '../models/pipeline_config.dart';

final RegExp _unsafeFsCharsRe = RegExp(r'[<>:"/\\|?*\x00-\x1f]+');
final RegExp _wsRunRe = RegExp(r'\s+');
final RegExp _trimEdgeRe = RegExp(r'^[._]+|[._]+$');

final List<RegExp> _secretPrefixPatterns = <RegExp>[
  RegExp(r'(Bearer\s+)[A-Za-z0-9._\-+/=]+', caseSensitive: false),
  RegExp(
    r"(X-Colab-Runtime-Proxy-Token['\x22]?\s*[:=]\s*['\x22]?)[A-Za-z0-9._\-+/=]+",
    caseSensitive: false,
  ),
];

final List<RegExp> _secretRawPatterns = <RegExp>[
  RegExp(r'ya29\.[A-Za-z0-9._\-]+'),
  RegExp(r'1//[A-Za-z0-9._\-]+'),
];

/// Redact bearer tokens, refresh tokens, and proxy tokens before logging.
String maskSecrets(String text) {
  var masked = text;
  for (final pat in _secretPrefixPatterns) {
    masked = masked.replaceAllMapped(pat, (m) => '${m.group(1)}[REDACTED]');
  }
  for (final pat in _secretRawPatterns) {
    masked = masked.replaceAll(pat, '[REDACTED]');
  }
  return masked;
}

/// Make a tag Windows / Google Drive safe (replaces `:` with `x` and strips unsafe chars).
String sanitizeFilenameTag(String tag) {
  final replaced = tag.replaceAll(':', 'x');
  var cleaned = replaced.replaceAll(_unsafeFsCharsRe, '_');
  cleaned = cleaned.replaceAll(_wsRunRe, '_').replaceAll(_trimEdgeRe, '');
  return cleaned.isEmpty ? 'run' : cleaned;
}

/// Parse seconds string (`"45"`, `"1:23.5"`, `"00:01:23"`) into non-negative seconds.
double parseTimestampSeconds(Object? value) {
  if (value == null) return 0.0;
  if (value is num) {
    final v = value.toDouble();
    if (!v.isFinite || v < 0) {
      throw ArgumentError('Timestamp must be >= 0, got $value');
    }
    return v;
  }
  final raw = value.toString().trim();
  if (raw.isEmpty || raw == '0') return 0.0;
  if (!raw.contains(':')) {
    final parsed = double.tryParse(raw);
    if (parsed == null || !parsed.isFinite || parsed < 0) {
      throw ArgumentError('Invalid timestamp: "$raw"');
    }
    return parsed;
  }
  final parts = raw.split(':');
  if (parts.length < 2 || parts.length > 3) {
    throw ArgumentError('Invalid timestamp format (expected MM:SS or HH:MM:SS): "$raw"');
  }
  double total = 0.0;
  for (final p in parts) {
    final seg = double.tryParse(p.trim());
    if (seg == null || !seg.isFinite || seg < 0) {
      throw ArgumentError('Invalid numeric segment in timestamp: "$raw"');
    }
    total = total * 60.0 + seg;
  }
  return total;
}

/// Format byte sizes cleanly for human display (`B`, `KiB`, `MiB`, `GiB`, `TiB`).
String formatBytes(int bytes) {
  if (bytes < 0) return '0 B';
  const units = <String>['B', 'KB', 'MB', 'GB', 'TB'];
  double val = bytes.toDouble();
  var idx = 0;
  while (val >= 1024.0 && idx < units.length - 1) {
    val /= 1024.0;
    idx++;
  }
  if (idx == 0) return '$bytes B';
  return '${val.toStringAsFixed(val >= 100 ? 1 : 2)} ${units[idx]}';
}

/// Format duration in seconds into concise human text (`45s`, `12m 30s`, `1h 05m`).
String formatDuration(double seconds) {
  final secs = math.max(0, seconds.round());
  if (secs < 60) return '${secs}s';
  final mins = secs ~/ 60;
  final remS = secs % 60;
  if (mins < 60) return '${mins}m ${remS.toString().padLeft(2, '0')}s';
  final hrs = mins ~/ 60;
  final remM = mins % 60;
  return '${hrs}h ${remM.toString().padLeft(2, '0')}m';
}

int _ceil128(int val) => math.max(128, (val / 128.0).ceil() * 128);

int _roundEven(double val) => math.max(2, (val / 2.0).round() * 2);

(int, int) _chooseOversampledCanvas(
  int finalW,
  int finalH,
  double targetDar, {
  required bool is4kTier,
}) {
  final baseW = _ceil128(finalW);
  final baseH = _ceil128(finalH);
  final maxPixels = is4kTier ? (3840 * 2176) : (2048 * 1152);

  final candidates = <(double, int, int, int)>[];
  for (final dw in const <int>[0, 128, 256]) {
    for (final dh in const <int>[0, 128, 256]) {
      final w = baseW + dw;
      final h = baseH + dh;
      final area = w * h;
      if ((dw > 0 || dh > 0) && area > maxPixels) continue;
      final ratioErr = ((w / h) - targetDar).abs() / math.max(1e-6, targetDar);
      candidates.add((ratioErr, area, w, h));
    }
  }

  candidates.sort((a, b) {
    final ea = (a.$1 * 100000).round();
    final eb = (b.$1 * 100000).round();
    final cmp = ea.compareTo(eb);
    return cmp != 0 ? cmp : a.$2.compareTo(b.$2);
  });

  final best = candidates.first;
  return (best.$3, best.$4);
}

/// Resolve explicit or `auto_1080p` / `auto_4K` target into a validated [ResolutionProfile].
/// Matches `compute_resolution_profile()` in `pipeline/config.py` exactly.
ResolutionProfile computeResolutionProfile(
  String targetRes, {
  int? sourceWidth,
  int? sourceHeight,
  int sarNum = 1,
  int sarDen = 1,
  double? dar,
}) {
  if (!targetResOptions.contains(targetRes)) {
    throw ArgumentError(
      'TARGET_RES must be one of $targetResOptions, got "$targetRes"',
    );
  }

  final explicit = explicitResolutionProfiles[targetRes];
  if (explicit != null) return explicit;

  final is4k = targetRes == 'auto_4K';
  final decodeEvery = is4k ? 16 : 28;
  final dsScale = is4k ? 0.25 : 0.5;
  final tierPrefix = is4k ? '4K' : '1080p';

  double? effDar = (dar != null && dar > 0) ? dar : null;
  if (effDar == null &&
      sourceWidth != null &&
      sourceHeight != null &&
      sourceWidth > 0 &&
      sourceHeight > 0) {
    final effSar = sarDen > 0 ? (sarNum / sarDen) : 1.0;
    effDar = (sourceWidth * effSar) / sourceHeight;
  }
  if (effDar == null || !effDar.isFinite || effDar <= 0) {
    effDar = 16.0 / 9.0;
  }

  // Snap near-standard 4:3 (~1.333) and 16:9 (~1.778) within ±4.5%
  if (((effDar - (4.0 / 3.0)).abs() / (4.0 / 3.0)) <= 0.045) {
    final base = explicitResolutionProfiles[is4k ? '4K_4:3' : '1080p_4:3']!;
    return base.copyWith(name: targetRes);
  }

  if (((effDar - (16.0 / 9.0)).abs() / (16.0 / 9.0)) <= 0.045) {
    if (is4k) {
      return explicitResolutionProfiles['4K']!.copyWith(name: targetRes);
    }
    // 2048x1152 is exact 16:9, divisible by 128, and strictly oversamples >= 1920x1080
    return ResolutionProfile(
      name: targetRes,
      flashW: 2048,
      flashH: 1152,
      finalW: 1920,
      finalH: 1080,
      decodeEvery: 28,
      dsScale: 0.5,
      is4kTier: false,
      aspectLabel: '16:9',
      safeTag: '1080p',
    );
  }

  // Custom aspect ratio (2.39:1 cinemascope, 1.85:1, 1:1 square, 9:16 portrait, etc.)
  final int boxW;
  final int boxH;
  if (effDar >= 1.0) {
    boxW = is4k ? 3840 : 1920;
    boxH = is4k ? 2160 : 1080;
  } else {
    boxW = is4k ? 2160 : 1080;
    boxH = is4k ? 3840 : 1920;
  }

  final int finalW;
  final int finalH;
  if (effDar >= (boxW / boxH)) {
    finalW = boxW;
    finalH = _roundEven(boxW / effDar);
  } else {
    finalH = boxH;
    finalW = _roundEven(boxH * effDar);
  }

  final (flashW, flashH) = _chooseOversampledCanvas(
    finalW,
    finalH,
    effDar,
    is4kTier: is4k,
  );
  final aspectLabel = '${effDar.toStringAsFixed(2)}:1';
  final safeTag = sanitizeFilenameTag('${tierPrefix}_${finalW}x$finalH');

  return ResolutionProfile(
    name: targetRes,
    flashW: flashW,
    flashH: flashH,
    finalW: finalW,
    finalH: finalH,
    decodeEvery: decodeEvery,
    dsScale: dsScale,
    is4kTier: is4k,
    aspectLabel: aspectLabel,
    safeTag: safeTag,
  );
}

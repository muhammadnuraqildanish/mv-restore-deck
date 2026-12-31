import 'dart:io';

import 'package:path/path.dart' as p;

import 'resolution_math.dart';

/// Parsed summary of a local `VIDEO_TS` (or parent DVD) folder ready for upload.
class LocalDvdFolderInfo {
  const LocalDvdFolderInfo({
    required this.resolvedDir,
    required this.files,
    required this.totalBytes,
    required this.ifoCount,
    required this.vobCount,
    required this.bupCount,
  });

  final Directory resolvedDir;
  final List<File> files;
  final int totalBytes;
  final int ifoCount;
  final int vobCount;
  final int bupCount;

  bool get isValidVideoTs => ifoCount > 0 || vobCount > 0;
  String get sizeHuman => formatBytes(totalBytes);

  String get summaryLine {
    if (files.isEmpty) {
      return 'Empty folder (${p.basename(resolvedDir.path)}) — no VIDEO_TS files found';
    }
    final parts = <String>[];
    if (ifoCount > 0) parts.add('$ifoCount IFO');
    if (bupCount > 0) parts.add('$bupCount BUP');
    if (vobCount > 0) parts.add('$vobCount VOB');
    final detail = parts.isNotEmpty ? parts.join(' · ') : '${files.length} files';
    return '${p.basename(resolvedDir.path)} · ${files.length} files ($detail · $sizeHuman)';
  }
}

final RegExp _vtsIfoPattern = RegExp(r'^VTS_\d{2}_0\.IFO$', caseSensitive: false);

bool _hasDirectDvdFiles(Directory dir) {
  for (final entity in dir.listSync(followLinks: false)) {
    if (entity is! File) continue;
    final name = p.basename(entity.path);
    final upper = name.toUpperCase();
    if (upper == 'VIDEO_TS.IFO' ||
        _vtsIfoPattern.hasMatch(name) ||
        upper.endsWith('.VOB')) {
      return true;
    }
  }
  return false;
}

/// Inspect a local `VIDEO_TS` folder or a parent DVD folder containing `VIDEO_TS/`.
/// Returns null only if [dir] does not exist.
LocalDvdFolderInfo? inspectLocalDvdDirectory(Directory dir) {
  if (!dir.existsSync()) return null;

  Directory target = dir;
  if (!_hasDirectDvdFiles(dir)) {
    for (final child in dir.listSync(followLinks: false)) {
      if (child is Directory &&
          p.basename(child.path).toUpperCase() == 'VIDEO_TS') {
        target = child;
        break;
      }
    }
  }

  final files = <File>[];
  var totalBytes = 0;
  var ifo = 0;
  var vob = 0;
  var bup = 0;

  for (final entity in target.listSync(followLinks: false)) {
    if (entity is! File) continue;
    final name = p.basename(entity.path);
    if (name.startsWith('.')) continue;
    files.add(entity);
    final sz = entity.lengthSync();
    totalBytes += sz;
    final ext = p.extension(name).toLowerCase();
    if (ext == '.ifo') ifo++;
    if (ext == '.vob') vob++;
    if (ext == '.bup') bup++;
  }

  files.sort(
    (a, b) => p.basename(a.path).toLowerCase().compareTo(
          p.basename(b.path).toLowerCase(),
        ),
  );

  return LocalDvdFolderInfo(
    resolvedDir: target,
    files: files,
    totalBytes: totalBytes,
    ifoCount: ifo,
    vobCount: vob,
    bupCount: bup,
  );
}

/// Resolve either a `VIDEO_TS` folder, a parent DVD folder containing `VIDEO_TS/`,
/// or a direct `VIDEO_TS.IFO` file path into [LocalDvdFolderInfo].
LocalDvdFolderInfo? inspectLocalDvdPath(String rawPath) {
  final trimmed = rawPath.trim();
  if (trimmed.isEmpty) return null;
  final dir = Directory(trimmed);
  if (dir.existsSync()) {
    return inspectLocalDvdDirectory(dir);
  }
  final file = File(trimmed);
  if (file.existsSync() && p.basename(file.path).toUpperCase() == 'VIDEO_TS.IFO') {
    return inspectLocalDvdDirectory(file.parent);
  }
  return null;
}

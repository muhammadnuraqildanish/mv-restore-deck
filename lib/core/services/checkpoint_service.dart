import 'dart:convert';
import 'dart:io';

import 'package:path/path.dart' as p;

import '../domain/resolution_math.dart';
import '../models/colab_models.dart';
import 'drive_rest_client.dart';

/// Result of a checkpoint scan or dry-run/confirmed cleanup operation.
class CheckpointOperationResult {
  const CheckpointOperationResult({
    required this.entries,
    required this.log,
    required this.deletedCount,
  });

  final List<LocalCheckpointEntry> entries;
  final String log;
  final int deletedCount;
}

/// Dry-run-first chunk checkpoint inspector & cleaner for both Local directories
/// and Google Drive (`MyDrive/upscale/chunks/`), matching `list_or_clean_checkpoints()`.
class CheckpointService {
  const CheckpointService();

  /// Scan or clean local chunk checkpoints under `<workDir>/chunks/<run_id>/`.
  Future<CheckpointOperationResult> manageLocalCheckpoints({
    required String workDir,
    String action = 'list',
    String targetRunId = '',
    bool confirmDelete = false,
  }) async {
    final root = Directory(workDir);
    final chunksRoot = Directory(p.join(root.path, 'chunks'));
    final logBuf = StringBuffer()
      ..writeln('=== LOCAL CHECKPOINTS ($workDir) ===');

    if (!chunksRoot.existsSync()) {
      logBuf.writeln('No chunks/ folder found in $workDir.');
      return CheckpointOperationResult(
        entries: const <LocalCheckpointEntry>[],
        log: logBuf.toString(),
        deletedCount: 0,
      );
    }

    final runDirs = chunksRoot
        .listSync()
        .whereType<Directory>()
        .toList()
      ..sort((a, b) => p.basename(a.path).compareTo(p.basename(b.path)));

    final topFiles = root.existsSync()
        ? root.listSync().whereType<File>().map((f) => p.basename(f.path)).toList()
        : const <String>[];

    final entries = <LocalCheckpointEntry>[];
    final dirByRunId = <String, Directory>{};

    for (var i = 0; i < runDirs.length; i++) {
      final dir = runDirs[i];
      final runId = p.basename(dir.path);
      dirByRunId[runId] = dir;

      var doneChunks = 0;
      var sizeBytes = 0;
      var expectedChunks = 0;
      var engine = '';
      var targetRes = '';

      for (final entity in dir.listSync(recursive: true)) {
        if (entity is File) {
          final name = p.basename(entity.path);
          sizeBytes += entity.lengthSync();
          if (name.startsWith('chunk_') && name.endsWith('.mp4')) {
            doneChunks++;
          } else if (name == 'manifest.json') {
            try {
              final m = jsonDecode(await entity.readAsString()) as Map<String, dynamic>;
              if (m['total_chunks'] is num) {
                expectedChunks = (m['total_chunks'] as num).toInt();
              } else if (m['expected_chunks'] is num) {
                expectedChunks = (m['expected_chunks'] as num).toInt();
              }
              engine = (m['upscaler_engine'] ?? m['engine'] ?? '').toString();
              targetRes = (m['target_res'] ?? '').toString();
            } catch (_) {}
          }
        }
      }

      final finals = topFiles
          .where((n) => n.startsWith('${runId}_') && (n.endsWith('.mp4') || n.endsWith('.mov')))
          .toList();

      entries.add(
        LocalCheckpointEntry(
          index: i + 1,
          runId: runId,
          doneChunks: doneChunks,
          expectedChunks: expectedChunks,
          sizeBytes: sizeBytes,
          hasFinalOutput: finals.isNotEmpty,
          finalOutputs: finals,
          engine: engine,
          targetRes: targetRes,
        ),
      );
    }

    for (final e in entries) {
      logBuf.writeln(
        '  [${e.index}] ${e.runId} | ${e.doneChunks}/${e.expectedChunks > 0 ? e.expectedChunks : "?"} chunks | '
        '${e.sizeHuman} | ${e.hasFinalOutput ? "COMPLETED" : "IN PROGRESS"}',
      );
    }

    if (action == 'list' || entries.isEmpty) {
      return CheckpointOperationResult(
        entries: entries,
        log: logBuf.toString(),
        deletedCount: 0,
      );
    }

    final targets = _selectTargets(entries, action: action, targetRunId: targetRunId);
    if (targets.isEmpty) {
      logBuf.writeln('No checkpoints matched action="$action" target="$targetRunId".');
      return CheckpointOperationResult(
        entries: entries,
        log: logBuf.toString(),
        deletedCount: 0,
      );
    }

    if (!confirmDelete) {
      logBuf.writeln(
        '\n[DRY-RUN] Would delete ${targets.length} checkpoint folder(s) '
        '(${formatBytes(targets.fold(0, (s, e) => s + e.sizeBytes))}):',
      );
      for (final t in targets) {
        logBuf.writeln('  - ${t.runId} (${t.sizeHuman})');
      }
      logBuf.writeln('Enable "Confirm Delete" to permanently remove them.');
      return CheckpointOperationResult(
        entries: entries,
        log: logBuf.toString(),
        deletedCount: 0,
      );
    }

    var deleted = 0;
    for (final t in targets) {
      final dir = dirByRunId[t.runId];
      if (dir != null && dir.existsSync()) {
        await dir.delete(recursive: true);
        deleted++;
        logBuf.writeln('[Deleted] ${t.runId} (${t.sizeHuman})');
      }
    }

    final remaining = entries.where((e) => !targets.any((t) => t.runId == e.runId)).toList();
    return CheckpointOperationResult(
      entries: remaining,
      log: logBuf.toString(),
      deletedCount: deleted,
    );
  }

  /// Directly inspect & dry-run-first clean Google Drive `MyDrive/upscale/chunks/`
  /// with ZERO GPU needed via Drive REST v3!
  Future<CheckpointOperationResult> manageDriveCheckpoints({
    required DriveRestClient drive,
    required String workDir,
    String action = 'list',
    String targetRunId = '',
    bool confirmDelete = false,
  }) async {
    final logBuf = StringBuffer()
      ..writeln('=== GOOGLE DRIVE CHECKPOINTS ($workDir/chunks) ===');

    final workFolderId = await drive.ensureFolderPath(workDir, create: false);
    final topItems = await drive.listFolder(workFolderId);
    final topNames = topItems.map((m) => (m['name'] ?? '').toString()).toList();
    final chunksMeta = await drive.findChild(
      workFolderId,
      'chunks',
      mimeType: DriveRestClient.folderMime,
    );

    if (chunksMeta == null) {
      logBuf.writeln('No chunks/ folder found in $workDir.');
      return CheckpointOperationResult(
        entries: const <LocalCheckpointEntry>[],
        log: logBuf.toString(),
        deletedCount: 0,
      );
    }

    final runFolders = (await drive.listFolder(chunksMeta['id'].toString()))
        .where((e) => e['mimeType'] == DriveRestClient.folderMime)
        .toList();

    final entries = <LocalCheckpointEntry>[];
    final folderIdByRun = <String, String>{};

    for (var i = 0; i < runFolders.length; i++) {
      final rf = runFolders[i];
      final runId = (rf['name'] ?? '').toString();
      final rfId = (rf['id'] ?? '').toString();
      folderIdByRun[runId] = rfId;

      final children = await drive.listFolder(rfId);
      var doneChunks = 0;
      var sizeBytes = 0;
      for (final ch in children) {
        final cname = (ch['name'] ?? '').toString();
        sizeBytes += int.tryParse((ch['size'] ?? '0').toString()) ?? 0;
        if (cname.startsWith('chunk_') && cname.endsWith('.mp4')) {
          doneChunks++;
        }
      }
      final finals = topNames
          .where((n) => n.startsWith('${runId}_') && (n.endsWith('.mp4') || n.endsWith('.mov')))
          .toList();

      entries.add(
        LocalCheckpointEntry(
          index: i + 1,
          runId: runId,
          doneChunks: doneChunks,
          expectedChunks: 0,
          sizeBytes: sizeBytes,
          hasFinalOutput: finals.isNotEmpty,
          finalOutputs: finals,
          engine: 'drive',
          targetRes: '',
        ),
      );
      logBuf.writeln(
        '  [${i + 1}] $runId | $doneChunks chunks | ${formatBytes(sizeBytes)} | '
        '${finals.isNotEmpty ? "COMPLETED" : "IN PROGRESS"}',
      );
    }

    if (action == 'list' || entries.isEmpty) {
      return CheckpointOperationResult(
        entries: entries,
        log: logBuf.toString(),
        deletedCount: 0,
      );
    }

    final targets = _selectTargets(entries, action: action, targetRunId: targetRunId);
    if (targets.isEmpty) {
      logBuf.writeln('No Drive checkpoints matched action="$action" target="$targetRunId".');
      return CheckpointOperationResult(
        entries: entries,
        log: logBuf.toString(),
        deletedCount: 0,
      );
    }

    if (!confirmDelete) {
      logBuf.writeln(
        '\n[DRY-RUN] Would delete ${targets.length} Drive checkpoint folder(s):',
      );
      for (final t in targets) {
        logBuf.writeln('  - ${t.runId} (${t.sizeHuman})');
      }
      logBuf.writeln('Enable "Confirm Delete" to permanently remove them from Google Drive.');
      return CheckpointOperationResult(
        entries: entries,
        log: logBuf.toString(),
        deletedCount: 0,
      );
    }

    var deleted = 0;
    for (final t in targets) {
      final fid = folderIdByRun[t.runId];
      if (fid != null) {
        await drive.deleteFile(fid);
        deleted++;
        logBuf.writeln('[Deleted from Drive] ${t.runId} (${t.sizeHuman})');
      }
    }
    final remaining = entries.where((e) => !targets.any((t) => t.runId == e.runId)).toList();
    return CheckpointOperationResult(
      entries: remaining,
      log: logBuf.toString(),
      deletedCount: deleted,
    );
  }

  List<LocalCheckpointEntry> _selectTargets(
    List<LocalCheckpointEntry> entries, {
    required String action,
    required String targetRunId,
  }) {
    switch (action) {
      case 'delete_all':
        return entries;
      case 'delete_completed':
        return entries.where((e) => e.hasFinalOutput).toList();
      case 'delete_one':
        final t = targetRunId.trim();
        if (t.isEmpty) return const <LocalCheckpointEntry>[];
        final idx = int.tryParse(t.startsWith('#') ? t.substring(1) : t);
        return entries
            .where((e) => (idx != null && e.index == idx) || e.runId == t)
            .toList();
      default:
        return const <LocalCheckpointEntry>[];
    }
  }
}

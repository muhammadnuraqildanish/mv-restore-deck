import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:path/path.dart' as p;
import 'package:uuid/uuid.dart';

import '../constants/pipeline_constants.dart';
import '../domain/resolution_math.dart';
import '../models/colab_models.dart';
import 'auth_service.dart';
import 'colab_api_client.dart';
import 'jupyter_proxy_client.dart';
import 'payload_bundler.dart';

class JobMonitorResult {
  const JobMonitorResult({
    required this.jobId,
    required this.state,
    required this.status,
    required this.downloadedOutputs,
    required this.outputsVerified,
    required this.disconnected,
    required this.completedChunks,
    required this.totalChunks,
  });

  final String jobId;
  final String state;
  final Map<String, dynamic> status;
  final List<String> downloadedOutputs;
  final bool outputsVerified;
  final bool disconnected;
  final int completedChunks;
  final int totalChunks;
}

/// High-level pure-Dart orchestrator mirroring `launch_remote_job()` and
/// `monitor_remote_job()` in `pipeline/colab_api.py`.
class JobOrchestrator {
  JobOrchestrator({
    PayloadBundler? bundler,
    Directory? configDirOverride,
    Uuid? uuid,
  })  : _bundler = bundler ?? const PayloadBundler(),
        _configDirOverride = configDirOverride,
        _uuid = uuid ?? const Uuid();

  final PayloadBundler _bundler;
  final Directory? _configDirOverride;
  final Uuid _uuid;

  Future<Directory> _jobsDir() async {
    final base = _configDirOverride ?? await defaultConfigDirectory();
    final dir = Directory(p.join(base.path, 'jobs'));
    if (!dir.existsSync()) {
      await dir.create(recursive: true);
    }
    return dir;
  }

  Future<File> saveJobRecord(RemoteJobRecord record) async {
    final dir = await _jobsDir();
    final file = File(p.join(dir.path, '${sanitizeFilenameTag(record.jobId)}.json'));
    final encoded = const JsonEncoder.withIndent('  ').convert(record.toJson());
    await file.writeAsString('$encoded\n');
    return file;
  }

  Future<List<RemoteJobRecord>> listSavedJobRecords({int limit = 25}) async {
    final dir = await _jobsDir();
    final files = dir
        .listSync()
        .whereType<File>()
        .where((f) => f.path.endsWith('.json'))
        .toList()
      ..sort(
        (a, b) => b.statSync().modified.compareTo(a.statSync().modified),
      );
    final out = <RemoteJobRecord>[];
    for (final f in files.take(limit)) {
      try {
        final decoded = jsonDecode(await f.readAsString()) as Map<String, dynamic>;
        out.add(RemoteJobRecord.fromJson(decoded));
      } catch (_) {}
    }
    return out;
  }

  Future<RemoteJobRecord> loadJobRecord(String jobId) async {
    final dir = await _jobsDir();
    if (jobId == 'latest') {
      final all = await listSavedJobRecords(limit: 1);
      if (all.isEmpty) {
        throw FileSystemException('No saved detached Colab API jobs found.', dir.path);
      }
      return all.first;
    }
    final file = File(p.join(dir.path, '${sanitizeFilenameTag(jobId)}.json'));
    if (!file.existsSync()) {
      throw FileSystemException('Colab API job record not found.', file.path);
    }
    final decoded = jsonDecode(await file.readAsString()) as Map<String, dynamic>;
    return RemoteJobRecord.fromJson(decoded);
  }

  Future<DateTime> _pushDriveAccessToken(
    JupyterProxyClient proxy,
    ColabApiClient api,
  ) async {
    final token = await api.ensureAccessToken();
    await proxy.uploadText(token, remoteDriveTokenRel);
    return DateTime.now();
  }

  /// Upload `.tar.gz` payload, local inputs/resume chunks (in Local mode),
  /// short-lived Drive token (in Drive mode), remote driver script, and start
  /// detached execution inside a busy Jupyter Python 3 kernel.
  Future<(RemoteJobRecord, JupyterProxyClient)> launchRemoteJob({
    required ColabApiClient api,
    required ColabRuntime runtime,
    required Map<String, dynamic> jobPayload,
    String storageMode = 'drive',
    List<File> localInputFiles = const <File>[],
    Map<String, File> localRelativeFiles = const <String, File>{},
    Directory? localDir,
    Directory? downloadDir,
    bool autoDisconnect = true,
    JupyterProxyClient? proxy,
    Future<Uint8List> Function()? tarBytesProvider,
    void Function(String line)? onLog,
  }) async {
    void log(String msg) => onLog?.call('$msg\n');
    final rtProxy = proxy ?? JupyterProxyClient(api: api, runtime: runtime);

    log('[Upload] Packing all 12 pipeline/*.py modules into in-memory .tar.gz...');
    final tarBytes = tarBytesProvider != null
        ? await tarBytesProvider()
        : await _bundler.buildFromAssets();
    log('[Upload] Uploading pipeline bundle (${formatBytes(tarBytes.length)}) -> /$remoteBundleRel ...');
    await rtProxy.uploadBytes(tarBytes, remoteBundleRel);

    if (storageMode == 'local') {
      final workRel = remoteWorkRoot.replaceFirst(RegExp(r'^/+'), '');
      await rtProxy.ensureRemoteDir(workRel);
      for (final src in localInputFiles) {
        final fname = p.basename(src.path);
        final remoteDst = '$workRel/$fname';
        final size = await src.length();
        log('[Upload] Streaming local input "$fname" (${formatBytes(size)}) in 24 MiB chunks -> /$remoteDst ...');
        await rtProxy.uploadFile(src, remoteDst);
      }

      if (localRelativeFiles.isNotEmpty) {
        final sortedRel = localRelativeFiles.keys.toList()..sort();
        final ensuredDirs = <String>{workRel};
        for (final rel in sortedRel) {
          final src = localRelativeFiles[rel]!;
          final cleanRel = rel.replaceAll('\\', '/').replaceFirst(RegExp(r'^/+'), '');
          final remoteDst = '$workRel/$cleanRel';
          final parentDir = p.posix.dirname(remoteDst);
          if (parentDir != '.' && !ensuredDirs.contains(parentDir)) {
            await rtProxy.ensureRemoteDir(parentDir);
            ensuredDirs.add(parentDir);
          }
          final size = await src.length();
          log('[Upload] Streaming "$cleanRel" (${formatBytes(size)}) -> /$remoteDst ...');
          await rtProxy.uploadFile(src, remoteDst);
        }
      }

      if (localDir != null) {
        final chunksRoot = Directory(p.join(localDir.path, 'chunks'));
        if (chunksRoot.existsSync()) {
          final runDirs = chunksRoot.listSync().whereType<Directory>().toList()
            ..sort((a, b) => a.path.compareTo(b.path));
          for (final runDir in runDirs) {
            final runName = p.basename(runDir.path);
            final files = runDir.listSync().whereType<File>().toList()
              ..sort((a, b) => a.path.compareTo(b.path));
            for (final ck in files) {
              final cname = p.basename(ck.path);
              if (cname == 'manifest.json' ||
                  (cname.startsWith('chunk_') && cname.endsWith('.mp4'))) {
                final remCk = '$workRel/chunks/$runName/$cname';
                log('[Resume Upload] Syncing local checkpoint $runName/$cname...');
                await rtProxy.uploadFile(ck, remCk);
              }
            }
          }
        }
      }
    }

    if (storageMode == 'drive') {
      await _pushDriveAccessToken(rtProxy, api);
    }

    await rtProxy.uploadText(
      const JsonEncoder.withIndent('  ').convert(jobPayload),
      remoteJobJsonRel,
    );
    await rtProxy.uploadText(
      _bundler.generateRemoteDriverScript(),
      remoteDriverRel,
    );

    final kernelId = await rtProxy.createKernel(name: 'python3');
    const launchCode = 'import os, runpy\n'
        "if os.path.exists('/$remoteDriveTokenRel'):\n"
        "    try: os.chmod('/$remoteDriveTokenRel', 0o600)\n"
        '    except OSError: pass\n'
        "runpy.run_path('/$remoteDriverRel', run_name='__main__')\n";

    await rtProxy.launchDetachedCell(kernelId, launchCode);

    final now = DateTime.now().toUtc();
    final ts = '${now.year.toString().padLeft(4, '0')}'
        '${now.month.toString().padLeft(2, '0')}'
        '${now.day.toString().padLeft(2, '0')}_'
        '${now.hour.toString().padLeft(2, '0')}'
        '${now.minute.toString().padLeft(2, '0')}'
        '${now.second.toString().padLeft(2, '0')}';
    final jobId = '${ts}_${_uuid.v4().replaceAll('-', '').substring(0, 6)}';

    final record = RemoteJobRecord(
      jobId: jobId,
      kind: (jobPayload['kind'] ?? 'pipeline').toString(),
      runtimeName: runtime.name,
      accelerator: runtime.runtimeSpec.accelerator,
      kernelId: kernelId,
      storageMode: storageMode,
      workDir: (jobPayload['drive_work_dir'] ?? 'MyDrive/upscale').toString(),
      localDir: localDir?.path ?? '',
      downloadDir: downloadDir?.path ?? '',
      autoDisconnect: autoDisconnect,
      createdAtUtc: now.toIso8601String(),
      specSummary: runtime.runtimeSpec.label,
    );
    await saveJobRecord(record);

    log('[Launched] Job ID: ${record.jobId} | Runtime: ${runtime.name} (${runtime.runtimeSpec.label})');
    log('[Tip] Job runs detached inside Colab kernel $kernelId — safe to re-attach anytime.');
    return (record, rtProxy);
  }

  /// Tail remote logs, refresh ~1-hour proxy token + 40-min Drive token, sync
  /// local per-chunk checkpoints, download & verify final output, and delete
  /// the runtime STRICTLY AFTER verifying final output persistence.
  Future<JobMonitorResult> monitorRemoteJob({
    required ColabApiClient api,
    required RemoteJobRecord record,
    JupyterProxyClient? proxy,
    Duration pollInterval = const Duration(seconds: 5),
    Duration driveTokenRefreshInterval = const Duration(seconds: 2400),
    void Function(String chunk)? onLog,
    void Function(int completedChunks, int totalChunks, Map<String, dynamic> status)?
        onProgress,
    bool Function()? isDetached,
  }) async {
    final rtProxy = proxy ??
        JupyterProxyClient(
          api: api,
          runtime: await api.getRuntime(record.runtimeName),
        );

    var logOffset = 0;
    final syncedChunks = <String>{};
    final downloadedOutputs = <String>[];
    var lastDrivePush = DateTime.now();
    var lastStatus = <String, dynamic>{};
    final localRoot =
        record.localDir.isNotEmpty ? Directory(record.localDir) : null;
    final dlRoot = record.downloadDir.isNotEmpty
        ? Directory(record.downloadDir)
        : localRoot;

    Future<void> syncLocalChunks(Map<String, dynamic> statusObj) async {
      if (record.storageMode != 'local' || localRoot == null) return;
      final completed = statusObj['completed_chunks'];
      if (completed is! List) return;
      for (final rawCk in completed) {
        if (rawCk is! Map) continue;
        final ck = rawCk.cast<String, dynamic>();
        final remPath = (ck['remote_path'] ?? '').toString();
        final runId = (ck['run_id'] ?? 'run').toString();
        final fname = (ck['filename'] ?? p.basename(remPath)).toString();
        if (remPath.isEmpty || syncedChunks.contains(remPath)) continue;
        final dst = File(p.join(localRoot.path, 'chunks', runId, fname));
        final expSz = ck['size_bytes'] is num ? (ck['size_bytes'] as num).toInt() : null;
        onLog?.call('\n[Local Checkpoint Sync] Downloading $runId/$fname...\n');
        await rtProxy.downloadFile(remPath, dst, expectedSize: expSz);
        final manifestRem = (ck['manifest_remote_path'] ?? '').toString();
        if (manifestRem.isNotEmpty) {
          try {
            await rtProxy.downloadFile(
              manifestRem,
              File(p.join(localRoot.path, 'chunks', runId, 'manifest.json')),
              resume: false,
            );
          } catch (_) {}
        }
        syncedChunks.add(remPath);
      }
    }

    while (true) {
      if (isDetached?.call() == true) {
        onLog?.call(
          '\n[Detached] Monitor paused locally — remote job is still running on ${record.runtimeName}.\n',
        );
        return JobMonitorResult(
          jobId: record.jobId,
          state: 'running',
          status: lastStatus,
          downloadedOutputs: downloadedOutputs,
          outputsVerified: false,
          disconnected: false,
          completedChunks: _countCompletedChunks(lastStatus),
          totalChunks: _countTotalChunks(lastStatus),
        );
      }

      // 1. Proactively refresh ~1-hour Colab proxy token
      await rtProxy.ensureFreshConnection(force: false);

      // 2. Refresh short-lived Drive access token every ~40 min
      if (record.storageMode == 'drive' &&
          DateTime.now().difference(lastDrivePush) >= driveTokenRefreshInterval) {
        try {
          lastDrivePush = await _pushDriveAccessToken(rtProxy, api);
        } catch (exc) {
          onLog?.call('\n[Warning] Failed refreshing remote Drive token: ${maskSecrets(exc.toString())}\n');
        }
      }

      // 3. Tail new bytes of remote job log
      try {
        final (newBytes, nextOffset) = await rtProxy.readRemoteBytes(
          record.remoteLogRelPath,
          startByte: logOffset,
        );
        logOffset = nextOffset;
        if (newBytes.isNotEmpty) {
          onLog?.call(maskSecrets(utf8.decode(newBytes, allowMalformed: true)));
        }
      } on ColabApiException {
        // Ignore transient tail error while log is being created
      }

      // 4. Read structured job status JSON
      try {
        final (stBytes, _) = await rtProxy.readRemoteBytes(
          record.remoteStatusRelPath,
          startByte: 0,
        );
        if (stBytes.isNotEmpty) {
          final parsed = jsonDecode(utf8.decode(stBytes, allowMalformed: true));
          if (parsed is Map<String, dynamic>) {
            lastStatus = parsed;
            onProgress?.call(
              _countCompletedChunks(lastStatus),
              _countTotalChunks(lastStatus),
              lastStatus,
            );
          }
        }
      } catch (_) {}

      await syncLocalChunks(lastStatus);

      final state = (lastStatus['state'] ?? '').toString();
      if (state == 'succeeded' || state == 'failed') {
        try {
          final (tail, nextOff) = await rtProxy.readRemoteBytes(
            record.remoteLogRelPath,
            startByte: logOffset,
          );
          logOffset = nextOff;
          if (tail.isNotEmpty) {
            onLog?.call(maskSecrets(utf8.decode(tail, allowMalformed: true)));
          }
        } catch (_) {}
        break;
      }

      // 5. Detect kernel disappearance or OOM/SIGKILL idle transition
      final kinfo = await rtProxy.getKernel(record.kernelId);
      if (kinfo == null) {
        throw ColabApiException(
          'Remote kernel ${record.kernelId} disappeared before job finished (runtime may have been reclaimed).',
        );
      }
      if (kinfo['execution_state'] == 'idle' && state == 'running') {
        await Future<void>.delayed(const Duration(seconds: 1));
        final (stBytes, _) = await rtProxy.readRemoteBytes(
          record.remoteStatusRelPath,
          startByte: 0,
        );
        if (stBytes.isNotEmpty) {
          final parsed = jsonDecode(utf8.decode(stBytes, allowMalformed: true));
          if (parsed is Map<String, dynamic>) {
            lastStatus = parsed;
            final st = (lastStatus['state'] ?? '').toString();
            if (st == 'succeeded' || st == 'failed') break;
          }
        }
        throw ColabApiException(
          'Remote kernel returned to idle while job status was still "running". '
          'Inspect the log above for OOM / SIGKILL.',
        );
      }

      await Future<void>.delayed(pollInterval);
    }

    final finalState = (lastStatus['state'] ?? 'failed').toString();
    var outputsVerified = false;

    if (finalState == 'succeeded') {
      await syncLocalChunks(lastStatus);
      final rawOutputs = (lastStatus['outputs'] as List?) ?? const <dynamic>[];
      var localOk = true;
      if (record.storageMode == 'local' || dlRoot != null) {
        final targetDir = dlRoot ?? Directory.current;
        if (!targetDir.existsSync()) await targetDir.create(recursive: true);
        for (final rawOut in rawOutputs) {
          if (rawOut is! Map) continue;
          final out = rawOut.cast<String, dynamic>();
          final rem = (out['remote_path'] ?? '').toString();
          final relSub = (out['rel_path'] ?? out['filename'] ?? p.basename(rem)).toString();
          final expSz = out['size_bytes'] is num ? (out['size_bytes'] as num).toInt() : null;
          final dst = File(p.join(targetDir.path, relSub));
          onLog?.call('[Download] Pulling verified output "$relSub" -> ${dst.path} ...\n');
          await rtProxy.downloadFile(rem, dst, expectedSize: expSz);
          downloadedOutputs.add(dst.path);
        }
        localOk = downloadedOutputs.length >= rawOutputs.length &&
            downloadedOutputs.every((fp) {
              final f = File(fp);
              return f.existsSync() && f.lengthSync() > 0;
            });
      }

      var driveOk = true;
      if (record.storageMode == 'drive') {
        final rawDriveOk =
            (lastStatus['drive_verified_outputs'] as List?) ?? const <dynamic>[];
        driveOk = rawDriveOk.length >= rawOutputs.length &&
            rawDriveOk.every((o) => o is Map && o['drive_verified'] == true);
      }
      outputsVerified = rawOutputs.isEmpty ? true : (localOk && driveOk);
    }

    // Wipe remote short-lived Drive token file
    if (record.storageMode == 'drive') {
      try {
        await rtProxy.deleteRemoteFile(remoteDriveTokenRel);
      } catch (_) {}
    }

    // STRICT safe AUTO_DISCONNECT: delete runtime ONLY after verifying final output persistence
    var disconnected = false;
    if (record.autoDisconnect && finalState == 'succeeded' && outputsVerified) {
      onLog?.call('\n[AUTO_DISCONNECT] Output verified. Deleting runtime ${record.runtimeName}...\n');
      await api.deleteRuntime(record.runtimeName);
      disconnected = true;
      onLog?.call('[OK] Runtime ${record.runtimeName} deleted (compute-unit billing stopped).\n');
    } else if (record.autoDisconnect && finalState == 'succeeded' && !outputsVerified) {
      onLog?.call(
        '\n[AUTO_DISCONNECT ABORTED] Could not verify final output persistence! '
        'Keeping runtime ${record.runtimeName} alive so you can recover files.\n',
      );
    } else if (!record.autoDisconnect) {
      onLog?.call(
        '\n[Note] Keep-Runtime active — runtime ${record.runtimeName} is still running.\n',
      );
    }

    return JobMonitorResult(
      jobId: record.jobId,
      state: finalState,
      status: lastStatus,
      downloadedOutputs: downloadedOutputs,
      outputsVerified: outputsVerified,
      disconnected: disconnected,
      completedChunks: _countCompletedChunks(lastStatus),
      totalChunks: _countTotalChunks(lastStatus),
    );
  }

  int _countCompletedChunks(Map<String, dynamic> status) {
    final c = status['completed_chunks'];
    return c is List ? c.length : 0;
  }

  int _countTotalChunks(Map<String, dynamic> status) {
    final c = status['completed_chunks'];
    if (c is List && c.isNotEmpty && c.last is Map) {
      final last = c.last as Map;
      if (last['total_chunks'] is num) return (last['total_chunks'] as num).toInt();
    }
    return 0;
  }
}

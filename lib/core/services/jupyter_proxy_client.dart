import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:uuid/uuid.dart';
import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../constants/pipeline_constants.dart';
import '../domain/resolution_math.dart';
import '../models/colab_models.dart';
import 'colab_api_client.dart';
import 'http_transport.dart';

typedef WebSocketFactory = WebSocketChannel Function(
  Uri uri,
  Map<String, String> headers,
);

/// Direct Jupyter runtime proxy over HTTPS + RFC 6455 TLS WebSocket with
/// automatic ~1-hour `X-Colab-Runtime-Proxy-Token` refresh, 24 MiB chunked
/// uploads, and 32 MiB Range-resumable downloads.
class JupyterProxyClient {
  JupyterProxyClient({
    required this.api,
    required this.runtime,
    HttpTransport? transport,
    WebSocketFactory? webSocketFactory,
    Uuid? uuid,
  })  : _transport = transport ?? api.transport,
        _wsFactory = webSocketFactory ?? _defaultWsFactory,
        _uuid = uuid ?? const Uuid();

  final ColabApiClient api;
  ColabRuntime runtime;
  final HttpTransport _transport;
  final WebSocketFactory _wsFactory;
  final Uuid _uuid;

  static WebSocketChannel _defaultWsFactory(
    Uri uri,
    Map<String, String> headers,
  ) {
    return IOWebSocketChannel.connect(uri, headers: headers);
  }

  static String normalizeRemoteRelPath(String remotePath) {
    return remotePath
        .replaceAll('\\', '/')
        .replaceFirst(RegExp(r'^/+'), '');
  }

  static String encodePathSegments(String relPath) {
    return relPath
        .split('/')
        .where((s) => s.isNotEmpty)
        .map(Uri.encodeComponent)
        .join('/');
  }

  /// Proactively refresh `connectionInfo.token` when <= 10 min left (or forced).
  Future<ConnectionInfo> ensureFreshConnection({bool force = false}) async {
    if (force || runtime.connectionInfo.needsRefresh(marginSec: 600.0)) {
      runtime = await api.getRuntime(runtime.name);
    }
    return runtime.connectionInfo;
  }

  Future<HttpResponseData> _proxyRequest(
    String method,
    String endpointPath, {
    Map<String, String>? headers,
    Uint8List? body,
    Duration timeout = const Duration(seconds: 120),
    bool retryAuth = true,
  }) async {
    final conn = await ensureFreshConnection(force: false);
    final url = Uri.parse('${conn.url}$endpointPath');
    final reqHeaders = <String, String>{
      'X-Colab-Runtime-Proxy-Token': conn.token,
      'X-Colab-Client-Agent': 'mv-restore-deck/$appVersion',
      ...?headers,
    };
    var resp = await _transport(method, url, reqHeaders, body, timeout);

    if (retryAuth &&
        (resp.statusCode == 401 ||
            resp.statusCode == 403 ||
            resp.statusCode == 404)) {
      final refreshed = await ensureFreshConnection(force: true);
      final retryHeaders = <String, String>{
        'X-Colab-Runtime-Proxy-Token': refreshed.token,
        'X-Colab-Client-Agent': 'mv-restore-deck/$appVersion',
        ...?headers,
      };
      resp = await _transport(
        method,
        Uri.parse('${refreshed.url}$endpointPath'),
        retryHeaders,
        body,
        timeout,
      );
    }
    return resp;
  }

  /// Ensure remote directory exists one segment at a time (skipping `content`).
  Future<void> ensureRemoteDir(String remoteRelDir) async {
    final norm = normalizeRemoteRelPath(remoteRelDir).replaceAll(RegExp(r'/+$'), '');
    if (norm.isEmpty) return;
    final parts = norm.split('/').where((s) => s.isNotEmpty).toList();
    var current = '';
    for (final part in parts) {
      current = current.isEmpty ? part : '$current/$part';
      if (current == 'content') continue;
      final encoded = encodePathSegments(current);
      final resp = await _proxyRequest(
        'PUT',
        '/api/contents/$encoded',
        headers: const <String, String>{'Content-Type': 'application/json'},
        body: Uint8List.fromList(utf8.encode(jsonEncode(<String, String>{'type': 'directory'}))),
        timeout: const Duration(seconds: 60),
      );
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        if (resp.statusCode != 409) {
          throw ColabApiException(
            'Failed creating remote directory "$current" (HTTP ${resp.statusCode}): '
            '${maskSecrets(resp.text.substring(0, min(resp.text.length, 300)))}',
            httpStatus: resp.statusCode,
          );
        }
      }
    }
  }

  Future<Map<String, dynamic>?> statRemoteFile(String remoteRelPath) async {
    final norm = normalizeRemoteRelPath(remoteRelPath);
    final encoded = encodePathSegments(norm);
    final resp = await _proxyRequest(
      'GET',
      '/api/contents/$encoded?content=0',
      timeout: const Duration(seconds: 30),
      retryAuth: false,
    );
    if (resp.statusCode == 404) return null;
    if (resp.statusCode >= 200 && resp.statusCode < 300) {
      final parsed = resp.json();
      return parsed is Map<String, dynamic> ? parsed : null;
    }
    throw ColabApiException(
      'Failed stat on remote file "$norm" (HTTP ${resp.statusCode})',
      httpStatus: resp.statusCode,
    );
  }

  Future<void> deleteRemoteFile(String remoteRelPath) async {
    final norm = normalizeRemoteRelPath(remoteRelPath);
    final encoded = encodePathSegments(norm);
    await _proxyRequest(
      'DELETE',
      '/api/contents/$encoded',
      timeout: const Duration(seconds: 30),
      retryAuth: false,
    );
  }

  Future<void> uploadText(String text, String remoteRelPath) async {
    final norm = normalizeRemoteRelPath(remoteRelPath);
    final parent = norm.contains('/') ? norm.substring(0, norm.lastIndexOf('/')) : '';
    if (parent.isNotEmpty) {
      await ensureRemoteDir(parent);
    }
    final encoded = encodePathSegments(norm);
    final payload = jsonEncode(<String, dynamic>{
      'type': 'file',
      'format': 'text',
      'content': text,
    });
    final resp = await _proxyRequest(
      'PUT',
      '/api/contents/$encoded',
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: Uint8List.fromList(utf8.encode(payload)),
      timeout: const Duration(seconds: 120),
    );
    if (resp.statusCode < 200 || resp.statusCode >= 300) {
      throw ColabApiException(
        'Failed uploading text "$norm" (HTTP ${resp.statusCode}): '
        '${maskSecrets(resp.text.substring(0, min(resp.text.length, 300)))}',
        httpStatus: resp.statusCode,
      );
    }
  }

  /// Upload arbitrary bytes using single PUT (<= 24 MiB) or multi-chunk Jupyter
  /// Contents API (`chunk: 1, 2, ..., -1` on final chunk).
  Future<void> uploadBytes(
    Uint8List data,
    String remoteRelPath, {
    int chunkBytes = defaultJupyterChunkBytes,
    void Function(int sentBytes, int totalBytes)? onProgress,
  }) async {
    final norm = normalizeRemoteRelPath(remoteRelPath);
    final parent = norm.contains('/') ? norm.substring(0, norm.lastIndexOf('/')) : '';
    if (parent.isNotEmpty) {
      await ensureRemoteDir(parent);
    }
    final encoded = encodePathSegments(norm);

    if (data.length <= chunkBytes) {
      final payload = jsonEncode(<String, dynamic>{
        'type': 'file',
        'format': 'base64',
        'content': base64.encode(data),
      });
      final resp = await _proxyRequest(
        'PUT',
        '/api/contents/$encoded',
        headers: const <String, String>{'Content-Type': 'application/json'},
        body: Uint8List.fromList(utf8.encode(payload)),
        timeout: const Duration(seconds: 300),
      );
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        throw ColabApiException(
          'Failed uploading "$norm" (HTTP ${resp.statusCode}): '
          '${maskSecrets(resp.text.substring(0, min(resp.text.length, 300)))}',
          httpStatus: resp.statusCode,
        );
      }
      onProgress?.call(data.length, data.length);
      return;
    }

    var offset = 0;
    var chunkIndex = 1;
    while (offset < data.length) {
      final end = min(data.length, offset + chunkBytes);
      final isLast = end >= data.length;
      final slice = data.sublist(offset, end);
      final payload = jsonEncode(<String, dynamic>{
        'type': 'file',
        'format': 'base64',
        'content': base64.encode(slice),
        'chunk': isLast ? -1 : chunkIndex,
      });
      final resp = await _proxyRequest(
        'PUT',
        '/api/contents/$encoded',
        headers: const <String, String>{'Content-Type': 'application/json'},
        body: Uint8List.fromList(utf8.encode(payload)),
        timeout: const Duration(seconds: 300),
      );
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        throw ColabApiException(
          'Failed uploading chunk $chunkIndex of "$norm" (HTTP ${resp.statusCode}): '
          '${maskSecrets(resp.text.substring(0, min(resp.text.length, 300)))}',
          httpStatus: resp.statusCode,
        );
      }
      offset = end;
      chunkIndex++;
      onProgress?.call(offset, data.length);
    }
  }

  /// Stream a local file from disk in 24 MiB pieces without loading huge videos into RAM.
  Future<void> uploadFile(
    File localFile,
    String remoteRelPath, {
    int chunkBytes = defaultJupyterChunkBytes,
    void Function(int sentBytes, int totalBytes)? onProgress,
  }) async {
    final total = await localFile.length();
    if (total <= chunkBytes) {
      final bytes = await localFile.readAsBytes();
      await uploadBytes(
        bytes,
        remoteRelPath,
        chunkBytes: chunkBytes,
        onProgress: onProgress,
      );
      return;
    }

    final norm = normalizeRemoteRelPath(remoteRelPath);
    final parent = norm.contains('/') ? norm.substring(0, norm.lastIndexOf('/')) : '';
    if (parent.isNotEmpty) {
      await ensureRemoteDir(parent);
    }
    final encoded = encodePathSegments(norm);

    final raf = await localFile.open(mode: FileMode.read);
    try {
      var offset = 0;
      var chunkIndex = 1;
      while (offset < total) {
        final toRead = min(chunkBytes, total - offset);
        final slice = await raf.read(toRead);
        final isLast = (offset + slice.length) >= total;
        final payload = jsonEncode(<String, dynamic>{
          'type': 'file',
          'format': 'base64',
          'content': base64.encode(slice),
          'chunk': isLast ? -1 : chunkIndex,
        });
        final resp = await _proxyRequest(
          'PUT',
          '/api/contents/$encoded',
          headers: const <String, String>{'Content-Type': 'application/json'},
          body: Uint8List.fromList(utf8.encode(payload)),
          timeout: const Duration(seconds: 300),
        );
        if (resp.statusCode < 200 || resp.statusCode >= 300) {
          throw ColabApiException(
            'Failed uploading file chunk $chunkIndex of "$norm" (HTTP ${resp.statusCode}): '
            '${maskSecrets(resp.text.substring(0, min(resp.text.length, 300)))}',
            httpStatus: resp.statusCode,
          );
        }
        offset += slice.length;
        chunkIndex++;
        onProgress?.call(offset, total);
      }
    } finally {
      await raf.close();
    }
  }

  /// Tail remote bytes via HTTP Range (`bytes=<startByte>-`).
  /// Returns `(newBytes, nextByteOffset)`.
  Future<(Uint8List, int)> readRemoteBytes(
    String remoteRelPath, {
    int startByte = 0,
  }) async {
    final norm = normalizeRemoteRelPath(remoteRelPath);
    final encoded = encodePathSegments(norm);
    final headers = startByte > 0
        ? <String, String>{'Range': 'bytes=$startByte-'}
        : const <String, String>{};
    final resp = await _proxyRequest(
      'GET',
      '/files/$encoded',
      headers: headers,
      timeout: const Duration(seconds: 60),
    );
    if (resp.statusCode == 404 || resp.statusCode == 416) {
      return (Uint8List(0), startByte);
    }
    if (resp.statusCode == 206) {
      return (resp.bodyBytes, startByte + resp.bodyBytes.length);
    }
    if (resp.statusCode == 200) {
      if (startByte > 0 && resp.bodyBytes.length >= startByte) {
        final slice = resp.bodyBytes.sublist(startByte);
        return (slice, resp.bodyBytes.length);
      }
      return (resp.bodyBytes, resp.bodyBytes.length);
    }
    throw ColabApiException(
      'Failed reading remote "$norm" (HTTP ${resp.statusCode})',
      httpStatus: resp.statusCode,
    );
  }

  /// HTTP Range-resumable download in 32 MiB pieces to `.part`, atomic rename,
  /// and exact byte-size verification.
  Future<File> downloadFile(
    String remoteRelPath,
    File destination, {
    int? expectedSize,
    bool resume = true,
    int chunkBytes = defaultJupyterDownloadChunkBytes,
    void Function(int downloadedBytes, int? totalBytes)? onProgress,
  }) async {
    final norm = normalizeRemoteRelPath(remoteRelPath);
    final encoded = encodePathSegments(norm);
    if (!destination.parent.existsSync()) {
      await destination.parent.create(recursive: true);
    }

    var targetSize = expectedSize;
    if (targetSize == null || targetSize <= 0) {
      final stat = await statRemoteFile(norm);
      if (stat != null && stat['size'] is num) {
        targetSize = (stat['size'] as num).toInt();
      }
    }

    if (resume &&
        destination.existsSync() &&
        targetSize != null &&
        targetSize > 0 &&
        destination.lengthSync() == targetSize) {
      onProgress?.call(targetSize, targetSize);
      return destination;
    }

    final partFile = File('${destination.path}.part');
    var offset = 0;
    if (resume && partFile.existsSync()) {
      offset = partFile.lengthSync();
      if (targetSize != null && offset > targetSize) {
        await partFile.delete();
        offset = 0;
      }
    } else if (partFile.existsSync()) {
      await partFile.delete();
    }

    final raf = await partFile.open(mode: FileMode.writeOnlyAppend);
    try {
      while (true) {
        if (targetSize != null && targetSize > 0 && offset >= targetSize) {
          break;
        }
        final end = offset + chunkBytes - 1;
        final resp = await _proxyRequest(
          'GET',
          '/files/$encoded',
          headers: <String, String>{'Range': 'bytes=$offset-$end'},
          timeout: const Duration(seconds: 300),
        );
        if (resp.statusCode == 416) {
          break;
        }
        if (resp.statusCode == 206) {
          final cr = resp.header('content-range') ?? '';
          final slash = cr.lastIndexOf('/');
          if (slash != -1) {
            final parsedTotal = int.tryParse(cr.substring(slash + 1).trim());
            if (parsedTotal != null && parsedTotal > 0) {
              targetSize = parsedTotal;
            }
          }
          if (resp.bodyBytes.isEmpty) break;
          await raf.writeFrom(resp.bodyBytes);
          offset += resp.bodyBytes.length;
          onProgress?.call(offset, targetSize);
          if (targetSize != null && offset >= targetSize) break;
          if (resp.bodyBytes.length < chunkBytes) break;
        } else if (resp.statusCode == 200) {
          // Server ignored Range header and sent full file
          await raf.setPosition(0);
          await raf.truncate(0);
          await raf.writeFrom(resp.bodyBytes);
          offset = resp.bodyBytes.length;
          targetSize ??= offset;
          onProgress?.call(offset, targetSize);
          break;
        } else {
          throw ColabApiException(
            'Failed downloading "$norm" at offset $offset (HTTP ${resp.statusCode})',
            httpStatus: resp.statusCode,
          );
        }
      }
    } finally {
      await raf.close();
    }

    if (targetSize != null && targetSize > 0) {
      final actual = partFile.lengthSync();
      if (actual != targetSize) {
        throw ColabApiException(
          'Downloaded size mismatch for "$norm": expected $targetSize bytes, got $actual bytes.',
        );
      }
    }

    if (destination.existsSync()) {
      await destination.delete();
    }
    await partFile.rename(destination.path);
    return destination;
  }

  // --- Jupyter Kernel REST + RFC 6455 WebSocket ---

  Future<String> createKernel({String name = 'python3'}) async {
    final resp = await _proxyRequest(
      'POST',
      '/api/kernels',
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: Uint8List.fromList(utf8.encode(jsonEncode(<String, String>{'name': name}))),
      timeout: const Duration(seconds: 60),
    );
    if (resp.statusCode < 200 || resp.statusCode >= 300) {
      throw ColabApiException(
        'Failed creating Jupyter kernel (HTTP ${resp.statusCode}): '
        '${maskSecrets(resp.text.substring(0, min(resp.text.length, 300)))}',
        httpStatus: resp.statusCode,
      );
    }
    final data = resp.json() as Map<String, dynamic>;
    final kid = (data['id'] ?? '').toString();
    if (kid.isEmpty) {
      throw ColabApiException('Jupyter kernel creation returned empty kernel id.');
    }
    return kid;
  }

  Future<Map<String, dynamic>?> getKernel(String kernelId) async {
    final resp = await _proxyRequest(
      'GET',
      '/api/kernels/${Uri.encodeComponent(kernelId)}',
      timeout: const Duration(seconds: 30),
    );
    if (resp.statusCode == 404) return null;
    if (resp.statusCode >= 200 && resp.statusCode < 300) {
      final parsed = resp.json();
      return parsed is Map<String, dynamic> ? parsed : null;
    }
    throw ColabApiException(
      'Failed querying kernel $kernelId (HTTP ${resp.statusCode})',
      httpStatus: resp.statusCode,
    );
  }

  Future<void> interruptKernel(String kernelId) async {
    await _proxyRequest(
      'POST',
      '/api/kernels/${Uri.encodeComponent(kernelId)}/interrupt',
      timeout: const Duration(seconds: 30),
    );
  }

  Future<void> deleteKernel(String kernelId) async {
    await _proxyRequest(
      'DELETE',
      '/api/kernels/${Uri.encodeComponent(kernelId)}',
      timeout: const Duration(seconds: 30),
    );
  }

  /// Dispatch a Jupyter protocol 5.3 `execute_request` over RFC 6455 TLS WebSocket,
  /// wait briefly for `status: busy|idle` confirmation, and close the WebSocket cleanly
  /// so ~1-hour proxy token rotation never aborts the busy cell.
  Future<String> launchDetachedCell(
    String kernelId,
    String code, {
    Duration confirmTimeout = const Duration(seconds: 15),
  }) async {
    final conn = await ensureFreshConnection(force: false);
    final sessionId = _uuid.v4().replaceAll('-', '');
    final msgId = _uuid.v4().replaceAll('-', '');

    final httpUri = Uri.parse(conn.url);
    final wsScheme = httpUri.scheme == 'http' ? 'ws' : 'wss';
    final wsUri = httpUri.replace(
      scheme: wsScheme,
      path: '${httpUri.path.replaceAll(RegExp(r'/+$'), '')}/api/kernels/${Uri.encodeComponent(kernelId)}/channels',
      queryParameters: <String, String>{'session_id': sessionId},
    );

    final channel = _wsFactory(wsUri, <String, String>{
      'X-Colab-Runtime-Proxy-Token': conn.token,
      'X-Colab-Client-Agent': 'mv-restore-deck/$appVersion',
    });

    final request = <String, dynamic>{
      'header': <String, dynamic>{
        'msg_id': msgId,
        'username': 'mv_restore_deck',
        'session': sessionId,
        'date': DateTime.now().toUtc().toIso8601String(),
        'msg_type': 'execute_request',
        'version': '5.3',
      },
      'parent_header': <String, dynamic>{},
      'metadata': <String, dynamic>{},
      'content': <String, dynamic>{
        'code': code,
        'silent': false,
        'store_history': false,
        'user_expressions': <String, dynamic>{},
        'allow_stdin': false,
        'stop_on_error': true,
      },
      'buffers': const <dynamic>[],
      'channel': 'shell',
    };

    try {
      await channel.ready.timeout(confirmTimeout);
      channel.sink.add(jsonEncode(request));

      final confirmed = Completer<void>();
      final sub = channel.stream.listen(
        (dynamic event) {
          if (confirmed.isCompleted) return;
          if (event is String) {
            try {
              final decoded = jsonDecode(event);
              if (decoded is Map) {
                final parent = decoded['parent_header'];
                final msgType = decoded['msg_type']?.toString() ?? '';
                if (parent is Map && parent['msg_id'] == msgId) {
                  if (msgType == 'status' ||
                      msgType == 'execute_reply' ||
                      msgType == 'stream' ||
                      msgType == 'error') {
                    confirmed.complete();
                  }
                }
              }
            } catch (_) {}
          }
        },
        onError: (Object err) {
          if (!confirmed.isCompleted) confirmed.completeError(err);
        },
        onDone: () {
          if (!confirmed.isCompleted) confirmed.complete();
        },
      );

      try {
        await confirmed.future.timeout(confirmTimeout);
      } on TimeoutException {
        // Cell may already be running even if status message was delayed; monitor loop verifies
      } finally {
        await sub.cancel();
      }
      return msgId;
    } finally {
      await channel.sink.close();
    }
  }
}

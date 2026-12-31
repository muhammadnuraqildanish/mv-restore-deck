import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:path/path.dart' as p;

import '../constants/pipeline_constants.dart';
import '../domain/resolution_math.dart';
import '../models/colab_models.dart';
import 'http_transport.dart';

typedef AccessTokenProvider = Future<String> Function();

/// Pure-Dart Google Drive REST API v3 client matching `DriveRestClient` in `pipeline/colab_api.py`.
class DriveRestClient {
  DriveRestClient({
    required this.tokenProvider,
    required this.transport,
    this.quotaProject = '',
  });

  final AccessTokenProvider tokenProvider;
  final HttpTransport transport;
  final String quotaProject;

  static const String folderMime = 'application/vnd.google-apps.folder';

  /// Normalize Drive path prefixes (`MyDrive/upscale`, `/content/drive/MyDrive/upscale`, etc.).
  static List<String> normalizeDriveFolderPath(String path) {
    var clean = path.trim().replaceAll('\\', '/').replaceAll(RegExp(r'^/+|/+$'), '');
    const prefixes = <String>[
      'content/drive/MyDrive/',
      'content/drive/My Drive/',
      'drive/MyDrive/',
      'drive/My Drive/',
      'MyDrive/',
      'My Drive/',
    ];
    for (final pref in prefixes) {
      if (clean.toLowerCase().startsWith(pref.toLowerCase())) {
        clean = clean.substring(pref.length);
        break;
      }
    }
    if (clean.toLowerCase() == 'mydrive' ||
        clean.toLowerCase() == 'my drive' ||
        clean.isEmpty) {
      return const <String>[];
    }
    return clean.split('/').where((s) => s.isNotEmpty).toList();
  }

  Future<Map<String, String>> _headers({Map<String, String>? extra}) async {
    final tok = await tokenProvider();
    final h = <String, String>{
      'Authorization': 'Bearer $tok',
      'Accept': 'application/json',
      ...?extra,
    };
    if (quotaProject.isNotEmpty) {
      h['x-goog-user-project'] = quotaProject;
    }
    return h;
  }

  Future<Map<String, dynamic>?> findChild(
    String parentId,
    String name, {
    String? mimeType,
  }) async {
    final escaped = name.replaceAll('\\', '\\\\').replaceAll("'", "\\'");
    var q = "name = '$escaped' and '$parentId' in parents and trashed = false";
    if (mimeType != null && mimeType.isNotEmpty) {
      q += " and mimeType = '$mimeType'";
    }
    final uri = Uri.parse('$driveApiBase/files').replace(
      queryParameters: <String, String>{
        'q': q,
        'fields': 'files(id,name,mimeType,size,modifiedTime)',
        'pageSize': '10',
      },
    );
    final resp = await transport(
      'GET',
      uri,
      await _headers(),
      null,
      const Duration(seconds: 60),
    );
    if (resp.statusCode < 200 || resp.statusCode >= 300) {
      throw ColabApiException(
        'Google Drive findChild failed (HTTP ${resp.statusCode}): '
        '${maskSecrets(resp.text.substring(0, min(resp.text.length, 300)))}',
        httpStatus: resp.statusCode,
      );
    }
    final files = (resp.json() as Map<String, dynamic>)['files'];
    if (files is List && files.isNotEmpty && files.first is Map) {
      return (files.first as Map).cast<String, dynamic>();
    }
    return null;
  }

  /// Resolve or create a nested folder path under Google Drive `root`.
  Future<String> ensureFolderPath(String folderPath, {bool create = true}) async {
    final segments = normalizeDriveFolderPath(folderPath);
    var parentId = 'root';
    for (final seg in segments) {
      final existing = await findChild(parentId, seg, mimeType: folderMime);
      if (existing != null) {
        parentId = existing['id'].toString();
        continue;
      }
      if (!create) {
        throw ColabApiException('Google Drive folder not found: $folderPath');
      }
      final body = jsonEncode(<String, dynamic>{
        'name': seg,
        'mimeType': folderMime,
        'parents': <String>[parentId],
      });
      final resp = await transport(
        'POST',
        Uri.parse('$driveApiBase/files?fields=id,name'),
        await _headers(extra: const <String, String>{'Content-Type': 'application/json'}),
        Uint8List.fromList(utf8.encode(body)),
        const Duration(seconds: 60),
      );
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        throw ColabApiException(
          'Failed creating Drive folder "$seg" (HTTP ${resp.statusCode})',
          httpStatus: resp.statusCode,
        );
      }
      parentId = (resp.json() as Map<String, dynamic>)['id'].toString();
    }
    return parentId;
  }

  Future<List<Map<String, dynamic>>> listFolder(String folderId) async {
    final results = <Map<String, dynamic>>[];
    String? pageToken;
    do {
      final params = <String, String>{
        'q': "'$folderId' in parents and trashed = false",
        'fields': 'nextPageToken,files(id,name,mimeType,size,modifiedTime)',
        'pageSize': '200',
        'orderBy': 'name_natural',
      };
      if (pageToken != null && pageToken.isNotEmpty) {
        params['pageToken'] = pageToken;
      }
      final uri = Uri.parse('$driveApiBase/files').replace(queryParameters: params);
      final resp = await transport(
        'GET',
        uri,
        await _headers(),
        null,
        const Duration(seconds: 60),
      );
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        throw ColabApiException(
          'Google Drive listFolder failed (HTTP ${resp.statusCode}): '
          '${maskSecrets(resp.text.substring(0, min(resp.text.length, 300)))}',
          httpStatus: resp.statusCode,
        );
      }
      final decoded = resp.json() as Map<String, dynamic>;
      final files = decoded['files'];
      if (files is List) {
        for (final f in files) {
          if (f is Map) results.add(f.cast<String, dynamic>());
        }
      }
      pageToken = decoded['nextPageToken']?.toString();
    } while (pageToken != null && pageToken.isNotEmpty);

    results.sort(
      (a, b) => (a['name'] ?? '')
          .toString()
          .toLowerCase()
          .compareTo((b['name'] ?? '').toString().toLowerCase()),
    );
    return results;
  }

  /// List media files (videos or audio) in a Drive folder path.
  Future<List<DriveFileEntry>> listMediaFiles(
    String workDir, {
    bool audioOnly = false,
  }) async {
    final folderId = await ensureFolderPath(workDir, create: false);
    final raw = await listFolder(folderId);
    final exts = audioOnly ? audioExtensions : videoExtensions;
    final out = <DriveFileEntry>[];
    var idx = 1;
    for (final item in raw) {
      final name = (item['name'] ?? '').toString();
      final mime = (item['mimeType'] ?? '').toString();
      if (mime == folderMime || name.startsWith('.') || name.endsWith('.part')) {
        continue;
      }
      final ext = p.extension(name).toLowerCase();
      if (!exts.contains(ext)) continue;
      final size = int.tryParse((item['size'] ?? '0').toString()) ?? 0;
      if (size <= 0) continue;
      out.add(
        DriveFileEntry(
          index: idx++,
          id: (item['id'] ?? '').toString(),
          name: name,
          sizeBytes: size,
          mimeType: mime,
          modifiedTime: (item['modifiedTime'] ?? '').toString(),
        ),
      );
    }
    return out;
  }

  /// List DVD sources inside [workDir]: `VIDEO_TS` / DVD folders (prioritized at
  /// top, excluding `chunks`) plus `.iso`, `.img`, `.vob`, `.mkv`, `.mpg` files.
  Future<List<DriveFileEntry>> listDvdSources(String workDir) async {
    final folderId = await ensureFolderPath(workDir, create: false);
    final raw = await listFolder(folderId);
    final folders = <DriveFileEntry>[];
    final files = <DriveFileEntry>[];

    for (final item in raw) {
      final name = (item['name'] ?? '').toString();
      final mime = (item['mimeType'] ?? '').toString();
      if (name.startsWith('.') || name.endsWith('.part')) continue;

      if (mime == folderMime) {
        if (name.toLowerCase() == 'chunks') continue;
        folders.add(
          DriveFileEntry(
            index: 0,
            id: (item['id'] ?? '').toString(),
            name: name,
            sizeBytes: 0,
            mimeType: mime,
            modifiedTime: (item['modifiedTime'] ?? '').toString(),
          ),
        );
        continue;
      }

      final ext = p.extension(name).toLowerCase();
      if (!dvdExtensions.contains(ext)) continue;
      final size = int.tryParse((item['size'] ?? '0').toString()) ?? 0;
      if (size <= 0) continue;
      files.add(
        DriveFileEntry(
          index: 0,
          id: (item['id'] ?? '').toString(),
          name: name,
          sizeBytes: size,
          mimeType: mime,
          modifiedTime: (item['modifiedTime'] ?? '').toString(),
        ),
      );
    }

    // Put VIDEO_TS folder first, then other folders, then ISO/VOB/MKV files
    folders.sort((a, b) {
      final aVts = a.name.toUpperCase() == 'VIDEO_TS' ? 0 : 1;
      final bVts = b.name.toUpperCase() == 'VIDEO_TS' ? 0 : 1;
      if (aVts != bVts) return aVts.compareTo(bVts);
      return a.name.toLowerCase().compareTo(b.name.toLowerCase());
    });

    final combined = <DriveFileEntry>[...folders, ...files];
    return <DriveFileEntry>[
      for (var i = 0; i < combined.length; i++)
        DriveFileEntry(
          index: i + 1,
          id: combined[i].id,
          name: combined[i].name,
          sizeBytes: combined[i].sizeBytes,
          mimeType: combined[i].mimeType,
          modifiedTime: combined[i].modifiedTime,
        ),
    ];
  }

  /// Resumable-upload every non-hidden file inside a local directory (such as a
  /// `VIDEO_TS` folder) into `<workDir>/<folderName>/` on Google Drive.
  Future<String> uploadDirectoryResumable(
    Directory localDir,
    String workDir, {
    String? remoteFolderName,
    void Function(int fileIdx, int totalFiles, String fileName, int sent, int total)?
        onProgress,
  }) async {
    final files = localDir
        .listSync(followLinks: false)
        .whereType<File>()
        .where((f) => !p.basename(f.path).startsWith('.'))
        .toList()
      ..sort(
        (a, b) => p.basename(a.path).toLowerCase().compareTo(
              p.basename(b.path).toLowerCase(),
            ),
      );
    if (files.isEmpty) {
      throw ColabApiException('Selected folder contains no files to upload: ${localDir.path}');
    }

    final targetName = (remoteFolderName != null && remoteFolderName.trim().isNotEmpty)
        ? remoteFolderName.trim()
        : p.basename(localDir.path);
    final cleanWork = workDir.trim().replaceAll(RegExp(r'/+$'), '');
    final remoteFolderPath = cleanWork.isEmpty ? targetName : '$cleanWork/$targetName';
    final folderId = await ensureFolderPath(remoteFolderPath, create: true);

    for (var i = 0; i < files.length; i++) {
      final f = files[i];
      final fname = p.basename(f.path);
      await uploadFileResumable(
        f,
        folderId,
        fname,
        onProgress: (sent, total) =>
            onProgress?.call(i + 1, files.length, fname, sent, total),
      );
    }
    return targetName;
  }

  /// Range-resumable Drive file download (16 MiB pieces) with `.part` + atomic rename.
  Future<File> downloadFile(
    String fileId,
    File destination, {
    int? expectedSize,
    int chunkBytes = defaultDriveChunkBytes,
    void Function(int downloaded, int? total)? onProgress,
  }) async {
    if (!destination.parent.existsSync()) {
      await destination.parent.create(recursive: true);
    }
    final partFile = File('${destination.path}.part');
    if (partFile.existsSync()) await partFile.delete();
    var targetSize = expectedSize;
    var offset = 0;

    final raf = await partFile.open(mode: FileMode.writeOnly);
    try {
      while (true) {
        if (targetSize != null && targetSize > 0 && offset >= targetSize) break;
        final end = offset + chunkBytes - 1;
        final resp = await transport(
          'GET',
          Uri.parse('$driveApiBase/files/${Uri.encodeComponent(fileId)}?alt=media'),
          await _headers(extra: <String, String>{'Range': 'bytes=$offset-$end'}),
          null,
          const Duration(seconds: 300),
        );
        if (resp.statusCode == 416) break;
        if (resp.statusCode == 206) {
          final cr = resp.header('content-range') ?? '';
          final slash = cr.lastIndexOf('/');
          if (slash != -1) {
            final parsed = int.tryParse(cr.substring(slash + 1).trim());
            if (parsed != null && parsed > 0) targetSize = parsed;
          }
          if (resp.bodyBytes.isEmpty) break;
          await raf.writeFrom(resp.bodyBytes);
          offset += resp.bodyBytes.length;
          onProgress?.call(offset, targetSize);
          if (targetSize != null && offset >= targetSize) break;
          if (resp.bodyBytes.length < chunkBytes) break;
        } else if (resp.statusCode == 200) {
          await raf.setPosition(0);
          await raf.truncate(0);
          await raf.writeFrom(resp.bodyBytes);
          offset = resp.bodyBytes.length;
          targetSize ??= offset;
          onProgress?.call(offset, targetSize);
          break;
        } else {
          throw ColabApiException(
            'Drive download failed for $fileId (HTTP ${resp.statusCode})',
            httpStatus: resp.statusCode,
          );
        }
      }
    } finally {
      await raf.close();
    }

    if (destination.existsSync()) await destination.delete();
    await partFile.rename(destination.path);
    return destination;
  }

  /// Resumable 256 KiB-aligned 16 MiB upload to Google Drive (`POST` new or `PATCH` update)
  /// with HTTP 308 chunking and remote byte-size verification.
  Future<Map<String, dynamic>> uploadFileResumable(
    File localFile,
    String folderId,
    String remoteName, {
    int chunkBytes = defaultDriveChunkBytes,
    void Function(int sent, int total)? onProgress,
  }) async {
    final total = await localFile.length();
    final existing = await findChild(folderId, remoteName);
    final isUpdate = existing != null;

    final initUri = isUpdate
        ? Uri.parse(
            '$driveUploadBase/files/${Uri.encodeComponent(existing['id'].toString())}?uploadType=resumable&fields=id,name,size',
          )
        : Uri.parse(
            '$driveUploadBase/files?uploadType=resumable&fields=id,name,size',
          );
    final metaBody = isUpdate
        ? jsonEncode(<String, dynamic>{'name': remoteName})
        : jsonEncode(<String, dynamic>{
            'name': remoteName,
            'parents': <String>[folderId],
          });

    final initResp = await transport(
      isUpdate ? 'PATCH' : 'POST',
      initUri,
      await _headers(
        extra: const <String, String>{
          'Content-Type': 'application/json; charset=UTF-8',
        },
      ),
      Uint8List.fromList(utf8.encode(metaBody)),
      const Duration(seconds: 60),
    );
    if (initResp.statusCode < 200 || initResp.statusCode >= 300) {
      throw ColabApiException(
        'Failed initializing Drive resumable upload for "$remoteName" (HTTP ${initResp.statusCode})',
        httpStatus: initResp.statusCode,
      );
    }
    final uploadLocation = initResp.header('location') ?? '';
    if (uploadLocation.isEmpty) {
      throw ColabApiException('Drive resumable upload missing Location header.');
    }

    // Align chunk size to 256 KiB boundary per Google Drive resumable upload spec
    final alignedChunk = max(256 * 1024, (chunkBytes ~/ (256 * 1024)) * (256 * 1024));
    final uploadUri = Uri.parse(uploadLocation);

    if (total == 0) {
      final resp = await transport(
        'PUT',
        uploadUri,
        await _headers(
          extra: const <String, String>{
            'Content-Type': 'application/octet-stream',
            'Content-Length': '0',
          },
        ),
        Uint8List(0),
        const Duration(seconds: 120),
      );
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        throw ColabApiException(
          'Drive empty file upload failed (HTTP ${resp.statusCode})',
          httpStatus: resp.statusCode,
        );
      }
      return (resp.json() as Map<String, dynamic>);
    }

    final raf = await localFile.open(mode: FileMode.read);
    try {
      var offset = 0;
      Map<String, dynamic>? finalMeta;
      while (offset < total) {
        final toRead = min(alignedChunk, total - offset);
        final slice = await raf.read(toRead);
        final end = offset + slice.length - 1;
        final resp = await transport(
          'PUT',
          uploadUri,
          await _headers(
            extra: <String, String>{
              'Content-Type': 'application/octet-stream',
              'Content-Range': 'bytes $offset-$end/$total',
            },
          ),
          slice,
          const Duration(seconds: 300),
        );
        if (resp.statusCode == 308) {
          offset += slice.length;
          onProgress?.call(offset, total);
          continue;
        }
        if (resp.statusCode >= 200 && resp.statusCode < 300) {
          offset += slice.length;
          onProgress?.call(offset, total);
          finalMeta = (resp.json() as Map<String, dynamic>);
          break;
        }
        throw ColabApiException(
          'Drive upload chunk failed at $offset/$total (HTTP ${resp.statusCode})',
          httpStatus: resp.statusCode,
        );
      }
      if (finalMeta == null) {
        throw ColabApiException(
          'Drive upload finished without metadata confirmation for "$remoteName".',
        );
      }
      final remoteSize = int.tryParse((finalMeta['size'] ?? '').toString());
      if (remoteSize != null && remoteSize != total) {
        throw ColabApiException(
          'Drive size verification mismatch for "$remoteName": local=$total, remote=$remoteSize',
        );
      }
      return finalMeta;
    } finally {
      await raf.close();
    }
  }

  Future<void> deleteFile(String fileId) async {
    final resp = await transport(
      'DELETE',
      Uri.parse('$driveApiBase/files/${Uri.encodeComponent(fileId)}'),
      await _headers(),
      null,
      const Duration(seconds: 60),
    );
    if (resp.statusCode < 200 || resp.statusCode >= 300) {
      throw ColabApiException(
        'Failed deleting Drive file $fileId (HTTP ${resp.statusCode})',
        httpStatus: resp.statusCode,
      );
    }
  }
}

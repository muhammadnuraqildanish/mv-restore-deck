import '../constants/pipeline_constants.dart';
import '../domain/resolution_math.dart';

// ---------------------------------------------------------------------------
// Typed Colab API Exceptions
// ---------------------------------------------------------------------------

class ColabApiException implements Exception {
  ColabApiException(
    this.message, {
    this.httpStatus,
    this.grpcCode,
    this.reason = '',
    this.body = '',
  });

  final String message;
  final int? httpStatus;
  final int? grpcCode;
  final String reason;
  final String body;

  @override
  String toString() => message;
}

class ColabAuthException extends ColabApiException {
  ColabAuthException(
    super.message, {
    super.httpStatus,
    super.grpcCode,
    super.reason,
    super.body,
  });
}

class ColabCapacityException extends ColabApiException {
  ColabCapacityException(
    super.message, {
    super.httpStatus,
    super.grpcCode,
    super.reason,
    super.body,
  });
}

class ColabRateLimitException extends ColabApiException {
  ColabRateLimitException(
    super.message, {
    super.httpStatus,
    super.grpcCode,
    super.reason,
    super.body,
  });
}

class ColabQuotaException extends ColabApiException {
  ColabQuotaException(
    super.message, {
    super.httpStatus,
    super.grpcCode,
    super.reason,
    super.body,
  });
}

class ColabTooManyRuntimesException extends ColabApiException {
  ColabTooManyRuntimesException(
    super.message, {
    super.httpStatus,
    super.grpcCode,
    super.reason,
    super.body,
  });
}

class ColabOperationTimeoutException extends ColabApiException {
  ColabOperationTimeoutException(
    super.message, {
    super.httpStatus,
    super.grpcCode,
    super.reason,
    super.body,
  });
}

// ---------------------------------------------------------------------------
// Colab v1beta Data Models
// ---------------------------------------------------------------------------

class RuntimeSpecKey {
  const RuntimeSpecKey({
    required this.variant,
    required this.accelerator,
    required this.shape,
  });

  final String variant;
  final String accelerator;
  final String shape;

  Map<String, String> toApiJson() => <String, String>{
        'variant': variant,
        'accelerator': accelerator,
        'shape': shape,
      };

  factory RuntimeSpecKey.fromApiJson(Map<String, dynamic> json) {
    return RuntimeSpecKey(
      variant: (json['variant'] ?? 'VARIANT_UNSPECIFIED').toString(),
      accelerator: (json['accelerator'] ?? 'NONE').toString().toUpperCase(),
      shape: (json['shape'] ?? 'SHAPE_STANDARD').toString(),
    );
  }

  String get label {
    final acc = (accelerator.isEmpty || accelerator == 'NONE')
        ? 'CPU'
        : accelerator;
    final shapeLbl = shape == 'SHAPE_HIGHMEM' ? 'High-RAM' : 'Standard';
    return '$acc ($shapeLbl)';
  }
}

class RuntimeSpec {
  const RuntimeSpec({
    required this.key,
    required this.eligible,
  });

  final RuntimeSpecKey key;
  final bool eligible;

  factory RuntimeSpec.fromApiJson(Map<String, dynamic> json) {
    return RuntimeSpec(
      key: RuntimeSpecKey.fromApiJson(
        (json['key'] as Map?)?.cast<String, dynamic>() ?? const <String, dynamic>{},
      ),
      eligible: json['eligible'] == true,
    );
  }
}

class ConnectionInfo {
  const ConnectionInfo({
    required this.url,
    required this.token,
    required this.expireTime,
    this.endpoint = '',
  });

  final String url;
  final String token;
  final String expireTime;
  final String endpoint;

  factory ConnectionInfo.fromApiJson(Map<String, dynamic> json) {
    var rawUrl = (json['url'] ?? '').toString();
    while (rawUrl.endsWith('/')) {
      rawUrl = rawUrl.substring(0, rawUrl.length - 1);
    }
    return ConnectionInfo(
      url: rawUrl,
      token: (json['token'] ?? '').toString(),
      expireTime: (json['expireTime'] ?? json['expire_time'] ?? '').toString(),
      endpoint: (json['endpoint'] ?? '').toString(),
    );
  }

  double secondsUntilExpiry({DateTime? now}) {
    if (expireTime.isEmpty) return 0.0;
    final cur = (now ?? DateTime.now()).toUtc();
    final parsed = DateTime.tryParse(expireTime)?.toUtc();
    if (parsed == null) return 0.0;
    return parsed.difference(cur).inMilliseconds / 1000.0;
  }

  bool needsRefresh({double marginSec = 600.0, DateTime? now}) {
    if (token.isEmpty || url.isEmpty) return true;
    return secondsUntilExpiry(now: now) <= marginSec;
  }
}

class ColabRuntime {
  const ColabRuntime({
    required this.name,
    required this.runtimeSpec,
    required this.connectionInfo,
    this.version = '',
  });

  final String name;
  final RuntimeSpecKey runtimeSpec;
  final ConnectionInfo connectionInfo;
  final String version;

  factory ColabRuntime.fromApiJson(Map<String, dynamic> json) {
    return ColabRuntime(
      name: (json['name'] ?? '').toString(),
      runtimeSpec: RuntimeSpecKey.fromApiJson(
        (json['runtimeSpec'] as Map?)?.cast<String, dynamic>() ??
            const <String, dynamic>{},
      ),
      connectionInfo: ConnectionInfo.fromApiJson(
        (json['connectionInfo'] as Map?)?.cast<String, dynamic>() ??
            const <String, dynamic>{},
      ),
      version: (json['version'] ?? '').toString(),
    );
  }

  String get runtimeId =>
      name.startsWith('runtimes/') ? name.substring('runtimes/'.length) : name;

  String get endpointId =>
      connectionInfo.endpoint.isNotEmpty ? connectionInfo.endpoint : runtimeId;

  String get browserUrl {
    final ep = endpointId;
    if (ep.isEmpty) return '$colabWebDomain/';
    final dbu = Uri.encodeComponent('/tun/m/$ep');
    return '$colabWebDomain/notebooks/empty.ipynb?dbu=$dbu#datalabBackendUrl=$colabWebDomain/tun/m/$ep';
  }
}

class ColabOperation {
  const ColabOperation({
    required this.name,
    required this.done,
    this.response = const <String, dynamic>{},
    this.metadata = const <String, dynamic>{},
    this.errorCode,
    this.errorMessage = '',
    this.errorReason = '',
  });

  final String name;
  final bool done;
  final Map<String, dynamic> response;
  final Map<String, dynamic> metadata;
  final int? errorCode;
  final String errorMessage;
  final String errorReason;

  factory ColabOperation.fromApiJson(Map<String, dynamic> json) {
    final err = (json['error'] as Map?)?.cast<String, dynamic>() ??
        const <String, dynamic>{};
    var reason = '';
    final details = err['details'];
    if (details is List) {
      for (final d in details) {
        if (d is Map && d['reason'] != null && d['reason'].toString().isNotEmpty) {
          reason = d['reason'].toString();
          break;
        }
      }
    }
    return ColabOperation(
      name: (json['name'] ?? '').toString(),
      done: json['done'] == true,
      response: (json['response'] as Map?)?.cast<String, dynamic>() ??
          const <String, dynamic>{},
      metadata: (json['metadata'] as Map?)?.cast<String, dynamic>() ??
          const <String, dynamic>{},
      errorCode: err['code'] is num ? (err['code'] as num).toInt() : null,
      errorMessage: (err['message'] ?? '').toString(),
      errorReason: reason,
    );
  }
}

class GpuAcquisitionPolicy {
  GpuAcquisitionPolicy({
    this.gpuLadder = const <String>['auto'],
    this.highMem = true,
    this.waitTimeoutSec = 900.0,
    this.operationWaitSec = 60.0,
    this.initialBackoffSec = 10.0,
    this.maxBackoffSec = 90.0,
    this.reuseExisting = true,
    this.runtimeVersion = '',
  }) {
    if (gpuLadder.isEmpty) {
      throw ArgumentError('gpuLadder must contain at least one entry.');
    }
    if (waitTimeoutSec <= 0) {
      throw ArgumentError('waitTimeoutSec must be > 0.');
    }
    if (operationWaitSec <= 0) {
      throw ArgumentError('operationWaitSec must be > 0.');
    }
  }

  final List<String> gpuLadder;
  final bool highMem;
  final double waitTimeoutSec;
  final double operationWaitSec;
  final double initialBackoffSec;
  final double maxBackoffSec;
  final bool reuseExisting;
  final String runtimeVersion;
}

class OAuthCredentials {
  OAuthCredentials({
    this.accessToken = '',
    this.refreshToken = '',
    this.clientId = '',
    this.clientSecret = '',
    this.tokenUri = oauthTokenUrl,
    this.expiresAt = 0.0,
    this.scopes = const <String>[],
    this.quotaProject = '',
    this.email = '',
    this.source = 'oauth2',
  });

  String accessToken;
  String refreshToken;
  String clientId;
  String clientSecret;
  String tokenUri;
  double expiresAt;
  List<String> scopes;
  String quotaProject;
  String email;
  String source;

  bool isExpired({double marginSec = 120.0}) {
    if (accessToken.isEmpty) return true;
    if (expiresAt <= 0) return false;
    final nowSec = DateTime.now().millisecondsSinceEpoch / 1000.0;
    return nowSec >= (expiresAt - marginSec);
  }

  bool hasScope(String scope) {
    if (scopes.isEmpty) return true;
    return scopes.contains(scope);
  }

  Map<String, dynamic> toStorageJson() => <String, dynamic>{
        'type': 'authorized_user',
        'client_id': clientId,
        'client_secret': clientSecret,
        'refresh_token': refreshToken,
        'token_uri': tokenUri.isEmpty ? oauthTokenUrl : tokenUri,
        'access_token': accessToken,
        'expires_at': expiresAt,
        'scopes': scopes,
        'quota_project_id': quotaProject,
        'email': email,
        'source': source,
      };

  factory OAuthCredentials.fromStorageJson(
    Map<String, dynamic> json, {
    String? sourceOverride,
  }) {
    final rawScopes = json['scopes'];
    final List<String> parsedScopes;
    if (rawScopes is String) {
      parsedScopes = rawScopes
          .split(RegExp(r'\s+'))
          .where((s) => s.isNotEmpty)
          .toList();
    } else if (rawScopes is List) {
      parsedScopes =
          rawScopes.map((e) => e.toString()).where((s) => s.isNotEmpty).toList();
    } else {
      parsedScopes = const <String>[];
    }

    return OAuthCredentials(
      accessToken: (json['access_token'] ?? json['token'] ?? '').toString(),
      refreshToken: (json['refresh_token'] ?? '').toString(),
      clientId: (json['client_id'] ?? '').toString(),
      clientSecret: (json['client_secret'] ?? '').toString(),
      tokenUri: (json['token_uri'] ?? oauthTokenUrl).toString(),
      expiresAt: (json['expires_at'] is num)
          ? (json['expires_at'] as num).toDouble()
          : double.tryParse((json['expires_at'] ?? '0').toString()) ?? 0.0,
      scopes: parsedScopes,
      quotaProject:
          (json['quota_project_id'] ?? json['quota_project'] ?? '').toString(),
      email: (json['email'] ?? '').toString(),
      source: sourceOverride ?? (json['source'] ?? 'oauth2').toString(),
    );
  }
}

class RemoteJobRecord {
  const RemoteJobRecord({
    required this.jobId,
    required this.kind,
    required this.runtimeName,
    required this.accelerator,
    required this.kernelId,
    required this.storageMode,
    required this.workDir,
    required this.localDir,
    required this.downloadDir,
    required this.autoDisconnect,
    this.remoteLogRelPath = remoteLogRel,
    this.remoteStatusRelPath = remoteStatusRel,
    this.createdAtUtc = '',
    this.specSummary = '',
  });

  final String jobId;
  final String kind;
  final String runtimeName;
  final String accelerator;
  final String kernelId;
  final String storageMode;
  final String workDir;
  final String localDir;
  final String downloadDir;
  final bool autoDisconnect;
  final String remoteLogRelPath;
  final String remoteStatusRelPath;
  final String createdAtUtc;
  final String specSummary;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'job_id': jobId,
        'kind': kind,
        'runtime_name': runtimeName,
        'accelerator': accelerator,
        'kernel_id': kernelId,
        'storage_mode': storageMode,
        'work_dir': workDir,
        'local_dir': localDir,
        'download_dir': downloadDir,
        'auto_disconnect': autoDisconnect,
        'remote_log_rel': remoteLogRelPath,
        'remote_status_rel': remoteStatusRelPath,
        'created_at_utc': createdAtUtc,
        'spec_summary': specSummary,
      };

  factory RemoteJobRecord.fromJson(Map<String, dynamic> json) {
    return RemoteJobRecord(
      jobId: (json['job_id'] ?? '').toString(),
      kind: (json['kind'] ?? 'pipeline').toString(),
      runtimeName: (json['runtime_name'] ?? '').toString(),
      accelerator: (json['accelerator'] ?? '').toString(),
      kernelId: (json['kernel_id'] ?? '').toString(),
      storageMode: (json['storage_mode'] ?? 'drive').toString(),
      workDir: (json['work_dir'] ?? 'MyDrive/upscale').toString(),
      localDir: (json['local_dir'] ?? '').toString(),
      downloadDir: (json['download_dir'] ?? '').toString(),
      autoDisconnect: json['auto_disconnect'] != false,
      remoteLogRelPath: (json['remote_log_rel'] ?? remoteLogRel).toString(),
      remoteStatusRelPath:
          (json['remote_status_rel'] ?? remoteStatusRel).toString(),
      createdAtUtc: (json['created_at_utc'] ?? '').toString(),
      specSummary: (json['spec_summary'] ?? '').toString(),
    );
  }
}

class DriveFileEntry {
  const DriveFileEntry({
    required this.index,
    required this.id,
    required this.name,
    required this.sizeBytes,
    this.mimeType = '',
    this.modifiedTime = '',
  });

  final int index;
  final String id;
  final String name;
  final int sizeBytes;
  final String mimeType;
  final String modifiedTime;

  String get sizeHuman => formatBytes(sizeBytes);
  bool get isFolder => mimeType == 'application/vnd.google-apps.folder';
  bool get isPrepped {
    final dot = name.lastIndexOf('.');
    final stem = dot > 0 ? name.substring(0, dot) : name;
    return stem.toLowerCase().endsWith('_prepped');
  }
}

class LocalCheckpointEntry {
  const LocalCheckpointEntry({
    required this.index,
    required this.runId,
    required this.doneChunks,
    required this.expectedChunks,
    required this.sizeBytes,
    required this.hasFinalOutput,
    required this.finalOutputs,
    required this.engine,
    required this.targetRes,
  });

  final int index;
  final String runId;
  final int doneChunks;
  final int expectedChunks;
  final int sizeBytes;
  final bool hasFinalOutput;
  final List<String> finalOutputs;
  final String engine;
  final String targetRes;

  String get sizeHuman => formatBytes(sizeBytes);
}

class ManagedJob {
  const ManagedJob({
    required this.jobId,
    required this.kind,
    required this.title,
    required this.state,
    required this.createdAtUtc,
    required this.updatedAtUtc,
    this.runtimeName = '',
    this.accelerator = '',
    this.remoteJobId = '',
    this.storageMode = 'drive',
    this.completedChunks = 0,
    this.totalChunks = 0,
    this.outputs = const <String>[],
    this.outputsVerified = false,
    this.disconnected = false,
    this.error = '',
    this.log = '',
  });

  final String jobId;
  final String kind; // pipeline | tool | acquire | attach
  final String title;
  final String state; // starting | acquiring_gpu | running | succeeded | failed | cancelled
  final String createdAtUtc;
  final String updatedAtUtc;
  final String runtimeName;
  final String accelerator;
  final String remoteJobId;
  final String storageMode;
  final int completedChunks;
  final int totalChunks;
  final List<String> outputs;
  final bool outputsVerified;
  final bool disconnected;
  final String error;
  final String log;

  bool get isActive =>
      state == 'starting' || state == 'acquiring_gpu' || state == 'running';

  ManagedJob copyWith({
    String? state,
    String? updatedAtUtc,
    String? runtimeName,
    String? accelerator,
    String? remoteJobId,
    int? completedChunks,
    int? totalChunks,
    List<String>? outputs,
    bool? outputsVerified,
    bool? disconnected,
    String? error,
    String? log,
  }) {
    return ManagedJob(
      jobId: jobId,
      kind: kind,
      title: title,
      state: state ?? this.state,
      createdAtUtc: createdAtUtc,
      updatedAtUtc: updatedAtUtc ?? DateTime.now().toUtc().toIso8601String(),
      runtimeName: runtimeName ?? this.runtimeName,
      accelerator: accelerator ?? this.accelerator,
      remoteJobId: remoteJobId ?? this.remoteJobId,
      storageMode: storageMode,
      completedChunks: completedChunks ?? this.completedChunks,
      totalChunks: totalChunks ?? this.totalChunks,
      outputs: outputs ?? this.outputs,
      outputsVerified: outputsVerified ?? this.outputsVerified,
      disconnected: disconnected ?? this.disconnected,
      error: error ?? this.error,
      log: log ?? this.log,
    );
  }
}

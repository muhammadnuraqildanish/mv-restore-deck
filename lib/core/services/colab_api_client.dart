import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:uuid/uuid.dart';

import '../constants/pipeline_constants.dart';
import '../domain/gpu_planner.dart';
import '../domain/resolution_math.dart';
import '../models/colab_models.dart';
import 'auth_service.dart';
import 'http_transport.dart';

typedef DelayFn = Future<void> Function(Duration duration);
typedef ClockFn = DateTime Function();

/// Official `colaboratory.googleapis.com/v1beta` REST client ported to pure Dart.
class ColabApiClient {
  ColabApiClient({
    required this.creds,
    required this.authService,
    String? apiBase,
    DelayFn? delayFn,
    ClockFn? clockFn,
    Uuid? uuid,
  })  : apiBase = (apiBase ?? colabApiBase).replaceAll(RegExp(r'/+$'), ''),
        _delay = delayFn ?? Future<void>.delayed,
        _clock = clockFn ?? DateTime.now,
        _uuid = uuid ?? const Uuid();

  final OAuthCredentials creds;
  final AuthService authService;
  final String apiBase;
  final DelayFn _delay;
  final ClockFn _clock;
  final Uuid _uuid;

  HttpTransport get transport => authService.transport;

  Future<String> ensureAccessToken() async {
    if (creds.isExpired() && creds.refreshToken.isNotEmpty) {
      await authService.refreshCredentials(creds);
    }
    return creds.accessToken;
  }

  Future<Map<String, String>> _headers({String? contentType}) async {
    final tok = await ensureAccessToken();
    final h = <String, String>{
      'Authorization': 'Bearer $tok',
      'Accept': 'application/json',
    };
    if (creds.quotaProject.isNotEmpty) {
      h['x-goog-user-project'] = creds.quotaProject;
    }
    if (contentType != null) {
      h['Content-Type'] = contentType;
    }
    return h;
  }

  Future<Map<String, dynamic>> _requestJson(
    String method,
    String path, {
    Map<String, String>? params,
    Map<String, dynamic>? jsonBody,
    Duration timeout = const Duration(seconds: 90),
  }) async {
    var uri = Uri.parse('$apiBase$path');
    if (params != null && params.isNotEmpty) {
      uri = uri.replace(queryParameters: params);
    }
    final body = jsonBody != null
        ? Uint8List.fromList(utf8.encode(jsonEncode(jsonBody)))
        : null;
    final contentType = body != null ? 'application/json' : null;
    var headers = await _headers(contentType: contentType);
    var resp = await transport(method, uri, headers, body, timeout);

    // Retry once on HTTP 401 when refresh token is available
    if (resp.statusCode == 401 && creds.refreshToken.isNotEmpty) {
      await authService.refreshCredentials(creds);
      headers = await _headers(contentType: contentType);
      resp = await transport(method, uri, headers, body, timeout);
    }

    if (resp.statusCode >= 200 && resp.statusCode < 300) {
      final parsed = resp.json();
      if (parsed is Map<String, dynamic>) return parsed;
      return <String, dynamic>{'data': parsed};
    }

    final rawText = maskSecrets(resp.text);
    var errMsg = rawText.substring(0, min(rawText.length, 500));
    int? grpcCode;
    var reason = '';
    try {
      final errJson = resp.json();
      if (errJson is Map && errJson['error'] is Map) {
        final ej = (errJson['error'] as Map).cast<String, dynamic>();
        if (ej['message'] != null) errMsg = ej['message'].toString();
        if (ej['code'] is num) grpcCode = (ej['code'] as num).toInt();
        final details = ej['details'];
        if (details is List) {
          for (final d in details) {
            if (d is Map && d['reason'] != null && d['reason'].toString().isNotEmpty) {
              reason = d['reason'].toString();
              break;
            }
          }
        }
      }
    } catch (_) {}

    if (resp.statusCode == 401 || resp.statusCode == 403) {
      final hints = <String>[];
      final low = '$reason $errMsg'.toLowerCase();
      if (low.contains('service_disabled') ||
          low.contains('has not been used') ||
          low.contains('not enabled')) {
        hints.add(
          'Enable the Colab API in your Google Cloud project: '
          'gcloud services enable colaboratory.googleapis.com --project YOUR_PROJECT_ID',
        );
      }
      if (low.contains('user_project') ||
          low.contains('quota') ||
          creds.quotaProject.isEmpty) {
        hints.add('Set your GCP Quota Project ID in Colab API & Runtimes.');
      }
      if (low.contains('scope') || low.contains('insufficient')) {
        hints.add('Ensure your OAuth token includes scope $colabScope.');
      }
      final hintStr = hints.isNotEmpty ? '\n  Hint: ${hints.join('\n  Hint: ')}' : '';
      throw ColabAuthException(
        'Colab API auth/permission error (HTTP ${resp.statusCode}): $errMsg$hintStr',
        httpStatus: resp.statusCode,
        grpcCode: grpcCode,
        reason: reason,
        body: rawText,
      );
    }

    if (resp.statusCode == 429) {
      throw ColabRateLimitException(
        'Colab API rate limited (HTTP 429): $errMsg',
        httpStatus: 429,
        grpcCode: 8,
        reason: reason.isEmpty ? 'RESOURCE_EXHAUSTED' : reason,
        body: rawText,
      );
    }

    if (resp.statusCode == 503) {
      throw ColabCapacityException(
        'Colab API temporarily unavailable (HTTP 503): $errMsg. '
        'If this is your first API run on this Google account, open '
        'https://colab.research.google.com/ once in a browser to accept Colab Terms of Service.',
        httpStatus: 503,
        reason: reason.isEmpty ? 'SERVICE_UNAVAILABLE' : reason,
        body: rawText,
      );
    }

    if (resp.statusCode == 504) {
      throw ColabApiException(
        'Colab API gateway timeout (HTTP 504 / DEADLINE_EXCEEDED): $errMsg',
        httpStatus: 504,
        grpcCode: 4,
        reason: reason.isEmpty ? 'DEADLINE_EXCEEDED' : reason,
        body: rawText,
      );
    }

    if (resp.statusCode == 400 || resp.statusCode == 412) {
      final opErr = classifyOperationError(
        ColabOperation(
          name: '',
          done: true,
          errorCode: resp.statusCode == 412 ? 9 : grpcCode,
          errorMessage: errMsg,
          errorReason: reason,
        ),
        httpStatus: resp.statusCode,
        body: rawText,
      );
      throw opErr;
    }

    throw ColabApiException(
      'Colab API error $method $path (HTTP ${resp.statusCode}): $errMsg',
      httpStatus: resp.statusCode,
      grpcCode: grpcCode,
      reason: reason,
      body: rawText,
    );
  }

  /// Translate a failed `Operation.error` into a typed [ColabApiException] subclass.
  static ColabApiException classifyOperationError(
    ColabOperation op, {
    int? httpStatus,
    String body = '',
  }) {
    final code = op.errorCode;
    final reason = op.errorReason.toUpperCase();
    final msg = op.errorMessage.isNotEmpty
        ? op.errorMessage
        : 'Operation failed (code=$code)';
    final low = '$reason $msg'.toLowerCase();

    if (code == 8 ||
        low.contains('rate_limit') ||
        low.contains('resource_exhausted')) {
      return ColabRateLimitException(
        msg,
        httpStatus: httpStatus,
        grpcCode: code,
        reason: op.errorReason,
        body: body,
      );
    }
    if (code == 9 || low.contains('failed_precondition')) {
      const tooManyKeys = <String>[
        'too many',
        'too_many',
        'max_runtimes',
        'active runtime',
        'concurrency',
      ];
      if (tooManyKeys.any(low.contains)) {
        return ColabTooManyRuntimesException(
          msg,
          httpStatus: httpStatus,
          grpcCode: code,
          reason: op.errorReason,
          body: body,
        );
      }
      const quotaKeys = <String>[
        'quota',
        'usage limit',
        'usage_limit',
        'compute unit',
        'subscription',
        'not eligible',
        'ineligible',
      ];
      if (quotaKeys.any(low.contains)) {
        return ColabQuotaException(
          msg,
          httpStatus: httpStatus,
          grpcCode: code,
          reason: op.errorReason,
          body: body,
        );
      }
      return ColabCapacityException(
        msg,
        httpStatus: httpStatus,
        grpcCode: code,
        reason: op.errorReason,
        body: body,
      );
    }
    if (code == 7 || code == 16) {
      return ColabAuthException(
        msg,
        httpStatus: httpStatus,
        grpcCode: code,
        reason: op.errorReason,
        body: body,
      );
    }
    return ColabApiException(
      msg,
      httpStatus: httpStatus,
      grpcCode: code,
      reason: op.errorReason,
      body: body,
    );
  }

  Future<Map<String, dynamic>> getSubscription() =>
      _requestJson('GET', '/v1beta/subscription');

  Future<List<RuntimeSpec>> listRuntimeSpecs() async {
    final data = await _requestJson('GET', '/v1beta/runtimespecs');
    final raw = data['runtimeSpecs'];
    if (raw is! List) return const <RuntimeSpec>[];
    return raw
        .whereType<Map>()
        .map((m) => RuntimeSpec.fromApiJson(m.cast<String, dynamic>()))
        .toList();
  }

  Future<List<ColabRuntime>> listRuntimes() async {
    final data = await _requestJson('GET', '/v1beta/runtimes');
    final raw = data['runtimes'];
    if (raw is! List) return const <ColabRuntime>[];
    return raw
        .whereType<Map>()
        .map((m) => ColabRuntime.fromApiJson(m.cast<String, dynamic>()))
        .toList();
  }

  Future<ColabRuntime> getRuntime(String runtimeName) async {
    final norm = runtimeName.startsWith('runtimes/')
        ? runtimeName
        : 'runtimes/$runtimeName';
    final data = await _requestJson('GET', '/v1beta/$norm');
    return ColabRuntime.fromApiJson(data);
  }

  Future<ColabOperation> createRuntimeOperation(
    RuntimeSpecKey specKey, {
    String? requestId,
    String? runtimeId,
    String version = '',
    Duration timeout = const Duration(seconds: 120),
  }) async {
    final params = <String, String>{'requestId': requestId ?? _uuid.v4()};
    if (runtimeId != null && runtimeId.isNotEmpty) {
      params['runtimeId'] = runtimeId;
    }
    final payload = <String, dynamic>{'runtimeSpec': specKey.toApiJson()};
    if (version.isNotEmpty) {
      payload['version'] = version;
    }
    final data = await _requestJson(
      'POST',
      '/v1beta/runtimes',
      params: params,
      jsonBody: payload,
      timeout: timeout,
    );
    return ColabOperation.fromApiJson(data);
  }

  Future<ColabOperation> getOperation(
    String opName, {
    Duration timeout = const Duration(seconds: 60),
  }) async {
    final clean = opName.replaceFirst(RegExp(r'^/+'), '');
    final data = await _requestJson('GET', '/v1beta/$clean', timeout: timeout);
    return ColabOperation.fromApiJson(data);
  }

  Future<ColabOperation> waitOperation(
    String opName, {
    double timeoutSec = 60.0,
  }) async {
    final clean = opName.replaceFirst(RegExp(r'^/+'), '');
    final waitS = max(1, timeoutSec.round());
    try {
      final data = await _requestJson(
        'GET',
        '/v1beta/$clean:wait',
        params: <String, String>{'timeout': '${waitS}s'},
        timeout: Duration(seconds: waitS + 30),
      );
      return ColabOperation.fromApiJson(data);
    } on ColabApiException catch (exc) {
      if (exc.httpStatus == 404 || exc.httpStatus == 501 || exc.grpcCode == 12) {
        return getOperation(clean);
      }
      rethrow;
    }
  }

  Future<Map<String, dynamic>> deleteRuntime(String runtimeName) {
    final norm = runtimeName.startsWith('runtimes/')
        ? runtimeName
        : 'runtimes/$runtimeName';
    return _requestJson(
      'DELETE',
      '/v1beta/$norm',
      timeout: const Duration(seconds: 60),
    );
  }

  /// Acquire a Colab runtime with reuse, server-side `operations:wait` queuing,
  /// idempotent UUID4 `requestId` recovery, priority fallback ladder, and polite backoff.
  Future<ColabRuntime> acquireRuntime(
    GpuAcquisitionPolicy policy, {
    bool budgetOrder = false,
    void Function(String message)? onEvent,
  }) async {
    void emit(String msg) => onEvent?.call(msg);

    // 1. Reuse existing active runtime when enabled
    if (policy.reuseExisting) {
      final active = await listRuntimes();
      if (active.isNotEmpty) {
        final wanted = (policy.gpuLadder.length == 1 &&
                policy.gpuLadder.first == 'auto')
            ? (budgetOrder ? budgetGpuFallbackOrder : defaultGpuFallbackOrder)
            : policy.gpuLadder
                .map((a) =>
                    (a.toUpperCase() == 'CPU' || a.toUpperCase() == 'NONE')
                        ? 'NONE'
                        : a.toUpperCase())
                .toList();
        for (final targetAcc in wanted) {
          for (final rt in active) {
            if (rt.runtimeSpec.accelerator.toUpperCase() == targetAcc) {
              emit(
                '[Reuse] Reusing active runtime ${rt.name} '
                '(${rt.runtimeSpec.label}) — refreshing proxy token...',
              );
              return getRuntime(rt.name);
            }
          }
        }
      }
    }

    // 2. Discover eligible specs
    final specs = await listRuntimeSpecs();
    final candidates =
        selectCandidateSpecs(specs, policy, budgetOrder: budgetOrder);
    if (candidates.isEmpty) {
      final eligibleDesc = specs
          .where((s) => s.eligible)
          .map((s) => s.key.label)
          .join(', ');
      throw ColabQuotaException(
        'No eligible Colab runtime specs match requested GPU ladder ${policy.gpuLadder}.\n'
        'Your account is currently eligible for: ${eligibleDesc.isEmpty ? "(none)" : eligibleDesc}',
      );
    }

    emit(
      '[Acquire] Priority ladder: ${candidates.map((c) => c.label).join(' -> ')} '
      '(max wait: ${formatDuration(policy.waitTimeoutSec)})',
    );

    final deadline = _clock()
        .add(Duration(milliseconds: (policy.waitTimeoutSec * 1000).round()));
    var backoff = max(1.0, policy.initialBackoffSec);
    var roundNum = 0;
    Object? lastError;
    final rng = Random();

    while (_clock().isBefore(deadline)) {
      roundNum++;
      var quotaFailuresThisRound = 0;

      for (final spec in candidates) {
        final remaining = deadline.difference(_clock()).inMilliseconds / 1000.0;
        if (remaining <= 0) break;

        final reqId = _uuid.v4();
        emit(
          '[Round $roundNum] Requesting ${spec.label} (requestId=${reqId.substring(0, 8)}...)...',
        );

        try {
          final op = await _createAndWaitSingle(
            spec,
            requestId: reqId,
            version: policy.runtimeVersion,
            opWaitSec: min(policy.operationWaitSec, max(5.0, remaining)),
            deadline: deadline,
            onEvent: emit,
          );
          if (op.errorCode != null && op.errorCode != 0) {
            throw classifyOperationError(op);
          }
          if (!op.done) {
            throw ColabOperationTimeoutException(
              'Operation ${op.name} for ${spec.label} did not finish before timeout.',
            );
          }
          final rtDict = op.response;
          if (rtDict['name'] == null || rtDict['name'].toString().isEmpty) {
            throw ColabApiException(
              'Runtime operation completed without runtime payload: ${op.name}',
            );
          }
          var rt = ColabRuntime.fromApiJson(rtDict);
          if (rt.connectionInfo.url.isEmpty || rt.connectionInfo.token.isEmpty) {
            rt = await getRuntime(rt.name);
          }
          emit('[Ready] Acquired ${rt.name} (${rt.runtimeSpec.label})');
          return rt;
        } on ColabTooManyRuntimesException catch (exc) {
          var activeStr = '(none listed)';
          try {
            final active = await listRuntimes();
            if (active.isNotEmpty) {
              activeStr = active
                  .map((r) => '${r.name} (${r.runtimeSpec.label})')
                  .join(', ');
            }
          } catch (_) {}
          throw ColabTooManyRuntimesException(
            '${exc.message}\nActive runtimes on your account: $activeStr\n'
            'Use Stop All GPUs in the header or select an active runtime to reuse.',
            httpStatus: exc.httpStatus,
            grpcCode: exc.grpcCode,
            reason: exc.reason,
          );
        } on ColabQuotaException catch (exc) {
          quotaFailuresThisRound++;
          lastError = exc;
          emit('  [Quota/Tier] ${spec.label} refused: ${exc.message}');
          continue;
        } on ColabRateLimitException catch (exc) {
          lastError = exc;
          final rem = deadline.difference(_clock()).inMilliseconds / 1000.0;
          final waitS = min(
            min(policy.maxBackoffSec, max(15.0, backoff * 2.0)),
            max(0.0, rem),
          );
          emit('  [Rate Limit] ${exc.message} — backing off ${waitS.round()}s...');
          if (waitS > 0) {
            await _delay(Duration(milliseconds: (waitS * 1000).round()));
          }
          backoff = min(policy.maxBackoffSec, max(15.0, backoff * 2.0));
          continue;
        } on ColabCapacityException catch (exc) {
          lastError = exc;
          emit('  [Busy/No Capacity] ${spec.label}: ${exc.message}');
          continue;
        }
      }

      if (quotaFailuresThisRound >= candidates.length) {
        throw ColabQuotaException(
          'All requested runtime specs were refused due to account quota/eligibility: $lastError',
        );
      }

      final remaining = deadline.difference(_clock()).inMilliseconds / 1000.0;
      if (remaining <= 0) break;
      final jitter = backoff * (0.85 + rng.nextDouble() * 0.30);
      final sleepFor = min(remaining, jitter);
      emit(
        '[Queue Wait] No GPU free in round $roundNum; retrying in ${sleepFor.toStringAsFixed(1)}s '
        '(${formatDuration(remaining)} left)...',
      );
      await _delay(Duration(milliseconds: (sleepFor * 1000).round()));
      backoff = min(policy.maxBackoffSec, backoff * 1.5);
    }

    throw ColabOperationTimeoutException(
      'Timed out after ${formatDuration(policy.waitTimeoutSec)} waiting for a GPU from ladder '
      '${candidates.map((c) => c.label).toList()}. Last error: $lastError',
    );
  }

  Future<ColabOperation> _createAndWaitSingle(
    RuntimeSpecKey spec, {
    required String requestId,
    required String version,
    required double opWaitSec,
    required DateTime deadline,
    required void Function(String) onEvent,
  }) async {
    ColabOperation? op;
    for (var attempt = 0; attempt < 3; attempt++) {
      try {
        op = await createRuntimeOperation(
          spec,
          requestId: requestId,
          version: version,
          timeout: Duration(seconds: min(120, max(15, (opWaitSec + 15).round()))),
        );
        break;
      } on ColabApiException catch (exc) {
        final isDeadline = exc.httpStatus == 504 ||
            exc.grpcCode == 4 ||
            exc.message.toLowerCase().contains('deadline_exceeded');
        if (isDeadline && attempt < 2 && _clock().isBefore(deadline)) {
          onEvent(
            '  [Reattach] createRuntime timed out; repeating identical requestId=${requestId.substring(0, 8)}...',
          );
          continue;
        }
        rethrow;
      }
    }

    var current = op!;
    while (!current.done && _clock().isBefore(deadline)) {
      final rem = deadline.difference(_clock()).inMilliseconds / 1000.0;
      final stepWait = min(opWaitSec, max(2.0, rem));
      onEvent(
        '  [Waiting] ${spec.label} operation ${current.name} queued (waiting up to ${stepWait.round()}s)...',
      );
      current = await waitOperation(current.name, timeoutSec: stepWait);
      if (!current.done && _clock().isBefore(deadline)) {
        final remAfter = deadline.difference(_clock()).inMilliseconds / 1000.0;
        final pause = min(3.0, max(0.0, remAfter));
        if (pause > 0) {
          await _delay(Duration(milliseconds: (pause * 1000).round()));
        }
      }
    }
    return current;
  }
}

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_custom_tabs/flutter_custom_tabs.dart' as custom_tabs;
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../constants/pipeline_constants.dart';
import '../domain/resolution_math.dart';
import '../models/colab_models.dart';
import 'http_transport.dart';

/// Parsed Desktop OAuth `client_secret.json` payload.
class ParsedClientSecrets {
  const ParsedClientSecrets({
    required this.clientId,
    required this.clientSecret,
    required this.projectId,
  });

  final String clientId;
  final String clientSecret;
  final String projectId;
}

/// Abstract secure token storage (backed by FlutterSecureStorage + 0600 file fallback).
abstract class TokenStore {
  Future<OAuthCredentials?> read();
  Future<void> write(OAuthCredentials creds);
  Future<void> delete();
}

/// Cross-platform secure token store using `flutter_secure_storage` with a safe
/// `chmod 0600` local fallback for headless Linux / test environments.
class SecureTokenStore implements TokenStore {
  SecureTokenStore({
    FlutterSecureStorage? secureStorage,
    Directory? fallbackDir,
  })  : _secureStorage = secureStorage ?? const FlutterSecureStorage(),
        _fallbackDir = fallbackDir;

  static const _storageKey = 'mv_restore_deck_oauth_token_v3';
  final FlutterSecureStorage _secureStorage;
  final Directory? _fallbackDir;

  Future<File> _fallbackFile() async {
    final dir = _fallbackDir ?? await defaultConfigDirectory();
    if (!dir.existsSync()) {
      await dir.create(recursive: true);
    }
    return File(p.join(dir.path, 'token.json'));
  }

  @override
  Future<OAuthCredentials?> read() async {
    try {
      final raw = await _secureStorage.read(key: _storageKey);
      if (raw != null && raw.trim().isNotEmpty) {
        final decoded = jsonDecode(raw) as Map<String, dynamic>;
        return OAuthCredentials.fromStorageJson(decoded);
      }
    } catch (_) {
      // Fallback to 0600 file when OS keyring daemon is unavailable (e.g. headless Linux)
    }

    try {
      final file = await _fallbackFile();
      if (file.existsSync()) {
        final decoded =
            jsonDecode(await file.readAsString()) as Map<String, dynamic>;
        return OAuthCredentials.fromStorageJson(decoded);
      }
    } catch (_) {}
    return null;
  }

  @override
  Future<void> write(OAuthCredentials creds) async {
    final encoded = const JsonEncoder.withIndent('  ').convert(creds.toStorageJson());
    var savedSecure = false;
    try {
      await _secureStorage.write(key: _storageKey, value: encoded);
      savedSecure = true;
    } catch (_) {}

    if (!savedSecure || _fallbackDir != null) {
      final file = await _fallbackFile();
      await file.writeAsString('$encoded\n');
      if (!Platform.isWindows) {
        try {
          await Process.run('chmod', <String>['600', file.path]);
        } catch (_) {}
      }
    }
  }

  @override
  Future<void> delete() async {
    try {
      await _secureStorage.delete(key: _storageKey);
    } catch (_) {}
    try {
      final file = await _fallbackFile();
      if (file.existsSync()) await file.delete();
    } catch (_) {}
  }
}

/// Cross-platform config directory (shares `jobs/` with v2.2.1 CLI where applicable).
Future<Directory> defaultConfigDirectory() async {
  final override = Platform.environment['COLAB_API_CONFIG_DIR']?.trim() ?? '';
  if (override.isNotEmpty) return Directory(override);
  if (!kIsWeb && (Platform.isAndroid || Platform.isIOS)) {
    final support = await getApplicationSupportDirectory();
    return Directory(p.join(support.path, 'video_pipeline_colab_api'));
  }
  if (!kIsWeb && Platform.isWindows) {
    final appdata = Platform.environment['APPDATA']?.trim() ?? '';
    if (appdata.isNotEmpty) {
      return Directory(p.join(appdata, 'video_pipeline_colab_api'));
    }
  }
  final xdg = Platform.environment['XDG_CONFIG_HOME']?.trim() ?? '';
  if (xdg.isNotEmpty) {
    return Directory(p.join(xdg, 'video_pipeline_colab_api'));
  }
  final home = Platform.environment['HOME'] ?? Platform.environment['USERPROFILE'] ?? '.';
  return Directory(p.join(home, '.config', 'video_pipeline_colab_api'));
}

/// Pure-Dart OAuth 2.0 PKCE + Desktop `gcloud` ADC service.
class AuthService {
  AuthService({
    required this.transport,
    TokenStore? tokenStore,
  }) : tokenStore = tokenStore ?? SecureTokenStore();

  final HttpTransport transport;
  final TokenStore tokenStore;

  /// Parse Google Cloud Desktop OAuth `client_secret.json` text.
  static ParsedClientSecrets parseClientSecretsJson(String rawJson) {
    final decoded = jsonDecode(rawJson);
    if (decoded is! Map<String, dynamic>) {
      throw ArgumentError('client_secret.json must be a JSON object.');
    }
    final block = (decoded['installed'] as Map?)?.cast<String, dynamic>() ??
        (decoded['web'] as Map?)?.cast<String, dynamic>() ??
        decoded;
    final clientId = (block['client_id'] ?? '').toString().trim();
    final clientSecret = (block['client_secret'] ?? '').toString().trim();
    final projectId = (block['project_id'] ?? '').toString().trim();
    if (clientId.isEmpty) {
      throw ArgumentError(
        'Missing "client_id" in client_secret.json. Download a Desktop App OAuth client JSON from GCP Console.',
      );
    }
    return ParsedClientSecrets(
      clientId: clientId,
      clientSecret: clientSecret,
      projectId: projectId,
    );
  }

  /// Generate RFC 7636 PKCE verifier + S256 challenge.
  static ({String verifier, String challenge, String state}) generatePkcePair() {
    final rng = Random.secure();
    String randomUrlSafe(int bytes) {
      final raw = Uint8List.fromList(List<int>.generate(bytes, (_) => rng.nextInt(256)));
      return base64Url.encode(raw).replaceAll('=', '');
    }

    final verifier = randomUrlSafe(64);
    final digest = sha256.convert(utf8.encode(verifier)).bytes;
    final challenge = base64Url.encode(digest).replaceAll('=', '');
    final state = randomUrlSafe(24);
    return (verifier: verifier, challenge: challenge, state: state);
  }

  /// Locate Desktop `gcloud` Application Default Credentials file (never runs on Android).
  File? findAdcFile() {
    if (kIsWeb || Platform.isAndroid || Platform.isIOS) return null;
    final envPath =
        Platform.environment['GOOGLE_APPLICATION_CREDENTIALS']?.trim() ?? '';
    if (envPath.isNotEmpty) {
      final f = File(envPath);
      if (f.existsSync()) return f;
    }
    if (Platform.isWindows) {
      final appdata = Platform.environment['APPDATA']?.trim() ?? '';
      if (appdata.isNotEmpty) {
        final f = File(p.join(appdata, 'gcloud', 'application_default_credentials.json'));
        if (f.existsSync()) return f;
      }
    }
    final home = Platform.environment['HOME'] ?? Platform.environment['USERPROFILE'] ?? '';
    if (home.isNotEmpty) {
      final f = File(
        p.join(home, '.config', 'gcloud', 'application_default_credentials.json'),
      );
      if (f.existsSync()) return f;
    }
    return null;
  }

  /// Load credentials in priority order: Env -> Stored PKCE -> Desktop ADC -> legacy colab-cli.
  Future<OAuthCredentials?> loadCredentials({
    String authMode = 'auto',
    String quotaProjectOverride = '',
    bool autoRefresh = true,
  }) async {
    OAuthCredentials? creds;

    final envToken = Platform.environment['COLAB_API_ACCESS_TOKEN']?.trim() ?? '';
    if (authMode == 'env' || (authMode == 'auto' && envToken.isNotEmpty)) {
      if (envToken.isEmpty) {
        throw ColabAuthException(
          'COLAB_API_ACCESS_TOKEN environment variable is not set.',
        );
      }
      creds = OAuthCredentials(
        accessToken: envToken,
        quotaProject: _resolveQuotaProject(quotaProjectOverride, null),
        source: 'env',
      );
    }

    if (creds == null && (authMode == 'auto' || authMode == 'oauth2')) {
      creds = await tokenStore.read();
      if (creds == null && authMode == 'oauth2') {
        return null;
      }
    }

    if (creds == null && (authMode == 'auto' || authMode == 'adc')) {
      final adcFile = findAdcFile();
      if (adcFile != null) {
        final decoded =
            jsonDecode(await adcFile.readAsString()) as Map<String, dynamic>;
        if (decoded['type'] == 'authorized_user') {
          creds = OAuthCredentials.fromStorageJson(
            decoded,
            sourceOverride: 'adc',
          );
        }
      }
      if (creds == null && authMode == 'adc') {
        throw ColabAuthException(
          'No gcloud Application Default Credentials (ADC) found.\n'
          'Run `gcloud auth application-default login` with colaboratory & drive scopes.',
        );
      }
    }

    if (creds == null) return null;

    final resolvedQp = _resolveQuotaProject(quotaProjectOverride, creds);
    if (resolvedQp.isNotEmpty) {
      creds.quotaProject = resolvedQp;
    }

    if (autoRefresh && creds.isExpired() && creds.refreshToken.isNotEmpty) {
      creds = await refreshCredentials(creds);
    }
    return creds;
  }

  /// Refresh an expired OAuth 2.0 access token using its refresh token and persist it.
  Future<OAuthCredentials> refreshCredentials(OAuthCredentials creds) async {
    if (creds.refreshToken.isEmpty || creds.clientId.isEmpty) {
      throw ColabAuthException(
        'Cannot refresh OAuth token: missing refresh_token or client_id. Sign in again.',
      );
    }
    final form = <String, String>{
      'client_id': creds.clientId,
      'refresh_token': creds.refreshToken,
      'grant_type': 'refresh_token',
    };
    if (creds.clientSecret.isNotEmpty) {
      form['client_secret'] = creds.clientSecret;
    }

    final uri = Uri.parse(creds.tokenUri.isEmpty ? oauthTokenUrl : creds.tokenUri);
    final body = Uint8List.fromList(utf8.encode(Uri(queryParameters: form).query));
    final resp = await transport(
      'POST',
      uri,
      const <String, String>{
        'Content-Type': 'application/x-www-form-urlencoded',
        'Accept': 'application/json',
      },
      body,
      const Duration(seconds: 30),
    );
    if (resp.statusCode != 200) {
      throw ColabAuthException(
        'Failed to refresh Google OAuth token (HTTP ${resp.statusCode}): '
        '${maskSecrets(resp.text.substring(0, min(resp.text.length, 400)))}',
        httpStatus: resp.statusCode,
      );
    }
    final payload = resp.json() as Map<String, dynamic>;
    final accessToken = (payload['access_token'] ?? '').toString();
    if (accessToken.isEmpty) {
      throw ColabAuthException('OAuth token refresh returned no access_token.');
    }
    final expiresIn = (payload['expires_in'] is num)
        ? (payload['expires_in'] as num).toDouble()
        : 3600.0;
    creds.accessToken = accessToken;
    creds.expiresAt =
        DateTime.now().millisecondsSinceEpoch / 1000.0 + expiresIn;
    if (payload['scope'] is String && (payload['scope'] as String).isNotEmpty) {
      creds.scopes = (payload['scope'] as String)
          .split(RegExp(r'\s+'))
          .where((s) => s.isNotEmpty)
          .toList();
    }
    if (creds.source == 'oauth2') {
      await tokenStore.write(creds);
    }
    return creds;
  }

  /// Run full OAuth 2.0 PKCE login using a local loopback callback (`127.0.0.1:<port>/callback`).
  ///
  /// - On Desktop (Windows / macOS / Linux): opens default system browser.
  /// - On Android: opens Chrome Custom Tabs and returns cleanly via `mvrestoredeck://oauth-done`.
  Future<OAuthCredentials> runPkceLogin({
    required String clientId,
    required String clientSecret,
    String quotaProject = '',
    bool includeDriveScope = true,
    Duration timeout = const Duration(minutes: 5),
    Future<void> Function(Uri authUri)? browserLauncher,
  }) async {
    final scopes = includeDriveScope
        ? defaultOAuthScopes
        : const <String>[colabScope, emailScope];
    final scopeStr = scopes.join(' ');
    final pkce = generatePkcePair();

    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final port = server.port;
    final redirectUri = 'http://127.0.0.1:$port/callback';

    final authUri = Uri.parse(oauthAuthUrl).replace(
      queryParameters: <String, String>{
        'client_id': clientId,
        'redirect_uri': redirectUri,
        'response_type': 'code',
        'scope': scopeStr,
        'state': pkce.state,
        'code_challenge': pkce.challenge,
        'code_challenge_method': 'S256',
        'access_type': 'offline',
        'prompt': 'consent',
      },
    );

    final completer = Completer<Map<String, String>>();
    final sub = server.listen((HttpRequest req) async {
      try {
        if (req.uri.path != '/callback') {
          req.response.statusCode = HttpStatus.notFound;
          await req.response.close();
          return;
        }
        final qp = req.uri.queryParameters;
        final isOk = qp.containsKey('code') && !qp.containsKey('error');
        final isAndroid = !kIsWeb && Platform.isAndroid;
        final redirectMeta = isAndroid
            ? '<meta http-equiv="refresh" content="0;url=$androidOAuthDeepLink" />'
            : '';
        final returnBtn = isAndroid
            ? '<p><a href="$androidOAuthDeepLink" style="color:#38bdf8;font-weight:700;">Return to MV Restore Deck</a></p>'
            : '<p>You may close this browser tab and return to MV Restore Deck.</p>';
        req.response
          ..statusCode = isOk ? HttpStatus.ok : HttpStatus.badRequest
          ..headers.contentType = ContentType.html
          ..write(
            '<!doctype html><html><head><meta charset="utf-8">$redirectMeta'
            '<title>MV Restore Deck — OAuth</title></head>'
            '<body style="font-family:system-ui;background:#0b121b;color:#e2f1ff;padding:28px;">'
            '<h2>${isOk ? "Google Colab API Connected" : "Authorization Failed"}</h2>'
            '$returnBtn</body></html>',
          );
        await req.response.close();
        if (!completer.isCompleted) {
          completer.complete(Map<String, String>.from(qp));
        }
      } catch (e) {
        if (!completer.isCompleted) completer.completeError(e);
      }
    });

    try {
      if (browserLauncher != null) {
        await browserLauncher(authUri);
      } else {
        await _openAuthBrowser(authUri);
      }

      final captured = await completer.future.timeout(
        timeout,
        onTimeout: () => throw ColabAuthException(
          'Timed out after ${timeout.inSeconds}s waiting for browser OAuth callback.',
        ),
      );

      if (captured['error'] != null && captured['error']!.isNotEmpty) {
        throw ColabAuthException(
          'OAuth authorization rejected: ${captured['error']}',
        );
      }
      if (captured['state'] != pkce.state) {
        throw ColabAuthException(
          'OAuth state mismatch — aborting for security.',
        );
      }
      final code = captured['code'] ?? '';
      if (code.isEmpty) {
        throw ColabAuthException('No OAuth authorization code received.');
      }

      return await exchangeAuthorizationCode(
        code: code,
        clientId: clientId,
        clientSecret: clientSecret,
        redirectUri: redirectUri,
        codeVerifier: pkce.verifier,
        quotaProject: quotaProject,
        requestedScopes: scopes,
      );
    } finally {
      await sub.cancel();
      await server.close(force: true);
    }
  }

  /// Exchange an authorization code + PKCE verifier for access/refresh tokens.
  Future<OAuthCredentials> exchangeAuthorizationCode({
    required String code,
    required String clientId,
    required String clientSecret,
    required String redirectUri,
    required String codeVerifier,
    required String quotaProject,
    required List<String> requestedScopes,
  }) async {
    final form = <String, String>{
      'code': code,
      'client_id': clientId,
      'redirect_uri': redirectUri,
      'grant_type': 'authorization_code',
      'code_verifier': codeVerifier,
    };
    if (clientSecret.isNotEmpty) {
      form['client_secret'] = clientSecret;
    }

    final resp = await transport(
      'POST',
      Uri.parse(oauthTokenUrl),
      const <String, String>{
        'Content-Type': 'application/x-www-form-urlencoded',
        'Accept': 'application/json',
      },
      Uint8List.fromList(utf8.encode(Uri(queryParameters: form).query)),
      const Duration(seconds: 30),
    );

    if (resp.statusCode != 200) {
      throw ColabAuthException(
        'Failed to exchange OAuth code for token (HTTP ${resp.statusCode}): '
        '${maskSecrets(resp.text.substring(0, min(resp.text.length, 400)))}',
        httpStatus: resp.statusCode,
      );
    }
    final payload = resp.json() as Map<String, dynamic>;
    final accessToken = (payload['access_token'] ?? '').toString();
    final refreshToken = (payload['refresh_token'] ?? '').toString();
    final expiresIn = (payload['expires_in'] is num)
        ? (payload['expires_in'] as num).toDouble()
        : 3600.0;

    var grantedScopes = (payload['scope'] is String &&
            (payload['scope'] as String).isNotEmpty)
        ? (payload['scope'] as String)
            .split(RegExp(r'\s+'))
            .where((s) => s.isNotEmpty)
            .toList()
        : List<String>.from(requestedScopes);

    var email = '';
    try {
      final infoResp = await transport(
        'GET',
        Uri.parse(oauthTokenInfoUrl)
            .replace(queryParameters: <String, String>{'access_token': accessToken}),
        const <String, String>{'Accept': 'application/json'},
        null,
        const Duration(seconds: 15),
      );
      if (infoResp.statusCode == 200) {
        final info = infoResp.json() as Map<String, dynamic>;
        email = (info['email'] ?? '').toString();
        if (info['scope'] is String && (info['scope'] as String).isNotEmpty) {
          grantedScopes = (info['scope'] as String)
              .split(RegExp(r'\s+'))
              .where((s) => s.isNotEmpty)
              .toList();
        }
      }
    } catch (_) {}

    final creds = OAuthCredentials(
      accessToken: accessToken,
      refreshToken: refreshToken,
      clientId: clientId,
      clientSecret: clientSecret,
      tokenUri: oauthTokenUrl,
      expiresAt: DateTime.now().millisecondsSinceEpoch / 1000.0 + expiresIn,
      scopes: grantedScopes,
      quotaProject: quotaProject.trim(),
      email: email,
      source: 'oauth2',
    );
    await tokenStore.write(creds);
    return creds;
  }

  Future<void> updateQuotaProject(String quotaProject) async {
    final existing = await tokenStore.read();
    if (existing != null) {
      existing.quotaProject = quotaProject.trim();
      await tokenStore.write(existing);
    }
  }

  Future<void> logout() => tokenStore.delete();

  Future<void> _openAuthBrowser(Uri authUri) async {
    if (!kIsWeb && Platform.isAndroid) {
      try {
        await custom_tabs.launchUrl(
          authUri,
          customTabsOptions: custom_tabs.CustomTabsOptions(
            showTitle: true,
            urlBarHidingEnabled: true,
            shareState: custom_tabs.CustomTabsShareState.off,
          ),
        );
        return;
      } catch (_) {
        // Fallback to url_launcher external app if Custom Tabs unavailable
      }
    }
    final launched = await launchUrl(authUri, mode: LaunchMode.externalApplication);
    if (!launched) {
      throw ColabAuthException(
        'Could not launch browser for OAuth login. Open manually:\n$authUri',
      );
    }
  }

  String _resolveQuotaProject(String explicit, OAuthCredentials? creds) {
    final candidates = <String>[
      explicit,
      Platform.environment['COLAB_QUOTA_PROJECT'] ?? '',
      Platform.environment['GOOGLE_CLOUD_QUOTA_PROJECT'] ?? '',
      creds?.quotaProject ?? '',
    ];
    for (final c in candidates) {
      final t = c.trim();
      if (t.isNotEmpty) return t;
    }
    return '';
  }
}

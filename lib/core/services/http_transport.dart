import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

/// Minimal HTTP response abstraction for production `package:http` and offline unit tests.
class HttpResponseData {
  const HttpResponseData({
    required this.statusCode,
    required this.headers,
    required this.bodyBytes,
  });

  final int statusCode;
  final Map<String, String> headers;
  final Uint8List bodyBytes;

  String get text => utf8.decode(bodyBytes, allowMalformed: true);

  dynamic json() {
    var raw = text.trim();
    if (raw.startsWith(")]}'\n")) {
      raw = raw.substring(5);
    }
    if (raw.isEmpty) return <String, dynamic>{};
    return jsonDecode(raw);
  }

  String? header(String name) {
    final target = name.toLowerCase();
    for (final entry in headers.entries) {
      if (entry.key.toLowerCase() == target) return entry.value;
    }
    return null;
  }
}

typedef HttpTransport = Future<HttpResponseData> Function(
  String method,
  Uri uri,
  Map<String, String> headers,
  Uint8List? body,
  Duration timeout,
);

/// Default production HTTP transport backed by `package:http`.
class PackageHttpTransport {
  PackageHttpTransport({http.Client? client}) : _client = client ?? http.Client();

  final http.Client _client;

  Future<HttpResponseData> call(
    String method,
    Uri uri,
    Map<String, String> headers,
    Uint8List? body,
    Duration timeout,
  ) async {
    final req = http.Request(method, uri)..headers.addAll(headers);
    if (body != null) {
      req.bodyBytes = body;
    }
    final streamed = await _client.send(req).timeout(timeout);
    final resp = await http.Response.fromStream(streamed).timeout(timeout);
    return HttpResponseData(
      statusCode: resp.statusCode,
      headers: resp.headers,
      bodyBytes: resp.bodyBytes,
    );
  }

  void close() => _client.close();
}

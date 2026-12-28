import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;

class ApiException implements Exception {
  const ApiException({
    required this.statusCode,
    required this.message,
    this.details,
  });

  final int statusCode;
  final String message;
  final dynamic details;

  @override
  String toString() => 'ApiException($statusCode): $message';
}

class ApiClient {
  ApiClient({
    String? baseUrl,
    http.Client? httpClient,
    this.tokenProvider,
    this.timeout = const Duration(seconds: 120),
  })  : baseUrl = baseUrl ?? resolveDefaultBaseUrl(),
        _httpClient = httpClient ?? http.Client();

  static const String _configuredApiUrl = String.fromEnvironment(
    'MENTRA_API_URL',
    defaultValue: '',
  );

  static String resolveDefaultBaseUrl() {
    if (_configuredApiUrl.isNotEmpty) {
      return _configuredApiUrl.endsWith('/')
          ? _configuredApiUrl.substring(0, _configuredApiUrl.length - 1)
          : _configuredApiUrl;
    }
    if (kIsWeb) {
      final host = Uri.base.host;
      if (Uri.base.scheme == 'http' &&
          (host == 'localhost' || host == '127.0.0.1')) {
        return 'http://127.0.0.1:8000';
      }
      // On HTTPS deployments (e.g. Vercel), use the same-origin serverless API
      // mounted at /api/v1/* unless MENTRA_API_URL overrides it.
      if (Uri.base.scheme == 'https' && host.isNotEmpty) {
        return Uri.base.origin;
      }
      return '';
    }
    return 'http://127.0.0.1:8000';
  }

  final String baseUrl;
  final http.Client _httpClient;
  final Future<String?> Function()? tokenProvider;
  final Duration timeout;

  Future<String?> _resolveToken(String? explicitToken) async {
    if (explicitToken != null && explicitToken.isNotEmpty) {
      return explicitToken;
    }
    final provider = tokenProvider;
    if (provider != null) {
      return await provider();
    }
    return null;
  }

  Future<dynamic> get(
    String path, {
    String? token,
    Map<String, String>? queryParams,
  }) async {
    final effectiveToken = await _resolveToken(token);
    final uri = _buildUri(path, queryParams);
    return _sendRequest(() => _httpClient.get(
          uri,
          headers: _buildHeaders(token: effectiveToken),
        ));
  }

  Future<dynamic> post(
    String path, {
    Map<String, dynamic>? body,
    String? token,
  }) async {
    final effectiveToken = await _resolveToken(token);
    final uri = _buildUri(path);
    return _sendRequest(() => _httpClient.post(
          uri,
          headers: _buildHeaders(token: effectiveToken),
          body: body != null ? jsonEncode(body) : null,
        ));
  }

  Future<dynamic> put(
    String path, {
    Map<String, dynamic>? body,
    String? token,
  }) async {
    final effectiveToken = await _resolveToken(token);
    final uri = _buildUri(path);
    return _sendRequest(() => _httpClient.put(
          uri,
          headers: _buildHeaders(token: effectiveToken),
          body: body != null ? jsonEncode(body) : null,
        ));
  }

  Future<dynamic> patch(
    String path, {
    Map<String, dynamic>? body,
    String? token,
  }) async {
    final effectiveToken = await _resolveToken(token);
    final uri = _buildUri(path);
    return _sendRequest(() => _httpClient.patch(
          uri,
          headers: _buildHeaders(token: effectiveToken),
          body: body != null ? jsonEncode(body) : null,
        ));
  }

  Future<dynamic> delete(
    String path, {
    String? token,
  }) async {
    final effectiveToken = await _resolveToken(token);
    final uri = _buildUri(path);
    return _sendRequest(() => _httpClient.delete(
          uri,
          headers: _buildHeaders(token: effectiveToken),
        ));
  }

  Stream<String> postStream(
    String path, {
    Map<String, dynamic>? body,
    String? token,
  }) async* {
    if (baseUrl.isEmpty) {
      throw const ApiException(
        statusCode: 503,
        message: 'Could not connect to Mentra server. Running in offline mode.',
      );
    }
    final effectiveToken = await _resolveToken(token);
    final uri = _buildUri(path);
    final request = http.Request('POST', uri);
    final headers = _buildHeaders(token: effectiveToken);
    headers['Accept'] = 'text/event-stream, application/json, */*';
    request.headers.addAll(headers);
    if (body != null) {
      request.body = jsonEncode(body);
    }
    final streamedResponse = await _httpClient.send(request);
    if (streamedResponse.statusCode >= 400) {
      final errBody = await streamedResponse.stream.bytesToString();
      throw ApiException(
        statusCode: streamedResponse.statusCode,
        message: 'Streaming failed ($errBody)',
      );
    }
    yield* streamedResponse.stream.transform(utf8.decoder);
  }

  Future<dynamic> _sendRequest(Future<http.Response> Function() requestFn) async {
    if (baseUrl.isEmpty) {
      throw const ApiException(
        statusCode: 503,
        message: 'Could not connect to Mentra server. Running in offline mode.',
      );
    }
    try {
      final response = await requestFn().timeout(timeout);
      return _handleResponse(response);
    } on TimeoutException {
      throw const ApiException(
        statusCode: 408,
        message: 'Request timed out. Please check your internet connection.',
      );
    } on SocketException {
      throw const ApiException(
        statusCode: 503,
        message: 'Could not connect to Mentra server. Please ensure the backend is running.',
      );
    } on ApiException {
      rethrow;
    } catch (e) {
      throw ApiException(
        statusCode: 500,
        message: 'Unexpected network error: $e',
      );
    }
  }

  Uri _buildUri(String path, [Map<String, String>? queryParams]) {
    final cleanBase = baseUrl.endsWith('/')
        ? baseUrl.substring(0, baseUrl.length - 1)
        : baseUrl;
    final cleanPath = path.startsWith('/') ? path : '/$path';
    final urlString = '$cleanBase$cleanPath';
    final uri = Uri.parse(urlString);

    if (queryParams != null && queryParams.isNotEmpty) {
      return uri.replace(queryParameters: queryParams);
    }
    return uri;
  }

  Map<String, String> _buildHeaders({String? token}) {
    final headers = <String, String>{
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    };
    if (token != null && token.isNotEmpty) {
      headers['Authorization'] = 'Bearer $token';
    }
    return headers;
  }

  dynamic _handleResponse(http.Response response) {
    dynamic decodedBody;
    try {
      if (response.body.isNotEmpty) {
        decodedBody = jsonDecode(response.body);
      }
    } catch (_) {
      decodedBody = response.body;
    }

    if (response.statusCode >= 200 && response.statusCode < 300) {
      return decodedBody;
    }

    String message = 'An unexpected error occurred.';
    if (decodedBody is Map<String, dynamic>) {
      if (decodedBody.containsKey('detail')) {
        final detail = decodedBody['detail'];
        if (detail is String) {
          message = detail;
        } else if (detail is List && detail.isNotEmpty) {
          final firstError = detail.first;
          if (firstError is Map && firstError.containsKey('msg')) {
            message = _formatValidationMessage(firstError);
          }
        }
      } else if (decodedBody.containsKey('message')) {
        message = decodedBody['message'].toString();
      }
    }

    throw ApiException(
      statusCode: response.statusCode,
      message: message,
      details: decodedBody,
    );
  }

  String _formatValidationMessage(Map<dynamic, dynamic> err) {
    String msg = err['msg']?.toString() ?? 'Invalid input.';
    if (msg.startsWith('Value error, ')) {
      msg = msg.substring('Value error, '.length);
    }

    final loc = err['loc'];
    String field = '';
    if (loc is List && loc.isNotEmpty && loc.last != 'body') {
      final raw = loc.last.toString().replaceAll('_', ' ');
      if (raw.isNotEmpty) {
        field = raw[0].toUpperCase() + raw.substring(1);
      }
    }

    if (field.isNotEmpty && msg.startsWith('String should have ')) {
      msg = '$field must have ${msg.substring('String should have '.length)}';
      if (!msg.endsWith('.')) msg = '$msg.';
    } else if (field.isNotEmpty && msg.startsWith('String ')) {
      msg = '$field ${msg.substring('String '.length)}';
      if (!msg.endsWith('.')) msg = '$msg.';
    } else if (msg == 'Field required' && field.isNotEmpty) {
      msg = '$field is required.';
    }

    return msg;
  }
}

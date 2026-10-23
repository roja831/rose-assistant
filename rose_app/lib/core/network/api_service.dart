import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show kDebugMode, debugPrint;
import '../constants/app_constants.dart';
import '../storage/secure_storage.dart';

class ApiService {
  static ApiService? _instance;
  late final Dio _dio;
  final _storage = AppSecureStorage.instance;

  ApiService._() {
    // Helpful during development: print the resolved backend URL so it's
    // obvious which endpoint the app is talking to.
    if (kDebugMode) {
      debugPrint('🌹 ROSE API base URL → ${ApiConstants.baseUrl}');
    }
    _dio = Dio(BaseOptions(
      baseUrl: ApiConstants.baseUrl,
      connectTimeout: const Duration(seconds: 30),
      receiveTimeout: const Duration(seconds: 60),
      headers: {'Content-Type': 'application/json'},
    ));

    _dio.interceptors.add(InterceptorsWrapper(
      onRequest: (options, handler) async {
        final token = await _storage.read(key: StorageKeys.authToken);
        if (token != null) {
          options.headers['Authorization'] = 'Bearer $token';
        }
        handler.next(options);
      },
      onError: (error, handler) async {
        if (error.response?.statusCode == 401) {
          final refreshed = await _refreshToken();
          if (refreshed) {
            final token = await _storage.read(key: StorageKeys.authToken);
            error.requestOptions.headers['Authorization'] = 'Bearer $token';
            final response = await _dio.fetch(error.requestOptions);
            return handler.resolve(response);
          }
        }
        handler.next(error);
      },
    ));
  }

  static ApiService get instance => _instance ??= ApiService._();

  static void updateBaseUrl(String newUrl) {
    ApiConstants.customBaseUrl = newUrl;
    if (_instance != null) {
      _instance!._dio.options.baseUrl = newUrl;
    }
  }

  Future<bool> _refreshToken() async {
    try {
      final refresh = await _storage.read(key: StorageKeys.refreshToken);
      if (refresh == null) return false;
      final res = await _dio.post(
        ApiConstants.refreshToken,
        data: {'refresh_token': refresh},
      );
      await _storage.write(key: StorageKeys.authToken, value: res.data['access_token']);
      return true;
    } catch (_) {
      return false;
    }
  }

  Future<Response> get(String path, {Map<String, dynamic>? queryParams, CancelToken? cancelToken}) =>
      _dio.get(path, queryParameters: queryParams, cancelToken: cancelToken);

  Future<Response> post(String path, {dynamic data, FormData? formData, CancelToken? cancelToken, Options? options}) =>
      _dio.post(path, data: formData ?? data, cancelToken: cancelToken, options: options);

  Future<Response> put(String path, {dynamic data}) =>
      _dio.put(path, data: data);

  Future<Response> delete(String path) => _dio.delete(path);

  Future<Response> patch(String path, {dynamic data}) =>
      _dio.patch(path, data: data);

  /// Streaming POST that parses a Server-Sent Events response into a stream
  /// of decoded JSON maps. Cancelling the [cancelToken] tears down the
  /// underlying HTTP connection (used for voice-call barge-in).
  Stream<Map<String, dynamic>> streamPost(
    String path, {
    required Map<String, dynamic> data,
    CancelToken? cancelToken,
  }) async* {
    final token = await _storage.read(key: StorageKeys.authToken);
    final resp = await _dio.post<ResponseBody>(
      path,
      data: data,
      cancelToken: cancelToken,
      options: Options(
        responseType: ResponseType.stream,
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'text/event-stream',
          if (token != null) 'Authorization': 'Bearer $token',
        },
        receiveTimeout: const Duration(seconds: 120),
      ),
    );

    final body = resp.data;
    if (body == null) return;

    // `.cast<List<int>>()` (NOT `as Stream<List<int>>`): Dart's runtime generic
    // check on `Stream.transform` is invariant for StreamTransformer, so an
    // upcast via `as` still leaves the receiver's Uint8List runtime type in
    // place and `utf8.decoder` fails its subtype check. `cast` wraps the
    // stream so the decode transformer matches exactly.
    await for (final line in body.stream
        .cast<List<int>>()
        .transform(utf8.decoder)
        .transform(const LineSplitter())) {
      final trimmed = line.trim();
      if (trimmed.isEmpty || !trimmed.startsWith('data:')) continue;
      final payload = trimmed.substring(5).trim();
      if (payload.isEmpty) continue;
      try {
        yield jsonDecode(payload) as Map<String, dynamic>;
      } catch (_) {
        // Ignore keep-alive comments or malformed events.
      }
    }
  }
}

import 'package:flutter/services.dart';

import '../utils/debug_logger.dart';

/// AppControlService
/// 
/// Interacts with the native Android `RoseAppControlHelper` via the
/// `rose/appcontrol` MethodChannel.
class AppControlService {
  static const _channel = MethodChannel('rose/appcontrol');

  /// Dispatch a tool-call from the backend directly to Android intents.
  static Future<String> dispatch(Map<String, dynamic> params) async {
    try {
      final String result = await _channel.invokeMethod('dispatch', params);
      log.sys('AppControl dispatch result: $result');
      return result;
    } on PlatformException catch (e) {
      log.err('AppControl dispatch error: ${e.message}');
      return 'Failed to execute app control command.';
    }
  }

  /// Manually open an app by name.
  static Future<String> openApp(String appName) async {
    try {
      return await _channel.invokeMethod('openApp', {'app': appName});
    } on PlatformException catch (e) {
      return 'Failed to open $appName: ${e.message}';
    }
  }

  /// Search and play content inside a supported app (YouTube, Spotify).
  static Future<String> searchPlay(String appName, String query) async {
    try {
      return await _channel.invokeMethod('searchPlay', {
        'app': appName,
        'query': query,
      });
    } on PlatformException catch (e) {
      return 'Failed to search on $appName: ${e.message}';
    }
  }
}

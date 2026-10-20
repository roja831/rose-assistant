import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Resilient storage wrapper.
///
/// `flutter_secure_storage` on Android throws a `PlatformException` when the
/// device has no lock-screen PIN/pattern configured (common on MIUI/Xiaomi and
/// other custom ROMs). That exception used to make login/register fail even
/// after a successful backend call. This wrapper transparently falls back to
/// `SharedPreferences` when the secure backend is unavailable.
class AppSecureStorage {
  AppSecureStorage._();
  static final AppSecureStorage instance = AppSecureStorage._();

  static const String _fallbackPrefix = 'rose_storage_';
  final FlutterSecureStorage _secure = const FlutterSecureStorage();

  Future<String?> read({required String key}) async {
    try {
      return await _secure.read(key: key);
    } catch (_) {
      final prefs = await SharedPreferences.getInstance();
      return prefs.getString(_fallbackPrefix + key);
    }
  }

  Future<void> write({required String key, required String value}) async {
    try {
      await _secure.write(key: key, value: value);
    } catch (_) {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_fallbackPrefix + key, value);
    }
  }

  Future<void> delete({required String key}) async {
    try {
      await _secure.delete(key: key);
    } catch (_) {}
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_fallbackPrefix + key);
  }

  Future<void> deleteAll() async {
    try {
      await _secure.deleteAll();
    } catch (_) {}
    final prefs = await SharedPreferences.getInstance();
    final keys = prefs
        .getKeys()
        .where((k) => k.startsWith(_fallbackPrefix))
        .toList();
    for (final k in keys) {
      await prefs.remove(k);
    }
  }
}
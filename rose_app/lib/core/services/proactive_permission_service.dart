import 'package:permission_handler/permission_handler.dart' as ph;
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import '../network/api_service.dart';

enum ProactivePermission {
  notificationListener,
  location,
  contacts,
  phone,
  sms,
  microphone,
  storage,
}

extension ProactivePermissionExtension on ProactivePermission {
  String get value {
    switch (this) {
      case ProactivePermission.notificationListener:
        return 'notification_listener';
      case ProactivePermission.location:
        return 'location';
      case ProactivePermission.contacts:
        return 'contacts';
      case ProactivePermission.phone:
        return 'phone';
      case ProactivePermission.sms:
        return 'sms';
      case ProactivePermission.microphone:
        return 'microphone';
      case ProactivePermission.storage:
        return 'storage';
    }
  }

  String get displayName {
    switch (this) {
      case ProactivePermission.notificationListener:
        return 'Notification Access';
      case ProactivePermission.location:
        return 'Location';
      case ProactivePermission.contacts:
        return 'Contacts';
      case ProactivePermission.phone:
        return 'Phone';
      case ProactivePermission.sms:
        return 'SMS';
      case ProactivePermission.microphone:
        return 'Microphone';
      case ProactivePermission.storage:
        return 'Storage';
    }
  }

  String get description {
    switch (this) {
      case ProactivePermission.notificationListener:
        return 'Monitor notifications from apps like Gmail, WhatsApp';
      case ProactivePermission.location:
        return 'Share your live location with contacts';
      case ProactivePermission.contacts:
        return 'Find contacts by name for calling/messaging';
      case ProactivePermission.phone:
        return 'Make phone calls directly';
      case ProactivePermission.sms:
        return 'Send SMS messages';
      case ProactivePermission.microphone:
        return 'Record audio for voice commands';
      case ProactivePermission.storage:
        return 'Store and access files';
    }
  }

  ph.Permission get permission {
    switch (this) {
      case ProactivePermission.notificationListener:
        return ph.Permission.notification;
      case ProactivePermission.location:
        return ph.Permission.location;
      case ProactivePermission.contacts:
        return ph.Permission.contacts;
      case ProactivePermission.phone:
        return ph.Permission.phone;
      case ProactivePermission.sms:
        return ph.Permission.sms;
      case ProactivePermission.microphone:
        return ph.Permission.microphone;
      case ProactivePermission.storage:
        return ph.Permission.storage;
    }
  }

  bool get requiresSpecialPermission {
    return this == ProactivePermission.notificationListener;
  }
}

class ProactivePermissionService {
  static final ProactivePermissionService instance = ProactivePermissionService._();
  ProactivePermissionService._();

  final Map<ProactivePermission, ph.PermissionStatus> _cache = {};

  Future<bool> checkPermission(ProactivePermission proactivePerm) async {
    try {
      final status = await proactivePerm.permission.status;
      _cache[proactivePerm] = status;
      return status.isGranted;
    } catch (e) {
      debugPrint('Error checking permission ${proactivePerm.value}: $e');
      return false;
    }
  }

  Future<bool> requestPermission(ProactivePermission proactivePerm) async {
    try {
      final status = await proactivePerm.permission.request();
      _cache[proactivePerm] = status;

      if (status.isGranted) {
        _syncPermissionToBackend(proactivePerm.value, true);
      }

      return status.isGranted;
    } catch (e) {
      debugPrint('Error requesting permission ${proactivePerm.value}: $e');
      return false;
    }
  }

  Future<bool> requestMultiple(List<ProactivePermission> permissions) async {
    final results = await Future.wait(
      permissions.map((p) => requestPermission(p)),
    );
    return results.every((granted) => granted);
  }

  Future<ph.PermissionStatus> getPermissionStatus(ProactivePermission proactivePerm) async {
    try {
      final status = await proactivePerm.permission.status;
      _cache[proactivePerm] = status;
      return status;
    } catch (e) {
      debugPrint('Error getting permission status ${proactivePerm.value}: $e');
      return ph.PermissionStatus.denied;
    }
  }

  Future<bool> hasPermission(ProactivePermission proactivePerm) async {
    if (_cache.containsKey(proactivePerm)) {
      return _cache[proactivePerm]!.isGranted;
    }
    return checkPermission(proactivePerm);
  }

  Future<bool> isPermanentlyDenied(ProactivePermission proactivePerm) async {
    final status = await proactivePerm.permission.status;
    return status.isPermanentlyDenied;
  }

  Future<void> openSettings() async {
    await openAppSettings();
  }

  Future<Map<ProactivePermission, bool>> checkAllPermissions(
    List<ProactivePermission> permissions,
  ) async {
    final results = <ProactivePermission, bool>{};
    for (final perm in permissions) {
      results[perm] = await hasPermission(perm);
    }
    return results;
  }

  Future<List<ProactivePermission>> getMissingPermissions(
    List<ProactivePermission> permissions,
  ) async {
    final missing = <ProactivePermission>[];
    for (final perm in permissions) {
      if (!await hasPermission(perm)) {
        missing.add(perm);
      }
    }
    return missing;
  }

  Future<void> openAppSettings() async {
    // Calls permission_handler's top-level openAppSettings (NOT this method —
    // that would recurse forever). Uses the `ph.` prefix to disambiguate.
    await ph.openAppSettings();
  }

  /// Opens Android's "Special app access > Notification access" screen so the
  /// user can enable ROSE's NotificationListenerService. Returns before the user
  /// acts; call [checkPermission] again afterwards to confirm.
  Future<void> openNotificationAccessSettings() async {
    try {
      const channel = MethodChannel('rose/audio');
      await channel.invokeMethod('openNotificationAccessSettings');
    } catch (e) {
      debugPrint('Error opening notification access settings: $e');
    }
  }

  /// Opens Android's Accessibility settings so the user can enable "ROSE
  /// Auto-Send". Required for the automatic WhatsApp Send-tap.
  Future<void> openAccessibilitySettings() async {
    try {
      const channel = MethodChannel('rose/audio');
      await channel.invokeMethod('openAccessibilitySettings');
    } catch (e) {
      debugPrint('Error opening accessibility settings: $e');
    }
  }

  /// True if ROSE's Accessibility service ("ROSE Auto-Send") is currently
  /// enabled on the device.
  Future<bool> isAccessibilityEnabled() async {
    try {
      const channel = MethodChannel('rose/audio');
      final result = await channel.invokeMethod<bool>('isAccessibilityEnabled');
      return result ?? false;
    } catch (e) {
      debugPrint('Error checking accessibility: $e');
      return false;
    }
  }

  void clearCache() {
    _cache.clear();
  }

  Future<void> _syncPermissionToBackend(String permissionType, bool granted) async {
    try {
      await ApiService.instance.post(
        '/api/proactive/permissions/$permissionType',
        data: {'granted': granted},
      );
    } catch (e) {
      debugPrint('Failed to sync permission to backend: $e');
    }
  }
}

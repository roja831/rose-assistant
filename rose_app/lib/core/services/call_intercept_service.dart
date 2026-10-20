import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Which incoming-call handling mode is armed.
enum RoseCallMode { off, busy, driving }

/// Manages the **Busy Mode** state.
///
/// When armed, ROSE intercepts incoming calls via the rose/audio MethodChannel:
///   - auto-answers the call on speakerphone
///   - speaks [busyReply] into the call so the CALLER hears it
///   - hangs up once the message has been spoken
///   - posts a summary to the backend so it appears in chat
///
/// The reply is user-configurable ("tell them I'll call back after 6") and is
/// persisted, so it survives app restarts.
class CallInterceptService {
  static final CallInterceptService instance = CallInterceptService._();
  CallInterceptService._();

  static const _channel = MethodChannel('rose/audio');

  static const _kMode = 'rose_call_mode';
  static const _kReply = 'rose_busy_reply';
  static const _kActivity = 'rose_busy_activity';

  /// Spoken to the caller when the user has not written their own message.
  static const defaultBusyReply =
      'I am busy right now. I will call you back shortly.';

  RoseCallMode _mode = RoseCallMode.off;
  String _busyReply = defaultBusyReply;
  String _activity = 'busy';
  bool _loaded = false;

  RoseCallMode get mode => _mode;

  /// Kept for backward compatibility with earlier driving-mode call sites.
  bool get isDrivingModeActive => _mode == RoseCallMode.driving;

  /// True whenever interception of any kind is armed.
  bool get isBusyModeActive => _mode != RoseCallMode.off;

  /// The exact words the caller will hear.
  String get busyReply => _busyReply;
  String get activity => _activity;
  String get autoReplyMessage => _busyReply;

  /// Restore the persisted mode/reply once per app run.
  Future<void> ensureLoaded() async {
    if (_loaded) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      final raw = prefs.getString(_kMode) ?? 'off';
      _mode = RoseCallMode.values.firstWhere(
        (m) => m.name == raw,
        orElse: () => RoseCallMode.off,
      );
      final reply = prefs.getString(_kReply);
      if (reply != null && reply.trim().isNotEmpty) _busyReply = reply.trim();
      _activity = prefs.getString(_kActivity) ?? 'busy';
    } catch (e) {
      debugPrint('[CallIntercept] prefs load failed: $e');
    }
    _loaded = true;
  }

  /// Save a custom message for callers. Returns the stored text.
  Future<String> setBusyReply(String reply) async {
    final clean = reply.trim();
    _busyReply = clean.isEmpty ? defaultBusyReply : clean;
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_kReply, _busyReply);
    } catch (e) {
      debugPrint('[CallIntercept] Could not save reply: $e');
    }
    // Push the new text to native right away so an armed mode uses it.
    if (_mode != RoseCallMode.off) {
      await _pushToNative();
    }
    return _busyReply;
  }

  /// Arm interception. [reply] overrides the stored message, [activity] is a
  /// free-text reason ("in a meeting") used for the call summary.
  Future<bool> activateBusy({String? reply, String? activity}) async {
    final granted = await _ensurePhonePermission();
    if (!granted) {
      debugPrint('[CallIntercept] Phone permission denied — Busy Mode not armed.');
      return false;
    }
    if (reply != null && reply.trim().isNotEmpty) {
      _busyReply = reply.trim();
      try {
        final prefs = await SharedPreferences.getInstance();
        await prefs.setString(_kReply, _busyReply);
      } catch (_) {}
    }
    if (activity != null && activity.trim().isNotEmpty) {
      _activity = activity.trim();
    }
    _mode = RoseCallMode.busy;
    await _persistMode();
    await _pushToNative();
    debugPrint('[CallIntercept] BUSY mode armed. Callers hear: "$_busyReply"');
    return true;
  }

  /// Legacy driving-mode entry point (kept so existing callers keep working).
  Future<void> activate({String? autoReply}) async {
    final granted = await _ensurePhonePermission();
    if (!granted) return;
    if (autoReply != null && autoReply.trim().isNotEmpty) {
      _busyReply = autoReply.trim();
    }
    _mode = RoseCallMode.driving;
    await _persistMode();
    await _pushToNative();
    debugPrint('[CallIntercept] DRIVING mode armed: "$_busyReply"');
  }

  Future<void> deactivate() async {
    _mode = RoseCallMode.off;
    await _persistMode();
    try {
      await _channel.invokeMethod('setBusyMode', {'active': false});
      await _channel.invokeMethod('setDrivingMode', {'active': false});
    } catch (e) {
      debugPrint('[CallIntercept] Could not clear native mode: $e');
    }
    debugPrint('[CallIntercept] Call interception OFF.');
  }

  Future<void> interceptIncomingCall({String? callerNumber}) async {
    if (_mode == RoseCallMode.off) return;
    debugPrint('[CallIntercept] Intercepting call from $callerNumber');
    try {
      await _channel.invokeMethod('interceptCallAndReply', {
        'auto_reply': _busyReply,
        'speakerphone': true,
      });
    } catch (e) {
      debugPrint('[CallIntercept] interceptCallAndReply failed: $e');
    }
  }

  // ── internals ────────────────────────────────────────────────────────────

  Future<bool> _ensurePhonePermission() async {
    final statuses = await [Permission.phone].request();
    final ok = statuses[Permission.phone] == PermissionStatus.granted;
    if (!ok) debugPrint('[CallIntercept] Phone permissions not granted.');
    return ok;
  }

  Future<void> _persistMode() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_kMode, _mode.name);
      await prefs.setString(_kReply, _busyReply);
      await prefs.setString(_kActivity, _activity);
    } catch (e) {
      debugPrint('[CallIntercept] Could not persist mode: $e');
    }
  }

  Future<void> _pushToNative() async {
    try {
      // Both native switches are written: RoseCallReceiver reads both flags, so
      // clearing the unused one avoids a stale flag keeping interception alive.
      await _channel.invokeMethod('setBusyMode', {
        'active': _mode == RoseCallMode.busy,
        'auto_reply': _busyReply,
        'activity': _activity,
      });
      await _channel.invokeMethod('setDrivingMode', {
        'active': _mode == RoseCallMode.driving,
        'auto_reply': _busyReply,
      });
    } catch (e) {
      debugPrint('[CallIntercept] Native sync failed: $e');
    }
  }
}

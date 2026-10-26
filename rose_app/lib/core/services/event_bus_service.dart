import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart' show debugPrint;
import 'package:flutter/widgets.dart' show WidgetsBinding, AppLifecycleState;
import 'package:flutter_callkit_incoming/flutter_callkit_incoming.dart';
import 'package:flutter_callkit_incoming/entities/call_kit_params.dart';
import 'package:flutter_callkit_incoming/entities/android_params.dart';
import 'package:flutter_callkit_incoming/entities/ios_params.dart';
import 'package:flutter_callkit_incoming/entities/notification_params.dart';
import 'package:uuid/uuid.dart';
import 'package:web_socket_channel/web_socket_channel.dart';
import 'notification_service.dart';

import '../constants/app_constants.dart';
import '../storage/secure_storage.dart';
import '../../features/chat/providers/chat_provider.dart';

/// Streams `proactive_action` websocket events from the backend to any UI
/// surface that needs to react (permission flow, proactive action card).
class ProactiveEventBus {
  ProactiveEventBus._();
  static final ProactiveEventBus instance = ProactiveEventBus._();

  final _controller = StreamController<Map<String, dynamic>>.broadcast();
  Stream<Map<String, dynamic>> get stream => _controller.stream;

  void emit(Map<String, dynamic> event) => _controller.add(event);
}

class EventBusService {
  static final EventBusService _instance = EventBusService._internal();
  factory EventBusService() => _instance;
  EventBusService._internal();

  WebSocketChannel? _channel;
  bool _isConnecting = false;

  /// Reconnect backoff. Starts small so a quick backend restart is picked up
  /// fast, then grows so a long outage does not spin the radio.
  static const _minRetry = Duration(seconds: 2);
  static const _maxRetry = Duration(seconds: 30);
  Duration _retryDelay = _minRetry;
  Timer? _reconnectTimer;

  void init() {
    if (_isConnecting) return;
    _isConnecting = true;
    _connect();
  }

  Future<void> _connect() async {
    // The backend requires a valid JWT on /ws/events; requests without it
    // are rejected with close code 1008. Before login there is no token, so
    // do NOT open a connection (the backend would reject us and we would
    // retry forever). Just re-check the storage on the next cycle — once a
    // token exists (after login) the connection is established automatically.
    final token = await AppSecureStorage.instance.read(key: StorageKeys.authToken);
    if (token == null || token.isEmpty) {
      _isConnecting = false;
      _scheduleReconnect();
      return;
    }

    final wsUrl = ApiConstants.baseUrl.replaceFirst('http', 'ws');
    final uri = Uri.parse('$wsUrl/ws/events').replace(
      queryParameters: {'token': token},
    );

    try {
      _channel?.sink.close();
    } catch (_) {}

    // ── Connection setup (order matters) ─────────────────────────────────
    // `WebSocketChannel.connect` is LAZY in web_socket_channel 3.x: a refused
    // connection does NOT throw here — the same failure is delivered twice, on
    // `channel.ready` AND on `channel.stream`. Any one of them left without a
    // handler is reported as an UNHANDLED exception ("Unhandled Exception:
    // WebSocketChannelException" in red, once per retry) even though an
    // onError exists on the other half. Verified with tool/_ws_probe.dart:
    //   subscribe-only  -> 1 unhandled per attempt
    //   ready-only      -> can still leak
    //   this order      -> 0 unhandled
    // So: subscribe FIRST, then await `ready`, coordinating via `handled`.
    final channel = WebSocketChannel.connect(uri);
    var handled = false;

    channel.stream.listen((message) {
      _isConnecting = false;
      try {
        final data = jsonDecode(message);
        if (data['type'] == 'incoming_call') {
          // The backend may wrap the payload in `data['payload']` or send it flat.
          final payload = (data['payload'] as Map<String, dynamic>?) ?? data;
          final autoOpen = payload['auto_open_voice'] == true;
          final channel = payload['channel'] as String?;
          final title = payload['title'] ?? 'ROSE Reminder';
          final isBriefing = payload['briefing'] == true;
          final rawCallType = payload['call_type'] as String?;
          final callType = (rawCallType == 'voice_call' || rawCallType == 'proactive_call')
              ? 'voice_call'
              : (rawCallType == 'check_in' || isBriefing)
                  ? 'check_in'
                  : 'reminder';
          final itemId = (payload['item_id'] ??
              payload['task_id'] ??
              payload['med_id'] ??
              payload['medication_id'] ??
              payload['event_id'] ??
              payload['bill_id'] ??
              payload['reminder_id']) as String?;

          if (autoOpen) {
            // Tell main.dart to OPEN the checklist call screen automatically.
            ProactiveEventBus.instance.emit({
              'type': 'voice_call_request',
              'briefing': isBriefing,
              'call_type': callType,
              'item_id': itemId,
              'title': title,
            });
          } else if (channel == 'notification' || channel == 'text') {
            // Treat 'text' as a standard push notification
            NotificationService().showStandardNotification(
              DateTime.now().millisecond,
              'Reminder',
              title,
              payload: 'reminder',
            );
          } else if (channel == 'call') {
            final isForeground =
                WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
            if (isForeground) {
              // App is open and in foreground: show clean Flutter in-app incoming call screen
              ProactiveEventBus.instance.emit({
                'type': 'flutter_incoming_call',
                'title': title,
                'briefing': isBriefing,
                'call_type': callType,
                'item_id': itemId,
              });
            } else {
              // App is backgrounded or screen locked: trigger system CallKit incoming call
              showIncomingCall(
                title,
                callType: callType,
                isBriefing: isBriefing,
                itemId: itemId,
              );
            }
          } else {
            // 'both' or default: trigger push notification
            NotificationService().showStandardNotification(
              DateTime.now().millisecond,
              'Reminder',
              title,
              payload: 'reminder',
            );
            final isForeground =
                WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
            if (isForeground) {
              ProactiveEventBus.instance.emit({
                'type': 'flutter_incoming_call',
                'title': title,
                'briefing': isBriefing,
                'call_type': callType,
                'item_id': itemId,
              });
            } else {
              showIncomingCall(
                title,
                callType: callType,
                isBriefing: isBriefing,
                itemId: itemId,
              );
            }
          }
        } else if (data['type'] == 'extraction_complete') {
          // Emit the top-level intent (if present)
          final intent = data['intent'] as String?;
          if (intent != null && intent.isNotEmpty) {
            ChatIntentBroadcaster.instance.emit(intent);
          }
          // Also emit every category from the items list so ALL module screens
          // can independently refresh (task page, medication page, bill page…).
          final items = data['items'] as List<dynamic>?;
          if (items != null) {
            final emitted = <String>{if (intent != null) intent};
            for (final item in items) {
              final cat = (item as Map<String, dynamic>?)?['category'] as String?;
              if (cat != null && cat.isNotEmpty && !emitted.contains(cat)) {
                ChatIntentBroadcaster.instance.emit(cat);
                emitted.add(cat);
              }
            }
          }
          // If bank SMS auto-saved an expense, also emit expense intent
          // so the expenses screen and ExtractionBanner refresh.
          if (data['source'] == 'bank_sms') {
            ProactiveEventBus.instance.emit({
              'type': 'bank_sms_expense',
              'amount': data['amount'],
              'merchant': data['merchant'],
              'balance': data['balance'],
            });
          }

        } else if (data['type'] == 'ai_call_summary') {
          // An AI relay call just ended — notify so the chat screen refreshes.
          ProactiveEventBus.instance.emit(data);
          // Also emit extraction intent so any listening provider can refresh.
          ChatIntentBroadcaster.instance.emit('expense');
        } else if (data['type'] == 'proactive_action') {
          // The AI parsed a proactive command ("watch emails for NBTL and call
          // me", "send location to brother on WhatsApp") and created a rule.
          // Fire the on-device permission/action flow.
          ProactiveEventBus.instance.emit(data);
        } else if (data['type'] == 'email_assistant_update') {
          // Real email inbox sync completed or new email action logged
          ProactiveEventBus.instance.emit(data);
          ChatIntentBroadcaster.instance.emit('email_assistant');
        } else if (data['type'] == 'contact_updated') {
          // Backend updated or created a contact alias
          ProactiveEventBus.instance.emit(data);
          ChatIntentBroadcaster.instance.emit('contacts');
        } else if (data['type'] == 'proactive_scheduled_action') {
          // A delayed/scheduled proactive action ("send on WhatsApp in 3
          // minutes", "at 7pm on monday") just fired — execute it now.
          ProactiveEventBus.instance.emit(data);
        }
      } catch (e) {
        debugPrint('Error parsing event: $e');
      }
    }, onError: (e) {
      // Guarded by the same flag as the `ready` await below: the underlying
      // failure is delivered on BOTH halves, so without this the log would
      // print twice and two reconnects would be queued per outage.
      if (handled) return;
      handled = true;
      debugPrint('Event bus lost connection ($e) — retrying');
      _scheduleReconnect();
    }, onDone: () {
      if (handled) return;
      handled = true;
      debugPrint('Event bus disconnected — retrying');
      _scheduleReconnect();
    }, cancelOnError: true);

    try {
      await channel.ready.timeout(const Duration(seconds: 10));
    } catch (e) {
      // Expected whenever the backend is not up yet — a calm one-liner and a
      // backoff, never a crash.
      if (!handled) {
        handled = true;
        debugPrint(
          'Event bus offline (${ApiConstants.baseUrl} not reachable) — '
          'retrying in ${_retryDelay.inSeconds}s',
        );
      }
      try {
        await channel.sink.close();
      } catch (_) {}
      _scheduleReconnect();
      return;
    }

    _channel = channel;
    // Connected: reset the backoff so the next outage recovers quickly.
    _retryDelay = _minRetry;
    _isConnecting = false;
  }

  void _scheduleReconnect() {
    _isConnecting = false;
    // Cancel any pending attempt so reconnects can never stack up (the old code
    // queued a new 5s timer from every error AND every close).
    _reconnectTimer?.cancel();
    final delay = _retryDelay;
    _reconnectTimer = Timer(delay, init);
    // Grow the delay for the next failure, capped.
    final next = delay * 2;
    _retryDelay = next > _maxRetry ? _maxRetry : next;
  }

  // Tracks whether the most recently shown incoming call is a briefing call.
  // Read by the CallKit accept handler in main.dart.
  static bool _pendingCallIsBriefing = false;
  static bool get pendingCallIsBriefing {
    final v = _pendingCallIsBriefing;
    _pendingCallIsBriefing = false; // consume once
    return v;
  }

  Future<void> showIncomingCall(
    String title, {
    String callType = 'reminder',
    bool isBriefing = false,
    String? itemId,
  }) async {
    _pendingCallIsBriefing = isBriefing;
    final params = CallKitParams(
      id: const Uuid().v4(),
      nameCaller: isBriefing ? 'ROSE Daily Check-in' : 'ROSE AI',
      appName: 'ROSE',
      avatar: 'assets/images/logo.png', // App logo for incoming notification
      handle: title,
      type: 0,
      missedCallNotification: const NotificationParams(
        showNotification: true,
        isShowCallback: true,
        subtitle: 'Missed reminder',
        callbackText: 'Call back',
      ),
      extra: <String, dynamic>{
        'title': title,
        'call_type': (callType == 'check_in' || isBriefing) ? 'check_in' : 'reminder',
        'briefing': isBriefing,
        'item_id': itemId,
      },
      android: const AndroidParams(
        isCustomNotification: true,
        isShowLogo: false,
        ringtonePath: 'system_ringtone_default',
        backgroundColor: '#0955fa',
        actionColor: '#4CAF50',
        textAccept: 'Accept',
        textDecline: 'Decline',
      ),
      ios: const IOSParams(
        iconName: 'CallKitLogo',
        handleType: '',
        supportsVideo: false,
        maximumCallGroups: 2,
        maximumCallsPerCallGroup: 1,
        audioSessionMode: 'default',
        audioSessionActive: true,
        audioSessionPreferredSampleRate: 44100.0,
        audioSessionPreferredIOBufferDuration: 0.005,
        supportsDTMF: true,
        supportsHolding: true,
        supportsGrouping: false,
        supportsUngrouping: false,
        ringtonePath: 'system_ringtone_default',
      ),
    );
    await FlutterCallkitIncoming.showCallkitIncoming(params);
  }
}

import 'dart:async';
import 'package:flutter/services.dart';
import 'package:flutter/foundation.dart';
import 'proactive_rules_service.dart';
import 'proactive_messaging_service.dart';
import 'proactive_location_service.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'notification_service.dart';
import 'event_bus_service.dart';

class ProactiveNotificationService {
  static final ProactiveNotificationService instance = ProactiveNotificationService._();
  ProactiveNotificationService._();

  // Real-time notification pushes use an EventChannel (native -> Dart events).
  // The listener socket is bridged by MainActivity's RoseNotificationListenerService.
  static const _eventChannel = EventChannel('rose/notifications');

  bool _isListening = false;
  final _rulesService = ProactiveRulesService.instance;
  final _messagingService = ProactiveMessagingService.instance;
  final _locationService = ProactiveLocationService.instance;

  final _notificationController = StreamController<Map<String, dynamic>>.broadcast();
  StreamSubscription? _subscription;

  Function(Map<String, dynamic>)? onNotificationReceived;

  Stream<Map<String, dynamic>> get notificationStream => _notificationController.stream;

  Future<void> initialize() async {
    if (_isListening) return;

    try {
      _subscription = _eventChannel.receiveBroadcastStream().listen(
        (event) {
          if (event is Map) {
            final data = Map<String, dynamic>.from(event);
            _processNotification(data);
          }
        },
        onError: (error) {
          debugPrint('[ProactiveNotification] Stream error: $error');
        },
      );
      _isListening = true;
      debugPrint('[ProactiveNotification] Service initialized');
    } catch (e) {
      debugPrint('[ProactiveNotification] Initialization error: $e');
    }
  }

  Future<void> _processNotification(Map<String, dynamic> data) async {
    final title = data['title'] as String? ?? '';
    final text = data['text'] as String? ?? '';
    final app = data['app'] as String? ?? 'unknown';
    final sender = data['sender'] as String? ?? title; // SMS sender ID

    debugPrint('[ProactiveNotification] Processing: $app - $title');

    _notificationController.add(data);
    onNotificationReceived?.call(data);

    try {
      final matchedRules = await _rulesService.triggerNotification(
        app: app,
        title: title,
        text: text,
        sender: sender,
      );

      for (final rule in matchedRules) {
        await _executeRuleAction(rule);
      }
    } catch (e) {
      debugPrint('[ProactiveNotification] Error processing: $e');
    }
  }

  /// Execute an immediate proactive action right now (e.g. "send my location
  /// now", "call brother now") using the same device-channel logic as a
  /// notification-triggered rule. This is used when the AI creates a rule and
  /// the user grants the required permissions.
  String? _lastExecutedKey;
  DateTime? _lastExecutedAt;
  static const _dedupeWindow = Duration(seconds: 25);

  Future<void> executeNow({
    required String intentType,
    required String actionType,
    String? contact,
    String? message,
    String? ttsMessage,
    String? phone,
    bool? shareLocation,
  }) async {
    // Guard against a duplicated broadcast triggering two sends (the log showed
    // executeNow firing twice for one message).
    final key = '$intentType|$actionType|$contact|$message|$phone';
    final now = DateTime.now();
    if (_lastExecutedKey == key &&
        _lastExecutedAt != null &&
        now.difference(_lastExecutedAt!) < _dedupeWindow) {
      debugPrint('[ProactiveNotification] Skipped duplicate immediate action ($key)');
      return;
    }
    _lastExecutedKey = key;
    _lastExecutedAt = now;

    // Location sharing is opt-in: a plain "send hi to dona on WhatsApp" must
    // NOT leak the user's live location. Only intents that explicitly mean
    // "share where I am" (send_location / emergency_alert) default to true.
    final wantsLocation = shareLocation ??
        (intentType == 'send_location' || intentType == 'emergency_alert');

    try {
      final action = RuleAction(
        type: actionType,
        contact: contact,
        // Keep the resolved number on the action too; `_executeRuleAction`
        // prefers `action.phone` over the raw contact name.
        phone: phone ?? contact,
        message: message,
        ttsMessage: ttsMessage,
        shareLocation: wantsLocation,
      );
      final rule = MatchedRule(
        id: -1, // synthetic, immediate execution (no DB rule yet)
        intentType: intentType,
        actionType: actionType,
        action: action,
      );
      await _executeRuleAction(rule);
    } catch (e) {
      debugPrint('[ProactiveNotification] Immediate action error: $e');
    }
  }

  Future<void> _executeRuleAction(MatchedRule rule) async {
    debugPrint('[ProactiveNotification] Executing rule ${rule.id}: ${rule.actionType}');

    // Channel-agnostic actions (an on-device banner or spoken text) never need a
    // phone number, so they MUST be handled before the number validation below.
    // Previously they sat inside the same switch, meaning any `notify`/`tts`
    // rule without a contact was silently dropped by the early return.
    switch (rule.action.type) {
      case 'notify':
        debugPrint('[ProactiveNotification] Notify action: ${rule.action.message}');
        if (rule.action.message != null) {
          NotificationService().showStandardNotification(
            DateTime.now().millisecond,
            'ROSE Proactive',
            rule.action.message!,
            payload: 'proactive_notify',
          );
        }
        return;

      case 'tts':
        debugPrint('[ProactiveNotification] TTS action: ${rule.action.ttsMessage}');
        final spoken = rule.action.ttsMessage ?? rule.action.message;
        if (spoken != null) {
          final tts = FlutterTts();
          await tts.setVolume(1.0);
          await tts.speak(spoken);
        }
        return;
    }

    final phoneTarget = _phoneOrNull(rule.action.phone ?? rule.action.contact);
    if (phoneTarget == null) {
      if (rule.action.type == 'call' && rule.action.contact == null && rule.action.phone == null) {
        // "Call me now": ROSE calls the user via the custom Flutter incoming call screen.
        debugPrint('[ProactiveNotification] ROSE is calling the user directly via Flutter Call Screen.');
        ProactiveEventBus.instance.emit({
          'type': 'flutter_incoming_call',
          'title': rule.action.ttsMessage ?? rule.action.message ?? 'ROSE Calling',
          'briefing': false,
        });
        return;
      }
      debugPrint(
        '[ProactiveNotification] Skipped ${rule.actionType}: no valid phone '
        '(got "${rule.action.phone ?? rule.action.contact ?? 'null'}") — must ask for a number first.',
      );
      return;
    }

    switch (rule.action.type) {
      case 'call':
        final dialNumber = _formatForNormalCall(phoneTarget);
        await _messagingService.makePhoneCall(
          dialNumber,
          ttsMessage: rule.action.ttsMessage ?? rule.action.message,
        );
        break;

      case 'sms':
        await _messagingService.sendSMS(
          phoneTarget,
          message: rule.action.message,
        );
        break;

      case 'whatsapp_call':
      case 'whatsapp_video_call':
        await _messagingService.initiateWhatsAppCall(
          phoneTarget,
          video: rule.action.type == 'whatsapp_video_call',
        );
        break;

      case 'whatsapp':
        // Only attach the live location when the rule actually asks for it
        // (share_location / send_location / emergency_alert). A plain text
        // message must stay a plain text message.
        if (rule.action.shareLocation) {
          final location = await _locationService.getCurrentLocation();
          if (location != null) {
            await _messagingService.sendWhatsAppLocation(
              phoneTarget,
              latitude: location.latitude,
              longitude: location.longitude,
              message: rule.action.message,
            );
            break;
          } else {
            debugPrint('[ProactiveNotification] WhatsApp location unavailable — falling back to text.');
            final msg = rule.action.message != null
                ? '${rule.action.message}\n\n[Location unavailable: GPS disabled]'
                : '[Location unavailable: GPS disabled]';
            await _messagingService.sendWhatsAppMessage(
              phoneTarget,
              message: msg,
            );
            break;
          }
        }
        await _messagingService.sendWhatsAppMessage(
          phoneTarget,
          message: rule.action.message,
        );
        break;

      case 'location':
        final location = await _locationService.getCurrentLocation();
        if (location != null) {
          await _messagingService.sendLocationToContact(
            phoneTarget,
            MessageChannel.whatsapp,
            location: location,
            message: rule.action.message,
          );
        } else {
          // Never fail silently: if we could not fix a GPS position, still tell
          // the contact something instead of dropping the action entirely.
          debugPrint(
            '[ProactiveNotification] Location unavailable — falling back to a text message.',
          );
          await _messagingService.sendWhatsAppMessage(
            phoneTarget,
            message: rule.action.message ??
                "I'm trying to share my location but GPS is unavailable right now.",
          );
        }
        break;

      default:
        // Fail loudly instead of pretending the action ran: an unknown channel
        // is almost always a backend/client vocabulary mismatch.
        debugPrint(
          '[ProactiveNotification] Unsupported action type "${rule.action.type}" '
          'for rule ${rule.id} — nothing to execute.',
        );
        break;
    }
  }

  /// Formats phone number for dialing a normal phone call.
  /// Prepends India's country code (+91) before 10-digit numbers so dialing succeeds.
  /// In WhatsApp call it is not needed.
  String _formatForNormalCall(String phone) {
    final digits = phone.replaceAll(RegExp(r'\D'), '');
    if (digits.length == 10) {
      return '+91$digits';
    } else if (digits.length == 11 && digits.startsWith('0')) {
      return '+91${digits.substring(1)}';
    } else if (digits.length == 12 && digits.startsWith('91')) {
      return '+$digits';
    } else if (phone.startsWith('+')) {
      return '+$digits';
    }
    return digits.length >= 10 ? '+91$digits' : (digits.isNotEmpty ? '+$digits' : phone);
  }

  /// Returns a clean phone number or null when the raw value has no digits / isn't long enough.
  String? _phoneOrNull(String? value) {
    if (value == null || value.isEmpty) return null;
    final digits = value.replaceAll(RegExp(r'\D'), '');
    if (digits.length < 7) return null;
    return value.trim();
  }

  Future<bool> isNotificationAccessGranted() async {
    try {
      const channel = MethodChannel('rose/audio');
      final result = await channel.invokeMethod<bool>('isNotificationListenerEnabled');
      return result ?? false;
    } catch (e) {
      debugPrint('[ProactiveNotification] Check access error: $e');
      return false;
    }
  }

  Future<Map<String, dynamic>?> getLastNotification() async {
    try {
      const channel = MethodChannel('rose/audio');
      final result = await channel.invokeMethod<Map>('getLastNotification');
      return result?.cast<String, dynamic>();
    } catch (e) {
      debugPrint('[ProactiveNotification] Get last notification error: $e');
      return null;
    }
  }

  Future<List<Map<String, dynamic>>> getAllNotifications() async {
    try {
      const channel = MethodChannel('rose/audio');
      final result = await channel.invokeMethod<List>('getAllNotifications');
      return result?.map((e) => Map<String, dynamic>.from(e as Map)).toList() ?? [];
    } catch (e) {
      debugPrint('[ProactiveNotification] Get all notifications error: $e');
      return [];
    }
  }

  void dispose() {
    _isListening = false;
    _subscription?.cancel();
    _notificationController.close();
  }
}

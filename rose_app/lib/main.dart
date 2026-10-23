import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show defaultTargetPlatform, kIsWeb, TargetPlatform;
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:shared_preferences/shared_preferences.dart';
import 'core/constants/app_constants.dart';
import 'core/router/app_router.dart';
import 'core/theme/app_theme.dart';
import 'shared/providers/theme_provider.dart';
import 'core/services/notification_service.dart';
import 'core/services/event_bus_service.dart';
import 'core/services/proactive_notification_service.dart';
import 'core/services/proactive_permission_service.dart';
import 'core/services/proactive_messaging_service.dart';
import 'core/services/call_intercept_service.dart';
import 'shared/widgets/wake_word_wrapper.dart';
import 'shared/providers/wake_word_provider.dart';
import 'package:flutter_callkit_incoming/flutter_callkit_incoming.dart';
import 'package:flutter_callkit_incoming/entities/call_event.dart';
import 'features/chat/providers/chat_provider.dart';
import 'features/expenses/screens/expenses_screen.dart';
import 'features/medications/screens/medications_screen.dart';
import 'features/inventory/screens/inventory_screen.dart';
import 'features/timeline/screens/timeline_screen.dart';
import 'features/memory/screens/memory_screen.dart';

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  tz.initializeTimeZones();
  await NotificationService().init();

  try {
    final prefs = await SharedPreferences.getInstance();
    final savedUrl = prefs.getString('api_base_url');
    if (savedUrl != null && savedUrl.trim().isNotEmpty) {
      final normalizedSavedUrl = savedUrl.trim().replaceAll(RegExp(r'/$'), '');
      // Older Android builds saved the PC's LAN address (.6/.3). The backend
      // launcher establishes `adb reverse tcp:8000 tcp:8000`, so use the
      // device loopback tunnel and avoid retaining a stale LAN address.
      if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android &&
          (normalizedSavedUrl == 'http://192.168.0.6:8000' ||
              normalizedSavedUrl == 'http://192.168.0.3:8000')) {
        ApiConstants.customBaseUrl = 'http://127.0.0.1:8000';
        await prefs.setString('api_base_url', ApiConstants.customBaseUrl!);
      } else {
        ApiConstants.customBaseUrl = normalizedSavedUrl;
      }
    }
  } catch (e) {
    debugPrint('Could not load saved api_base_url: $e');
  }

  SystemChrome.setPreferredOrientations([
    DeviceOrientation.portraitUp,
    DeviceOrientation.portraitDown,
  ]);

  SystemChrome.setSystemUIOverlayStyle(
    const SystemUiOverlayStyle(
      statusBarColor: Colors.transparent,
      statusBarIconBrightness: Brightness.light,
    ),
  );

  runApp(const ProviderScope(child: RoseApp()));
}

class RoseApp extends ConsumerStatefulWidget {
  const RoseApp({super.key});

  @override
  ConsumerState<RoseApp> createState() => _RoseAppState();
}

class _RoseAppState extends ConsumerState<RoseApp> {
  @override
  void initState() {
    super.initState();
    NotificationActionStream.instance.listen((payload) {
      if (payload == 'daily_checkin') {
        final router = ref.read(appRouterProvider);
        router.go('/chat', extra: {'trigger': 'daily_checkin'});
      }
    });

    // Start the proactive monitor: listens to Android notifications and, for
    // each one, matches it against the user's stored rules (e.g. "watch emails
    // for NBTL and call me") and executes the agreed action (call/WhatsApp/SMS).
    ProactiveNotificationService.instance.initialize();

    // When the AI creates a proactive rule ("watch X and call me", "send my
    // location to brother"), ask for the OS permissions it needs so the
    // on-device monitor can actually run.
    ProactiveEventBus.instance.stream.listen((event) {
      if (event['type'] == 'voice_call_request') {
        // Attended incoming reminder or check-in call → open interactive checklist screen.
        ref.read(wakeWordAllowedProvider.notifier).state = false;
        final isBriefing = event['briefing'] == true;
        final callType = (event['call_type'] as String?) ??
            (isBriefing ? 'check_in' : 'reminder');
        final title = (event['title'] as String?) ??
            (isBriefing ? 'ROSE Daily Check-in' : 'ROSE Reminder');
        final itemId = (event['item_id'] ??
            event['med_id'] ??
            event['medication_id'] ??
            event['task_id'] ??
            event['event_id']) as String?;

        final resolvedCallType = (callType == 'check_in' || isBriefing) ? 'check_in' : 'reminder';
        ref.read(appRouterProvider).push(
          '/call/checklist',
          extra: {
            'call_type': resolvedCallType,
            'title': title,
            'item_id': itemId,
          },
        );
      } else if (event['type'] == 'flutter_incoming_call') {
        ref.read(wakeWordAllowedProvider.notifier).state = false;
        ref.read(appRouterProvider).push(
          '/incoming',
          extra: {
            'title': event['title'],
            'briefing': event['briefing'] == true,
            'call_type': event['call_type'] as String? ??
                (event['briefing'] == true ? 'check_in' : 'reminder'),
            'item_id': event['item_id'] as String?,
          },
        );
      } else {
        _handleProactiveAction(event);
      }
    });

    // The backend may have created rules before the app (re)connected; make
    // sure the notification listener is actually enabled when we start.
    _ensureNotificationAccess();

    EventBusService().init();
    _listenToCallKitEvents();
  }

  Future<void> _ensureNotificationAccess() async {
    try {
      final granted =
          await ProactivePermissionService.instance
              .checkPermission(ProactivePermission.notificationListener);
      if (!granted) {
        // Don't nag at startup — just make sure the service knows it's not yet
        // granted so it can prompt when the first proactive action arrives.
        debugPrint('[Proactive] Notification listener access not yet granted');
      }
    } catch (e) {
      debugPrint('[Proactive] Notification access check error: $e');
    }
  }

  Future<void> _handleProactiveAction(Map<String, dynamic> event) async {
    final perms = (event['permissions_needed'] as List?)?.cast<String>() ?? [];
    final intentType = event['intent_type'] as String?;

    // Immediate, one-shot actions ("send my location now", "call brother") are
    // executed right after permission is granted — no "yes" confirmation round
    // -trip is needed. Monitor rules ("watch emails for X") only store the rule
    // and wait for the notification trigger.
    const immediateActions = {
      'send_whatsapp', 'send_location', 'send_sms', 'make_call', 'emergency_alert',
      'whatsapp_call', 'whatsapp_video_call', 'send_email', 'send_voice_note',
      'open_app',
    };

    try {
      final permissionService = ProactivePermissionService.instance;
      // First the notification listener (special Android setting), then the rest.
      for (final perm in perms) {
        final mapped = _mapPermission(perm);
        if (mapped == null) continue;
        final granted = await permissionService.checkPermission(mapped);
        if (granted) continue;

        if (mapped == ProactivePermission.notificationListener) {
          // Notification access is a system "Special app access" toggle, not a
          // runtime dialog. Open the settings screen for the user to flip it on.
          await permissionService.openNotificationAccessSettings();
        } else {
          await permissionService.requestPermission(mapped);
        }
      }

      // For WhatsApp auto-send, make sure Accessibility ("ROSE Auto-Send") is
      // enabled so the Send / call button can be tapped automatically. Voice
      // notes need it too: ROSE must answer WhatsApp's "Share with X?" dialog.
      // Only prompt the user if it isn't already on.
      if (intentType == 'send_whatsapp' ||
          intentType == 'whatsapp_call' ||
          intentType == 'whatsapp_video_call' ||
          intentType == 'send_voice_note') {
        final a11yOn = await permissionService.isAccessibilityEnabled();
        if (!a11yOn) {
          await permissionService.openAccessibilitySettings();
        }
      }

      // Execute one-shot actions immediately after permissions are granted.
      if (intentType != null && immediateActions.contains(intentType)) {
        final action = (event['action'] as Map?) ?? {};
        // Delayed/scheduled sends ("after 2 minutes", "at 7pm monday") are
        // confirmed & permission-gated now, but MUST NOT open WhatsApp/SMS yet.
        // The backend fires a `proactive_scheduled_action` event at the right
        // time; THAT event (type == 'proactive_scheduled_action') runs now.
        final isInitialScheduled = event['type'] == 'proactive_action' &&
            (event['scheduled'] == true ||
                action['delay_seconds'] != null ||
                action['scheduled_send_at'] != null);
        if (isInitialScheduled) {
          debugPrint(
            '[Proactive] $intentType was scheduled — will fire via proactive_scheduled_action.',
          );
          return;
        }

        // Email compose: open mailto: deep-link with pre-filled draft.
        if (intentType == 'send_email') {
          final email = action['to_email']?.toString();
          if (email != null && email.contains('@')) {
            await ProactiveMessagingService.instance.sendEmail(
              email,
              subject: action['subject']?.toString(),
              body: action['body']?.toString(),
            );
          }
          return;
        }

        // Voice note: generate TTS audio and send as WhatsApp voice note.
        if (intentType == 'send_voice_note') {
          final phone = event['phone']?.toString() ?? action['phone']?.toString();
          final ttsText =
              action['tts_text']?.toString() ?? action['message']?.toString();
          // A voice note needs BOTH a real number and something to say. When
          // either is missing the backend already asked the user for it and
          // will re-broadcast — never fire a note at a bare name with no words.
          if (!_looksLikePhone(phone) || ttsText == null || ttsText.trim().isEmpty) {
            debugPrint(
              '[Proactive] Skipped voice note (phone="${phone ?? 'null'}", '
              'text="${ttsText ?? 'null'}") — waiting for the backend to collect it.',
            );
            return;
          }
          final contact = action['contact']?.toString();
          await ProactiveMessagingService.instance.sendWhatsAppVoiceNote(
            phone!,
            ttsText: ttsText,
            contactName: contact,
          );
          return;
        }

        // CRITICAL: a phone-based action may ONLY run with a real number. We
        // NEVER fall back to the contact NAME — that is exactly what used to
        // make ROSE "call" a random number when the backend had asked for one.
        final rawPhone = action['phone']?.toString();
        final needsPhone = event['needs_phone'] == true;

        if (needsPhone || !_looksLikePhone(rawPhone)) {
          debugPrint(
            '[Proactive] Skipped execution for $intentType '
            '(needs_phone=$needsPhone, phone="${rawPhone ?? 'null'}") — awaiting a real number.',
          );
        } else {
          final actionType = _actionTypeFor(intentType, action);
          await ProactiveNotificationService.instance.executeNow(
            intentType: intentType,
            actionType: actionType,
            contact: rawPhone,
            phone: rawPhone,
            message: action['message']?.toString(),
            ttsMessage: action['tts_message']?.toString(),
            // Preserve the "share my location" flag; without it a location
            // share would degrade into a plain text WhatsApp message.
            shareLocation: action['share_location'] == true ||
                actionType == 'location' ||
                intentType == 'send_location' ||
                intentType == 'emergency_alert',
          );
        }
      } else if (intentType == 'driving_mode') {
        // Driving mode: activate/deactivate the call-intercept service.
        final action = (event['action'] as Map?) ?? {};
        final active = action['active'] == true;
        final autoReply = action['auto_reply']?.toString();
        if (active) {
          await CallInterceptService.instance.activate(autoReply: autoReply);
        } else {
          await CallInterceptService.instance.deactivate();
        }
      } else if (intentType == 'busy_mode') {
        // Busy Mode: ROSE answers calls and speaks the user's own message.
        // "when I am busy tell them I will call back after 6" arrives here with
        // action.auto_reply already resolved by the backend.
        final action = (event['action'] as Map?) ?? {};
        final active = action['active'] != false;
        final autoReply = action['auto_reply']?.toString();
        final activity = action['activity']?.toString();
        final svc = CallInterceptService.instance;
        await svc.ensureLoaded();
        if (active) {
          if (autoReply != null && autoReply.trim().isNotEmpty) {
            await svc.setBusyReply(autoReply);
          }
          await svc.activateBusy(reply: autoReply, activity: activity);
        } else {
          await svc.deactivate();
        }
      } else if (event['type'] == 'proactive_scheduled_action') {
        // A delayed/scheduled proactive action just fired — execute it now
        // exactly as if it were an immediate proactive_action.
        // The backend sends: intent_type, action_type, action{phone,type,...},
        // message, tts_message. Prefer the explicit fields over guessing from
        // the nested action dict.
        final action = (event['action'] as Map?) ?? {};
        final scheduledIntentType = event['intent_type']?.toString();
        final actionType = _actionTypeFor(
          scheduledIntentType ?? '',
          action,
          explicit: event['action_type']?.toString(),
        );
        final rawPhone = event['phone']?.toString() ?? action['phone']?.toString();
        final message = event['message']?.toString() ?? action['message']?.toString();
        final ttsMessage = event['tts_message']?.toString() ?? action['tts_message']?.toString();
        if (scheduledIntentType == 'send_email') {
          final email = action['to_email']?.toString();
          if (email != null && email.contains('@')) {
            await ProactiveMessagingService.instance.sendEmail(
              email,
              subject: action['subject']?.toString() ?? message,
              body: action['body']?.toString() ?? message,
            );
          }
        } else if (scheduledIntentType == 'send_voice_note') {
          final ttsText = ttsMessage ?? action['tts_text']?.toString() ?? message;
          if (_looksLikePhone(rawPhone) && ttsText != null && ttsText.trim().isNotEmpty) {
            await ProactiveMessagingService.instance.sendWhatsAppVoiceNote(
              rawPhone!,
              ttsText: ttsText,
            );
          } else {
            debugPrint(
              '[Proactive] Skipped scheduled voice note '
              '(phone="${rawPhone ?? 'null'}") — needs a real number and text.',
            );
          }
        } else if (scheduledIntentType != null && rawPhone != null && _looksLikePhone(rawPhone)) {
          await ProactiveNotificationService.instance.executeNow(
            intentType: scheduledIntentType,
            actionType: actionType,
            contact: rawPhone,
            phone: rawPhone,
            message: message,
            ttsMessage: ttsMessage,
            shareLocation: action['share_location'] == true ||
                actionType == 'location' ||
                scheduledIntentType == 'send_location' ||
                scheduledIntentType == 'emergency_alert',
          );
        } else {
          debugPrint(
            '[Proactive] Skipped scheduled action for $scheduledIntentType '
            '(phone="${rawPhone ?? 'null'}", looksLikePhone=${_looksLikePhone(rawPhone)})',
          );
        }
      }
    } catch (e) {
      debugPrint('[Proactive] Permission flow error: $e');
    }
  }

  /// A phone target is only usable when it actually has digits (7+ when local,
  /// or a "+" international prefix). A plain name like "dona" is NOT a phone
  /// and must never be dialed or sent to.
  bool _looksLikePhone(String? value) {
    if (value == null || value.isEmpty) return false;
    final cleaned = value.replaceAll(RegExp(r'[^\d+]'), '');
    if (cleaned.isEmpty) return false;
    return cleaned.length >= 7;
  }

  /// Resolve the device channel to use for a proactive action.
  ///
  /// The backend normally sends an explicit `action_type` / `action.type`, but
  /// that value is only trustworthy when it is a channel the app can actually
  /// execute. Passing an intent name through (e.g. "send_sms") used to make the
  /// action silently do nothing, so anything outside [_knownActionTypes] is
  /// ignored and the channel is derived from the intent instead.
  static const Set<String> _knownActionTypes = {
    'call',
    'sms',
    'whatsapp',
    'whatsapp_call',
    'whatsapp_video_call',
    'location',
    'notify',
    'tts',
  };

  String _actionTypeFor(
    String intentType,
    Map action, {
    String? explicit,
  }) {
    for (final candidate in <String?>[explicit, action['type']?.toString()]) {
      if (candidate != null && _knownActionTypes.contains(candidate)) {
        return candidate;
      }
    }
    switch (intentType) {
      case 'send_sms':
        return 'sms';
      case 'make_call':
      case 'proactive_call':
        return 'call';
      case 'whatsapp_call':
      case 'whatsapp_video_call':
        return intentType;
      case 'send_location':
        return 'location';
      case 'send_whatsapp':
      case 'emergency_alert':
      default:
        return 'whatsapp';
    }
  }

  ProactivePermission? _mapPermission(String perm) {
    switch (perm) {
      case 'notification':
      case 'notification_listener':
        return ProactivePermission.notificationListener;
      case 'location':
        return ProactivePermission.location;
      case 'contacts':
        return ProactivePermission.contacts;
      case 'phone':
        return ProactivePermission.phone;
      case 'sms':
        return ProactivePermission.sms;
      default:
        return null;
    }
  }

  void _listenToCallKitEvents() {
    FlutterCallkitIncoming.onEvent.listen((CallEvent? event) {
      if (event is CallEventActionCallAccept) {
        // The user answered the background ringing call!
        final extra = event.callKitParams.extra;
        final isBriefing = extra?['briefing'] == true || EventBusService.pendingCallIsBriefing;
        final callType = (extra?['call_type'] as String?) ??
            (isBriefing ? 'check_in' : 'reminder');
        final title = (extra?['title'] as String?) ??
            (isBriefing ? 'ROSE Daily Check-in' : 'ROSE Reminder');
        final itemId = (extra?['item_id'] ??
            extra?['med_id'] ??
            extra?['medication_id'] ??
            extra?['task_id'] ??
            extra?['event_id']) as String?;

        ref.read(wakeWordAllowedProvider.notifier).state = false;
        final router = ref.read(appRouterProvider);

        final resolvedCallType = (callType == 'check_in' || isBriefing) ? 'check_in' : 'reminder';
        router.push(
          '/call/checklist',
          extra: {
            'call_type': resolvedCallType,
            'title': title,
            'item_id': itemId,
          },
        );
      } else if (event is CallEventActionCallDecline) {
        // User declined — nothing to do
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<AsyncValue<String>>(chatIntentProvider, (previous, next) {
      if (next.hasValue && next.value != null && next.value!.isNotEmpty) {
        final intent = next.value!;
        if (intent == 'task') {
          ref.invalidate(unifiedTimelineProvider);
        } else if (intent == 'expense') {
          ref.invalidate(expensesProvider);
          ref.invalidate(expenseSummaryProvider);
          ref.invalidate(expenseAnalyticsProvider);
        } else if (intent == 'medication') {
          ref.invalidate(medicationsProvider);
          ref.invalidate(adherenceProvider);
          ref.invalidate(unifiedTimelineProvider);
        } else if (intent == 'inventory') {
          ref.invalidate(inventoryProvider);
        } else if (intent == 'shopping') {
          ref.invalidate(inventoryProvider);
          ref.invalidate(unifiedTimelineProvider);
        } else if (intent == 'bill' || intent == 'reminder') {
          ref.invalidate(unifiedTimelineProvider);
        } else if (intent == 'calendar_event' || intent == 'birthday') {
          ref.invalidate(unifiedTimelineProvider);
        } else if (intent == 'timeline' || intent == 'calendar' || intent == 'calendar_event' ||
            intent == 'birthday' || intent == 'routine' || intent == 'habit') {
          ref.invalidate(unifiedTimelineProvider);
        } else if (intent == 'memory') {
          ref.invalidate(memoryProvider);
        }
        // shopping, bill, schedule_call, and phone/email intents are handled
        // by their own screens via the ProactiveEventBus or direct refresh.
      }
    });

    final themeMode = ref.watch(themeModeProvider);
    final router = ref.watch(appRouterProvider);

    return MaterialApp.router(
      title: 'ROSE',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.lightTheme,
      darkTheme: AppTheme.darkTheme,
      themeMode: themeMode,
      routerConfig: router,
      builder: (context, child) {
        return WakeWordWrapper(child: child!);
      },
    );
  }
}

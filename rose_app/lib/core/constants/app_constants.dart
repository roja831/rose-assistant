/// API endpoint constants for ROSE backend
library;

import 'package:flutter/foundation.dart'
    show kIsWeb, defaultTargetPlatform, TargetPlatform;

class ApiConstants {
  /// Optional override: `flutter run --dart-define=API_BASE_URL=http://<ip>:8000`
  ///
  /// Use this when the default below does not fit:
  ///  - Android emulator: `--dart-define=API_BASE_URL=http://10.0.2.2:8000`
  ///  - Physical device on your LAN: `--dart-define=API_BASE_URL=http://<PC-LAN-IP>:8000`
  static const String _envBaseUrl = String.fromEnvironment('API_BASE_URL');

  /// Runtime override if configured dynamically or in settings
  static String? customBaseUrl;

  /// Resolves the backend base URL at runtime.
  ///
  /// Priority:
  ///   1. `customBaseUrl` if set dynamically (e.g. from local storage)
  ///   2. `--dart-define=API_BASE_URL=...` if provided
  ///   3. Android → `http://127.0.0.1:8000` (physical devices use the adb reverse tunnel)
  ///   4. everything else → `http://localhost:8000`
  static String get baseUrl => resolveBaseUrl();

  static String resolveBaseUrl() {
    if (customBaseUrl != null && customBaseUrl!.trim().isNotEmpty) {
      return customBaseUrl!.trim();
    }
    if (_envBaseUrl.isNotEmpty) return _envBaseUrl;
    if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
      // Default to the current PC Wi-Fi LAN IP so the APK can connect to the backend immediately over Wi-Fi
      return 'http://192.168.220.44:8000';
    }
    return 'http://localhost:8000';
  }

  /// Same as [baseUrl] but for the WebSocket call endpoint.
  /// NOTE: the legacy `/ws/call/{conversation_id}` backend endpoint was removed;
  /// voice calls now run over HTTP (STT + SSE). Only `/ws/events` is used.
  static String get eventsWsUrl {
    final base = resolveBaseUrl();
    return '${base.replaceFirst('http', 'ws')}/ws/events';
  }

  // Auth
  static const String login = '/api/auth/login';
  static const String register = '/api/auth/register';
  static const String forgotPassword = '/api/auth/forgot-password';
  static const String refreshToken = '/api/auth/refresh';
  static const String userProfile = '/api/auth/profile';

  // Chat
  static const String conversations = '/api/chat/conversations';
  static const String messages = '/api/chat/messages';
  static const String sendMessage = '/api/chat/send';
  static const String uploadFile = '/api/chat/upload';
  static const String exportChat = '/api/chat/export';

  // Voice
  static const String stt = '/api/voice/stt';
  static const String tts = '/api/voice/tts';
  static const String streamMessage = '/api/voice/stream-message';
  static const String streamTurn = '/api/voice/stream-turn';
  static const String callChecklist = '/api/voice/call-checklist';
  static const String completeChecklistItem = '/api/voice/complete-item';

  // Modules
  static const String tasks = '/api/modules/tasks';
  static const String memory = '/api/modules/memory';
  static const String timeline = '/api/modules/timeline';
  static const String medications = '/api/modules/medications';
  static const String expenses = '/api/modules/expenses';
  static const String shopping = '/api/modules/shopping';
  // Provider-based shopping search (see rose_backend/shopping/). Returns
  // normalized offers with price, rating and cross-store comparison groups.
  static const String shoppingSearch = '/api/shopping/search';
  static const String shoppingStores = '/api/shopping/stores';
  static const String inventory = '/api/modules/inventory';
  static const String calendar = '/api/modules/calendar';
  static const String bills = '/api/modules/bills';
  static const String news = '/api/modules/news';
  static const String location = '/api/modules/location';
  static const String reminders = '/api/modules/reminders';
  static const String contacts = '/api/modules/contacts';
}

class AppConstants {
  static const String appName = 'ROSE';
  static const String defaultAiName = 'Rose';
  static const String defaultUserNickname = 'there';
  static const int silenceThresholdMs = 2000;
  static const int voiceActivityThresholdDb = 20;
  static const double defaultVoiceSpeed = 1.0;
  static const String defaultVoiceId = 'kokoro_en_us_1';

  // Reminder intervals (in minutes)
  static const int taskReminder24h = 1440;
  static const int taskReminder1h = 60;
  static const int taskReminder15min = 15;
  static const int medicationReminderCountdown = 30;
  static const int medicationReminderFinal = 5;
  static const int timelineReminderMin = 30;
  static const int billReminderDayBefore = 1440;
}

class StorageKeys {
  static const String authToken = 'auth_token';
  static const String refreshToken = 'refresh_token';
  static const String userId = 'user_id';
  static const String isOnboarded = 'is_onboarded';
  static const String aiName = 'ai_name';
  static const String userNickname = 'user_nickname';
  static const String voiceId = 'voice_id';
  static const String voiceSpeed = 'voice_speed';
  static const String themeMode = 'theme_mode';
  static const String dailyCheckinEnabled = 'daily_checkin_enabled';
  static const String dailyCheckinTime = 'daily_checkin_time';
}

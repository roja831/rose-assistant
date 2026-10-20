import 'dart:async';
import 'package:flutter_foreground_task/flutter_foreground_task.dart';

enum CallListeningState { idle, listening, aiSpeaking, processing }

class VoiceCallService {
  static final VoiceCallService _instance = VoiceCallService._internal();
  factory VoiceCallService() => _instance;
  VoiceCallService._internal();

  bool _isInitialized = false;
  bool _isCallActive = false;
  CallListeningState _listeningState = CallListeningState.idle;
  Timer? _stateUpdateTimer;

  bool get isCallActive => _isCallActive;
  CallListeningState get listeningState => _listeningState;

  Future<void> init() async {
    if (_isInitialized) return;

    FlutterForegroundTask.init(
      androidNotificationOptions: AndroidNotificationOptions(
        channelId: 'rose_voice_call',
        channelName: 'Voice Call',
        channelDescription: 'ROSE voice call is active',
        channelImportance: NotificationChannelImportance.HIGH,
        priority: NotificationPriority.HIGH,
      ),
      iosNotificationOptions: const IOSNotificationOptions(),
      foregroundTaskOptions: ForegroundTaskOptions(
        eventAction: ForegroundTaskEventAction.nothing(),
        autoRunOnBoot: false,
        autoRunOnMyPackageReplaced: false,
        allowWakeLock: true,
        allowWifiLock: true,
      ),
    );

    _isInitialized = true;
  }

  Future<void> startCall() async {
    if (_isCallActive) return;
    _isCallActive = true;
    _listeningState = CallListeningState.listening;

    await FlutterForegroundTask.startService(
      notificationTitle: 'ROSE Voice Call',
      notificationText: 'Tap to return',
      callback: null,
    );

    _stateUpdateTimer?.cancel();
    _stateUpdateTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      _updateNotification();
    });
  }

  void updateListeningState(CallListeningState state) {
    _listeningState = state;
    _updateNotification();
  }

  void _updateNotification() {
    if (!_isCallActive) return;

    String text;
    switch (_listeningState) {
      case CallListeningState.listening:
        text = 'Listening...';
        break;
      case CallListeningState.aiSpeaking:
        text = 'Speaking...';
        break;
      case CallListeningState.processing:
        text = 'Processing...';
        break;
      case CallListeningState.idle:
        text = 'Ready';
        break;
    }

    FlutterForegroundTask.updateService(
      notificationTitle: 'ROSE Voice Call',
      notificationText: text,
    );
  }

  Future<void> endCall() async {
    _isCallActive = false;
    _listeningState = CallListeningState.idle;
    _stateUpdateTimer?.cancel();
    await FlutterForegroundTask.stopService();
  }

  Future<void> dispose() async {
    await endCall();
  }
}

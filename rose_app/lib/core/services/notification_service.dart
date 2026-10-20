import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:timezone/timezone.dart' as tz;
import 'package:flutter/material.dart';

class NotificationService {
  static final NotificationService _instance = NotificationService._internal();
  factory NotificationService() => _instance;
  NotificationService._internal();

  final FlutterLocalNotificationsPlugin _plugin = FlutterLocalNotificationsPlugin();

  Future<void> init() async {
    const AndroidInitializationSettings initializationSettingsAndroid =
        AndroidInitializationSettings('@mipmap/ic_launcher');

    const InitializationSettings initializationSettings = InitializationSettings(
      android: initializationSettingsAndroid,
    );

    await _plugin.initialize(
      initializationSettings,
      onDidReceiveNotificationResponse: (NotificationResponse response) {
        if (response.payload == 'daily_checkin') {
          NotificationActionStream.instance.emit(response.payload!);
        }
      },
    );
  }

  Future<void> scheduleDailyCheckin(TimeOfDay time) async {
    final now = tz.TZDateTime.now(tz.local);
    var scheduledDate = tz.TZDateTime(
      tz.local,
      now.year,
      now.month,
      now.day,
      time.hour,
      time.minute,
    );

    if (scheduledDate.isBefore(now)) {
      scheduledDate = scheduledDate.add(const Duration(days: 1));
    }

    await _plugin.zonedSchedule(
      0, 
      'ROSE Daily Check-in',
      'It is time for your daily check-in! Tap to start.',
      scheduledDate,
      const NotificationDetails(
        android: AndroidNotificationDetails(
          'daily_checkin_channel',
          'Daily Check-in',
          channelDescription: 'Reminders for daily check-in',
          importance: Importance.high,
          priority: Priority.high,
        ),
      ),
      androidScheduleMode: AndroidScheduleMode.inexactAllowWhileIdle,
      uiLocalNotificationDateInterpretation: UILocalNotificationDateInterpretation.absoluteTime,
      matchDateTimeComponents: DateTimeComponents.time,
      payload: 'daily_checkin',
    );
  }

  Future<void> cancelDailyCheckin() async {
    await _plugin.cancel(0);
  }

  // Briefing call scheduling is handled purely by the backend scheduler reading
  // user preferences. We provide stub methods here so settings_screen compiles.
  Future<void> scheduleDailyBriefingCall(TimeOfDay time) async {}
  Future<void> cancelDailyBriefingCall() async {}

  static const int wakeWordNotificationId = 999;

  Future<void> showWakeWordActive() async {
    const androidDetails = AndroidNotificationDetails(
      'wake_word_channel',
      'Wake Word Detection',
      channelDescription: 'Shows when ROSE is listening for wake word',
      importance: Importance.low,
      priority: Priority.low,
      ongoing: true,
      autoCancel: false,
      icon: '@mipmap/ic_launcher',
    );

    const details = NotificationDetails(android: androidDetails);

    await _plugin.show(
      wakeWordNotificationId,
      'ROSE is listening',
      'Say "wake up rose" to activate',
      details,
      payload: 'wake_word_active',
    );
  }

  Future<void> hideWakeWordActive() async {
    await _plugin.cancel(wakeWordNotificationId);
  }

  Future<void> showStandardNotification(int id, String title, String body, {String? payload}) async {
    const androidDetails = AndroidNotificationDetails(
      'standard_channel',
      'Standard Notifications',
      channelDescription: 'Regular reminders and alerts',
      importance: Importance.high,
      priority: Priority.high,
      icon: '@mipmap/ic_launcher',
    );

    const details = NotificationDetails(android: androidDetails);

    await _plugin.show(
      id,
      title,
      body,
      details,
      payload: payload,
    );
  }
}

class NotificationActionStream {
  static final instance = NotificationActionStream._();
  NotificationActionStream._();

  final List<void Function(String)> _callbacks = [];

  void listen(void Function(String payload) callback) {
    _callbacks.add(callback);
  }

  void emit(String payload) {
    for (final callback in _callbacks) {
      callback(payload);
    }
  }
}

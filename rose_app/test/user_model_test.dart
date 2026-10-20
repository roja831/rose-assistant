import 'package:flutter_test/flutter_test.dart';

import 'package:rose_app/features/auth/models/user_model.dart';

void main() {
  group('UserModel', () {
    test('parses full backend JSON', () {
      final user = UserModel.fromJson({
        'id': 'abc',
        'full_name': 'Rose User',
        'username': 'rusr',
        'email': 'r@example.com',
        'is_onboarded': true,
        'ai_name': 'ROSE',
        'user_nickname': 'Ro',
        'voice_id': 'kokoro_en_us_2',
        'voice_speed': 1.2,
        'daily_checkin_enabled': true,
        'daily_checkin_time': '08:00',
        'wake_word': 'hey rose',
        'wake_word_enabled': false,
        'read_aloud_reply': true,
      });
      expect(user.id, 'abc');
      expect(user.isOnboarded, isTrue);
      expect(user.aiName, 'ROSE');
      expect(user.voiceSpeed, 1.2);
      expect(user.wakeWord, 'hey rose');
      expect(user.wakeWordEnabled, isFalse);
      expect(user.readAloudReply, isTrue);
    });

    test('defaults apply when fields are missing', () {
      final user = UserModel.fromJson({
        'id': 'd',
        'full_name': '',
        'username': '',
        'email': '',
      });
      expect(user.isOnboarded, isFalse);
      expect(user.wakeWord, 'wake up rose');
      expect(user.wakeWordEnabled, isFalse);
      expect(user.voiceSpeed, 1.0);
    });

    test('copyWith preserves wake-word toggle', () {
      final user = UserModel.fromJson({
        'id': 'd',
        'full_name': '',
        'username': '',
        'email': '',
      });
      final enabled = user.copyWith(wakeWordEnabled: true);
      expect(enabled.wakeWordEnabled, isTrue);
      expect(user.wakeWordEnabled, isFalse);
    });

    test('AuthState defaults to logged out', () {
      const state = AuthState();
      expect(state.isLoggedIn, isFalse);
      expect(state.isOnboarded, isFalse);
      expect(state.user, isNull);
      expect(state.error, isNull);
    });
  });
}
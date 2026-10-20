import 'package:flutter_test/flutter_test.dart';
import 'package:rose_app/features/auth/models/user_model.dart';

void main() {
  test('UserModel parses backend response for user arya', () {
    final aryaJson = {
      'id': '8ca08b80-dbde-43d9-b696-c4602e8202b2',
      'full_name': 'Arya Manoj',
      'username': 'arya',
      'email': 'rojasebastian2004@gmail.com',
      'is_onboarded': true,
      'ai_name': 'Rose',
      'user_nickname': 'arya',
      'voice_id': 'kokoro_en_us_1',
      'voice_speed': 0.9,
      'gender': 'female',
      'daily_checkin_enabled': true,
      'daily_checkin_time': '08:00',
      'daily_briefing_call_enabled': true,
      'daily_briefing_call_time': '19:47',
      'wake_word': 'rose',
      'wake_word_enabled': false,
      'read_aloud_reply': false,
      'default_reminder_channel': 'call',
      'location': 'Kottayam, Kerala, India',
      'quiet_hours_start': '22:00',
      'quiet_hours_end': '07:00'
    };

    final user = UserModel.fromJson(aryaJson);
    expect(user.username, 'arya');
    expect(user.isOnboarded, true);
    expect(user.voiceSpeed, 0.9);
  });
}

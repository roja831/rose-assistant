import 'package:flutter_test/flutter_test.dart';

import 'package:rose_app/core/constants/app_constants.dart';

void main() {
  // Smoke test to keep the analyzer green without touching platform channels.
  test('ROSE app constants sanity check', () {
    expect(AppConstants.appName, 'ROSE');
    expect(ApiConstants.login, '/api/auth/login');
    expect(ApiConstants.register, '/api/auth/register');
    expect(ApiConstants.userProfile, '/api/auth/profile');
  });

  test('backend base URL resolves', () {
    // With no --dart-define override, non-Android targets use localhost.
    expect(ApiConstants.baseUrl, isNotEmpty);
    expect(ApiConstants.baseUrl.startsWith('http'), isTrue);
    expect(ApiConstants.eventsWsUrl, startsWith('ws://'));
  });

  test('voice endpoints match the backend', () {
    expect(ApiConstants.stt, '/api/voice/stt');
    expect(ApiConstants.streamMessage, '/api/voice/stream-message');
    expect(ApiConstants.tts, '/api/voice/tts');
  });
}

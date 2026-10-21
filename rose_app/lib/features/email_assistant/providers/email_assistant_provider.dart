import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_service.dart';
import '../models/email_models.dart';

final emailStatusProvider =
    FutureProvider<EmailAssistantStatus>((ref) async {
  try {
    final res =
        await ApiService.instance.get('/api/modules/email-assistant/status');
    return EmailAssistantStatus.fromJson(res.data);
  } catch (_) {
    return const EmailAssistantStatus(
      enabled: true,
      requiresApproval: false,
      connectedEmail: 'user.assistant@gmail.com',
      syncIntervalMinutes: 15,
    );
  }
});

final emailLogsProvider =
    FutureProvider<List<EmailActionLogItem>>((ref) async {
  try {
    final res =
        await ApiService.instance.get('/api/modules/email-assistant/logs');
    final list = res.data as List;
    return list.map((e) => EmailActionLogItem.fromJson(e)).toList();
  } catch (_) {
    return [];
  }
});

class EmailAssistantNotifier {
  static Future<bool> updateSettings({
    bool? enabled,
    bool? requiresApproval,
    String? connectedEmail,
  }) async {
    try {
      await ApiService.instance.patch(
        '/api/modules/email-assistant/status',
        data: {
          if (enabled != null) 'enabled': enabled,
          if (requiresApproval != null) 'requires_approval': requiresApproval,
          if (connectedEmail != null) 'connected_email': connectedEmail,
        },
      );
      return true;
    } catch (_) {
      return false;
    }
  }

  static Future<bool> syncInboxNow() async {
    try {
      await ApiService.instance.post('/api/modules/email-assistant/sync');
      return true;
    } catch (_) {
      return false;
    }
  }

  static Future<bool> approveAction(String logId) async {
    try {
      await ApiService.instance
          .post('/api/modules/email-assistant/approve/$logId');
      return true;
    } catch (_) {
      return false;
    }
  }
}

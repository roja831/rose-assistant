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
      requiresApproval: true,
      connectedEmail: 'roja.seb.2004@gmail.com',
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
    String? appPassword,
    String? imapHost,
    int? imapPort,
  }) async {
    try {
      await ApiService.instance.patch(
        '/api/modules/email-assistant/status',
        data: {
          if (enabled != null) 'enabled': enabled,
          if (requiresApproval != null) 'requires_approval': requiresApproval,
          if (connectedEmail != null) 'connected_email': connectedEmail,
          if (appPassword != null) 'app_password': appPassword,
          if (imapHost != null) 'imap_host': imapHost,
          if (imapPort != null) 'imap_port': imapPort,
        },
      );
      return true;
    } catch (_) {
      return false;
    }
  }

  static Future<Map<String, dynamic>> syncInboxNow() async {
    try {
      final res =
          await ApiService.instance.post('/api/modules/email-assistant/sync');
      return {
        'success': true,
        'count': res.data['processed_count'] ?? 0,
        'message': res.data['message'] ?? 'Inbox synced successfully.',
      };
    } catch (e) {
      return {
        'success': false,
        'message': e.toString(),
      };
    }
  }

  static Future<Map<String, dynamic>?> approveAction(String logId) async {
    try {
      final res = await ApiService.instance
          .post('/api/modules/email-assistant/approve/$logId');
      return res.data as Map<String, dynamic>?;
    } catch (_) {
      return null;
    }
  }

  static Future<bool> dismissAction(String logId) async {
    try {
      await ApiService.instance
          .post('/api/modules/email-assistant/dismiss/$logId');
      return true;
    } catch (_) {
      return false;
    }
  }

  static Future<bool> clearAllLogs() async {
    try {
      await ApiService.instance.delete('/api/modules/email-assistant/logs');
      return true;
    } catch (_) {
      return false;
    }
  }

  static Future<Map<String, dynamic>?> generateDeliverable(String logId) async {
    try {
      final res = await ApiService.instance
          .post('/api/modules/email-assistant/deliverable/$logId');
      return res.data as Map<String, dynamic>?;
    } catch (_) {
      return null;
    }
  }

  static Future<String?> generatePdf(String logId) async {
    try {
      final res = await ApiService.instance
          .post('/api/modules/email-assistant/deliverable/$logId');
      return (res.data['deliverable_url'] ?? res.data['pdf_url']) as String?;
    } catch (_) {
      return null;
    }
  }
}

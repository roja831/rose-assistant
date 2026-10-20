import 'package:flutter/foundation.dart';
import '../network/api_service.dart';

class ProactiveRulesService {
  static final ProactiveRulesService instance = ProactiveRulesService._();
  ProactiveRulesService._();

  final _api = ApiService.instance;

  Future<ParseResult> parseProactiveCommand(String text) async {
    try {
      final response = await _api.post(
        '/api/proactive/parse',
        data: {'text': text},
      );
      return ParseResult.fromJson(response.data);
    } catch (e) {
      debugPrint('[ProactiveRules] Parse error: $e');
      return ParseResult(
        isProactive: false,
        message: 'Failed to parse command',
      );
    }
  }

  Future<int?> createRule(ProactiveRuleIntent intent) async {
    try {
      final response = await _api.post(
        '/api/proactive/rules',
        data: {
          'intent_type': intent.intentType,
          'trigger': intent.trigger,
          'action': intent.action,
          'permissions_needed': intent.permissionsNeeded,
          'rule_name': intent.ruleName,
        },
      );
      return response.data['id'] as int?;
    } catch (e) {
      debugPrint('[ProactiveRules] Create rule error: $e');
      return null;
    }
  }

  Future<int?> createRuleFromParsed(Map<String, dynamic> intentData) async {
    try {
      final response = await _api.post(
        '/api/proactive/rules/from-parsed',
        data: {'intent': intentData},
      );
      return response.data['id'] as int?;
    } catch (e) {
      debugPrint('[ProactiveRules] Create from parsed error: $e');
      return null;
    }
  }

  Future<List<ProactiveRule>> getRules({bool activeOnly = true}) async {
    try {
      final response = await _api.get(
        '/api/proactive/rules',
        queryParams: {'active_only': activeOnly},
      );
      final rules = (response.data['rules'] as List)
          .map((r) => ProactiveRule.fromJson(r))
          .toList();
      return rules;
    } catch (e) {
      debugPrint('[ProactiveRules] Get rules error: $e');
      return [];
    }
  }

  Future<ProactiveRule?> getRule(int ruleId) async {
    try {
      final response = await _api.get('/api/proactive/rules/$ruleId');
      return ProactiveRule.fromJson(response.data);
    } catch (e) {
      debugPrint('[ProactiveRules] Get rule error: $e');
      return null;
    }
  }

  Future<bool> updateRule(int ruleId, Map<String, dynamic> updates) async {
    try {
      await _api.patch('/api/proactive/rules/$ruleId', data: updates);
      return true;
    } catch (e) {
      debugPrint('[ProactiveRules] Update rule error: $e');
      return false;
    }
  }

  Future<bool> deleteRule(int ruleId) async {
    try {
      await _api.delete('/api/proactive/rules/$ruleId');
      return true;
    } catch (e) {
      debugPrint('[ProactiveRules] Delete rule error: $e');
      return false;
    }
  }

  Future<TriggerResult?> triggerRule(int ruleId) async {
    try {
      final response = await _api.post('/api/proactive/rules/$ruleId/trigger');
      return TriggerResult.fromJson(response.data);
    } catch (e) {
      debugPrint('[ProactiveRules] Trigger rule error: $e');
      return null;
    }
  }

  Future<List<MatchedRule>> triggerNotification({
    required String app,
    required String title,
    required String text,
    String? sender,
  }) async {
    try {
      final response = await _api.post(
        '/api/proactive/trigger-notification',
        data: {
          'app': app,
          'title': title,
          'text': text,
          if (sender != null && sender.isNotEmpty) 'sender': sender,
        },
      );
      final matches = (response.data['rules'] as List)
          .map((r) => MatchedRule.fromJson(r))
          .toList();
      return matches;
    } catch (e) {
      debugPrint('[ProactiveRules] Trigger notification error: $e');
      return [];
    }
  }

  Future<ExecuteResult?> executeAction({
    required String actionType,
    String? contact,
    String? message,
    String? ttsMessage,
    double? latitude,
    double? longitude,
  }) async {
    try {
      final response = await _api.post(
        '/api/proactive/execute',
        data: {
          'action_type': actionType,
          'contact': contact,
          'message': message,
          'tts_message': ttsMessage,
          'latitude': latitude,
          'longitude': longitude,
        },
      );
      return ExecuteResult.fromJson(response.data);
    } catch (e) {
      debugPrint('[ProactiveRules] Execute action error: $e');
      return null;
    }
  }

  Future<Map<String, bool>> getPermissions() async {
    try {
      final response = await _api.get('/api/proactive/permissions');
      final perms = response.data['permissions'] as Map<String, dynamic>;
      return perms.map((k, v) => MapEntry(k, v as bool));
    } catch (e) {
      debugPrint('[ProactiveRules] Get permissions error: $e');
      return {};
    }
  }

  Future<bool> checkPermission(String permissionType) async {
    try {
      final response = await _api.post(
        '/api/proactive/permissions/check',
        data: {'permission_type': permissionType},
      );
      return response.data['granted'] as bool? ?? false;
    } catch (e) {
      debugPrint('[ProactiveRules] Check permission error: $e');
      return false;
    }
  }

  Future<void> setPermission(String permissionType, bool granted) async {
    try {
      await _api.post(
        '/api/proactive/permissions/$permissionType',
        data: {'granted': granted},
      );
    } catch (e) {
      debugPrint('[ProactiveRules] Set permission error: $e');
    }
  }

  Future<List<ActionLog>> getActionLogs({int limit = 50}) async {
    try {
      final response = await _api.get(
        '/api/proactive/logs',
        queryParams: {'limit': limit},
      );
      final logs = (response.data['logs'] as List)
          .map((l) => ActionLog.fromJson(l))
          .toList();
      return logs;
    } catch (e) {
      debugPrint('[ProactiveRules] Get logs error: $e');
      return [];
    }
  }
}

class ProactiveRuleIntent {
  final String intentType;
  final Map<String, dynamic>? trigger;
  final Map<String, dynamic> action;
  final List<String> permissionsNeeded;
  final String? ruleName;

  ProactiveRuleIntent({
    required this.intentType,
    this.trigger,
    required this.action,
    this.permissionsNeeded = const [],
    this.ruleName,
  });
}

class ParseResult {
  final bool isProactive;
  final String message;
  final Map<String, dynamic>? intent;
  final String? responseText;
  final List<String>? permissionsNeeded;

  ParseResult({
    required this.isProactive,
    required this.message,
    this.intent,
    this.responseText,
    this.permissionsNeeded,
  });

  factory ParseResult.fromJson(Map<String, dynamic> json) {
    return ParseResult(
      isProactive: json['is_proactive'] as bool? ?? false,
      message: json['message'] as String? ?? '',
      intent: json['intent'] as Map<String, dynamic>?,
      responseText: json['response_text'] as String?,
      permissionsNeeded: (json['permissions_needed'] as List?)?.cast<String>(),
    );
  }
}

class ProactiveRule {
  final int id;
  final String userId;
  final String? ruleName;
  final String intentType;
  final RuleTrigger trigger;
  final RuleAction action;
  final List<String> permissionsNeeded;
  final bool isActive;
  final String? lastTriggered;
  final int triggerCount;
  final String createdAt;

  ProactiveRule({
    required this.id,
    required this.userId,
    this.ruleName,
    required this.intentType,
    required this.trigger,
    required this.action,
    required this.permissionsNeeded,
    required this.isActive,
    this.lastTriggered,
    required this.triggerCount,
    required this.createdAt,
  });

  factory ProactiveRule.fromJson(Map<String, dynamic> json) {
    final triggerJson = json['trigger'] as Map<String, dynamic>?;
    final actionJson = json['action'] as Map<String, dynamic>?;

    return ProactiveRule(
      id: json['id'] as int,
      userId: json['user_id'] as String,
      ruleName: json['rule_name'] as String?,
      intentType: json['intent_type'] as String,
      trigger: RuleTrigger(
        type: triggerJson?['type'] as String?,
        app: triggerJson?['app'] as String?,
        keyword: triggerJson?['keyword'] as String?,
        condition: triggerJson?['condition'] as String?,
      ),
      action: RuleAction(
        type: actionJson?['type'] as String? ?? '',
        contact: actionJson?['contact'] as String?,
        phone: actionJson?['phone'] as String?,
        message: actionJson?['message'] as String?,
        ttsMessage: actionJson?['tts_message'] as String?,
        shareLocation: actionJson?['share_location'] as bool? ?? false,
      ),
      permissionsNeeded: (json['permissions_needed'] as List?)?.cast<String>() ?? [],
      isActive: json['is_active'] as bool? ?? true,
      lastTriggered: json['last_triggered'] as String?,
      triggerCount: json['trigger_count'] as int? ?? 0,
      createdAt: json['created_at'] as String? ?? '',
    );
  }
}

class RuleTrigger {
  final String? type;
  final String? app;
  final String? keyword;
  final String? condition;

  RuleTrigger({
    this.type,
    this.app,
    this.keyword,
    this.condition,
  });
}

class RuleAction {
  final String type;
  final String? contact;
  final String? phone;
  final String? message;
  final String? ttsMessage;
  final bool shareLocation;

  RuleAction({
    required this.type,
    this.contact,
    this.phone,
    this.message,
    this.ttsMessage,
    this.shareLocation = false,
  });
}

class TriggerResult {
  final String status;
  final Map<String, dynamic> rule;
  final String actionType;
  final RuleAction action;

  TriggerResult({
    required this.status,
    required this.rule,
    required this.actionType,
    required this.action,
  });

  factory TriggerResult.fromJson(Map<String, dynamic> json) {
    final actionJson = json['action'] as Map<String, dynamic>;
    return TriggerResult(
      status: json['status'] as String,
      rule: json['rule'] as Map<String, dynamic>,
      actionType: json['action']?['type'] as String? ?? json['action_type'] as String? ?? '',
      action: RuleAction(
        type: actionJson['type'] as String,
        contact: actionJson['contact'] as String?,
        phone: actionJson['phone'] as String?,
        message: actionJson['message'] as String?,
        ttsMessage: actionJson['tts_message'] as String?,
        shareLocation: actionJson['share_location'] as bool? ?? false,
      ),
    );
  }
}

class MatchedRule {
  final int id;
  final String intentType;
  final String actionType;
  final RuleAction action;

  MatchedRule({
    required this.id,
    required this.intentType,
    required this.actionType,
    required this.action,
  });

  factory MatchedRule.fromJson(Map<String, dynamic> json) {
    final actionJson = json['action'] as Map<String, dynamic>?;
    return MatchedRule(
      id: json['id'] as int,
      intentType: json['intent_type'] as String,
      actionType: json['action']?['type'] as String? ?? json['action_type'] as String? ?? '',
      action: RuleAction(
        type: actionJson?['type'] as String? ?? '',
        contact: actionJson?['contact'] as String?,
        phone: actionJson?['phone'] as String?,
        message: actionJson?['message'] as String?,
        ttsMessage: actionJson?['tts_message'] as String?,
        shareLocation: actionJson?['share_location'] as bool? ?? false,
      ),
    );
  }
}

class ExecuteResult {
  final String status;
  final Map<String, dynamic> action;

  ExecuteResult({
    required this.status,
    required this.action,
  });

  factory ExecuteResult.fromJson(Map<String, dynamic> json) {
    return ExecuteResult(
      status: json['status'] as String,
      action: json['action'] as Map<String, dynamic>,
    );
  }
}

class ActionLog {
  final int id;
  final int? ruleId;
  final String userId;
  final String actionType;
  final String result;
  final String? errorMessage;
  final String executionTime;
  final Map<String, dynamic>? details;

  ActionLog({
    required this.id,
    this.ruleId,
    required this.userId,
    required this.actionType,
    required this.result,
    this.errorMessage,
    required this.executionTime,
    this.details,
  });

  factory ActionLog.fromJson(Map<String, dynamic> json) {
    return ActionLog(
      id: json['id'] as int,
      ruleId: json['rule_id'] as int?,
      userId: json['user_id'] as String,
      actionType: json['action']?['type'] as String? ?? json['action_type'] as String? ?? '',
      result: json['action_result'] as String,
      errorMessage: json['error_message'] as String?,
      executionTime: json['execution_time'] as String,
      details: json['details'] as Map<String, dynamic>?,
    );
  }
}

class EmailAssistantStatus {
  final bool enabled;
  final bool requiresApproval;
  final String connectedEmail;
  final int syncIntervalMinutes;
  final String? lastSyncedAt;

  const EmailAssistantStatus({
    required this.enabled,
    required this.requiresApproval,
    required this.connectedEmail,
    required this.syncIntervalMinutes,
    this.lastSyncedAt,
  });

  factory EmailAssistantStatus.fromJson(Map<String, dynamic> json) {
    return EmailAssistantStatus(
      enabled: json['enabled'] ?? true,
      requiresApproval: json['requires_approval'] ?? false,
      connectedEmail: json['connected_email'] ?? 'user.assistant@gmail.com',
      syncIntervalMinutes: json['sync_interval_minutes'] ?? 15,
      lastSyncedAt: json['last_synced_at'],
    );
  }
}

class EmailActionLogItem {
  final String id;
  final String sender;
  final String subject;
  final String? snippet;
  final String category;
  final String actionSummary;
  final String status;
  final String? draftReply;
  final Map<String, dynamic>? extractedData;
  final String createdAt;

  const EmailActionLogItem({
    required this.id,
    required this.sender,
    required this.subject,
    this.snippet,
    required this.category,
    required this.actionSummary,
    required this.status,
    this.draftReply,
    this.extractedData,
    required this.createdAt,
  });

  factory EmailActionLogItem.fromJson(Map<String, dynamic> json) {
    return EmailActionLogItem(
      id: json['id'] ?? '',
      sender: json['sender'] ?? 'Unknown Sender',
      subject: json['subject'] ?? 'No Subject',
      snippet: json['snippet'],
      category: json['category'] ?? 'Info Only',
      actionSummary: json['action_summary'] ?? 'Processed by AI',
      status: json['status'] ?? 'Completed',
      draftReply: json['draft_reply'],
      extractedData: json['extracted_data'] != null
          ? Map<String, dynamic>.from(json['extracted_data'])
          : null,
      createdAt: json['created_at'] ?? '',
    );
  }
}

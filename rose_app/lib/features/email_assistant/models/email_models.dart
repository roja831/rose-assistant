class EmailAssistantStatus {
  final bool enabled;
  final bool requiresApproval;
  final String connectedEmail;
  final String imapHost;
  final int imapPort;
  final bool hasCredentials;
  final int syncIntervalMinutes;
  final String? lastSyncedAt;

  const EmailAssistantStatus({
    required this.enabled,
    required this.requiresApproval,
    required this.connectedEmail,
    this.imapHost = 'imap.gmail.com',
    this.imapPort = 993,
    this.hasCredentials = true,
    required this.syncIntervalMinutes,
    this.lastSyncedAt,
  });

  factory EmailAssistantStatus.fromJson(Map<String, dynamic> json) {
    return EmailAssistantStatus(
      enabled: json['enabled'] ?? true,
      requiresApproval: json['requires_approval'] ?? true,
      connectedEmail: json['connected_email'] ?? 'roja.seb.2004@gmail.com',
      imapHost: json['imap_host'] ?? 'imap.gmail.com',
      imapPort: json['imap_port'] ?? 993,
      hasCredentials: json['has_credentials'] ?? true,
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

  bool get isPendingApproval =>
      status.toLowerCase() == 'pending approval' ||
      (status.toLowerCase() != 'executed' &&
       status.toLowerCase() != 'completed' &&
       status.toLowerCase() != 'dismissed' &&
       (isWorkDeliverable || category.toLowerCase() == 'action item') &&
       !hasDeliverable);

  bool get isExecuted =>
      status.toLowerCase() == 'executed' || status.toLowerCase() == 'completed';

  bool get isDismissed =>
      status.toLowerCase() == 'dismissed';

  String? get taskTitle => extractedData?['task_title'] as String?;
  String? get eventTitle => extractedData?['event_title'] as String?;
  String? get dueDate => extractedData?['due_date'] as String?;
  String? get priority => extractedData?['priority'] as String?;
  double? get amount => (extractedData?['amount'] as num?)?.toDouble();
  String? get deliverableUrl => (extractedData?['deliverable_url'] ?? extractedData?['pdf_url']) as String?;
  String get deliverableType => (extractedData?['deliverable_type'] ?? 'pdf') as String;
  String? get pdfUrl => deliverableUrl;
  bool get hasDeliverable => deliverableUrl != null && deliverableUrl!.isNotEmpty;
  bool get hasPdf => hasDeliverable;
  String? get deliverableTitle =>
      extractedData?['deliverable_title'] as String? ?? taskTitle ?? subject;
  bool get isWorkDeliverable =>
      hasDeliverable ||
      extractedData?['is_work_deliverable'] == true ||
      (draftReply != null && draftReply!.length > 150);

  factory EmailActionLogItem.fromJson(Map<String, dynamic> json) {
    return EmailActionLogItem(
      id: json['id'] ?? '',
      sender: json['sender'] ?? 'Unknown Sender',
      subject: json['subject'] ?? 'No Subject',
      snippet: json['snippet'],
      category: json['category'] ?? 'Information',
      actionSummary: json['action_summary'] ?? 'Analyzed by AI',
      status: json['status'] ?? 'Information',
      draftReply: json['draft_reply'],
      extractedData: json['extracted_data'] != null
          ? Map<String, dynamic>.from(json['extracted_data'])
          : null,
      createdAt: json['created_at'] ?? '',
    );
  }
}

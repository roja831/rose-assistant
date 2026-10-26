import 'dart:async';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:android_intent_plus/android_intent.dart';
import 'package:open_file/open_file.dart';
import 'package:path_provider/path_provider.dart';
import 'package:http/http.dart' as http;
import 'package:share_plus/share_plus.dart';

import '../../../core/constants/app_constants.dart';
import '../../../core/services/event_bus_service.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../features/auth/providers/auth_provider.dart';
import '../models/email_models.dart';
import '../providers/email_assistant_provider.dart';

class EmailAssistantScreen extends ConsumerStatefulWidget {
  const EmailAssistantScreen({super.key});

  @override
  ConsumerState<EmailAssistantScreen> createState() =>
      _EmailAssistantScreenState();
}

class _EmailAssistantScreenState extends ConsumerState<EmailAssistantScreen> {
  bool _isSyncing = false;
  String _activeTab = 'all'; // Default to 'all' so all synced emails are visible immediately
  String _searchQuery = '';
  final TextEditingController _searchController = TextEditingController();
  String _sortBy = 'newest'; // 'newest', 'oldest', 'sender_asc', 'sender_desc', 'priority'
  String _selectedSender = 'all';
  final Set<String> _executingLogIds = {};
  StreamSubscription? _eventSub;

  @override
  void initState() {
    super.initState();
    _eventSub = ProactiveEventBus.instance.stream.listen((event) {
      if (event['type'] == 'email_assistant_update') {
        if (mounted) {
          ref.invalidate(emailStatusProvider);
          ref.invalidate(emailLogsProvider);
        }
      }
    });
  }

  @override
  void dispose() {
    _eventSub?.cancel();
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _handleSyncNow() async {
    setState(() => _isSyncing = true);
    final result = await EmailAssistantNotifier.syncInboxNow();
    if (mounted) {
      setState(() => _isSyncing = false);
      ref.invalidate(emailStatusProvider);
      ref.invalidate(emailLogsProvider);

      final bool success = result['success'] == true;
      final int count = result['count'] ?? 0;
      final String msg = success
          ? (count > 0
              ? 'Synced $count new email(s) & completed AI analysis!'
              : 'Inbox is up to date. No new emails found.')
          : (result['message'] ?? 'Sync failed. Please check your credentials.');

      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(msg),
          backgroundColor: success ? const Color(0xFF00CEC9) : AppColors.error,
          duration: const Duration(seconds: 4),
        ),
      );
    }
  }

  Future<void> _handleToggleEnabled(bool val) async {
    await EmailAssistantNotifier.updateSettings(enabled: val);
    ref.invalidate(emailStatusProvider);
  }

  Future<void> _handleApprove(String logId) async {
    if (_executingLogIds.contains(logId)) return;
    setState(() => _executingLogIds.add(logId));

    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Row(
          children: [
            SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
            ),
            SizedBox(width: 12),
            Expanded(
              child: Text(
                'AI is solving the assignment & creating the deliverable PDF...',
                style: TextStyle(color: Colors.white, fontSize: 13),
              ),
            ),
          ],
        ),
        backgroundColor: Color(0xFF0984E3),
        duration: Duration(seconds: 45),
      ),
    );

    final res = await EmailAssistantNotifier.approveAction(logId);
    if (mounted) {
      setState(() => _executingLogIds.remove(logId));
      ScaffoldMessenger.of(context).hideCurrentSnackBar();
      ref.invalidate(emailLogsProvider);
      final msg = res != null
          ? (res['message'] ?? 'Action approved and executed!')
          : 'Failed to approve action.';
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(msg),
          backgroundColor: res != null ? AppColors.success : AppColors.error,
          duration: const Duration(seconds: 4),
        ),
      );
    }
  }

  Future<void> _handleDismiss(String logId) async {
    final success = await EmailAssistantNotifier.dismissAction(logId);
    if (mounted) {
      ref.invalidate(emailLogsProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
              success ? 'Action dismissed.' : 'Failed to dismiss action.'),
          duration: const Duration(seconds: 2),
        ),
      );
    }
  }

  String _extractEmailAddress(String fullString) {
    final match = RegExp(
            r'<([^>]+)>|([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})')
        .firstMatch(fullString);
    return match != null
        ? (match.group(1) ?? match.group(2) ?? fullString)
        : fullString;
  }

  String _extractSenderDisplayName(String sender) {
    final trimmed = sender.trim();
    final angleMatch = RegExp(r'^([^<]+)<').firstMatch(trimmed);
    if (angleMatch != null) {
      final name = angleMatch.group(1)!.trim().replaceAll('"', '').replaceAll("'", "");
      if (name.isNotEmpty) return name;
    }
    final atIndex = trimmed.indexOf('@');
    if (atIndex > 0) {
      final local = trimmed.substring(0, atIndex).trim();
      if (local.isNotEmpty) {
        return local.replaceAll('.', ' ').replaceAll('_', ' ');
      }
    }
    return trimmed;
  }

  String _getSortLabel(String sortBy) {
    switch (sortBy) {
      case 'oldest':
        return 'Sort: Oldest';
      case 'sender_asc':
        return 'Sort: Sender (A-Z)';
      case 'sender_desc':
        return 'Sort: Sender (Z-A)';
      case 'priority':
        return 'Sort: Priority';
      case 'newest':
      default:
        return 'Sort: Newest';
    }
  }

  PopupMenuItem<String> _buildSortMenuItem(
      String value, String label, IconData icon) {
    final isSelected = _sortBy == value;
    return PopupMenuItem<String>(
      value: value,
      child: Row(
        children: [
          Icon(
            icon,
            size: 16,
            color: isSelected ? const Color(0xFF00CEC9) : Colors.white70,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              label,
              style: TextStyle(
                color: isSelected ? const Color(0xFF00CEC9) : Colors.white,
                fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
                fontSize: 13,
              ),
            ),
          ),
          if (isSelected)
            const Icon(Icons.check, size: 14, color: Color(0xFF00CEC9)),
        ],
      ),
    );
  }

  Widget _buildSenderFilterChip(String key, String label, int count) {
    final isSelected = _selectedSender.toLowerCase() == key.toLowerCase();
    return Padding(
      padding: const EdgeInsets.only(right: 6.0),
      child: InkWell(
        onTap: () => setState(() {
          _selectedSender = isSelected && key != 'all' ? 'all' : key;
        }),
        borderRadius: BorderRadius.circular(8),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
          decoration: BoxDecoration(
            color: isSelected
                ? const Color(0xFF00CEC9).withValues(alpha: 0.2)
                : Colors.white.withValues(alpha: 0.04),
            borderRadius: BorderRadius.circular(8),
            border: Border.all(
              color: isSelected
                  ? const Color(0xFF00CEC9)
                  : Colors.white.withValues(alpha: 0.08),
            ),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                label,
                style: TextStyle(
                  color: isSelected ? Colors.white : Colors.white60,
                  fontSize: 11,
                  fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
                ),
              ),
              const SizedBox(width: 4),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                decoration: BoxDecoration(
                  color: isSelected ? const Color(0xFF00CEC9) : Colors.white12,
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  '$count',
                  style: TextStyle(
                    color: isSelected ? Colors.black : Colors.white70,
                    fontSize: 9,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _openGmailPrefilled({
    required String to,
    required String subject,
    required String body,
  }) async {
    final cleanEmail = _extractEmailAddress(to);
    final replySubject = subject.toLowerCase().startsWith('re:')
        ? subject
        : (subject.isEmpty || subject == '(No Subject)'
            ? 'Re: Your Request'
            : 'Re: $subject');

    // Always copy deliverable to clipboard as an instant guarantee
    Clipboard.setData(ClipboardData(text: body));

    // RFC 6068 mailto URI: query values use percent-encoding (%20 for space), NEVER form-url '+'
    final encodedSubject = Uri.encodeComponent(replySubject);
    final encodedBody = Uri.encodeComponent(body);
    final mailtoUrl =
        'mailto:$cleanEmail?subject=$encodedSubject&body=$encodedBody';

    try {
      if (Platform.isAndroid) {
        // Strategy 1: Explicit Gmail Intent via ACTION_SEND.
        // Delivers raw text directly to Gmail Compose without URL length limits or encoding issues.
        try {
          final gmailIntent = AndroidIntent(
            action: 'android.intent.action.SEND',
            package: 'com.google.android.gm',
            type: 'message/rfc822',
            arguments: {
              'android.intent.extra.EMAIL': [cleanEmail],
              'android.intent.extra.SUBJECT': replySubject,
              'android.intent.extra.TEXT': body,
            },
          );
          await gmailIntent.launch();
          if (mounted) {
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(
                content: Text(
                    'Opening Gmail with prefilled reply! (Also copied to clipboard)'),
                backgroundColor: Color(0xFF00CEC9),
                duration: Duration(seconds: 3),
              ),
            );
          }
          return;
        } catch (_) {}

        // Strategy 2: ACTION_SENDTO with properly percent-encoded data URI
        try {
          final sendtoIntent = AndroidIntent(
            action: 'android.intent.action.SENDTO',
            data: mailtoUrl,
          );
          await sendtoIntent.launch();
          if (mounted) {
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(
                content: Text(
                    'Opening Email App with prefilled reply! (Also copied to clipboard)'),
                backgroundColor: Color(0xFF00CEC9),
                duration: Duration(seconds: 3),
              ),
            );
          }
          return;
        } catch (_) {}
      }
    } catch (_) {}

    try {
      // Strategy 3: Standard url_launcher fallback
      final mailtoUri = Uri.parse(mailtoUrl);
      if (await canLaunchUrl(mailtoUri)) {
        await launchUrl(mailtoUri, mode: LaunchMode.externalApplication);
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
              content: Text('Opening mail app... Deliverable copied to clipboard!'),
              backgroundColor: Color(0xFF00CEC9),
              duration: Duration(seconds: 3),
            ),
          );
        }
      } else {
        throw Exception('Cannot launch mail client');
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
                'Could not launch email app. Complete reply copied to clipboard!'),
            backgroundColor: Color(0xFF00CEC9),
            duration: Duration(seconds: 4),
          ),
        );
      }
    }
  }

  Future<void> _handleViewDeliverable(EmailActionLogItem log) async {
    String? delivUrl = log.deliverableUrl;
    if (delivUrl == null || delivUrl.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Generating ${log.deliverableType.toUpperCase()} deliverable...'),
          duration: const Duration(seconds: 2),
        ),
      );
      final res = await EmailAssistantNotifier.generateDeliverable(log.id);
      delivUrl = (res?['deliverable_url'] ?? res?['pdf_url']) as String?;
      ref.invalidate(emailLogsProvider);
    }

    if (delivUrl == null || delivUrl.isEmpty) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Failed to generate deliverable.'),
            backgroundColor: AppColors.error,
          ),
        );
      }
      return;
    }

    try {
      final fullUrl = ApiConstants.baseUrl.replaceAll(RegExp(r'/$'), '') + delivUrl;
      final tempDir = await getTemporaryDirectory();
      final fileName = delivUrl.split('/').last;
      final localFile = File('${tempDir.path}/$fileName');

      final response = await http.get(Uri.parse(fullUrl));
      if (response.statusCode == 200) {
        await localFile.writeAsBytes(response.bodyBytes);
        await OpenFile.open(localFile.path);
      } else {
        throw Exception('Server returned ${response.statusCode}');
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Failed to open deliverable: $e'),
            backgroundColor: AppColors.error,
          ),
        );
      }
    }
  }


  void _showEmailComposerBottomSheet(EmailActionLogItem log) {
    final status = ref.read(emailStatusProvider).value;
    final fromEmail = status?.connectedEmail ?? 'roja.seb.2004@gmail.com';
    final cleanTo = _extractEmailAddress(log.sender);
    final replySubject = log.subject.toLowerCase().startsWith('re:')
        ? log.subject
        : (log.subject.isEmpty || log.subject == '(No Subject)'
            ? 'Re: Your Request'
            : 'Re: ${log.subject}');
    final initialBody = log.draftReply ??
        'Dear ${log.sender},\n\nPlease find attached the requested deliverable.\n\nBest regards,\nRoja Sebastian';

    final toController = TextEditingController(text: cleanTo);
    final subjectController = TextEditingController(text: replySubject);
    final bodyController = TextEditingController(text: initialBody);

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => DraggableScrollableSheet(
        initialChildSize: 0.85,
        minChildSize: 0.5,
        maxChildSize: 0.95,
        builder: (_, scrollController) => Container(
          decoration: const BoxDecoration(
            color: Color(0xFF181920),
            borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
          ),
          padding: EdgeInsets.only(
            left: 20,
            right: 20,
            top: 16,
            bottom: MediaQuery.of(ctx).viewInsets.bottom + 20,
          ),
          child: ListView(
            controller: scrollController,
            children: [
              Center(
                child: Container(
                  width: 40,
                  height: 4,
                  decoration: BoxDecoration(
                    color: Colors.white24,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: const Color(0xFF00CEC9).withValues(alpha: 0.15),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: const Icon(Icons.mark_email_unread_rounded,
                        color: Color(0xFF00CEC9), size: 20),
                  ),
                  const SizedBox(width: 12),
                  const Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Pre-filled Email Composer',
                          style: TextStyle(
                              color: Colors.white,
                              fontSize: 18,
                              fontWeight: FontWeight.bold),
                        ),
                        Text(
                          'Review prefilled addresses and reply with deliverable',
                          style: TextStyle(color: Colors.white54, fontSize: 12),
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    icon: const Icon(Icons.close_rounded, color: Colors.white54),
                    onPressed: () => Navigator.pop(ctx),
                  ),
                ],
              ),
              const SizedBox(height: 18),

              // FROM Field (Prefilled with user's connected account)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.04),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: Colors.white12),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.account_circle_rounded,
                        color: Color(0xFF00CEC9), size: 18),
                    const SizedBox(width: 10),
                    const Text('From:',
                        style: TextStyle(
                            color: Colors.white54,
                            fontSize: 13,
                            fontWeight: FontWeight.bold)),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        fromEmail,
                        style: const TextStyle(
                            color: Colors.white,
                            fontSize: 13,
                            fontWeight: FontWeight.w600),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    Container(
                      padding:
                          const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: AppColors.success.withValues(alpha: 0.2),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: const Text('Connected',
                          style: TextStyle(
                              color: AppColors.success,
                              fontSize: 10,
                              fontWeight: FontWeight.bold)),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 10),

              // TO Field (Prefilled with clean sender email)
              TextField(
                controller: toController,
                style: const TextStyle(color: Colors.white, fontSize: 14),
                decoration: InputDecoration(
                  labelText: 'To',
                  labelStyle:
                      const TextStyle(color: Colors.white60, fontSize: 13),
                  prefixIcon: const Icon(Icons.alternate_email_rounded,
                      color: Colors.white54, size: 18),
                  filled: true,
                  fillColor: Colors.white.withValues(alpha: 0.04),
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide.none),
                  contentPadding:
                      const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                ),
              ),
              const SizedBox(height: 10),

              // SUBJECT Field (Prefilled)
              TextField(
                controller: subjectController,
                style: const TextStyle(color: Colors.white, fontSize: 14),
                decoration: InputDecoration(
                  labelText: 'Subject',
                  labelStyle:
                      const TextStyle(color: Colors.white60, fontSize: 13),
                  prefixIcon: const Icon(Icons.subject_rounded,
                      color: Colors.white54, size: 18),
                  filled: true,
                  fillColor: Colors.white.withValues(alpha: 0.04),
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide.none),
                  contentPadding:
                      const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                ),
              ),
              const SizedBox(height: 14),

              // ATTACHMENT CARD
              if (log.hasDeliverable) ...[
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: const Color(0xFF00CEC9).withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(
                        color: const Color(0xFF00CEC9).withValues(alpha: 0.3)),
                  ),
                  child: Row(
                    children: [
                      Icon(
                        log.deliverableType == 'pptx'
                            ? Icons.slideshow_rounded
                            : (log.deliverableType == 'docx'
                                ? Icons.description_rounded
                                : Icons.picture_as_pdf_rounded),
                        color: log.deliverableType == 'pptx'
                            ? const Color(0xFFFF7675)
                            : (log.deliverableType == 'docx'
                                ? const Color(0xFF74B9FF)
                                : const Color(0xFF00CEC9)),
                        size: 24,
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              '${log.deliverableTitle ?? "Assignment"}.${log.deliverableType}',
                              style: const TextStyle(
                                  color: Colors.white,
                                  fontSize: 13,
                                  fontWeight: FontWeight.bold),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                            const Text(
                              'Generated Assignment Deliverable • Ready to attach',
                              style: TextStyle(
                                  color: Colors.white54, fontSize: 11),
                            ),
                          ],
                        ),
                      ),
                      TextButton.icon(
                        onPressed: () => _handleViewDeliverable(log),
                        icon: const Icon(Icons.visibility_rounded,
                            size: 14, color: Color(0xFF00CEC9)),
                        label: const Text('View',
                            style: TextStyle(
                                color: Color(0xFF00CEC9), fontSize: 12)),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 14),
              ] else ...[
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.03),
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: Colors.white10),
                  ),
                  child: const Row(
                    children: [
                      Icon(Icons.info_outline_rounded,
                          color: Colors.white38, size: 16),
                      SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'No deliverable attached. (Press "Approve & Execute" on this email to generate the assignment).',
                          style:
                              TextStyle(color: Colors.white54, fontSize: 11),
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 14),
              ],

              // MESSAGE BODY FIELD
              const Text('Message Body:',
                  style: TextStyle(
                      color: Colors.white70,
                      fontSize: 12,
                      fontWeight: FontWeight.bold)),
              const SizedBox(height: 6),
              TextField(
                controller: bodyController,
                maxLines: 6,
                style: const TextStyle(
                    color: Colors.white, fontSize: 13, height: 1.4),
                decoration: InputDecoration(
                  filled: true,
                  fillColor: Colors.white.withValues(alpha: 0.05),
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide.none),
                  contentPadding: const EdgeInsets.all(14),
                ),
              ),
              const SizedBox(height: 18),

              // SEND BUTTONS
              Row(
                children: [
                  Expanded(
                    child: ElevatedButton.icon(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF00CEC9),
                        foregroundColor: Colors.black,
                        padding: const EdgeInsets.symmetric(vertical: 14),
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12)),
                      ),
                      onPressed: () {
                        Navigator.pop(ctx);
                        _launchGmailWithPrefill(
                          to: toController.text.trim(),
                          subject: subjectController.text.trim(),
                          body: bodyController.text.trim(),
                          deliverableUrl:
                              log.hasDeliverable ? log.deliverableUrl : null,
                        );
                      },
                      icon: Icon(
                          log.hasDeliverable
                              ? Icons.attach_file_rounded
                              : Icons.send_rounded,
                          size: 18),
                      label: Text(
                        log.hasDeliverable
                            ? 'Send in Gmail (+ Attach)'
                            : 'Send in Gmail',
                        style: const TextStyle(
                            fontWeight: FontWeight.bold, fontSize: 13),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  IconButton(
                    style: IconButton.styleFrom(
                      backgroundColor: Colors.white.withValues(alpha: 0.08),
                      padding: const EdgeInsets.all(12),
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12)),
                    ),
                    icon:
                        const Icon(Icons.copy_rounded, color: Colors.white70),
                    tooltip: 'Copy message text',
                    onPressed: () {
                      Clipboard.setData(
                          ClipboardData(text: bodyController.text));
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                            content:
                                Text('Email message copied to clipboard!'),
                            duration: Duration(seconds: 2)),
                      );
                    },
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _launchGmailWithPrefill({
    required String to,
    required String subject,
    required String body,
    String? deliverableUrl,
  }) async {
    final cleanEmail = _extractEmailAddress(to);
    Clipboard.setData(ClipboardData(text: body));

    // If an assignment deliverable is attached, download and attach it
    if (deliverableUrl != null && deliverableUrl.isNotEmpty) {
      try {
        final fullUrl =
            ApiConstants.baseUrl.replaceAll(RegExp(r'/$'), '') + deliverableUrl;
        final tempDir = await getTemporaryDirectory();
        final fileName = deliverableUrl.split('/').last;
        final localFile = File('${tempDir.path}/$fileName');

        if (!await localFile.exists()) {
          final response = await http.get(Uri.parse(fullUrl));
          if (response.statusCode == 200) {
            await localFile.writeAsBytes(response.bodyBytes);
          }
        }

        if (await localFile.exists()) {
          await Share.shareXFiles(
            [XFile(localFile.path)],
            text: body,
            subject: subject,
          );
          return;
        }
      } catch (e) {
        debugPrint('[EMAIL_ASSISTANT] Share error: $e');
      }
    }

    // Direct prefilled Gmail Compose
    await _openGmailPrefilled(to: cleanEmail, subject: subject, body: body);
  }


  void _showConfigureCredentialsDialog(EmailAssistantStatus status) {
    final emailController =
        TextEditingController(text: status.connectedEmail);
    final passwordController = TextEditingController();

    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF1E1F28),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: const Row(
          children: [
            Icon(Icons.mail_lock_rounded, color: Color(0xFF00CEC9)),
            SizedBox(width: 10),
            Text('Connect Email Account',
                style: TextStyle(color: Colors.white, fontSize: 18)),
          ],
        ),
        // Fix for Overflow 2: Wrap with SingleChildScrollView so keyboard never causes 79px bottom overflow
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Enter your email and Google App Password to fetch and analyze your real emails via secure IMAP.',
                style: TextStyle(color: Colors.white70, fontSize: 13),
              ),
              const SizedBox(height: 16),
              TextField(
                controller: emailController,
                style: const TextStyle(color: Colors.white),
                decoration: InputDecoration(
                  labelText: 'Email Address',
                  labelStyle: const TextStyle(color: Colors.white60),
                  prefixIcon:
                      const Icon(Icons.email_outlined, color: Colors.white54),
                  filled: true,
                  fillColor: Colors.white.withValues(alpha: 0.05),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(12),
                    borderSide: BorderSide.none,
                  ),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: passwordController,
                obscureText: true,
                style: const TextStyle(color: Colors.white),
                decoration: InputDecoration(
                  labelText: 'Google App Password',
                  hintText: '16-character app password',
                  hintStyle:
                      const TextStyle(color: Colors.white30, fontSize: 12),
                  labelStyle: const TextStyle(color: Colors.white60),
                  prefixIcon:
                      const Icon(Icons.key_rounded, color: Colors.white54),
                  filled: true,
                  fillColor: Colors.white.withValues(alpha: 0.05),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(12),
                    borderSide: BorderSide.none,
                  ),
                ),
              ),
              const SizedBox(height: 10),
              const Text(
                'To generate an App Password: Google Account > Security > 2-Step Verification > App Passwords.',
                style: TextStyle(color: Colors.white38, fontSize: 11),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel', style: TextStyle(color: Colors.white60)),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
              backgroundColor: const Color(0xFF00CEC9),
              foregroundColor: Colors.black,
              shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(10)),
            ),
            onPressed: () async {
              final newEmail = emailController.text.trim();
              final newPass = passwordController.text.trim();
              Navigator.pop(ctx);
              if (newEmail.isNotEmpty) {
                await EmailAssistantNotifier.updateSettings(
                  connectedEmail: newEmail,
                  appPassword: newPass.isNotEmpty ? newPass : null,
                );
                ref.invalidate(emailStatusProvider);
                if (mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(
                      content: Text('Email settings updated!'),
                      backgroundColor: AppColors.success,
                    ),
                  );
                }
              }
            },
            child: const Text('Save & Connect'),
          ),
        ],
      ),
    );
  }

  void _showEmailDetail(EmailActionLogItem log) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => DraggableScrollableSheet(
        initialChildSize: 0.85,
        minChildSize: 0.4,
        maxChildSize: 0.95,
        builder: (_, scrollController) => Container(
          decoration: const BoxDecoration(
            color: Color(0xFF181920),
            borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
          ),
          child: ListView(
            controller: scrollController,
            padding: const EdgeInsets.all(20),
            children: [
              Center(
                child: Container(
                  width: 40,
                  height: 4,
                  decoration: BoxDecoration(
                    color: Colors.white24,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  _buildCategoryBadge(log.category),
                  const Spacer(),
                  _buildStatusBadge(log.status),
                ],
              ),
              const SizedBox(height: 12),
              Text(
                log.subject,
                style: const TextStyle(
                  color: Colors.white,
                  fontWeight: FontWeight.bold,
                  fontSize: 18,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                'From: ${log.sender}',
                style: const TextStyle(color: Colors.white70, fontSize: 13),
              ),
              Text(
                'Received: ${_formatDate(log.createdAt)}',
                style: const TextStyle(color: Colors.white38, fontSize: 12),
              ),
              const SizedBox(height: 16),

              // AI Analysis Box
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: const Color(0xFF00CEC9).withValues(alpha: 0.1),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(
                    color: const Color(0xFF00CEC9).withValues(alpha: 0.3),
                  ),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Row(
                      children: [
                        Icon(Icons.auto_awesome,
                            color: Color(0xFF00CEC9), size: 16),
                        SizedBox(width: 8),
                        Text(
                          'AI ANALYSIS & ACTION PLAN',
                          style: TextStyle(
                            color: Color(0xFF00CEC9),
                            fontSize: 12,
                            fontWeight: FontWeight.bold,
                            letterSpacing: 1.1,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Text(
                      log.actionSummary,
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 14,
                        height: 1.4,
                      ),
                    ),
                    if (log.taskTitle != null) ...[
                      const SizedBox(height: 10),
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(Icons.check_circle_outline,
                              color: Color(0xFF00CEC9), size: 16),
                          const SizedBox(width: 6),
                          Expanded(
                            child: Text(
                              'Action: ${log.taskTitle}',
                              style: const TextStyle(
                                color: Colors.white70,
                                fontSize: 13,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                    if (log.dueDate != null) ...[
                      const SizedBox(height: 4),
                      Row(
                        children: [
                          const Icon(Icons.schedule,
                              color: Colors.white54, size: 14),
                          const SizedBox(width: 6),
                          Text(
                            'Due: ${log.dueDate}',
                            style: const TextStyle(
                                color: Colors.white54, fontSize: 12),
                          ),
                        ],
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(height: 16),

              // Email Content Snippet
              const Text(
                'EMAIL CONTENT PREVIEW',
                style: TextStyle(
                  color: Colors.white54,
                  fontSize: 11,
                  fontWeight: FontWeight.bold,
                  letterSpacing: 1.1,
                ),
              ),
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.04),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: Colors.white10),
                ),
                child: Text(
                  log.snippet ?? '(No preview available)',
                  style: const TextStyle(
                    color: Colors.white70,
                    fontSize: 13,
                    height: 1.4,
                  ),
                ),
              ),
              const SizedBox(height: 16),

              // WORK DELIVERABLE & AI DRAFT REPLY
              if (log.draftReply != null && log.draftReply!.isNotEmpty) ...[
                Row(
                  children: [
                    const Icon(Icons.description_rounded,
                        color: Color(0xFF00CEC9), size: 16),
                    const SizedBox(width: 6),
                    const Text(
                      'AI WORK DELIVERABLE & REPLY',
                      style: TextStyle(
                        color: Color(0xFF00CEC9),
                        fontSize: 11,
                        fontWeight: FontWeight.bold,
                        letterSpacing: 1.1,
                      ),
                    ),
                    const Spacer(),
                    IconButton(
                      icon: const Icon(Icons.copy_rounded,
                          size: 16, color: Colors.white54),
                      tooltip: 'Copy Deliverable Text',
                      onPressed: () {
                        Clipboard.setData(ClipboardData(text: log.draftReply!));
                        ScaffoldMessenger.of(context).showSnackBar(
                          const SnackBar(
                            content: Text('Deliverable copied to clipboard!'),
                            duration: Duration(seconds: 2),
                          ),
                        );
                      },
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.05),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(
                      color: const Color(0xFF00CEC9).withValues(alpha: 0.2),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        log.draftReply!,
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 13,
                          height: 1.45,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 12),

                // Action Buttons for executed emails: Reply & View Deliverable
                if (!log.isPendingApproval) ...[
                  Row(
                    children: [
                      // Open Pre-filled Email Composer
                      Expanded(
                        child: ElevatedButton.icon(
                          onPressed: () => _showEmailComposerBottomSheet(log),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: const Color(0xFF00CEC9),
                            foregroundColor: Colors.black,
                            padding: const EdgeInsets.symmetric(vertical: 12),
                            shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(12),
                            ),
                          ),
                          icon: Icon(
                              log.hasDeliverable
                                  ? Icons.attach_file_rounded
                                  : Icons.send_rounded,
                              size: 16),
                          label: Text(log.hasDeliverable
                              ? 'Reply + Attach'
                              : 'Reply in Gmail'),
                        ),
                      ),
                      if (log.hasDeliverable) ...[
                        const SizedBox(width: 10),
                        // View Deliverable Button (Available only once executed)
                        Expanded(
                          child: ElevatedButton.icon(
                            onPressed: () => _handleViewDeliverable(log),
                            style: ElevatedButton.styleFrom(
                              backgroundColor: log.deliverableType == 'pptx'
                                  ? const Color(0xFFE17055)
                                  : (log.deliverableType == 'docx'
                                      ? const Color(0xFF0984E3)
                                      : const Color(0xFF6C5CE7)),
                              foregroundColor: Colors.white,
                              padding: const EdgeInsets.symmetric(vertical: 12),
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(12),
                              ),
                            ),
                            icon: Icon(
                              log.deliverableType == 'pptx'
                                  ? Icons.slideshow_rounded
                                  : (log.deliverableType == 'docx'
                                      ? Icons.description_rounded
                                      : Icons.picture_as_pdf_rounded),
                              size: 16,
                            ),
                            label: Text(
                              'View ${log.deliverableType.toUpperCase()}',
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                  const SizedBox(height: 16),
                ],
              ],

              // Pending Approval Actions (Approve & Execute or Dismiss)
              if (log.isPendingApproval) ...[
                const Divider(color: Colors.white12),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton(
                        onPressed: () {
                          Navigator.pop(ctx);
                          _handleDismiss(log.id);
                        },
                        style: OutlinedButton.styleFrom(
                          foregroundColor: Colors.white70,
                          side: const BorderSide(color: Colors.white24),
                          padding: const EdgeInsets.symmetric(vertical: 8),
                          minimumSize: const Size(0, 36),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(10),
                          ),
                        ),
                        child: const Text('Dismiss', style: TextStyle(fontSize: 12)),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: ElevatedButton.icon(
                        onPressed: () {
                          Navigator.pop(ctx);
                          _handleApprove(log.id);
                        },
                        style: ElevatedButton.styleFrom(
                          backgroundColor: AppColors.success,
                          foregroundColor: Colors.black,
                          padding: const EdgeInsets.symmetric(vertical: 8),
                          minimumSize: const Size(0, 36),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(10),
                          ),
                        ),
                        icon: const Icon(Icons.check_rounded, size: 15),
                        label: const Text('Approve & Execute',
                            style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                      ),
                    ),
                  ],
                ),
              ],
              const SizedBox(height: 20),
            ],
          ),
        ),
      ),
    );
  }

  Color _categoryColor(String category) {
    switch (category.toLowerCase()) {
      case 'security alert':
        return const Color(0xFFFF7675);
      case 'meeting request':
        return const Color(0xFF00CEC9);
      case 'action item':
        return const Color(0xFFFFA502);
      case 'billing/invoice':
      case 'billing':
        return const Color(0xFFFDCB6E);
      default:
        return const Color(0xFF74B9FF);
    }
  }

  Widget _buildCategoryBadge(String category) {
    final catColor = _categoryColor(category);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: catColor.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: catColor.withValues(alpha: 0.4)),
      ),
      child: Text(
        category,
        style: TextStyle(
          color: catColor,
          fontSize: 11,
          fontWeight: FontWeight.bold,
        ),
      ),
    );
  }

  Color _statusColor(String status) {
    switch (status.toLowerCase()) {
      case 'completed':
      case 'executed':
        return AppColors.success;
      case 'pending approval':
        return const Color(0xFFFFB347);
      case 'dismissed':
        return Colors.white38;
      default:
        return Colors.white70;
    }
  }

  Widget _buildStatusBadge(String status) {
    final stColor = _statusColor(status);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: stColor.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(6),
      ),
      child: Text(
        status,
        style: TextStyle(
          color: stColor,
          fontSize: 11,
          fontWeight: FontWeight.w600,
        ),
      ),
    );
  }

  String _formatDate(String isoString) {
    try {
      final dt = DateTime.parse(isoString);
      return DateFormat('MMM d, h:mm a').format(dt.toLocal());
    } catch (_) {
      return isoString;
    }
  }

  @override
  Widget build(BuildContext context) {
    final statusAsync = ref.watch(emailStatusProvider);
    final logsAsync = ref.watch(emailLogsProvider);
    final currentUser = ref.watch(currentUserProvider);
    final loggedInEmail = currentUser?.email ?? '';

    return ModuleScaffold(
      title: 'Email Assistant',
      icon: Icons.mark_email_unread_rounded,
      accentColor: const Color(0xFF00CEC9),
      actions: [
        PopupMenuButton<String>(
          icon: const Icon(Icons.more_vert, color: Colors.white70),
          color: const Color(0xFF222430),
          onSelected: (val) async {
            if (val == 'settings') {
              statusAsync.whenData((status) {
                _showConfigureCredentialsDialog(status);
              });
            } else if (val == 'clear') {
              final confirm = await showDialog<bool>(
                context: context,
                builder: (ctx) => AlertDialog(
                  backgroundColor: const Color(0xFF1E1F28),
                  title: const Text('Clear All Logs?',
                      style: TextStyle(color: Colors.white)),
                  content: const Text(
                    'This will clear previously analyzed email logs. You can re-sync anytime.',
                    style: TextStyle(color: Colors.white70),
                  ),
                  actions: [
                    TextButton(
                      onPressed: () => Navigator.pop(ctx, false),
                      child: const Text('Cancel'),
                    ),
                    ElevatedButton(
                      style: ElevatedButton.styleFrom(
                          backgroundColor: Colors.redAccent),
                      onPressed: () => Navigator.pop(ctx, true),
                      child: const Text('Clear'),
                    ),
                  ],
                ),
              );
              if (confirm == true) {
                await EmailAssistantNotifier.clearAllLogs();
                ref.invalidate(emailLogsProvider);
              }
            }
          },
          itemBuilder: (ctx) => [
            const PopupMenuItem(
              value: 'settings',
              child: Row(
                children: [
                  Icon(Icons.settings, color: Colors.white70, size: 18),
                  SizedBox(width: 8),
                  Text('Email Credentials',
                      style: TextStyle(color: Colors.white)),
                ],
              ),
            ),
            const PopupMenuItem(
              value: 'clear',
              child: Row(
                children: [
                  Icon(Icons.delete_sweep, color: Colors.redAccent, size: 18),
                  SizedBox(width: 8),
                  Text('Clear Synced Logs',
                      style: TextStyle(color: Colors.redAccent)),
                ],
              ),
            ),
          ],
        ),
      ],
      children: [
        // 1. Header & Connected Real Email Account Card
        statusAsync.when(
          data: (status) {
            final displayEmail = status.connectedEmail.isNotEmpty
                ? status.connectedEmail
                : (loggedInEmail.isNotEmpty ? loggedInEmail : 'roja.seb.2004@gmail.com');

            return GlassCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: const Color(0xFF00CEC9).withValues(alpha: 0.2),
                          shape: BoxShape.circle,
                        ),
                        child: const Icon(
                          Icons.mail_rounded,
                          color: Color(0xFF00CEC9),
                          size: 22,
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              displayEmail,
                              style: const TextStyle(
                                color: Colors.white,
                                fontWeight: FontWeight.bold,
                                fontSize: 15,
                              ),
                            ),
                            const SizedBox(height: 2),
                            Row(
                              children: [
                                Container(
                                  width: 8,
                                  height: 8,
                                  decoration: BoxDecoration(
                                    shape: BoxShape.circle,
                                    color: status.hasCredentials
                                        ? AppColors.success
                                        : Colors.amber,
                                  ),
                                ),
                                const SizedBox(width: 6),
                                Expanded(
                                  child: Text(
                                    status.hasCredentials
                                        ? 'Live Gmail IMAP Connected • SSL'
                                        : 'Credentials required',
                                    style: TextStyle(
                                      color: Colors.white.withValues(alpha: 0.7),
                                      fontSize: 12,
                                    ),
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                      IconButton(
                        icon: const Icon(Icons.edit_outlined,
                            size: 18, color: Colors.white54),
                        tooltip: 'Configure Account',
                        onPressed: () =>
                            _showConfigureCredentialsDialog(status),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          status.lastSyncedAt != null
                              ? 'Last synced: ${_formatDate(status.lastSyncedAt!)}'
                              : 'Not synced yet.',
                          style: TextStyle(
                            color: Colors.white.withValues(alpha: 0.5),
                            fontSize: 12,
                          ),
                        ),
                      ),
                      ElevatedButton.icon(
                        onPressed: _isSyncing ? null : _handleSyncNow,
                        style: ElevatedButton.styleFrom(
                          backgroundColor: const Color(0xFF00CEC9),
                          foregroundColor: Colors.black,
                          padding: const EdgeInsets.symmetric(
                              horizontal: 14, vertical: 10),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12),
                          ),
                        ),
                        icon: _isSyncing
                            ? const SizedBox(
                                width: 14,
                                height: 14,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: Colors.black,
                                ),
                              )
                            : const Icon(Icons.flash_on_rounded, size: 16),
                        label: Text(_isSyncing ? 'Syncing...' : 'Sync Inbox'),
                      ),
                    ],
                  ),
                ],
              ),
            );
          },
          loading: () => const GlassCard(
            child: SizedBox(
              height: 80,
              child: Center(
                child: CircularProgressIndicator(color: Color(0xFF00CEC9)),
              ),
            ),
          ),
          error: (_, __) => const SizedBox(),
        ),

        const SizedBox(height: 12),

        // 2. Settings & Guardrail Controls
        statusAsync.when(
          data: (status) => GlassCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'AI INBOX CONTROLS',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                    color: Colors.white54,
                    letterSpacing: 1.1,
                  ),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  activeThumbColor: const Color(0xFF00CEC9),
                  title: const Text(
                    'Background Email Processing',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  subtitle: const Text(
                    'AI analyzes real incoming emails for tasks, alerts & events',
                    style: TextStyle(color: Colors.white54, fontSize: 12),
                  ),
                  value: status.enabled,
                  onChanged: _handleToggleEnabled,
                ),
              ],
            ),
          ),
          loading: () => const SizedBox(),
          error: (_, __) => const SizedBox(),
        ),

        const SizedBox(height: 16),

        // 3. Search, Sort, Sender Filter, Segmented Tabs & Activity Feed
        logsAsync.when(
          data: (logs) {
            final pendingCount = logs.where((l) => l.isPendingApproval).length;
            final executedCount = logs.where((l) => l.isExecuted).length;

            // Compute unique senders and counts
            final Map<String, int> senderCounts = {};
            for (final log in logs) {
              final name = _extractSenderDisplayName(log.sender);
              senderCounts[name] = (senderCounts[name] ?? 0) + 1;
            }
            final availableSenders = senderCounts.keys.toList()..sort();

            // 1. Active Tab Filter
            List<EmailActionLogItem> displayedLogs = List.from(logs);
            if (_activeTab == 'pending') {
              displayedLogs = logs.where((l) => l.isPendingApproval).toList();
            } else if (_activeTab == 'history') {
              displayedLogs = logs.where((l) => l.isExecuted).toList();
            }

            // 2. Sender Filter
            if (_selectedSender != 'all') {
              displayedLogs = displayedLogs.where((l) {
                final sName = _extractSenderDisplayName(l.sender).toLowerCase();
                final sRaw = l.sender.toLowerCase();
                final target = _selectedSender.toLowerCase();
                return sName == target || sRaw.contains(target);
              }).toList();
            }

            // 3. Search Filter
            if (_searchQuery.trim().isNotEmpty) {
              final q = _searchQuery.trim().toLowerCase();
              displayedLogs = displayedLogs.where((l) {
                return l.subject.toLowerCase().contains(q) ||
                    l.sender.toLowerCase().contains(q) ||
                    (l.snippet != null && l.snippet!.toLowerCase().contains(q)) ||
                    l.actionSummary.toLowerCase().contains(q) ||
                    (l.taskTitle != null && l.taskTitle!.toLowerCase().contains(q)) ||
                    (l.draftReply != null && l.draftReply!.toLowerCase().contains(q));
              }).toList();
            }

            // 4. Sorting
            displayedLogs.sort((a, b) {
              switch (_sortBy) {
                case 'oldest':
                  return a.createdAt.compareTo(b.createdAt);
                case 'sender_asc':
                  final nameA = _extractSenderDisplayName(a.sender).toLowerCase();
                  final nameB = _extractSenderDisplayName(b.sender).toLowerCase();
                  return nameA.compareTo(nameB);
                case 'sender_desc':
                  final nameA = _extractSenderDisplayName(a.sender).toLowerCase();
                  final nameB = _extractSenderDisplayName(b.sender).toLowerCase();
                  return nameB.compareTo(nameA);
                case 'priority':
                  int rank(EmailActionLogItem item) {
                    final cat = item.category.toLowerCase();
                    if (cat.contains('security')) return 0;
                    if (cat.contains('action')) return 1;
                    if (cat.contains('meeting')) return 2;
                    if (cat.contains('billing')) return 3;
                    return 4;
                  }
                  final rankDiff = rank(a).compareTo(rank(b));
                  if (rankDiff != 0) return rankDiff;
                  return b.createdAt.compareTo(a.createdAt);
                case 'newest':
                default:
                  return b.createdAt.compareTo(a.createdAt);
              }
            });

            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                // Real-time Search Box
                Container(
                  margin: const EdgeInsets.only(bottom: 10),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.05),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: Colors.white.withValues(alpha: 0.1)),
                  ),
                  child: TextField(
                    controller: _searchController,
                    style: const TextStyle(color: Colors.white, fontSize: 13),
                    onChanged: (val) => setState(() => _searchQuery = val),
                    decoration: InputDecoration(
                      hintText: 'Search keyword, subject, or sender...',
                      hintStyle:
                          const TextStyle(color: Colors.white38, fontSize: 13),
                      prefixIcon: const Icon(Icons.search_rounded,
                          color: Color(0xFF00CEC9), size: 18),
                      suffixIcon: _searchQuery.isNotEmpty
                          ? IconButton(
                              icon: const Icon(Icons.close_rounded,
                                  color: Colors.white54, size: 18),
                              onPressed: () {
                                _searchController.clear();
                                setState(() => _searchQuery = '');
                              },
                            )
                          : null,
                      border: InputBorder.none,
                      contentPadding: const EdgeInsets.symmetric(
                          horizontal: 12, vertical: 11),
                      isDense: true,
                    ),
                  ),
                ),

                // Sort and Active Filter Controls
                Row(
                  children: [
                    PopupMenuButton<String>(
                      onSelected: (val) => setState(() => _sortBy = val),
                      color: const Color(0xFF222430),
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12)),
                      itemBuilder: (ctx) => [
                        _buildSortMenuItem('newest', 'Newest First',
                            Icons.schedule_rounded),
                        _buildSortMenuItem('oldest', 'Oldest First',
                            Icons.history_rounded),
                        _buildSortMenuItem('sender_asc', 'Sender (A → Z)',
                            Icons.sort_by_alpha_rounded),
                        _buildSortMenuItem('sender_desc', 'Sender (Z → A)',
                            Icons.sort_by_alpha_rounded),
                        _buildSortMenuItem('priority', 'Priority / Urgency',
                            Icons.priority_high_rounded),
                      ],
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 10, vertical: 6),
                        decoration: BoxDecoration(
                          color: Colors.white.withValues(alpha: 0.06),
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(
                            color: const Color(0xFF00CEC9)
                                .withValues(alpha: 0.3),
                          ),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(Icons.sort_rounded,
                                size: 14, color: Color(0xFF00CEC9)),
                            const SizedBox(width: 5),
                            Text(
                              _getSortLabel(_sortBy),
                              style: const TextStyle(
                                color: Color(0xFF00CEC9),
                                fontSize: 11,
                                fontWeight: FontWeight.bold,
                              ),
                            ),
                            const SizedBox(width: 2),
                            const Icon(Icons.arrow_drop_down,
                                size: 16, color: Color(0xFF00CEC9)),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    if (_selectedSender != 'all' ||
                        _searchQuery.trim().isNotEmpty)
                      InkWell(
                        onTap: () {
                          setState(() {
                            _selectedSender = 'all';
                            _searchQuery = '';
                            _searchController.clear();
                          });
                        },
                        borderRadius: BorderRadius.circular(8),
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 8, vertical: 6),
                          decoration: BoxDecoration(
                            color: Colors.redAccent.withValues(alpha: 0.15),
                            borderRadius: BorderRadius.circular(8),
                            border: Border.all(
                                color: Colors.redAccent.withValues(alpha: 0.3)),
                          ),
                          child: const Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Text(
                                'Reset Filters',
                                style: TextStyle(
                                    color: Colors.redAccent,
                                    fontSize: 11,
                                    fontWeight: FontWeight.bold),
                              ),
                              SizedBox(width: 3),
                              Icon(Icons.close_rounded,
                                  size: 12, color: Colors.redAccent),
                            ],
                          ),
                        ),
                      ),
                  ],
                ),

                // Available Senders Filter Chips
                if (availableSenders.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  SizedBox(
                    height: 28,
                    child: ListView(
                      scrollDirection: Axis.horizontal,
                      children: [
                        _buildSenderFilterChip(
                            'all', 'All Senders', logs.length),
                        ...availableSenders.map((senderName) {
                          final count = senderCounts[senderName] ?? 0;
                          return _buildSenderFilterChip(
                              senderName, senderName, count);
                        }),
                      ],
                    ),
                  ),
                ],

                const SizedBox(height: 10),

                // Segmented Tabs
                Row(
                  children: [
                    _buildFilterTab(
                      label: 'All Emails',
                      tabKey: 'all',
                      count: logs.length,
                    ),
                    const SizedBox(width: 8),
                    _buildFilterTab(
                      label: 'Needs Approval',
                      tabKey: 'pending',
                      count: pendingCount,
                      countColor: Colors.amber,
                    ),
                    const SizedBox(width: 8),
                    _buildFilterTab(
                      label: 'Executed',
                      tabKey: 'history',
                      count: executedCount,
                    ),
                  ],
                ),

                const SizedBox(height: 12),

                // Email Activity Feed or Filter Empty State
                if (displayedLogs.isEmpty)
                  Center(
                    child: Padding(
                      padding: const EdgeInsets.all(28.0),
                      child: Column(
                        children: [
                          Icon(
                            (_searchQuery.isNotEmpty || _selectedSender != 'all')
                                ? Icons.search_off_rounded
                                : (_activeTab == 'pending'
                                    ? Icons.task_alt_rounded
                                    : Icons.mark_email_read_rounded),
                            size: 42,
                            color: Colors.white.withValues(alpha: 0.3),
                          ),
                          const SizedBox(height: 10),
                          Text(
                            (_searchQuery.isNotEmpty || _selectedSender != 'all')
                                ? 'No emails found matching filters.'
                                : (_activeTab == 'pending'
                                    ? 'No actions pending approval!'
                                    : 'No emails found in this view.'),
                            style: const TextStyle(
                                color: Colors.white70, fontSize: 14),
                            textAlign: TextAlign.center,
                          ),
                          const SizedBox(height: 4),
                          Text(
                            (_searchQuery.isNotEmpty || _selectedSender != 'all')
                                ? 'Try a different keyword or tap "Reset Filters".'
                                : (_activeTab == 'pending'
                                    ? 'Tap "Sync Inbox" to check for new actionable emails.'
                                    : 'Tap "Sync Inbox" to fetch real emails from your inbox.'),
                            style: const TextStyle(
                                color: Colors.white38, fontSize: 12),
                            textAlign: TextAlign.center,
                          ),
                          if (_searchQuery.isNotEmpty || _selectedSender != 'all') ...[
                            const SizedBox(height: 12),
                            TextButton.icon(
                              onPressed: () {
                                setState(() {
                                  _searchQuery = '';
                                  _searchController.clear();
                                  _selectedSender = 'all';
                                });
                              },
                              icon: const Icon(Icons.refresh_rounded,
                                  size: 14, color: Color(0xFF00CEC9)),
                              label: const Text('Reset Filters',
                                  style: TextStyle(
                                      color: Color(0xFF00CEC9), fontSize: 12)),
                            ),
                          ],
                        ],
                      ),
                    ),
                  )
                else
                  Column(
                    children: displayedLogs.map((log) {
                      return Padding(
                        padding: const EdgeInsets.only(bottom: 12.0),
                        child: InkWell(
                          onTap: () => _showEmailDetail(log),
                          borderRadius: BorderRadius.circular(16),
                          child: GlassCard(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                // Header: Category & Status Badge
                                Row(
                                  children: [
                                    _buildCategoryBadge(log.category),
                                    const Spacer(),
                                    _buildStatusBadge(log.status),
                                  ],
                                ),

                                const SizedBox(height: 10),

                                // Real Email Subject
                                Text(
                                  log.subject,
                                  style: const TextStyle(
                                    color: Colors.white,
                                    fontWeight: FontWeight.bold,
                                    fontSize: 15,
                                  ),
                                ),
                                const SizedBox(height: 3),
                                Text(
                                  'From: ${log.sender} • ${_formatDate(log.createdAt)}',
                                  style: TextStyle(
                                    color: Colors.white.withValues(alpha: 0.6),
                                    fontSize: 12,
                                  ),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                ),

                                const SizedBox(height: 10),

                                // AI Action Summary Banner
                                Container(
                                  padding: const EdgeInsets.all(10),
                                  decoration: BoxDecoration(
                                    color: const Color(0xFF00CEC9)
                                        .withValues(alpha: 0.08),
                                    borderRadius: BorderRadius.circular(10),
                                    border: Border.all(
                                      color: const Color(0xFF00CEC9)
                                          .withValues(alpha: 0.2),
                                    ),
                                  ),
                                  child: Row(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      const Icon(
                                        Icons.auto_awesome_rounded,
                                        size: 16,
                                        color: Color(0xFF00CEC9),
                                      ),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                            Text(
                                              log.actionSummary,
                                              style: const TextStyle(
                                                color: Colors.white,
                                                fontSize: 13,
                                                height: 1.35,
                                              ),
                                            ),
                                            if (log.taskTitle != null) ...[
                                              const SizedBox(height: 6),
                                              Text(
                                                'Action: ${log.taskTitle}',
                                                style: const TextStyle(
                                                  color: Color(0xFF00CEC9),
                                                  fontSize: 12,
                                                  fontWeight: FontWeight.bold,
                                                ),
                                              ),
                                            ],
                                          ],
                                        ),
                                      ),
                                    ],
                                  ),
                                ),

                                // Email Snippet Preview
                                if (log.snippet != null &&
                                    log.snippet!.isNotEmpty) ...[
                                  const SizedBox(height: 8),
                                  Text(
                                    log.snippet!,
                                    style: TextStyle(
                                      color:
                                          Colors.white.withValues(alpha: 0.5),
                                      fontSize: 12,
                                    ),
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ],

                                // Deliverable Quick Actions: PDF & Gmail Reply
                                // Action row for Executed / Information emails
                                if (!log.isPendingApproval &&
                                    log.draftReply != null &&
                                    log.draftReply!.isNotEmpty) ...[
                                  const SizedBox(height: 10),
                                  Row(
                                    children: [
                                      OutlinedButton.icon(
                                        onPressed: () =>
                                            _showEmailComposerBottomSheet(log),
                                        style: OutlinedButton.styleFrom(
                                          foregroundColor:
                                              const Color(0xFF00CEC9),
                                          side: const BorderSide(
                                              color: Color(0xFF00CEC9)),
                                          padding: const EdgeInsets.symmetric(
                                              horizontal: 10, vertical: 6),
                                          shape: RoundedRectangleBorder(
                                            borderRadius:
                                                BorderRadius.circular(8),
                                          ),
                                        ),
                                        icon: Icon(
                                            log.hasDeliverable
                                                ? Icons.attach_file_rounded
                                                : Icons.send_rounded,
                                            size: 14),
                                        label: Text(
                                            log.hasDeliverable
                                                ? 'Reply + Attach'
                                                : 'Reply',
                                            style: const TextStyle(fontSize: 12)),
                                      ),
                                      const SizedBox(width: 8),
                                      if (log.hasDeliverable)
                                        OutlinedButton.icon(
                                          onPressed: () =>
                                              _handleViewDeliverable(log),
                                          style: OutlinedButton.styleFrom(
                                            foregroundColor: log.deliverableType == 'pptx'
                                                ? const Color(0xFFFF7675)
                                                : (log.deliverableType == 'docx'
                                                    ? const Color(0xFF74B9FF)
                                                    : const Color(0xFFA29BFE)),
                                            side: BorderSide(
                                                color: log.deliverableType == 'pptx'
                                                    ? const Color(0xFFFF7675)
                                                    : (log.deliverableType == 'docx'
                                                        ? const Color(0xFF74B9FF)
                                                        : const Color(0xFFA29BFE))),
                                            padding: const EdgeInsets.symmetric(
                                                horizontal: 10, vertical: 6),
                                            shape: RoundedRectangleBorder(
                                              borderRadius:
                                                  BorderRadius.circular(8),
                                            ),
                                          ),
                                          icon: Icon(
                                              log.deliverableType == 'pptx'
                                                  ? Icons.slideshow_rounded
                                                  : (log.deliverableType == 'docx'
                                                      ? Icons.description_rounded
                                                      : Icons.picture_as_pdf_rounded),
                                              size: 14),
                                          label: Text('View ${log.deliverableType.toUpperCase()}',
                                              style: const TextStyle(fontSize: 12)),
                                        ),
                                    ],
                                  ),
                                ],

                                // Pending Approval Actions - Compact Size
                                if (log.isPendingApproval) ...[
                                  const SizedBox(height: 10),
                                  Row(
                                    mainAxisAlignment: MainAxisAlignment.end,
                                    children: [
                                      OutlinedButton(
                                        onPressed: () => _handleDismiss(log.id),
                                        style: OutlinedButton.styleFrom(
                                          foregroundColor: Colors.white70,
                                          side: const BorderSide(
                                              color: Colors.white24),
                                          padding: const EdgeInsets.symmetric(
                                              horizontal: 10, vertical: 5),
                                          minimumSize: const Size(0, 30),
                                          tapTargetSize: MaterialTapTargetSize
                                              .shrinkWrap,
                                          shape: RoundedRectangleBorder(
                                            borderRadius:
                                                BorderRadius.circular(8),
                                          ),
                                        ),
                                        child: const Text('Dismiss',
                                            style: TextStyle(fontSize: 11)),
                                      ),
                                      const SizedBox(width: 8),
                                      ElevatedButton.icon(
                                        onPressed: () =>
                                            _handleApprove(log.id),
                                        style: ElevatedButton.styleFrom(
                                          backgroundColor: AppColors.success,
                                          foregroundColor: Colors.black,
                                          padding: const EdgeInsets.symmetric(
                                              horizontal: 10, vertical: 5),
                                          minimumSize: const Size(0, 30),
                                          tapTargetSize: MaterialTapTargetSize
                                              .shrinkWrap,
                                          shape: RoundedRectangleBorder(
                                            borderRadius:
                                                BorderRadius.circular(8),
                                          ),
                                        ),
                                        icon: const Icon(Icons.check_rounded,
                                            size: 14),
                                        label: const Text(
                                          'Approve & Execute',
                                          style: TextStyle(
                                              fontSize: 11,
                                              fontWeight: FontWeight.bold),
                                        ),
                                      ),
                                    ],
                                  ),
                                ],
                              ],
                            ),
                          ),
                        ),
                      );
                    }).toList(),
                  ),
              ],
            );
          },
          loading: () => const Center(
            child: Padding(
              padding: EdgeInsets.all(32.0),
              child: CircularProgressIndicator(color: Color(0xFF00CEC9)),
            ),
          ),
          error: (err, _) => Center(
            child: Padding(
              padding: const EdgeInsets.all(24.0),
              child: Text(
                'Failed to load action logs. Please pull to refresh or sync.',
                style: TextStyle(color: Colors.white.withValues(alpha: 0.5)),
              ),
            ),
          ),
        ),
      ],
    );
  }

  // Fix for Overflow 1: Uses Flexible + FittedBox so text automatically scales down on smaller screens
  Widget _buildFilterTab({
    required String label,
    required String tabKey,
    int? count,
    Color? countColor,
  }) {
    final isSelected = _activeTab == tabKey;
    return Expanded(
      child: GestureDetector(
        onTap: () => setState(() => _activeTab = tabKey),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 200),
          padding: const EdgeInsets.symmetric(vertical: 8, horizontal: 4),
          decoration: BoxDecoration(
            color: isSelected
                ? const Color(0xFF00CEC9).withValues(alpha: 0.2)
                : Colors.white.withValues(alpha: 0.05),
            borderRadius: BorderRadius.circular(10),
            border: Border.all(
              color: isSelected
                  ? const Color(0xFF00CEC9)
                  : Colors.white.withValues(alpha: 0.1),
            ),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            mainAxisSize: MainAxisSize.min,
            children: [
              Flexible(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    label,
                    style: TextStyle(
                      color: isSelected ? Colors.white : Colors.white60,
                      fontSize: 12,
                      fontWeight:
                          isSelected ? FontWeight.bold : FontWeight.normal,
                    ),
                    maxLines: 1,
                  ),
                ),
              ),
              if (count != null && count > 0) ...[
                const SizedBox(width: 4),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
                  decoration: BoxDecoration(
                    color: countColor ?? Colors.white24,
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    '$count',
                    style: const TextStyle(
                      color: Colors.black,
                      fontSize: 10,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

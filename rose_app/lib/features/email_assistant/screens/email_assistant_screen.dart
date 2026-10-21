import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../providers/email_assistant_provider.dart';

class EmailAssistantScreen extends ConsumerStatefulWidget {
  const EmailAssistantScreen({super.key});

  @override
  ConsumerState<EmailAssistantScreen> createState() =>
      _EmailAssistantScreenState();
}

class _EmailAssistantScreenState extends ConsumerState<EmailAssistantScreen> {
  bool _isSyncing = false;

  Future<void> _handleSyncNow() async {
    setState(() => _isSyncing = true);
    final success = await EmailAssistantNotifier.syncInboxNow();
    if (mounted) {
      setState(() => _isSyncing = false);
      ref.invalidate(emailStatusProvider);
      ref.invalidate(emailLogsProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(success
              ? 'Inbox synced & AI actions processed!'
              : 'Sync failed. Please try again.'),
          backgroundColor: success ? const Color(0xFF00CEC9) : AppColors.error,
        ),
      );
    }
  }

  Future<void> _handleToggleEnabled(bool val) async {
    await EmailAssistantNotifier.updateSettings(enabled: val);
    ref.invalidate(emailStatusProvider);
  }

  Future<void> _handleToggleApproval(bool val) async {
    await EmailAssistantNotifier.updateSettings(requiresApproval: val);
    ref.invalidate(emailStatusProvider);
  }

  Future<void> _handleApprove(String logId) async {
    final success = await EmailAssistantNotifier.approveAction(logId);
    if (mounted) {
      ref.invalidate(emailLogsProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(success
              ? 'Action approved and executed!'
              : 'Failed to approve action.'),
          backgroundColor: success ? AppColors.success : AppColors.error,
        ),
      );
    }
  }

  Color _categoryColor(String category) {
    switch (category.toLowerCase()) {
      case 'meeting request':
        return const Color(0xFF00CEC9);
      case 'action item':
        return const Color(0xFFFF7675);
      case 'billing/invoice':
      case 'billing':
        return const Color(0xFFFDCB6E);
      default:
        return const Color(0xFF74B9FF);
    }
  }

  Color _statusColor(String status) {
    switch (status.toLowerCase()) {
      case 'completed':
      case 'executed':
        return AppColors.success;
      case 'pending approval':
        return const Color(0xFFFFB347);
      default:
        return Colors.white70;
    }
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

    return ModuleScaffold(
      title: 'Email Assistant',
      icon: Icons.mark_email_unread_rounded,
      accentColor: const Color(0xFF00CEC9),
      actions: [
        IconButton(
          icon: _isSyncing
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(
                    strokeWidth: 2,
                    color: Colors.white,
                  ),
                )
              : const Icon(Icons.sync_rounded, color: Colors.white),
          tooltip: 'Sync Inbox Now',
          onPressed: _isSyncing ? null : _handleSyncNow,
        ),
      ],
      children: [
        // 1. Header & Connected Account Card
        statusAsync.when(
          data: (status) => GlassCard(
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
                        Icons.alternate_email_rounded,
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
                            status.connectedEmail,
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
                                  color: status.enabled
                                      ? AppColors.success
                                      : Colors.amber,
                                ),
                              ),
                              const SizedBox(width: 6),
                              Text(
                                status.enabled
                                    ? 'AI Auto-Worker Active (${status.syncIntervalMinutes}m interval)'
                                    : 'AI Inbox Worker Paused',
                                style: TextStyle(
                                  color: Colors.white.withValues(alpha: 0.7),
                                  fontSize: 12,
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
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
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12),
                        ),
                      ),
                      icon: const Icon(Icons.flash_on_rounded, size: 16),
                      label: Text(_isSyncing ? 'Syncing...' : 'Sync Inbox'),
                    ),
                  ],
                ),
              ],
            ),
          ),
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
                  'AI WORKER SETTINGS',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                    color: Colors.white54,
                    letterSpacing: 1.1,
                  ),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  activeColor: const Color(0xFF00CEC9),
                  title: const Text(
                    'Background Email Processing',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  subtitle: const Text(
                    'Automatically extract tasks, meetings, and bills from unread emails',
                    style: TextStyle(color: Colors.white54, fontSize: 12),
                  ),
                  value: status.enabled,
                  onChanged: _handleToggleEnabled,
                ),
                const Divider(color: Colors.white12),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  activeColor: const Color(0xFF00CEC9),
                  title: const Text(
                    'Require Manual Approval',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  subtitle: const Text(
                    'Ask for 1-tap confirmation before executing task/calendar actions',
                    style: TextStyle(color: Colors.white54, fontSize: 12),
                  ),
                  value: status.requiresApproval,
                  onChanged: _handleToggleApproval,
                ),
              ],
            ),
          ),
          loading: () => const SizedBox(),
          error: (_, __) => const SizedBox(),
        ),

        const SizedBox(height: 16),

        // 3. Activity Feed / Action Log
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 4.0),
          child: Row(
            children: [
              const Text(
                'AI ACTION ACTIVITY LOG',
                style: TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.bold,
                  color: Colors.white54,
                  letterSpacing: 1.1,
                ),
              ),
              const Spacer(),
              logsAsync.maybeWhen(
                data: (logs) => Text(
                  '${logs.length} logged',
                  style: const TextStyle(color: Colors.white38, fontSize: 12),
                ),
                orElse: () => const SizedBox(),
              ),
            ],
          ),
        ),

        const SizedBox(height: 8),

        logsAsync.when(
          data: (logs) {
            if (logs.isEmpty) {
              return Center(
                child: Padding(
                  padding: const EdgeInsets.all(32.0),
                  child: Column(
                    children: [
                      Icon(
                        Icons.mark_email_read_rounded,
                        size: 48,
                        color: Colors.white.withValues(alpha: 0.3),
                      ),
                      const SizedBox(height: 12),
                      const Text(
                        'No email actions logged yet.',
                        style: TextStyle(color: Colors.white70, fontSize: 15),
                      ),
                      const SizedBox(height: 4),
                      const Text(
                        'Tap "Sync Inbox" or wait for the background AI worker.',
                        style: TextStyle(color: Colors.white38, fontSize: 12),
                      ),
                    ],
                  ),
                ),
              );
            }

            return Column(
              children: logs.map((log) {
                final catColor = _categoryColor(log.category);
                final stColor = _statusColor(log.status);

                return Padding(
                  padding: const EdgeInsets.only(bottom: 10.0),
                  child: GlassCard(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        // Header Row: Category Badge & Status
                        Row(
                          children: [
                            Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 8,
                                vertical: 3,
                              ),
                              decoration: BoxDecoration(
                                color: catColor.withValues(alpha: 0.15),
                                borderRadius: BorderRadius.circular(6),
                                border: Border.all(
                                    color: catColor.withValues(alpha: 0.4)),
                              ),
                              child: Text(
                                log.category,
                                style: TextStyle(
                                  color: catColor,
                                  fontSize: 11,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                            ),
                            const Spacer(),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 8,
                                vertical: 3,
                              ),
                              decoration: BoxDecoration(
                                color: stColor.withValues(alpha: 0.15),
                                borderRadius: BorderRadius.circular(6),
                              ),
                              child: Text(
                                log.status,
                                style: TextStyle(
                                  color: stColor,
                                  fontSize: 11,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                          ],
                        ),

                        const SizedBox(height: 10),

                        // Subject & Sender
                        Text(
                          log.subject,
                          style: const TextStyle(
                            color: Colors.white,
                            fontWeight: FontWeight.bold,
                            fontSize: 15,
                          ),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          'From: ${log.sender} • ${_formatDate(log.createdAt)}',
                          style: TextStyle(
                            color: Colors.white.withValues(alpha: 0.6),
                            fontSize: 12,
                          ),
                        ),

                        const SizedBox(height: 8),

                        // AI Action Summary
                        Container(
                          padding: const EdgeInsets.all(10),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.05),
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Icon(
                                Icons.auto_awesome_rounded,
                                size: 16,
                                color: Color(0xFF00CEC9),
                              ),
                              const SizedBox(width: 8),
                              Expanded(
                                child: Text(
                                  log.actionSummary,
                                  style: const TextStyle(
                                    color: Colors.white,
                                    fontSize: 13,
                                    height: 1.3,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),

                        // Draft Reply if exists
                        if (log.draftReply != null &&
                            log.draftReply!.isNotEmpty) ...[
                          const SizedBox(height: 8),
                          Text(
                            'Draft Reply: "${log.draftReply}"',
                            style: TextStyle(
                              color: Colors.white.withValues(alpha: 0.5),
                              fontSize: 12,
                              fontStyle: FontStyle.italic,
                            ),
                          ),
                        ],

                        // Pending Approval Action Button
                        if (log.status == 'Pending Approval') ...[
                          const SizedBox(height: 12),
                          SizedBox(
                            width: double.infinity,
                            child: ElevatedButton.icon(
                              onPressed: () => _handleApprove(log.id),
                              style: ElevatedButton.styleFrom(
                                backgroundColor: AppColors.success,
                                foregroundColor: Colors.black,
                                shape: RoundedRectangleBorder(
                                  borderRadius: BorderRadius.circular(10),
                                ),
                              ),
                              icon: const Icon(Icons.check_rounded, size: 18),
                              label: const Text('Approve & Execute Action'),
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                );
              }).toList(),
            );
          },
          loading: () => const Center(
            child: Padding(
              padding: EdgeInsets.all(24.0),
              child: CircularProgressIndicator(color: Color(0xFF00CEC9)),
            ),
          ),
          error: (err, _) => Center(
            child: Text(
              'Failed to load action logs.',
              style: TextStyle(color: Colors.white.withValues(alpha: 0.5)),
            ),
          ),
        ),
      ],
    );
  }
}

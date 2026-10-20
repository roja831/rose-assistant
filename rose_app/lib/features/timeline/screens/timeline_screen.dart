import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:table_calendar/table_calendar.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import 'package:intl/intl.dart';

import '../../../shared/widgets/extraction_banner.dart';

class UnifiedTimelineItem {
  final String id;
  final String title;
  final String subtitle;
  final DateTime time;
  final String source;
  final bool remindersEnabled;
  final bool callReminders;
  final int reminderMinutes;
  final String reminderChannel;
  final bool done;

  UnifiedTimelineItem({
    required this.id,
    required this.title,
    required this.subtitle,
    required this.time,
    required this.source,
    required this.remindersEnabled,
    required this.callReminders,
    required this.reminderMinutes,
    this.reminderChannel = 'both',
    this.done = false,
  });

  factory UnifiedTimelineItem.fromJson(Map<String, dynamic> j) {
    final enabled = j['reminders_enabled'] ?? true;
    final calls = j['call_reminders'] ?? true;
    final channel = j['reminder_channel'] ?? (enabled ? (calls ? 'both' : 'notification') : 'none');
    return UnifiedTimelineItem(
      id: j['id'],
      title: j['title'],
      subtitle: j['subtitle'],
      time: DateTime.parse(j['time']),
      source: j['source'],
      remindersEnabled: enabled,
      callReminders: calls,
      reminderMinutes: j['reminder_minutes'] ?? 5,
      reminderChannel: channel,
      done: j['done'] == true,
    );
  }
}

final unifiedTimelineProvider = FutureProvider.family<List<UnifiedTimelineItem>, DateTime>((ref, selectedDay) async {
  try {
    final dateStr = DateFormat('yyyy-MM-dd').format(selectedDay);
    final res = await ApiService.instance.get('${ApiConstants.timeline}/daily?date=$dateStr');
    return (res.data as List).map((e) => UnifiedTimelineItem.fromJson(e)).toList();
  } catch (e) {
    return [];
  }
});

class TimelineScreen extends ConsumerStatefulWidget {
  const TimelineScreen({super.key});
  @override
  ConsumerState<TimelineScreen> createState() => _TimelineScreenState();
}

class _TimelineScreenState extends ConsumerState<TimelineScreen> {
  DateTime _selectedDay = DateTime.now();
  CalendarFormat _calendarFormat = CalendarFormat.week;
  final Set<String> _completedIds = {};
  String _selectedFilter = 'all';

  IconData _getSourceIcon(String source) {
    switch (source.toLowerCase()) {
      case 'medication':
        return Icons.medication_rounded;
      case 'expense':
        return Icons.payments_rounded;
      case 'shopping':
        return Icons.shopping_bag_rounded;
      case 'bill':
        return Icons.receipt_long_rounded;
      case 'routine':
        return Icons.coffee_rounded;
      case 'task':
        return Icons.task_alt_rounded;
      case 'birthday':
        return Icons.cake_rounded;
      case 'calendar_event':
        return Icons.event_rounded;
      case 'reminder':
        return Icons.alarm_rounded;
      default:
        return Icons.schedule_rounded;
    }
  }

  Color _getSourceColor(String source) {
    switch (source.toLowerCase()) {
      case 'medication':
        return const Color(0xFF00B894); // Teal / emerald
      case 'expense':
        return const Color(0xFFE67E22); // Vibrant Warm Amber
      case 'shopping':
        return const Color(0xFF1ABC9C); // Mint
      case 'bill':
        return const Color(0xFFE74C3C); // Red / Coral
      case 'routine':
        return const Color(0xFF9B51E0); // Purple / violet
      case 'task':
        return const Color(0xFFF39C12); // Amber
      case 'birthday':
        return const Color(0xFFFF4081); // Bright Pink / Rose
      case 'calendar_event':
        return const Color(0xFF3498DB); // Blue
      case 'reminder':
        return const Color(0xFF6C63FF); // Indigo
      default:
        return AppColors.roseCyan;
    }
  }

  String _getSourceBadge(String source, String subtitle) {
    switch (source.toLowerCase()) {
      case 'medication':
        return 'Medication';
      case 'expense':
        return 'Expense';
      case 'shopping':
        return 'Shopping';
      case 'bill':
        return 'Bill';
      case 'routine':
        return 'Routine';
      case 'task':
        return 'Task';
      case 'birthday':
        return 'Birthday';
      case 'calendar_event':
        return 'Calendar';
      case 'reminder':
        return 'Reminder';
      default:
        return subtitle;
    }
  }

  bool _filterItem(UnifiedTimelineItem item) {
    final src = item.source.toLowerCase();
    if (src == 'expense') return false; // Expenses are excluded from timeline
    if (_selectedFilter == 'all') return true;
    if (_selectedFilter == 'medication') return src == 'medication';
    if (_selectedFilter == 'shopping') return src == 'shopping';
    if (_selectedFilter == 'bill') return src == 'bill';
    if (_selectedFilter == 'routine') return src == 'routine' || item.subtitle.toLowerCase().contains('routine');
    if (_selectedFilter == 'task') return src == 'task';
    if (_selectedFilter == 'events') return src == 'calendar_event' || src == 'birthday';
    return true;
  }

  Future<void> _markComplete(UnifiedTimelineItem item) async {
    // Optimistic local update
    setState(() => _completedIds.add(item.id));
    try {
      await ApiService.instance.post(
        '${ApiConstants.timeline}/complete/${item.source}/${item.id}',
        data: {},
      );
      // Refresh after a short delay so the item moves to completed section
      await Future.delayed(const Duration(milliseconds: 600));
      ref.invalidate(unifiedTimelineProvider(_selectedDay));
    } catch (e) {
      setState(() => _completedIds.remove(item.id));
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Could not complete: $e')));
      }
    }
  }

  Future<void> _deleteItem(UnifiedTimelineItem item) async {
    try {
      await ApiService.instance.delete('${ApiConstants.timeline}/${item.source}/${item.id}');
      ref.invalidate(unifiedTimelineProvider(_selectedDay));
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Delete failed: $e')));
    }
  }

  Future<void> _updatePreferences({
    required UnifiedTimelineItem item,
    required String title,
    required String channel,
    required int minutes,
    required TimeOfDay newTime,
  }) async {
    try {
      final enabled = channel != 'none';
      final callReminders = channel == 'call' || channel == 'both';
      final dt = DateTime(item.time.year, item.time.month, item.time.day, newTime.hour, newTime.minute);
      final payload = {
        'id': item.id,
        'source': item.source,
        'title': title,
        'reminders_enabled': enabled,
        'call_reminders': callReminders,
        'reminder_channel': channel,
        'reminder_minutes': minutes,
        'time': dt.toIso8601String(),
      };

      await ApiService.instance.put('${ApiConstants.timeline}/preferences', data: payload);
      ref.invalidate(unifiedTimelineProvider(_selectedDay));
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Item updated successfully')),
        );
      }
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Failed to update: $e')));
    }
  }

  void _showSettingsDialog(UnifiedTimelineItem item) {
    final titleController = TextEditingController(text: item.title);
    String selectedChannel = item.reminderChannel;
    if (selectedChannel.isEmpty) {
      selectedChannel = item.remindersEnabled ? (item.callReminders ? 'both' : 'notification') : 'none';
    }
    int selectedMinutes = item.reminderMinutes > 0 ? item.reminderMinutes : 5;
    TimeOfDay selectedTime = TimeOfDay.fromDateTime(item.time);

    showDialog(
      context: context,
      builder: (context) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            final sourceColor = _getSourceColor(item.source);
            final formattedTime = selectedTime.format(context);

            return AlertDialog(
              backgroundColor: AppColors.darkSurface,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
              title: Row(
                children: [
                  Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: sourceColor.withValues(alpha: 0.15),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(_getSourceIcon(item.source), color: sourceColor, size: 20),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(
                      'Edit ${item.subtitle}',
                      style: const TextStyle(
                        color: AppColors.darkTextPrimary,
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                ],
              ),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('Title / Name', style: TextStyle(color: AppColors.darkTextSecondary, fontSize: 12, fontWeight: FontWeight.w600)),
                    const SizedBox(height: 6),
                    TextField(
                      controller: titleController,
                      style: const TextStyle(color: Colors.white),
                      decoration: InputDecoration(
                        filled: true,
                        fillColor: AppColors.darkGlassBorder.withValues(alpha: 0.15),
                        hintText: 'Enter title...',
                        hintStyle: const TextStyle(color: Colors.white38),
                        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(12),
                          borderSide: const BorderSide(color: AppColors.darkGlassBorder),
                        ),
                        enabledBorder: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(12),
                          borderSide: const BorderSide(color: AppColors.darkGlassBorder),
                        ),
                        focusedBorder: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(12),
                          borderSide: const BorderSide(color: AppColors.roseCyan, width: 1.5),
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                    const Text('Event Time', style: TextStyle(color: AppColors.darkTextSecondary, fontSize: 12, fontWeight: FontWeight.w600)),
                    const SizedBox(height: 6),
                    InkWell(
                      onTap: () async {
                        final tod = await showTimePicker(
                          context: context,
                          initialTime: selectedTime,
                        );
                        if (tod != null) {
                          setDialogState(() => selectedTime = tod);
                        }
                      },
                      borderRadius: BorderRadius.circular(12),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                        decoration: BoxDecoration(
                          color: AppColors.darkGlassBorder.withValues(alpha: 0.15),
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(color: AppColors.darkGlassBorder),
                        ),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Row(
                              children: [
                                const Icon(Icons.access_time_rounded, color: AppColors.roseCyan, size: 20),
                                const SizedBox(width: 10),
                                Text(
                                  formattedTime,
                                  style: const TextStyle(color: Colors.white, fontSize: 15, fontWeight: FontWeight.w600),
                                ),
                              ],
                            ),
                            const Text('Change', style: TextStyle(color: AppColors.roseCyan, fontSize: 13, fontWeight: FontWeight.bold)),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(height: 20),
                    const Text('Reminder Type', style: TextStyle(color: AppColors.darkTextSecondary, fontSize: 12, fontWeight: FontWeight.w600)),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        _buildReminderTypeChip(
                          label: 'Notification',
                          icon: Icons.notifications_active_rounded,
                          value: 'notification',
                          selected: selectedChannel == 'notification',
                          onTap: () => setDialogState(() => selectedChannel = 'notification'),
                        ),
                        _buildReminderTypeChip(
                          label: 'Call',
                          icon: Icons.phone_in_talk_rounded,
                          value: 'call',
                          selected: selectedChannel == 'call',
                          onTap: () => setDialogState(() => selectedChannel = 'call'),
                        ),
                        _buildReminderTypeChip(
                          label: 'Both',
                          icon: Icons.notification_add_rounded,
                          value: 'both',
                          selected: selectedChannel == 'both',
                          onTap: () => setDialogState(() => selectedChannel = 'both'),
                        ),
                        _buildReminderTypeChip(
                          label: 'Off',
                          icon: Icons.notifications_off_rounded,
                          value: 'none',
                          selected: selectedChannel == 'none',
                          onTap: () => setDialogState(() => selectedChannel = 'none'),
                        ),
                      ],
                    ),
                    if (selectedChannel != 'none') ...[
                      const SizedBox(height: 20),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          const Text('Remind Before', style: TextStyle(color: AppColors.darkTextSecondary, fontSize: 12, fontWeight: FontWeight.w600)),
                          Text(
                            '$selectedMinutes min before',
                            style: const TextStyle(color: AppColors.roseCyan, fontSize: 13, fontWeight: FontWeight.bold),
                          ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      Row(
                        children: [5, 10, 15, 30, 60].map((mins) {
                          final isSel = selectedMinutes == mins;
                          return Expanded(
                            child: Padding(
                              padding: const EdgeInsets.symmetric(horizontal: 2),
                              child: GestureDetector(
                                onTap: () => setDialogState(() => selectedMinutes = mins),
                                child: Container(
                                  padding: const EdgeInsets.symmetric(vertical: 8),
                                  decoration: BoxDecoration(
                                    color: isSel ? AppColors.roseCyan.withValues(alpha: 0.25) : AppColors.darkGlassBorder.withValues(alpha: 0.15),
                                    borderRadius: BorderRadius.circular(10),
                                    border: Border.all(
                                      color: isSel ? AppColors.roseCyan : AppColors.darkGlassBorder,
                                      width: isSel ? 1.5 : 1,
                                    ),
                                  ),
                                  alignment: Alignment.center,
                                  child: Text(
                                    '${mins}m',
                                    style: TextStyle(
                                      color: isSel ? Colors.white : AppColors.darkTextSecondary,
                                      fontSize: 12,
                                      fontWeight: isSel ? FontWeight.bold : FontWeight.normal,
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          );
                        }).toList(),
                      ),
                      const SizedBox(height: 10),
                      Slider(
                        value: selectedMinutes.toDouble().clamp(1.0, 120.0),
                        min: 1,
                        max: 120,
                        divisions: 119,
                        activeColor: AppColors.roseCyan,
                        inactiveColor: AppColors.darkGlassBorder,
                        onChanged: (v) => setDialogState(() => selectedMinutes = v.toInt()),
                      ),
                    ],
                  ],
                ),
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(context),
                  child: const Text('Cancel', style: TextStyle(color: AppColors.darkTextSecondary)),
                ),
                ElevatedButton(
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.roseCyan,
                    foregroundColor: Colors.black,
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                  ),
                  onPressed: () {
                    final newTitle = titleController.text.trim();
                    Navigator.pop(context);
                    _updatePreferences(
                      item: item,
                      title: newTitle.isNotEmpty ? newTitle : item.title,
                      channel: selectedChannel,
                      minutes: selectedMinutes,
                      newTime: selectedTime,
                    );
                  },
                  child: const Text('Save', style: TextStyle(fontWeight: FontWeight.bold)),
                ),
              ],
            );
          },
        );
      },
    );
  }

  Widget _buildReminderTypeChip({
    required String label,
    required IconData icon,
    required String value,
    required bool selected,
    required VoidCallback onTap,
  }) {
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: selected ? AppColors.roseCyan.withValues(alpha: 0.22) : AppColors.darkGlassBorder.withValues(alpha: 0.15),
          borderRadius: BorderRadius.circular(12),
          border: Border.all(
            color: selected ? AppColors.roseCyan : AppColors.darkGlassBorder,
            width: selected ? 1.5 : 1,
          ),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 16, color: selected ? AppColors.roseCyan : AppColors.darkTextSecondary),
            const SizedBox(width: 6),
            Text(
              label,
              style: TextStyle(
                fontSize: 12,
                fontWeight: selected ? FontWeight.bold : FontWeight.normal,
                color: selected ? Colors.white : AppColors.darkTextSecondary,
              ),
            ),
          ],
        ),
      ),
    );
  }

  void _showAddEventDialog() {
    String title = '';
    String type = 'one_time';
    TimeOfDay selectedTime = TimeOfDay.now();

    showDialog(
      context: context,
      builder: (context) {
        return StatefulBuilder(
          builder: (context, setState) {
            return AlertDialog(
              backgroundColor: AppColors.darkSurface,
              title: const Text('Add Timeline Item', style: TextStyle(color: AppColors.darkTextPrimary)),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(
                      style: const TextStyle(color: AppColors.darkTextPrimary),
                      decoration: const InputDecoration(
                        labelText: 'Title',
                        labelStyle: TextStyle(color: AppColors.darkTextSecondary),
                        enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: AppColors.darkGlassBorder)),
                      ),
                      onChanged: (v) => title = v,
                    ),
                    const SizedBox(height: 16),
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Event Time', style: TextStyle(color: AppColors.darkTextPrimary)),
                      trailing: TextButton(
                        onPressed: () async {
                          final tod = await showTimePicker(context: context, initialTime: selectedTime);
                          if (tod != null) setState(() => selectedTime = tod);
                        },
                        child: Text(selectedTime.format(context), style: const TextStyle(color: AppColors.roseCyan)),
                      ),
                    ),
                    DropdownButtonFormField<String>(
                      dropdownColor: AppColors.darkSurface,
                      initialValue: type,
                      style: const TextStyle(color: AppColors.darkTextPrimary),
                      decoration: const InputDecoration(
                        labelText: 'Type',
                        labelStyle: TextStyle(color: AppColors.darkTextSecondary),
                        enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: AppColors.darkGlassBorder)),
                      ),
                      items: const [
                        DropdownMenuItem(value: 'one_time', child: Text('One-Time Event')),
                        DropdownMenuItem(value: 'routine', child: Text('Daily Routine (Every day)')),
                        DropdownMenuItem(value: 'task', child: Text('Task')),
                      ],
                      onChanged: (v) {
                        if (v != null) setState(() => type = v);
                      },
                    ),
                  ],
                ),
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(context),
                  child: const Text('Cancel', style: TextStyle(color: AppColors.darkTextSecondary)),
                ),
                TextButton(
                  onPressed: () async {
                    if (title.isEmpty) return;
                    Navigator.pop(context);
                    final dt = DateTime(_selectedDay.year, _selectedDay.month, _selectedDay.day, selectedTime.hour, selectedTime.minute);
                    try {
                      if (type == 'task') {
                        await ApiService.instance.post(ApiConstants.tasks, data: {
                          'title': title,
                          'deadline': dt.toIso8601String(),
                        });
                      } else {
                        await ApiService.instance.post(ApiConstants.timeline, data: {
                          'title': title,
                          'type': type,
                          'start_time': dt.toIso8601String(),
                          'recurrence': type == 'routine' ? 'daily' : null,
                        });
                      }
                      ref.invalidate(unifiedTimelineProvider(_selectedDay));
                      } catch (e) {
                        if (context.mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Failed to add: $e')));
                        }
                      }
                  },
                  child: const Text('Add', style: TextStyle(color: AppColors.roseCyan)),
                ),
              ],
            );
          },
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final unifiedAsync = ref.watch(unifiedTimelineProvider(_selectedDay));

    return ModuleScaffold(
      title: 'Life Timeline',
      icon: Icons.timeline_rounded,
      accentColor: const Color(0xFF4ECDC4),
      actions: [
        IconButton(
          icon: const Icon(Icons.add_circle_outline, color: AppColors.roseCyan),
          onPressed: _showAddEventDialog,
        )
      ],
      children: [
        const ExtractionBanner(category: 'habit'),
        const ExtractionBanner(category: 'timeline'),
        GlassCard(
          padding: const EdgeInsets.all(8),
          child: TableCalendar(
            firstDay: DateTime.now().subtract(const Duration(days: 365)),
            lastDay: DateTime.now().add(const Duration(days: 365)),
            focusedDay: _selectedDay,
            calendarFormat: _calendarFormat,
            selectedDayPredicate: (day) => isSameDay(day, _selectedDay),
            onDaySelected: (selected, focused) => setState(() => _selectedDay = selected),
            onFormatChanged: (format) => setState(() => _calendarFormat = format),
            calendarStyle: const CalendarStyle(
              selectedDecoration: BoxDecoration(shape: BoxShape.circle, gradient: AppColors.primaryGradient),
              todayDecoration: BoxDecoration(shape: BoxShape.circle, color: AppColors.rosePurple),
              defaultTextStyle: TextStyle(color: AppColors.darkTextPrimary),
              weekendTextStyle: TextStyle(color: AppColors.roseBlue),
            ),
            headerStyle: HeaderStyle(
              formatButtonDecoration: BoxDecoration(borderRadius: BorderRadius.circular(12), border: Border.all(color: AppColors.darkGlassBorder)),
              formatButtonTextStyle: const TextStyle(fontSize: 12),
              titleTextStyle: Theme.of(context).textTheme.titleSmall!.copyWith(fontWeight: FontWeight.w600),
            ),
          ),
        ),
        const SizedBox(height: 16),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              _buildFilterChip('all', 'All', Icons.apps_rounded, AppColors.roseCyan),
              const SizedBox(width: 8),
              _buildFilterChip('medication', 'Medications', Icons.medication_rounded, const Color(0xFF00B894)),
              const SizedBox(width: 8),
              _buildFilterChip('shopping', 'Shopping Trips', Icons.shopping_bag_rounded, const Color(0xFF1ABC9C)),
              const SizedBox(width: 8),
              _buildFilterChip('bill', 'Bills', Icons.receipt_long_rounded, const Color(0xFFE74C3C)),
              const SizedBox(width: 8),
              _buildFilterChip('routine', 'Routines', Icons.coffee_rounded, const Color(0xFF9B51E0)),
              const SizedBox(width: 8),
              _buildFilterChip('task', 'Tasks', Icons.task_alt_rounded, const Color(0xFFF39C12)),
              const SizedBox(width: 8),
              _buildFilterChip('events', 'Events & Birthdays', Icons.cake_rounded, const Color(0xFFFF4081)),
            ],
          ),
        ),
        const SizedBox(height: 16),
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Text('Daily Activities & Schedule', style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
            Text(DateFormat('EEEE, MMM d').format(_selectedDay), style: const TextStyle(color: AppColors.roseCyan, fontSize: 12, fontWeight: FontWeight.w500)),
          ],
        ),
        const SizedBox(height: 8),
        unifiedAsync.when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, __) => Center(child: Text('Error: $e', style: const TextStyle(color: AppColors.error))),
          data: (allUnified) {
            final unified = allUnified.where(_filterItem).toList();
            if (unified.isEmpty) {
              return GlassCard(
                padding: const EdgeInsets.all(24),
                child: Center(
                  child: Column(
                    children: [
                      Icon(Icons.schedule_rounded, color: AppColors.darkTextSecondary.withValues(alpha: 0.5), size: 36),
                      const SizedBox(height: 8),
                      Text(
                        _selectedFilter == 'all'
                            ? 'No events, routines, tasks, or medications for this day.'
                            : 'No $_selectedFilter items found for this day.',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(color: AppColors.darkTextSecondary),
                      ),
                    ],
                  ),
                ),
              );
            }
            return Column(
              children: unified.map((e) => Dismissible(
                key: Key('timeline_${e.id}_${e.source}'),
                direction: DismissDirection.endToStart,
                background: Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  decoration: BoxDecoration(
                    color: AppColors.error.withValues(alpha: 0.8),
                    borderRadius: BorderRadius.circular(16),
                  ),
                  alignment: Alignment.centerRight,
                  padding: const EdgeInsets.only(right: 20),
                  child: const Icon(Icons.delete_outline, color: Colors.white),
                ),
                onDismissed: (_) => _deleteItem(e),
                child: Builder(builder: (context) {
                  final isDone = e.done || _completedIds.contains(e.id);
                  final sourceColor = _getSourceColor(e.source);
                  final sourceIcon = _getSourceIcon(e.source);
                  final sourceBadge = _getSourceBadge(e.source, e.subtitle);
                  return GestureDetector(
                    onTap: () {
                      if (!isDone) _markComplete(e);
                    },
                    onLongPress: () => _showSettingsDialog(e),
                    child: AnimatedOpacity(
                      opacity: isDone ? 0.55 : 1.0,
                      duration: const Duration(milliseconds: 300),
                      child: GlassCard(
                        margin: const EdgeInsets.only(bottom: 8),
                        padding: const EdgeInsets.all(12),
                        borderColor: isDone ? Colors.green.withValues(alpha: 0.4) : sourceColor.withValues(alpha: 0.25),
                        child: Row(
                          children: [
                            Container(
                              width: 40,
                              height: 40,
                              decoration: BoxDecoration(
                                color: sourceColor.withValues(alpha: 0.15),
                                borderRadius: BorderRadius.circular(10),
                                border: Border.all(color: sourceColor.withValues(alpha: 0.3)),
                              ),
                              child: Icon(sourceIcon, color: sourceColor, size: 20),
                            ),
                            const SizedBox(width: 10),
                            Container(
                              width: 68,
                              alignment: Alignment.centerLeft,
                              child: Text(
                                DateFormat('h:mm a').format(e.time),
                                style: TextStyle(
                                  color: isDone ? Colors.green : sourceColor,
                                  fontWeight: FontWeight.bold,
                                  fontSize: 12,
                                  decoration: isDone ? TextDecoration.lineThrough : null,
                                ),
                              ),
                            ),
                            Container(width: 1, height: 28, color: AppColors.darkGlassBorder, margin: const EdgeInsets.only(right: 10)),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    e.title,
                                    style: TextStyle(
                                      color: isDone ? Colors.white54 : AppColors.darkTextPrimary,
                                      fontWeight: FontWeight.w600,
                                      fontSize: 14,
                                      decoration: isDone ? TextDecoration.lineThrough : null,
                                    ),
                                  ),
                                  const SizedBox(height: 3),
                                  Row(
                                    children: [
                                      Container(
                                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                        decoration: BoxDecoration(
                                          color: sourceColor.withValues(alpha: 0.18),
                                          borderRadius: BorderRadius.circular(6),
                                        ),
                                        child: Text(
                                          sourceBadge,
                                          style: TextStyle(
                                            color: sourceColor,
                                            fontSize: 10,
                                            fontWeight: FontWeight.w600,
                                          ),
                                        ),
                                      ),
                                      const SizedBox(width: 6),
                                      Expanded(
                                        child: Text(
                                          isDone
                                              ? 'Completed'
                                              : (!e.remindersEnabled || e.reminderChannel == 'none'
                                                  ? 'Muted'
                                                  : (e.reminderChannel == 'notification'
                                                      ? 'Notif (${e.reminderMinutes}m)'
                                                      : (e.reminderChannel == 'call'
                                                          ? 'Call (${e.reminderMinutes}m)'
                                                          : 'Call & Notif (${e.reminderMinutes}m)'))),
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            color: isDone ? Colors.green : AppColors.darkTextSecondary,
                                            fontSize: 11,
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                ],
                              ),
                            ),
                            IconButton(
                              icon: Icon(
                                isDone ? Icons.check_circle_rounded : Icons.radio_button_unchecked,
                                color: isDone ? Colors.green : AppColors.darkGlassBorder,
                                size: 22,
                              ),
                              onPressed: () {
                                if (!isDone) _markComplete(e);
                              },
                            ),
                          ],
                        ),
                      ),
                    ),
                  );
                }),
              )).toList(),
            );
          }
        ),
      ],
    );
  }

  Widget _buildFilterChip(String key, String label, IconData icon, Color color) {
    final isSelected = _selectedFilter == key;
    return GestureDetector(
      onTap: () => setState(() => _selectedFilter = key),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        decoration: BoxDecoration(
          color: isSelected ? color.withValues(alpha: 0.22) : AppColors.darkGlassBorder.withValues(alpha: 0.2),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(
            color: isSelected ? color : AppColors.darkGlassBorder,
            width: isSelected ? 1.5 : 1,
          ),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 14, color: isSelected ? color : AppColors.darkTextSecondary),
            const SizedBox(width: 6),
            Text(
              label,
              style: TextStyle(
                fontSize: 12,
                fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
                color: isSelected ? Colors.white : AppColors.darkTextSecondary,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

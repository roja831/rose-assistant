import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../chat/providers/chat_provider.dart';

class Reminder {
  final String id, title, type, status;
  final DateTime time;
  final bool muted;

  const Reminder({
    required this.id,
    required this.title,
    required this.type,
    required this.status,
    required this.time,
    required this.muted,
  });

  factory Reminder.fromJson(Map<String, dynamic> j) => Reminder(
    id: j['id'] ?? '',
    title: j['title'] ?? '',
    type: j['type'] ?? 'reminder_calls',
    status: j['status'] ?? 'scheduled',
    time: DateTime.parse(j['time'] ?? DateTime.now().toIso8601String()),
    muted: j['muted'] ?? false,
  );
}

final remindersProvider = FutureProvider.family<List<Reminder>, String>((ref, filter) async {
  try {
    final res = await ApiService.instance.get('${ApiConstants.reminders}?filter=$filter');
    return (res.data as List).map((e) => Reminder.fromJson(e)).toList();
  } catch (_) {
    return <Reminder>[];
  }
});

class RemindersScreen extends ConsumerStatefulWidget {
  const RemindersScreen({super.key});

  @override
  ConsumerState<RemindersScreen> createState() => _RemindersScreenState();
}

class _RemindersScreenState extends ConsumerState<RemindersScreen> {
  String _selectedFilter = 'all';
  StreamSubscription<String>? _domainChanges;
  final _filters = [
    {'id': 'all', 'label': 'All'},
    {'id': 'reminder_calls', 'label': 'Reminder Calls'},
    {'id': 'scheduled_calls', 'label': 'Scheduled Calls'},
    {'id': 'daily_checkins', 'label': 'Daily Check-ins'},
    {'id': 'personal_calls', 'label': 'Personal Calls'},
    {'id': 'overdue_calls', 'label': 'Overdue Calls'},
  ];

  @override
  void initState() {
    super.initState();
    _domainChanges = ChatIntentBroadcaster.instance.stream.listen((module) {
      if ((module == 'reminder' || module == 'reminders') && mounted) {
        ref.invalidate(remindersProvider(_selectedFilter));
      }
    });
  }

  @override
  void dispose() {
    _domainChanges?.cancel();
    super.dispose();
  }

  Color _getTypeColor(String type) {
    switch (type) {
      case 'reminder_calls':
        return const Color(0xFF6C5CE7);
      case 'scheduled_calls':
        return const Color(0xFF0984E3);
      case 'daily_checkins':
        return const Color(0xFF00B894);
      case 'personal_calls':
        return const Color(0xFFFDCB6E);
      default:
        return Colors.white70;
    }
  }

  String _getTypeLabel(String type) {
    switch (type) {
      case 'reminder_calls':
        return 'Reminder Call';
      case 'scheduled_calls':
        return 'Scheduled Call';
      case 'daily_checkins':
        return 'Daily Check-in';
      case 'personal_calls':
        return 'Personal Call';
      default:
        return 'Reminder';
    }
  }

  Future<void> _deleteReminder(String id) async {
    try {
      await ApiService.instance.delete('${ApiConstants.reminders}/$id');
      ref.invalidate(remindersProvider(_selectedFilter));
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to delete reminder: $e')),
        );
      }
    }
  }

  Future<void> _toggleMute(Reminder r) async {
    try {
      await ApiService.instance.patch(
        '${ApiConstants.reminders}/${r.id}',
        data: {'muted': !r.muted},
      );
      ref.invalidate(remindersProvider(_selectedFilter));
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to update reminder: $e')),
        );
      }
    }
  }

  void _showAddReminderDialog() {
    final titleController = TextEditingController();
    String selectedType = 'reminder_calls';
    DateTime selectedDate = DateTime.now();
    TimeOfDay selectedTime = TimeOfDay.now();

    showDialog(
      context: context,
      builder: (ctx) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            return Dialog(
              backgroundColor: Colors.transparent,
              child: GlassCard(
                padding: const EdgeInsets.all(20),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      'Add Reminder Call',
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.bold,
                            color: Colors.white,
                          ),
                      textAlign: TextAlign.center,
                    ),
                    const SizedBox(height: 16),
                    TextField(
                      controller: titleController,
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'Title',
                        labelStyle: TextStyle(color: Colors.white70),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white30),
                        ),
                        focusedBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white),
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                    DropdownButtonFormField<String>(
                      initialValue: selectedType,
                      dropdownColor: Colors.grey[900],
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'Type',
                        labelStyle: TextStyle(color: Colors.white70),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white30),
                        ),
                      ),
                      items: const [
                        DropdownMenuItem(
                          value: 'reminder_calls',
                          child: Text('Reminder Call'),
                        ),
                        DropdownMenuItem(
                          value: 'scheduled_calls',
                          child: Text('Scheduled Call'),
                        ),
                        DropdownMenuItem(
                          value: 'daily_checkins',
                          child: Text('Daily Check-in'),
                        ),
                        DropdownMenuItem(
                          value: 'personal_calls',
                          child: Text('Personal Call'),
                        ),
                      ],
                      onChanged: (val) {
                        if (val != null) {
                          setDialogState(() => selectedType = val);
                        }
                      },
                    ),
                    const SizedBox(height: 20),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Expanded(
                          child: TextButton.icon(
                            onPressed: () async {
                              final d = await showDatePicker(
                                context: context,
                                initialDate: selectedDate,
                                firstDate: DateTime.now(),
                                lastDate: DateTime.now().add(const Duration(days: 365)),
                              );
                              if (d != null) {
                                setDialogState(() => selectedDate = d);
                              }
                            },
                            icon: const Icon(Icons.calendar_today_rounded, size: 18, color: AppColors.rosePink),
                            label: Text(
                              DateFormat('MMM dd, yyyy').format(selectedDate),
                              style: const TextStyle(color: Colors.white70, fontSize: 13),
                            ),
                          ),
                        ),
                        Expanded(
                          child: TextButton.icon(
                            onPressed: () async {
                              final t = await showTimePicker(
                                context: context,
                                initialTime: selectedTime,
                              );
                              if (t != null) {
                                setDialogState(() => selectedTime = t);
                              }
                            },
                            icon: const Icon(Icons.access_time_rounded, size: 18, color: AppColors.roseBlue),
                            label: Text(
                              selectedTime.format(context),
                              style: const TextStyle(color: Colors.white70, fontSize: 13),
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 24),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.end,
                      children: [
                        TextButton(
                          onPressed: () => Navigator.pop(context),
                          child: const Text('Cancel', style: TextStyle(color: Colors.white70)),
                        ),
                        const SizedBox(width: 8),
                        ElevatedButton(
                          onPressed: () async {
                            if (titleController.text.trim().isEmpty) return;
                            final reminderDateTime = DateTime(
                              selectedDate.year,
                              selectedDate.month,
                              selectedDate.day,
                              selectedTime.hour,
                              selectedTime.minute,
                            );
                            try {
                              await ApiService.instance.post(
                                ApiConstants.reminders,
                                data: {
                                  'title': titleController.text.trim(),
                                  'type': selectedType,
                                  'time': reminderDateTime.toIso8601String(),
                                  'status': 'scheduled',
                                  'muted': false,
                                },
                              );
                              ref.invalidate(remindersProvider(_selectedFilter));
                              if (context.mounted) Navigator.pop(context);
                            } catch (e) {
                              if (!context.mounted) return;
                              ScaffoldMessenger.of(context).showSnackBar(
                                SnackBar(content: Text('Failed to add reminder: $e')),
                              );
                            }
                          },
                          child: const Text('Add'),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            );
          },
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final remindersAsync = ref.watch(remindersProvider(_selectedFilter));

    return ModuleScaffold(
      title: 'Reminders & Calls',
      icon: Icons.notifications_active_rounded,
      accentColor: const Color(0xFF6C5CE7),
      actions: [
        IconButton(
          onPressed: _showAddReminderDialog,
          icon: const Icon(Icons.add_rounded, size: 28),
          tooltip: 'Add Reminder',
        ),
      ],
      children: [
        // Filter row
        Builder(builder: (context) {
          final isDark = Theme.of(context).brightness == Brightness.dark;
          return SizedBox(
            height: 44,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: _filters.length,
              separatorBuilder: (_, __) => const SizedBox(width: 8),
              itemBuilder: (_, i) {
                final filter = _filters[i];
                final isActive = _selectedFilter == filter['id'];
                return GestureDetector(
                  onTap: () => setState(() => _selectedFilter = filter['id']!),
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 200),
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(22),
                      gradient: isActive ? AppColors.primaryGradient : null,
                      color: isActive ? null
                        : (isDark ? Colors.white10 : Colors.black.withValues(alpha: 0.07)),
                      border: Border.all(
                        color: isActive ? Colors.transparent
                          : (isDark ? Colors.white12 : Colors.black12))),
                    child: Text(filter['label']!, style: TextStyle(
                      fontSize: 13, fontWeight: FontWeight.w600,
                      color: isActive ? Colors.white
                        : (isDark ? AppColors.darkTextSecondary : AppColors.lightTextSecondary))),
                  ),
                );
              },
            ),
          );
        }),
        const SizedBox(height: 20),

        remindersAsync.when(
          loading: () => const Center(
            child: Padding(
              padding: EdgeInsets.symmetric(vertical: 40),
              child: CircularProgressIndicator(),
            ),
          ),
          error: (e, _) => Center(
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 40),
              child: Text('Error loading reminders: $e'),
            ),
          ),
          data: (reminders) {
            if (reminders.isEmpty) {
              return GlassCard(
                padding: const EdgeInsets.all(40),
                child: Center(
                  child: Column(
                    children: [
                      const Icon(Icons.notifications_none_rounded, size: 48, color: Color(0xFF6C5CE7)),
                      const SizedBox(height: 12),
                      Text('No reminder calls found', style: Theme.of(context).textTheme.titleSmall),
                      const SizedBox(height: 4),
                      Text('Tap the + button to create one', style: Theme.of(context).textTheme.bodySmall),
                    ],
                  ),
                ),
              );
            }

            return Column(
              children: reminders.map((r) {
                final isOverdue = r.time.isBefore(DateTime.now()) && r.status != 'completed';
                return Dismissible(
                  key: Key(r.id),
                  direction: DismissDirection.endToStart,
                  background: Container(
                    alignment: Alignment.centerRight,
                    padding: const EdgeInsets.only(right: 20),
                    margin: const EdgeInsets.only(bottom: 12),
                    decoration: BoxDecoration(
                      color: AppColors.error.withValues(alpha: 0.8),
                      borderRadius: BorderRadius.circular(20),
                    ),
                    child: const Icon(Icons.delete_rounded, color: Colors.white),
                  ),
                  onDismissed: (_) => _deleteReminder(r.id),
                  child: GlassCard(
                    margin: const EdgeInsets.only(bottom: 12),
                    padding: const EdgeInsets.all(16),
                    child: Row(
                      children: [
                        // Left tag indicating reminder type
                        Container(
                          width: 4,
                          height: 48,
                          decoration: BoxDecoration(
                            color: _getTypeColor(r.type),
                            borderRadius: BorderRadius.circular(2),
                          ),
                        ),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Text(
                                    _getTypeLabel(r.type),
                                    style: TextStyle(
                                      color: _getTypeColor(r.type),
                                      fontSize: 10,
                                      fontWeight: FontWeight.bold,
                                    ),
                                  ),
                                  if (isOverdue) ...[
                                    const SizedBox(width: 8),
                                    Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                      decoration: BoxDecoration(
                                        color: AppColors.error.withValues(alpha: 0.2),
                                        borderRadius: BorderRadius.circular(4),
                                      ),
                                      child: const Text(
                                        'OVERDUE',
                                        style: TextStyle(
                                          color: AppColors.error,
                                          fontSize: 9,
                                          fontWeight: FontWeight.bold,
                                        ),
                                      ),
                                    ),
                                  ],
                                ],
                              ),
                              const SizedBox(height: 6),
                              Text(
                                r.title,
                                style: Theme.of(context).textTheme.titleSmall?.copyWith(
                                      fontWeight: FontWeight.w600,
                                      decoration: r.status == 'completed' ? TextDecoration.lineThrough : null,
                                    ),
                              ),
                              const SizedBox(height: 4),
                              Text(
                                DateFormat('dd MMM yyyy, hh:mm a').format(r.time),
                                style: TextStyle(
                                  fontSize: 11,
                                  color: isOverdue
                                    ? AppColors.error
                                    : Theme.of(context).textTheme.bodySmall?.color,
                                ),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(width: 12),
                        IconButton(
                          onPressed: () => _toggleMute(r),
                          icon: Icon(
                            r.muted ? Icons.notifications_off_rounded : Icons.notifications_active_rounded,
                            color: r.muted ? Colors.white30 : const Color(0xFF6C5CE7),
                            size: 20,
                          ),
                          tooltip: r.muted ? 'Unmute reminder' : 'Mute reminder',
                        ),
                      ],
                    ),
                  ),
                );
              }).toList(),
            );
          },
        ),
      ],
    );
  }
}

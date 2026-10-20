import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/extraction_banner.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../timeline/screens/timeline_screen.dart' show unifiedTimelineProvider;
import '../../../core/constants/app_constants.dart';
import '../../chat/providers/chat_provider.dart' show chatIntentProvider;

enum TaskPriority { low, medium, high, urgent }
enum TaskStatus { active, completed, overdue }

class Task {
  final String id;
  final String title;
  final String? description;
  final TaskPriority priority;
  final TaskStatus status;
  final DateTime? deadline;
  final String? category;
  final List<String> subtasks;
  final int progress;
  final bool remindersEnabled;
  final int reminderMinutes;

  const Task({
    required this.id,
    required this.title,
    this.description,
    this.priority = TaskPriority.medium,
    this.status = TaskStatus.active,
    this.deadline,
    this.category,
    this.subtasks = const [],
    this.progress = 0,
    this.remindersEnabled = true,
    this.reminderMinutes = 5,
  });

  factory Task.fromJson(Map<String, dynamic> json) => Task(
    id: json['id'],
    title: json['title'],
    description: json['description'],
    priority: TaskPriority.values.firstWhere(
      (p) => p.name == json['priority'], orElse: () => TaskPriority.medium),
    status: TaskStatus.values.firstWhere(
      (s) => s.name == json['status'], orElse: () => TaskStatus.active),
    deadline: json['deadline'] != null ? DateTime.parse(json['deadline']) : null,
    category: json['category'],
    subtasks: List<String>.from(json['subtasks'] ?? []),
    progress: json['progress'] ?? 0,
    remindersEnabled: json['reminders_enabled'] ?? true,
    reminderMinutes: json['reminder_minutes'] ?? 5,
  );
}

final tasksProvider = FutureProvider<List<Task>>((ref) async {
  try {
    final res = await ApiService.instance.get(ApiConstants.tasks);
    return (res.data as List).map((e) => Task.fromJson(e)).toList();
  } catch (_) {
    return [];
  }
});

class TasksScreen extends ConsumerStatefulWidget {
  const TasksScreen({super.key});

  @override
  ConsumerState<TasksScreen> createState() => _TasksScreenState();
}

class _TasksScreenState extends ConsumerState<TasksScreen> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      ref.listen<AsyncValue<String>>(chatIntentProvider, (_, next) {
        next.whenData((intent) {
          if (intent == 'task' || intent == 'tasks' || intent == 'assignment' ||
              intent == 'homework' || intent == 'deadline') {
            ref.invalidate(tasksProvider);
            ref.invalidate(unifiedTimelineProvider);
          }
        });
      });
    });
  }

  @override
  Widget build(BuildContext context) {
    final tasksAsync = ref.watch(tasksProvider);

    return Scaffold(
      body: AnimatedGradientBackground(
        child: Stack(
          children: [
            const Positioned(top: -60, right: -40,
              child: GlowOrb(color: Color(0xFF5B8DEF), size: 200, opacity: 0.1)),

            SafeArea(
              child: Column(
                children: [
                  // Header
                  Padding(
                    padding: const EdgeInsets.fromLTRB(20, 16, 20, 16),
                    child: Row(
                      children: [
                        IconButton(
                          onPressed: () => context.pop(),
                          icon: const Icon(Icons.arrow_back_ios_new_rounded)),
                        Text('Tasks',
                          style: Theme.of(context).textTheme.headlineSmall
                            ?.copyWith(fontWeight: FontWeight.w700)),
                        const Spacer(),
                        Container(
                          decoration: BoxDecoration(
                            borderRadius: BorderRadius.circular(12),
                            gradient: AppColors.primaryGradient,
                          ),
                          child: IconButton(
                            onPressed: () => _showAddTaskDialog(context, ref),
                            icon: const Icon(Icons.add, color: Colors.white),
                          ),
                        ),
                      ],
                    ),
                  ),

                  // Extraction Banner
                  const ExtractionBanner(category: 'task'),
                  const SizedBox(height: 8),

                  // Stats summary
                  tasksAsync.when(
                    loading: () => const SizedBox.shrink(),
                    error: (_, __) => const SizedBox.shrink(),
                    data: (tasks) => Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                      child: Row(
                        children: [
                          _StatChip(
                            label: 'Active',
                            count: tasks.where((t) => t.status == TaskStatus.active).length,
                            color: AppColors.roseBlue),
                          const SizedBox(width: 8),
                          _StatChip(
                            label: 'Overdue',
                            count: tasks.where((t) => t.status == TaskStatus.overdue).length,
                            color: AppColors.error),
                          const SizedBox(width: 8),
                          _StatChip(
                            label: 'Done',
                            count: tasks.where((t) => t.status == TaskStatus.completed).length,
                            color: AppColors.success),
                        ],
                      ),
                    ),
                  ),

                  const SizedBox(height: 12),

                  Expanded(
                    child: tasksAsync.when(
                      loading: () => const Center(child: CircularProgressIndicator()),
                      error: (e, _) => Center(child: Text('$e')),
                      data: (tasks) {
                        if (tasks.isEmpty) {
                          return _buildEmptyState(context);
                        }
                        return ListView.builder(
                          padding: const EdgeInsets.symmetric(horizontal: 16),
                          itemCount: tasks.length,
                          itemBuilder: (context, i) {
                            final task = tasks[i];
                            return Dismissible(
                              key: Key(task.id),
                              direction: DismissDirection.endToStart,
                              background: Container(
                                alignment: Alignment.centerRight,
                                padding: const EdgeInsets.only(right: 20),
                                decoration: BoxDecoration(
                                  color: AppColors.error.withValues(alpha: 0.8),
                                  borderRadius: BorderRadius.circular(16),
                                ),
                                child: const Icon(Icons.delete, color: Colors.white),
                              ),
                              onDismissed: (_) async {
                                try {
                                  await ApiService.instance.delete('${ApiConstants.tasks}/${task.id}');
                                  ref.invalidate(tasksProvider);
                                    ref.invalidate(unifiedTimelineProvider);
                                } catch (e) {
                                  if (context.mounted) {
                                    ScaffoldMessenger.of(context).showSnackBar(
                                      SnackBar(content: Text('Failed to delete task: $e')),
                                    );
                                  }
                                }
                              },
                              child: _TaskCard(task: task)
                                .animate(delay: (i * 50).ms).fadeIn().slideX(begin: 0.1),
                            );
                          },
                        );
                      },
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildEmptyState(BuildContext context) {
    return Center(
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          const Icon(Icons.task_alt_rounded, size: 64, color: AppColors.roseBlue),
          const SizedBox(height: 16),
          Text('No tasks yet', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 8),
          Text('Tell ROSE what needs to be done!',
            style: Theme.of(context).textTheme.bodySmall),
        ],
      ).animate().fadeIn(delay: 200.ms),
    );
  }

  void _showAddTaskDialog(BuildContext context, WidgetRef ref) {
    final controller = TextEditingController();
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => Padding(
        padding: EdgeInsets.only(bottom: MediaQuery.of(context).viewInsets.bottom),
        child: GlassCard(
          margin: const EdgeInsets.all(16),
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('New Task', style: Theme.of(context).textTheme.titleLarge
                ?.copyWith(fontWeight: FontWeight.w700)),
              const SizedBox(height: 16),
              TextField(
                controller: controller,
                decoration: const InputDecoration(
                  hintText: 'Describe your task naturally...',
                  prefixIcon: Icon(Icons.task_alt_rounded)),
                autofocus: true,
                maxLines: 3,
                minLines: 1,
              ),
              const SizedBox(height: 16),
              GlassButton(
                label: 'Add Task',
                icon: Icons.add_rounded,
                width: double.infinity,
                onPressed: () async {
                  if (controller.text.trim().isNotEmpty) {
                    await ApiService.instance.post(ApiConstants.tasks,
                      data: {'description': controller.text.trim()});
                    if (context.mounted) {
                      Navigator.pop(context);
                      ref.invalidate(tasksProvider);
                                    ref.invalidate(unifiedTimelineProvider);
                    }
                  }
                },
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _TaskCard extends ConsumerWidget {
  final Task task;
  const _TaskCard({required this.task});

  Color get _priorityColor => switch (task.priority) {
    TaskPriority.urgent => const Color(0xFFFF6B6B),
    TaskPriority.high => const Color(0xFFFF9B6B),
    TaskPriority.medium => const Color(0xFFFFD93D),
    TaskPriority.low => const Color(0xFF4ECDC4),
  };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return GlassCard(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(16),
      child: Row(
        children: [
          Container(
            width: 4,
            height: 60,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(2),
              color: _priorityColor,
            ),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(task.title, style: Theme.of(context).textTheme.titleSmall
                  ?.copyWith(
                    fontWeight: FontWeight.w600,
                    decoration: task.status == TaskStatus.completed
                        ? TextDecoration.lineThrough : null,
                  )),
                if (task.deadline != null) ...[
                  const SizedBox(height: 4),
                  Row(
                    children: [
                      Icon(Icons.access_time_rounded, size: 12,
                        color: task.status == TaskStatus.overdue
                            ? AppColors.error : AppColors.darkTextSecondary),
                      const SizedBox(width: 4),
                      Text(
                        _formatDeadline(task.deadline!),
                        style: TextStyle(
                          fontSize: 11,
                          color: task.status == TaskStatus.overdue
                              ? AppColors.error : AppColors.darkTextSecondary,
                        ),
                      ),
                    ],
                  ),
                ],
                if (task.category != null) ...[
                  const SizedBox(height: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(6),
                      color: AppColors.rosePurple.withValues(alpha: 0.15),
                    ),
                    child: Text(task.category!,
                      style: const TextStyle(
                        fontSize: 10, color: AppColors.rosePurple,
                        fontWeight: FontWeight.w600)),
                  ),
                ],
              ],
            ),
          ),
          Column(
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(8),
                  color: _priorityColor.withValues(alpha: 0.15),
                ),
                child: Text(task.priority.name.toUpperCase(),
                  style: TextStyle(
                    fontSize: 9, fontWeight: FontWeight.w700,
                    color: _priorityColor)),
              ),
              const SizedBox(height: 8),
              const SizedBox(height: 8),
              InkWell(
                onTap: () async {
                  try {
                    final newStatus = task.status == TaskStatus.completed ? 'active' : 'completed';
                    await ApiService.instance.patch(
                      '${ApiConstants.tasks}/${task.id}',
                      data: {'status': newStatus},
                    );
                    ref.invalidate(tasksProvider);
                                    ref.invalidate(unifiedTimelineProvider);
                  } catch (e) {
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text('Failed to update task: $e')),
                      );
                    }
                  }
                },
                child: Icon(
                  task.status == TaskStatus.completed
                      ? Icons.check_circle_rounded
                      : Icons.radio_button_unchecked_rounded,
                  color: task.status == TaskStatus.completed
                      ? AppColors.success : AppColors.darkTextTertiary,
                  size: 28,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  String _formatDeadline(DateTime dt) {
    final now = DateTime.now();
    final diff = dt.difference(now);
    if (diff.inDays == 0) return 'Today ${dt.hour}:${dt.minute.toString().padLeft(2, '0')}';
    if (diff.inDays == 1) return 'Tomorrow';
    if (diff.inDays < 0) return 'Overdue by ${(-diff.inDays)} days';
    return '${dt.day}/${dt.month} ${dt.hour}:${dt.minute.toString().padLeft(2, '0')}';
  }
}

class _StatChip extends StatelessWidget {
  final String label;
  final int count;
  final Color color;

  const _StatChip({required this.label, required this.count, required this.color});

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: GlassCard(
        padding: const EdgeInsets.symmetric(vertical: 10),
        borderRadius: 14,
        child: Column(
          children: [
            Text('$count', style: TextStyle(
              fontSize: 24, fontWeight: FontWeight.w700, color: color)),
            Text(label, style: Theme.of(context).textTheme.labelSmall),
          ],
        ),
      ),
    );
  }
}

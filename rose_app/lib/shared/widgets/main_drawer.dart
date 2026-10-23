import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import '../../core/theme/app_theme.dart';
import '../../features/timeline/screens/timeline_screen.dart' show unifiedTimelineProvider;
import '../../features/tasks/screens/tasks_screen.dart' show tasksProvider, TaskStatus;

class DrawerPriorityItem {
  final String id;
  final String title;
  final String subtitle;
  final DateTime time;
  final String source;
  final String route;
  final IconData icon;
  final Color color;

  const DrawerPriorityItem({
    required this.id,
    required this.title,
    required this.subtitle,
    required this.time,
    required this.source,
    required this.route,
    required this.icon,
    required this.color,
  });
}

final drawerUpcomingPrioritiesProvider = FutureProvider<List<DrawerPriorityItem>>((ref) async {
  final now = DateTime.now();
  final List<DrawerPriorityItem> items = [];
  final Set<String> seenIds = {};

  (IconData, Color, String) metaForSource(String source) {
    switch (source.toLowerCase()) {
      case 'medication':
        return (Icons.medication_rounded, const Color(0xFF00B894), '/medications');
      case 'task':
        return (Icons.task_alt_rounded, const Color(0xFFF39C12), '/tasks');
      case 'bill':
        return (Icons.receipt_long_rounded, const Color(0xFFE84393), '/bills');
      case 'shopping':
        return (Icons.shopping_bag_rounded, const Color(0xFF1ABC9C), '/inventory');
      case 'routine':
      case 'habit':
        return (Icons.repeat_rounded, const Color(0xFF9B51E0), '/timeline');
      case 'calendar_event':
      case 'event':
        return (Icons.event_rounded, const Color(0xFF3498DB), '/timeline');
      case 'reminder':
        return (Icons.alarm_rounded, const Color(0xFF6C63FF), '/timeline');
      case 'expense':
        return (Icons.payments_rounded, const Color(0xFFE67E22), '/expenses');
      default:
        return (Icons.schedule_rounded, AppColors.roseCyan, '/timeline');
    }
  }

  // 1. Fetch today's timeline items
  try {
    final todayList = await ref.watch(unifiedTimelineProvider(now).future);
    for (final item in todayList) {
      if (!item.done && seenIds.add(item.id)) {
        final (icon, color, route) = metaForSource(item.source);
        final timeStr = DateFormat('h:mm a').format(item.time);
        items.add(DrawerPriorityItem(
          id: item.id,
          title: item.title,
          subtitle: 'Today • $timeStr${item.subtitle.isNotEmpty ? ' (${item.subtitle})' : ''}',
          time: item.time,
          source: item.source,
          route: route,
          icon: icon,
          color: color,
        ));
      }
    }
  } catch (_) {}

  // 2. If fewer than 4 items, include tomorrow's timeline items
  if (items.length < 4) {
    try {
      final tomorrow = now.add(const Duration(days: 1));
      final tomorrowList = await ref.watch(unifiedTimelineProvider(tomorrow).future);
      for (final item in tomorrowList) {
        if (!item.done && seenIds.add(item.id)) {
          final (icon, color, route) = metaForSource(item.source);
          final timeStr = DateFormat('h:mm a').format(item.time);
          items.add(DrawerPriorityItem(
            id: item.id,
            title: item.title,
            subtitle: 'Tomorrow • $timeStr${item.subtitle.isNotEmpty ? ' (${item.subtitle})' : ''}',
            time: item.time,
            source: item.source,
            route: route,
            icon: icon,
            color: color,
          ));
        }
      }
    } catch (_) {}
  }

  // 3. If still fewer than 4 items, include active tasks
  if (items.length < 4) {
    try {
      final tasks = await ref.watch(tasksProvider.future);
      for (final t in tasks) {
        if (t.status == TaskStatus.active && seenIds.add(t.id)) {
          final dueStr = t.deadline != null 
              ? 'Due ${DateFormat('MMM d, h:mm a').format(t.deadline!)}' 
              : 'Priority: ${t.priority.name.toUpperCase()}';
          final (icon, color, route) = metaForSource('task');
          items.add(DrawerPriorityItem(
            id: t.id,
            title: t.title,
            subtitle: dueStr,
            time: t.deadline ?? now.add(const Duration(days: 2)),
            source: 'task',
            route: route,
            icon: icon,
            color: color,
          ));
        }
      }
    } catch (_) {}
  }

  // Sort upcoming chronologically
  items.sort((a, b) => a.time.compareTo(b.time));
  return items.take(4).toList();
});

class MainDrawer extends ConsumerWidget {
  const MainDrawer({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final upcomingAsync = ref.watch(drawerUpcomingPrioritiesProvider);
    
    // Premium adaptive colors
    final bgColor = isDark 
        ? AppColors.darkGlass 
        : const Color(0xE6FFFFFF); // more opaque white for light mode readability
    final borderColor = isDark 
        ? AppColors.darkGlassBorder 
        : Colors.white.withValues(alpha: 0.6);
    final textColor = isDark ? Colors.white : AppColors.lightTextPrimary;
    final subtitleColor = isDark ? Colors.white70 : AppColors.lightTextSecondary;

    return Drawer(
      backgroundColor: Colors.transparent,
      elevation: 0,
      width: MediaQuery.of(context).size.width * 0.85,
      child: ClipRRect(
        borderRadius: const BorderRadius.horizontal(right: Radius.circular(32)),
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 30, sigmaY: 30),
          child: Container(
            decoration: BoxDecoration(
              color: bgColor,
              border: Border(
                right: BorderSide(color: borderColor, width: 1.5),
              ),
              boxShadow: [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.05),
                  blurRadius: 20,
                  offset: const Offset(10, 0),
                )
              ],
            ),
            child: SafeArea(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  // Top bar: Back and Settings
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        IconButton(
                          onPressed: () => Navigator.pop(context),
                          icon: Icon(Icons.arrow_back_ios_new_rounded, color: textColor),
                          tooltip: 'Close Menu',
                        ),
                        IconButton(
                          onPressed: () {
                            Navigator.pop(context);
                            context.push('/settings');
                          },
                          icon: Icon(Icons.settings_outlined, color: textColor),
                          tooltip: 'Settings',
                        ),
                      ],
                    ),
                  ),

                  // Header
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 24),
                    child: Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.all(8),
                          decoration: BoxDecoration(
                            gradient: AppColors.primaryGradient,
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: const Icon(Icons.dashboard_rounded, color: Colors.white, size: 20),
                        ),
                        const SizedBox(width: 16),
                        Text(
                          'Modules',
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                            color: textColor,
                            letterSpacing: 0.5,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 24),

                  // Module Grid
                  Expanded(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          _DrawerModuleCard(
                            icon: Icons.view_timeline_rounded,
                            label: 'Timeline',
                            color: const Color(0xFF00B894),
                            onTap: () { Navigator.pop(context); context.push('/timeline'); },
                          ),
                          _DrawerModuleCard(
                            icon: Icons.medication_rounded,
                            label: 'Medications',
                            color: AppColors.roseCyan,
                            onTap: () { Navigator.pop(context); context.push('/medications'); },
                          ),
                          _DrawerModuleCard(
                            icon: Icons.account_balance_wallet_rounded,
                            label: 'Expenses',
                            color: AppColors.rosePink,
                            onTap: () { Navigator.pop(context); context.push('/expenses'); },
                          ),
                          _DrawerModuleCard(
                            icon: Icons.inventory_2_rounded,
                            label: 'Inventory',
                            color: const Color(0xFF6C5CE7),
                            onTap: () { Navigator.pop(context); context.push('/inventory'); },
                          ),
                          _DrawerModuleCard(
                            icon: Icons.receipt_long_rounded,
                            label: 'Bills',
                            color: const Color(0xFFE84393),
                            onTap: () { Navigator.pop(context); context.push('/bills'); },
                          ),

                          const SizedBox(height: 24),

                          // Secondary modules
                          Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 8),
                            child: Text(
                              'MORE',
                              style: TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.bold,
                                color: subtitleColor.withValues(alpha: 0.5),
                                letterSpacing: 1.2,
                              ),
                            ),
                          ),
                          const SizedBox(height: 12),
                          _DrawerModuleCard(
                            icon: Icons.mark_email_unread_rounded,
                            label: 'Email Assistant',
                            color: const Color(0xFF00CEC9),
                            onTap: () { Navigator.pop(context); context.push('/email-assistant'); },
                          ),
                          _DrawerModuleCard(
                            icon: Icons.newspaper_rounded,
                            label: 'News',
                            color: const Color(0xFFFF9F43),
                            onTap: () { Navigator.pop(context); context.push('/news'); },
                          ),
                          _DrawerModuleCard(
                            icon: Icons.book_rounded,
                            label: 'Contacts',
                            color: const Color(0xFF0984E3),
                            onTap: () { Navigator.pop(context); context.push('/contacts'); },
                          ),
                          _DrawerModuleCard(
                            icon: Icons.image_search_rounded,
                            label: 'Search Gallery',
                            color: const Color(0xFFE056FD),
                            onTap: () { Navigator.pop(context); context.push('/gallery-search'); },
                          ),
                          
                          const SizedBox(height: 32),
                          
                          // Priority & Up Next Section Header
                          Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 8),
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                Text(
                                  'PRIORITY & UP NEXT',
                                  style: TextStyle(
                                    fontSize: 11,
                                    fontWeight: FontWeight.bold,
                                    color: subtitleColor.withValues(alpha: 0.6),
                                    letterSpacing: 1.2,
                                  ),
                                ),
                                InkWell(
                                  onTap: () {
                                    Navigator.pop(context);
                                    context.push('/timeline');
                                  },
                                  borderRadius: BorderRadius.circular(8),
                                  child: const Padding(
                                    padding: EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                    child: Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        Text(
                                          'Timeline',
                                          style: TextStyle(
                                            fontSize: 11,
                                            fontWeight: FontWeight.w600,
                                            color: AppColors.rosePurple,
                                          ),
                                        ),
                                        SizedBox(width: 2),
                                        Icon(Icons.chevron_right_rounded, size: 14, color: AppColors.rosePurple),
                                      ],
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(height: 12),

                          // Upcoming Items List
                          upcomingAsync.when(
                            loading: () => Container(
                              margin: const EdgeInsets.symmetric(horizontal: 4),
                              padding: const EdgeInsets.all(20),
                              decoration: BoxDecoration(
                                color: isDark ? Colors.white.withValues(alpha: 0.04) : Colors.black.withValues(alpha: 0.02),
                                borderRadius: BorderRadius.circular(16),
                                border: Border.all(
                                  color: isDark ? Colors.white10 : Colors.black.withValues(alpha: 0.05),
                                ),
                              ),
                              child: const Center(
                                child: SizedBox(
                                  width: 20,
                                  height: 20,
                                  child: CircularProgressIndicator(strokeWidth: 2, color: AppColors.rosePurple),
                                ),
                              ),
                            ),
                            error: (_, __) => _buildEmptyPriorityCard(isDark, textColor, subtitleColor),
                            data: (items) {
                              if (items.isEmpty) {
                                return _buildEmptyPriorityCard(isDark, textColor, subtitleColor);
                              }
                              return Column(
                                children: items.map((item) => _DrawerPriorityCard(item: item)).toList(),
                              );
                            },
                          ),
                          const SizedBox(height: 36),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildEmptyPriorityCard(bool isDark, Color textColor, Color subtitleColor) {
    return Container(
      margin: const EdgeInsets.symmetric(horizontal: 4),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: isDark ? Colors.white.withValues(alpha: 0.05) : Colors.black.withValues(alpha: 0.03),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(
          color: isDark ? Colors.white12 : Colors.black.withValues(alpha: 0.05),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.check_circle_outline_rounded, size: 20, color: AppColors.success),
              const SizedBox(width: 8),
              Text('All caught up!',
                  style: TextStyle(color: textColor, fontWeight: FontWeight.w600)),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            'No upcoming priorities for today or tomorrow.',
            style: TextStyle(color: subtitleColor, fontSize: 12, height: 1.4),
          ),
        ],
      ),
    );
  }
}

class _DrawerPriorityCard extends StatelessWidget {
  final DrawerPriorityItem item;

  const _DrawerPriorityCard({required this.item});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final textColor = isDark ? Colors.white : AppColors.lightTextPrimary;
    final subtitleColor = isDark ? Colors.white70 : AppColors.lightTextSecondary;

    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      decoration: BoxDecoration(
        color: isDark ? Colors.white.withValues(alpha: 0.05) : Colors.black.withValues(alpha: 0.03),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: isDark ? Colors.white10 : Colors.black.withValues(alpha: 0.05),
        ),
      ),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: () {
            Navigator.pop(context);
            context.push(item.route);
          },
          borderRadius: BorderRadius.circular(16),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            child: Row(
              children: [
                Container(
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: item.color.withValues(alpha: 0.15),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Icon(item.icon, size: 18, color: item.color),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        item.title,
                        style: TextStyle(
                          color: textColor,
                          fontWeight: FontWeight.w600,
                          fontSize: 13,
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      const SizedBox(height: 2),
                      Text(
                        item.subtitle,
                        style: TextStyle(
                          color: subtitleColor,
                          fontSize: 11,
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],
                  ),
                ),
                Icon(
                  Icons.arrow_forward_ios_rounded,
                  size: 12,
                  color: isDark ? Colors.white30 : Colors.black26,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _DrawerModuleCard extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  const _DrawerModuleCard({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final textColor = isDark ? Colors.white : AppColors.lightTextPrimary;

    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(16),
          splashColor: color.withValues(alpha: 0.1),
          highlightColor: color.withValues(alpha: 0.05),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 12.0, horizontal: 12.0),
            child: Row(
              children: [
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: 0.15),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Icon(icon, size: 20, color: color),
                ),
                const SizedBox(width: 16),
                Expanded(
                  child: Text(
                    label,
                    style: TextStyle(
                      color: textColor,
                      fontWeight: FontWeight.w600,
                      fontSize: 15,
                    ),
                  ),
                ),
                Icon(Icons.chevron_right_rounded, 
                  size: 20, 
                  color: isDark ? Colors.white30 : Colors.black26,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

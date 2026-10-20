import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:intl/intl.dart';
import 'package:table_calendar/table_calendar.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../chat/providers/chat_provider.dart';

class CalendarEvent {
  final String id, title, type;
  final DateTime date;
  const CalendarEvent({required this.id, required this.title, required this.type, required this.date});
  factory CalendarEvent.fromJson(Map<String, dynamic> j) => CalendarEvent(
    id: j['id'], title: j['title'], type: j['type'], date: DateTime.parse(j['date']));
}

class CalendarScreen extends StatefulWidget {
  const CalendarScreen({super.key});
  @override
  State<CalendarScreen> createState() => _CalendarScreenState();
}

class _CalendarScreenState extends State<CalendarScreen> {
  DateTime _focused = DateTime.now();
  DateTime _selected = DateTime.now();
  CalendarFormat _format = CalendarFormat.month;
  List<CalendarEvent> _events = [];
  StreamSubscription<String>? _domainChanges;

  // Event-type accent colours
  static const Map<String, Color> _typeColors = {
    'reminder': Color(0xFF9B7FE8),
    'task': Color(0xFF5B8DEF),
    'appointment': Color(0xFF4ECDC4),
    'birthday': Color(0xFFFF6B9D),
    'holiday': Color(0xFFFFD93D),
    'meeting': Color(0xFFFF9F43),
  };

  Color _typeColor(String type) =>
      _typeColors[type.toLowerCase()] ?? const Color(0xFF9B7FE8);

  IconData _typeIcon(String type) {
    switch (type.toLowerCase()) {
      case 'task':        return Icons.check_circle_outline_rounded;
      case 'appointment': return Icons.local_hospital_rounded;
      case 'birthday':    return Icons.cake_rounded;
      case 'holiday':     return Icons.beach_access_rounded;
      case 'meeting':     return Icons.groups_rounded;
      default:            return Icons.notifications_rounded;
    }
  }

  @override
  void initState() {
    super.initState();
    _load();
    _domainChanges = ChatIntentBroadcaster.instance.stream.listen((module) {
      if ((module == 'calendar' || module == 'birthday') && mounted) _load();
    });
  }

  @override
  void dispose() {
    _domainChanges?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final res = await ApiService.instance.get(ApiConstants.calendar);
      if (mounted) {
        setState(() => _events = (res.data as List).map((e) => CalendarEvent.fromJson(e)).toList());
      }
    } catch (_) {}
  }

  List<CalendarEvent> _eventsForDay(DateTime day) =>
    _events.where((e) =>
      e.date.year == day.year &&
      e.date.month == day.month &&
      e.date.day == day.day).toList();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final textColor = isDark ? AppColors.darkTextPrimary : AppColors.lightTextPrimary;
    final subtitleColor = isDark ? AppColors.darkTextSecondary : AppColors.lightTextSecondary;
    final dayEvents = _eventsForDay(_selected);
    final today = DateTime.now();

    return ModuleScaffold(
      title: 'Calendar & Dates',
      icon: Icons.calendar_month_rounded,
      accentColor: const Color(0xFF9B7FE8),
      actions: [
        IconButton(
          onPressed: _load,
          icon: const Icon(Icons.refresh_rounded),
          tooltip: 'Refresh',
        ),
      ],
      children: [
        // ── Month/Week toggle chip row ──────────────────────────────────────
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              _FormatChip(
                label: 'Month',
                icon: Icons.calendar_view_month_rounded,
                isActive: _format == CalendarFormat.month,
                onTap: () => setState(() => _format = CalendarFormat.month),
              ),
              const SizedBox(width: 8),
              _FormatChip(
                label: '2 Weeks',
                icon: Icons.calendar_view_week_rounded,
                isActive: _format == CalendarFormat.twoWeeks,
                onTap: () => setState(() => _format = CalendarFormat.twoWeeks),
              ),
              const SizedBox(width: 8),
              _FormatChip(
                label: 'Week',
                icon: Icons.view_week_rounded,
                isActive: _format == CalendarFormat.week,
                onTap: () => setState(() => _format = CalendarFormat.week),
              ),
              const SizedBox(width: 16),
              // Jump-to-today chip
              GestureDetector(
                onTap: () => setState(() {
                  _selected = today;
                  _focused = today;
                }),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(20),
                    gradient: AppColors.primaryGradient,
                  ),
                  child: const Text('Today',
                    style: TextStyle(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w700)),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 16),

        // ── Calendar card ───────────────────────────────────────────────────
        GlassCard(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 12),
          child: TableCalendar(
            firstDay: DateTime(2020),
            lastDay: DateTime(2030),
            focusedDay: _focused,
            calendarFormat: _format,
            availableCalendarFormats: const {
              CalendarFormat.month: 'Month',
              CalendarFormat.twoWeeks: '2 Weeks',
              CalendarFormat.week: 'Week',
            },
            selectedDayPredicate: (d) =>
              d.year == _selected.year &&
              d.month == _selected.month &&
              d.day == _selected.day,
            onDaySelected: (s, f) => setState(() { _selected = s; _focused = f; }),
            onFormatChanged: (f) => setState(() => _format = f),
            eventLoader: _eventsForDay,
            calendarStyle: CalendarStyle(
              outsideDaysVisible: false,
              // Selected day
              selectedDecoration: const BoxDecoration(
                shape: BoxShape.circle, gradient: AppColors.primaryGradient),
              selectedTextStyle: const TextStyle(
                color: Colors.white, fontWeight: FontWeight.bold),
              // Today
              todayDecoration: BoxDecoration(
                shape: BoxShape.circle,
                color: AppColors.rosePurple.withValues(alpha: 0.25),
                border: Border.all(color: AppColors.rosePurple, width: 1.5)),
              todayTextStyle: TextStyle(
                color: textColor, fontWeight: FontWeight.bold),
              // Default days — theme-aware
              defaultTextStyle: TextStyle(color: textColor),
              weekendTextStyle: TextStyle(
                color: isDark ? AppColors.rosePink : const Color(0xFFE91E63)),
              disabledTextStyle: TextStyle(color: subtitleColor.withValues(alpha: 0.4)),
              // Event markers
              markerDecoration: const BoxDecoration(
                shape: BoxShape.circle, color: AppColors.rosePink),
              markerSize: 5,
              markersMaxCount: 3,
              // Row decoration
              rowDecoration: BoxDecoration(
                borderRadius: BorderRadius.circular(12)),
            ),
            headerStyle: HeaderStyle(
              formatButtonVisible: false,
              titleCentered: true,
              titleTextStyle: TextStyle(
                color: textColor,
                fontSize: 16,
                fontWeight: FontWeight.w700,
              ),
              leftChevronIcon: Icon(Icons.chevron_left_rounded, color: textColor),
              rightChevronIcon: Icon(Icons.chevron_right_rounded, color: textColor),
              headerPadding: const EdgeInsets.symmetric(vertical: 4),
            ),
            daysOfWeekStyle: DaysOfWeekStyle(
              weekdayStyle: TextStyle(
                color: subtitleColor, fontSize: 12, fontWeight: FontWeight.w600),
              weekendStyle: TextStyle(
                color: isDark ? AppColors.rosePink : const Color(0xFFE91E63),
                fontSize: 12, fontWeight: FontWeight.w600),
            ),
          ),
        ),
        const SizedBox(height: 20),

        // ── Selected day header ─────────────────────────────────────────────
        Row(
          children: [
            Container(
              width: 40, height: 40,
              decoration: const BoxDecoration(
                shape: BoxShape.circle, gradient: AppColors.primaryGradient),
              child: Center(
                child: Text(
                  _selected.day.toString(),
                  style: const TextStyle(
                    color: Colors.white, fontWeight: FontWeight.bold, fontSize: 16)),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    DateFormat('EEEE').format(_selected),
                    style: TextStyle(
                      color: textColor, fontWeight: FontWeight.w700, fontSize: 16)),
                  Text(
                    DateFormat('dd MMMM yyyy').format(_selected),
                    style: TextStyle(color: subtitleColor, fontSize: 12, fontWeight: FontWeight.w600)),
                ],
              ),
            ),
            const SizedBox(width: 8),
            if (dayEvents.isNotEmpty)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(20),
                  gradient: AppColors.primaryGradient),
                child: Text(
                  '${dayEvents.length} event${dayEvents.length == 1 ? '' : 's'}',
                  style: const TextStyle(color: Colors.white, fontSize: 11, fontWeight: FontWeight.w600)),
              ),
          ],
        ),
        const SizedBox(height: 16),

        // ── Events for selected day ─────────────────────────────────────────
        if (dayEvents.isEmpty)
          GlassCard(
            padding: const EdgeInsets.all(32),
            child: Center(
              child: Column(children: [
                Icon(Icons.event_available_rounded, size: 48,
                  color: subtitleColor.withValues(alpha: 0.5)),
                const SizedBox(height: 12),
                Text('No events on this day',
                  style: TextStyle(color: subtitleColor, fontSize: 14)),
                const SizedBox(height: 4),
                Text('Tap a date to see its events',
                  style: TextStyle(color: subtitleColor.withValues(alpha: 0.6), fontSize: 12)),
              ]),
            ),
          ).animate().fadeIn()
        else
          ...dayEvents.asMap().entries.map((entry) {
            final i = entry.key;
            final e = entry.value;
            final color = _typeColor(e.type);
            return Dismissible(
              key: Key(e.id),
              direction: DismissDirection.endToStart,
              background: Container(
                alignment: Alignment.centerRight,
                padding: const EdgeInsets.only(right: 20),
                margin: const EdgeInsets.only(bottom: 10),
                decoration: BoxDecoration(
                  color: AppColors.error.withValues(alpha: 0.85),
                  borderRadius: BorderRadius.circular(18)),
                child: const Icon(Icons.delete_rounded, color: Colors.white),
              ),
              onDismissed: (_) async {
                try {
                  await ApiService.instance.delete('${ApiConstants.calendar}/${e.id}');
                  _load();
                } catch (err) {
                  if (context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(content: Text('Failed to delete: $err')));
                  }
                }
              },
              child: GlassCard(
                margin: const EdgeInsets.only(bottom: 10),
                padding: const EdgeInsets.all(14),
                child: Row(children: [
                  // Colour bar
                  Container(
                    width: 4, height: 48,
                    decoration: BoxDecoration(
                      color: color, borderRadius: BorderRadius.circular(2))),
                  const SizedBox(width: 14),
                  // Type icon badge
                  Container(
                    width: 36, height: 36,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: color.withValues(alpha: 0.15)),
                    child: Icon(_typeIcon(e.type), color: color, size: 18)),
                  const SizedBox(width: 12),
                  // Title + type
                  Expanded(child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(e.title,
                        style: TextStyle(
                          color: textColor,
                          fontSize: 14,
                          fontWeight: FontWeight.w600)),
                      const SizedBox(height: 3),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(6),
                          color: color.withValues(alpha: 0.12)),
                        child: Text(e.type.toUpperCase(),
                          style: TextStyle(
                            fontSize: 9, color: color, fontWeight: FontWeight.w700,
                            letterSpacing: 0.5))),
                    ],
                  )),
                ]),
              ),
            ).animate(delay: (i * 60).ms).fadeIn().slideX(begin: 0.08);
          }),
      ],
    );
  }
}

// ── Format chip helper ─────────────────────────────────────────────────────────
class _FormatChip extends StatelessWidget {
  final String label;
  final IconData icon;
  final bool isActive;
  final VoidCallback onTap;

  const _FormatChip({
    required this.label, required this.icon,
    required this.isActive, required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(20),
          gradient: isActive ? AppColors.primaryGradient : null,
          color: isActive ? null : (Theme.of(context).brightness == Brightness.dark
            ? Colors.white10 : Colors.black.withValues(alpha: 0.07)),
          border: Border.all(
            color: isActive ? Colors.transparent
              : (Theme.of(context).brightness == Brightness.dark
                ? Colors.white12 : Colors.black12))),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 13,
              color: isActive ? Colors.white
                : (Theme.of(context).brightness == Brightness.dark
                  ? AppColors.darkTextSecondary : AppColors.lightTextSecondary)),
            const SizedBox(width: 4),
            Text(label, style: TextStyle(
              fontSize: 11, fontWeight: FontWeight.w600,
              color: isActive ? Colors.white
                : (Theme.of(context).brightness == Brightness.dark
                  ? AppColors.darkTextSecondary : AppColors.lightTextSecondary))),
          ],
        ),
      ),
    );
  }
}

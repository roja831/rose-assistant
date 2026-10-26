import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../shared/widgets/extraction_banner.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../timeline/screens/timeline_screen.dart' show unifiedTimelineProvider;
import '../../../core/constants/app_constants.dart';
import '../../chat/providers/chat_provider.dart' show chatIntentProvider;

class Medication {
  final String id;
  final String name;
  final String dosage;
  final String? strength;
  final String? dosageForm;
  final String? doseQuantity;
  final String? doseUnit;
  final String? route;
  final String? site;
  final String time;
  final String frequency;
  final String? days;
  final String? foodInstruction;
  final String? foodTiming;
  final String recurrenceRule;
  final double? stockQuantity;
  final String? stockUnit;
  final String? instructions;
  final bool notificationsEnabled;
  final bool callReminders;
  final int reminderMinutes;
  final bool isActive;

  const Medication({
    required this.id,
    required this.name,
    required this.dosage,
    this.strength,
    this.dosageForm,
    this.doseQuantity,
    this.doseUnit,
    this.route,
    this.site,
    required this.time,
    required this.frequency,
    this.days,
    this.foodInstruction,
    this.foodTiming,
    this.recurrenceRule = 'daily',
    this.stockQuantity,
    this.stockUnit,
    this.instructions,
    this.notificationsEnabled = true,
    this.callReminders = true,
    this.reminderMinutes = 5,
    this.isActive = true,
  });

  factory Medication.fromJson(Map<String, dynamic> j) => Medication(
        id: j['id'] ?? '',
        name: j['name'] ?? '',
        dosage: j['dosage'] ?? '',
        strength: j['strength'],
        dosageForm: j['dosage_form'],
        doseQuantity: j['dose_quantity']?.toString(),
        doseUnit: j['dose_unit'],
        route: j['route'],
        site: j['site'],
        time: j['time'] ?? '09:00',
        frequency: j['frequency'] ?? 'daily',
        days: j['days'],
        foodInstruction: j['food_instruction'],
        foodTiming: j['food_timing'],
        recurrenceRule: j['recurrence_rule'] ?? 'daily',
        stockQuantity: (j['stock_quantity'] as num?)?.toDouble(),
        stockUnit: j['stock_unit'],
        instructions: j['instructions'],
        notificationsEnabled: j['notifications_enabled'] ?? true,
        callReminders: j['call_reminders'] ?? true,
        reminderMinutes: j['reminder_minutes'] ?? 5,
        isActive: j['is_active'] ?? true,
      );
}

class TodayDose {
  final String id;
  final String name;
  final String dosage;
  final String? strength;
  final String? doseQuantity;
  final String? doseUnit;
  final String? dosageForm;
  final String? route;
  final String? site;
  final String time;
  final String frequency;
  final String? foodInstruction;
  final String? foodTiming;
  final String status;
  final String? logId;
  final String? takenAt;

  const TodayDose({
    required this.id,
    required this.name,
    required this.dosage,
    this.strength,
    this.doseQuantity,
    this.doseUnit,
    this.dosageForm,
    this.route,
    this.site,
    required this.time,
    required this.frequency,
    this.foodInstruction,
    this.foodTiming,
    required this.status,
    this.logId,
    this.takenAt,
  });

  factory TodayDose.fromJson(Map<String, dynamic> j) => TodayDose(
        id: j['id'] ?? '',
        name: j['name'] ?? '',
        dosage: j['dosage'] ?? '',
        strength: j['strength'],
        doseQuantity: j['dose_quantity']?.toString(),
        doseUnit: j['dose_unit'],
        dosageForm: j['dosage_form'],
        route: j['route'],
        site: j['site'],
        time: j['time'] ?? '09:00',
        frequency: j['frequency'] ?? 'daily',
        foodInstruction: j['food_instruction'],
        foodTiming: j['food_timing'],
        status: j['status'] ?? 'pending',
        logId: j['log_id'],
        takenAt: j['taken_at'],
      );

  bool get isTaken => status == 'taken';
}

String _formatSingleMedTime(String rawTime) {
  if (rawTime.trim().isEmpty) return '9:00 AM';
  final trimmed = rawTime.trim();
  final upper = trimmed.toUpperCase();
  if (upper.contains('AM') || upper.contains('PM')) return trimmed;

  final parts = trimmed.split(':');
  if (parts.isEmpty) return trimmed;
  final hour = int.tryParse(parts[0].trim());
  if (hour == null) return trimmed;
  final minute = parts.length > 1 ? int.tryParse(parts[1].trim()) ?? 0 : 0;
  final minStr = minute.toString().padLeft(2, '0');

  final isPm = hour >= 12;
  final displayHour = hour == 0 ? 12 : (hour > 12 ? hour - 12 : hour);
  final sfx = isPm ? 'PM' : 'AM';
  return '$displayHour:$minStr $sfx';
}

String formatMedTime(String rawTime) {
  if (rawTime.trim().isEmpty) return '9:00 AM';
  if (rawTime.contains(',')) {
    return rawTime.split(',').map((t) => _formatSingleMedTime(t)).join(', ');
  }
  return _formatSingleMedTime(rawTime);
}

final medicationsProvider = FutureProvider.autoDispose<List<Medication>>((ref) async {
  try {
    final res = await ApiService.instance.get(ApiConstants.medications);
    return (res.data as List).map((e) => Medication.fromJson(e)).toList();
  } catch (_) {
    return <Medication>[];
  }
});

final todayDosesProvider = FutureProvider.autoDispose<List<TodayDose>>((ref) async {
  try {
    final res = await ApiService.instance.get('${ApiConstants.medications}/today');
    return (res.data as List).map((e) => TodayDose.fromJson(e)).toList();
  } catch (_) {
    return <TodayDose>[];
  }
});

final adherenceProvider = FutureProvider.autoDispose<Map<String, dynamic>>((ref) async {
  try {
    final res = await ApiService.instance.get('${ApiConstants.medications}/adherence');
    return res.data as Map<String, dynamic>;
  } catch (_) {
    return {
      'total_doses': 0,
      'taken': 0,
      'missed': 0,
      'pending': 0,
      'adherence_rate': 0.0,
    };
  }
});

class MedicationsScreen extends ConsumerStatefulWidget {
  const MedicationsScreen({super.key});

  @override
  ConsumerState<MedicationsScreen> createState() => _MedicationsScreenState();
}

class _MedicationsScreenState extends ConsumerState<MedicationsScreen> {
  void _invalidateAll() {
    ref.invalidate(medicationsProvider);
    ref.invalidate(todayDosesProvider);
    ref.invalidate(unifiedTimelineProvider);
    ref.invalidate(adherenceProvider);
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _invalidateAll();
      ref.listenManual<AsyncValue<String>>(chatIntentProvider, (_, next) {
        next.whenData((intent) {
          if (intent == 'medication' || intent == 'medicine' || intent == 'medications') {
            _invalidateAll();
          }
        });
      });
    });
  }

  Future<void> _toggleDose(TodayDose dose) async {
    HapticFeedback.mediumImpact();
    try {
      if (dose.isTaken) {
        await ApiService.instance.post(
          '${ApiConstants.medications}/${dose.id}/undo',
          data: {'scheduled_time': dose.time, 'log_id': dose.logId},
        );
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Restored ${dose.name} dose to pending')),
          );
        }
      } else {
        await ApiService.instance.post(
          '${ApiConstants.medications}/${dose.id}/log',
          data: {'scheduled_time': dose.time, 'source': 'today_checklist'},
        );
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Logged ${dose.name} dose as taken!')),
          );
        }
      }
      _invalidateAll();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Action failed: $e')),
        );
      }
    }
  }

  Future<void> _deleteMed(Medication med) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF1E1E2E),
        title: const Text('Discontinue Medication?', style: TextStyle(color: Colors.white)),
        content: Text(
          'Are you sure you want to discontinue and delete "${med.name}"? All scheduled reminders will be cancelled.',
          style: const TextStyle(color: Colors.white70),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel', style: TextStyle(color: Colors.white60)),
          ),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: AppColors.error),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );

    if (confirmed == true) {
      try {
        await ApiService.instance.delete('${ApiConstants.medications}/${med.id}');
        _invalidateAll();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Discontinued ${med.name}')),
          );
        }
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Failed to delete: $e')),
          );
        }
      }
    }
  }

  Widget _buildAdherenceBanner(Map<String, dynamic> stats) {
    final rate = (stats['adherence_rate'] as num?)?.toDouble() ?? 0.0;
    final taken = stats['taken'] ?? 0;
    final missed = stats['missed'] ?? 0;
    final pending = stats['pending'] ?? 0;

    return GlassCard(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(16),
      color: const Color(0xFFFF6B9D).withValues(alpha: 0.15),
      borderColor: const Color(0xFFFF6B9D).withValues(alpha: 0.2),
      child: Row(
        children: [
          Stack(
            alignment: Alignment.center,
            children: [
              SizedBox(
                width: 52,
                height: 52,
                child: CircularProgressIndicator(
                  value: rate / 100.0,
                  color: const Color(0xFFFF6B9D),
                  backgroundColor: Colors.white10,
                  strokeWidth: 5,
                ),
              ),
              Text(
                '${rate.toStringAsFixed(0)}%',
                style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: Colors.white),
              ),
            ],
          ),
          const SizedBox(width: 16),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Medication Adherence',
                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 14, color: Colors.white),
                ),
                const SizedBox(height: 4),
                Text(
                  'Taken: $taken | Missed: $missed | Pending: $pending',
                  style: const TextStyle(fontSize: 12, color: Colors.white70),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTodayChecklist(List<TodayDose> doses) {
    if (doses.isEmpty) {
      return const SizedBox.shrink();
    }

    final takenCount = doses.where((d) => d.isTaken).length;

    return GlassCard(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(16),
      color: Colors.white.withValues(alpha: 0.05),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  const Icon(Icons.today_rounded, color: Color(0xFFFF6B9D), size: 18),
                  const SizedBox(width: 8),
                  Text(
                    "Today's Doses",
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.bold,
                          color: Colors.white,
                        ),
                  ),
                ],
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: takenCount == doses.length
                      ? const Color(0xFF10B981).withValues(alpha: 0.2)
                      : const Color(0xFFFF6B9D).withValues(alpha: 0.2),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(
                  '$takenCount / ${doses.length} taken',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                    color: takenCount == doses.length ? const Color(0xFF10B981) : const Color(0xFFFF6B9D),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          ...doses.map((dose) => Container(
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                decoration: BoxDecoration(
                  color: dose.isTaken
                      ? const Color(0xFF10B981).withValues(alpha: 0.08)
                      : Colors.white.withValues(alpha: 0.03),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(
                    color: dose.isTaken
                        ? const Color(0xFF10B981).withValues(alpha: 0.3)
                        : Colors.white.withValues(alpha: 0.08),
                  ),
                ),
                child: Row(
                  children: [
                    IconButton(
                      padding: EdgeInsets.zero,
                      constraints: const BoxConstraints(),
                      onPressed: () => _toggleDose(dose),
                      icon: Icon(
                        dose.isTaken ? Icons.check_circle_rounded : Icons.radio_button_unchecked_rounded,
                        color: dose.isTaken ? const Color(0xFF10B981) : Colors.white60,
                        size: 24,
                      ),
                      tooltip: dose.isTaken ? 'Tap to undo' : 'Mark as taken',
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            dose.name,
                            style: TextStyle(
                              fontSize: 14,
                              fontWeight: FontWeight.w600,
                              color: Colors.white,
                              decoration: dose.isTaken ? TextDecoration.lineThrough : null,
                            ),
                          ),
                          const SizedBox(height: 2),
                          Wrap(
                            spacing: 6,
                            runSpacing: 4,
                            children: [
                              Text(
                                dose.strength != null
                                    ? '${dose.strength} · ${dose.dosage}'
                                    : dose.dosage,
                                style: const TextStyle(fontSize: 11, color: Colors.white70),
                              ),
                              if (dose.foodInstruction != null && dose.foodInstruction!.isNotEmpty)
                                Container(
                                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
                                  decoration: BoxDecoration(
                                    color: Colors.amber.withValues(alpha: 0.15),
                                    borderRadius: BorderRadius.circular(6),
                                  ),
                                  child: Text(
                                    dose.foodInstruction!,
                                    style: const TextStyle(fontSize: 10, color: Colors.amberAccent),
                                  ),
                                ),
                              if (dose.route != null && dose.route!.isNotEmpty)
                                Container(
                                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
                                  decoration: BoxDecoration(
                                    color: Colors.blue.withValues(alpha: 0.15),
                                    borderRadius: BorderRadius.circular(6),
                                  ),
                                  child: Text(
                                    dose.site != null ? '${dose.route} (${dose.site})' : dose.route!,
                                    style: const TextStyle(fontSize: 10, color: Colors.lightBlueAccent),
                                  ),
                                ),
                            ],
                          ),
                        ],
                      ),
                    ),
                    Text(
                      formatMedTime(dose.time),
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.bold,
                        color: dose.isTaken ? const Color(0xFF10B981) : const Color(0xFFFF6B9D),
                      ),
                    ),
                    IconButton(
                      padding: const EdgeInsets.only(left: 6),
                      constraints: const BoxConstraints(),
                      icon: const Icon(Icons.edit_outlined, size: 16, color: Colors.white54),
                      tooltip: 'Edit dose or status',
                      onPressed: () {
                        final allMeds = ref.read(medicationsProvider).valueOrNull ?? [];
                        final med = allMeds.firstWhere(
                          (m) => m.id == dose.id,
                          orElse: () => Medication(
                            id: dose.id,
                            name: dose.name,
                            dosage: dose.dosage,
                            strength: dose.strength,
                            doseQuantity: dose.doseQuantity,
                            doseUnit: dose.doseUnit,
                            dosageForm: dose.dosageForm,
                            route: dose.route,
                            site: dose.site,
                            time: dose.time,
                            frequency: dose.frequency,
                            foodInstruction: dose.foodInstruction,
                          ),
                        );
                        _editMed(context, med, initialStatus: dose.status, doseId: dose.id);
                      },
                    ),
                  ],
                ),
              )),
        ],
      ),
    );
  }

  void _showMedDetail(Medication med) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => Container(
        padding: const EdgeInsets.all(24),
        decoration: const BoxDecoration(
          color: Color(0xFF1A1A2E),
          borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Expanded(
                  child: Text(
                    med.name,
                    style: const TextStyle(fontSize: 20, fontWeight: FontWeight.bold, color: Colors.white),
                  ),
                ),
                IconButton(
                  onPressed: () => Navigator.pop(context),
                  icon: const Icon(Icons.close_rounded, color: Colors.white70),
                ),
              ],
            ),
            const SizedBox(height: 12),
            _detailRow('Dosage & Strength', med.strength != null ? '${med.strength} (${med.dosage})' : med.dosage),
            if (med.dosageForm != null) _detailRow('Dosage Form', med.dosageForm!),
            if (med.route != null) _detailRow('Administration Route', med.site != null ? '${med.route} (${med.site})' : med.route!),
            _detailRow('Scheduled Time', formatMedTime(med.time)),
            _detailRow('Frequency', med.frequency),
            if (med.days != null && med.days!.isNotEmpty) _detailRow('Active Days', med.days!),
            if (med.recurrenceRule != 'daily') _detailRow('Recurrence Rule', med.recurrenceRule),
            if (med.foodInstruction != null) _detailRow('Food Instruction', med.foodInstruction!),
            if (med.stockQuantity != null)
              _detailRow('Stock Remaining', '${med.stockQuantity!.toStringAsFixed(0)} ${med.stockUnit ?? "units"}'),
            if (med.instructions != null && med.instructions!.isNotEmpty)
              _detailRow('Prescription Notes', med.instructions!),
            const SizedBox(height: 20),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      foregroundColor: AppColors.error,
                      side: const BorderSide(color: AppColors.error),
                      padding: const EdgeInsets.symmetric(vertical: 12),
                    ),
                    onPressed: () {
                      Navigator.pop(context);
                      _deleteMed(med);
                    },
                    icon: const Icon(Icons.delete_outline_rounded),
                    label: const Text('Discontinue'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: FilledButton.icon(
                    style: FilledButton.styleFrom(
                      backgroundColor: const Color(0xFFFF6B9D),
                      padding: const EdgeInsets.symmetric(vertical: 12),
                    ),
                    onPressed: () {
                      Navigator.pop(context);
                      _editMed(context, med);
                    },
                    icon: const Icon(Icons.edit_rounded),
                    label: const Text('Edit'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _detailRow(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 130,
            child: Text(label, style: const TextStyle(fontSize: 12, color: Colors.white54)),
          ),
          Expanded(
            child: Text(value, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: Colors.white)),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final medAsync = ref.watch(medicationsProvider);
    final todayAsync = ref.watch(todayDosesProvider);
    final adherenceAsync = ref.watch(adherenceProvider);

    return ModuleScaffold(
      title: 'Medications',
      icon: Icons.medication_rounded,
      accentColor: const Color(0xFFFF6B9D),
      actions: [
        IconButton(
          onPressed: () {
            HapticFeedback.lightImpact();
            _invalidateAll();
          },
          icon: const Icon(Icons.refresh_rounded),
          tooltip: 'Refresh',
        ),
        IconButton(
          onPressed: () => _addMed(context),
          icon: const Icon(Icons.add_rounded),
          tooltip: 'Add Medication',
        ),
      ],
      children: [
        const ExtractionBanner(category: 'medication'),

        // Adherence stats banner
        adherenceAsync.when(
          loading: () => const SizedBox.shrink(),
          error: (_, __) => const SizedBox.shrink(),
          data: _buildAdherenceBanner,
        ),

        // Today's scheduled dose checklist
        todayAsync.when(
          loading: () => const SizedBox.shrink(),
          error: (_, __) => const SizedBox.shrink(),
          data: _buildTodayChecklist,
        ),

        // Section header for All Medications
        Padding(
          padding: const EdgeInsets.only(left: 4, bottom: 8, top: 4),
          child: Row(
            children: [
              const Icon(Icons.list_alt_rounded, color: Colors.white70, size: 16),
              const SizedBox(width: 8),
              Text(
                'Prescriptions & Schedules',
                style: Theme.of(context).textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.bold,
                      color: Colors.white,
                    ),
              ),
            ],
          ),
        ),

        medAsync.when(
          loading: () => const Center(
            child: Padding(
              padding: EdgeInsets.symmetric(vertical: 40),
              child: CircularProgressIndicator(),
            ),
          ),
          error: (e, _) => Center(
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 40),
              child: Text('Error loading medications: $e', style: const TextStyle(color: Colors.white70)),
            ),
          ),
          data: (meds) {
            if (meds.isEmpty) {
              return GlassCard(
                padding: const EdgeInsets.all(32),
                child: Center(
                  child: Column(
                    children: [
                      const Icon(Icons.medication_liquid_rounded, size: 48, color: AppColors.rosePink),
                      const SizedBox(height: 12),
                      Text('No medications scheduled', style: Theme.of(context).textTheme.titleSmall),
                      const SizedBox(height: 4),
                      Text('Tell ROSE about your medicines or tap + to add', style: Theme.of(context).textTheme.bodySmall),
                    ],
                  ),
                ),
              );
            }
            return Column(
              children: meds.map((med) => Dismissible(
                key: Key(med.id),
                direction: DismissDirection.endToStart,
                confirmDismiss: (_) async {
                  await _deleteMed(med);
                  return false; // dialog handles delete
                },
                background: Container(
                  alignment: Alignment.centerRight,
                  padding: const EdgeInsets.only(right: 20),
                  margin: const EdgeInsets.only(bottom: 10),
                  decoration: BoxDecoration(
                    color: AppColors.error.withValues(alpha: 0.8),
                    borderRadius: BorderRadius.circular(16),
                  ),
                  child: const Icon(Icons.delete, color: Colors.white),
                ),
                child: InkWell(
                  onTap: () => _showMedDetail(med),
                  borderRadius: BorderRadius.circular(16),
                  child: GlassCard(
                    margin: const EdgeInsets.only(bottom: 10),
                    padding: const EdgeInsets.all(16),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Container(
                          width: 48,
                          height: 48,
                          decoration: BoxDecoration(
                            borderRadius: BorderRadius.circular(14),
                            color: const Color(0xFFFF6B9D).withValues(alpha: 0.15),
                          ),
                          child: const Icon(Icons.medication_rounded, color: Color(0xFFFF6B9D), size: 24),
                        ),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                med.name,
                                style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
                              ),
                              const SizedBox(height: 2),
                              Text(
                                med.strength != null
                                    ? '${med.strength} · ${med.dosage}'
                                    : med.dosage,
                                style: const TextStyle(fontSize: 12, color: Colors.white70),
                              ),
                              const SizedBox(height: 6),
                              Wrap(
                                spacing: 6,
                                runSpacing: 4,
                                children: [
                                  Container(
                                    padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                                    decoration: BoxDecoration(
                                      color: const Color(0xFFFF6B9D).withValues(alpha: 0.15),
                                      borderRadius: BorderRadius.circular(6),
                                    ),
                                    child: Text(
                                      med.days != null && med.days!.isNotEmpty ? med.days! : med.frequency,
                                      style: const TextStyle(fontSize: 11, color: Color(0xFFFF6B9D), fontWeight: FontWeight.w600),
                                    ),
                                  ),
                                  if (med.foodInstruction != null && med.foodInstruction!.isNotEmpty)
                                    Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                                      decoration: BoxDecoration(
                                        color: Colors.amber.withValues(alpha: 0.15),
                                        borderRadius: BorderRadius.circular(6),
                                      ),
                                      child: Text(
                                        med.foodInstruction!,
                                        style: const TextStyle(fontSize: 11, color: Colors.amberAccent),
                                      ),
                                    ),
                                  if (med.stockQuantity != null)
                                    Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                                      decoration: BoxDecoration(
                                        color: Colors.teal.withValues(alpha: 0.15),
                                        borderRadius: BorderRadius.circular(6),
                                      ),
                                      child: Text(
                                        'Stock: ${med.stockQuantity!.toStringAsFixed(0)}',
                                        style: const TextStyle(fontSize: 11, color: Colors.tealAccent),
                                      ),
                                    ),
                                ],
                              ),
                            ],
                          ),
                        ),
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.end,
                          children: [
                            Text(
                              formatMedTime(med.time),
                              style: const TextStyle(
                                color: AppColors.rosePink,
                                fontWeight: FontWeight.bold,
                                fontSize: 13,
                              ),
                            ),
                            const SizedBox(height: 8),
                            IconButton(
                              padding: EdgeInsets.zero,
                              constraints: const BoxConstraints(),
                              onPressed: () => _editMed(context, med),
                              icon: const Icon(Icons.edit_outlined, color: Colors.white60, size: 20),
                              tooltip: 'Edit',
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
              )).toList(),
            );
          },
        ),
      ],
    );
  }

  void _addMed(BuildContext context) {
    final nameCtrl = TextEditingController();
    final strengthCtrl = TextEditingController();
    final qtyCtrl = TextEditingController(text: '1');
    final unitCtrl = TextEditingController(text: 'tablet');
    final formCtrl = TextEditingController(text: 'Tablet');
    final routeCtrl = TextEditingController(text: 'Oral');
    final timeCtrl = TextEditingController(text: '09:00');
    final freqCtrl = TextEditingController(text: 'Daily');
    final daysCtrl = TextEditingController();
    final foodCtrl = TextEditingController();
    final stockCtrl = TextEditingController();

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => Padding(
        padding: EdgeInsets.only(bottom: MediaQuery.of(context).viewInsets.bottom),
        child: Container(
          decoration: const BoxDecoration(
            color: Color(0xFF1E1E2E),
            borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
          ),
          padding: const EdgeInsets.all(24),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text(
                      'Add Medication',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700, color: Colors.white),
                    ),
                    IconButton(
                      onPressed: () => Navigator.pop(context),
                      icon: const Icon(Icons.close_rounded, color: Colors.white70),
                    ),
                  ],
                ),
                const SizedBox(height: 16),
                TextField(
                  controller: nameCtrl,
                  style: const TextStyle(color: Colors.white),
                  decoration: const InputDecoration(
                    labelText: 'Medicine Name *',
                    hintText: 'e.g. Calcium, Paracetamol',
                    prefixIcon: Icon(Icons.medication_rounded, color: Colors.white70),
                  ),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      flex: 2,
                      child: TextField(
                        controller: strengthCtrl,
                        style: const TextStyle(color: Colors.white),
                        decoration: const InputDecoration(
                          labelText: 'Strength',
                          hintText: 'e.g. 500mg, 1000 IU',
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      flex: 1,
                      child: TextField(
                        controller: qtyCtrl,
                        style: const TextStyle(color: Colors.white),
                        decoration: const InputDecoration(
                          labelText: 'Qty/Dose',
                          hintText: '1',
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      flex: 2,
                      child: TextField(
                        controller: unitCtrl,
                        style: const TextStyle(color: Colors.white),
                        decoration: const InputDecoration(
                          labelText: 'Unit',
                          hintText: 'tablet, drops, ml',
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: formCtrl,
                        style: const TextStyle(color: Colors.white),
                        decoration: const InputDecoration(
                          labelText: 'Form',
                          hintText: 'Tablet, Syrup, Drops',
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: TextField(
                        controller: routeCtrl,
                        style: const TextStyle(color: Colors.white),
                        decoration: const InputDecoration(
                          labelText: 'Route/Site',
                          hintText: 'Oral, Left eye, Ear',
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: timeCtrl,
                        style: const TextStyle(color: Colors.white),
                        decoration: const InputDecoration(
                          labelText: 'Reminder Time *',
                          hintText: '08:00',
                          prefixIcon: Icon(Icons.schedule_rounded, color: Colors.white70),
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: TextField(
                        controller: freqCtrl,
                        style: const TextStyle(color: Colors.white),
                        decoration: const InputDecoration(
                          labelText: 'Frequency',
                          hintText: 'Daily, Twice daily',
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: daysCtrl,
                  style: const TextStyle(color: Colors.white),
                  decoration: const InputDecoration(
                    labelText: 'Active Days / Recurrence',
                    hintText: 'e.g. Monday, Friday or Alternate days',
                    prefixIcon: Icon(Icons.calendar_today_rounded, color: Colors.white70),
                  ),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: foodCtrl,
                  style: const TextStyle(color: Colors.white),
                  decoration: const InputDecoration(
                    labelText: 'Food Instruction',
                    hintText: 'e.g. After food, 30 min before breakfast',
                    prefixIcon: Icon(Icons.restaurant_rounded, color: Colors.white70),
                  ),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: stockCtrl,
                  keyboardType: TextInputType.number,
                  style: const TextStyle(color: Colors.white),
                  decoration: const InputDecoration(
                    labelText: 'Remaining Stock',
                    hintText: 'e.g. 30',
                    prefixIcon: Icon(Icons.inventory_2_outlined, color: Colors.white70),
                  ),
                ),
                const SizedBox(height: 24),
                GlassButton(
                  label: 'Add Medication',
                  icon: Icons.add_rounded,
                  width: double.infinity,
                  onPressed: () async {
                    if (nameCtrl.text.trim().isEmpty) return;
                    try {
                      final strength = strengthCtrl.text.trim();
                      final qty = qtyCtrl.text.trim();
                      final unit = unitCtrl.text.trim();
                      final dParts = <String>[];
                      if (strength.isNotEmpty) dParts.add(strength);
                      if (qty.isNotEmpty && unit.isNotEmpty) {
                        dParts.add('$qty $unit');
                      } else if (unit.isNotEmpty) {
                        dParts.add('1 $unit');
                      }
                      final dosageStr = dParts.isNotEmpty ? dParts.join(', ') : '1 dose';

                      await ApiService.instance.post(
                        ApiConstants.medications,
                        data: {
                          'name': nameCtrl.text.trim(),
                          'dosage': dosageStr,
                          'strength': strength.isNotEmpty ? strength : null,
                          'dose_quantity': qty.isNotEmpty ? qty : '1',
                          'dose_unit': unit.isNotEmpty ? unit : null,
                          'dosage_form': formCtrl.text.trim().isNotEmpty ? formCtrl.text.trim() : null,
                          'route': routeCtrl.text.trim().isNotEmpty ? routeCtrl.text.trim() : null,
                          'frequency': freqCtrl.text.trim().isNotEmpty ? freqCtrl.text.trim() : 'daily',
                          'time': timeCtrl.text.trim().isNotEmpty ? timeCtrl.text.trim() : '08:00',
                          'times': [timeCtrl.text.trim().isNotEmpty ? timeCtrl.text.trim() : '08:00'],
                          'days': daysCtrl.text.trim().isNotEmpty ? daysCtrl.text.trim() : null,
                          'food_instruction': foodCtrl.text.trim().isNotEmpty ? foodCtrl.text.trim() : null,
                          'stock_quantity': stockCtrl.text.trim().isNotEmpty ? double.tryParse(stockCtrl.text.trim()) : null,
                          'notifications_enabled': true,
                          'call_reminders': true,
                        },
                      );
                      _invalidateAll();
                      if (context.mounted) Navigator.pop(context);
                    } catch (e) {
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Failed to add: $e')));
                      }
                    }
                  },
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  void _editMed(BuildContext context, Medication medication, {String? initialStatus, String? doseId}) {
    final nameCtrl = TextEditingController(text: medication.name);
    final strengthCtrl = TextEditingController(text: medication.strength ?? '');
    final qtyCtrl = TextEditingController(text: medication.doseQuantity ?? '1');
    final timeCtrl = TextEditingController(text: medication.time);
    final daysCtrl = TextEditingController(text: medication.days ?? '');
    final stockCtrl = TextEditingController(
        text: medication.stockQuantity != null ? medication.stockQuantity!.toStringAsFixed(0) : '');

    // Status dropdown choices
    const statusOptions = ['pending', 'taken', 'missed', 'skipped'];
    String selectedStatus = (initialStatus != null && statusOptions.contains(initialStatus.toLowerCase()))
        ? initialStatus.toLowerCase()
        : 'pending';

    final unitOptions = [
      'tablet',
      'capsule',
      'ml',
      'mg',
      'drop',
      'puff',
      'injection',
      'sachet',
      'cream',
      'unit',
    ];
    String selectedUnit = medication.doseUnit?.toLowerCase() ?? 'tablet';
    if (!unitOptions.contains(selectedUnit) && selectedUnit.isNotEmpty) {
      unitOptions.add(selectedUnit);
    }

    final freqOptions = [
      'Daily',
      'Once daily',
      'Twice daily',
      'Thrice daily',
      'Four times daily',
      'Every 8 hours',
      'Every 12 hours',
      'Weekly',
      'Alternate days',
      'As needed (SOS)',
    ];
    String selectedFreq = medication.frequency.trim();
    if (selectedFreq.isEmpty) selectedFreq = 'Daily';
    if (!freqOptions.any((f) => f.toLowerCase() == selectedFreq.toLowerCase())) {
      freqOptions.add(selectedFreq);
    } else {
      selectedFreq = freqOptions.firstWhere((f) => f.toLowerCase() == selectedFreq.toLowerCase());
    }

    final foodOptions = [
      'None / Anytime',
      'Before food',
      'After food',
      'With food',
      'Empty stomach',
      'Before bed',
    ];
    String selectedFood = medication.foodInstruction?.trim() ?? 'None / Anytime';
    if (selectedFood.isEmpty) selectedFood = 'None / Anytime';
    if (!foodOptions.any((f) => f.toLowerCase() == selectedFood.toLowerCase())) {
      foodOptions.add(selectedFood);
    } else {
      selectedFood = foodOptions.firstWhere((f) => f.toLowerCase() == selectedFood.toLowerCase());
    }

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (bContext) => StatefulBuilder(
        builder: (modalCtx, setModalState) => Padding(
          padding: EdgeInsets.only(bottom: MediaQuery.of(modalCtx).viewInsets.bottom),
          child: Container(
            decoration: const BoxDecoration(
              color: Color(0xFF1E1E2E),
              borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
            ),
            padding: const EdgeInsets.all(24),
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Edit Medication',
                        style: Theme.of(modalCtx).textTheme.titleLarge?.copyWith(
                              fontWeight: FontWeight.bold,
                              color: Colors.white,
                            ),
                      ),
                      IconButton(
                        onPressed: () => Navigator.pop(modalCtx),
                        icon: const Icon(Icons.close_rounded, color: Colors.white70),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  TextField(
                    controller: nameCtrl,
                    style: const TextStyle(color: Colors.white),
                    decoration: const InputDecoration(labelText: 'Medicine Name'),
                  ),
                  const SizedBox(height: 14),

                  // Dose Status Dropdown (Pending, Taken, Missed, Skipped)
                  DropdownButtonFormField<String>(
                    initialValue: selectedStatus,
                    dropdownColor: const Color(0xFF28283E),
                    style: const TextStyle(color: Colors.white, fontSize: 14),
                    decoration: const InputDecoration(
                      labelText: 'Dose Status',
                      prefixIcon: Icon(Icons.rule_rounded, color: Color(0xFFFF6B9D), size: 20),
                    ),
                    items: const [
                      DropdownMenuItem(
                        value: 'pending',
                        child: Row(
                          children: [
                            Icon(Icons.hourglass_empty_rounded, color: Colors.amberAccent, size: 16),
                            SizedBox(width: 8),
                            Text('Pending', style: TextStyle(color: Colors.amberAccent)),
                          ],
                        ),
                      ),
                      DropdownMenuItem(
                        value: 'taken',
                        child: Row(
                          children: [
                            Icon(Icons.check_circle_rounded, color: Color(0xFF10B981), size: 16),
                            SizedBox(width: 8),
                            Text('Taken', style: TextStyle(color: Color(0xFF10B981))),
                          ],
                        ),
                      ),
                      DropdownMenuItem(
                        value: 'missed',
                        child: Row(
                          children: [
                            Icon(Icons.cancel_rounded, color: Color(0xFFEF4444), size: 16),
                            SizedBox(width: 8),
                            Text('Missed', style: TextStyle(color: Color(0xFFEF4444))),
                          ],
                        ),
                      ),
                      DropdownMenuItem(
                        value: 'skipped',
                        child: Row(
                          children: [
                            Icon(Icons.next_plan_rounded, color: Colors.white60, size: 16),
                            SizedBox(width: 8),
                            Text('Skipped', style: TextStyle(color: Colors.white70)),
                          ],
                        ),
                      ),
                    ],
                    onChanged: (val) {
                      if (val != null) setModalState(() => selectedStatus = val);
                    },
                  ),
                  const SizedBox(height: 14),

                  // Strength, Quantity, Unit (Unit is Dropdown)
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        flex: 3,
                        child: TextField(
                          controller: strengthCtrl,
                          style: const TextStyle(color: Colors.white),
                          decoration: const InputDecoration(
                            labelText: 'Strength',
                            hintText: '500mg',
                            contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 12),
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        flex: 2,
                        child: TextField(
                          controller: qtyCtrl,
                          keyboardType: TextInputType.number,
                          style: const TextStyle(color: Colors.white),
                          decoration: const InputDecoration(
                            labelText: 'Qty',
                            contentPadding: EdgeInsets.symmetric(horizontal: 8, vertical: 12),
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        flex: 3,
                        child: DropdownButtonFormField<String>(
                          initialValue: selectedUnit,
                          isExpanded: true,
                          isDense: true,
                          dropdownColor: const Color(0xFF28283E),
                          style: const TextStyle(color: Colors.white, fontSize: 13),
                          decoration: const InputDecoration(
                            labelText: 'Unit',
                            contentPadding: EdgeInsets.symmetric(horizontal: 8, vertical: 12),
                          ),
                          items: unitOptions
                              .map((u) => DropdownMenuItem(
                                    value: u,
                                    child: Text(
                                      u,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(color: Colors.white, fontSize: 13),
                                    ),
                                  ))
                              .toList(),
                          onChanged: (val) {
                            if (val != null) setModalState(() => selectedUnit = val);
                          },
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 14),

                  // Time and Frequency Dropdown
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        flex: 2,
                        child: TextField(
                          controller: timeCtrl,
                          style: const TextStyle(color: Colors.white),
                          decoration: const InputDecoration(
                            labelText: 'Time (HH:mm)',
                            contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 12),
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        flex: 3,
                        child: DropdownButtonFormField<String>(
                          initialValue: selectedFreq,
                          isExpanded: true,
                          isDense: true,
                          dropdownColor: const Color(0xFF28283E),
                          style: const TextStyle(color: Colors.white, fontSize: 13),
                          decoration: const InputDecoration(
                            labelText: 'Frequency',
                            contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 12),
                          ),
                          items: freqOptions
                              .map((f) => DropdownMenuItem(
                                    value: f,
                                    child: Text(
                                      f,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(color: Colors.white, fontSize: 13),
                                    ),
                                  ))
                              .toList(),
                          onChanged: (val) {
                            if (val != null) setModalState(() => selectedFreq = val);
                          },
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 14),

                  // Food Instruction Dropdown
                  DropdownButtonFormField<String>(
                    initialValue: selectedFood,
                    dropdownColor: const Color(0xFF28283E),
                    style: const TextStyle(color: Colors.white, fontSize: 14),
                    decoration: const InputDecoration(
                      labelText: 'Food Instruction',
                      prefixIcon: Icon(Icons.restaurant_rounded, color: Colors.amberAccent, size: 18),
                    ),
                    items: foodOptions
                        .map((food) => DropdownMenuItem(
                              value: food,
                              child: Text(food, style: const TextStyle(color: Colors.white)),
                            ))
                        .toList(),
                    onChanged: (val) {
                      if (val != null) setModalState(() => selectedFood = val);
                    },
                  ),
                  const SizedBox(height: 14),

                  // Active Days
                  TextField(
                    controller: daysCtrl,
                    style: const TextStyle(color: Colors.white),
                    decoration: const InputDecoration(
                      labelText: 'Active Days (e.g. Monday, Friday, daily)',
                      prefixIcon: Icon(Icons.calendar_today_rounded, color: Colors.white60, size: 18),
                    ),
                  ),
                  const SizedBox(height: 14),

                  // Remaining Stock
                  TextField(
                    controller: stockCtrl,
                    keyboardType: TextInputType.number,
                    style: const TextStyle(color: Colors.white),
                    decoration: const InputDecoration(
                      labelText: 'Remaining Stock',
                      prefixIcon: Icon(Icons.inventory_2_outlined, color: Colors.white60, size: 18),
                    ),
                  ),
                  const SizedBox(height: 24),

                  GlassButton(
                    label: 'Save Changes',
                    icon: Icons.check_rounded,
                    width: double.infinity,
                    onPressed: () async {
                      if (nameCtrl.text.trim().isEmpty) return;
                      try {
                        final strength = strengthCtrl.text.trim();
                        final qty = qtyCtrl.text.trim();
                        final unit = selectedUnit;
                        final dParts = <String>[];
                        if (strength.isNotEmpty) dParts.add(strength);
                        if (qty.isNotEmpty && unit.isNotEmpty) {
                          dParts.add('$qty $unit');
                        }
                        final dosageStr = dParts.isNotEmpty ? dParts.join(', ') : medication.dosage;
                        final foodVal = selectedFood == 'None / Anytime' ? null : selectedFood;

                        // 1. Update medication details
                        await ApiService.instance.patch(
                          '${ApiConstants.medications}/${medication.id}',
                          data: {
                            'name': nameCtrl.text.trim(),
                            'dosage': dosageStr,
                            'strength': strength.isNotEmpty ? strength : null,
                            'dose_quantity': qty.isNotEmpty ? qty : '1',
                            'dose_unit': unit.isNotEmpty ? unit : null,
                            'time': timeCtrl.text.trim(),
                            'frequency': selectedFreq,
                            'days': daysCtrl.text.trim().isNotEmpty ? daysCtrl.text.trim() : null,
                            'food_instruction': foodVal,
                            'stock_quantity': stockCtrl.text.trim().isNotEmpty
                                ? double.tryParse(stockCtrl.text.trim())
                                : null,
                          },
                        );

                        // 2. Update dose status if changed
                        if (selectedStatus != (initialStatus ?? 'pending')) {
                          final targetId = doseId ?? medication.id;
                          if (selectedStatus == 'pending') {
                            await ApiService.instance.post('${ApiConstants.medications}/$targetId/undo');
                          } else {
                            await ApiService.instance.post(
                              '${ApiConstants.medications}/$targetId/log',
                              data: {
                                'status': selectedStatus,
                                'scheduled_time': timeCtrl.text.trim(),
                                'source': 'edit_modal',
                              },
                            );
                          }
                        }

                        _invalidateAll();
                        if (modalCtx.mounted) Navigator.pop(modalCtx);
                      } catch (e) {
                        if (modalCtx.mounted) {
                          ScaffoldMessenger.of(modalCtx).showSnackBar(SnackBar(content: Text('Failed to update: $e')));
                        }
                      }
                    },
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

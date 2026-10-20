import 'package:flutter/material.dart';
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
  final String time;
  final String frequency;
  final String? instructions;
  final bool notificationsEnabled;
  final int reminderMinutes;

  const Medication({
    required this.id,
    required this.name,
    required this.dosage,
    required this.time,
    required this.frequency,
    this.instructions,
    this.notificationsEnabled = true,
    this.reminderMinutes = 5,
  });

  factory Medication.fromJson(Map<String, dynamic> j) => Medication(
        id: j['id'] ?? '',
        name: j['name'] ?? '',
        dosage: j['dosage'] ?? '',
        time: j['time'] ?? '08:00',
        frequency: j['frequency'] ?? 'daily',
        instructions: j['instructions'],
        notificationsEnabled: j['notifications_enabled'] ?? true,
        reminderMinutes: j['reminder_minutes'] ?? 5,
      );
}

final medicationsProvider = FutureProvider<List<Medication>>((ref) async {
  try {
    final res = await ApiService.instance.get(ApiConstants.medications);
    return (res.data as List).map((e) => Medication.fromJson(e)).toList();
  } catch (_) {
    return <Medication>[];
  }
});

final adherenceProvider = FutureProvider<Map<String, dynamic>>((ref) async {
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
    ref.invalidate(unifiedTimelineProvider);
    ref.invalidate(adherenceProvider);
  }

  @override
  void initState() {
    super.initState();
    // Listen for AI-triggered extraction events and auto-refresh the list.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      ref.listen<AsyncValue<String>>(chatIntentProvider, (_, next) {
        next.whenData((intent) {
          if (intent == 'medication' || intent == 'medicine' || intent == 'medications') {
            _invalidateAll();
          }
        });
      });
    });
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
                width: 54,
                height: 54,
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

  @override
  Widget build(BuildContext context) {
    final medAsync = ref.watch(medicationsProvider);
    final adherenceAsync = ref.watch(adherenceProvider);

    return ModuleScaffold(
      title: 'Medications',
      icon: Icons.medication_rounded,
      accentColor: const Color(0xFFFF6B9D),
      actions: [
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
              child: Text('Error loading medications: $e'),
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
                      Text('No medications added', style: Theme.of(context).textTheme.titleSmall),
                      const SizedBox(height: 4),
                      Text('Tell ROSE about your medications', style: Theme.of(context).textTheme.bodySmall),
                    ],
                  ),
                ),
              );
            }
            return Column(
              children: meds.map((med) => Dismissible(
                key: Key(med.id),
                direction: DismissDirection.endToStart,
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
                onDismissed: (_) async {
                  try {
                    await ApiService.instance.delete('${ApiConstants.medications}/${med.id}');
                    _invalidateAll();
                  } catch (e) {
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text('Failed to delete: $e')),
                      );
                    }
                  }
                },
                child: GlassCard(
                  margin: const EdgeInsets.only(bottom: 10),
                  padding: const EdgeInsets.all(16),
                  child: Row(
                    children: [
                      Container(
                        width: 50,
                        height: 50,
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
                              style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
                            ),
                            Text(
                              '${med.dosage} · ${med.frequency}',
                              style: Theme.of(context).textTheme.bodySmall,
                            ),
                            const SizedBox(height: 4),
                            Text(
                              med.time,
                              style: const TextStyle(
                                color: AppColors.rosePink,
                                fontWeight: FontWeight.w600,
                                fontSize: 13,
                              ),
                            ),
                          ],
                        ),
                      ),
                      IconButton(
                        onPressed: () => _editMed(context, med),
                        icon: const Icon(Icons.edit_outlined, color: Colors.white70),
                        tooltip: 'Edit medication',
                      ),
                      IconButton(
                        onPressed: () async {
                          try {
                            await ApiService.instance.post('${ApiConstants.medications}/${med.id}/log');
                            _invalidateAll();
                            if (!context.mounted) return;
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text('Logged ${med.name} as taken!')),
                            );
                          } catch (e) {
                            if (!context.mounted) return;
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text('Failed to log medication: $e')),
                            );
                          }
                        },
                        icon: const Icon(Icons.check_circle_outline_rounded, color: Color(0xFFFF6B9D), size: 28),
                        tooltip: 'Log Taken',
                      ),
                    ],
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
    final dosageCtrl = TextEditingController();
    final timeCtrl = TextEditingController(text: '08:00');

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
            children: [
              Text(
                'Add Medication',
                style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 16),
              TextField(
                controller: nameCtrl,
                style: const TextStyle(color: Colors.white),
                decoration: const InputDecoration(
                  labelText: 'Medicine Name',
                  labelStyle: TextStyle(color: Colors.white70),
                  prefixIcon: Icon(Icons.medication_rounded, color: Colors.white70),
                  enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: Colors.white30)),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: dosageCtrl,
                style: const TextStyle(color: Colors.white),
                decoration: const InputDecoration(
                  labelText: 'Dosage & Instructions',
                  hintText: 'e.g. 500mg, after food',
                  hintStyle: TextStyle(color: Colors.white30),
                  labelStyle: TextStyle(color: Colors.white70),
                  prefixIcon: Icon(Icons.description_outlined, color: Colors.white70),
                  enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: Colors.white30)),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: timeCtrl,
                style: const TextStyle(color: Colors.white),
                decoration: const InputDecoration(
                  labelText: 'Reminder Time',
                  hintText: 'e.g. 08:00',
                  hintStyle: TextStyle(color: Colors.white30),
                  labelStyle: TextStyle(color: Colors.white70),
                  prefixIcon: Icon(Icons.schedule_rounded, color: Colors.white70),
                  enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: Colors.white30)),
                ),
              ),
              const SizedBox(height: 20),
              GlassButton(
                label: 'Add',
                icon: Icons.add_rounded,
                width: double.infinity,
                onPressed: () async {
                  if (nameCtrl.text.trim().isEmpty) return;
                  try {
                    await ApiService.instance.post(
                      ApiConstants.medications,
                      data: {
                        'name': nameCtrl.text.trim(),
                        'dosage': dosageCtrl.text.trim(),
                        'frequency': 'daily',
                        'times': [timeCtrl.text.trim()],
                      },
                    );
                    _invalidateAll();
                    if (context.mounted) {
                      Navigator.pop(context);
                    }
                  } catch (e) {
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text('Failed to add: $e')),
                      );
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

  void _editMed(BuildContext context, Medication medication) {
    final name = TextEditingController(text: medication.name);
    final dosage = TextEditingController(text: medication.dosage);
    final time = TextEditingController(text: medication.time);
    final frequency = TextEditingController(text: medication.frequency);
    showDialog(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Edit medication'),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: name, decoration: const InputDecoration(labelText: 'Medicine name')),
            TextField(controller: dosage, decoration: const InputDecoration(labelText: 'Dosage')),
            TextField(controller: frequency, decoration: const InputDecoration(labelText: 'Frequency')),
            TextField(controller: time, decoration: const InputDecoration(labelText: 'Time (HH:mm)')),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext), child: const Text('Cancel')),
          FilledButton(
            onPressed: () async {
              if (name.text.trim().isEmpty) return;
              try {
                await ApiService.instance.patch('${ApiConstants.medications}/${medication.id}', data: {
                  'name': name.text.trim(),
                  'dosage': dosage.text.trim(),
                  'frequency': frequency.text.trim(),
                  'time': time.text.trim(),
                });
                _invalidateAll();
                if (dialogContext.mounted) Navigator.pop(dialogContext);
              } catch (e) {
                if (dialogContext.mounted) {
                  ScaffoldMessenger.of(dialogContext).showSnackBar(SnackBar(content: Text('Failed to update: $e')));
                }
              }
            },
            child: const Text('Save'),
          ),
        ],
      ),
    );
  }
}

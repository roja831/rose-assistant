import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';

class MemoryItem {
  final String id;
  final String content;
  final String type; // pattern, fact, preference
  final int reinforceCount;
  final DateTime savedAt;

  const MemoryItem({
    required this.id,
    required this.content,
    required this.type,
    this.reinforceCount = 1,
    required this.savedAt,
  });

  factory MemoryItem.fromJson(Map<String, dynamic> j) => MemoryItem(
    id: j['id'], content: j['content'], type: j['type'],
    reinforceCount: j['reinforce_count'] ?? 1,
    savedAt: DateTime.parse(j['saved_at']));
}

final memoryProvider = FutureProvider<List<MemoryItem>>((ref) async {
  try {
    final res = await ApiService.instance.get(ApiConstants.memory);
    return (res.data as List).map((e) => MemoryItem.fromJson(e)).toList();
  } catch (_) { return []; }
});

class MemoryScreen extends ConsumerWidget {
  const MemoryScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final memAsync = ref.watch(memoryProvider);

    return ModuleScaffold(
      title: 'Personal Memory',
      icon: Icons.psychology_rounded,
      accentColor: const Color(0xFF9B7FE8),
      children: [
        GlassCard(
          padding: const EdgeInsets.all(16),
          child: Row(
            children: [
              const Icon(Icons.lightbulb_rounded, color: AppColors.roseAmber, size: 28),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('What ROSE Remembers',
                      style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
                    Text('Things you\'ve shared that ROSE keeps in mind',
                      style: Theme.of(context).textTheme.bodySmall),
                  ],
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 16),
        ...['Patterns', 'Facts', 'Preferences'].map((type) => Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 8),
              child: Text(type, style: Theme.of(context).textTheme.titleSmall
                ?.copyWith(color: AppColors.darkTextSecondary)),
            ),
            memAsync.when(
              loading: () => const Center(child: CircularProgressIndicator()),
              error: (_, __) => const SizedBox.shrink(),
              data: (items) {
                final filtered = items.where((i) => i.type.toLowerCase() == type.toLowerCase()).toList();
                if (filtered.isEmpty) {
                  return GlassCard(
                    padding: const EdgeInsets.all(16),
                    child: Text('Nothing yet — ROSE will learn as you chat',
                      style: Theme.of(context).textTheme.bodySmall,
                      textAlign: TextAlign.center),
                  );
                }
                return Column(
                  children: filtered.map((item) => Dismissible(
                    key: Key(item.id),
                    direction: DismissDirection.endToStart,
                    background: Container(
                      alignment: Alignment.centerRight,
                      padding: const EdgeInsets.only(right: 20),
                      margin: const EdgeInsets.only(bottom: 8),
                      decoration: BoxDecoration(
                        color: AppColors.error.withValues(alpha: 0.8),
                        borderRadius: BorderRadius.circular(16),
                      ),
                      child: const Icon(Icons.delete, color: Colors.white),
                    ),
                    onDismissed: (_) async {
                      try {
                        await ApiService.instance.delete('${ApiConstants.memory}/${item.id}');
                        ref.invalidate(memoryProvider);
                      } catch (err) {
                        if (context.mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(content: Text('Failed to delete: $err')),
                          );
                        }
                      }
                    },
                    child: GlassCard(
                      margin: const EdgeInsets.only(bottom: 8),
                      padding: const EdgeInsets.all(14),
                      child: Row(
                        children: [
                          Expanded(child: Text(item.content,
                            style: Theme.of(context).textTheme.bodyMedium)),
                          if (item.reinforceCount > 1)
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                              decoration: BoxDecoration(
                                borderRadius: BorderRadius.circular(8),
                                color: AppColors.rosePurple.withValues(alpha: 0.15)),
                              child: Text('×${item.reinforceCount}',
                                style: const TextStyle(
                                  fontSize: 11, color: AppColors.rosePurple, fontWeight: FontWeight.w700)),
                            ),
                        ],
                      ),
                    ).animate(delay: 50.ms).fadeIn(),
                  )).toList(),
                );
              },
            ),
            const SizedBox(height: 8),
          ],
        )),
      ],
      fab: FloatingActionButton(
        onPressed: () => _showAddMemoryDialog(context, ref),
        backgroundColor: AppColors.roseAmber,
        child: const Icon(Icons.add, color: Colors.white),
      ),
    );
  }

  void _showAddMemoryDialog(BuildContext context, WidgetRef ref) {
    final tc = TextEditingController();
    String selectedType = 'Facts';

    showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setState) => AlertDialog(
          title: const Text('Add Memory'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: tc,
                decoration: const InputDecoration(hintText: 'What should ROSE remember?'),
                maxLines: 3,
              ),
              const SizedBox(height: 16),
              DropdownButtonFormField<String>(
                value: selectedType,
                items: ['Patterns', 'Facts', 'Preferences'].map((e) => DropdownMenuItem(value: e, child: Text(e))).toList(),
                onChanged: (v) => setState(() => selectedType = v!),
                decoration: const InputDecoration(labelText: 'Type'),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: () async {
                if (tc.text.trim().isEmpty) return;
                try {
                  await ApiService.instance.post(ApiConstants.memory, data: {
                    'content': tc.text.trim(),
                    'type': selectedType == 'Facts' ? 'fact' : selectedType == 'Patterns' ? 'pattern' : 'preference',
                    'category': 'manual',
                  });
                  ref.invalidate(memoryProvider);
                  if (ctx.mounted) Navigator.pop(ctx);
                } catch (e) {
                  if (ctx.mounted) {
                    ScaffoldMessenger.of(ctx).showSnackBar(SnackBar(content: Text('Error: $e')));
                  }
                }
              },
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
  }
}

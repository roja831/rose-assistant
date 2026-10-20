import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:rose_app/shared/providers/extraction_provider.dart';

class ExtractionBanner extends ConsumerWidget {
  final String category;

  const ExtractionBanner({super.key, required this.category});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final extractions = ref.watch(extractionsProvider);
    final categoryExtractions = extractions.where((e) => e.category == category).toList();

    if (categoryExtractions.isEmpty) {
      return const SizedBox.shrink();
    }

    return Column(
      children: categoryExtractions.map((extraction) {
        return Container(
          margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: Theme.of(context).colorScheme.primaryContainer.withValues(alpha: 0.4),
            borderRadius: BorderRadius.circular(16),
            border: Border.all(
              color: Theme.of(context).colorScheme.primary.withValues(alpha: 0.3),
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Icon(
                    Icons.auto_awesome,
                    size: 16,
                    color: Theme.of(context).colorScheme.primary,
                  ),
                  const SizedBox(width: 8),
                  Text(
                    'AI Extracted Insight',
                    style: TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                      color: Theme.of(context).colorScheme.primary,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                extraction.content,
                style: const TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w500,
                ),
              ),
              const SizedBox(height: 12),
              Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
                  TextButton(
                    onPressed: () {
                      ref.read(extractionsProvider.notifier).dismissExtraction(extraction.id);
                    },
                    child: const Text('Dismiss'),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    onPressed: () {
                      ref.read(extractionsProvider.notifier).confirmExtraction(extraction.id);
                    },
                    style: FilledButton.styleFrom(
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                    ),
                    child: const Text('Confirm'),
                  ),
                ],
              ),
            ],
          ),
        );
      }).toList(),
    );
  }
}

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/theme/app_theme.dart';
import '../../../shared/widgets/glass_widgets.dart';

/// CameraVisionPanel
/// 
/// A glass-morphic overlay panel that displays the result of the
/// on-device ML Kit OCR helper (or Multimodal Live output).
///
/// It listens for events or accepts parsed OCR data.
class CameraVisionPanel extends StatelessWidget {
  final Map<String, dynamic>? ocrData;
  final VoidCallback onClose;
  final VoidCallback onRetake;

  const CameraVisionPanel({
    super.key,
    required this.ocrData,
    required this.onClose,
    required this.onRetake,
  });

  @override
  Widget build(BuildContext context) {
    if (ocrData == null) {
      return const SizedBox.shrink();
    }

    final rawText = ocrData!['raw_text'] as String?;
    final merchant = ocrData!['merchant'] as String?;
    final total = ocrData!['total_amount'] as String?;
    final date = ocrData!['due_date'] as String?;

    return Positioned(
      bottom: 120, // Above the orb
      left: 16,
      right: 16,
      child: GlassCard(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Row(
                  children: [
                    const Icon(Icons.document_scanner, color: AppColors.roseCyan),
                    const SizedBox(width: 8),
                    Text('Document Analysis', style: Theme.of(context).textTheme.titleMedium),
                  ],
                ),
                IconButton(
                  icon: const Icon(Icons.close, color: Colors.white70),
                  onPressed: onClose,
                ),
              ],
            ),
            const Divider(color: Colors.white24),
            if (merchant != null || total != null || date != null) ...[
              _buildField('Merchant', merchant),
              _buildField('Amount', total),
              _buildField('Due Date', date),
              const Divider(color: Colors.white24),
            ],
            const Text(
              'Raw Text extracted:',
              style: TextStyle(color: Colors.white70, fontSize: 12),
            ),
            const SizedBox(height: 8),
            Container(
              height: 100,
              padding: const EdgeInsets.all(8),
              decoration: BoxDecoration(
                color: Colors.black26,
                borderRadius: BorderRadius.circular(8),
              ),
              child: SingleChildScrollView(
                child: Text(
                  rawText ?? 'No text detected.',
                  style: const TextStyle(color: Colors.white, fontSize: 12),
                ),
              ),
            ),
            const SizedBox(height: 12),
            Row(
              mainAxisAlignment: MainAxisAlignment.end,
              children: [
                TextButton.icon(
                  onPressed: onRetake,
                  icon: const Icon(Icons.camera, color: Colors.white),
                  label: const Text('Retake', style: TextStyle(color: Colors.white)),
                ),
                const SizedBox(width: 8),
                ElevatedButton.icon(
                  onPressed: () {
                    if (rawText != null) {
                      Clipboard.setData(ClipboardData(text: rawText));
                    }
                  },
                  icon: const Icon(Icons.copy),
                  label: const Text('Copy All'),
                )
              ],
            )
          ],
        ),
      ),
    );
  }

  Widget _buildField(String label, String? value) {
    if (value == null || value.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 8.0),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: const TextStyle(color: Colors.white70)),
          Text(value, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
        ],
      ),
    );
  }
}

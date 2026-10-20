import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';

class InventoryItem {
  final String id, name, category;
  final num quantity;
  final num quantityToBuy;
  final String? unit;
  final String status;
  const InventoryItem({
    required this.id, required this.name, required this.category,
    required this.quantity, this.quantityToBuy = 0, this.unit, this.status = 'in_stock',
  });
  factory InventoryItem.fromJson(Map<String, dynamic> j) => InventoryItem(
    id: j['id'], name: j['name'], category: j['category'] ?? 'General',
    quantity: (j['quantity'] ?? 0) as num,
    quantityToBuy: (j['quantity_to_buy'] ?? 0) as num,
    unit: j['unit'], status: j['status'] ?? 'in_stock');
}

final inventoryProvider = FutureProvider<List<InventoryItem>>((ref) async {
  try {
    final res = await ApiService.instance.get(ApiConstants.inventory);
    return (res.data as List).map((e) => InventoryItem.fromJson(e)).toList();
  } catch (_) { return []; }
});

class InventoryScreen extends ConsumerStatefulWidget {
  const InventoryScreen({super.key});
  @override
  ConsumerState<InventoryScreen> createState() => _InventoryScreenState();
}

class _InventoryScreenState extends ConsumerState<InventoryScreen> {
  static const _categories = ['General', 'Kitchen', 'Bathroom', 'Bedroom', 'Electronics', 'Groceries', 'Cleaning', 'Other'];
  static const _statuses = ['in_stock', 'low', 'out_of_stock', 'to_buy'];

  Color _statusColor(String s) => switch (s.toLowerCase()) {
    'out_of_stock' => AppColors.error,
    'low' => const Color(0xFFFFB347),
    'to_buy' || 'needed' => const Color(0xFF6C63FF),
    _ => Colors.green,
  };

  String _statusLabel(String s) => switch (s.toLowerCase()) {
    'out_of_stock' => 'Out of Stock',
    'low' => 'Low',
    'to_buy' || 'needed' => 'Need to Buy',
    _ => 'In Stock',
  };

  String _formatNum(num n) => n == n.roundToDouble() ? n.toInt().toString() : n.toString();

  IconData _categoryIcon(String c) => switch (c.toLowerCase()) {
    'kitchen' || 'groceries' => Icons.kitchen_rounded,
    'bathroom' => Icons.bathroom_rounded,
    'bedroom' => Icons.bed_rounded,
    'electronics' => Icons.devices_rounded,
    'cleaning' => Icons.cleaning_services_rounded,
    _ => Icons.inventory_2_rounded,
  };

  void _showAddOrEditDialog({InventoryItem? item}) {
    final nameCtrl = TextEditingController(text: item?.name ?? '');
    final qtyCtrl = TextEditingController(text: (item?.quantity ?? 1).toString());
    final unitCtrl = TextEditingController(text: item?.unit ?? '');
    String category = item?.category ?? 'General';
    String status = item?.status ?? 'in_stock';

    showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setS) => AlertDialog(
          backgroundColor: AppColors.darkSurface,
          title: Text(item == null ? 'Add Item' : 'Edit Item',
            style: const TextStyle(color: AppColors.darkTextPrimary)),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              TextField(
                controller: nameCtrl, autofocus: true,
                style: const TextStyle(color: AppColors.darkTextPrimary),
                decoration: const InputDecoration(
                  labelText: 'Item Name', labelStyle: TextStyle(color: AppColors.darkTextSecondary),
                  enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: AppColors.darkGlassBorder)),
                ),
              ),
              const SizedBox(height: 12),
              Row(children: [
                Expanded(child: TextField(
                  controller: qtyCtrl, keyboardType: TextInputType.number,
                  style: const TextStyle(color: AppColors.darkTextPrimary),
                  decoration: const InputDecoration(labelText: 'Quantity',
                    labelStyle: TextStyle(color: AppColors.darkTextSecondary),
                    enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: AppColors.darkGlassBorder))),
                )),
                const SizedBox(width: 12),
                Expanded(child: TextField(
                  controller: unitCtrl,
                  style: const TextStyle(color: AppColors.darkTextPrimary),
                  decoration: const InputDecoration(labelText: 'Unit (optional)',
                    labelStyle: TextStyle(color: AppColors.darkTextSecondary),
                    enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: AppColors.darkGlassBorder))),
                )),
              ]),
              const SizedBox(height: 16),
              DropdownButtonFormField<String>(
                value: category, dropdownColor: AppColors.darkSurface,
                style: const TextStyle(color: AppColors.darkTextPrimary),
                decoration: const InputDecoration(labelText: 'Category',
                  labelStyle: TextStyle(color: AppColors.darkTextSecondary),
                  enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: AppColors.darkGlassBorder))),
                items: _categories.map((c) => DropdownMenuItem(value: c, child: Text(c))).toList(),
                onChanged: (v) => setS(() => category = v!),
              ),
              const SizedBox(height: 16),
              DropdownButtonFormField<String>(
                value: status, dropdownColor: AppColors.darkSurface,
                style: const TextStyle(color: AppColors.darkTextPrimary),
                decoration: const InputDecoration(labelText: 'Status',
                  labelStyle: TextStyle(color: AppColors.darkTextSecondary),
                  enabledBorder: UnderlineInputBorder(borderSide: BorderSide(color: AppColors.darkGlassBorder))),
                items: _statuses.map((s) => DropdownMenuItem(value: s, child: Text(_statusLabel(s)))).toList(),
                onChanged: (v) => setS(() => status = v!),
              ),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel', style: TextStyle(color: AppColors.darkTextSecondary))),
            TextButton(
              onPressed: () async {
                final name = nameCtrl.text.trim();
                if (name.isEmpty) return;
                Navigator.pop(ctx);
                final data = {
                  'name': name, 'category': category,
                  'quantity': int.tryParse(qtyCtrl.text) ?? 1,
                  'unit': unitCtrl.text.trim().isEmpty ? null : unitCtrl.text.trim(),
                  'status': status,
                };
                try {
                  if (item == null) {
                    await ApiService.instance.post(ApiConstants.inventory, data: data);
                  } else {
                    await ApiService.instance.put('${ApiConstants.inventory}/${item.id}', data: data);
                  }
                  ref.invalidate(inventoryProvider);
                } catch (e) {
                  if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Error: $e')));
                }
              },
              child: Text(item == null ? 'Add' : 'Save', style: const TextStyle(color: AppColors.roseCyan)),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final invAsync = ref.watch(inventoryProvider);

    return ModuleScaffold(
      title: 'Home Inventory',
      icon: Icons.inventory_2_rounded,
      accentColor: const Color(0xFFFFB347),
      actions: [
        IconButton(
          icon: const Icon(Icons.add_circle_outline, color: Color(0xFFFFB347)),
          tooltip: 'Add item',
          onPressed: () => _showAddOrEditDialog(),
        ),
      ],
      children: [
        invAsync.when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (_, __) => const SizedBox.shrink(),
          data: (items) {
            if (items.isEmpty) {
              return GlassCard(
                padding: const EdgeInsets.all(32),
                child: Center(
                  child: Column(children: [
                    const Icon(Icons.inventory_2_rounded, size: 48, color: Color(0xFFFFB347)),
                    const SizedBox(height: 12),
                    Text('No items yet', style: Theme.of(context).textTheme.titleSmall),
                    const SizedBox(height: 6),
                    Text('Tap + to add items, or tell ROSE in chat',
                      style: Theme.of(context).textTheme.bodySmall, textAlign: TextAlign.center),
                  ]),
                ),
              );
            }
            return Column(
              children: items.map((item) => Dismissible(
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
                    await ApiService.instance.delete('${ApiConstants.inventory}/${item.id}');
                    ref.invalidate(inventoryProvider);
                  } catch (err) {
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Failed to delete: $err')));
                    }
                  }
                },
                child: GestureDetector(
                  onDoubleTap: () => _showAddOrEditDialog(item: item),
                  child: GlassCard(
                    margin: const EdgeInsets.only(bottom: 8),
                    padding: const EdgeInsets.all(14),
                    child: Row(children: [
                      Container(
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: const Color(0xFFFFB347).withValues(alpha: 0.15),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Icon(_categoryIcon(item.category), color: const Color(0xFFFFB347), size: 22),
                      ),
                      const SizedBox(width: 14),
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(item.name, style: Theme.of(context).textTheme.titleSmall),
                          const SizedBox(height: 2),
                          Text(
                            (item.status == 'to_buy' || item.status == 'needed' || (item.quantityToBuy > 0 && item.quantity == 0))
                                ? '${item.category} · Need to Buy: ${_formatNum(item.quantityToBuy)}${item.unit != null ? " ${item.unit}" : ""}'
                                : item.quantityToBuy > 0
                                    ? '${item.category} · Stock: ${_formatNum(item.quantity)} · Need: ${_formatNum(item.quantityToBuy)}${item.unit != null ? " ${item.unit}" : ""}'
                                    : '${item.category} · Qty: ${_formatNum(item.quantity)}${item.unit != null ? " ${item.unit}" : ""}',
                            style: Theme.of(context).textTheme.bodySmall),
                        ]),
                      ),
                      const SizedBox(width: 8),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                        decoration: BoxDecoration(
                          color: _statusColor(item.status).withValues(alpha: 0.15),
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: _statusColor(item.status).withValues(alpha: 0.4)),
                        ),
                        child: Text(_statusLabel(item.status),
                          style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: _statusColor(item.status))),
                      ),
                    ]),
                  ),
                ),
              )).toList(),
            );
          },
        ),
      ],
    );
  }
}


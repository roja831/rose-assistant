import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../shared/widgets/extraction_banner.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';

class InventoryItem {
  final String id;
  final String name;
  final String? originalName;
  final String category;
  final num? quantity; // Home stock quantity
  final num? quantityToBuy; // Shopping list need quantity
  final String? quantityStatus; // specified / unspecified
  final String? needStatus; // out_of_stock / running_low / normal
  final String? purchaseStatus; // needed / purchased / not_needed
  final String? unit;
  final String? packageSize;
  final String? priority;
  final String? notes;
  final String? source;
  final String status; // in_stock / low / out_of_stock / to_buy
  final DateTime? createdAt;
  final DateTime? updatedAt;

  const InventoryItem({
    required this.id,
    required this.name,
    this.originalName,
    required this.category,
    this.quantity,
    this.quantityToBuy,
    this.quantityStatus,
    this.needStatus,
    this.purchaseStatus,
    this.unit,
    this.packageSize,
    this.priority,
    this.notes,
    this.source,
    this.status = 'to_buy',
    this.createdAt,
    this.updatedAt,
  });

  factory InventoryItem.fromJson(Map<String, dynamic> j) {
    num? parseNum(dynamic v) {
      if (v == null) return null;
      if (v is num) return v;
      return num.tryParse(v.toString());
    }

    return InventoryItem(
      id: j['id'] ?? '',
      name: j['name'] ?? '',
      originalName: j['original_name'],
      category: j['category'] ?? 'Groceries',
      quantity: parseNum(j['quantity']),
      quantityToBuy: parseNum(j['quantity_to_buy']),
      quantityStatus: j['quantity_status'],
      needStatus: j['need_status'],
      purchaseStatus: j['purchase_status'] ?? 'needed',
      unit: j['unit'],
      packageSize: j['package_size'],
      priority: j['priority'] ?? 'normal',
      notes: j['notes'],
      source: j['source'],
      status: j['status'] ?? 'to_buy',
      createdAt: j['created_at'] != null ? DateTime.tryParse(j['created_at']) : null,
      updatedAt: j['updated_at'] != null ? DateTime.tryParse(j['updated_at']) : null,
    );
  }

  bool get isShoppingNeed =>
      purchaseStatus == 'needed' ||
      status == 'to_buy' ||
      status == 'low' ||
      status == 'out_of_stock' ||
      (quantityToBuy != null && quantityToBuy! > 0);

  bool get isPurchased => purchaseStatus == 'purchased';

  bool get isHomeStock =>
      status == 'in_stock' ||
      (quantity != null && quantity! > 0) ||
      (purchaseStatus != 'needed' && quantityToBuy == null);
}

final inventoryProvider = FutureProvider.autoDispose<List<InventoryItem>>((ref) async {
  try {
    final res = await ApiService.instance.get(ApiConstants.inventory);
    return (res.data as List).map((e) => InventoryItem.fromJson(e)).toList();
  } catch (_) {
    return <InventoryItem>[];
  }
});

class InventoryScreen extends ConsumerStatefulWidget {
  const InventoryScreen({super.key});

  @override
  ConsumerState<InventoryScreen> createState() => _InventoryScreenState();
}

class _InventoryScreenState extends ConsumerState<InventoryScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  final TextEditingController _searchCtrl = TextEditingController();
  final Set<String> _locallyDeletedIds = {};
  String _selectedCategory = 'All';

  static const _categories = [
    'All',
    'Groceries',
    'Grains',
    'Flour',
    'Vegetables',
    'Fruits',
    'Cooking essentials',
    'Dairy',
    'Eggs',
    'Snacks',
    'Bakery',
    'Personal care',
    'Cleaning supplies',
    'Toiletries',
    'Household supplies',
    'Water',
    'Bottled products',
    'Other',
  ];

  static const _units = [
    'kg',
    'g',
    'L',
    'ml',
    'packets',
    'boxes',
    'bottles',
    'pieces',
    'cans',
    'tubes',
    'bars',
    'rolls',
    'loaves',
    'bundles',
    'bags',
    'cylinder',
  ];

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 3, vsync: this);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      ref.invalidate(inventoryProvider);
    });
  }

  @override
  void dispose() {
    _tabController.dispose();
    _searchCtrl.dispose();
    super.dispose();
  }

  void _refresh() {
    HapticFeedback.lightImpact();
    setState(() {
      _locallyDeletedIds.clear();
    });
    ref.invalidate(inventoryProvider);
  }

  String _formatNum(num? n) {
    if (n == null) return '';
    return n == n.roundToDouble() ? n.toInt().toString() : n.toString();
  }

  Color _statusColor(String status, String? needStatus) {
    if (status == 'out_of_stock' || needStatus == 'out_of_stock') {
      return const Color(0xFFFF5252); // Red
    }
    if (status == 'low' || needStatus == 'running_low') {
      return const Color(0xFFFFB347); // Amber / orange
    }
    if (status == 'to_buy' || status == 'needed') {
      return const Color(0xFF6C63FF); // Violet / indigo
    }
    return const Color(0xFF00C853); // Emerald / green
  }

  String _statusLabel(String status, String? needStatus, num? toBuyQty, num? stockQty) {
    if (status == 'out_of_stock' || needStatus == 'out_of_stock') {
      return 'Out of Stock';
    }
    if (status == 'low' || needStatus == 'running_low') {
      return 'Running Low';
    }
    if (status == 'to_buy' || status == 'needed') {
      return 'Need to Buy';
    }
    return 'In Stock';
  }

  IconData _categoryIcon(String c) {
    switch (c.toLowerCase()) {
      case 'grains':
      case 'flour':
        return Icons.grain_rounded;
      case 'vegetables':
        return Icons.eco_rounded;
      case 'fruits':
        return Icons.apple_rounded;
      case 'cooking essentials':
        return Icons.soup_kitchen_rounded;
      case 'dairy':
        return Icons.water_drop_rounded;
      case 'eggs':
        return Icons.egg_rounded;
      case 'snacks':
        return Icons.cookie_rounded;
      case 'bakery':
        return Icons.bakery_dining_rounded;
      case 'personal care':
      case 'toiletries':
        return Icons.spa_rounded;
      case 'cleaning supplies':
        return Icons.cleaning_services_rounded;
      case 'household supplies':
        return Icons.inventory_2_rounded;
      case 'water':
      case 'bottled products':
        return Icons.local_drink_rounded;
      default:
        return Icons.shopping_basket_rounded;
    }
  }

  Future<void> _markPurchased(InventoryItem item) async {
    HapticFeedback.mediumImpact();
    try {
      await ApiService.instance.patch('${ApiConstants.inventory}/${item.id}/purchase', data: {
        'quantity': item.quantityToBuy ?? 1.0,
      });
      _refresh();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Error: $e')));
      }
    }
  }

  Future<void> _reopenItem(InventoryItem item) async {
    HapticFeedback.lightImpact();
    try {
      await ApiService.instance.patch('${ApiConstants.inventory}/${item.id}/reopen');
      _refresh();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Error: $e')));
      }
    }
  }

  Future<void> _deleteItem(InventoryItem item) async {
    HapticFeedback.lightImpact();
    try {
      await ApiService.instance.delete('${ApiConstants.inventory}/${item.id}');
      _refresh();
    } catch (e) {
      if (mounted) {
        setState(() {
          _locallyDeletedIds.remove(item.id);
        });
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Error: $e')));
      }
    }
  }

  Future<void> _adjustStock(InventoryItem item, double delta) async {
    HapticFeedback.selectionClick();
    final current = (item.quantity ?? 0.0).toDouble();
    final newQty = (current + delta).clamp(0.0, 9999.0);
    try {
      await ApiService.instance.put('${ApiConstants.inventory}/${item.id}', data: {
        'quantity': newQty,
        'status': newQty == 0 ? 'out_of_stock' : (newQty <= 1 ? 'low' : 'in_stock'),
      });
      _refresh();
    } catch (_) {}
  }

  void _showAddOrEditDialog({InventoryItem? item}) {
    final nameCtrl = TextEditingController(text: item?.name ?? '');
    final toBuyQtyCtrl = TextEditingController(
      text: item?.quantityToBuy != null ? _formatNum(item!.quantityToBuy) : '',
    );
    final stockQtyCtrl = TextEditingController(
      text: item?.quantity != null ? _formatNum(item!.quantity) : '',
    );
    final unitCtrl = TextEditingController(text: item?.unit ?? 'kg');
    final packageCtrl = TextEditingController(text: item?.packageSize ?? '');
    final notesCtrl = TextEditingController(text: item?.notes ?? '');

    bool isUnspecified = item != null && item.quantityToBuy == null && item.quantityStatus == 'unspecified';
    String category = item?.category ?? 'Groceries';
    if (!_categories.contains(category) || category == 'All') category = 'Groceries';
    String needStatus = item?.needStatus ?? 'normal';
    if (needStatus == 'low') needStatus = 'running_low';
    if (needStatus != 'normal' && needStatus != 'running_low' && needStatus != 'out_of_stock') {
      needStatus = 'normal';
    }
    String priority = item?.priority ?? 'normal';

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setS) => Padding(
          padding: EdgeInsets.only(bottom: MediaQuery.of(ctx).viewInsets.bottom),
          child: Container(
            constraints: BoxConstraints(
              maxHeight: MediaQuery.of(ctx).size.height * 0.88,
            ),
            decoration: const BoxDecoration(
              color: Color(0xFF1E1E2E),
              borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
              border: Border(top: BorderSide(color: AppColors.darkGlassBorder, width: 1)),
            ),
            child: SafeArea(
              top: false,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Center(
                    child: Container(
                      margin: const EdgeInsets.only(top: 12, bottom: 8),
                      width: 40,
                      height: 4,
                      decoration: BoxDecoration(
                        color: Colors.white24,
                        borderRadius: BorderRadius.circular(2),
                      ),
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Row(
                          children: [
                            Container(
                              padding: const EdgeInsets.all(8),
                              decoration: BoxDecoration(
                                color: const Color(0xFFFFB347).withValues(alpha: 0.18),
                                borderRadius: BorderRadius.circular(10),
                              ),
                              child: Icon(
                                item == null ? Icons.add_shopping_cart_rounded : Icons.edit_note_rounded,
                                color: const Color(0xFFFFB347),
                                size: 20,
                              ),
                            ),
                            const SizedBox(width: 12),
                            Text(
                              item == null ? 'Add to Shopping List' : 'Edit Item',
                              style: const TextStyle(
                                color: AppColors.darkTextPrimary,
                                fontWeight: FontWeight.bold,
                                fontSize: 18,
                              ),
                            ),
                          ],
                        ),
                        IconButton(
                          onPressed: () => Navigator.pop(ctx),
                          icon: const Icon(Icons.close_rounded, color: AppColors.darkTextSecondary),
                        ),
                      ],
                    ),
                  ),
                  const Divider(color: AppColors.darkGlassBorder, height: 1),
                  Flexible(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.fromLTRB(20, 16, 20, 24),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          TextField(
                            controller: nameCtrl,
                            autofocus: item == null,
                            style: const TextStyle(color: AppColors.darkTextPrimary),
                            decoration: InputDecoration(
                              labelText: 'Item Name *',
                              hintText: 'e.g. Rice, Milk, Cooking Oil',
                              labelStyle: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
                              hintStyle: TextStyle(color: AppColors.darkTextSecondary.withValues(alpha: 0.5), fontSize: 13),
                              filled: true,
                              fillColor: Colors.white.withValues(alpha: 0.05),
                              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFFFB347), width: 1.5)),
                            ),
                          ),
                          const SizedBox(height: 12),
                          InkWell(
                            onTap: () {
                              setS(() {
                                isUnspecified = !isUnspecified;
                                if (isUnspecified) toBuyQtyCtrl.clear();
                              });
                            },
                            borderRadius: BorderRadius.circular(8),
                            child: Padding(
                              padding: const EdgeInsets.symmetric(vertical: 4),
                              child: Row(
                                children: [
                                  SizedBox(
                                    height: 24,
                                    width: 24,
                                    child: Checkbox(
                                      value: isUnspecified,
                                      activeColor: const Color(0xFFFFB347),
                                      checkColor: Colors.black,
                                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(4)),
                                      onChanged: (val) {
                                        setS(() {
                                          isUnspecified = val ?? false;
                                          if (isUnspecified) toBuyQtyCtrl.clear();
                                        });
                                      },
                                    ),
                                  ),
                                  const SizedBox(width: 8),
                                  const Text(
                                    'Quantity Unspecified (e.g. "Buy Toothpaste")',
                                    style: TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
                                  ),
                                ],
                              ),
                            ),
                          ),
                          const SizedBox(height: 12),
                          if (!isUnspecified) ...[
                            Row(
                              children: [
                                Expanded(
                                  flex: 3,
                                  child: TextField(
                                    controller: toBuyQtyCtrl,
                                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                                    style: const TextStyle(color: AppColors.darkTextPrimary),
                                    decoration: InputDecoration(
                                      labelText: 'To Buy Qty',
                                      hintText: 'e.g. 2, 500',
                                      labelStyle: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
                                      filled: true,
                                      fillColor: Colors.white.withValues(alpha: 0.05),
                                      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                                      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                                      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                                      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFFFB347), width: 1.5)),
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 12),
                                Expanded(
                                  flex: 2,
                                  child: DropdownButtonFormField<String>(
                                    initialValue: _units.contains(unitCtrl.text) ? unitCtrl.text : 'kg',
                                    dropdownColor: const Color(0xFF232338),
                                    style: const TextStyle(color: AppColors.darkTextPrimary),
                                    decoration: InputDecoration(
                                      labelText: 'Unit',
                                      labelStyle: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
                                      filled: true,
                                      fillColor: Colors.white.withValues(alpha: 0.05),
                                      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                                      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                                      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                                      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFFFB347), width: 1.5)),
                                    ),
                                    items: _units.map((u) => DropdownMenuItem(value: u, child: Text(u))).toList(),
                                    onChanged: (u) => setS(() => unitCtrl.text = u ?? 'kg'),
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 12),
                          ],
                          DropdownButtonFormField<String>(
                            initialValue: _categories.contains(category) && category != 'All' ? category : 'Groceries',
                            dropdownColor: const Color(0xFF232338),
                            style: const TextStyle(color: AppColors.darkTextPrimary),
                            decoration: InputDecoration(
                              labelText: 'Category',
                              labelStyle: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
                              filled: true,
                              fillColor: Colors.white.withValues(alpha: 0.05),
                              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFFFB347), width: 1.5)),
                            ),
                            items: _categories
                                .where((c) => c != 'All')
                                .map((c) => DropdownMenuItem(value: c, child: Text(c)))
                                .toList(),
                            onChanged: (v) => setS(() => category = v ?? 'Groceries'),
                          ),
                          const SizedBox(height: 12),
                          DropdownButtonFormField<String>(
                            initialValue: (needStatus == 'normal' || needStatus == 'running_low' || needStatus == 'out_of_stock')
                                ? needStatus
                                : 'normal',
                            dropdownColor: const Color(0xFF232338),
                            style: const TextStyle(color: AppColors.darkTextPrimary),
                            decoration: InputDecoration(
                              labelText: 'Need Status',
                              labelStyle: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
                              filled: true,
                              fillColor: Colors.white.withValues(alpha: 0.05),
                              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFFFB347), width: 1.5)),
                            ),
                            items: const [
                              DropdownMenuItem(value: 'normal', child: Text('Normal Purchase Need')),
                              DropdownMenuItem(value: 'running_low', child: Text('Running Low ⚠️')),
                              DropdownMenuItem(value: 'out_of_stock', child: Text('Out of Stock 🔴')),
                            ],
                            onChanged: (v) => setS(() => needStatus = v ?? 'normal'),
                          ),
                          const SizedBox(height: 12),
                          TextField(
                            controller: stockQtyCtrl,
                            keyboardType: const TextInputType.numberWithOptions(decimal: true),
                            style: const TextStyle(color: AppColors.darkTextPrimary),
                            decoration: InputDecoration(
                              labelText: 'Home Stock (optional)',
                              hintText: 'Current quantity available at home',
                              labelStyle: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
                              hintStyle: TextStyle(color: AppColors.darkTextSecondary.withValues(alpha: 0.5), fontSize: 13),
                              filled: true,
                              fillColor: Colors.white.withValues(alpha: 0.05),
                              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFFFB347), width: 1.5)),
                            ),
                          ),
                          const SizedBox(height: 12),
                          TextField(
                            controller: notesCtrl,
                            style: const TextStyle(color: AppColors.darkTextPrimary),
                            decoration: InputDecoration(
                              labelText: 'Notes / Brand Preference',
                              hintText: 'e.g. Basmati, 500 ml bottle',
                              labelStyle: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
                              hintStyle: TextStyle(color: AppColors.darkTextSecondary.withValues(alpha: 0.5), fontSize: 13),
                              filled: true,
                              fillColor: Colors.white.withValues(alpha: 0.05),
                              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: AppColors.darkGlassBorder)),
                              focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFFFFB347), width: 1.5)),
                            ),
                          ),
                          const SizedBox(height: 20),
                          Row(
                            children: [
                              if (item != null) ...[
                                TextButton.icon(
                                  onPressed: () {
                                    Navigator.pop(ctx);
                                    setState(() {
                                      _locallyDeletedIds.add(item.id);
                                    });
                                    _deleteItem(item);
                                  },
                                  icon: const Icon(Icons.delete_outline, color: AppColors.error, size: 20),
                                  label: const Text('Delete', style: TextStyle(color: AppColors.error)),
                                ),
                                const Spacer(),
                              ] else ...[
                                TextButton(
                                  onPressed: () => Navigator.pop(ctx),
                                  child: const Text('Cancel', style: TextStyle(color: AppColors.darkTextSecondary)),
                                ),
                                const SizedBox(width: 8),
                              ],
                              ElevatedButton(
                                style: ElevatedButton.styleFrom(
                                  backgroundColor: const Color(0xFFFFB347),
                                  foregroundColor: Colors.black,
                                  padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 12),
                                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                                  elevation: 2,
                                ),
                                onPressed: () async {
                                  final name = nameCtrl.text.trim();
                                  if (name.isEmpty) return;
                                  Navigator.pop(ctx);

                                  final toBuyParsed = isUnspecified ? null : double.tryParse(toBuyQtyCtrl.text.trim());
                                  final stockParsed = double.tryParse(stockQtyCtrl.text.trim());

                                  final payload = {
                                    'name': name,
                                    'category': category,
                                    'unit': unitCtrl.text.trim().isNotEmpty ? unitCtrl.text.trim() : null,
                                    'quantity_to_buy': toBuyParsed,
                                    'quantity': stockParsed,
                                    'quantity_status': isUnspecified ? 'unspecified' : 'specified',
                                    'need_status': needStatus,
                                    'priority': priority,
                                    'notes': notesCtrl.text.trim().isNotEmpty ? notesCtrl.text.trim() : null,
                                    'package_size': packageCtrl.text.trim().isNotEmpty ? packageCtrl.text.trim() : null,
                                    'status': needStatus == 'out_of_stock'
                                        ? 'out_of_stock'
                                        : (needStatus == 'running_low' ? 'low' : 'to_buy'),
                                    'purchase_status': 'needed',
                                  };

                                  try {
                                    if (item == null) {
                                      await ApiService.instance.post(ApiConstants.inventory, data: payload);
                                    } else {
                                      await ApiService.instance.put('${ApiConstants.inventory}/${item.id}', data: payload);
                                    }
                                    _refresh();
                                  } catch (e) {
                                    if (mounted) {
                                      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Error: $e')));
                                    }
                                  }
                                },
                                child: Text(
                                  item == null ? 'Add to List' : 'Save Changes',
                                  style: const TextStyle(fontWeight: FontWeight.bold),
                                ),
                              ),
                            ],
                          ),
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

  @override
  Widget build(BuildContext context) {
    final invAsync = ref.watch(inventoryProvider);

    return ModuleScaffold(
      title: 'Home Inventory',
      icon: Icons.inventory_2_rounded,
      accentColor: const Color(0xFFFFB347),
      actions: [
        IconButton(
          icon: const Icon(Icons.refresh_rounded, color: Color(0xFFFFB347)),
          tooltip: 'Refresh',
          onPressed: _refresh,
        ),
        IconButton(
          icon: const Icon(Icons.add_circle_outline, color: Color(0xFFFFB347)),
          tooltip: 'Add item',
          onPressed: () => _showAddOrEditDialog(),
        ),
      ],
      children: [
        const ExtractionBanner(category: 'inventory'),
        const SizedBox(height: 8),

        // Search bar
        GlassCard(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
          child: Row(
            children: [
              const Icon(Icons.search_rounded, color: AppColors.darkTextSecondary, size: 20),
              const SizedBox(width: 10),
              Expanded(
                child: TextField(
                  controller: _searchCtrl,
                  onChanged: (_) => setState(() {}),
                  style: const TextStyle(color: AppColors.darkTextPrimary, fontSize: 14),
                  decoration: const InputDecoration(
                    hintText: 'Search groceries, items, stock…',
                    hintStyle: TextStyle(color: AppColors.darkTextSecondary, fontSize: 14),
                    border: InputBorder.none,
                    isDense: true,
                  ),
                ),
              ),
              if (_searchCtrl.text.isNotEmpty)
                IconButton(
                  icon: const Icon(Icons.clear_rounded, size: 18, color: AppColors.darkTextSecondary),
                  onPressed: () => setState(() => _searchCtrl.clear()),
                ),
            ],
          ),
        ),

        const SizedBox(height: 12),

        // Category Filter Chips
        SizedBox(
          height: 38,
          child: ListView.builder(
            scrollDirection: Axis.horizontal,
            itemCount: _categories.length,
            itemBuilder: (ctx, idx) {
              final cat = _categories[idx];
              final isSelected = _selectedCategory == cat;
              return Padding(
                padding: const EdgeInsets.only(right: 8),
                child: ChoiceChip(
                  label: Text(
                    cat,
                    style: TextStyle(
                      fontSize: 12,
                      fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
                      color: isSelected ? Colors.black : AppColors.darkTextPrimary,
                    ),
                  ),
                  selected: isSelected,
                  selectedColor: const Color(0xFFFFB347),
                  backgroundColor: AppColors.darkSurface,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(16),
                    side: BorderSide(
                      color: isSelected ? const Color(0xFFFFB347) : AppColors.darkGlassBorder,
                    ),
                  ),
                  onSelected: (_) => setState(() => _selectedCategory = cat),
                ),
              );
            },
          ),
        ),

        const SizedBox(height: 16),

        // Segmented Tabs: Shopping List | Home Stock | Purchased History
        Container(
          height: 44,
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 3),
          decoration: BoxDecoration(
            color: AppColors.darkSurface,
            borderRadius: BorderRadius.circular(24),
            border: Border.all(color: AppColors.darkGlassBorder),
          ),
          child: TabBar(
            controller: _tabController,
            labelPadding: const EdgeInsets.symmetric(horizontal: 2),
            indicator: BoxDecoration(
              gradient: const LinearGradient(
                colors: [Color(0xFFFFB347), Color(0xFFFF8C00)],
              ),
              borderRadius: BorderRadius.circular(20),
            ),
            indicatorSize: TabBarIndicatorSize.tab,
            dividerColor: Colors.transparent,
            labelColor: Colors.black,
            unselectedLabelColor: AppColors.darkTextSecondary,
            labelStyle: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12),
            tabs: const [
              Tab(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.shopping_cart_rounded, size: 14),
                      SizedBox(width: 4),
                      Text('To Buy', style: TextStyle(fontSize: 12)),
                    ],
                  ),
                ),
              ),
              Tab(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.home_rounded, size: 14),
                      SizedBox(width: 4),
                      Text('Stock', style: TextStyle(fontSize: 12)),
                    ],
                  ),
                ),
              ),
              Tab(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.history_rounded, size: 14),
                      SizedBox(width: 4),
                      Text('Purchased', style: TextStyle(fontSize: 12)),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),

        const SizedBox(height: 16),

        // Main Tab Content
        invAsync.when(
          loading: () => const Center(
            child: Padding(
              padding: EdgeInsets.all(40),
              child: CircularProgressIndicator(color: Color(0xFFFFB347)),
            ),
          ),
          error: (err, _) => GlassCard(
            padding: const EdgeInsets.all(20),
            child: Center(
              child: Text('Failed to load items: $err', style: const TextStyle(color: AppColors.error)),
            ),
          ),
          data: (allItems) {
            final query = _searchCtrl.text.trim().toLowerCase();

            // Filter by search, category & locally deleted items
            List<InventoryItem> filtered = allItems.where((i) {
              if (_locallyDeletedIds.contains(i.id)) return false;
              final matchCat = _selectedCategory == 'All' || i.category.toLowerCase() == _selectedCategory.toLowerCase();
              final matchQuery = query.isEmpty ||
                  i.name.toLowerCase().contains(query) ||
                  (i.notes ?? '').toLowerCase().contains(query);
              return matchCat && matchQuery;
            }).toList();

            return AnimatedBuilder(
              animation: _tabController,
              builder: (context, _) {
                final tabIndex = _tabController.index;
                List<InventoryItem> tabItems;

                if (tabIndex == 0) {
                  // Shopping List (Items needed to buy)
                  tabItems = filtered.where((i) => i.isShoppingNeed && !i.isPurchased).toList();
                } else if (tabIndex == 1) {
                  // Home Stock
                  tabItems = filtered.where((i) => i.isHomeStock || (i.quantity != null && i.quantity! > 0)).toList();
                } else {
                  // Purchased History
                  tabItems = filtered.where((i) => i.isPurchased).toList();
                }

                if (tabItems.isEmpty) {
                  return GlassCard(
                    padding: const EdgeInsets.all(36),
                    child: Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            tabIndex == 0
                                ? Icons.shopping_bag_outlined
                                : (tabIndex == 1 ? Icons.inventory_2_outlined : Icons.check_circle_outline),
                            size: 48,
                            color: const Color(0xFFFFB347).withValues(alpha: 0.6),
                          ),
                          const SizedBox(height: 12),
                          Text(
                            tabIndex == 0
                                ? 'Shopping List is Clear!'
                                : (tabIndex == 1 ? 'No Home Stock Tracked' : 'No Purchased Items Yet'),
                            style: Theme.of(context).textTheme.titleSmall?.copyWith(
                                  color: AppColors.darkTextPrimary,
                                  fontWeight: FontWeight.bold,
                                ),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            tabIndex == 0
                                ? 'Tell ROSE "We are out of rice" or tap + to add items.'
                                : 'Items marked as purchased will appear in home stock.',
                            style: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 12),
                            textAlign: TextAlign.center,
                          ),
                        ],
                      ),
                    ),
                  );
                }

                return Column(
                  children: tabItems.map((item) => _buildItemCard(item, tabIndex)).toList(),
                );
              },
            );
          },
        ),
      ],
    );
  }

  Widget _buildItemCard(InventoryItem item, int tabIndex) {
    final statusColor = _statusColor(item.status, item.needStatus);
    final statusLabel = _statusLabel(item.status, item.needStatus, item.quantityToBuy, item.quantity);
    final unitStr = item.unit != null && item.unit!.isNotEmpty ? ' ${item.unit}' : '';

    return Dismissible(
      key: ValueKey('inv_${item.id}_$tabIndex'),
      direction: DismissDirection.endToStart,
      background: Container(
        alignment: Alignment.centerRight,
        padding: const EdgeInsets.only(right: 20),
        margin: const EdgeInsets.only(bottom: 10),
        decoration: BoxDecoration(
          color: AppColors.error.withValues(alpha: 0.85),
          borderRadius: BorderRadius.circular(16),
        ),
        child: const Icon(Icons.delete_sweep_rounded, color: Colors.white, size: 26),
      ),
      onDismissed: (_) {
        setState(() {
          _locallyDeletedIds.add(item.id);
        });
        _deleteItem(item);
      },
      child: GlassCard(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        child: InkWell(
          onTap: () => _showAddOrEditDialog(item: item),
          borderRadius: BorderRadius.circular(16),
          child: Row(
            children: [
              // Category Icon Container
              Container(
                padding: const EdgeInsets.all(11),
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    colors: [
                      const Color(0xFFFFB347).withValues(alpha: 0.25),
                      const Color(0xFFFF8C00).withValues(alpha: 0.15),
                    ],
                  ),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: const Color(0xFFFFB347).withValues(alpha: 0.3)),
                ),
                child: Icon(_categoryIcon(item.category), color: const Color(0xFFFFB347), size: 22),
              ),
              const SizedBox(width: 14),

              // Item details
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            item.name,
                            style: Theme.of(context).textTheme.titleSmall?.copyWith(
                                  fontWeight: FontWeight.bold,
                                  color: AppColors.darkTextPrimary,
                                ),
                          ),
                        ),
                        if (item.priority == 'high')
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                            decoration: BoxDecoration(
                              color: const Color(0xFFFF5252).withValues(alpha: 0.15),
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: const Text('HIGH', style: TextStyle(color: Color(0xFFFF5252), fontSize: 9, fontWeight: FontWeight.bold)),
                          ),
                      ],
                    ),
                    const SizedBox(height: 3),
                    Row(
                      children: [
                        Flexible(
                          child: Text(
                            item.category,
                            style: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 11),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        if (item.notes != null && item.notes!.isNotEmpty) ...[
                          const Text(' · ', style: TextStyle(color: AppColors.darkTextSecondary, fontSize: 11)),
                          Expanded(
                            child: Text(
                              item.notes!,
                              style: const TextStyle(color: Color(0xFFFFB347), fontSize: 11, fontStyle: FontStyle.italic),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                      ],
                    ),
                    const SizedBox(height: 6),

                    // Quantities & badges
                    Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      children: [
                        // Quantity pill
                        if (tabIndex == 0) ...[
                          if (item.quantityToBuy != null)
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                              decoration: BoxDecoration(
                                color: const Color(0xFFFFB347).withValues(alpha: 0.18),
                                borderRadius: BorderRadius.circular(10),
                                border: Border.all(color: const Color(0xFFFFB347).withValues(alpha: 0.4)),
                              ),
                              child: Text(
                                'Need: ${_formatNum(item.quantityToBuy)}$unitStr',
                                style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold, color: Color(0xFFFFB347)),
                              ),
                            )
                          else
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                              decoration: BoxDecoration(
                                color: Colors.grey.withValues(alpha: 0.2),
                                borderRadius: BorderRadius.circular(10),
                              ),
                              child: const Text(
                                'Qty: Unspecified',
                                style: TextStyle(fontSize: 11, color: AppColors.darkTextSecondary),
                              ),
                            ),
                          if (item.quantity != null && item.quantity! > 0)
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                              decoration: BoxDecoration(
                                color: Colors.blueGrey.withValues(alpha: 0.2),
                                borderRadius: BorderRadius.circular(10),
                              ),
                              child: Text(
                                'Stock: ${_formatNum(item.quantity)}$unitStr',
                                style: const TextStyle(fontSize: 11, color: AppColors.darkTextSecondary),
                              ),
                            ),
                        ] else if (tabIndex == 1) ...[
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                            decoration: BoxDecoration(
                              color: const Color(0xFF00C853).withValues(alpha: 0.15),
                              borderRadius: BorderRadius.circular(10),
                              border: Border.all(color: const Color(0xFF00C853).withValues(alpha: 0.3)),
                            ),
                            child: Text(
                              'Stock: ${_formatNum(item.quantity ?? 0)}$unitStr',
                              style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold, color: Color(0xFF00C853)),
                            ),
                          ),
                        ] else ...[
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                            decoration: BoxDecoration(
                              color: Colors.green.withValues(alpha: 0.15),
                              borderRadius: BorderRadius.circular(10),
                            ),
                            child: const Text(
                              '✓ Purchased',
                              style: TextStyle(fontSize: 11, color: Color(0xFF00C853), fontWeight: FontWeight.bold),
                            ),
                          ),
                        ],

                        // Status pill
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                          decoration: BoxDecoration(
                            color: statusColor.withValues(alpha: 0.15),
                            borderRadius: BorderRadius.circular(10),
                            border: Border.all(color: statusColor.withValues(alpha: 0.4)),
                          ),
                          child: Text(
                            statusLabel,
                            style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: statusColor),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),

              const SizedBox(width: 8),

              // Action buttons per tab
              if (tabIndex == 0) ...[
                // Mark Purchased Action
                IconButton(
                  tooltip: 'Mark Purchased',
                  icon: const Icon(Icons.check_circle_outline, color: Color(0xFF00C853), size: 28),
                  onPressed: () => _markPurchased(item),
                ),
              ] else if (tabIndex == 1) ...[
                // Stock Adjust +/-
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    InkWell(
                      onTap: () => _adjustStock(item, -1.0),
                      borderRadius: BorderRadius.circular(8),
                      child: Container(
                        padding: const EdgeInsets.all(4),
                        decoration: BoxDecoration(
                          color: AppColors.darkSurface,
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: AppColors.darkGlassBorder),
                        ),
                        child: const Icon(Icons.remove, size: 16, color: AppColors.darkTextPrimary),
                      ),
                    ),
                    const SizedBox(width: 6),
                    InkWell(
                      onTap: () => _adjustStock(item, 1.0),
                      borderRadius: BorderRadius.circular(8),
                      child: Container(
                        padding: const EdgeInsets.all(4),
                        decoration: BoxDecoration(
                          color: AppColors.darkSurface,
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: AppColors.darkGlassBorder),
                        ),
                        child: const Icon(Icons.add, size: 16, color: AppColors.darkTextPrimary),
                      ),
                    ),
                  ],
                ),
              ] else ...[
                // Reopen / Buy Again Action
                IconButton(
                  tooltip: 'Add back to Shopping List',
                  icon: const Icon(Icons.replay_rounded, color: Color(0xFFFFB347), size: 24),
                  onPressed: () => _reopenItem(item),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

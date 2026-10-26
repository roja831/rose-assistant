import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../chat/providers/chat_provider.dart';
import '../../expenses/screens/expenses_screen.dart' show expensesProvider, expenseSummaryProvider, expenseAnalyticsProvider;
import 'package:intl/intl.dart';

final billsProvider = FutureProvider<List<Bill>>((ref) async {
  try {
    final res = await ApiService.instance.get(ApiConstants.bills);
    return (res.data as List).map((e) => Bill.fromJson(e)).toList();
  } catch (_) {
    return <Bill>[];
  }
});

class Bill {
  final String id, name, category;
  final double amount;
  final double amountPaid;
  final double remainingBalance;
  final DateTime dueDate;
  final bool isPaid;
  final bool isRecurring;
  final bool isEstimated;
  final String status;
  final String? provider;
  final String? billingPeriod;
  
  const Bill({
    required this.id, 
    required this.name, 
    required this.category, 
    required this.amount, 
    required this.amountPaid,
    required this.remainingBalance,
    required this.dueDate, 
    this.isPaid = false,
    this.isRecurring = false,
    this.isEstimated = false,
    this.status = 'pending',
    this.provider,
    this.billingPeriod,
  });
  
  factory Bill.fromJson(Map<String, dynamic> j) {
    final amt = (j['amount'] as num).toDouble();
    final paid = (j['amount_paid'] as num?)?.toDouble() ?? (j['is_paid'] == true ? amt : 0.0);
    final rem = (j['remaining_balance'] as num?)?.toDouble() ?? (j['is_paid'] == true ? 0.0 : amt);
    return Bill(
      id: j['id'], 
      name: j['name'], 
      category: j['category'] ?? 'Other',
      amount: amt, 
      amountPaid: paid,
      remainingBalance: rem,
      dueDate: j['due_date'] != null ? DateTime.parse(j['due_date']).toLocal() : DateTime.now(), 
      isPaid: j['is_paid'] ?? false,
      isRecurring: j['is_recurring'] ?? false,
      isEstimated: j['is_estimated'] ?? false,
      status: j['status'] ?? (j['is_paid'] == true ? 'paid' : (paid > 0 ? 'partially_paid' : 'pending')),
      provider: j['provider'],
      billingPeriod: j['billing_period'],
    );
  }
}

class BillsScreen extends ConsumerStatefulWidget {
  const BillsScreen({super.key});
  @override
  ConsumerState<BillsScreen> createState() => _BillsScreenState();
}

class _BillsScreenState extends ConsumerState<BillsScreen> {
  List<Bill> _bills = [];
  bool _isLoading = true;
  StreamSubscription<String>? _domainChanges;

  @override
  void initState() {
    super.initState();
    _load();
    _domainChanges = ChatIntentBroadcaster.instance.stream.listen((module) {
      final m = module.toLowerCase();
      if ((m.contains('bill') || m.contains('expense')) && mounted) {
        _invalidateAll();
        _load();
      }
    });
  }

  void _invalidateAll() {
    ref.invalidate(billsProvider);
    ref.invalidate(expensesProvider);
    ref.invalidate(expenseSummaryProvider);
    ref.invalidate(expenseAnalyticsProvider);
  }

  @override
  void dispose() {
    _domainChanges?.cancel();
    super.dispose();
  }
  
  Future<void> _load() async {
    setState(() => _isLoading = true);
    try {
      final res = await ApiService.instance.get(ApiConstants.bills);
      setState(() {
        _bills = (res.data as List).map((e) => Bill.fromJson(e)).toList();
        _isLoading = false;
      });
    } catch (_) {
      setState(() => _isLoading = false);
    }
  }

  void _showEditSheet({Bill? bill}) {
    final nameCtrl = TextEditingController(text: bill?.name ?? '');
    final amountCtrl = TextEditingController(text: bill?.amount.toString() ?? '');
    DateTime? selectedDate = bill?.dueDate;
    bool isRecurring = bill?.isRecurring ?? false;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setModalState) {
          return Container(
            padding: EdgeInsets.only(
              bottom: MediaQuery.of(context).viewInsets.bottom,
              left: 16, right: 16, top: 24,
            ),
            decoration: BoxDecoration(
              color: Theme.of(context).scaffoldBackgroundColor,
              borderRadius: const BorderRadius.vertical(top: Radius.circular(24)),
            ),
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(bill == null ? 'Add Bill' : 'Edit Bill', 
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold)),
                  const SizedBox(height: 16),
                  
                  TextField(
                    controller: nameCtrl,
                    decoration: const InputDecoration(labelText: 'Bill Name', border: OutlineInputBorder()),
                  ),
                  const SizedBox(height: 16),
                  
                  TextField(
                    controller: amountCtrl,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Amount (\u20b9)', border: OutlineInputBorder()),
                  ),
                  const SizedBox(height: 16),
                  
                  ListTile(
                    title: const Text('Due Date'),
                    subtitle: Text(selectedDate != null ? DateFormat('dd MMM yyyy').format(selectedDate!) : 'Select Date'),
                    trailing: const Icon(Icons.calendar_today),
                    shape: const RoundedRectangleBorder(borderRadius: BorderRadius.all(Radius.circular(8)), side: BorderSide(color: Colors.white24)),
                    onTap: () async {
                      final dt = await showDatePicker(
                        context: context,
                        initialDate: selectedDate ?? DateTime.now(),
                        firstDate: DateTime(2020),
                        lastDate: DateTime(2030),
                      );
                      if (dt != null) setModalState(() => selectedDate = dt);
                    },
                  ),
                  const SizedBox(height: 16),
                  
                  SwitchListTile(
                    title: const Text('Recurring Bill'),
                    subtitle: const Text('Auto-generates next month'),
                    value: isRecurring,
                    onChanged: (v) => setModalState(() => isRecurring = v),
                  ),
                  
                  const SizedBox(height: 24),
                  
                  Row(
                    children: [
                      if (bill != null && !bill.isPaid)
                        Expanded(
                          child: ElevatedButton.icon(
                            style: ElevatedButton.styleFrom(
                              backgroundColor: AppColors.success,
                              padding: const EdgeInsets.symmetric(vertical: 16),
                            ),
                            onPressed: () async {
                              Navigator.pop(context);
                              await ApiService.instance.patch('${ApiConstants.bills}/${bill.id}/pay', data: {});
                              _invalidateAll();
                              _load();
                              ChatIntentBroadcaster.instance.emit('bill');
                              ChatIntentBroadcaster.instance.emit('expense');
                            },
                            icon: const Icon(Icons.check_circle, color: Colors.white),
                            label: const Text('Mark Paid', style: TextStyle(color: Colors.white)),
                          ),
                        ),
                      if (bill != null && !bill.isPaid) const SizedBox(width: 8),
                      
                      Expanded(
                        child: ElevatedButton(
                          style: ElevatedButton.styleFrom(padding: const EdgeInsets.symmetric(vertical: 16)),
                          onPressed: () async {
                            final name = nameCtrl.text.trim();
                            final amt = double.tryParse(amountCtrl.text) ?? 0;
                            if (name.isEmpty || selectedDate == null) return;
                            
                            Navigator.pop(context);
                            final data = {
                              'name': name,
                              'amount': amt,
                              'due_date': selectedDate!.toIso8601String(),
                              'is_recurring': isRecurring,
                              'category': 'Other'
                            };
                            
                            if (bill == null) {
                              await ApiService.instance.post(ApiConstants.bills, data: data);
                            } else {
                              await ApiService.instance.patch('${ApiConstants.bills}/${bill.id}', data: data);
                            }
                            _invalidateAll();
                            _load();
                            ChatIntentBroadcaster.instance.emit('bill');
                            ChatIntentBroadcaster.instance.emit('expense');
                          },
                          child: Text(bill == null ? 'Save' : 'Update'),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 24),
                ],
              ),
            ),
          );
        }
      ),
    );
  }

  void _showPayBillDialog(Bill b) {
    final amountCtrl = TextEditingController(text: b.remainingBalance.toStringAsFixed(0));
    final notesCtrl = TextEditingController();
    String selectedMethod = 'UPI';

    showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setDialogState) {
          return Dialog(
            backgroundColor: Colors.transparent,
            child: GlassCard(
              padding: const EdgeInsets.all(20),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.all(8),
                        decoration: BoxDecoration(
                          color: const Color(0xFFFF6B6B).withValues(alpha: 0.15),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: const Icon(Icons.payment_rounded, color: Color(0xFFFF6B6B), size: 20),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'Pay ${b.name}',
                              style: Theme.of(context).textTheme.titleMedium?.copyWith(
                                fontWeight: FontWeight.bold,
                                color: Colors.white,
                              ),
                            ),
                            Text(
                              'Total: \u20b9${b.amount.toStringAsFixed(0)} | Remaining: \u20b9${b.remainingBalance.toStringAsFixed(0)}',
                              style: const TextStyle(fontSize: 11, color: Colors.white54),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  TextField(
                    controller: amountCtrl,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    decoration: InputDecoration(
                      labelText: 'Amount to Pay (\u20b9)',
                      hintText: 'Enter amount',
                      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                      helperText: b.remainingBalance < b.amount
                          ? 'Partial payment active (\u20b9${b.amountPaid.toStringAsFixed(0)} already paid)'
                          : null,
                    ),
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: selectedMethod,
                    decoration: InputDecoration(
                      labelText: 'Payment Method',
                      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                    dropdownColor: const Color(0xFF1E1E2E),
                    items: const [
                      DropdownMenuItem(value: 'UPI', child: Text('UPI / GPay / PhonePe')),
                      DropdownMenuItem(value: 'Net Banking', child: Text('Net Banking')),
                      DropdownMenuItem(value: 'Credit / Debit Card', child: Text('Credit / Debit Card')),
                      DropdownMenuItem(value: 'Cash', child: Text('Cash')),
                    ],
                    onChanged: (v) {
                      if (v != null) setDialogState(() => selectedMethod = v);
                    },
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: notesCtrl,
                    decoration: InputDecoration(
                      labelText: 'Notes / Reference (Optional)',
                      hintText: 'e.g. Transaction ID or note',
                      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                  ),
                  const SizedBox(height: 20),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton(
                          onPressed: () => Navigator.pop(ctx),
                          style: OutlinedButton.styleFrom(
                            padding: const EdgeInsets.symmetric(vertical: 12),
                            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                          ),
                          child: const Text('Cancel'),
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: ElevatedButton(
                          onPressed: () async {
                            final payAmt = double.tryParse(amountCtrl.text.trim()) ?? 0.0;
                            if (payAmt <= 0) {
                              ScaffoldMessenger.of(context).showSnackBar(
                                const SnackBar(content: Text('Please enter a valid amount')),
                              );
                              return;
                            }
                            try {
                              await ApiService.instance.post(
                                '${ApiConstants.bills}/${b.id}/pay',
                                data: {
                                  'amount': payAmt,
                                  'payment_method': selectedMethod,
                                  'notes': notesCtrl.text.trim(),
                                },
                              );
                              if (ctx.mounted) Navigator.pop(ctx);
                              _invalidateAll();
                              _load();
                              ChatIntentBroadcaster.instance.emit('bill');
                              ChatIntentBroadcaster.instance.emit('expense');
                            } catch (e) {
                              if (ctx.mounted) {
                                ScaffoldMessenger.of(ctx).showSnackBar(
                                  SnackBar(content: Text('Payment failed: $e')),
                                );
                              }
                            }
                          },
                          style: ElevatedButton.styleFrom(
                            backgroundColor: const Color(0xFFFF6B6B),
                            foregroundColor: Colors.white,
                            padding: const EdgeInsets.symmetric(vertical: 12),
                            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                          ),
                          child: const Text('Confirm Pay'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final pending = _bills.where((b) => !b.isPaid).toList();
    final paid = _bills.where((b) => b.isPaid).toList();
    
    final totalPending = pending.fold<double>(0, (sum, b) => sum + b.remainingBalance);

    return Scaffold(
      body: ModuleScaffold(
        title: 'Bills & Payments',
        icon: Icons.receipt_long_rounded,
        accentColor: const Color(0xFFFF6B6B),
        children: [
          GlassCard(
            padding: const EdgeInsets.all(16),
            child: Row(children: [
              Expanded(child: Column(children: [
                Text('\u20b9${totalPending.toStringAsFixed(0)}',
                  style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700, color: AppColors.error)),
                Text('Total Pending', style: Theme.of(context).textTheme.bodySmall),
              ])),
              Container(width: 1, height: 40, color: Colors.white12),
              Expanded(child: Column(children: [
                Text('${pending.length}', style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700, color: AppColors.warning)),
                Text('Bills Due', style: Theme.of(context).textTheme.bodySmall),
              ])),
            ]),
          ),
          const SizedBox(height: 16),
          
          if (_isLoading)
            const Center(child: Padding(padding: EdgeInsets.all(20), child: CircularProgressIndicator())),
            
          if (!_isLoading) ...[
            Text('Pending', style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
            const SizedBox(height: 8),
            if (pending.isEmpty)
              const GlassCard(padding: EdgeInsets.all(20), child: Center(child: Text('All bills paid!', style: TextStyle(color: AppColors.success)))),
            ...pending.map((b) => _buildBillCard(b)),
            
            if (paid.isNotEmpty) ...[
              const SizedBox(height: 24),
              Text('Recently Paid', style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
              const SizedBox(height: 8),
              ...paid.take(5).map((b) => _buildBillCard(b)),
            ]
          ]
        ],
      ),
      floatingActionButton: FloatingActionButton(
        onPressed: () => _showEditSheet(),
        backgroundColor: const Color(0xFFFF6B6B),
        child: const Icon(Icons.add, color: Colors.white),
      ),
    );
  }

  Widget _buildBillCard(Bill b) {
    final isPartial = b.status == 'partially_paid' || (b.amountPaid > 0 && !b.isPaid);

    return Dismissible(
      key: Key(b.id),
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
          await ApiService.instance.delete('${ApiConstants.bills}/${b.id}');
          _invalidateAll();
          _load();
          ChatIntentBroadcaster.instance.emit('bill');
          ChatIntentBroadcaster.instance.emit('expense');
        } catch (err) {
          if (mounted) {
            ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Failed to delete: $err')));
          }
        }
      },
      child: GestureDetector(
        onTap: () => _showEditSheet(bill: b),
        child: GlassCard(
          margin: const EdgeInsets.only(bottom: 8),
          padding: const EdgeInsets.all(14),
          child: Row(children: [
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(
                children: [
                  Text(b.name, style: Theme.of(context).textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w600,
                    decoration: b.isPaid ? TextDecoration.lineThrough : null,
                    color: b.isPaid ? AppColors.darkTextSecondary : null,
                  )),
                  if (b.isRecurring)
                    const Padding(
                      padding: EdgeInsets.only(left: 6.0),
                      child: Icon(Icons.repeat, size: 14, color: AppColors.info),
                    ),
                  if (b.isEstimated)
                    const Padding(
                      padding: EdgeInsets.only(left: 6.0),
                      child: Text('~Est', style: TextStyle(fontSize: 10, color: Colors.white38)),
                    ),
                ],
              ),
              const SizedBox(height: 2),
              if (isPartial) ...[
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(
                    color: AppColors.warning.withValues(alpha: 0.2),
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: Text(
                    'Paid \u20b9${b.amountPaid.toStringAsFixed(0)} of \u20b9${b.amount.toStringAsFixed(0)}',
                    style: const TextStyle(fontSize: 10, color: AppColors.warning, fontWeight: FontWeight.bold),
                  ),
                ),
                const SizedBox(height: 2),
              ],
              Text('Due ${DateFormat('dd MMM yyyy').format(b.dueDate)}',
                style: TextStyle(
                  fontSize: 12, 
                  color: b.isPaid 
                      ? AppColors.darkTextSecondary 
                      : (b.dueDate.isBefore(DateTime.now()) ? AppColors.error : AppColors.info)
                )),
            ])),
            Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(
                  isPartial
                      ? '\u20b9${b.remainingBalance.toStringAsFixed(0)}'
                      : '\u20b9${b.amount.toStringAsFixed(0)}',
                  style: TextStyle(
                    fontWeight: FontWeight.w700, 
                    fontSize: 16,
                    color: b.isPaid ? AppColors.darkTextSecondary : (isPartial ? AppColors.warning : null),
                  ),
                ),
                if (isPartial)
                  const Text('rem.', style: TextStyle(fontSize: 10, color: Colors.white54)),
                if (!b.isPaid) ...[
                  const SizedBox(height: 6),
                  ElevatedButton(
                    onPressed: () => _showPayBillDialog(b),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFFFF6B6B).withValues(alpha: 0.2),
                      foregroundColor: const Color(0xFFFF6B6B),
                      elevation: 0,
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                      minimumSize: Size.zero,
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
                    ),
                    child: const Text('Pay', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                  ),
                ],
              ],
            ),
          ]),
        ),
      ),
    );
  }
}

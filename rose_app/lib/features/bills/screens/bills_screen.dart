import 'dart:async';
import 'package:flutter/material.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../chat/providers/chat_provider.dart';
import 'package:intl/intl.dart';

class Bill {
  final String id, name, category;
  final double amount;
  final DateTime dueDate;
  final bool isPaid;
  final bool isRecurring;
  
  const Bill({
    required this.id, 
    required this.name, 
    required this.category, 
    required this.amount, 
    required this.dueDate, 
    this.isPaid = false,
    this.isRecurring = false,
  });
  
  factory Bill.fromJson(Map<String, dynamic> j) => Bill(
    id: j['id'], 
    name: j['name'], 
    category: j['category'] ?? 'Other',
    amount: (j['amount'] as num).toDouble(), 
    dueDate: DateTime.parse(j['due_date']).toLocal(), 
    isPaid: j['is_paid'] ?? false,
    isRecurring: j['is_recurring'] ?? false,
  );
}

class BillsScreen extends StatefulWidget {
  const BillsScreen({super.key});
  @override
  State<BillsScreen> createState() => _BillsScreenState();
}

class _BillsScreenState extends State<BillsScreen> {
  List<Bill> _bills = [];
  bool _isLoading = true;
  StreamSubscription<String>? _domainChanges;

  @override
  void initState() {
    super.initState();
    _load();
    _domainChanges = ChatIntentBroadcaster.instance.stream.listen((module) {
      if (module == 'bill' && mounted) _load();
    });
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
                              _load();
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
                            _load();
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

  @override
  Widget build(BuildContext context) {
    final pending = _bills.where((b) => !b.isPaid).toList();
    final paid = _bills.where((b) => b.isPaid).toList();
    
    final totalPending = pending.fold<double>(0, (sum, b) => sum + b.amount);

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
          _load();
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
                    )
                ],
              ),
              Text('Due ${DateFormat('dd MMM yyyy').format(b.dueDate)}',
                style: TextStyle(
                  fontSize: 12, 
                  color: b.isPaid 
                      ? AppColors.darkTextSecondary 
                      : (b.dueDate.isBefore(DateTime.now()) ? AppColors.error : AppColors.info)
                )),
            ])),
            Text('\u20b9${b.amount.toStringAsFixed(0)}',
              style: TextStyle(
                fontWeight: FontWeight.w700, 
                fontSize: 16,
                color: b.isPaid ? AppColors.darkTextSecondary : null,
              )),
          ]),
        ),
      ),
    );
  }
}

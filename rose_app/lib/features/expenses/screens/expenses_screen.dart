import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:fl_chart/fl_chart.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../shared/widgets/extraction_banner.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../chat/providers/chat_provider.dart';
import 'package:intl/intl.dart';

class Expense {
  final String id, category, description;
  final double amount;
  final DateTime spentAt;
  final String? linkedBillId;
  final String? linkedPaymentId;

  const Expense({
    required this.id,
    required this.category,
    required this.description,
    required this.amount,
    required this.spentAt,
    this.linkedBillId,
    this.linkedPaymentId,
  });

  factory Expense.fromJson(Map<String, dynamic> j) => Expense(
    id: j['id'] ?? '',
    category: j['category'] ?? 'Other',
    description: j['description'] ?? '',
    amount: (j['amount'] as num).toDouble(),
    spentAt: DateTime.parse(j['spent_at'] ?? DateTime.now().toIso8601String()),
    linkedBillId: j['linked_bill_id'],
    linkedPaymentId: j['linked_payment_id'],
  );
}

class DailyBudgetInfo {
  final double amount;
  final double spent;
  final double remaining;
  final double percentageUsed;
  final bool overBudget;
  final bool isSet;

  const DailyBudgetInfo({
    required this.amount,
    required this.spent,
    required this.remaining,
    required this.percentageUsed,
    required this.overBudget,
    required this.isSet,
  });

  factory DailyBudgetInfo.fromJson(Map<String, dynamic> j) => DailyBudgetInfo(
    amount: (j['amount'] as num?)?.toDouble() ?? 0.0,
    spent: (j['spent'] as num?)?.toDouble() ?? 0.0,
    remaining: (j['remaining'] as num?)?.toDouble() ?? 0.0,
    percentageUsed: (j['percentage_used'] as num?)?.toDouble() ?? 0.0,
    overBudget: j['over_budget'] ?? false,
    isSet: j['is_set'] ?? false,
  );
}

class ExpenseSummary {
  final double todayTotal, weekTotal, monthTotal, lastWeekTotal;
  final Map<String, double> categoryBreakdown;
  final String? insight;
  final int totalExpenses;

  const ExpenseSummary({
    required this.todayTotal,
    required this.weekTotal,
    required this.monthTotal,
    required this.lastWeekTotal,
    required this.categoryBreakdown,
    this.insight,
    required this.totalExpenses,
  });

  factory ExpenseSummary.fromJson(Map<String, dynamic> j) => ExpenseSummary(
    todayTotal: (j['today_total'] as num).toDouble(),
    weekTotal: (j['week_total'] as num).toDouble(),
    monthTotal: (j['month_total'] as num).toDouble(),
    lastWeekTotal: (j['last_week_total'] as num).toDouble(),
    categoryBreakdown: (j['category_breakdown'] as Map).map((k, v) => MapEntry(k as String, (v as num).toDouble())),
    insight: j['insight'],
    totalExpenses: j['total_expenses'] ?? 0,
  );
}

class BudgetVsActual {
  final String category;
  final double budget, actual, remaining, percentageUsed;
  final bool overBudget;
  final double dailyBudget;
  final double todayActual;

  const BudgetVsActual({
    required this.category,
    required this.budget,
    required this.actual,
    required this.remaining,
    required this.percentageUsed,
    required this.overBudget,
    this.dailyBudget = 0.0,
    this.todayActual = 0.0,
  });

  factory BudgetVsActual.fromJson(Map<String, dynamic> j) => BudgetVsActual(
    category: j['category'] ?? 'All',
    budget: (j['budget'] as num).toDouble(),
    actual: (j['actual'] as num).toDouble(),
    remaining: (j['remaining'] as num).toDouble(),
    percentageUsed: (j['percentage_used'] as num).toDouble(),
    overBudget: j['over_budget'] ?? false,
    dailyBudget: (j['daily_budget'] as num?)?.toDouble() ?? 0.0,
    todayActual: (j['today_actual'] as num?)?.toDouble() ?? 0.0,
  );
}

class ExpenseAnalytics {
  final Map<String, double> dailyTotals;
  final Map<String, double> monthlyTotals;
  final Map<String, double> categoryBreakdown;
  final List<BudgetVsActual> budgetVsActual;
  final DailyBudgetInfo? dailyBudget;
  final String month;

  const ExpenseAnalytics({
    required this.dailyTotals,
    required this.monthlyTotals,
    required this.categoryBreakdown,
    required this.budgetVsActual,
    this.dailyBudget,
    required this.month,
  });

  factory ExpenseAnalytics.fromJson(Map<String, dynamic> j) => ExpenseAnalytics(
    dailyTotals: (j['daily_totals'] as Map).map((k, v) => MapEntry(k as String, (v as num).toDouble())),
    monthlyTotals: (j['monthly_totals'] as Map).map((k, v) => MapEntry(k as String, (v as num).toDouble())),
    categoryBreakdown: (j['category_breakdown'] as Map).map((k, v) => MapEntry(k as String, (v as num).toDouble())),
    budgetVsActual: (j['budget_vs_actual'] as List).map((e) => BudgetVsActual.fromJson(e)).toList(),
    dailyBudget: j['daily_budget'] != null ? DailyBudgetInfo.fromJson(j['daily_budget']) : null,
    month: j['month'] ?? '',
  );
}

final expensesProvider = FutureProvider<List<Expense>>((ref) async {
  try {
    final res = await ApiService.instance.get(ApiConstants.expenses);
    return (res.data as List).map((e) => Expense.fromJson(e)).toList();
  } catch (_) {
    return <Expense>[];
  }
});

final expenseSummaryProvider = FutureProvider<ExpenseSummary>((ref) async {
  final res = await ApiService.instance.get('${ApiConstants.expenses}/summary');
  return ExpenseSummary.fromJson(res.data);
});

final expenseAnalyticsProvider = FutureProvider<ExpenseAnalytics>((ref) async {
  final res = await ApiService.instance.get('${ApiConstants.expenses}/analytics');
  return ExpenseAnalytics.fromJson(res.data);
});

class ExpensesScreen extends ConsumerStatefulWidget {
  const ExpensesScreen({super.key});

  @override
  ConsumerState<ExpensesScreen> createState() => _ExpensesScreenState();
}

class _ExpensesScreenState extends ConsumerState<ExpensesScreen> {
  String _activeTab = 'summary'; // summary, analytics, budget, history
  final _tabs = [
    {'id': 'summary', 'label': 'Summary'},
    {'id': 'analytics', 'label': 'Analytics'},
    {'id': 'budget', 'label': 'Budget'},
    {'id': 'history', 'label': 'History'},
  ];

  static const Map<String, Color> _categoryColors = {
    'Food': Color(0xFFFF6B9D),
    'Transport': Color(0xFF5B8DEF),
    'Shopping': Color(0xFF9B7FE8),
    'Health': Color(0xFF4ECDC4),
    'Entertainment': Color(0xFFFFD93D),
    'Bills': Color(0xFFFF6B6B),
    'Education': Color(0xFF1DD1A1),
    'Other': Color(0xFF94A3B8),
  };

  StreamSubscription<String>? _domainChanges;

  @override
  void initState() {
    super.initState();
    _domainChanges = ChatIntentBroadcaster.instance.stream.listen((module) {
      final m = module.toLowerCase();
      if ((m.contains('expense') || m.contains('bill')) && mounted) {
        _invalidateAll();
      }
    });
  }

  @override
  void dispose() {
    _domainChanges?.cancel();
    super.dispose();
  }

  void _invalidateAll() {
    ref.invalidate(expensesProvider);
    ref.invalidate(expenseSummaryProvider);
    ref.invalidate(expenseAnalyticsProvider);
  }

  Future<void> _deleteExpense(String id) async {
    try {
      await ApiService.instance.delete('${ApiConstants.expenses}/$id');
      _invalidateAll();
      ChatIntentBroadcaster.instance.emit('expense');
      ChatIntentBroadcaster.instance.emit('bill');
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to delete expense: $e')),
        );
      }
    }
  }

  void _showAddExpenseDialog({Expense? expense}) {
    final amountController = TextEditingController(text: expense?.amount.toString() ?? '');
    final descController = TextEditingController(text: expense?.description ?? '');
    String selectedCategory = expense?.category ?? 'Food';
    if (!_categoryColors.containsKey(selectedCategory)) {
        selectedCategory = 'Other';
    }

    showDialog(
      context: context,
      builder: (ctx) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            return Dialog(
              backgroundColor: Colors.transparent,
              child: GlassCard(
                padding: const EdgeInsets.all(20),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                      Text(
                        expense == null ? 'Add Expense' : 'Edit Expense',
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.bold,
                            color: Colors.white,
                          ),
                      textAlign: TextAlign.center,
                    ),
                    const SizedBox(height: 16),
                    TextField(
                      controller: amountController,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'Amount (\u20b9)',
                        labelStyle: TextStyle(color: Colors.white70),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white30),
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                    DropdownButtonFormField<String>(
                      initialValue: selectedCategory,
                      dropdownColor: Colors.grey[900],
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'Category',
                        labelStyle: TextStyle(color: Colors.white70),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white30),
                        ),
                      ),
                      items: _categoryColors.keys.map((cat) {
                        return DropdownMenuItem(
                          value: cat,
                          child: Text(cat),
                        );
                      }).toList(),
                      onChanged: (val) {
                        if (val != null) {
                          setDialogState(() => selectedCategory = val);
                        }
                      },
                    ),
                    const SizedBox(height: 16),
                    TextField(
                      controller: descController,
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'Description',
                        labelStyle: TextStyle(color: Colors.white70),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white30),
                        ),
                      ),
                    ),
                    const SizedBox(height: 24),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.end,
                      children: [
                        TextButton(
                          onPressed: () => Navigator.pop(context),
                          child: const Text('Cancel', style: TextStyle(color: Colors.white70)),
                        ),
                        const SizedBox(width: 8),
                        ElevatedButton(
                          onPressed: () async {
                            final amt = double.tryParse(amountController.text.trim());
                            if (amt == null || amt <= 0) return;
                            try {
                              if (expense == null) {
                                await ApiService.instance.post(
                                  ApiConstants.expenses,
                                  data: {
                                    'amount': amt,
                                    'category': selectedCategory,
                                    'description': descController.text.trim(),
                                    'spent_at': DateTime.now().toIso8601String(),
                                  },
                                );
                              } else {
                                await ApiService.instance.patch(
                                  '${ApiConstants.expenses}/${expense.id}',
                                  data: {
                                    'amount': amt,
                                    'category': selectedCategory,
                                    'description': descController.text.trim(),
                                  },
                                );
                              }
                              _invalidateAll();
                              ChatIntentBroadcaster.instance.emit('expense');
                              ChatIntentBroadcaster.instance.emit('bill');
                              if (context.mounted) Navigator.pop(context);
                            } catch (e) {
                              if (!context.mounted) return;
                              ScaffoldMessenger.of(context).showSnackBar(
                                SnackBar(content: Text('Failed to add expense: $e')),
                              );
                            }
                          },
                          child: Text(expense == null ? 'Add' : 'Update'),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            );
          },
        );
      },
    );
  }

  void _showSetBudgetDialog() {
    final amountController = TextEditingController();
    String selectedCategory = 'All';

    showDialog(
      context: context,
      builder: (ctx) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            return Dialog(
              backgroundColor: Colors.transparent,
              child: GlassCard(
                padding: const EdgeInsets.all(20),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      'Set Monthly Budget',
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.bold,
                            color: Colors.white,
                          ),
                      textAlign: TextAlign.center,
                    ),
                    const SizedBox(height: 16),
                    DropdownButtonFormField<String>(
                      initialValue: selectedCategory,
                      dropdownColor: Colors.grey[900],
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'Category',
                        labelStyle: TextStyle(color: Colors.white70),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white30),
                        ),
                      ),
                      items: ['All', ..._categoryColors.keys].map((cat) {
                        return DropdownMenuItem(
                          value: cat,
                          child: Text(cat),
                        );
                      }).toList(),
                      onChanged: (val) {
                        if (val != null) {
                          setDialogState(() => selectedCategory = val);
                        }
                      },
                    ),
                    const SizedBox(height: 16),
                    TextField(
                      controller: amountController,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      style: const TextStyle(color: Colors.white),
                      decoration: const InputDecoration(
                        labelText: 'Budget Amount (\u20b9)',
                        labelStyle: TextStyle(color: Colors.white70),
                        enabledBorder: UnderlineInputBorder(
                          borderSide: BorderSide(color: Colors.white30),
                        ),
                      ),
                    ),
                    const SizedBox(height: 24),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.end,
                      children: [
                        TextButton(
                          onPressed: () => Navigator.pop(context),
                          child: const Text('Cancel', style: TextStyle(color: Colors.white70)),
                        ),
                        const SizedBox(width: 8),
                        ElevatedButton(
                          onPressed: () async {
                            final amt = double.tryParse(amountController.text.trim());
                            if (amt == null || amt <= 0) return;
                            try {
                              final monthStr = DateFormat('yyyy-MM').format(DateTime.now());
                              await ApiService.instance.post(
                                '${ApiConstants.expenses}/budgets',
                                data: {
                                  'month': monthStr,
                                  'category': selectedCategory,
                                  'amount': amt,
                                },
                              );
                              _invalidateAll();
                              if (context.mounted) Navigator.pop(context);
                            } catch (e) {
                              if (!context.mounted) return;
                              ScaffoldMessenger.of(context).showSnackBar(
                                SnackBar(content: Text('Failed to set budget: $e')),
                              );
                            }
                          },
                          child: const Text('Set'),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            );
          },
        );
      },
    );
  }

  Widget _buildSummaryTab(ExpenseSummary summary) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        // AI Insight Card
        if (summary.insight != null) ...[
          GlassCard(
            padding: const EdgeInsets.all(16),
            child: Row(
              children: [
                const Icon(Icons.lightbulb_outline_rounded, color: Color(0xFF4ECDC4), size: 24),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    summary.insight!,
                    style: const TextStyle(color: Colors.white, fontSize: 13, fontWeight: FontWeight.w500),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 16),
        ],

        // Spending stats cards
        Row(
          children: [
            Expanded(
              child: GlassCard(
                padding: const EdgeInsets.symmetric(vertical: 16),
                child: Column(
                  children: [
                    Text('TODAY', style: Theme.of(context).textTheme.bodySmall),
                    const SizedBox(height: 6),
                    Text(
                      '\u20b9${summary.todayTotal.toStringAsFixed(0)}',
                      style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 18, color: Color(0xFF4ECDC4)),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: GlassCard(
                padding: const EdgeInsets.symmetric(vertical: 16),
                child: Column(
                  children: [
                    Text('THIS WEEK', style: Theme.of(context).textTheme.bodySmall),
                    const SizedBox(height: 6),
                    Text(
                      '\u20b9${summary.weekTotal.toStringAsFixed(0)}',
                      style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 18, color: Color(0xFF5B8DEF)),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: GlassCard(
                padding: const EdgeInsets.symmetric(vertical: 16),
                child: Column(
                  children: [
                    Text('THIS MONTH', style: Theme.of(context).textTheme.bodySmall),
                    const SizedBox(height: 6),
                    Text(
                      '\u20b9${summary.monthTotal.toStringAsFixed(0)}',
                      style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 18, color: Color(0xFFFF6B9D)),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),

        // Category breakdown list
        Text(
          'Category breakdown (this month)',
          style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
        ),
        const SizedBox(height: 10),
        if (summary.categoryBreakdown.isEmpty)
          const GlassCard(
            padding: EdgeInsets.all(20),
            child: Center(child: Text('No monthly expenses recorded yet.', style: TextStyle(color: Colors.white54))),
          )
        else
          Column(
            children: summary.categoryBreakdown.entries.map((e) {
              final color = _categoryColors[e.key] ?? Colors.grey;
              final pct = summary.monthTotal > 0 ? (e.value / summary.monthTotal) : 0.0;
              return GlassCard(
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.all(14),
                child: Column(
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Row(
                          children: [
                            Container(width: 10, height: 10, decoration: BoxDecoration(shape: BoxShape.circle, color: color)),
                            const SizedBox(width: 8),
                            Text(e.key, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14)),
                          ],
                        ),
                        Text(
                          '\u20b9${e.value.toStringAsFixed(0)} (${(pct * 100).toStringAsFixed(0)}%)',
                          style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(4),
                      child: LinearProgressIndicator(
                        value: pct,
                        color: color,
                        backgroundColor: Colors.white10,
                        minHeight: 6,
                      ),
                    ),
                  ],
                ),
              );
            }).toList(),
          ),
      ],
    );
  }

  Widget _buildAnalyticsTab(ExpenseAnalytics analytics) {
    if (analytics.dailyTotals.isEmpty && analytics.monthlyTotals.isEmpty) {
      return const GlassCard(
        padding: EdgeInsets.all(40),
        child: Center(child: Text('No spending data available for chart analysis.')),
      );
    }

    final dailyMax = analytics.dailyTotals.values.fold<double>(0.0, (max, v) => v > max ? v : max);
    final monthlyMax = analytics.monthlyTotals.values.fold<double>(0.0, (max, v) => v > max ? v : max);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        // 1. Daily spending chart
        GlassCard(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Daily Spending (Last 7 Days)',
                style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 20),
              SizedBox(
                height: 160,
                child: BarChart(
                  BarChartData(
                    alignment: BarChartAlignment.spaceAround,
                    maxY: dailyMax > 0 ? dailyMax * 1.2 : 100,
                    barGroups: analytics.dailyTotals.entries.toList().asMap().entries.map((entry) {
                      return BarChartGroupData(
                        x: entry.key,
                        barRods: [
                          BarChartRodData(
                            toY: entry.value.value,
                            gradient: const LinearGradient(colors: [Color(0xFF5B8DEF), Color(0xFF4ECDC4)]),
                            width: 12,
                            borderRadius: BorderRadius.circular(4),
                          )
                        ],
                      );
                    }).toList(),
                    gridData: const FlGridData(show: false),
                    borderData: FlBorderData(show: false),
                    titlesData: FlTitlesData(
                      leftTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                      rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                      topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                      bottomTitles: AxisTitles(
                        sideTitles: SideTitles(
                          showTitles: true,
                          getTitlesWidget: (value, meta) {
                            final idx = value.toInt();
                            if (idx < 0 || idx >= analytics.dailyTotals.length) return const SizedBox.shrink();
                            final dateStr = analytics.dailyTotals.keys.elementAt(idx);
                            final date = DateTime.parse(dateStr);
                            return Padding(
                              padding: const EdgeInsets.only(top: 6),
                              child: Text(DateFormat('E').format(date), style: const TextStyle(fontSize: 9, color: Colors.white70)),
                            );
                          },
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 16),

        // 2. Monthly Trend Chart
        GlassCard(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Monthly Trend (Last 6 Months)',
                style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 20),
              SizedBox(
                height: 160,
                child: LineChart(
                  LineChartData(
                    maxY: monthlyMax > 0 ? monthlyMax * 1.2 : 100,
                    gridData: const FlGridData(show: false),
                    borderData: FlBorderData(show: false),
                    titlesData: FlTitlesData(
                      leftTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                      rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                      topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                      bottomTitles: AxisTitles(
                        sideTitles: SideTitles(
                          showTitles: true,
                          getTitlesWidget: (value, meta) {
                            final idx = value.toInt();
                            if (idx < 0 || idx >= analytics.monthlyTotals.length) return const SizedBox.shrink();
                            final key = analytics.monthlyTotals.keys.elementAt(idx);
                            final parts = key.split('-');
                            final month = DateTime(int.parse(parts[0]), int.parse(parts[1]));
                            return Padding(
                              padding: const EdgeInsets.only(top: 6),
                              child: Text(DateFormat('MMM').format(month), style: const TextStyle(fontSize: 9, color: Colors.white70)),
                            );
                          },
                        ),
                      ),
                    ),
                    lineBarsData: [
                      LineChartBarData(
                        spots: analytics.monthlyTotals.entries.toList().asMap().entries.map((entry) {
                          return FlSpot(entry.key.toDouble(), entry.value.value);
                        }).toList(),
                        isCurved: true,
                        gradient: const LinearGradient(colors: [Color(0xFFFF6B6B), Color(0xFFFFD93D)]),
                        barWidth: 3,
                        dotData: const FlDotData(show: true),
                      )
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildBudgetTab(ExpenseAnalytics analytics) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (analytics.dailyBudget != null && analytics.dailyBudget!.isSet) ...[
          GlassCard(
            margin: const EdgeInsets.only(bottom: 16),
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.all(8),
                          decoration: BoxDecoration(
                            color: const Color(0xFF00B894).withValues(alpha: 0.15),
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: const Icon(Icons.today_rounded, color: Color(0xFF00B894), size: 18),
                        ),
                        const SizedBox(width: 10),
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text("Today's Spending Limit", style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
                            Text('Daily Budget: \u20b9${analytics.dailyBudget!.amount.toStringAsFixed(0)}', style: const TextStyle(color: Colors.white54, fontSize: 11)),
                          ],
                        ),
                      ],
                    ),
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text('\u20b9${analytics.dailyBudget!.spent.toStringAsFixed(0)} spent',
                          style: TextStyle(
                            fontWeight: FontWeight.w600,
                            fontSize: 14,
                            color: analytics.dailyBudget!.overBudget ? AppColors.error : const Color(0xFF00B894),
                          ),
                        ),
                        Text(
                          analytics.dailyBudget!.overBudget
                              ? '\u20b9${(analytics.dailyBudget!.spent - analytics.dailyBudget!.amount).toStringAsFixed(0)} OVER LIMIT'
                              : '\u20b9${analytics.dailyBudget!.remaining.toStringAsFixed(0)} left',
                          style: TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.bold,
                            color: analytics.dailyBudget!.overBudget ? AppColors.error : Colors.white54,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                ClipRRect(
                  borderRadius: BorderRadius.circular(4),
                  child: LinearProgressIndicator(
                    value: (analytics.dailyBudget!.percentageUsed / 100.0).clamp(0.0, 1.0),
                    color: analytics.dailyBudget!.overBudget
                        ? AppColors.error
                        : (analytics.dailyBudget!.percentageUsed >= 80 ? AppColors.warning : const Color(0xFF00B894)),
                    backgroundColor: Colors.white10,
                    minHeight: 8,
                  ),
                ),
              ],
            ),
          ),
        ],
        if (analytics.budgetVsActual.isEmpty)
          const GlassCard(
            padding: EdgeInsets.all(40),
            child: Center(
              child: Text(
                'No monthly budgets set.',
                style: TextStyle(color: Colors.white54),
              ),
            ),
          )
        else
          Column(
            children: analytics.budgetVsActual.map((b) {
              final isOver = b.overBudget;
              final pct = b.percentageUsed / 100.0;
              final color = isOver ? AppColors.error : const Color(0xFF00B894);
              return GlassCard(
                margin: const EdgeInsets.only(bottom: 12),
                padding: const EdgeInsets.all(16),
                child: Column(
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              b.category == 'All' ? 'Overall Budget' : b.category,
                              style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              'Limit: \u20b9${b.budget.toStringAsFixed(0)}',
                              style: const TextStyle(color: Colors.white54, fontSize: 11),
                            ),
                          ],
                        ),
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.end,
                          children: [
                            Text(
                              '\u20b9${b.actual.toStringAsFixed(0)} spent',
                              style: TextStyle(fontWeight: FontWeight.w600, fontSize: 14, color: color),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              isOver
                                  ? '\u20b9${(b.actual - b.budget).toStringAsFixed(0)} OVER LIMIT'
                                  : '\u20b9${b.remaining.toStringAsFixed(0)} left',
                              style: TextStyle(fontSize: 11, color: isOver ? AppColors.error : Colors.white54, fontWeight: FontWeight.bold),
                            ),
                          ],
                        ),
                      ],
                    ),
                    const SizedBox(height: 12),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(4),
                      child: LinearProgressIndicator(
                        value: pct > 1.0 ? 1.0 : pct,
                        color: color,
                        backgroundColor: Colors.white10,
                        minHeight: 8,
                      ),
                    ),
                    if (b.dailyBudget > 0) ...[
                      const SizedBox(height: 10),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                        decoration: BoxDecoration(
                          color: Colors.white.withValues(alpha: 0.05),
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: Colors.white12),
                        ),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Row(
                              children: [
                                const Icon(Icons.today_rounded, size: 14, color: Color(0xFF4ECDC4)),
                                const SizedBox(width: 6),
                                Text(
                                  'Daily Budget: \u20b9${b.dailyBudget.toStringAsFixed(0)} / day',
                                  style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: Colors.white70),
                                ),
                              ],
                            ),
                            Text(
                              'Today: \u20b9${b.todayActual.toStringAsFixed(0)}',
                              style: TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.bold,
                                color: (b.dailyBudget > 0 && b.todayActual > b.dailyBudget)
                                    ? AppColors.error
                                    : const Color(0xFF00B894),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ],
                ),
              );
            }).toList(),
          ),
        const SizedBox(height: 16),
        ElevatedButton.icon(
          onPressed: _showSetBudgetDialog,
          icon: const Icon(Icons.add_rounded),
          label: const Text('Set Monthly Budget'),
          style: ElevatedButton.styleFrom(
            backgroundColor: const Color(0xFF4ECDC4).withValues(alpha: 0.15),
            foregroundColor: Colors.white,
            side: const BorderSide(color: Color(0xFF4ECDC4), width: 1),
            padding: const EdgeInsets.symmetric(vertical: 14),
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
          ),
        ),
      ],
    );
  }

  Widget _buildHistoryTab(List<Expense> expenses) {
    if (expenses.isEmpty) {
      return const GlassCard(
        padding: EdgeInsets.all(40),
        child: Center(
          child: Text('No transaction history found.'),
        ),
      );
    }

    return Column(
      children: expenses.map((e) {
        final color = _categoryColors[e.category] ?? Colors.grey;
        return Dismissible(
          key: Key(e.id),
          direction: DismissDirection.endToStart,
          background: Container(
            alignment: Alignment.centerRight,
            padding: const EdgeInsets.only(right: 20),
            margin: const EdgeInsets.only(bottom: 12),
            decoration: BoxDecoration(
              color: AppColors.error.withValues(alpha: 0.8),
              borderRadius: BorderRadius.circular(20),
            ),
            child: const Icon(Icons.delete_rounded, color: Colors.white),
          ),
          onDismissed: (_) => _deleteExpense(e.id),
          child: GestureDetector(
            onTap: () => _showAddExpenseDialog(expense: e),
            child: GlassCard(
              margin: const EdgeInsets.only(bottom: 12),
              padding: const EdgeInsets.all(14),
              child: Row(
                children: [
                  Container(
                    width: 42,
                    height: 42,
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(12),
                      color: color.withValues(alpha: 0.15),
                    ),
                    child: Icon(Icons.receipt_long_rounded, color: color, size: 20),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(e.description.isNotEmpty ? e.description : '${e.category} Purchase', style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
                        Row(
                          children: [
                            Text(e.category, style: const TextStyle(fontSize: 11, color: Colors.white54)),
                            if (e.linkedBillId != null) ...[
                              const SizedBox(width: 6),
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
                                decoration: BoxDecoration(
                                  color: const Color(0xFFFF6B6B).withValues(alpha: 0.2),
                                  borderRadius: BorderRadius.circular(4),
                                ),
                                child: const Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Icon(Icons.link_rounded, size: 10, color: Color(0xFFFF6B6B)),
                                    SizedBox(width: 2),
                                    Text('Bill Payment', style: TextStyle(fontSize: 9, color: Color(0xFFFF6B6B), fontWeight: FontWeight.bold)),
                                  ],
                                ),
                              ),
                            ],
                          ],
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 12),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Text(
                        '\u20b9${e.amount.toStringAsFixed(0)}',
                        style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15, color: Colors.white),
                      ),
                      Text(
                        DateFormat('dd MMM yyyy').format(e.spentAt),
                        style: Theme.of(context).textTheme.labelSmall,
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        );
      }).toList(),
    );
  }

  @override
  Widget build(BuildContext context) {
    final expensesAsync = ref.watch(expensesProvider);
    final summaryAsync = ref.watch(expenseSummaryProvider);
    final analyticsAsync = ref.watch(expenseAnalyticsProvider);

    return ModuleScaffold(
      title: 'Expenses',
      icon: Icons.account_balance_wallet_rounded,
      accentColor: const Color(0xFF4ECDC4),
      actions: [
        IconButton(
          onPressed: _showAddExpenseDialog,
          icon: const Icon(Icons.add_rounded, size: 28),
          tooltip: 'Add Expense',
        ),
      ],
      children: [
        const ExtractionBanner(category: 'expense'),
        // Tabs row
        SizedBox(
          height: 44,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            itemCount: _tabs.length,
            separatorBuilder: (_, __) => const SizedBox(width: 8),
            itemBuilder: (_, i) {
              final tab = _tabs[i];
              final isActive = _activeTab == tab['id'];
              return GestureDetector(
                onTap: () => setState(() => _activeTab = tab['id']!),
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 200),
                  padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 10),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(22),
                    gradient: isActive ? AppColors.primaryGradient : null,
                    color: isActive ? null : Colors.white10,
                    border: Border.all(
                      color: isActive ? Colors.transparent : Colors.white12,
                    ),
                  ),
                  child: Text(
                    tab['label']!,
                    style: TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: isActive ? Colors.white : AppColors.darkTextSecondary,
                    ),
                  ),
                ),
              );
            },
          ),
        ),
        const SizedBox(height: 20),

        // Display current active tab
        if (_activeTab == 'summary')
          summaryAsync.when(
            loading: () => const Center(child: Padding(padding: EdgeInsets.symmetric(vertical: 40), child: CircularProgressIndicator())),
            error: (e, _) => Center(child: Padding(padding: const EdgeInsets.symmetric(vertical: 40), child: Text('Error loading summary: $e'))),
            data: _buildSummaryTab,
          )
        else if (_activeTab == 'analytics')
          analyticsAsync.when(
            loading: () => const Center(child: Padding(padding: EdgeInsets.symmetric(vertical: 40), child: CircularProgressIndicator())),
            error: (e, _) => Center(child: Padding(padding: const EdgeInsets.symmetric(vertical: 40), child: Text('Error loading analytics: $e'))),
            data: _buildAnalyticsTab,
          )
        else if (_activeTab == 'budget')
          analyticsAsync.when(
            loading: () => const Center(child: Padding(padding: EdgeInsets.symmetric(vertical: 40), child: CircularProgressIndicator())),
            error: (e, _) => Center(child: Padding(padding: const EdgeInsets.symmetric(vertical: 40), child: Text('Error loading budget: $e'))),
            data: _buildBudgetTab,
          )
        else if (_activeTab == 'history')
          expensesAsync.when(
            loading: () => const Center(child: Padding(padding: EdgeInsets.symmetric(vertical: 40), child: CircularProgressIndicator())),
            error: (e, _) => Center(child: Padding(padding: const EdgeInsets.symmetric(vertical: 40), child: Text('Error loading history: $e'))),
            data: _buildHistoryTab,
          ),
      ],
    );
  }
}

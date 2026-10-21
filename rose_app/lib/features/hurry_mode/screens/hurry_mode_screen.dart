import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_tts/flutter_tts.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/network/api_service.dart';
import '../../../core/services/location_service.dart';
import '../../../core/theme/app_theme.dart';
import '../../auth/providers/auth_provider.dart';

class HurryModeScreen extends ConsumerStatefulWidget {
  const HurryModeScreen({super.key});

  @override
  ConsumerState<HurryModeScreen> createState() => _HurryModeScreenState();
}

class _HurryModeScreenState extends ConsumerState<HurryModeScreen>
    with SingleTickerProviderStateMixin {
  bool _isLoading = true;
  final _tts = FlutterTts();
  List<String> _checklist = [];
  List<Map<String, dynamic>> _items = [];
  Map<String, dynamic>? _weather;
  Map<String, dynamic>? _timeOfDay;
  Map<String, dynamic>? _budget;
  String? _spokenSummary;
  final Set<String> _checkedItemIds = {};

  int _currentItem = -1;
  bool _isSpeakingIntro = false;
  bool _isSpeaking = false;
  bool _isPaused = false;

  @override
  void initState() {
    super.initState();
    _activateHurryMode();
  }

  Future<void> _activateHurryMode({String? manualLocation, bool speak = true}) async {
    final user = ref.read(currentUserProvider);
    final voiceSpeed = user?.voiceSpeed ?? 1.1;

    double rate = voiceSpeed * 0.5;
    await _tts.setSpeechRate(rate);
    await _tts.setVolume(1.0);
    await _tts.awaitSpeakCompletion(true);

    if (user?.voiceId != null) {
      double pitch = 1.0;
      if (user!.voiceId == 'kokoro_en_us_2') {
        pitch = 1.3;
      }
      await _tts.setPitch(pitch);

      if (user.voiceId!.contains('en_gb') || user.voiceId!.contains('en_uk')) {
        await _tts.setLanguage('en-GB');
      } else if (user.voiceId!.contains('en_au')) {
        await _tts.setLanguage('en-AU');
      } else {
        await _tts.setLanguage('en-US');
      }
    } else {
      await _tts.setLanguage('en-US');
      await _tts.setPitch(1.0);
    }

    // 1. Fetch live coordinates & locality from device GPS
    UserCoordinates? coords;
    String? locationQuery = manualLocation;
    if (locationQuery == null) {
      try {
        coords = await LocationService.getCoordinates();
        final addr = coords?.address;
        final loc = coords?.locality;
        if (addr != null && addr.isNotEmpty) {
          locationQuery = addr;
        } else if (loc != null && loc.isNotEmpty) {
          locationQuery = loc;
        }
      } catch (e) {
        debugPrint('[HurryMode] Location lookup error: $e');
      }
    }

    try {
      final queryParams = <String, dynamic>{};
      if (coords != null) {
        queryParams['lat'] = coords.latitude;
        queryParams['lon'] = coords.longitude;
      }
      if (locationQuery != null && locationQuery.isNotEmpty) {
        queryParams['location'] = locationQuery;
      } else {
        final uLoc = user?.location;
        if (uLoc != null && uLoc.isNotEmpty) {
          queryParams['location'] = uLoc;
        }
      }

      final res = await ApiService.instance.get(
        '/api/modules/hurry',
        queryParams: queryParams,
      );
      final rawChecklist = List<String>.from(res.data['checklist'] ?? []);
      final rawItems = (res.data['items'] as List<dynamic>? ?? [])
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
      final weatherData = res.data['weather'] != null
          ? Map<String, dynamic>.from(res.data['weather'])
          : null;
      final todData = res.data['time_of_day'] != null
          ? Map<String, dynamic>.from(res.data['time_of_day'])
          : null;
      final budgetData = res.data['budget'] != null
          ? Map<String, dynamic>.from(res.data['budget'])
          : null;
      final spoken = res.data['spoken_summary'] as String?;

      if (!mounted) return;
      setState(() {
        _checklist = rawChecklist;
        _items = rawItems;
        _weather = weatherData;
        _timeOfDay = todData;
        _budget = budgetData;
        _spokenSummary = spoken;
        _isLoading = false;
      });

      if (speak) {
        await _readFullBriefing();
      }
    } catch (e) {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _speakAndWait(String text) async {
    if (text.isEmpty || !mounted || _isPaused) return;

    final completer = Completer<void>();

    _tts.setCompletionHandler(() {
      if (!completer.isCompleted) completer.complete();
    });

    _tts.setErrorHandler((msg) {
      if (!completer.isCompleted) completer.complete();
    });

    await _tts.speak(text);
    await completer.future;
  }

  Future<void> _readFullBriefing() async {
    if (!mounted) return;
    setState(() {
      _isSpeaking = true;
      _isPaused = false;
      _isSpeakingIntro = true;
      _currentItem = -1;
    });

    // 1. Speak the conversational spoken intro first (weather + essentials summary)
    if (_spokenSummary != null && _spokenSummary!.isNotEmpty) {
      await _speakAndWait(_spokenSummary!);
      await Future.delayed(const Duration(milliseconds: 600));
    }

    if (!mounted || _isPaused) return;
    setState(() => _isSpeakingIntro = false);

    // 2. Read each item in the checklist sequentially
    final listToRead = _items.isNotEmpty
        ? _items.map((i) => i['text'] as String).toList()
        : _checklist;

    for (int i = 0; i < listToRead.length; i++) {
      if (!mounted || _isPaused || !_isSpeaking) break;
      setState(() => _currentItem = i);
      await _speakAndWait(listToRead[i]);
      await Future.delayed(const Duration(milliseconds: 400));
    }

    if (mounted) {
      setState(() {
        _currentItem = -1;
        _isSpeaking = false;
        _isSpeakingIntro = false;
      });
    }
  }

  Future<void> _stopSpeaking() async {
    await _tts.stop();
    if (mounted) {
      setState(() {
        _isSpeaking = false;
        _isPaused = true;
        _currentItem = -1;
        _isSpeakingIntro = false;
      });
    }
  }

  void _toggleItemChecked(String id) {
    setState(() {
      if (_checkedItemIds.contains(id)) {
        _checkedItemIds.remove(id);
      } else {
        _checkedItemIds.add(id);
      }
    });
  }

  @override
  void dispose() {
    _tts.stop();
    super.dispose();
  }

  IconData _resolveIcon(String? iconName, String? kind) {
    switch (iconName) {
      case 'umbrella':
        return Icons.umbrella_rounded;
      case 'raincoat':
        return Icons.water_drop_rounded;
      case 'sunglasses':
        return Icons.wb_sunny_rounded;
      case 'jacket':
        return Icons.dry_cleaning_rounded;
      case 'water_bottle':
        return Icons.local_drink_rounded;
      case 'vpn_key':
        return Icons.vpn_key_rounded;
      case 'wallet':
        return Icons.account_balance_wallet_rounded;
      case 'assignment':
        return Icons.assignment_rounded;
      case 'assignment_late':
        return Icons.assignment_late_rounded;
      case 'medication':
        return Icons.medication_rounded;
      case 'event':
        return Icons.event_rounded;
      case 'receipt':
        return Icons.receipt_long_rounded;
      case 'shopping_cart':
        return Icons.shopping_cart_rounded;
      case 'inventory':
        return Icons.inventory_2_rounded;
      case 'wb_sunny':
        return Icons.wb_sunny_rounded;
      default:
        switch (kind) {
          case 'weather':
            return Icons.cloud_queue_rounded;
          case 'forgetfulness':
          case 'habit':
            return Icons.priority_high_rounded;
          case 'task':
            return Icons.task_alt_rounded;
          case 'medication':
            return Icons.medication_rounded;
          case 'calendar':
            return Icons.calendar_today_rounded;
          case 'bill':
            return Icons.receipt_rounded;
          case 'shopping':
          case 'inventory':
            return Icons.shopping_bag_rounded;
          default:
            return Icons.check_circle_outline_rounded;
        }
    }
  }

  Color _resolveCategoryColor(String? category, String? kind) {
    if (kind == 'weather') return const Color(0xFF4D96FF);
    if (kind == 'forgetfulness' || kind == 'habit') return const Color(0xFFFFB347);
    if (kind == 'task') return const Color(0xFF00C9A7);
    if (kind == 'medication') return const Color(0xFFFF6B6B);
    if (kind == 'calendar') return const Color(0xFF845EC2);
    if (kind == 'bill') return const Color(0xFFFF9671);
    if (kind == 'shopping' || kind == 'inventory') return const Color(0xFF00D2FC);
    return const Color(0xFFFFC75F);
  }

  @override
  Widget build(BuildContext context) {
    final period = _timeOfDay?['period'] as String? ?? 'morning';
    final greeting = _timeOfDay?['greeting'] as String? ?? 'Leaving Home?';
    final tip = _timeOfDay?['tip'] as String? ??
        'Here is everything you need before you step out.';

    return ModuleScaffold(
      title: 'Hurry Mode',
      icon: Icons.directions_run_rounded,
      accentColor: const Color(0xFFFF6B6B),
      children: [
        // ── 1. Dynamic Departure Header ─────────────────────────────────────
        GlassCard(
          padding: const EdgeInsets.all(20),
          borderColor: const Color(0xFFFF6B6B).withValues(alpha: 0.4),
          child: Row(
            children: [
              Container(
                width: 54,
                height: 54,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  gradient: LinearGradient(
                    colors: [
                      const Color(0xFFFF6B6B).withValues(alpha: 0.3),
                      const Color(0xFFFFB347).withValues(alpha: 0.2),
                    ],
                  ),
                ),
                child: Icon(
                  period == 'morning'
                      ? Icons.wb_twilight_rounded
                      : (period == 'afternoon'
                          ? Icons.wb_sunny_rounded
                          : (period == 'evening'
                              ? Icons.nights_stay_rounded
                              : Icons.dark_mode_rounded)),
                  color: const Color(0xFFFF6B6B),
                  size: 28,
                ),
              ),
              const SizedBox(width: 16),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Text(
                          greeting,
                          style: Theme.of(context)
                              .textTheme
                              .titleMedium
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                        const SizedBox(width: 8),
                        Container(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 8, vertical: 2),
                          decoration: BoxDecoration(
                            color: const Color(0xFFFF6B6B)
                                .withValues(alpha: 0.15),
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: Text(
                            period.toUpperCase(),
                            style: const TextStyle(
                              fontSize: 10,
                              fontWeight: FontWeight.w700,
                              color: Color(0xFFFF6B6B),
                              letterSpacing: 0.5,
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      tip,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                            color: Colors.white70,
                          ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ).animate().fadeIn(duration: 300.ms).slideY(begin: -0.05),

        const SizedBox(height: 16),

        if (_isLoading)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 40),
            child: Center(child: CircularProgressIndicator()),
          )
        else ...[
          // ── 2. Weather & Temperature Hero Card ─────────────────────────────
          if (_weather != null) ...[
            _buildWeatherHeroCard(context),
            const SizedBox(height: 16),
          ],

          // ── 2b. Monthly Budget Card ─────────────────────────────────────────
          if (_budget != null) ...[
            _buildMonthlyBudgetCard(context),
            const SizedBox(height: 16),
          ],

          // ── 3. Voice Briefing Status & Controls ───────────────────────────
          _buildVoiceBriefingBar(context),
          const SizedBox(height: 20),

          // ── 4. Smart Personalized Checklist ───────────────────────────────
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Your Quick Checklist',
                style: Theme.of(context).textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w700,
                      letterSpacing: 0.2,
                    ),
              ),
              if (_items.isNotEmpty)
                Text(
                  '${_checkedItemIds.length}/${_items.length} Checked',
                  style: const TextStyle(
                    fontSize: 12,
                    color: Colors.white54,
                    fontWeight: FontWeight.w500,
                  ),
                ),
            ],
          ),
          const SizedBox(height: 12),

          // Items list with categories, checkboxes, and speech highlighting
          if (_items.isNotEmpty)
            ..._items.asMap().entries.map((e) {
              final i = e.key;
              final item = e.value;
              final itemId = item['id'] as String? ?? '$i';
              final isCurrent = _currentItem == i;
              final isChecked = _checkedItemIds.contains(itemId);
              final kind = item['kind'] as String?;
              final category = item['category'] as String? ?? 'Essentials';
              final iconName = item['icon'] as String?;
              final text = item['text'] as String? ?? '';
              final categoryColor = _resolveCategoryColor(category, kind);

              return AnimatedContainer(
                duration: const Duration(milliseconds: 300),
                margin: const EdgeInsets.only(bottom: 10),
                child: GlassCard(
                  borderColor: isCurrent
                      ? const Color(0xFFFF6B6B).withValues(alpha: 0.8)
                      : (isChecked
                          ? Colors.white10
                          : categoryColor.withValues(alpha: 0.3)),
                  padding: const EdgeInsets.symmetric(
                      horizontal: 14, vertical: 12),
                  onTap: () => _toggleItemChecked(itemId),
                  child: Row(
                    children: [
                      // Interactive checkbox / item icon
                      GestureDetector(
                        onTap: () => _toggleItemChecked(itemId),
                        child: AnimatedContainer(
                          duration: const Duration(milliseconds: 200),
                          width: 36,
                          height: 36,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: isChecked
                                ? const Color(0xFF00C9A7).withValues(alpha: 0.25)
                                : (isCurrent
                                    ? const Color(0xFFFF6B6B)
                                        .withValues(alpha: 0.2)
                                    : categoryColor.withValues(alpha: 0.15)),
                            border: Border.all(
                              color: isChecked
                                  ? const Color(0xFF00C9A7)
                                  : (isCurrent
                                      ? const Color(0xFFFF6B6B)
                                      : categoryColor.withValues(alpha: 0.4)),
                              width: 1.5,
                            ),
                          ),
                          child: Center(
                            child: isChecked
                                ? const Icon(Icons.check_rounded,
                                    size: 20, color: Color(0xFF00C9A7))
                                : (isCurrent
                                    ? const Icon(Icons.volume_up_rounded,
                                        size: 18, color: Color(0xFFFF6B6B))
                                    : Icon(
                                        _resolveIcon(iconName, kind),
                                        size: 18,
                                        color: categoryColor,
                                      )),
                          ),
                        ),
                      ),
                      const SizedBox(width: 14),

                      // Text and category tag
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 6, vertical: 2),
                                  decoration: BoxDecoration(
                                    color: categoryColor.withValues(alpha: 0.15),
                                    borderRadius: BorderRadius.circular(6),
                                  ),
                                  child: Text(
                                    category.toUpperCase(),
                                    style: TextStyle(
                                      fontSize: 9,
                                      fontWeight: FontWeight.w700,
                                      color: categoryColor,
                                      letterSpacing: 0.5,
                                    ),
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 4),
                            Text(
                              text,
                              style: TextStyle(
                                fontSize: 14,
                                fontWeight: isCurrent
                                    ? FontWeight.w700
                                    : FontWeight.w500,
                                decoration: isChecked
                                    ? TextDecoration.lineThrough
                                    : null,
                                color: isChecked
                                    ? Colors.white38
                                    : (isCurrent
                                        ? const Color(0xFFFF6B6B)
                                        : Colors.white),
                              ),
                            ),
                          ],
                        ),
                      ),

                      if (isCurrent)
                        const Padding(
                          padding: EdgeInsets.only(left: 8),
                          child: Icon(Icons.graphic_eq_rounded,
                              size: 18, color: Color(0xFFFF6B6B)),
                        ),
                    ],
                  ),
                ),
              )
                  .animate(delay: (i * 60).ms)
                  .fadeIn(duration: 250.ms)
                  .slideX(begin: 0.05);
            })
          else
            ..._checklist.asMap().entries.map((e) {
              final i = e.key;
              final text = e.value;
              final isCurrent = _currentItem == i;
              return Container(
                margin: const EdgeInsets.only(bottom: 8),
                child: GlassCard(
                  padding: const EdgeInsets.all(12),
                  borderColor: isCurrent
                      ? const Color(0xFFFF6B6B).withValues(alpha: 0.6)
                      : null,
                  child: Row(
                    children: [
                      Icon(Icons.check_circle_outline,
                          size: 18,
                          color: isCurrent
                              ? const Color(0xFFFF6B6B)
                              : Colors.white54),
                      const SizedBox(width: 10),
                      Expanded(child: Text(text)),
                    ],
                  ),
                ),
              );
            }),

          const SizedBox(height: 20),

          // ── 5. Action Buttons ─────────────────────────────────────────────
          Row(
            children: [
              Expanded(
                child: GlassButton(
                  label: _isSpeaking ? 'Restart Briefing' : 'Read Aloud',
                  icon: Icons.replay_rounded,
                  isOutlined: true,
                  onPressed: _readFullBriefing,
                ),
              ),
              if (_isSpeaking) ...[
                const SizedBox(width: 12),
                SizedBox(
                  width: 52,
                  child: GlassButton(
                    label: '',
                    icon: Icons.stop_rounded,
                    isOutlined: true,
                    color: const Color(0xFFFF6B6B),
                    onPressed: _stopSpeaking,
                  ),
                ),
              ],
            ],
          ),

        ],
      ],
    );
  }

  // ── Helper: Dedicated Monthly Budget Card ─────────────────────────────────
  Widget _buildMonthlyBudgetCard(BuildContext context) {
    if (_budget == null) return const SizedBox.shrink();
    final monthStr = _budget!['month'] as String? ?? 'Monthly Budget';
    final totalBudget = (_budget!['total_budget'] as num?)?.toDouble() ?? 0.0;
    final totalSpent = (_budget!['total_spent'] as num?)?.toDouble() ?? 0.0;
    final remaining = (_budget!['remaining'] as num?)?.toDouble() ?? 0.0;
    final isOver = _budget!['is_over'] == true;
    final pctUsed = ((_budget!['percentage_used'] as num?)?.toDouble() ?? 0.0) / 100.0;

    final barColor = isOver
        ? AppColors.error
        : (pctUsed > 0.8 ? const Color(0xFFFFB347) : const Color(0xFF00C9A7));

    return GlassCard(
      padding: const EdgeInsets.all(16),
      borderColor: barColor.withValues(alpha: 0.4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  Container(
                    width: 36,
                    height: 36,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: barColor.withValues(alpha: 0.15),
                      border: Border.all(color: barColor.withValues(alpha: 0.4), width: 1.5),
                    ),
                    child: Icon(
                      Icons.account_balance_wallet_rounded,
                      size: 18,
                      color: barColor,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Monthly Budget',
                        style: Theme.of(context).textTheme.titleSmall?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                      ),
                      Text(
                        monthStr,
                        style: const TextStyle(fontSize: 11, color: Colors.white54),
                      ),
                    ],
                  ),
                ],
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: barColor.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(
                  isOver ? 'OVER BUDGET' : '${(pctUsed * 100).toStringAsFixed(0)}% USED',
                  style: TextStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.bold,
                    color: barColor,
                    letterSpacing: 0.5,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('Budget', style: TextStyle(fontSize: 11, color: Colors.white54)),
                  const SizedBox(height: 2),
                  Text(
                    '₹${totalBudget.toStringAsFixed(0)}',
                    style: const TextStyle(fontSize: 14, fontWeight: FontWeight.bold, color: Colors.white),
                  ),
                ],
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  const Text('Spent', style: TextStyle(fontSize: 11, color: Colors.white54)),
                  const SizedBox(height: 2),
                  Text(
                    '₹${totalSpent.toStringAsFixed(0)}',
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.bold, color: barColor),
                  ),
                ],
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(isOver ? 'Over' : 'Remaining', style: const TextStyle(fontSize: 11, color: Colors.white54)),
                  const SizedBox(height: 2),
                  Text(
                    '₹${remaining.abs().toStringAsFixed(0)}',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.bold,
                      color: isOver ? AppColors.error : const Color(0xFF00C9A7),
                    ),
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 10),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(
              value: pctUsed.clamp(0.0, 1.0),
              color: barColor,
              backgroundColor: Colors.white10,
              minHeight: 6,
            ),
          ),
        ],
      ),
    ).animate().fadeIn(duration: 250.ms).slideY(begin: 0.05);
  }

  // ── Helper: Weather Hero Card with Recommendations ────────────────────────
  Widget _buildWeatherHeroCard(BuildContext context) {
    final temp = _weather!['temperature_c'] ?? 26;
    final feels = _weather!['feels_like_c'] ?? temp;
    final condition = _weather!['condition'] as String? ?? 'Clear';
    final location = _weather!['location'] as String? ?? 'Local Area';
    final humidity = _weather!['humidity'];
    final rainChance = _weather!['rain_chance'];
    final isRain = _weather!['is_rain'] == true;
    final isSunny = _weather!['is_sunny'] == true;
    final recs = (_weather!['recommendations'] as List<dynamic>? ?? [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();

    final themeBorderColor = isRain
        ? const Color(0xFF4D96FF)
        : (isSunny ? const Color(0xFFFFB347) : const Color(0xFFFF6B6B));

    return GlassCard(
      padding: const EdgeInsets.all(18),
      borderColor: themeBorderColor.withValues(alpha: 0.45),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Top row: Location with interactive refresh/edit and Condition badge
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              InkWell(
                onTap: () => _showLocationDialog(context, location),
                borderRadius: BorderRadius.circular(8),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                  child: Row(
                    children: [
                      const Icon(Icons.location_on_rounded,
                          size: 15, color: Colors.white70),
                      const SizedBox(width: 4),
                      Text(
                        location.split(',')[0],
                        style: const TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                          color: Colors.white70,
                        ),
                      ),
                      const SizedBox(width: 4),
                      const Icon(Icons.edit_location_alt_rounded,
                          size: 13, color: Colors.white38),
                    ],
                  ),
                ),
              ),
              Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: themeBorderColor.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(10),
                  border:
                      Border.all(color: themeBorderColor.withValues(alpha: 0.3)),
                ),
                child: Text(
                  condition,
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: themeBorderColor,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),

          // Main Row: Big Temperature and Weather Icon
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Text(
                '$temp°C',
                style: const TextStyle(
                  fontSize: 38,
                  fontWeight: FontWeight.w800,
                  color: Colors.white,
                  letterSpacing: -1,
                ),
              ),
              const SizedBox(width: 12),
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Feels like $feels°C',
                    style: const TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w500,
                      color: Colors.white60,
                    ),
                  ),
                  Row(
                    children: [
                      if (rainChance != null && rainChance > 0) ...[
                        Text(
                          'Rain $rainChance%',
                          style: TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            color: isRain
                                ? const Color(0xFF4D96FF)
                                : Colors.white54,
                          ),
                        ),
                        const SizedBox(width: 8),
                      ],
                      if (humidity != null)
                        Text(
                          'Humidity $humidity%',
                          style: const TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w500,
                            color: Colors.white54,
                          ),
                        ),
                    ],
                  ),
                ],
              ),
              const Spacer(),
              Container(
                width: 50,
                height: 50,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: themeBorderColor.withValues(alpha: 0.15),
                ),
                child: Icon(
                  isRain
                      ? Icons.water_drop_rounded
                      : (isSunny
                          ? Icons.wb_sunny_rounded
                          : Icons.cloud_rounded),
                  color: themeBorderColor,
                  size: 28,
                ),
              ),
            ],
          ),

          // Bottom Section: Recommended Gear Pills
          if (recs.isNotEmpty) ...[
            const SizedBox(height: 14),
            const Divider(color: Colors.white10, height: 1),
            const SizedBox(height: 12),
            Row(
              children: [
                const Text(
                  'Recommended Gear: ',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: Colors.white54,
                  ),
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    children: recs.map((r) {
                      final itemName = r['item'] as String? ?? 'Gear';
                      final icon = _resolveIcon(r['icon'] as String?, 'weather');
                      return Container(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 8, vertical: 4),
                        decoration: BoxDecoration(
                          color: themeBorderColor.withValues(alpha: 0.18),
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(
                            color: themeBorderColor.withValues(alpha: 0.5),
                            width: 1,
                          ),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(icon, size: 13, color: themeBorderColor),
                            const SizedBox(width: 5),
                            Text(
                              itemName,
                              style: TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.w700,
                                color: themeBorderColor,
                              ),
                            ),
                          ],
                        ),
                      );
                    }).toList(),
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    ).animate().fadeIn(duration: 350.ms).slideY(begin: 0.05);
  }

  Future<void> _showLocationDialog(BuildContext context, String currentLoc) async {
    final textCtrl = TextEditingController(text: currentLoc == 'Local Area' ? '' : currentLoc);
    await showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF16192E),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: const BorderSide(color: Colors.white12),
        ),
        title: const Row(
          children: [
            Icon(Icons.my_location_rounded, color: AppColors.roseCyan, size: 20),
            SizedBox(width: 8),
            Text(
              'Weather Location',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold, color: Colors.white),
            ),
          ],
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'Weather and departure gear adapt to your current GPS position or any custom city.',
              style: TextStyle(fontSize: 12.5, color: Colors.white70),
            ),
            const SizedBox(height: 14),
            TextField(
              controller: textCtrl,
              style: const TextStyle(color: Colors.white, fontSize: 14),
              decoration: InputDecoration(
                hintText: 'e.g. Kochi, Mumbai, Bengaluru...',
                hintStyle: const TextStyle(color: Colors.white38),
                filled: true,
                fillColor: Colors.white.withValues(alpha: 0.08),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(10),
                  borderSide: const BorderSide(color: Colors.white24),
                ),
                contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              ),
            ),
            const SizedBox(height: 12),
            OutlinedButton.icon(
              onPressed: () {
                Navigator.of(ctx).pop();
                setState(() => _isLoading = true);
                _activateHurryMode(manualLocation: null, speak: false);
              },
              icon: const Icon(Icons.gps_fixed_rounded, size: 16, color: AppColors.roseCyan),
              label: const Text('Use Real GPS Location', style: TextStyle(color: AppColors.roseCyan, fontSize: 13)),
              style: OutlinedButton.styleFrom(
                side: const BorderSide(color: AppColors.roseCyan),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('Cancel', style: TextStyle(color: Colors.white54)),
          ),
          ElevatedButton(
            onPressed: () {
              final newLoc = textCtrl.text.trim();
              Navigator.of(ctx).pop();
              if (newLoc.isNotEmpty) {
                setState(() => _isLoading = true);
                _activateHurryMode(manualLocation: newLoc, speak: false);
              }
            },
            style: ElevatedButton.styleFrom(
              backgroundColor: AppColors.rosePurple,
              foregroundColor: Colors.white,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
            ),
            child: const Text('Update'),
          ),
        ],
      ),
    );
  }

  // ── Helper: Voice Briefing Status Card ────────────────────────────────────
  Widget _buildVoiceBriefingBar(BuildContext context) {
    if (!_isSpeaking && !_isSpeakingIntro) {
      return const SizedBox.shrink();
    }

    return GlassCard(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      borderColor: const Color(0xFFFF6B6B).withValues(alpha: 0.5),
      child: Row(
        children: [
          Container(
            width: 28,
            height: 28,
            decoration: const BoxDecoration(
              shape: BoxShape.circle,
              color: Color(0xFFFF6B6B),
            ),
            child: const Icon(Icons.graphic_eq_rounded,
                size: 16, color: Colors.white),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              _isSpeakingIntro
                  ? 'Speaking departure briefing...'
                  : 'Reading item ${_currentItem + 1} of ${_items.isNotEmpty ? _items.length : _checklist.length}...',
              style: const TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w600,
                color: Colors.white,
              ),
            ),
          ),
          IconButton(
            icon: const Icon(Icons.stop_circle_outlined,
                size: 20, color: Color(0xFFFF6B6B)),
            onPressed: _stopSpeaking,
            tooltip: 'Mute',
          ),
        ],
      ),
    ).animate().fadeIn().shimmer(duration: 1200.ms);
  }
}

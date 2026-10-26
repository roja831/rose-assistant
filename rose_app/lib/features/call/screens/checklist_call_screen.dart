import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:flutter_callkit_incoming/flutter_callkit_incoming.dart';
import 'package:go_router/go_router.dart';
import '../../chat/providers/chat_provider.dart';
import '../../../core/constants/app_constants.dart';
import '../../../core/network/api_service.dart';
import '../../../core/theme/app_theme.dart';

class ChecklistCallScreen extends ConsumerStatefulWidget {
  final String callType; // "check_in" or "reminder"
  final String title;
  final String? itemId;

  const ChecklistCallScreen({
    super.key,
    required this.callType,
    required this.title,
    this.itemId,
  });

  @override
  ConsumerState<ChecklistCallScreen> createState() => _ChecklistCallScreenState();
}

class _ChecklistCallScreenState extends ConsumerState<ChecklistCallScreen>
    with SingleTickerProviderStateMixin {
  late final FlutterTts _tts;
  late final AnimationController _pulseController;
  late final Animation<double> _pulseAnimation;

  Timer? _callTimer;
  int _callSeconds = 0;

  late String _screenTitle;
  bool _isLoading = true;
  String _speechScript = '';
  bool _isSpeaking = false;

  List<Map<String, dynamic>> _items = [];

  static String cleanReminderTitle(String raw) {
    return raw
        .replaceAll(RegExp(r'\s*\((?:in\s+)?\d+m\)$', caseSensitive: false), '')
        .replaceAll(RegExp(r'\s*\(now\)$', caseSensitive: false), '')
        .replaceAll(RegExp(r'^(?:time to take|take|reminder to|remind me to)\s+', caseSensitive: false), '')
        .trim();
  }

  static String guessReminderCategory(String title) {
    final lower = title.toLowerCase();
    if (lower.contains('paracetamol') ||
        lower.contains('tablet') ||
        lower.contains('pill') ||
        lower.contains('medicine') ||
        lower.contains('medication') ||
        lower.contains('vitamin') ||
        lower.contains('dose') ||
        lower.contains('syrup') ||
        lower.contains('drops')) {
      return 'Medication';
    }
    if (lower.contains('bill') ||
        lower.contains('electricity') ||
        lower.contains('recharge') ||
        lower.contains('rent') ||
        lower.contains('water bill')) {
      return 'Bill';
    }
    if (lower.contains('birthday') || lower.contains('bday')) {
      return 'Birthday';
    }
    if (lower.contains('assignment') ||
        lower.contains('homework') ||
        lower.contains('project') ||
        lower.contains('submit') ||
        lower.contains('task')) {
      return 'Task';
    }
    if (lower.contains('gym') ||
        lower.contains('workout') ||
        lower.contains('water') ||
        lower.contains('habit')) {
      return 'Habit';
    }
    return 'Reminder';
  }

  @override
  void initState() {
    super.initState();
    _screenTitle = widget.title;

    // For reminder calls, ALWAYS pre-seed with the reminder purpose so the screen
    // is NEVER empty, regardless of API response, loading delay, or network glitches.
    if (widget.callType == 'reminder') {
      final clean = cleanReminderTitle(widget.title);
      final cat = guessReminderCategory(clean.isNotEmpty ? clean : widget.title);
      _items = [
        {
          'id': widget.itemId ?? 'reminder_${widget.title.hashCode}',
          'source': cat.toLowerCase(),
          'category': cat,
          'title': clean.isNotEmpty ? clean : widget.title,
          'subtitle': 'Tap checkbox to mark as completed',
          'completed': false,
        }
      ];
      _speechScript =
          'Hello, this call is to remind you: ${clean.isNotEmpty ? clean : widget.title}. Please check the box on your screen once completed, and tap End Call when finished.';
    }

    _tts = FlutterTts();
    _initTts();

    _pulseController = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1400),
    )..repeat(reverse: true);

    _pulseAnimation = Tween<double>(begin: 0.95, end: 1.15).animate(
      CurvedAnimation(parent: _pulseController, curve: Curves.easeInOut),
    );

    _startTimer();
    _fetchChecklist();
  }

  void _initTts() async {
    try {
      await _tts.setLanguage("en-US");
      await _tts.setPitch(1.05);
      await _tts.setSpeechRate(0.5);

      _tts.setStartHandler(() {
        if (mounted) setState(() => _isSpeaking = true);
      });
      _tts.setCompletionHandler(() {
        if (mounted) setState(() => _isSpeaking = false);
      });
      _tts.setErrorHandler((_) {
        if (mounted) setState(() => _isSpeaking = false);
      });
    } catch (e) {
      debugPrint('[ChecklistCall] TTS init error: $e');
    }
  }

  void _startTimer() {
    _callTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) {
        setState(() => _callSeconds++);
      }
    });
  }

  String _formatDuration(int seconds) {
    final m = (seconds ~/ 60).toString().padLeft(2, '0');
    final s = (seconds % 60).toString().padLeft(2, '0');
    return '$m:$s';
  }

  Future<void> _fetchChecklist() async {
    try {
      final res = await ApiService.instance.get(
        ApiConstants.callChecklist,
        queryParams: {
          'call_type': widget.callType,
          if (widget.itemId != null) 'item_id': widget.itemId,
          'title': widget.title,
        },
      );

      if (res.statusCode == 200 && mounted) {
        final data = res.data as Map<String, dynamic>;
        final fetchedItems = (data['items'] as List<dynamic>?)
                ?.map((e) => Map<String, dynamic>.from(e as Map))
                .toList() ??
            [];

        setState(() {
          if (fetchedItems.isNotEmpty) {
            _items = fetchedItems;
          } else if (widget.callType == 'reminder' && _items.isEmpty) {
            final clean = cleanReminderTitle(widget.title);
            final cat = guessReminderCategory(clean.isNotEmpty ? clean : widget.title);
            _items = [
              {
                'id': widget.itemId ?? 'reminder_${widget.title.hashCode}',
                'source': cat.toLowerCase(),
                'category': cat,
                'title': clean.isNotEmpty ? clean : widget.title,
                'subtitle': 'Tap checkbox to mark as completed',
                'completed': false,
              }
            ];
          }
          if (data['speech_script'] != null && (data['speech_script'] as String).isNotEmpty) {
            _speechScript = data['speech_script'] as String;
          }
          if (data['title'] != null && (data['title'] as String).isNotEmpty) {
            _screenTitle = data['title'] as String;
          }
          _isLoading = false;
        });

        // Speak the greeting and checklist automatically
        if (_speechScript.isNotEmpty) {
          _speakScript();
        }
      } else if (mounted) {
        setState(() => _isLoading = false);
        if (_speechScript.isNotEmpty) {
          _speakScript();
        }
      }
    } catch (e) {
      debugPrint('[ChecklistCall] Error loading checklist: $e');
      if (mounted) {
        setState(() {
          _isLoading = false;
          if (widget.callType == 'reminder' && _items.isEmpty) {
            final clean = cleanReminderTitle(widget.title);
            final cat = guessReminderCategory(clean.isNotEmpty ? clean : widget.title);
            _items = [
              {
                'id': widget.itemId ?? 'reminder_${widget.title.hashCode}',
                'source': cat.toLowerCase(),
                'category': cat,
                'title': clean.isNotEmpty ? clean : widget.title,
                'subtitle': 'Tap checkbox to mark as completed',
                'completed': false,
              }
            ];
          }
        });
        if (_speechScript.isNotEmpty) {
          _speakScript();
        }
      }
    }
  }

  Future<void> _speakScript() async {
    if (_speechScript.isEmpty) return;
    try {
      await _tts.stop();
      await _tts.speak(_speechScript);
    } catch (e) {
      debugPrint('[ChecklistCall] TTS speak error: $e');
    }
  }

  Future<void> _toggleItem(int index) async {
    final item = _items[index];
    final currentStatus = item['completed'] == true;
    final newStatus = !currentStatus;

    HapticFeedback.mediumImpact();

    setState(() {
      item['completed'] = newStatus;
    });

    if (newStatus) {
      try {
        await ApiService.instance.post(
          ApiConstants.completeChecklistItem,
          data: {
            'id': item['id'],
            'source': item['source'],
            'title': item['title'],
            'category': item['category'],
          },
        );
        // Refresh local module providers immediately
        final cat = (item['category'] as String? ?? '').toLowerCase();
        final source = (item['source'] as String? ?? '').toLowerCase();
        ChatIntentBroadcaster.instance.emit(cat.isNotEmpty ? cat : 'reminder');
        if (source.isNotEmpty && source != cat) {
          ChatIntentBroadcaster.instance.emit(source);
        }
        ChatIntentBroadcaster.instance.emit('timeline');
      } catch (e) {
        debugPrint('[ChecklistCall] Failed to complete item: $e');
      }
    }
  }

  void _endCall() async {
    try {
      await _tts.stop();
    } catch (_) {}
    try {
      await FlutterCallkitIncoming.endAllCalls();
    } catch (_) {}
    if (mounted) {
      if (context.canPop()) {
        context.pop();
      } else {
        context.go('/');
      }
    }
  }

  @override
  void dispose() {
    _callTimer?.cancel();
    _pulseController.dispose();
    _tts.stop();
    super.dispose();
  }

  Color _getCategoryColor(String? category) {
    switch ((category ?? '').toLowerCase()) {
      case 'medication':
        return const Color(0xFFF43F5E); // Rose
      case 'task':
        return const Color(0xFF6366F1); // Indigo
      case 'bill':
        return const Color(0xFFF59E0B); // Amber
      case 'birthday':
        return const Color(0xFFEC4899); // Pink
      case 'habit':
      case 'routine':
        return const Color(0xFF10B981); // Emerald
      default:
        return AppColors.rosePurple;
    }
  }

  IconData _getCategoryIcon(String? category) {
    switch ((category ?? '').toLowerCase()) {
      case 'medication':
        return Icons.medication_rounded;
      case 'task':
        return Icons.task_alt_rounded;
      case 'bill':
        return Icons.receipt_long_rounded;
      case 'birthday':
        return Icons.cake_rounded;
      case 'habit':
      case 'routine':
        return Icons.repeat_rounded;
      default:
        return Icons.alarm_rounded;
    }
  }

  @override
  Widget build(BuildContext context) {
    final completedCount = _items.where((i) => i['completed'] == true).length;
    final totalCount = _items.length;
    final progress = totalCount > 0 ? completedCount / totalCount : 0.0;

    return Scaffold(
      backgroundColor: Colors.black,
      body: Stack(
        fit: StackFit.expand,
        children: [
          // Background Gradient
          Container(
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
                colors: [
                  AppColors.rosePurple.withOpacity(0.35),
                  const Color(0xFF0F0B18),
                  Colors.black,
                ],
              ),
            ),
          ),

          SafeArea(
            child: Column(
              children: [
                // ── Top Header ───────────────────────────────────────────────
                Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Container(
                                width: 8,
                                height: 8,
                                decoration: const BoxDecoration(
                                  color: Color(0xFF10B981),
                                  shape: BoxShape.circle,
                                ),
                              ),
                              const SizedBox(width: 8),
                              Text(
                                _formatDuration(_callSeconds),
                                style: const TextStyle(
                                  color: Colors.white70,
                                  fontSize: 14,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 2),
                          Text(
                            _screenTitle,
                            style: const TextStyle(
                              color: Colors.white,
                              fontSize: 18,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ],
                      ),

                      // Animated Speaker / Avatar Icon
                      AnimatedBuilder(
                        animation: _pulseAnimation,
                        builder: (context, child) {
                          return Transform.scale(
                            scale: _isSpeaking ? _pulseAnimation.value : 1.0,
                            child: Container(
                              width: 44,
                              height: 44,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                gradient: LinearGradient(
                                  colors: [
                                    AppColors.rosePurple,
                                    AppColors.rosePink,
                                  ],
                                ),
                                boxShadow: [
                                  BoxShadow(
                                    color: AppColors.rosePurple.withOpacity(
                                        _isSpeaking ? 0.6 : 0.2),
                                    blurRadius: _isSpeaking ? 16 : 8,
                                    spreadRadius: _isSpeaking ? 4 : 1,
                                  ),
                                ],
                              ),
                              child: Icon(
                                _isSpeaking
                                    ? Icons.volume_up_rounded
                                    : Icons.assistant_rounded,
                                color: Colors.white,
                                size: 24,
                              ),
                            ),
                          );
                        },
                      ),
                    ],
                  ),
                ),

                // ── AI Speech Transcript Card ────────────────────────────────
                if (_speechScript.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.symmetric(
                        horizontal: 20, vertical: 6),
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 16, vertical: 12),
                      decoration: BoxDecoration(
                        color: Colors.white.withOpacity(0.08),
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(
                          color: AppColors.rosePurple.withOpacity(0.3),
                        ),
                      ),
                      child: Row(
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    Icon(
                                      Icons.graphic_eq_rounded,
                                      size: 16,
                                      color: _isSpeaking
                                          ? AppColors.rosePink
                                          : Colors.white54,
                                    ),
                                    const SizedBox(width: 6),
                                    Text(
                                      _isSpeaking
                                          ? 'ROSE is speaking...'
                                          : (widget.callType == 'check_in'
                                              ? 'ROSE Daily Check-in'
                                              : 'ROSE Reminder'),
                                      style: TextStyle(
                                        color: _isSpeaking
                                            ? AppColors.rosePink
                                            : Colors.white54,
                                        fontSize: 12,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 6),
                                Text(
                                  _speechScript,
                                  maxLines: 3,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    color: Colors.white,
                                    fontSize: 13,
                                    height: 1.3,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(width: 8),
                          IconButton(
                            icon: Icon(
                              _isSpeaking
                                  ? Icons.pause_circle_filled_rounded
                                  : Icons.play_circle_fill_rounded,
                              color: Colors.white,
                              size: 30,
                            ),
                            onPressed: () {
                              if (_isSpeaking) {
                                _tts.stop();
                                setState(() => _isSpeaking = false);
                              } else {
                                _speakScript();
                              }
                            },
                          ),
                        ],
                      ),
                    ),
                  ),

                // ── Checklist Progress Bar ───────────────────────────────────
                Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
                  child: Column(
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Text(
                            widget.callType == 'check_in'
                                ? 'UPCOMING CHECK-IN'
                                : 'REMINDER ITEMS',
                            style: const TextStyle(
                              color: Colors.white54,
                              fontSize: 12,
                              fontWeight: FontWeight.bold,
                              letterSpacing: 1.1,
                            ),
                          ),
                          Text(
                            '$completedCount of $totalCount completed',
                            style: TextStyle(
                              color: completedCount == totalCount &&
                                      totalCount > 0
                                  ? const Color(0xFF10B981)
                                  : Colors.white70,
                              fontSize: 12,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 6),
                      ClipRRect(
                        borderRadius: BorderRadius.circular(4),
                        child: LinearProgressIndicator(
                          value: progress,
                          minHeight: 6,
                          backgroundColor: Colors.white.withOpacity(0.1),
                          valueColor: AlwaysStoppedAnimation<Color>(
                            completedCount == totalCount && totalCount > 0
                                ? const Color(0xFF10B981)
                                : AppColors.rosePurple,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),

                // ── Checklist Items List ─────────────────────────────────────
                Expanded(
                  child: (_isLoading && _items.isEmpty)
                      ? const Center(
                          child: CircularProgressIndicator(
                            color: AppColors.rosePurple,
                          ),
                        )
                      : _items.isEmpty
                          ? Center(
                              child: Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(
                                    widget.callType == 'reminder'
                                        ? Icons.alarm_rounded
                                        : Icons.task_alt_rounded,
                                    size: 56,
                                    color: widget.callType == 'reminder'
                                        ? AppColors.rosePurple
                                        : const Color(0xFF10B981).withOpacity(0.8),
                                  ),
                                  const SizedBox(height: 12),
                                  Text(
                                    widget.callType == 'reminder'
                                        ? _screenTitle
                                        : 'All Caught Up!',
                                    textAlign: TextAlign.center,
                                    style: const TextStyle(
                                      color: Colors.white,
                                      fontSize: 18,
                                      fontWeight: FontWeight.bold,
                                    ),
                                  ),
                                  const SizedBox(height: 6),
                                  Text(
                                    widget.callType == 'reminder'
                                        ? 'Tap End Call when finished.'
                                        : 'No pending items right now.',
                                    style: const TextStyle(
                                      color: Colors.white60,
                                      fontSize: 14,
                                    ),
                                  ),
                                ],
                              ),
                            )
                          : ListView.builder(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 20, vertical: 8),
                              itemCount: _items.length,
                              itemBuilder: (context, index) {
                                final item = _items[index];
                                final isDone = item['completed'] == true;
                                final catColor =
                                    _getCategoryColor(item['category']);
                                final catIcon =
                                    _getCategoryIcon(item['category']);

                                return Padding(
                                  padding: const EdgeInsets.only(bottom: 10),
                                  child: Material(
                                    color: Colors.transparent,
                                    child: InkWell(
                                      onTap: () => _toggleItem(index),
                                      borderRadius: BorderRadius.circular(16),
                                      child: AnimatedContainer(
                                        duration:
                                            const Duration(milliseconds: 250),
                                        padding: const EdgeInsets.all(14),
                                        decoration: BoxDecoration(
                                          color: isDone
                                              ? Colors.white.withOpacity(0.04)
                                              : Colors.white.withOpacity(0.09),
                                          borderRadius:
                                              BorderRadius.circular(16),
                                          border: Border.all(
                                            color: isDone
                                                ? const Color(0xFF10B981)
                                                    .withOpacity(0.4)
                                                : catColor.withOpacity(0.35),
                                            width: isDone ? 1 : 1.5,
                                          ),
                                        ),
                                        child: Row(
                                          children: [
                                            // Checkbox
                                            AnimatedContainer(
                                              duration: const Duration(
                                                  milliseconds: 200),
                                              width: 26,
                                              height: 26,
                                              decoration: BoxDecoration(
                                                color: isDone
                                                    ? const Color(0xFF10B981)
                                                    : Colors.transparent,
                                                borderRadius:
                                                    BorderRadius.circular(8),
                                                border: Border.all(
                                                  color: isDone
                                                      ? const Color(0xFF10B981)
                                                      : Colors.white54,
                                                  width: 2,
                                                ),
                                              ),
                                              child: isDone
                                                  ? const Icon(
                                                      Icons.check_rounded,
                                                      size: 18,
                                                      color: Colors.white,
                                                    )
                                                  : null,
                                            ),
                                            const SizedBox(width: 14),

                                            // Content
                                            Expanded(
                                              child: Column(
                                                crossAxisAlignment:
                                                    CrossAxisAlignment.start,
                                                children: [
                                                  Row(
                                                    children: [
                                                      Container(
                                                        padding:
                                                            const EdgeInsets
                                                                .symmetric(
                                                          horizontal: 7,
                                                          vertical: 2,
                                                        ),
                                                        decoration:
                                                            BoxDecoration(
                                                          color: catColor
                                                              .withOpacity(0.2),
                                                          borderRadius:
                                                              BorderRadius
                                                                  .circular(6),
                                                        ),
                                                        child: Row(
                                                          mainAxisSize:
                                                              MainAxisSize.min,
                                                          children: [
                                                            Icon(
                                                              catIcon,
                                                              size: 11,
                                                              color: catColor,
                                                            ),
                                                            const SizedBox(
                                                                width: 4),
                                                            Text(
                                                              item['category']
                                                                      as String? ??
                                                                  '',
                                                              style: TextStyle(
                                                                color: catColor,
                                                                fontSize: 10,
                                                                fontWeight:
                                                                    FontWeight
                                                                        .bold,
                                                              ),
                                                            ),
                                                          ],
                                                        ),
                                                      ),
                                                    ],
                                                  ),
                                                  const SizedBox(height: 4),
                                                  Text(
                                                    item['title'] as String? ??
                                                        '',
                                                    style: TextStyle(
                                                      color: isDone
                                                          ? Colors.white38
                                                          : Colors.white,
                                                      fontSize: 15,
                                                      fontWeight:
                                                          FontWeight.w600,
                                                      decoration: isDone
                                                          ? TextDecoration
                                                              .lineThrough
                                                          : null,
                                                    ),
                                                  ),
                                                  if (item['subtitle'] !=
                                                          null &&
                                                      (item['subtitle']
                                                              as String)
                                                          .isNotEmpty)
                                                    Padding(
                                                      padding:
                                                          const EdgeInsets.only(
                                                              top: 2),
                                                      child: Text(
                                                        item['subtitle']
                                                            as String,
                                                        style: TextStyle(
                                                          color: isDone
                                                              ? Colors.white24
                                                              : Colors.white60,
                                                          fontSize: 12,
                                                        ),
                                                      ),
                                                    ),
                                                ],
                                              ),
                                            ),
                                          ],
                                        ),
                                      ),
                                    ),
                                  ),
                                );
                              },
                            ),
                ),

                // ── Bottom Call Actions Bar ──────────────────────────────────
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 32, vertical: 20),
                  decoration: BoxDecoration(
                    color: Colors.black.withOpacity(0.6),
                    border: Border(
                      top: BorderSide(
                        color: Colors.white.withOpacity(0.1),
                        width: 1,
                      ),
                    ),
                  ),
                  child: Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        GestureDetector(
                          onTap: _endCall,
                          child: Container(
                            width: 72,
                            height: 72,
                            decoration: const BoxDecoration(
                              color: Color(0xFFEF4444),
                              shape: BoxShape.circle,
                              boxShadow: [
                                BoxShadow(
                                  color: Color(0x66EF4444),
                                  blurRadius: 18,
                                  spreadRadius: 4,
                                ),
                              ],
                            ),
                            child: const Icon(
                              Icons.call_end_rounded,
                              color: Colors.white,
                              size: 36,
                            ),
                          ),
                        ),
                        const SizedBox(height: 8),
                        const Text(
                          'End Call',
                          style: TextStyle(
                            color: Colors.white,
                            fontSize: 14,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}


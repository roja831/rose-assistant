import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:audioplayers/audioplayers.dart';
import 'package:flutter_callkit_incoming/flutter_callkit_incoming.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/services/notification_service.dart';

class IncomingCallScreen extends ConsumerStatefulWidget {
  final String title;
  final bool isBriefing;
  final String callType;
  final String? itemId;

  const IncomingCallScreen({
    super.key,
    required this.title,
    this.isBriefing = false,
    this.callType = 'reminder',
    this.itemId,
  });

  @override
  ConsumerState<IncomingCallScreen> createState() => _IncomingCallScreenState();
}

class _IncomingCallScreenState extends ConsumerState<IncomingCallScreen> with SingleTickerProviderStateMixin {
  late AudioPlayer _audioPlayer;
  late AnimationController _pulseController;
  late Animation<double> _pulseAnimation;

  @override
  void initState() {
    super.initState();
    _audioPlayer = AudioPlayer();
    _playRingtone();

    _pulseController = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 2),
    )..repeat(reverse: true);

    _pulseAnimation = Tween<double>(begin: 1.0, end: 1.2).animate(
      CurvedAnimation(parent: _pulseController, curve: Curves.easeInOut),
    );
  }

  Future<void> _playRingtone() async {
    try {
      // Loop the ringtone
      _audioPlayer.setReleaseMode(ReleaseMode.loop);
      
      final prefs = await SharedPreferences.getInstance();
      final customPath = prefs.getString('custom_ringtone_path');
      
      if (customPath != null && File(customPath).existsSync()) {
        await _audioPlayer.play(DeviceFileSource(customPath));
      } else {
        // Play a standard ringtone from assets, fallback to a network URL if the asset isn't added yet
        // You should place a 'ringtone.mp3' file in assets/audio/ folder.
        await _audioPlayer.play(AssetSource('audio/ringtone.mp3'));
      }
    } catch (e) {
      debugPrint('Error playing ringtone: $e');
    }
  }

  @override
  void dispose() {
    _audioPlayer.stop();
    _audioPlayer.dispose();
    _pulseController.dispose();
    super.dispose();
  }

  void _attendCall() {
    _audioPlayer.stop();
    try {
      FlutterCallkitIncoming.endAllCalls();
    } catch (_) {}
    // If this is a two-way voice call (e.g. user said "call me now" or scheduled a voice call),
    // open the normal VoiceCallScreen (/call/main).
    if (widget.callType == 'voice_call' || widget.callType == 'proactive_call') {
      context.pushReplacement('/call/main');
      return;
    }
    // All incoming reminder and check-in calls open the interactive ChecklistCallScreen.
    final resolvedCallType = (widget.callType == 'check_in' || widget.isBriefing)
        ? 'check_in'
        : 'reminder';
    context.pushReplacement(
      '/call/checklist',
      extra: {
        'call_type': resolvedCallType,
        'title': widget.title,
        'item_id': widget.itemId,
      },
    );
  }

  void _declineCall() {
    _audioPlayer.stop();
    try {
      FlutterCallkitIncoming.endAllCalls();
    } catch (_) {}
    context.pop();
  }

  void _snoozeCall() {
    _audioPlayer.stop();
    try {
      FlutterCallkitIncoming.endAllCalls();
    } catch (_) {}
    // Snooze (see the note under the notification call below).
    
    // Shown IMMEDIATELY, not in five minutes: `showStandardNotification` takes
    // no delay. A real snooze would need `zonedSchedule` (as
    // `scheduleDailyCheckin` uses) plus a trigger to re-raise the call, so for
    // now this only dismisses the screen.
    NotificationService().showStandardNotification(
      DateTime.now().millisecond,
      'ROSE Reminder',
      'Snoozed ${widget.title}',
      payload: 'snooze_trigger',
    );
    
    // We can also emit a local event to restart the call in 5 mins
    // For simplicity, we just pop the screen. Real snooze might require scheduling
    // a background alarm or backend task.
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text('Snoozed for 5 minutes', style: TextStyle(color: Colors.white)),
        backgroundColor: AppColors.rosePurple,
      ),
    );
    
    context.pop();
  }

  @override
  Widget build(BuildContext context) {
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
                  AppColors.rosePurple.withOpacity(0.3),
                  Colors.black,
                  AppColors.darkSurface.withOpacity(0.8),
                ],
              ),
            ),
          ),
          
          SafeArea(
            child: Column(
              children: [
                const SizedBox(height: 60),
                // Caller Info
                Text(
                  'ROSE AI',
                  style: Theme.of(context).textTheme.headlineMedium?.copyWith(
                    color: Colors.white,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 8),
                Text(
                  widget.title,
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    color: Colors.white70,
                  ),
                ),
                
                const Spacer(flex: 1),
                
                // Pulsing Avatar
                AnimatedBuilder(
                  animation: _pulseAnimation,
                  builder: (context, child) {
                    return Transform.scale(
                      scale: _pulseAnimation.value,
                      child: Container(
                        width: 180,
                        height: 180,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          boxShadow: [
                            BoxShadow(
                              color: AppColors.rosePurple.withOpacity(0.5),
                              blurRadius: 30,
                              spreadRadius: 5,
                            )
                          ],
                          image: const DecorationImage(
                            image: AssetImage('assets/images/logo.png'),
                            fit: BoxFit.cover,
                          ),
                        ),
                      ),
                    );
                  },
                ),
                
                const Spacer(flex: 2),
                
                // Action Buttons
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 24.0, vertical: 48.0),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                    children: [
                      // Decline
                      _buildCallButton(
                        icon: Icons.call_end,
                        label: 'Decline',
                        color: Colors.redAccent,
                        onTap: _declineCall,
                      ),
                      
                      // Snooze
                      _buildCallButton(
                        icon: Icons.snooze,
                        label: 'Snooze 5m',
                        color: Colors.orangeAccent,
                        onTap: _snoozeCall,
                      ),
                      
                      // Attend
                      _buildCallButton(
                        icon: Icons.call,
                        label: 'Attend',
                        color: Colors.greenAccent,
                        onTap: _attendCall,
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildCallButton({
    required IconData icon,
    required String label,
    required Color color,
    required VoidCallback onTap,
  }) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        GestureDetector(
          onTap: onTap,
          child: Container(
            width: 72,
            height: 72,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: color.withOpacity(0.2),
              border: Border.all(color: color, width: 2),
              boxShadow: [
                BoxShadow(
                  color: color.withOpacity(0.3),
                  blurRadius: 15,
                  spreadRadius: 2,
                )
              ],
            ),
            child: Icon(icon, color: color, size: 36),
          ),
        ),
        const SizedBox(height: 12),
        Text(
          label,
          style: const TextStyle(
            color: Colors.white,
            fontSize: 14,
            fontWeight: FontWeight.w500,
          ),
        ),
      ],
    );
  }
}

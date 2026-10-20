import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:file_picker/file_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:path/path.dart' as p;
import '../../../shared/widgets/glass_widgets.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/constants/app_constants.dart';
import '../../../core/network/api_service.dart';
import '../../../core/services/notification_service.dart';
import '../../../core/services/proactive_notification_service.dart';
import '../../auth/providers/auth_provider.dart';
import '../../../shared/providers/theme_provider.dart';

import 'package:flutter_tts/flutter_tts.dart';

class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  final _userNickCtrl = TextEditingController();
  final _locationCtrl = TextEditingController();
  String _selectedVoice = 'kokoro_en_us_1';
  double _voiceSpeed = 1.0;
  bool _readAloudReply = false;
  bool _dailyCheckinEnabled = false;
  bool _dailyBriefingCallEnabled = false;
  String _gender = 'prefer_not_to_say';
  TimeOfDay _checkinTime = const TimeOfDay(hour: 8, minute: 0);
  TimeOfDay _briefingCallTime = const TimeOfDay(hour: 8, minute: 0);
  bool _isSaving = false;
  bool _notificationAccessGranted = false;
  bool _accessibilityEnabled = false;
  String _defaultReminderChannel = 'call';
  String? _customRingtonePath;
  final FlutterTts _tts = FlutterTts();

  final _voices = [
    {'id': 'kokoro_en_us_1', 'label': 'Rose Voice 1 (US)', 'desc': 'Warm & natural'},
    {'id': 'kokoro_en_us_2', 'label': 'Rose Voice 2 (US)', 'desc': 'Soft & calming'},
    {'id': 'kokoro_en_gb_1', 'label': 'Rose Voice 3 (UK)', 'desc': 'Clear & professional'},
    {'id': 'kokoro_en_au_1', 'label': 'Rose Voice 4 (AU)', 'desc': 'Bright & friendly'},
  ];

  @override
  void initState() {
    super.initState();
    final user = ref.read(currentUserProvider);
    if (user != null) {
      _userNickCtrl.text = user.userNickname ?? '';
      _locationCtrl.text = user.location ?? '';
      _selectedVoice = user.voiceId ?? 'kokoro_en_us_1';
      _voiceSpeed = user.voiceSpeed;
      _readAloudReply = user.readAloudReply;
      _dailyCheckinEnabled = user.dailyCheckinEnabled;
      _dailyBriefingCallEnabled = user.dailyBriefingCallEnabled;
      _gender = user.gender ?? 'prefer_not_to_say';
      _defaultReminderChannel = user.defaultReminderChannel;
      if (user.dailyCheckinTime != null) {
        final parts = user.dailyCheckinTime!.split(':');
        _checkinTime = TimeOfDay(
          hour: int.parse(parts[0]), minute: int.parse(parts[1]));
      }
      if (user.dailyBriefingCallTime != null) {
        final parts = user.dailyBriefingCallTime!.split(':');
        _briefingCallTime = TimeOfDay(
          hour: int.parse(parts[0]), minute: int.parse(parts[1]));
      }
    }
    _checkProactivePermissions();
    _loadCustomRingtone();
  }

  Future<void> _loadCustomRingtone() async {
    final prefs = await SharedPreferences.getInstance();
    if (mounted) {
      setState(() {
        _customRingtonePath = prefs.getString('custom_ringtone_path');
      });
    }
  }

  Future<void> _pickRingtone() async {
    try {
      final result = await FilePicker.platform.pickFiles(
        type: FileType.audio,
        allowMultiple: false,
      );
      if (result != null && result.files.single.path != null) {
        final originalPath = result.files.single.path!;
        
        final docDir = await getApplicationDocumentsDirectory();
        final ext = p.extension(originalPath);
        final newPath = p.join(docDir.path, 'custom_ringtone$ext');
        
        final file = File(originalPath);
        await file.copy(newPath);

        final prefs = await SharedPreferences.getInstance();
        await prefs.setString('custom_ringtone_path', newPath);
        if (mounted) {
          setState(() {
            _customRingtonePath = newPath;
          });
        }
      }
    } catch (e) {
      debugPrint('Error picking ringtone: $e');
    }
  }

  Future<void> _clearRingtone() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove('custom_ringtone_path');
    if (mounted) {
      setState(() {
        _customRingtonePath = null;
      });
    }
  }

  Future<void> _showEditServerUrlDialog() async {
    final controller = TextEditingController(text: ApiConstants.baseUrl);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF1E1B2E),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: const Text('Backend Server URL', style: TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.bold)),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'USB-connected Android (recommended): http://127.0.0.1:8000\n\nWiFi / same network: http://<your-PC-LAN-IP>:8000\n\nMake sure start.bat is running on your PC.',
              style: TextStyle(color: AppColors.darkTextSecondary, fontSize: 13),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: controller,
              style: const TextStyle(color: Colors.white),
              decoration: InputDecoration(
                filled: true,
                fillColor: Colors.white10,
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                hintText: 'http://127.0.0.1:8000',
                hintStyle: const TextStyle(color: Colors.white38),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel', style: TextStyle(color: Colors.white70)),
          ),
          TextButton(
            onPressed: () {
              controller.text = 'http://127.0.0.1:8000';
            },
            child: const Text('Reset Default', style: TextStyle(color: AppColors.roseCyan)),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
              backgroundColor: AppColors.rosePurple,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Save', style: TextStyle(color: Colors.white)),
          ),
        ],
      ),
    );

    if (confirmed == true && controller.text.trim().isNotEmpty) {
      final newUrl = controller.text.trim();
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('api_base_url', newUrl);
      ApiService.updateBaseUrl(newUrl);
      if (mounted) {
        setState(() {});
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Server URL updated to $newUrl'),
            backgroundColor: AppColors.rosePurple,
          ),
        );
      }
    }
    controller.dispose();
  }

  @override
  void dispose() {
    _tts.stop();
    _userNickCtrl.dispose();
    _locationCtrl.dispose();
    super.dispose();
  }

  Future<void> _checkProactivePermissions() async {
    final notif = await ProactiveNotificationService.instance.isNotificationAccessGranted();
    bool a11y = false;
    try {
      const ch = MethodChannel('rose/audio');
      a11y = await ch.invokeMethod<bool>('isAccessibilityEnabled') ?? false;
    } catch (_) {}
    if (mounted) {
      setState(() {
        _notificationAccessGranted = notif;
        _accessibilityEnabled = a11y;
      });
    }
  }

  Future<void> _save() async {
    if (_isSaving) return;
    setState(() => _isSaving = true);
    
    try {
      await ref.read(authStateProvider.notifier).updatePreferences({
        'user_nickname': _userNickCtrl.text.trim(),
        'location': _locationCtrl.text.trim(),
        'voice_id': _selectedVoice,
        'voice_speed': _voiceSpeed,
        'read_aloud_reply': _readAloudReply,
        'gender': _gender,
        'default_reminder_channel': _defaultReminderChannel,
        // The wake-word feature is retired (there is no setting for it any
        // more), so persist it OFF — an old "on" value must never re-open the
        // microphone.
        'wake_word_enabled': false,
        'daily_checkin_enabled': _dailyCheckinEnabled,
        'daily_checkin_time': _dailyCheckinEnabled
            ? '${_checkinTime.hour.toString().padLeft(2, '0')}:${_checkinTime.minute.toString().padLeft(2, '0')}'
            : null,
        'daily_briefing_call_enabled': _dailyBriefingCallEnabled,
        'daily_briefing_call_time': _dailyBriefingCallEnabled
            ? '${_briefingCallTime.hour.toString().padLeft(2, '0')}:${_briefingCallTime.minute.toString().padLeft(2, '0')}'
            : null,
      });

      if (_dailyCheckinEnabled) {
        await NotificationService().scheduleDailyCheckin(_checkinTime);
      } else {
        await NotificationService().cancelDailyCheckin();
      }

      // Schedule the daily briefing CALL (ringing, not just notification)
      if (_dailyBriefingCallEnabled) {
        await NotificationService().scheduleDailyBriefingCall(_briefingCallTime);
      } else {
        await NotificationService().cancelDailyBriefingCall();
      }
      
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Settings saved!'), behavior: SnackBarBehavior.floating));
        context.pop();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to save settings: $e'), backgroundColor: Colors.red));
      }
    } finally {
      if (mounted) {
        setState(() => _isSaving = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final themeNotifier = ref.watch(themeModeProvider.notifier);
    final isDark = themeNotifier.isDark;
    final user = ref.watch(currentUserProvider);

    return Scaffold(
      body: AnimatedGradientBackground(
        child: Stack(
          children: [
            const Positioned(top: -60, right: -40,
              child: GlowOrb(color: Color(0xFF9B7FE8), size: 200, opacity: 0.1)),

            SafeArea(
              child: Column(
                children: [
                  // Header
                  Padding(
                    padding: const EdgeInsets.fromLTRB(20, 16, 20, 16),
                    child: Row(
                      children: [
                        IconButton(
                          onPressed: () => context.pop(),
                          icon: const Icon(Icons.arrow_back_ios_new_rounded)),
                        Text('Settings',
                          style: Theme.of(context).textTheme.headlineSmall
                            ?.copyWith(fontWeight: FontWeight.w700)),
                        const Spacer(),
                        GlassButton(
                          width: 100,
                          label: 'Save',
                          icon: Icons.check_rounded,
                          isLoading: _isSaving,
                          onPressed: _save,
                        ),
                      ],
                    ),
                  ),

                  Expanded(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.symmetric(horizontal: 20),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          // Profile section
                          const _SectionHeader(title: 'Profile', icon: Icons.person_rounded),
                          const SizedBox(height: 12),
                          if (user != null)
                            GlassCard(
                              padding: const EdgeInsets.all(16),
                              child: Row(
                                children: [
                                  Container(
                                    width: 60, height: 60,
                                    decoration: const BoxDecoration(
                                      shape: BoxShape.circle,
                                      gradient: AppColors.roseGradient),
                                    child: Center(
                                      child: Text(
                                        user.fullName.isNotEmpty ? user.fullName[0].toUpperCase() : 'U',
                                        style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700, color: Colors.white)),
                                    ),
                                  ),
                                  const SizedBox(width: 16),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Text(user.fullName,
                                          style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
                                        Text('@${user.username}',
                                          style: Theme.of(context).textTheme.bodySmall),
                                        Text(user.email,
                                          style: Theme.of(context).textTheme.bodySmall),
                                      ],
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          const SizedBox(height: 16),
                          GlassCard(
                            padding: const EdgeInsets.all(20),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                TextFormField(
                                  controller: _userNickCtrl,
                                  decoration: const InputDecoration(
                                    labelText: 'Your Nickname',
                                    prefixIcon: Icon(Icons.person_outline_rounded),
                                    helperText: 'What ROSE calls you (e.g. Boss, Friend)',
                                  ),
                                ),
                                const SizedBox(height: 24),
                                Text('Gender (for recommendations)',
                                  style: Theme.of(context).textTheme.titleSmall),
                                const SizedBox(height: 12),
                                Row(
                                  children: [
                                    _genderChip('Male', 'male', Icons.male_rounded),
                                    const SizedBox(width: 8),
                                    _genderChip('Female', 'female', Icons.female_rounded),
                                    const SizedBox(width: 8),
                                    _genderChip('Other', 'other', Icons.person_outline_rounded),
                                  ],
                                ),
                                const SizedBox(height: 24),
                                // Clothing size is not collected here: the user
                                // simply tells ROSE ("my t-shirt size is M") and
                                // it is remembered for recommendations.
                              ],
                            ),
                          ),

                          const SizedBox(height: 24),

                          // Appearance
                          const _SectionHeader(title: 'Appearance', icon: Icons.palette_rounded),
                          const SizedBox(height: 12),
                          GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: Row(
                              children: [
                                const Icon(Icons.dark_mode_rounded),
                                const SizedBox(width: 12),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Text('Dark Mode',
                                        style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
                                      Text('Switch between dark and light theme',
                                        style: Theme.of(context).textTheme.bodySmall),
                                    ],
                                  ),
                                ),
                                Switch(
                                  value: isDark,
                                  activeThumbColor: AppColors.rosePurple,
                                  onChanged: (_) => ref.read(themeModeProvider.notifier).toggle(),
                                ),
                              ],
                            ),
                          ),

                          const SizedBox(height: 24),

                          // (AI Personality — AI name, wake word — was removed.
                          // ROSE is always "Rose" and is opened by the user, not
                          // by a spoken wake phrase.)

                          // Voice Settings
                          const _SectionHeader(title: 'Voice Settings', icon: Icons.record_voice_over_rounded),
                          const SizedBox(height: 12),

                          GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    const Icon(Icons.speed_rounded, size: 20, color: AppColors.roseBlue),
                                    const SizedBox(width: 8),
                                    Text('Speaking Speed',
                                      style: Theme.of(context).textTheme.titleSmall),
                                    const Spacer(),
                                    Text('${_voiceSpeed.toStringAsFixed(1)}x',
                                      style: const TextStyle(color: AppColors.rosePurple, fontWeight: FontWeight.w700)),
                                  ],
                                ),
                                Slider(
                                  value: _voiceSpeed, min: 0.5, max: 2.0, divisions: 15,
                                  activeColor: AppColors.rosePurple,
                                  inactiveColor: Colors.white12,
                                  onChanged: (v) => setState(() => _voiceSpeed = v),
                                ),
                                Row(
                                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                  children: [
                                    Text('0.5× Slow', style: Theme.of(context).textTheme.labelSmall),
                                    Text('2.0× Fast', style: Theme.of(context).textTheme.labelSmall),
                                  ],
                                ),
                                const SizedBox(height: 16),
                                DropdownButtonFormField<String>(
                                  initialValue: _selectedVoice,
                                  isExpanded: true,
                                  decoration: InputDecoration(
                                    labelText: 'AI Voice',
                                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                                  ),
                                  items: _voices.map((v) => DropdownMenuItem(
                                    value: v['id'] as String,
                                    child: Text('${v['label']} - ${v['desc']}'),
                                  )).toList(),
                                  onChanged: (v) => setState(() => _selectedVoice = v!),
                                ),
                                const SizedBox(height: 16),
                                SizedBox(
                                  width: double.infinity,
                                  child: OutlinedButton.icon(
                                    onPressed: () async {
                                      await _tts.setVolume(1.0);
                                      await _tts.awaitSpeakCompletion(true);
                                      // 0.5 is more natural on Android than 1.0, so scale it
                                      double rate = _voiceSpeed * 0.5;
                                      await _tts.setSpeechRate(rate);

                                      double pitch = 1.0;
                                      if (_selectedVoice == 'kokoro_en_us_2') {
                                        pitch = 1.3;
                                      }
                                      await _tts.setPitch(pitch);

                                      if (_selectedVoice.contains('en_gb') || _selectedVoice.contains('en_uk')) {
                                        await _tts.setLanguage('en-GB');
                                      } else if (_selectedVoice.contains('en_au')) {
                                        await _tts.setLanguage('en-AU');
                                      } else {
                                        await _tts.setLanguage('en-US');
                                      }
                                      await _tts.speak('Hello! I am Rose. This is how my voice sounds.');
                                    },
                                    icon: const Icon(Icons.play_arrow_rounded),
                                    label: const Text('Play Voice Demo'),
                                    style: OutlinedButton.styleFrom(
                                      foregroundColor: AppColors.rosePurple,
                                      side: const BorderSide(color: AppColors.rosePurple, width: 1.5),
                                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                                      padding: const EdgeInsets.symmetric(vertical: 12),
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),

                          const SizedBox(height: 24),
                          
                          // Default Reminder Channel
                          const _SectionHeader(title: 'Reminders', icon: Icons.alarm_rounded),
                          const SizedBox(height: 12),
                          GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: DropdownButtonFormField<String>(
                              initialValue: _defaultReminderChannel,
                              decoration: InputDecoration(
                                labelText: 'Default Channel',
                                border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                              ),
                              items: const [
                                DropdownMenuItem(value: 'call', child: Text('AI Call')),
                                DropdownMenuItem(value: 'notification', child: Text('Notification')),
                                DropdownMenuItem(value: 'text', child: Text('SMS Message')),
                              ],
                              onChanged: (v) => setState(() => _defaultReminderChannel = v!),
                            ),
                          ),

                          const SizedBox(height: 24),

                          // Custom Ringtone Selection
                          const _SectionHeader(title: 'Call Ringtone', icon: Icons.music_note_rounded),
                          const SizedBox(height: 12),
                          GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    const Icon(Icons.audiotrack_rounded, color: AppColors.rosePurple),
                                    const SizedBox(width: 12),
                                    Expanded(
                                      child: Column(
                                        crossAxisAlignment: CrossAxisAlignment.start,
                                        children: [
                                          Text('Custom Ringtone',
                                            style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
                                          Text(_customRingtonePath != null 
                                            ? _customRingtonePath!.split('/').last 
                                            : 'Default Ringtone',
                                            style: Theme.of(context).textTheme.bodySmall),
                                        ],
                                      ),
                                    ),
                                    if (_customRingtonePath != null)
                                      IconButton(
                                        onPressed: _clearRingtone,
                                        icon: const Icon(Icons.close_rounded, size: 20),
                                        tooltip: 'Clear custom ringtone',
                                      ),
                                  ],
                                ),
                                const SizedBox(height: 12),
                                SizedBox(
                                  width: double.infinity,
                                  child: OutlinedButton.icon(
                                    onPressed: _pickRingtone,
                                    icon: const Icon(Icons.file_upload_outlined),
                                    label: Text(_customRingtonePath != null ? 'Change Ringtone' : 'Choose Ringtone File'),
                                    style: OutlinedButton.styleFrom(
                                      foregroundColor: AppColors.rosePurple,
                                      side: const BorderSide(color: AppColors.rosePurple, width: 1.5),
                                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),

                          const SizedBox(height: 24),

                          // Read Aloud Option
                          const _SectionHeader(title: 'Chat Preferences', icon: Icons.chat_rounded),
                          const SizedBox(height: 12),
                          GlassCard(
                            padding: const EdgeInsets.all(4),
                            child: Material(
                              color: Colors.transparent,
                              child: SwitchListTile(
                                title: const Text('Read Aloud Reply'),
                                subtitle: const Text('Automatically speak AI messages when they arrive in chat'),
                                value: _readAloudReply,
                                activeThumbColor: AppColors.rosePurple,
                                onChanged: (v) => setState(() => _readAloudReply = v),
                              ),
                            ),
                          ),

                          const SizedBox(height: 24),

                          // Daily Briefing Call (ringing call with task walkthrough)
                          const _SectionHeader(title: 'Daily Briefing Call', icon: Icons.phone_in_talk_rounded),
                          const SizedBox(height: 12),
                          GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: Column(
                              children: [
                                Row(
                                  children: [
                                    const Icon(Icons.phone_in_talk_rounded,
                                      color: Color(0xFF4CAF50)),
                                    const SizedBox(width: 12),
                                    Expanded(
                                      child: Column(
                                        crossAxisAlignment: CrossAxisAlignment.start,
                                        children: [
                                          Text('Auto Briefing Call',
                                            style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
                                          Text('ROSE rings you daily like a phone call and reads out pending tasks',
                                            style: Theme.of(context).textTheme.bodySmall),
                                        ],
                                      ),
                                    ),
                                    Switch(
                                      value: _dailyBriefingCallEnabled,
                                      activeThumbColor: const Color(0xFF4CAF50),
                                      onChanged: (v) => setState(() => _dailyBriefingCallEnabled = v),
                                    ),
                                  ],
                                ),
                                if (_dailyBriefingCallEnabled) ...[
                                  const SizedBox(height: 12),
                                  GestureDetector(
                                    onTap: () async {
                                      final picked = await showTimePicker(
                                        context: context, initialTime: _briefingCallTime);
                                      if (picked != null) setState(() => _briefingCallTime = picked);
                                    },
                                    child: Container(
                                      padding: const EdgeInsets.all(12),
                                      decoration: BoxDecoration(
                                        borderRadius: BorderRadius.circular(12),
                                        color: const Color(0xFF4CAF50).withValues(alpha: 0.12),
                                        border: Border.all(color: const Color(0xFF4CAF50).withValues(alpha: 0.3))),
                                      child: Row(
                                        children: [
                                          const Icon(Icons.access_time_rounded,
                                            color: Color(0xFF4CAF50), size: 20),
                                          const SizedBox(width: 8),
                                          Text('Call me daily at ${_briefingCallTime.format(context)}',
                                            style: const TextStyle(
                                              color: Color(0xFF4CAF50), fontWeight: FontWeight.w600)),
                                          const Spacer(),
                                          const Icon(Icons.edit_rounded, color: Color(0xFF4CAF50), size: 16),
                                        ],
                                      ),
                                    ),
                                  ),
                                  const SizedBox(height: 10),
                                  SizedBox(
                                    width: double.infinity,
                                    child: OutlinedButton.icon(
                                      onPressed: () async {
                                        try {
                                          await ApiService.instance.post('/api/voice/trigger-reminder-call', data: {
                                            'call_type': 'check_in',
                                            'briefing': true,
                                            'title': 'ROSE Daily Briefing',
                                          });
                                          if (context.mounted) {
                                            ScaffoldMessenger.of(context).showSnackBar(
                                              const SnackBar(
                                                content: Text('Triggered test briefing call!'),
                                                backgroundColor: Color(0xFF4CAF50),
                                                behavior: SnackBarBehavior.floating,
                                              ),
                                            );
                                          }
                                        } catch (e) {
                                          if (context.mounted) {
                                            ScaffoldMessenger.of(context).showSnackBar(
                                              SnackBar(
                                                content: Text('Failed to trigger call: $e'),
                                                backgroundColor: Colors.red,
                                              ),
                                            );
                                          }
                                        }
                                      },
                                      icon: const Icon(Icons.phone_callback_rounded, size: 18),
                                      label: const Text('Test Briefing Call Now'),
                                      style: OutlinedButton.styleFrom(
                                        foregroundColor: const Color(0xFF4CAF50),
                                        side: BorderSide(color: const Color(0xFF4CAF50).withValues(alpha: 0.5)),
                                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                                      ),
                                    ),
                                  ),
                                ],
                              ],
                            ),
                          ),



                          // ── Notification Monitoring ────────────────────────
                          const _SectionHeader(
                            title: 'Notification Monitoring',
                            icon: Icons.notifications_active_rounded,
                          ),
                          const SizedBox(height: 12),
                          GlassCard(
                            padding: const EdgeInsets.all(4),
                            child: Material(
                              color: Colors.transparent,
                              borderRadius: BorderRadius.circular(20),
                              child: Column(
                                children: [
                                  ListTile(
                                    leading: Icon(
                                      Icons.sms_rounded,
                                      color: _notificationAccessGranted
                                          ? Colors.greenAccent
                                          : AppColors.roseBlue,
                                    ),
                                    title: const Text('SMS & Email Auto-Log'),
                                    subtitle: Text(
                                      _notificationAccessGranted
                                          ? 'Active — bank transactions auto-saved to Expenses'
                                          : 'Tap to enable — reads SMS & email for bank transactions',
                                    ),
                                    trailing: _notificationAccessGranted
                                        ? const Icon(Icons.check_circle, color: Colors.greenAccent, size: 20)
                                        : const Icon(Icons.arrow_forward_ios_rounded, size: 16),
                                    onTap: () async {
                                      if (!_notificationAccessGranted) {
                                        try {
                                          const ch = MethodChannel('rose/audio');
                                          await ch.invokeMethod('openNotificationAccessSettings');
                                          await Future.delayed(const Duration(seconds: 2));
                                          _checkProactivePermissions();
                                        } catch (e) {
                                          debugPrint('Notification access: $e');
                                        }
                                      }
                                    },
                                  ),
                                  const Divider(height: 1),
                                  ListTile(
                                    leading: Icon(
                                      Icons.accessibility_new_rounded,
                                      color: _accessibilityEnabled
                                          ? Colors.greenAccent
                                          : AppColors.rosePurple,
                                    ),
                                    title: const Text('WhatsApp Auto-Send'),
                                    subtitle: Text(
                                      _accessibilityEnabled
                                          ? 'Active — ROSE can auto-tap Send in WhatsApp'
                                          : 'Tap to enable Accessibility Service for WhatsApp',
                                    ),
                                    trailing: _accessibilityEnabled
                                        ? const Icon(Icons.check_circle, color: Colors.greenAccent, size: 20)
                                        : const Icon(Icons.arrow_forward_ios_rounded, size: 16),
                                    onTap: () async {
                                      if (!_accessibilityEnabled) {
                                        try {
                                          const ch = MethodChannel('rose/audio');
                                          await ch.invokeMethod('openAccessibilitySettings');
                                          await Future.delayed(const Duration(seconds: 2));
                                          _checkProactivePermissions();
                                        } catch (e) {
                                          debugPrint('Accessibility: $e');
                                        }
                                      }
                                    },
                                  ),
                                ],
                              ),
                            ),
                          ),

                          const SizedBox(height: 24),

                          // Server & Network
                          const _SectionHeader(title: 'Server & Network', icon: Icons.wifi_rounded),
                          const SizedBox(height: 12),
                          GlassCard(
                            padding: const EdgeInsets.all(4),
                            child: Material(
                              color: Colors.transparent,
                              borderRadius: BorderRadius.circular(20),
                              child: ListTile(
                                leading: const Icon(Icons.dns_rounded, color: AppColors.roseCyan),
                                title: const Text('Backend Server URL'),
                                subtitle: Text(
                                  ApiConstants.baseUrl,
                                  style: const TextStyle(fontSize: 12, color: AppColors.darkTextSecondary),
                                ),
                                trailing: const Icon(Icons.edit_rounded, color: AppColors.rosePurple, size: 20),
                                onTap: _showEditServerUrlDialog,
                              ),
                            ),
                          ),

                          const SizedBox(height: 24),

                          // Danger zone
                          const _SectionHeader(title: 'Account', icon: Icons.manage_accounts_rounded),
                          const SizedBox(height: 12),
                          GlassCard(
                            padding: const EdgeInsets.all(4),
                            child: Material(
                              color: Colors.transparent,
                              borderRadius: BorderRadius.circular(20),
                              child: Column(
                                children: [
                                  ListTile(
                                    leading: const Icon(Icons.password_rounded, color: AppColors.roseBlue),
                                    title: const Text('Change Password'),
                                    subtitle: const Text('Reset via a one-time code sent to your email'),
                                    onTap: () => context.push('/auth/change-password'),
                                  ),
                                  const Divider(height: 1),
                                  ListTile(
                                    leading: const Icon(Icons.logout_rounded, color: AppColors.error),
                                    title: const Text('Sign Out'),
                                    subtitle: const Text('You\'ll need to log in again'),
                                    onTap: () async {
                                      await ref.read(authStateProvider.notifier).logout();
                                      if (!context.mounted) return;
                                      context.go('/auth/login');
                                    },
                                  ),
                                ],
                              ),
                            ),
                          ),

                          const SizedBox(height: 40),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
  Widget _genderChip(String label, String value, IconData icon) {
    final isSelected = _gender == value;
    return Expanded(
      child: GestureDetector(
        onTap: () => setState(() => _gender = value),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 200),
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            gradient: isSelected ? AppColors.primaryGradient : null,
            color: isSelected ? null : Colors.white12,
            border: isSelected ? null : Border.all(color: Colors.white24),
          ),
          child: Column(
            children: [
              Icon(icon, color: isSelected ? Colors.white : AppColors.darkTextSecondary, size: 24),
              const SizedBox(height: 4),
              Text(label, style: TextStyle(
                color: isSelected ? Colors.white : AppColors.darkTextSecondary,
                fontSize: 12, fontWeight: isSelected ? FontWeight.w600 : FontWeight.normal,
              )),
            ],
          ),
        ),
      ),
    );
  }
}

class _SectionHeader extends StatelessWidget {
  final String title;
  final IconData icon;
  const _SectionHeader({required this.title, required this.icon});

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Icon(icon, color: AppColors.rosePurple, size: 18),
        const SizedBox(width: 8),
        Text(title, style: Theme.of(context).textTheme.titleSmall
          ?.copyWith(color: AppColors.rosePurple, fontWeight: FontWeight.w600)),
      ],
    );
  }
}

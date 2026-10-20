import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:go_router/go_router.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../core/theme/app_theme.dart';
import '../../auth/providers/auth_provider.dart';

class PreferencesScreen extends ConsumerStatefulWidget {
  const PreferencesScreen({super.key});

  @override
  ConsumerState<PreferencesScreen> createState() => _PreferencesScreenState();
}

class _PreferencesScreenState extends ConsumerState<PreferencesScreen> {
  final _userNicknameController = TextEditingController();
  String _selectedVoice = 'kokoro_en_us_1';
  double _voiceSpeed = 1.0;
  String _gender = 'prefer_not_to_say';
  bool _dailyCheckinEnabled = false;
  TimeOfDay _checkinTime = const TimeOfDay(hour: 8, minute: 0);
  bool _isLoading = false;
  final FlutterTts _tts = FlutterTts();
  int _currentStep = 0;

  final _voices = [
    {'id': 'kokoro_en_us_1', 'label': 'Rose Voice 1', 'desc': 'Warm & natural (US)'},
    {'id': 'kokoro_en_us_2', 'label': 'Rose Voice 2', 'desc': 'Soft & calming (US)'},
    {'id': 'kokoro_en_gb_1', 'label': 'Rose Voice 3', 'desc': 'Clear & professional (UK)'},
  ];

  @override
  void dispose() {
    _userNicknameController.dispose();
    super.dispose();
  }

  Future<void> _savePreferences() async {
    setState(() => _isLoading = true);
    await ref.read(authStateProvider.notifier).updatePreferences({
      'user_nickname': _userNicknameController.text.trim(),
      'voice_id': _selectedVoice,
      'voice_speed': _voiceSpeed,
      'gender': _gender,
      // Wake word retired — onboarding must not switch the microphone on.
      'wake_word_enabled': false,
      'daily_briefing_call_enabled': _dailyCheckinEnabled,
      'daily_briefing_call_time': _dailyCheckinEnabled
          ? '${_checkinTime.hour.toString().padLeft(2, '0')}:${_checkinTime.minute.toString().padLeft(2, '0')}'
          : null,
      'is_onboarded': true,
    });
    if (mounted) context.go('/onboarding/permissions');
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: AnimatedGradientBackground(
        child: Stack(
          children: [
            const Positioned(top: -60, right: -60,
              child: GlowOrb(color: Color(0xFF9B7FE8), size: 250, opacity: 0.12)),
            const Positioned(bottom: -80, left: -60,
              child: GlowOrb(color: Color(0xFFFF6B9D), size: 220, opacity: 0.1)),

            SafeArea(
              child: Column(
                children: [
                  // Header
                  Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      children: [
                        // Progress indicator
                        Row(
                          children: List.generate(3, (i) {
                            final isActive = i <= _currentStep;
                            return Expanded(
                              child: Container(
                                margin: const EdgeInsets.symmetric(horizontal: 4),
                                height: 4,
                                decoration: BoxDecoration(
                                  borderRadius: BorderRadius.circular(2),
                                  gradient: isActive ? AppColors.primaryGradient : null,
                                  color: isActive ? null : Colors.white12,
                                ),
                              ),
                            );
                          }),
                        ),
                        const SizedBox(height: 24),
                        Row(
                          children: [
                            const Icon(Icons.auto_awesome, color: AppColors.rosePurple),
                            const SizedBox(width: 8),
                            Text('Set Up ROSE',
                              style: Theme.of(context).textTheme.titleLarge
                                ?.copyWith(fontWeight: FontWeight.w700)),
                            const Spacer(),
                            Text('${_currentStep + 1}/3',
                              style: Theme.of(context).textTheme.bodySmall),
                          ],
                        ),
                      ],
                    ),
                  ),

                  // Steps
                  Expanded(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.symmetric(horizontal: 24),
                      child: AnimatedSwitcher(
                        duration: const Duration(milliseconds: 300),
                        transitionBuilder: (child, anim) => FadeTransition(
                          opacity: anim,
                          child: SlideTransition(
                            position: Tween(
                              begin: const Offset(0.1, 0),
                              end: Offset.zero,
                            ).animate(anim),
                            child: child,
                          ),
                        ),
                        child: [
                          _buildStep1(),
                          _buildStep2(),
                          _buildStep3(),
                        ][_currentStep],
                      ),
                    ),
                  ),

                  // Navigation
                  Padding(
                    padding: const EdgeInsets.all(24),
                    child: Row(
                      children: [
                        if (_currentStep > 0)
                          Expanded(
                            child: GlassButton(
                              label: 'Back',
                              isOutlined: true,
                              onPressed: () => setState(() => _currentStep--),
                            ),
                          ),
                        if (_currentStep > 0) const SizedBox(width: 12),
                        Expanded(
                          flex: 2,
                          child: GlassButton(
                            label: _currentStep < 2 ? 'Continue' : 'Get Started',
                            icon: _currentStep < 2
                                ? Icons.arrow_forward_rounded
                                : Icons.rocket_launch_rounded,
                            isLoading: _isLoading,
                            onPressed: _currentStep < 2
                                ? () => setState(() => _currentStep++)
                                : _savePreferences,
                          ),
                        ),
                      ],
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

  Widget _buildStep1() {
    return Column(
      key: const ValueKey(0),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('What should ROSE call you?',
          style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text('Personalize your AI companion',
          style: Theme.of(context).textTheme.bodyMedium?.copyWith(color: AppColors.darkTextSecondary)),
        const SizedBox(height: 24),
        GlassCard(
          padding: const EdgeInsets.all(20),
          child: TextFormField(
            key: const Key('user_nickname'),
            controller: _userNicknameController,
            decoration: const InputDecoration(
              labelText: 'Your Nickname (what ROSE calls you)',
              hintText: 'e.g. Alex, Boss, Friend',
              prefixIcon: Icon(Icons.person_outline_rounded),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildStep2() {
    return Column(
      key: const ValueKey(1),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Choose ROSE\'s Voice',
          style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text('Select a natural AI voice and speaking speed',
          style: Theme.of(context).textTheme.bodyMedium?.copyWith(color: AppColors.darkTextSecondary)),
        const SizedBox(height: 24),

        // Voice selection
        ..._voices.map((voice) {
          final isSelected = _selectedVoice == voice['id'];
          return GestureDetector(
            onTap: () => setState(() => _selectedVoice = voice['id']!),
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              margin: const EdgeInsets.only(bottom: 12),
              child: GlassCard(
                borderColor: isSelected ? AppColors.rosePurple : null,
                padding: const EdgeInsets.all(16),
                child: Row(
                  children: [
                    Container(
                      width: 48,
                      height: 48,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        gradient: isSelected ? AppColors.primaryGradient : null,
                        color: isSelected ? null : Colors.white12,
                      ),
                      child: Icon(Icons.record_voice_over_rounded,
                        color: isSelected ? Colors.white : AppColors.darkTextSecondary),
                    ),
                    const SizedBox(width: 16),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(voice['label']!,
                            style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16)),
                          Text(voice['desc']!,
                            style: const TextStyle(color: AppColors.darkTextSecondary, fontSize: 13)),
                        ],
                      ),
                    ),
                    IconButton(
                      icon: Icon(Icons.play_circle_fill_rounded, 
                          color: isSelected ? Colors.white : AppColors.darkTextSecondary),
                      onPressed: () async {
                        String lang = 'en-US';
                        double pitch = 1.0;
                        if (voice['id'] == 'kokoro_en_us_2') {
                          pitch = 1.3; // Higher pitch for Sofia to sound different
                        } else if (voice['id']!.contains('en_gb') || voice['id']!.contains('en_uk')) {
                          lang = 'en-GB';
                        } else if (voice['id']!.contains('en_au')) {
                          lang = 'en-AU';
                        }
                        await _tts.setLanguage(lang);
                        await _tts.setPitch(pitch);
                        await _tts.setSpeechRate(0.5); // 0.5 is more natural on Android than 1.0
                        await _tts.speak("Hi, I am Rose. I'm excited to be your assistant.");
                      },
                    ),
                    if (isSelected)
                      const Icon(Icons.check_circle_rounded, color: AppColors.rosePurple),
                  ],
                ),
              ),
            ),
          );
        }),

        const SizedBox(height: 20),

        GlassCard(
          padding: const EdgeInsets.all(20),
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
                    style: const TextStyle(color: AppColors.rosePurple, fontWeight: FontWeight.w600)),
                ],
              ),
              Slider(
                value: _voiceSpeed,
                min: 0.5,
                max: 2.0,
                divisions: 15,
                activeColor: AppColors.rosePurple,
                inactiveColor: Colors.white12,
                onChanged: (v) => setState(() => _voiceSpeed = v),
              ),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text('0.5x (Slow)', style: Theme.of(context).textTheme.labelSmall),
                  Text('2.0x (Fast)', style: Theme.of(context).textTheme.labelSmall),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildStep3() {
    return Column(
      key: const ValueKey(2),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Shopping & Auto Briefing',
          style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text('Help ROSE personalize recommendations',
          style: Theme.of(context).textTheme.bodyMedium?.copyWith(color: AppColors.darkTextSecondary)),
        const SizedBox(height: 24),

        GlassCard(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Gender (for fashion recommendations)',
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
              const SizedBox(height: 20),
              // Clothing size is not asked here: the user simply tells ROSE
              // ("my t-shirt size is M") and it is remembered.
            ],
          ),
        ),

        const SizedBox(height: 16),

        GlassCard(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.phone_callback_rounded,
                    color: AppColors.roseBlue, size: 20),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('Auto Briefing Call',
                          style: Theme.of(context).textTheme.titleSmall),
                        Text('ROSE calls you daily to read out pending tasks',
                          style: Theme.of(context).textTheme.bodySmall),
                      ],
                    ),
                  ),
                  Switch(
                    value: _dailyCheckinEnabled,
                    activeThumbColor: AppColors.rosePurple,
                    onChanged: (v) => setState(() => _dailyCheckinEnabled = v),
                  ),
                ],
              ),
              if (_dailyCheckinEnabled) ...[
                const SizedBox(height: 16),
                GestureDetector(
                  onTap: () async {
                    final picked = await showTimePicker(
                      context: context,
                      initialTime: _checkinTime,
                    );
                    if (picked != null) setState(() => _checkinTime = picked);
                  },
                  child: Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(12),
                      color: AppColors.rosePurple.withValues(alpha: 0.15),
                      border: Border.all(color: AppColors.rosePurple.withValues(alpha: 0.3)),
                    ),
                    child: Row(
                      children: [
                        const Icon(Icons.access_time_rounded,
                          color: AppColors.rosePurple, size: 20),
                        const SizedBox(width: 8),
                        Text('Check-in at ${_checkinTime.format(context)}',
                          style: const TextStyle(
                            color: AppColors.rosePurple, fontWeight: FontWeight.w600)),
                        const Spacer(),
                        const Icon(Icons.edit_rounded,
                          color: AppColors.rosePurple, size: 16),
                      ],
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ],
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
            color: isSelected ? null : Colors.white10,
            border: Border.all(
              color: isSelected ? Colors.transparent : Colors.white12),
          ),
          child: Column(
            children: [
              Icon(icon, size: 20,
                color: isSelected ? Colors.white : AppColors.darkTextSecondary),
              const SizedBox(height: 4),
              Text(label,
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w500,
                  color: isSelected ? Colors.white : AppColors.darkTextSecondary,
                )),
            ],
          ),
        ),
      ),
    );
  }
}

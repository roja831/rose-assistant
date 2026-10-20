import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:go_router/go_router.dart';
import 'package:permission_handler/permission_handler.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../core/theme/app_theme.dart';

class PermissionsScreen extends StatefulWidget {
  const PermissionsScreen({super.key});

  @override
  State<PermissionsScreen> createState() => _PermissionsScreenState();
}

class _PermissionsScreenState extends State<PermissionsScreen> {
  final Map<String, PermissionStatus> _statuses = {};
  bool _isRequestingAll = false;

  final _permissions = [
    const _PermissionItem(
      permission: Permission.microphone,
      title: 'Microphone',
      description: 'Required for voice calls, voice messages, and speech-to-text',
      icon: Icons.mic_rounded,
      color: Color(0xFFFF6B9D),
      isRequired: true,
    ),
    const _PermissionItem(
      permission: Permission.location,
      title: 'Location',
      description: 'For nearby place recommendations and location-based reminders',
      icon: Icons.location_on_rounded,
      color: Color(0xFF5B8DEF),
      isRequired: false,
    ),
    const _PermissionItem(
      permission: Permission.notification,
      title: 'Notifications',
      description: 'For task reminders, medication alerts, and proactive call notifications',
      icon: Icons.notifications_rounded,
      color: Color(0xFF9B7FE8),
      isRequired: true,
    ),
    const _PermissionItem(
      permission: Permission.contacts,
      title: 'Contacts',
      description: 'To help ROSE remember the people in your life',
      icon: Icons.contacts_rounded,
      color: Color(0xFF4ECDC4),
      isRequired: false,
    ),
    const _PermissionItem(
      permission: Permission.phone,
      title: 'Phone',
      description: 'To let ROSE place calls and assist with phone tasks on your behalf',
      icon: Icons.phone_rounded,
      color: Color(0xFF80CBC4),
      isRequired: false,
    ),
  ];

  @override
  void initState() {
    super.initState();
    _checkStatuses();
  }

  Future<void> _checkStatuses() async {
    for (final item in _permissions) {
      final status = await item.permission.status;
      if (mounted) setState(() => _statuses[item.title] = status);
    }
  }

  Future<void> _requestAll() async {
    setState(() => _isRequestingAll = true);
    for (final item in _permissions) {
      final status = await item.permission.request();
      if (mounted) setState(() => _statuses[item.title] = status);
    }
    setState(() => _isRequestingAll = false);
  }

  Future<void> _requestSingle(_PermissionItem item) async {
    final status = await item.permission.request();
    if (mounted) setState(() => _statuses[item.title] = status);
    if (status.isPermanentlyDenied) {
      await openAppSettings();
    }
  }

  bool get _canProceed {
    for (final item in _permissions.where((p) => p.isRequired)) {
      final status = _statuses[item.title];
      if (status == null || !status.isGranted) return false;
    }
    return true;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: AnimatedGradientBackground(
        child: Stack(
          children: [
            const Positioned(top: -60, right: -60,
              child: GlowOrb(color: Color(0xFF4ECDC4), size: 250, opacity: 0.1)),

            SafeArea(
              child: Column(
                children: [
                  Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('Permissions',
                          style: Theme.of(context).textTheme.headlineMedium
                            ?.copyWith(fontWeight: FontWeight.w700))
                          .animate().fadeIn().slideX(begin: -0.2),
                        const SizedBox(height: 4),
                        Text('Grant permissions so ROSE can work its magic',
                          style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                            color: AppColors.darkTextSecondary))
                          .animate(delay: 100.ms).fadeIn(),
                      ],
                    ),
                  ),

                  Expanded(
                    child: ListView.builder(
                      padding: const EdgeInsets.symmetric(horizontal: 24),
                      itemCount: _permissions.length,
                      itemBuilder: (context, i) {
                        final item = _permissions[i];
                        final status = _statuses[item.title];
                        final isGranted = status?.isGranted ?? false;

                        return Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: Row(
                              children: [
                                Container(
                                  width: 48,
                                  height: 48,
                                  decoration: BoxDecoration(
                                    shape: BoxShape.circle,
                                    color: item.color.withValues(alpha: 0.15),
                                    border: Border.all(
                                      color: item.color.withValues(alpha: 0.3)),
                                  ),
                                  child: Icon(item.icon, color: item.color, size: 22),
                                ),
                                const SizedBox(width: 16),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Wrap(
                                        crossAxisAlignment: WrapCrossAlignment.center,
                                        children: [
                                          Text(item.title,
                                            style: const TextStyle(
                                              fontWeight: FontWeight.w600, fontSize: 15)),
                                          if (item.isRequired) ...[
                                            const SizedBox(width: 6),
                                            Container(
                                              padding: const EdgeInsets.symmetric(
                                                horizontal: 6, vertical: 2),
                                              decoration: BoxDecoration(
                                                borderRadius: BorderRadius.circular(4),
                                                color: AppColors.rosePink.withValues(alpha: 0.15),
                                              ),
                                              child: const Text('Required',
                                                style: TextStyle(
                                                  color: AppColors.rosePink,
                                                  fontSize: 10,
                                                  fontWeight: FontWeight.w600,
                                                )),
                                            ),
                                          ],
                                        ],
                                      ),
                                      const SizedBox(height: 2),
                                      Text(item.description,
                                        style: const TextStyle(
                                          color: AppColors.darkTextSecondary,
                                          fontSize: 12,
                                        )),
                                    ],
                                  ),
                                ),
                                const SizedBox(width: 8),
                                GestureDetector(
                                  onTap: isGranted ? null : () => _requestSingle(item),
                                  child: AnimatedContainer(
                                    duration: const Duration(milliseconds: 200),
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 12, vertical: 6),
                                    decoration: BoxDecoration(
                                      borderRadius: BorderRadius.circular(20),
                                      gradient: isGranted ? null : AppColors.primaryGradient,
                                      color: isGranted
                                          ? AppColors.success.withValues(alpha: 0.15)
                                          : null,
                                      border: isGranted
                                          ? Border.all(color: AppColors.success.withValues(alpha: 0.3))
                                          : null,
                                    ),
                                    child: Text(
                                      isGranted ? '✓ Granted' : 'Allow',
                                      style: TextStyle(
                                        color: isGranted ? AppColors.success : Colors.white,
                                        fontWeight: FontWeight.w600,
                                        fontSize: 12,
                                      ),
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ).animate(delay: (i * 80).ms).fadeIn().slideX(begin: 0.2),
                        );
                      },
                    ),
                  ),

                  Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      children: [
                        if (!_canProceed)
                          GlassButton(
                            label: 'Grant All Permissions',
                            icon: Icons.security_rounded,
                            width: double.infinity,
                            isLoading: _isRequestingAll,
                            onPressed: _requestAll,
                          ),
                        if (_canProceed || true) ...[
                          const SizedBox(height: 12),
                          GlassButton(
                            label: _canProceed ? 'Get Started with ROSE!' : 'Skip Optional',
                            icon: Icons.rocket_launch_rounded,
                            gradient: _canProceed ? AppColors.primaryGradient : null,
                            isOutlined: !_canProceed,
                            width: double.infinity,
                            onPressed: () => context.go('/chat'),
                          ),
                        ],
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
}

class _PermissionItem {
  final Permission permission;
  final String title;
  final String description;
  final IconData icon;
  final Color color;
  final bool isRequired;

  const _PermissionItem({
    required this.permission,
    required this.title,
    required this.description,
    required this.icon,
    required this.color,
    required this.isRequired,
  });
}

import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/server_config_dialog.dart';
import '../../../core/theme/app_theme.dart';
import '../providers/auth_provider.dart';

class RegisterScreen extends ConsumerStatefulWidget {
  const RegisterScreen({super.key});

  @override
  ConsumerState<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends ConsumerState<RegisterScreen> {
  final _formKey = GlobalKey<FormState>();
  final _fullNameController = TextEditingController();
  final _usernameController = TextEditingController();
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();
  final _confirmPasswordController = TextEditingController();
  bool _obscurePassword = true;
  bool _obscureConfirm = true;
  bool _isLoading = false;
  
  double _passwordStrength = 0.0;
  String _passwordStrengthLabel = '';
  Color _passwordStrengthColor = Colors.transparent;

  @override
  void dispose() {
    _fullNameController.dispose();
    _usernameController.dispose();
    _emailController.dispose();
    _passwordController.dispose();
    _confirmPasswordController.dispose();
    super.dispose();
  }

  void _checkPasswordStrength(String val) {
    if (val.isEmpty) {
      setState(() {
        _passwordStrength = 0.0;
        _passwordStrengthLabel = '';
      });
      return;
    }
    double score = 0;
    if (val.length >= 8) score += 0.25;
    if (val.contains(RegExp(r'[A-Z]'))) score += 0.25;
    if (val.contains(RegExp(r'[0-9]'))) score += 0.25;
    if (val.contains(RegExp(r'[!@#\$&*~%]'))) score += 0.25;

    setState(() {
      _passwordStrength = score;
      if (score <= 0.25) {
        _passwordStrengthLabel = 'Weak';
        _passwordStrengthColor = AppColors.error;
      } else if (score <= 0.5) {
        _passwordStrengthLabel = 'Fair';
        _passwordStrengthColor = Colors.orange;
      } else if (score <= 0.75) {
        _passwordStrengthLabel = 'Good';
        _passwordStrengthColor = Colors.yellow;
      } else {
        _passwordStrengthLabel = 'Strong';
        _passwordStrengthColor = Colors.green;
      }
    });
  }

  Future<void> _register() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _isLoading = true);

    final provider = ref.read(authStateProvider.notifier);
    final username = _usernameController.text.trim();
    final email = _emailController.text.trim();

    try {
      await provider.checkAvailability(username, email);
      await provider.sendRegistrationOtp(email);
    } catch (e) {
      setState(() => _isLoading = false);
      _showError(e.toString());
      return;
    }

    setState(() => _isLoading = false);
    _showOtpDialog(email);
  }

  void _showError(String msg) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(msg),
        backgroundColor: AppColors.error,
        behavior: SnackBarBehavior.floating,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      ),
    );
  }

  void _showOtpDialog(String email) {
    final otpCtrl = TextEditingController();
    bool isVerifying = false;

    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          return AlertDialog(
            backgroundColor: Theme.of(context).brightness == Brightness.dark 
                ? AppColors.darkSurface 
                : AppColors.lightSurface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(20),
              side: BorderSide(color: Colors.white.withValues(alpha: 0.1)),
            ),
            title: const Text('Verify Email'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text('Enter the 6-digit code sent to $email', style: const TextStyle(color: AppColors.darkTextSecondary)),
                const SizedBox(height: 16),
                TextField(
                  controller: otpCtrl,
                  decoration: const InputDecoration(labelText: 'OTP Code'),
                  keyboardType: TextInputType.number,
                  maxLength: 6,
                ),
              ],
            ),
            actions: [
              TextButton(
                onPressed: isVerifying ? null : () => Navigator.pop(ctx),
                child: const Text('Cancel', style: TextStyle(color: Colors.white54)),
              ),
              GlassButton(
                label: 'Verify',
                icon: Icons.check_rounded,
                width: 120,
                isLoading: isVerifying,
                onPressed: () async {
                  if (otpCtrl.text.length != 6) return;
                  setDialogState(() => isVerifying = true);
                  
                  await ref.read(authStateProvider.notifier).register(
                    fullName: _fullNameController.text.trim(),
                    username: _usernameController.text.trim(),
                    email: _emailController.text.trim(),
                    password: _passwordController.text,
                    otp: otpCtrl.text.trim(),
                  );
                  
                  if (mounted) {
                    final authState = ref.read(authStateProvider).value;
                    if (authState?.error != null) {
                      setDialogState(() => isVerifying = false);
                      _showError(authState!.error!);
                    } else if (ctx.mounted) {
                      Navigator.pop(ctx);
                    }
                  }
                },
              ),
            ],
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: AnimatedGradientBackground(
        child: Stack(
          children: [
            const Positioned(top: -60, left: -80,
              child: GlowOrb(color: Color(0xFFFF6B9D), size: 280, opacity: 0.12)),
            const Positioned(bottom: -100, right: -80,
              child: GlowOrb(color: Color(0xFF9B7FE8), size: 300, opacity: 0.1)),

            Positioned(
              top: 12,
              right: 12,
              child: SafeArea(
                child: IconButton(
                  icon: const Icon(Icons.dns_rounded, color: Colors.white70),
                  tooltip: 'Server Connection',
                  onPressed: () => showServerConfigDialog(context),
                ),
              ),
            ),

            SafeArea(
              child: SingleChildScrollView(
                padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 24),
                child: Form(
                  key: _formKey,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      // Back button
                      IconButton(
                        onPressed: () => context.pop(),
                        icon: const Icon(Icons.arrow_back_ios_new_rounded),
                      ),

                      const SizedBox(height: 16),

                      Text(
                        'Create Account',
                        style: Theme.of(context).textTheme.headlineMedium?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ).animate().fadeIn().slideX(begin: -0.2),

                      const SizedBox(height: 4),
                      Text(
                        'Join ROSE and start your journey',
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          color: AppColors.darkTextSecondary,
                        ),
                      ).animate(delay: 100.ms).fadeIn(),

                      const SizedBox(height: 28),

                      GlassCard(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          children: [
                            _buildField(
                              id: 'reg_fullname',
                              controller: _fullNameController,
                              label: 'Full Name',
                              icon: Icons.badge_outlined,
                              validator: (v) {
                                final val = v?.trim() ?? '';
                                if (val.isEmpty) return 'Enter your full name';
                                if (val.length < 2) return 'Name is too short';
                                return null;
                              },
                            ),
                            const SizedBox(height: 14),
                            _buildField(
                              id: 'reg_username',
                              controller: _usernameController,
                              label: 'Username',
                              icon: Icons.alternate_email_rounded,
                              hint: 'Must be unique',
                              validator: (v) {
                                final val = v?.trim() ?? '';
                                if (val.isEmpty) return 'Required';
                                if (val.contains(' ')) return 'No spaces allowed';
                                if (val.length < 3) return 'Min 3 characters';
                                if (val.length > 30) return 'Max 30 characters';
                                if (!RegExp(r'^[A-Za-z0-9._\-]+$').hasMatch(val)) {
                                  return 'Only letters, numbers, . _ -';
                                }
                                return null;
                              },
                            ),
                            const SizedBox(height: 14),
                            _buildField(
                              id: 'reg_email',
                              controller: _emailController,
                              label: 'Email Address',
                              icon: Icons.mail_outline_rounded,
                              keyboardType: TextInputType.emailAddress,
                              validator: (v) {
                                final val = v?.trim() ?? '';
                                if (val.isEmpty) return 'Required';
                                if (!RegExp(r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$')
                                    .hasMatch(val)) {
                                  return 'Enter a valid email';
                                }
                                return null;
                              },
                            ),
                            const SizedBox(height: 14),
                            TextFormField(
                              key: const Key('reg_password'),
                              controller: _passwordController,
                              obscureText: _obscurePassword,
                              onChanged: _checkPasswordStrength,
                              decoration: InputDecoration(
                                labelText: 'Password',
                                prefixIcon: const Icon(Icons.lock_outline_rounded),
                                suffixIcon: IconButton(
                                  icon: Icon(_obscurePassword
                                      ? Icons.visibility_off_outlined
                                      : Icons.visibility_outlined),
                                  onPressed: () => setState(() => _obscurePassword = !_obscurePassword),
                                ),
                              ),
                              validator: (v) {
                                if (v == null || v.isEmpty) return 'Required';
                                if (v.length < 8) return 'Min 8 characters';
                                return null;
                              },
                            ),
                            if (_passwordStrength > 0)
                              Padding(
                                padding: const EdgeInsets.only(top: 10.0, left: 4, right: 4),
                                child: Row(
                                  children: [
                                    Expanded(
                                      child: LinearProgressIndicator(
                                        value: _passwordStrength,
                                        backgroundColor: Colors.white12,
                                        color: _passwordStrengthColor,
                                        borderRadius: BorderRadius.circular(4),
                                        minHeight: 4,
                                      ),
                                    ),
                                    const SizedBox(width: 10),
                                    Text(_passwordStrengthLabel,
                                      style: TextStyle(color: _passwordStrengthColor, fontSize: 12, fontWeight: FontWeight.w600)),
                                  ],
                                ),
                              ),
                            const SizedBox(height: 14),
                            TextFormField(
                              key: const Key('reg_confirm_password'),
                              controller: _confirmPasswordController,
                              obscureText: _obscureConfirm,
                              decoration: InputDecoration(
                                labelText: 'Confirm Password',
                                prefixIcon: const Icon(Icons.lock_outline_rounded),
                                suffixIcon: IconButton(
                                  icon: Icon(_obscureConfirm
                                      ? Icons.visibility_off_outlined
                                      : Icons.visibility_outlined),
                                  onPressed: () => setState(() => _obscureConfirm = !_obscureConfirm),
                                ),
                              ),
                              validator: (v) => v != _passwordController.text
                                  ? 'Passwords do not match' : null,
                            ),
                            const SizedBox(height: 24),
                            GlassButton(
                              label: 'Create Account',
                              icon: Icons.check_rounded,
                              width: double.infinity,
                              isLoading: _isLoading,
                              onPressed: _register,
                            ),
                          ],
                        ),
                      ).animate(delay: 200.ms).fadeIn(duration: 500.ms).slideY(begin: 0.3),

                      const SizedBox(height: 24),

                      Center(
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            Text('Already have an account? ',
                              style: Theme.of(context).textTheme.bodyMedium),
                            GestureDetector(
                              onTap: () => context.pop(),
                              child: ShaderMask(
                                shaderCallback: (bounds) =>
                                    AppColors.primaryGradient.createShader(bounds),
                                child: const Text('Sign In',
                                  style: TextStyle(color: Colors.white, fontWeight: FontWeight.w600)),
                              ),
                            ),
                          ],
                        ),
                      ).animate(delay: 400.ms).fadeIn(),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildField({
    required String id,
    required TextEditingController controller,
    required String label,
    required IconData icon,
    String? hint,
    TextInputType? keyboardType,
    String? Function(String?)? validator,
  }) {
    return TextFormField(
      key: Key(id),
      controller: controller,
      keyboardType: keyboardType,
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        prefixIcon: Icon(icon),
      ),
      validator: validator,
    );
  }
}

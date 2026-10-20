import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../core/theme/app_theme.dart';
import '../providers/auth_provider.dart';

class ForgotPasswordScreen extends ConsumerStatefulWidget {
  final bool asLoggedInChange;
  const ForgotPasswordScreen({super.key, this.asLoggedInChange = false});

  @override
  ConsumerState<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends ConsumerState<ForgotPasswordScreen> {
  final _emailController = TextEditingController();
  final _codeController = TextEditingController();
  final _newPasswordController = TextEditingController();
  final _confirmPasswordController = TextEditingController();
  final _formKey = GlobalKey<FormState>();
  final _resetFormKey = GlobalKey<FormState>();

  bool _isLoading = false;
  bool _obscurePassword = true;
  bool _obscureConfirm = true;
  bool _codeSent = false;
  bool _done = false;
  bool _isSending = false;

  @override
  void dispose() {
    _emailController.dispose();
    _codeController.dispose();
    _newPasswordController.dispose();
    _confirmPasswordController.dispose();
    super.dispose();
  }

  String _errorText(dynamic e) {
    final s = e.toString();
    if (s.contains('400')) return 'Invalid or expired code. Please try again.';
    if (s.contains('409')) return 'User already exists.';
    return 'Something went wrong. Please try again.';
  }

  void _showError(String msg) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(msg),
        backgroundColor: AppColors.error,
        behavior: SnackBarBehavior.floating,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      ),
    );
  }

  Future<void> _sendCode() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _isSending = true);
    try {
      await ref.read(authStateProvider.notifier).forgotPassword(
            _emailController.text.trim(),
          );
      if (mounted) {
        setState(() {
          _codeSent = true;
          _isSending = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() => _isSending = false);
        _showError(_errorText(e));
      }
    }
  }

  Future<void> _verifyAndReset() async {
    if (!_resetFormKey.currentState!.validate()) return;
    setState(() => _isLoading = true);
    try {
      final notifier = ref.read(authStateProvider.notifier);
      final email = _emailController.text.trim();
      final code = _codeController.text.trim();
      final newPassword = _newPasswordController.text;
      if (widget.asLoggedInChange) {
        await notifier.changePassword(email, code, newPassword);
      } else {
        await notifier.verifyOtp(email, code);
        await notifier.resetPassword(email, code, newPassword);
      }
      if (mounted) {
        setState(() {
          _isLoading = false;
          _done = true;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() => _isLoading = false);
        _showError(_errorText(e));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: AnimatedGradientBackground(
        child: Stack(
          children: [
            const Positioned(top: -80, right: -80,
              child: GlowOrb(color: Color(0xFF4ECDC4), size: 280, opacity: 0.12)),

            SafeArea(
              child: SingleChildScrollView(
                padding: const EdgeInsets.all(24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Align(
                      alignment: Alignment.centerLeft,
                      child: IconButton(
                        onPressed: () => _done
                            ? context.go('/auth/login')
                            : context.pop(),
                        icon: const Icon(Icons.arrow_back_ios_new_rounded),
                      ),
                    ),
                    const SizedBox(height: 16),

                    if (!_done && !_codeSent) ..._buildEmailStep(context)
                    else if (!_done && _codeSent) ..._buildCodeStep(context)
                    else ..._buildSuccessStep(context),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _buildEmailStep(BuildContext context) {
    return [
      Text('${widget.asLoggedInChange ? 'Change' : 'Reset'} Password',
        style: Theme.of(context).textTheme.headlineMedium
          ?.copyWith(fontWeight: FontWeight.w700))
        .animate().fadeIn().slideX(begin: -0.2),

      const SizedBox(height: 8),
      Text(widget.asLoggedInChange
          ? 'We will email a one-time code to verify it is you.'
          : 'Enter your email address and we\'ll send you a one-time code.',
        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
          color: AppColors.darkTextSecondary))
        .animate(delay: 100.ms).fadeIn(),

      const SizedBox(height: 32),

      Form(
        key: _formKey,
        child: GlassCard(
          padding: const EdgeInsets.all(24),
          child: Column(
            children: [
              TextFormField(
                key: const Key('forgot_email'),
                controller: _emailController,
                keyboardType: TextInputType.emailAddress,
                decoration: const InputDecoration(
                  labelText: 'Email Address',
                  prefixIcon: Icon(Icons.mail_outline_rounded),
                ),
                validator: (v) {
                  final val = (v ?? '').trim();
                  if (val.isEmpty) return 'Required';
                  if (!RegExp(
                          r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$')
                      .hasMatch(val)) {
                    return 'Enter a valid email';
                  }
                  return null;
                },
              ),
              const SizedBox(height: 24),
              GlassButton(
                label: 'Send Code',
                icon: Icons.send_rounded,
                width: double.infinity,
                isLoading: _isSending,
                onPressed: _sendCode,
              ),
            ],
          ),
        ),
      ).animate(delay: 200.ms).fadeIn().slideY(begin: 0.3),
    ];
  }

  List<Widget> _buildCodeStep(BuildContext context) {
    return [
      Text('Check your email',
        style: Theme.of(context).textTheme.headlineMedium
          ?.copyWith(fontWeight: FontWeight.w700))
        .animate().fadeIn(),

      const SizedBox(height: 8),
      Text('Enter the 6-digit code we sent to ${_emailController.text.trim()} '
          'and choose a new password.',
        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
          color: AppColors.darkTextSecondary))
        .animate(delay: 100.ms).fadeIn(),

      const SizedBox(height: 28),

      Form(
        key: _resetFormKey,
        child: GlassCard(
          padding: const EdgeInsets.all(24),
          child: Column(
            children: [
              TextFormField(
                key: const Key('reset_code'),
                controller: _codeController,
                keyboardType: TextInputType.number,
                maxLength: 6,
                decoration: const InputDecoration(
                  labelText: 'One-Time Code',
                  prefixIcon: Icon(Icons.pin_outlined),
                  counterText: '',
                ),
                validator: (v) {
                  final val = (v ?? '').trim();
                  if (val.length != 6) return 'Enter the 6-digit code';
                  return null;
                },
              ),
              const SizedBox(height: 14),
              TextFormField(
                key: const Key('reset_new_password'),
                controller: _newPasswordController,
                obscureText: _obscurePassword,
                decoration: InputDecoration(
                  labelText: 'New Password',
                  prefixIcon: const Icon(Icons.lock_outline_rounded),
                  suffixIcon: IconButton(
                    icon: Icon(_obscurePassword
                        ? Icons.visibility_off_outlined
                        : Icons.visibility_outlined),
                    onPressed: () =>
                        setState(() => _obscurePassword = !_obscurePassword),
                  ),
                ),
                validator: (v) {
                  if (v == null || v.isEmpty) return 'Required';
                  if (v.length < 8) return 'Min 8 characters';
                  return null;
                },
              ),
              const SizedBox(height: 14),
              TextFormField(
                key: const Key('reset_confirm_password'),
                controller: _confirmPasswordController,
                obscureText: _obscureConfirm,
                decoration: InputDecoration(
                  labelText: 'Confirm New Password',
                  prefixIcon: const Icon(Icons.lock_outline_rounded),
                  suffixIcon: IconButton(
                    icon: Icon(_obscureConfirm
                        ? Icons.visibility_off_outlined
                        : Icons.visibility_outlined),
                    onPressed: () =>
                        setState(() => _obscureConfirm = !_obscureConfirm),
                  ),
                ),
                validator: (v) => v != _newPasswordController.text
                    ? 'Passwords do not match'
                    : null,
              ),
              const SizedBox(height: 24),
              GlassButton(
                label: widget.asLoggedInChange ? 'Change Password' : 'Reset Password',
                icon: Icons.check_rounded,
                width: double.infinity,
                isLoading: _isLoading,
                onPressed: _verifyAndReset,
              ),
            ],
          ),
        ),
      ).animate(delay: 200.ms).fadeIn().slideY(begin: 0.3),
    ];
  }

  List<Widget> _buildSuccessStep(BuildContext context) {
    return [
      Center(
        child: Column(
          children: [
            const SizedBox(height: 60),
            Container(
              width: 100,
              height: 100,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: AppColors.success.withValues(alpha: 0.15),
                border: Border.all(color: AppColors.success, width: 2),
              ),
              child: const Icon(Icons.check_rounded,
                color: AppColors.success, size: 48),
            ).animate().scale(curve: Curves.elasticOut, duration: 600.ms),
            const SizedBox(height: 32),
            Text('Password Updated!',
              style: Theme.of(context).textTheme.headlineSmall
                ?.copyWith(fontWeight: FontWeight.w700))
              .animate(delay: 200.ms).fadeIn(),
            const SizedBox(height: 12),
            Text(
              widget.asLoggedInChange
                  ? 'Your password has been changed successfully.'
                  : 'Your password has been reset. You can now log in with the new password.',
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: AppColors.darkTextSecondary),
            ).animate(delay: 300.ms).fadeIn(),
            const SizedBox(height: 40),
            GlassButton(
              label: widget.asLoggedInChange ? 'Back to Settings' : 'Back to Login',
              width: double.infinity,
              onPressed: () => widget.asLoggedInChange
                  ? context.go('/settings')
                  : context.go('/auth/login'),
            ).animate(delay: 400.ms).fadeIn(),
          ],
        ),
      ),
    ];
  }
}

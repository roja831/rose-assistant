import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/server_config_dialog.dart';
import '../../../core/theme/app_theme.dart';
import '../providers/auth_provider.dart';

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _identifierController = TextEditingController();
  final _passwordController = TextEditingController();
  bool _obscurePassword = true;
  bool _isLoading = false;

  // Treat the identifier as an email whenever it contains "@" OR a dot+TLD,
  // otherwise it is a username. This avoids the regex rejecting valid usernames
  // that happen to look like email-like text (e.g. "joe.doe") when the user
  // actually meant their username.
  static final _emailRe = RegExp(
      r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$');
  static final _usernameRe = RegExp(r'^[A-Za-z0-9._\-]{3,30}$');

  @override
  void dispose() {
    _identifierController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  Future<void> _login() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _isLoading = true);

    await ref.read(authStateProvider.notifier).login(
      identifier: _identifierController.text.trim(),
      password: _passwordController.text,
    );

    if (mounted) {
      final state = ref.read(authStateProvider).value;
      if (state?.error != null) {
        setState(() => _isLoading = false);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(state!.error!),
            backgroundColor: AppColors.error,
            behavior: SnackBarBehavior.floating,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          ),
        );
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
              child: GlowOrb(color: Color(0xFF9B7FE8), size: 300)),
            const Positioned(bottom: -100, left: -80,
              child: GlowOrb(color: Color(0xFF5B8DEF), size: 280, opacity: 0.1)),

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
              child: Center(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 32),
                  child: Form(
                    key: _formKey,
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.center,
                      children: [
                      const SizedBox(height: 40),

                      // Logo
                      Center(
                        child: Container(
                          width: 80,
                          height: 80,
                          decoration: const BoxDecoration(
                            shape: BoxShape.circle,
                            gradient: AppColors.roseGradient,
                          ),
                          child: const Icon(Icons.auto_awesome, size: 36, color: Colors.white),
                        ).animate().scale(duration: 600.ms, curve: Curves.elasticOut),
                      ),

                      const SizedBox(height: 32),

                      // Welcome text
                      Text(
                        'Welcome back',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.headlineMedium?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ).animate(delay: 100.ms).fadeIn().slideY(begin: 0.2),

                      const SizedBox(height: 4),
                      Text(
                        'Sign in to continue with ROSE',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          color: Theme.of(context).brightness == Brightness.dark
                              ? AppColors.darkTextSecondary
                              : AppColors.lightTextSecondary,
                        ),
                      ).animate(delay: 200.ms).fadeIn().slideY(begin: 0.2),

                      const SizedBox(height: 40),

                      // Form card
                      GlassCard(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            // Identifier field
                            TextFormField(
                              key: const Key('login_identifier'),
                              controller: _identifierController,
                              keyboardType: TextInputType.emailAddress,
                              textCapitalization: TextCapitalization.none,
                              autocorrect: false,
                              decoration: const InputDecoration(
                                labelText: 'Email or Username',
                                prefixIcon: Icon(Icons.person_outline_rounded),
                              ),
                              validator: (v) {
                                final val = v?.trim() ?? '';
                                if (val.isEmpty) return 'Required';
                                if (val.length < 3) return 'Must be at least 3 characters';
                                // Treat as email only if it actually has "@".
                                final isEmail = val.contains('@');
                                final ok = isEmail
                                    ? _emailRe.hasMatch(val)
                                    : _usernameRe.hasMatch(val);
                                if (!ok) {
                                  return isEmail
                                      ? 'Enter a valid email address'
                                      : 'Enter a valid username (letters, numbers, . _ -)';
                                }
                                return null;
                              },
                            ),

                            const SizedBox(height: 16),

                            // Password field
                            TextFormField(
                              key: const Key('login_password'),
                              controller: _passwordController,
                              obscureText: _obscurePassword,
                              decoration: InputDecoration(
                                labelText: 'Password',
                                prefixIcon: const Icon(Icons.lock_outline_rounded),
                                suffixIcon: IconButton(
                                  icon: Icon(_obscurePassword
                                      ? Icons.visibility_off_outlined
                                      : Icons.visibility_outlined),
                                  onPressed: () => setState(
                                      () => _obscurePassword = !_obscurePassword),
                                ),
                              ),
                              validator: (v) {
                                if (v == null || v.isEmpty) return 'Required';
                                if (v.length < 8) {
                                  return 'Password must be at least 8 characters';
                                }
                                return null;
                              },
                              onFieldSubmitted: (_) => _login(),
                            ),

                            const SizedBox(height: 8),

                            // Forgot password
                            Align(
                              alignment: Alignment.centerRight,
                              child: TextButton(
                                onPressed: () => context.push('/auth/forgot-password'),
                                child: const Text(
                                  'Forgot Password?',
                                  style: TextStyle(color: AppColors.rosePurple),
                                ),
                              ),
                            ),

                            const SizedBox(height: 8),

                            // Login button
                            GlassButton(
                              label: 'Sign In',
                              icon: Icons.arrow_forward_rounded,
                              width: double.infinity,
                              isLoading: _isLoading,
                              onPressed: _login,
                            ),
                          ],
                        ),
                      ).animate(delay: 300.ms).fadeIn(duration: 500.ms).slideY(begin: 0.3),

                      const SizedBox(height: 32),

                      // Register link
                      Center(
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            Text(
                              "Don't have an account? ",
                              style: Theme.of(context).textTheme.bodyMedium,
                            ),
                            GestureDetector(
                              onTap: () => context.push('/auth/register'),
                              child: ShaderMask(
                                shaderCallback: (bounds) =>
                                    AppColors.primaryGradient.createShader(bounds),
                                child: const Text(
                                  'Create Account',
                                  style: TextStyle(
                                    color: Colors.white,
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ).animate(delay: 500.ms).fadeIn(),
                    ],
                  ),
                ),
              ),
            ),
            ),
          ],
        ),
      ),
    );
  }
}

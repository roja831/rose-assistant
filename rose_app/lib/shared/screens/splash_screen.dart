import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../features/auth/providers/auth_provider.dart';
import '../widgets/glass_widgets.dart';

class SplashScreen extends ConsumerStatefulWidget {
  const SplashScreen({super.key});

  @override
  ConsumerState<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends ConsumerState<SplashScreen>
    with SingleTickerProviderStateMixin {
  late AnimationController _pulseController;

  @override
  void initState() {
    super.initState();
    _pulseController = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 2),
    )..repeat(reverse: true);

    Future.delayed(const Duration(milliseconds: 2800), () {
      if (mounted) _navigate();
    });
  }

  void _navigate() {
    if (!mounted) return;
    
    final authState = ref.read(authStateProvider);
    authState.when(
      data: (state) {
        if (state.isLoggedIn && state.isOnboarded) {
          context.go('/chat');
        } else if (state.isLoggedIn && !state.isOnboarded) {
          context.go('/onboarding/preferences');
        } else {
          context.go('/auth/login');
        }
      },
      loading: () => Future.delayed(const Duration(milliseconds: 500), _navigate),
      error: (_, __) => context.go('/auth/login'),
    );
  }

  @override
  void dispose() {
    _pulseController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: AnimatedGradientBackground(
        child: Stack(
          children: [
            // Ambient orbs
            const Positioned(top: -100, right: -100,
              child: GlowOrb(color: Color(0xFF9B7FE8), size: 400)),
            const Positioned(bottom: -150, left: -100,
              child: GlowOrb(color: Color(0xFF5B8DEF), size: 350, opacity: 0.12)),
            const Positioned(top: 200, left: -50,
              child: GlowOrb(color: Color(0xFFFF6B9D), size: 200, opacity: 0.08)),

            Center(
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  // ROSE logo orb
                  AnimatedBuilder(
                    animation: _pulseController,
                    builder: (context, child) {
                      return Container(
                        width: 120,
                        height: 120,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          gradient: const RadialGradient(
                            colors: [Color(0xFFFF6B9D), Color(0xFF9B7FE8)],
                          ),
                          boxShadow: [
                            BoxShadow(
                              color: const Color(0xFF9B7FE8).withValues(alpha: 
                                  0.4 + _pulseController.value * 0.3),
                              blurRadius: 40 + _pulseController.value * 20,
                              spreadRadius: 5 + _pulseController.value * 10,
                            ),
                          ],
                        ),
                        child: const Center(
                          child: Icon(Icons.auto_awesome, size: 48, color: Colors.white),
                        ),
                      );
                    },
                  ).animate().scale(
                    begin: const Offset(0, 0),
                    end: const Offset(1, 1),
                    duration: 800.ms,
                    curve: Curves.elasticOut,
                  ),

                  const SizedBox(height: 32),

                  // Title
                  ShaderMask(
                    shaderCallback: (bounds) => const LinearGradient(
                      colors: [Color(0xFFFF6B9D), Color(0xFF9B7FE8), Color(0xFF5B8DEF)],
                    ).createShader(bounds),
                    child: const Text(
                      'ROSE',
                      style: TextStyle(
                        fontSize: 52,
                        fontWeight: FontWeight.w800,
                        color: Colors.white,
                        letterSpacing: 12,
                      ),
                    ),
                  ).animate(delay: 400.ms).fadeIn(duration: 600.ms).slideY(
                    begin: 0.3, end: 0, duration: 600.ms, curve: Curves.easeOut),

                  const SizedBox(height: 8),

                  Text(
                    'Your Personal AI Assistant',
                    style: TextStyle(
                      fontSize: 14,
                      color: Colors.white.withValues(alpha: 0.6),
                      letterSpacing: 2,
                      fontWeight: FontWeight.w400,
                    ),
                  ).animate(delay: 700.ms).fadeIn(duration: 500.ms),

                  const SizedBox(height: 80),

                  // Loading dots
                  Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: List.generate(3, (i) {
                      return Container(
                        margin: const EdgeInsets.symmetric(horizontal: 4),
                        width: 6,
                        height: 6,
                        decoration: const BoxDecoration(
                          color: Colors.white38,
                          shape: BoxShape.circle,
                        ),
                      ).animate(delay: (900 + i * 150).ms)
                          .fadeIn()
                          .then()
                          .fadeOut(duration: 600.ms)
                          .then()
                          .fadeIn(duration: 600.ms);
                    }),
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

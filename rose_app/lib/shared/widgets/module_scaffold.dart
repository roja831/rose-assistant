/// Shared base module screen used by all 10 secondary modules.
/// Each module imports this and customizes title, icon, color, and content.
library;

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import '../widgets/glass_widgets.dart';

class ModuleScaffold extends StatelessWidget {
  final String title;
  final IconData icon;
  final Color accentColor;
  final List<Widget> children;
  final Widget? fab;
  final List<Widget>? actions;

  const ModuleScaffold({
    super.key,
    required this.title,
    required this.icon,
    required this.accentColor,
    required this.children,
    this.fab,
    this.actions,
  });

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: fab,
      body: AnimatedGradientBackground(
        child: Stack(
          children: [
            Positioned(
              top: -60, right: -40,
              child: GlowOrb(color: accentColor, size: 200, opacity: 0.12)),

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
                        Container(
                          width: 36,
                          height: 36,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: accentColor.withValues(alpha: 0.15),
                          ),
                          child: Icon(icon, color: accentColor, size: 18),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Text(title,
                            style: Theme.of(context).textTheme.headlineSmall
                              ?.copyWith(fontWeight: FontWeight.w700),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        if (actions != null && actions!.isNotEmpty) const SizedBox(width: 8),
                        ...?actions,
                      ],
                    ),
                  ),
                  Expanded(
                    child: ListView(
                      padding: const EdgeInsets.fromLTRB(16, 0, 16, 100),
                      children: children,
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

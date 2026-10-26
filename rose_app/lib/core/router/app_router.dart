import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../features/auth/screens/login_screen.dart';
import '../../features/auth/screens/register_screen.dart';
import '../../features/auth/screens/forgot_password_screen.dart';
import '../../features/auth/providers/auth_provider.dart';
import '../../features/auth/models/user_model.dart';
import '../../features/onboarding/screens/preferences_screen.dart';
import '../../features/onboarding/screens/permissions_screen.dart';
import '../../features/chat/screens/chat_screen.dart';
import '../../features/voice_call/screens/voice_call_screen.dart';
import '../../features/memory/screens/memory_screen.dart';
import '../../features/timeline/screens/timeline_screen.dart';
import '../../features/medications/screens/medications_screen.dart';
import '../../features/expenses/screens/expenses_screen.dart';
import '../../features/shopping/screens/shopping_screen.dart';
import '../../features/inventory/screens/inventory_screen.dart';
import '../../features/calendar/screens/calendar_screen.dart';
import '../../features/bills/screens/bills_screen.dart';
import '../../features/news/screens/news_screen.dart';
import '../../features/reminders/screens/reminders_screen.dart';
import '../../features/contacts/screens/contacts_screen.dart';
import '../../features/settings/screens/settings_screen.dart';
import '../../features/hurry_mode/screens/hurry_mode_screen.dart';
import '../../features/call/screens/incoming_call_screen.dart';
import '../../features/call/screens/checklist_call_screen.dart';
import '../../features/gallery_search/screens/gallery_search_screen.dart';
import '../../features/email_assistant/screens/email_assistant_screen.dart';
import '../../features/youtube_learning/screens/youtube_learning_screen.dart';
import '../../shared/screens/splash_screen.dart';

class RouterNotifier extends ChangeNotifier {
  RouterNotifier(this.ref) {
    ref.listen<AsyncValue<AuthState>>(
      authStateProvider,
      (_, __) => notifyListeners(),
    );
  }
  final Ref ref;
}

final appRouterProvider = Provider<GoRouter>((ref) {
  final notifier = RouterNotifier(ref);
  
  return GoRouter(
    initialLocation: '/splash',
    refreshListenable: notifier,
    redirect: (context, state) {
      final authState = ref.read(authStateProvider);
      
      // If still loading initially, allow splash screen
      if (authState.isLoading && !authState.hasValue) {
        return '/splash';
      }

      final isLoggedIn = authState.value?.isLoggedIn ?? false;
      final isOnboarded = authState.value?.isOnboarded ?? false;
      final path = state.uri.path;

      if (path == '/splash' && (!authState.isLoading || authState.hasValue)) {
         if (!isLoggedIn) return '/auth/login';
         if (!isOnboarded) return '/onboarding/preferences';
         return '/chat';
      }

      if (!isLoggedIn) {
        if (path.startsWith('/auth')) return null;
        return '/auth/login';
      }

      if (!isOnboarded && !path.startsWith('/onboarding')) {
        return '/onboarding/preferences';
      }

      if (isLoggedIn && path.startsWith('/auth') && path != '/auth/change-password') return '/chat';

      return null;
    },
    routes: [
      GoRoute(path: '/splash', builder: (_, __) => const SplashScreen()),

      // Auth routes
      GoRoute(path: '/auth/login', builder: (_, __) => const LoginScreen()),
      GoRoute(path: '/auth/register', builder: (_, __) => const RegisterScreen()),
      GoRoute(path: '/auth/forgot-password', builder: (_, state) => ForgotPasswordScreen(
        asLoggedInChange: state.uri.queryParameters['from'] == 'settings',
      )),
      GoRoute(path: '/auth/change-password', builder: (_, __) => const ForgotPasswordScreen(asLoggedInChange: true)),

      // Onboarding routes
      GoRoute(path: '/onboarding/preferences', builder: (_, __) => const PreferencesScreen()),
      GoRoute(path: '/onboarding/permissions', builder: (_, __) => const PermissionsScreen()),

      // Main shell
      GoRoute(
        path: '/chat',
        builder: (context, state) {
          final extra = state.extra as Map<String, dynamic>?;
          final trigger = extra?['trigger'] as String?;
          final String? initialMessage0 = extra?['initialMessage'] as String?;
          final String? initialMessage = trigger == 'daily_checkin'
              ? 'Start my daily check-in!'
              : initialMessage0;
          return ChatScreen(
            conversationId: 'main',
            initialMessage: initialMessage,
          );
        },
      ),
      GoRoute(
        path: '/chat/:conversationId',
        builder: (_, state) => ChatScreen(
          conversationId: state.pathParameters['conversationId']!,
        ),
      ),

      // Interactive Checklist Call (Check-in or Reminder)
      GoRoute(
        path: '/call/checklist',
        builder: (_, state) {
          final extra = state.extra as Map<String, dynamic>?;
          return ChecklistCallScreen(
            callType: extra?['call_type'] as String? ?? 'check_in',
            title: extra?['title'] as String? ?? 'ROSE Daily Check-in',
            itemId: extra?['item_id'] as String?,
          );
        },
      ),

      // Voice call
      GoRoute(
        path: '/call/:conversationId',
        builder: (_, state) {
          final extra = state.extra as Map<String, dynamic>?;
          final isBriefing = extra?['briefing'] == true;
          return VoiceCallScreen(
            conversationId: state.pathParameters['conversationId']!,
            briefing: isBriefing,
          );
        },
      ),
      GoRoute(
        path: '/incoming',
        builder: (_, state) {
          final extra = state.extra as Map<String, dynamic>?;
          return IncomingCallScreen(
            title: extra?['title'] as String? ?? 'ROSE Reminder',
            isBriefing: extra?['briefing'] == true,
            callType: extra?['call_type'] as String? ??
                (extra?['briefing'] == true ? 'check_in' : 'reminder'),
            itemId: extra?['item_id'] as String?,
          );
        },
      ),

      // Modules
      GoRoute(path: '/memory', builder: (_, __) => const MemoryScreen()),
      GoRoute(path: '/timeline', builder: (_, __) => const TimelineScreen()),
      GoRoute(path: '/medications', builder: (_, __) => const MedicationsScreen()),
      GoRoute(path: '/expenses', builder: (_, __) => const ExpensesScreen()),
      GoRoute(path: '/shopping', builder: (_, __) => const ShoppingScreen()),
      GoRoute(path: '/inventory', builder: (_, __) => const InventoryScreen()),
      GoRoute(path: '/calendar', builder: (_, __) => const CalendarScreen()),
      GoRoute(path: '/bills', builder: (_, __) => const BillsScreen()),
      GoRoute(path: '/news', builder: (_, __) => const NewsScreen()),
      GoRoute(path: '/reminders', builder: (_, __) => const RemindersScreen()),
      GoRoute(path: '/contacts', builder: (_, __) => const ContactsScreen()),
      GoRoute(path: '/hurry', builder: (_, __) => const HurryModeScreen()),
      GoRoute(path: '/gallery-search', builder: (_, __) => const GallerySearchScreen()),
      GoRoute(path: '/email-assistant', builder: (_, __) => const EmailAssistantScreen()),
      GoRoute(path: '/youtube-learning', builder: (_, __) => const YouTubeLearningScreen()),
      GoRoute(path: '/settings', builder: (_, __) => const SettingsScreen()),
    ],
    errorBuilder: (context, state) => Scaffold(
      body: Center(child: Text('Page not found: ${state.uri}')),
    ),
  );
});

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../features/auth/providers/auth_provider.dart';
import '../../core/services/wake_word_service.dart';
import '../../core/services/notification_service.dart';
import '../../core/utils/debug_logger.dart';
import '../../core/router/app_router.dart';
import '../providers/wake_word_provider.dart';

final wakeWordServiceProvider = Provider<WakeWordService>((ref) {
  final service = WakeWordService();
  ref.onDispose(() => service.dispose());
  return service;
});

/// The wake-word ("hey Rose") feature is RETIRED.
///
/// ROSE is opened by the user (tap, or the in-app mic), never by a spoken
/// phrase, so the app must not hold the microphone open listening for one.
/// Kept as a single explicit flag: flip it to re-enable the whole feature.
const bool kWakeWordFeatureEnabled = false;

class WakeWordWrapper extends ConsumerStatefulWidget {
  final Widget child;
  const WakeWordWrapper({super.key, required this.child});

  @override
  ConsumerState<WakeWordWrapper> createState() => _WakeWordWrapperState();
}

class _WakeWordWrapperState extends ConsumerState<WakeWordWrapper> with WidgetsBindingObserver {
  bool _notificationShown = false;
  bool _serviceInitialized = false;

  NotificationService get _notificationService => NotificationService();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _notificationService.hideWakeWordActive();
    super.dispose();
  }

  bool _isAuthPage(String path) {
    return path.startsWith('/auth') || path == '/splash' || path == '/';
  }

  String _currentPath() {
    try {
      return ref.read(appRouterProvider)
          .routerDelegate
          .currentConfiguration
          .last
          .matchedLocation;
    } catch (_) {
      return '/';
    }
  }

  bool _shouldListenForWakeWord() {
    return false; // Temporarily disabled as per user request
    
    // final user = ref.read(currentUserProvider);
    // final wakeEnabled = user?.wakeWordEnabled ?? false;
    // final wakeAllowed = ref.read(wakeWordAllowedProvider);
    // final callActive = ref.read(callActiveProvider);
    // final authState = ref.read(authStateProvider);
    // final isLoggedIn = authState.value?.isLoggedIn ?? false;
    // 
    // return isLoggedIn && wakeEnabled && wakeAllowed && !callActive;
  }

  Future<void> _updateNotification() async {
    final shouldListen = _shouldListenForWakeWord();
    if (shouldListen && !_notificationShown) {
      await _notificationService.showWakeWordActive();
      _notificationShown = true;
    } else if (!shouldListen && _notificationShown) {
      await _notificationService.hideWakeWordActive();
      _notificationShown = false;
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!mounted) return;
    
        final service = ref.read(wakeWordServiceProvider);
    final currentPath = _currentPath();
    
    if (state == AppLifecycleState.resumed) {
      log.wrp('AppLifecycleState.resumed — path=$currentPath');
      if (_isAuthPage(currentPath)) {
        log.wrp('On auth page, not starting wake word');
        return;
      }
      if (_shouldListenForWakeWord() && !service.isListening) {
        log.wrp('App resumed → starting wake word (mic ON)');
        service.startListening();
        _updateNotification();
      }
    } else if (state == AppLifecycleState.paused || state == AppLifecycleState.inactive) {
      log.wrp('AppLifecycleState.$state → stopping wake word (mic OFF)');
      service.stopListening();
      _notificationService.hideWakeWordActive();
      _notificationShown = false;
    }
  }

  Future<void> _initWakeWordService() async {
    if (_serviceInitialized) return;
    _serviceInitialized = true;
    
    final service = ref.read(wakeWordServiceProvider);
    final currentPath = _currentPath();
    
    if (_isAuthPage(currentPath)) {
      log.wrp('On auth page ($currentPath), skipping wake word init');
      return;
    }
    
    final user = ref.read(currentUserProvider);
    if (user == null) {
      log.wrp('No user logged in, skipping wake word init');
      return;
    }

    final wakeWord = user.wakeWord;
    final wakeEnabled = kWakeWordFeatureEnabled && user.wakeWordEnabled;
    
    log.wrp('Initializing wake word — wakeWord="$wakeWord", wakeEnabled=$wakeEnabled');

    if (!wakeEnabled) {
      log.wrp('Wake word disabled, not starting');
      return;
    }

    service.setWakeWord(wakeWord);
    service.setCallback(_onWakeWordDetected);

    await service.init();
    
    if (!mounted) return;
    
    if (_shouldListenForWakeWord() && !service.isListening) {
      log.wrp('Starting wake word (mic ON)');
      await service.startListening();
      _updateNotification();
    }
  }

  void _onWakeWordDetected(String wakeWord) {
    log.wrp('WAKE WORD DETECTED: "$wakeWord"');
    if (!mounted) return;
    
    final currentPath = _currentPath();
    if (_isAuthPage(currentPath)) {
      log.wrp('On auth page, ignoring wake word');
      return;
    }
    
    if (!ref.read(wakeWordAllowedProvider)) {
      log.wrp('Wake word detected but wakeWordAllowed=false — ignoring');
      return;
    }
    if (ref.read(callActiveProvider)) {
      log.wrp('Wake word detected but callActive=true — ignoring');
      return;
    }

    log.wrp('Opening voice call screen');
    ref.read(wakeWordAllowedProvider.notifier).state = false;
    ref.read(callActiveProvider.notifier).state = true;
    _notificationService.hideWakeWordActive();
    _notificationShown = false;
    context.push('/call/main');
  }

  @override
  Widget build(BuildContext context) {
    final currentPath = _currentPath();
    
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _initWakeWordService();
    });

    ref.listen<bool>(wakeWordAllowedProvider, (previous, next) {
      log.wrp('wakeWordAllowed changed: $previous → $next');
      final service = ref.read(wakeWordServiceProvider);
      if (_isAuthPage(currentPath)) {
        log.wrp('On auth page, ignoring wakeWordAllowed change');
        return;
      }
      if (next && !ref.read(callActiveProvider)) {
        final user = ref.read(currentUserProvider);
        final wakeEnabled = kWakeWordFeatureEnabled &&
            (user?.wakeWordEnabled ?? false);
        if (wakeEnabled && !service.isListening) {
          log.wrp('wakeWordAllowed=true → starting wake word (mic ON)');
          service.startListening();
          _updateNotification();
        }
      } else {
        log.wrp('wakeWordAllowed=$next → stopping wake word (mic OFF)');
        service.stopListening();
        _notificationService.hideWakeWordActive();
        _notificationShown = false;
      }
    });

    ref.listen<bool>(callActiveProvider, (previous, next) {
      log.wrp('callActive changed: $previous → $next');
      final service = ref.read(wakeWordServiceProvider);
      if (next) {
        log.wrp('callActive=true → stopping wake word (mic OFF, call owns mic)');
        service.stopListening();
        _notificationService.hideWakeWordActive();
        _notificationShown = false;
      } else if (ref.read(wakeWordAllowedProvider)) {
        final user = ref.read(currentUserProvider);
        final wakeEnabled = kWakeWordFeatureEnabled &&
            (user?.wakeWordEnabled ?? false);
        if (wakeEnabled && !service.isListening) {
          log.wrp('callActive=false, wakeWordAllowed=true → restarting wake word (mic ON)');
          service.startListening();
          _updateNotification();
        }
      }
    });

    return widget.child;
  }
}

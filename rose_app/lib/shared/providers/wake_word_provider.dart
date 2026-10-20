import 'package:flutter_riverpod/flutter_riverpod.dart';

// State is true if wake word wrapper is allowed to listen.
// Set to false when chat dictation or voice calls need the microphone.
final wakeWordAllowedProvider = StateProvider<bool>((ref) => true);

// True while a voice call (or any full-mic session) is active.
// The WakeWordWrapper consults this as a hard gate so the shared microphone
// is never stolen back for wake-word listening mid-call.
final callActiveProvider = StateProvider<bool>((ref) => false);

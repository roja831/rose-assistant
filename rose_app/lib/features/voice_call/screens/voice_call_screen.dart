// ─────────────────────────────────────────────────────────────────────────────
// ROSE Full-Duplex Voice Call
//
// The call is ONE continuous microphone stream. We never do a naive
//   listen → wait → reply → listen
// loop. Instead the mic is open the whole time and a VAD state-machine drives
// three independent concerns:
//
//   ASSISTANT TURN:  user speaking → endpoint detected (instant) → audio sent
//                    to /api/voice/stream-turn → SSE tokens → sentence-queued
//                    TTS. No artificial delay between the user stopping and
//                    ROSE starting to speak.
//
//   INTERRUPTION:    while ROSE speaks the mic keeps running. If REAL speech
//                    energy persists for ~180 ms the AI is stopped instantly,
//                    its queue flushed, the in-flight LLM turn invalidated, and
//                    the user's new request is captured. ROSE then responds to
//                    the LATEST request.
//
//   ECHO PROTECTION: (1) the recording is AEC/NS/AGC-processed on-device
//                    (Android audio path + `record` echoCancel),
//                    (2) TTS defaults to the earpiece,
//                    (3) a 400 ms tail-guard ignores the AI voice decaying in
//                    the room, and
//                    (4) a text-level filter drops any capture that mostly
//                    re-says what ROSE just said.
// ─────────────────────────────────────────────────────────────────────────────
import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';
import 'dart:ui';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:go_router/go_router.dart';
import 'package:flutter_callkit_incoming/flutter_callkit_incoming.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:record/record.dart';

import '../../../core/constants/app_constants.dart';
import '../../../core/network/api_service.dart';
import '../../../core/services/voice_call_service.dart';
import '../../../core/utils/debug_logger.dart';
import '../../../shared/providers/wake_word_provider.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../auth/providers/auth_provider.dart';
import '../widgets/camera_vision_panel.dart';

/// Lifecycle of the call.
///
/// ```text
/// userSpeaking ──► processing ──► aiSpeaking ──┐
///      ▲                           │           │ user talks over ROSE
///      └─────────(barge-in)────────┴───────────┘
/// ```
enum VoiceCallPhase {
  idle,
  connecting,
  listening,
  userSpeaking,
  processing,
  aiSpeaking,
}

/// One finished line of the call transcript. The USER's words and the AI's
/// words live in the same ordered list but are labelled, so the AI output
/// can never be mistaken for a user command (transcript ownership).
class _CallSegment {
  final bool isUser;
  final String text;
  const _CallSegment({required this.isUser, required this.text});
}

class VoiceCallScreen extends ConsumerStatefulWidget {
  final String conversationId;
  final bool briefing;
  const VoiceCallScreen({
    super.key,
    required this.conversationId,
    this.briefing = false,
  });

  @override
  ConsumerState<VoiceCallScreen> createState() => _VoiceCallScreenState();
}

class _VoiceCallScreenState extends ConsumerState<VoiceCallScreen>
    with TickerProviderStateMixin {
  // ── Audio objects ──────────────────────────────────────────────────────────
  final _tts = FlutterTts();
  final _recorder = AudioRecorder();
  final _audioChannel = const MethodChannel('rose/audio');
  StreamSubscription<Uint8List>? _micSub;

  // ── Call state ─────────────────────────────────────────────────────────────
  VoiceCallPhase _phase = VoiceCallPhase.idle;
  bool _callEnded = false;
  bool _isMuted = false;
  bool _isSpeaker = false;
  bool _isVisionActive = false;
  String? _latestCameraFrame;
  StreamSubscription<dynamic>? _cameraStreamSub;
  Map<String, dynamic>? _ocrData;
  Duration _callDuration = Duration.zero;
  Timer? _callDurationTimer;

  // Transcript ownership: user text and AI text never share a single "heard
  // speech" channel. `_segments` is the call history shown in the UI.
  final List<_CallSegment> _segments = [];
  String _liveUserText = ''; // live/partial wording of what the USER is saying
  String _liveAiText = ''; // the reply ROSE is currently streaming

  // ── Turn management ────────────────────────────────────────────────────────
  int _turn = 0; // bumped on every new user request; stale replies die with it
  CancelToken? _partialToken; // live partial STT (display only, never sent)
  CancelToken? _messageToken; // the streaming /stream-turn request
  bool _partialInFlight = false;
  int _partialCount = 0; // partials already sent for the current utterance
  DateTime _lastPartialAt = DateTime.now();

  // ── VAD / endpointing constants ────────────────────────────────────────────
  static const int _sampleRate = 16000;
  static const int _ringMaxBytes = _sampleRate * 2 * 10; // 10 s
  static const int _preSpeechBytes = _sampleRate * 2 * 400 ~/ 1000; // 400 ms
  static const Duration _silenceTimeout = Duration(milliseconds: 900); // wait ~900ms of silence before sending
  static const Duration _maxUtterance = Duration(seconds: 12);
  static const Duration _minSpeech = Duration(milliseconds: 350);
  static const Duration _bargeConfirm = Duration(milliseconds: 250);
  // NOTE: the effective confirmation window is _effectiveBargeConfirm below —
  // it is longer in speaker mode (350ms) so ROSE's own voice isn't mistaken
  // for a user interrupt. _bargeConfirm is kept as the earpiece-mode baseline.
  static const Duration _partialInterval = Duration(milliseconds: 800);
  static const int _maxPartialsPerUtterance = 4;
  static const double _speechStartThreshold = 0.009; // Naturally responsive at conversational distance
  static const double _speechContinueThreshold = 0.004; // Keeps listening across natural pauses

  // ── Echo-aware barge-in state ──────────────────────────────────────────────
  // A true user interruption starts from an ACTUAL quiet moment; ROSE's own
  // voice keeps the mic continuously loud. So we (a) gate confirmation on a
  // recent quiet window and (b) keep ROSE's in-progress reply "frozen" (not
  // committed) until STT verifies the captured speech wasn't ROSE's own echo.
  static const double _quietGateRms = 0.022;
  final List<double> _recentRms = [];
  DateTime _echoResumeAt = DateTime.fromMillisecondsSinceEpoch(0);
  bool _interruptPending = false;
  String? _interruptedSentence;
  String _currentTtsSentence = '';

  // Echo protection: speaker mode needs distinct tail guard and threshold
  // so the AI's own voice through the phone speaker is not captured as user speech.
  Duration get _effectiveTtsTailGuard => _isSpeaker
      ? const Duration(milliseconds: 700)
      : const Duration(milliseconds: 300);
  double get _effectiveInterruptThreshold => _isSpeaker ? 0.095 : 0.035;
  Duration get _effectiveBargeConfirm => _isSpeaker
      ? const Duration(milliseconds: 400)
      : _bargeConfirm;

  // ── Software mic gate ──────────────────────────────────────────────────────
  // (Removed) We used to drop PCM chunks here while TTS played.
  // Now we rely on Hardware AEC + `_detectInterrupt` logic so we can have 
  // true two-way barge-in.


  // ── Running VAD state ──────────────────────────────────────────────────────
  final List<Uint8List> _ring = [];
  int _ringBytes = 0;
  final BytesBuilder _utterance = BytesBuilder();
  int _utteranceBytes = 0;
  bool _userIsSpeaking = false;
  DateTime? _speechStart;
  DateTime? _silenceStart;

  // Barge-in: while ROSE speaks we accumulate a *tentative* capture. Only if
  // the energy stays high for `_bargeConfirm` is it a real interruption — this
  // is what stops ROSE from cancelling itself on its own echo.
  final BytesBuilder _tentative = BytesBuilder();
  DateTime? _candidateStart;
  int _candidateQuietChunks = 0;

  bool _processingActive = false;
  bool _ttsSpeaking = false;
  bool _bargeInRequested = false;
  final List<String> _ttsQueue = [];
  String _unspokenBuffer = '';
  DateTime? _ttsTailEndsAt;
  DateTime? _lastAiInterruptAt;
  String _spokenTail = ''; // recent text ROSE has actually spoken (echo filter)

  bool _introFetched = false;
  double _currentLevel = 0;

  // Live call-screen guard: if a wake-word trigger, the CallKit accept handler
  // and a button tap ever stack two `VoiceCallScreen`s, the second one must not
  // start its own microphone stream (it would double the /stream-turn calls).
  static int _openScreens = 0;

  late AnimationController _orb;
  final ScrollController _transcriptScroll = ScrollController();

// ── Lifecycle ──────────────────────────────────────────────────────────────

  @override
  void initState() {
    super.initState();
    log.mic('=== VOICE CALL SCREEN INIT ===');
    _orb =
        AnimationController(vsync: this, duration: const Duration(seconds: 3))
          ..repeat(reverse: true);

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      if (_openScreens > 0) {
        log.btn('Voice call screen already open — redirecting to chat');
        context.go('/chat');
        return;
      }
      _openScreens++;
      log.wrp(
          'callActiveProvider=false, wakeWordAllowed=false → voice call takes mic');
      ref.read(wakeWordAllowedProvider.notifier).state = false;
      ref.read(callActiveProvider.notifier).state = true;
      VoiceCallService().startCall();
      log.btn('Voice call STARTED — initializing...');
      _initializeCall();
    });
  }

  @override
  void dispose() {
    _openScreens = _openScreens > 0 ? _openScreens - 1 : 0;
    _callEnded = true;
    _ttsQueue.clear();
    _currentTtsSentence = '';
    _unspokenBuffer = '';
    try {
      _tts.stop();
    } catch (_) {}
    _endCall();
    _orb.dispose();
    _transcriptScroll.dispose();
    super.dispose();
  }

  // ── Call setup ─────────────────────────────────────────────────────────────

  Future<void> _initializeCall() async {
    log.sys('Voice call: _initializeCall() called');
    if (mounted) {
      setState(() => _phase = VoiceCallPhase.connecting);
      _notifyService();
    }

    final user = ref.read(currentUserProvider);
    final voiceSpeed = user?.voiceSpeed ?? 1.0;
    
    double rate = voiceSpeed * 0.5;
    log.tts('Setting TTS rate=$rate');
    await _tts.setSpeechRate(rate);
    await _tts.setVolume(1.0);
    
    if (user?.voiceId != null) {
      double pitch = 1.0;
      if (user!.voiceId == 'kokoro_en_us_2') {
        pitch = 1.3;
      }
      await _tts.setPitch(pitch);

      if (user.voiceId!.contains('en_gb') || user.voiceId!.contains('en_uk')) {
        await _tts.setLanguage('en-GB');
      } else if (user.voiceId!.contains('en_au')) {
        await _tts.setLanguage('en-AU');
      } else {
        await _tts.setLanguage('en-US');
      }
    } else {
      await _tts.setLanguage('en-US');
      await _tts.setPitch(1.0);
    }
    _tts.setStartHandler(() {
      log.tts('TTS start handler fired → phase=aiSpeaking');
      if (mounted) setState(() => _phase = VoiceCallPhase.aiSpeaking);
    });
    _tts.setCompletionHandler(_onSentenceDone);
    _tts.setCancelHandler(_onSentenceDone);
    _tts.setErrorHandler((e) {
      log.err('TTS error: $e');
      _onSentenceDone();
    });

    final status = await Permission.microphone.request();
    log.mic('Microphone permission status: $status');
    if (status != PermissionStatus.granted) {
      log.err('Microphone permission DENIED');
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Microphone permission required')));
      }
      _endCall();
      return;
    }

    log.mic('Setting speakerphone OFF (earpiece mode for echo cancellation)');
    await _setSpeakerphone(false);

    log.mic('Starting continuous mic stream (FULL-DUPLEX)...');
    final started = await _startMicStream();
    if (started && mounted) {
      log.sys('Mic stream started → phase=listening');
      setState(() {
        _phase = VoiceCallPhase.listening;
      });
      _notifyService();
      _startCallTimer();
      if (!_introFetched) {
        _introFetched = true;
        log.sys('Fetching and speaking call intro...');
        Future.delayed(const Duration(milliseconds: 700), _fetchAndSpeakIntro);
      }
    } else {
      log.err('Mic stream failed to start');
      _endCall();
    }
  }

  Future<void> _setSpeakerphone(bool enabled) async {
    try {
      await _audioChannel.invokeMethod('setSpeakerphone', {'enabled': enabled});
    } catch (_) {
      // Method channel not available (desktop/emulator) — ignore.
    }
  }

  // ── Microphone: one continuous FULL-DUPLEX stream (never paused) ───────────
  // AEC / NS / AGC are enabled on-device so the AI's own voice is cancelled by
  // the platform before our VAD ever sees it.

  Future<bool> _startMicStream() async {
    if (_micSub != null) return true;
    log.mic(
        '_startMicStream: starting PCM16 16kHz mono stream with AEC/NS/AGC...');
    try {
      final stream = await _recorder.startStream(
        const RecordConfig(
          encoder: AudioEncoder.pcm16bits,
          sampleRate: _sampleRate,
          numChannels: 1,
          autoGain: true,
          echoCancel: true,
          noiseSuppress: true,
        ),
      );
      _micSub = stream.listen(
        _onPcmChunk,
        onError: (Object e) => log.err('mic stream error: $e'),
        onDone: () => log.mic('mic stream closed'),
      );
      log.mic('Mic stream started successfully');
      return true;
    } catch (e) {
      log.err('Mic start failed: $e');
      return false;
    }
  }

  Future<void> _stopMicStream() async {
    log.mic('_stopMicStream: stopping mic stream');
    final sub = _micSub;
    _micSub = null;
    await sub?.cancel();
    try {
      if (await _recorder.isRecording()) {
        await _recorder.stop();
        log.mic('Recorder stopped');
      }
    } catch (_) {}
    log.mic('Mic stream fully stopped');
  }

// ── PCM VAD — runs on every chunk, 100 % of the call ─────────────────────────

  void _onPcmChunk(Uint8List data) {
    if (!mounted || _callEnded || _isMuted || data.isEmpty) return;

    // Rolling ring buffer (always maintained — barge-in needs the pre-speech bytes)
    _ring.add(data);
    _ringBytes += data.length;
    while (_ringBytes > _ringMaxBytes && _ring.isNotEmpty) {
      _ringBytes -= _ring.removeAt(0).length;
    }

    // ── Software mic gate ──
    // Historically, we dropped all VAD processing while ROSE was speaking to 
    // prevent her own voice from being detected. However, this entirely breaks
    // barge-in. We now rely on Hardware AEC + the text-level echo filter to 
    // reject false triggers, so VAD processing must remain active.
    // if (_micGated) return;

    final rms = _computeRms(data);
    _currentLevel = rms.clamp(0.0, 1.0);
    _trackRms(rms);
    final now = DateTime.now();

    if (_userIsSpeaking) {
      _utterance.add(data);
      _utteranceBytes += data.length;
      if (rms > _speechContinueThreshold) {
        _silenceStart = null;
      } else {
        _silenceStart ??= now;
        final dur = now.difference(_speechStart ?? now);
        if (now.difference(_silenceStart!) >= _silenceTimeout ||
            dur >= _maxUtterance) {
          log.vad(
              'VAD: silence timeout or max utterance → finalizing speech');
          _finalizeUserSpeech();
          return;
        }
      }
      _maybePartial();
      _refreshUi();
      return;
    }

    // VAD is ALWAYS active. Echo is handled inside _detectInterrupt.
    final aiBusy = _processingActive ||
        _ttsSpeaking ||
        _ttsQueue.isNotEmpty ||
        (now.isBefore(_ttsTailEndsAt ?? now));

    if (aiBusy) {
      _detectInterrupt(rms, data, now);
    } else if (rms > _speechStartThreshold) {
      log.vad(
          '[VAD] LISTENING: speech detected rms=$rms (thr=$_speechStartThreshold) → begin user utterance');
      _beginUserSpeech(data, now);
    }

    _refreshUi();
  }

  /// Throttled UI refresh: the PCM stream can deliver 30-50 chunks/second,
  /// which would rebuild the whole screen dozens of times per second. We only
  /// repaint at ~10 fps to keep the call smooth.
  DateTime _lastUiRefresh = DateTime.fromMillisecondsSinceEpoch(0);

  void _refreshUi() {
    final now = DateTime.now();
    if (now.difference(_lastUiRefresh) < const Duration(milliseconds: 100)) {
      return;
    }
    _lastUiRefresh = now;
    if (mounted) setState(() {});
  }

  /// Rolling RMS history (~1.3 s window). Used to prove a real interruption
  /// came from actual silence — ROSE's own voice never allows a quiet moment.
  void _trackRms(double rms) {
    _recentRms.add(rms);
    if (_recentRms.length > 16) _recentRms.removeAt(0);
  }

  double get _windowMinRms {
    if (_recentRms.isEmpty) return 1.0;
    var m = _recentRms.first;
    for (final r in _recentRms) {
      if (r < m) m = r;
    }
    return m;
  }

  /// Start capturing a legitimate (non-interrupt) utterance.
  void _beginUserSpeech(Uint8List data, DateTime now) {
    final pre = _prespeechBytes();
    _userIsSpeaking = true;
    _speechStart = now;
    _silenceStart = null;
    _utterance.clear();
    _utterance.add(pre);
    _utterance.add(data);
    _utteranceBytes = pre.length + data.length;
    _lastPartialAt = now;
    _partialCount = 0;
    _liveUserText = 'Listening...';
    log.vad('→ USER SPEAKING START (non-interrupt)');
    if (mounted) {
      setState(() => _phase = VoiceCallPhase.userSpeaking);
      _notifyService();
    }
  }

  /// While the AI is speaking, only a *sustained* loud signal is a real
  /// interruption. A decaying echo tail (2 quiet chunks) cancels the
  /// candidate and leaves ROSE talking.
  ///
  /// Three-stage gate (echo-aware):
  /// Stage 1 — candidate: RMS exceeds interrupt threshold → start timer.
  /// Stage 2 — quiet-proof: the mic must have been ACTUALLY quiet within the
  ///           last ~1.3 s. ROSE's own loud voice never gives a quiet moment,
  ///           so sustained loudness without prior silence = ROSE's echo → reject.
  /// Stage 3 — confirm: energy stayed above threshold for the effective
  ///           confirm window → tentative barge-in (still verified later by STT).
  void _detectInterrupt(double rms, Uint8List data, DateTime now) {
    final thr = _effectiveInterruptThreshold;
    final cooldown = now.isBefore(_echoResumeAt);
    if (cooldown) {
      if (_candidateStart != null) {
        _candidateStart = null;
        _tentative.clear();
        _candidateQuietChunks = 0;
      }
      return;
    }

    // Stage 1: loud enough to be a candidate
    if (rms > thr) {
      if (_candidateStart == null) {
        _candidateStart = now;
        _candidateQuietChunks = 0;
        _tentative.clear();
        log.vad(
            '[VAD] candidate START rms=$rms (thr=$thr, mode=${_isSpeaker ? "speaker" : "earpiece"})');
      }
      // Stage 3: confirm — sustained loud for the effective confirm window?
      if (now.difference(_candidateStart!) >= _effectiveBargeConfirm) {
        final dur = now.difference(_candidateStart!).inMilliseconds;
        // Echo-blip guard: while ROSE is ACTIVELY speaking, a burst that is
        // short (<600ms) AND never had an actual quiet moment in the recent
        // window is ROSE's own voice (the confirmed echoes in the logs are all
        // ~400ms blips with no prior silence). Such blips are rejected outright.
        // Genuine mid-sentence interjections are usually long enough or start
        // from a real pause, and commit/resume still verifies them.
        if (_ttsSpeaking &&
            _windowMinRms >= _quietGateRms &&
            dur < 600) {
          log.vad(
              '[VAD] candidate REJECTED dur=${dur}ms reason=ECHO_BLIP '
              'minRms=${_windowMinRms.toStringAsFixed(4)} (speaker echo, no quiet gap)');
          _candidateStart = null;
          _tentative.clear();
          _candidateQuietChunks = 0;
          return;
        }
        log.vad(
            '[VAD] candidate CONFIRMED rms=$rms dur=${dur}ms → BARGE-IN (pending STT verify)');
        _confirmInterrupt(data, now);
        return;
      }
      // Still accumulating loud chunks — keep adding to tentative
      _tentative.add(data);
    }
    // Quiet chunk — could be echo tail
    else if (_candidateStart != null) {
      _tentative.add(data);
      _candidateQuietChunks++;
      log.vad(
          '[VAD] candidate QUIET rms=$rms (thr=$thr) chunk=$_candidateQuietChunks → '
          '${_candidateQuietChunks >= 2 ? "ECHO (2 quiet)" : "waiting"}');
      if (_candidateQuietChunks >= 2) {
        final dur = now.difference(_candidateStart!).inMilliseconds;
        log.vad(
            '[VAD] candidate REJECTED dur=${dur}ms reason=ECHO_TAIL');
        _candidateStart = null;
        _tentative.clear();
        _candidateQuietChunks = 0;
      }
    }
  }

  /// USER WINS. Pause ROSE (recoverably), keep everything the user already
  /// said (including the 400 ms before our VAD confirmed). The interrupt is
  /// NOT committed yet — STT must verify the capture isn't ROSE's own echo.
  void _confirmInterrupt(Uint8List data, DateTime now) {
    log.vad('→ USER SPEAKING START (barge-in confirmed, pending verify)');
    _deferAiTurn();

    final pre = _prespeechBytes();
    final tentative = _tentative.toBytes();
    _tentative.clear();

    _userIsSpeaking = true;
    _speechStart = _candidateStart ?? now;
    _silenceStart = null;
    _candidateStart = null;
    _candidateQuietChunks = 0;
    _utterance.clear();
    _utterance.add(pre);
    _utterance.add(tentative);
    _utterance.add(data);
    _utteranceBytes = pre.length + tentative.length + data.length;
    _lastPartialAt = now;
    _partialCount = 0;
    _liveUserText = 'Listening...';

    if (mounted) {
      setState(() => _phase = VoiceCallPhase.userSpeaking);
      _notifyService();
    }
  }

  /// Pause ROSE's in-progress reply but keep it recoverable while we verify
  /// the captured speech wasn't ROSE's own echo (speaker-mode echo). The
  /// currently-speaking sentence + untouched queue are frozen.
  void _deferAiTurn() {
    log.tts('Barge-in candidate — pausing ROSE (verify user really spoke)');
    _turn++; // invalidate any in-flight LLM reply
    _messageToken?.cancel();
    _partialToken?.cancel();
    _partialInFlight = false;
    _bargeInRequested = _ttsSpeaking;
    _interruptPending = true;
    _interruptedSentence =
        _currentTtsSentence.isNotEmpty ? _currentTtsSentence : null;
    _tts.stop(); // stops the current utterance; queue stays intact
    _unspokenBuffer = '';
    _ttsTailEndsAt = DateTime.now().add(_effectiveTtsTailGuard);
    _lastAiInterruptAt = DateTime.now();
    _processingActive = false;
    _liveUserText = '';
    _liveAiText = '';
  }

  /// The "interruption" was ROSE's own voice — undo it: discard the bogus
  /// capture, replay the frozen sentence, keep talking. Never lets ROSE reply
  /// to itself.
  void _resumeAiTurn() {
    log.echo('Echo verified — undoing barge-in, resuming ROSE');
    _interruptPending = false;
    _userIsSpeaking = false;
    _speechStart = null;
    _silenceStart = null;
    _candidateStart = null;
    _candidateQuietChunks = 0;
    _processingActive = false;
    _partialToken?.cancel();
    _partialInFlight = false;
    _utterance.clear();
    _utteranceBytes = 0;
    _tentative.clear();
    _liveUserText = '';
    _liveAiText = '';
    _echoResumeAt = DateTime.now().add(const Duration(milliseconds: 1200));
    if (_interruptedSentence != null && _interruptedSentence!.isNotEmpty) {
      _ttsQueue.insert(0, _interruptedSentence!);
    }
    _interruptedSentence = null;
    _bargeInRequested = false;
    if (mounted) {
      setState(() {
        _phase = VoiceCallPhase.aiSpeaking;
        _notifyService();
      });
    }
    _pumpTts();
  }

  /// The interruption was genuine — drop ROSE's frozen reply for good and let
  /// the new request flow. Called once STT confirms real user speech.
  void _commitInterrupt() {
    log.stt('Genuine user interruption committed — dropping ROSE\'s frozen reply');
    _interruptPending = false;
    _interruptedSentence = null;
    _ttsQueue.clear();
    _bargeInRequested = false;
  }

  /// Hard-abort (manual interrupt / end call): ROSE is fully stopped and the
  /// queued reply is discarded. No verification needed — it's a deliberate
  /// user action.
  void _abortAiTurn() {
    log.tts(
        'Aborting AI turn — stop TTS, cancel LLM/STT tokens, clear queue');
    _turn++; // the next reply can never be the rejected one
    _messageToken?.cancel();
    _partialToken?.cancel();
    _partialInFlight = false;
    _interruptPending = false;
    _interruptedSentence = null;
    _bargeInRequested = _ttsSpeaking;
    _tts.stop();
    _ttsQueue.clear();
    _unspokenBuffer = '';
    _ttsTailEndsAt = DateTime.now().add(_effectiveTtsTailGuard);
    _lastAiInterruptAt = DateTime.now();
    _processingActive = false;
    _liveUserText = '';
    _liveAiText = '';
  }

  Uint8List _prespeechBytes() {
    var need = _preSpeechBytes;
    final chunks = <Uint8List>[];
    for (int i = _ring.length - 1; i >= 0 && need > 0; i--) {
      chunks.insert(0, _ring[i]);
      need -= _ring[i].length;
    }
    final out = BytesBuilder();
    for (final c in chunks) {
      out.add(c);
    }
    return out.toBytes();
  }

  double _computeRms(Uint8List data) {
    if (data.lengthInBytes < 2) return 0;
    // Read 16-bit little-endian samples straight from the bytes (avoids the
    // Int16List.view offset-alignment RangeError that crashed the old VAD).
    final len = data.lengthInBytes - (data.lengthInBytes % 2);
    double sumSq = 0;
    var n = 0;
    for (var i = 0; i < len; i += 2) {
      final lo = data[i];
      final hi = data[i + 1];
      var sample = (hi << 8) | lo;
      if (sample > 32767) sample -= 65536;
      final s = sample / 32768.0;
      sumSq += s * s;
      n++;
    }
    return sqrt(sumSq / max(1, n));
  }

  Uint8List _encodeWav(Uint8List pcm16) {
    final wav = BytesBuilder();
    final dataLen = pcm16.lengthInBytes;
    const byteRate = _sampleRate * 2;
    wav.add(ascii.encode('RIFF'));
    wav.add(_u32(36 + dataLen));
    wav.add(ascii.encode('WAVE'));
    wav.add(ascii.encode('fmt '));
    wav.add(_u32(16));
    wav.add(_u16(1)); // PCM
    wav.add(_u16(1)); // mono
    wav.add(_u32(_sampleRate));
    wav.add(_u32(byteRate));
    wav.add(_u16(2)); // block align
    wav.add(_u16(16)); // bits per sample
    wav.add(ascii.encode('data'));
    wav.add(_u32(dataLen));
    wav.add(pcm16);
    return wav.toBytes();
  }

  Uint8List _u32(int v) {
    final b = ByteData(4);
    b.setUint32(0, v, Endian.little);
    return b.buffer.asUint8List();
  }

  Uint8List _u16(int v) {
    final b = ByteData(2);
    b.setUint16(0, v, Endian.little);
    return b.buffer.asUint8List();
  }

// ── Live partial transcript (display only; never re-sent to the AI) ──────────

  Future<void> _maybePartial() async {
    if (_partialInFlight) return;
    // Live partials are display-only and each one costs server STT time, so
    // send at most _maxPartialsPerUtterance per utterance and never more than
    // once per _partialInterval. This keeps the Whisper queue short so the
    // authoritative final turn is never stuck behind partials.
    if (_partialCount >= _maxPartialsPerUtterance) return;
    final now = DateTime.now();
    if (now.difference(_lastPartialAt) < _partialInterval) return;
    if (_utteranceBytes < _sampleRate * 2 * 4 ~/ 10) return; // ~0.4 s
    _lastPartialAt = now;
    _partialCount++;

    final pcm = _utterance.toBytes(); // copy — the builder keeps growing
    _partialInFlight = true;
    final token = CancelToken();
    _partialToken = token;
    try {
      final res = await ApiService.instance.post(
        ApiConstants.stt,
        data: {'audio': base64Encode(_encodeWav(pcm))},
        cancelToken: token,
      );
      if (_partialToken != token || !mounted) return;
      final text = (res.data['text'] as String? ?? '').trim();
      if (text.isNotEmpty) setState(() => _liveUserText = text);
    } catch (_) {
      // Partial transcription is best-effort; never block the conversation.
    } finally {
      if (_partialToken == token) {
        _partialToken = null;
        _partialInFlight = false;
      }
    }
  }

  // ── Endpointing: the moment the user stops, send the turn ──────────────────

  Future<void> _finalizeUserSpeech() async {
    if (!_userIsSpeaking) return;
    final started = _speechStart ?? DateTime.now();
    _userIsSpeaking = false;
    _speechStart = null;
    _silenceStart = null;
    _candidateStart = null;
    _processingActive = true;
    final dur = DateTime.now().difference(started);
    final pcm = _utterance.toBytes();
    _utterance.clear();
    _utteranceBytes = 0;
    _tentative.clear();

    log.vad(
        '→ USER SPEAKING END — duration=${dur.inMilliseconds}ms, bytes=${pcm.lengthInBytes}');

    if (dur < _minSpeech || pcm.lengthInBytes < 700) {
      log.vad('Speech too short — ignoring (not a real turn)');
      _processingActive = false;
      if (_interruptPending) {
        // A barge-in that yielded almost no audio was ROSE's own voice —
        // undo it and resume her frozen reply.
        log.vad('Too-short barge-in capture → resuming ROSE (echo)');
        _resumeAiTurn();
      } else if (mounted) {
        setState(() => _phase = VoiceCallPhase.listening);
        _notifyService();
      }
      return;
    }

    _partialToken?.cancel();
    _partialInFlight = false;

    if (mounted) {
      setState(() {
        if (_liveUserText == 'Listening...') {
          _liveUserText = 'Processing...';
        }
        _liveAiText = '';
        _phase = VoiceCallPhase.processing;
        _notifyService();
      });
    }
    await _sendAudioToAI(_encodeWav(pcm), dur);
  }

  /// One request does the whole user turn: server STT → `stt` event →
  /// LLM `token` events (TTS starts on the first sentence) → `done`.
  Future<void> _sendAudioToAI(Uint8List wav, Duration dur) async {
    log.stt(
        'Sending audio to backend (${wav.lengthInBytes} bytes, dur=${dur.inMilliseconds}ms)');
    _messageToken?.cancel();
    _messageToken = CancelToken();
    final myToken = _messageToken!;
    final myTurn = _turn;
    _processingActive = true;

    try {
      await for (final event in ApiService.instance.streamPost(
        ApiConstants.streamTurn,
        data: {
          'conversation_id': widget.conversationId,
          'audio': base64Encode(wav),
          if (_isVisionActive && _latestCameraFrame != null)
            'vision_frame': _latestCameraFrame,
        },
        cancelToken: myToken,
      )) {
        if (!mounted || _callEnded || myTurn != _turn) return;

        final type = event['type'];
        switch (type) {
          case 'stt':
            final text = (event['text'] as String? ?? '').trim();
            log.stt('STT result: "$text"');
            final isEcho = text.isEmpty ||
                _isWhisperArtifact(text) ||
                _isLikelyAiEcho(text, dur);
            if (isEcho) {
              log.stt(
                  'STT text dropped (${_interruptPending ? "echo — resuming ROSE" : "artifact/empty"})');
              if (_interruptPending) {
                // The "interruption" was ROSE's own voice — undo the barge-in
                // and resume her exact interrupted reply. ROSE never talks
                // over a real user request, and never replies to herself.
                _resumeAiTurn();
              } else {
                setState(() {
                  _liveUserText = '';
                  _processingActive = false;
                  _phase = VoiceCallPhase.listening;
                });
              }
              return;
            }
            // Genuine user speech — this is a real interruption: drop ROSE's
            // frozen reply for good and let the new request flow.
            if (_interruptPending) _commitInterrupt();
            _segments.add(_CallSegment(isUser: true, text: text));
            log.user('USER SPEAKS: $text');
            // Promote live → finished; clear so it isn't shown twice in the box.
            setState(() => _liveUserText = '');
            break;
          case 'token':
            final tok = (event['text'] as String? ?? '');
            _unspokenBuffer += tok;
            setState(() {
              _liveAiText += tok;
              _phase = (_ttsSpeaking || _ttsQueue.isNotEmpty)
                  ? VoiceCallPhase.aiSpeaking
                  : VoiceCallPhase.processing;
            });
            _enqueueCompletedSentences();
            break;
          case 'done':
            final full = (event['text'] as String? ?? '').trim();
            log.ai('AI DONE: $full');
            if (_unspokenBuffer.trim().isNotEmpty) {
              _enqueueTts(_cleanTextForTts(_unspokenBuffer));
              _unspokenBuffer = '';
            }
            if (full.isNotEmpty) {
              _segments.add(_CallSegment(isUser: false, text: full));
            }
            setState(() {
              _liveAiText = '';
              _liveUserText = '';
              _processingActive = false;
              _phase = (_ttsSpeaking || _ttsQueue.isNotEmpty)
                  ? VoiceCallPhase.aiSpeaking
                  : VoiceCallPhase.listening;
            });
            break;
          case 'error':
            final msg = event['text'] as String? ?? '';
            log.err('stream-turn error event: $msg');
            if (_interruptPending) {
              // The server couldn't pull a genuine request out of the capture —
              // this "interruption" was ROSE's own echo. Resume her instead of
              // injecting a canned "didn't catch that".
              log.echo('Stream error during pending interrupt → resuming ROSE');
              _resumeAiTurn();
              return;
            }
            _enqueueTts(msg.isNotEmpty
                ? _cleanTextForTts(msg)
                : 'I missed that. Could you say it again?');
            setState(() {
              _liveUserText = '';
              _liveAiText = '';
              _processingActive = false;
              _phase = VoiceCallPhase.aiSpeaking;
            });
            break;
        }
      }
    } on DioException catch (e) {
      if (e.type == DioExceptionType.cancel) {
        log.vad('stream-turn cancelled (barge-in)');
        return;
      }
      log.err('stream-turn error: $e');
      if (myTurn == _turn && mounted) {
        setState(() {
          _liveUserText = '';
          _liveAiText = '';
          _processingActive = false;
          _phase = VoiceCallPhase.listening;
        });
      }
    } finally {
      if (myTurn == _turn) {
        _processingActive = false;
        if (_interruptPending) {
          // The stream ended without a genuine STT result — the "interruption"
          // was almost certainly ROSE's own voice. Resume her frozen reply so
          // the call never gets stuck silent.
          log.vad('Stream ended with unresolved barge-in → resuming ROSE');
          _resumeAiTurn();
        } else if (mounted) {
          setState(() {
            _liveUserText = '';
            _phase = (_ttsSpeaking || _ttsQueue.isNotEmpty)
                ? VoiceCallPhase.aiSpeaking
                : VoiceCallPhase.listening;
          });
        }
      }
      _messageToken = null;
    }
  }

// ── TTS: sentence-queued streaming (first sentence starts ASAP) ─────────────

  void _enqueueCompletedSentences() {
    final buf = _unspokenBuffer;
    final boundary = _lastSentenceBoundary(buf);
    if (boundary < 0) return;
    final completed = buf.substring(0, boundary + 1);
    _unspokenBuffer = buf.substring(boundary + 1);
    for (final raw in completed.split(RegExp(r'(?<=[.!?])\s+'))) {
      final clean = _cleanTextForTts(raw).trim();
      if (clean.isNotEmpty) _enqueueTts(clean);
    }
  }

  int _lastSentenceBoundary(String s) {
    var idx = -1;
    for (final ch in ['.', '!', '?']) {
      final i = s.lastIndexOf(ch);
      if (i > idx) idx = i;
    }
    if (idx < 0) return -1;
    final after = idx + 1;
    if (after < s.length && RegExp(r'\s').hasMatch(s[after])) return idx;
    if (after >= s.length) return idx;
    return -1;
  }

  void _enqueueTts(String sentence) {
    if (_callEnded) return;
    final clean = _cleanTextForTts(sentence).trim();
    if (clean.isEmpty) return;
    // Safety cap: if AI sends a mega-sentence (20+ words), truncate to 20 words
    // to keep sentence chunks manageable for TTS and responsive for user.
    final words = clean.split(RegExp(r'\s+'));
    final capped = words.length > 20 ? '${words.take(20).join(' ')}\u2026' : clean;
    log.tts('TTS enqueue: "$capped"');
    _ttsQueue.add(capped);

    _spokenTail = ('$_spokenTail ${clean.toLowerCase()}').trim();
    // Keep a ~1200 char history (≈4-6 sentences) so the echo filter can match
    // ROSE's ongoing reply even during long answers.
    if (_spokenTail.length > 1200) {
      _spokenTail = _spokenTail.substring(_spokenTail.length - 1200);
    }
    // Mic gate removed; VAD processes continuously
    _pumpTts();
  }

  void _pumpTts() {
    if (_callEnded) {
      _ttsSpeaking = false;
      _currentTtsSentence = '';
      _ttsQueue.clear();
      return;
    }
    if (_ttsSpeaking) return;
    if (_ttsQueue.isEmpty) {
      log.tts('TTS queue empty → going back to listening');
      if (mounted &&
          _phase == VoiceCallPhase.aiSpeaking &&
          !_processingActive) {
        setState(() => _phase = VoiceCallPhase.listening);
        _notifyService();
      }
      return;
    }
    final sentence = _ttsQueue.removeAt(0);
    _currentTtsSentence = sentence;
    log.tts('TTS SPEAKING: "$sentence"');
    _ttsSpeaking = true;
    if (mounted) {
      setState(() => _phase = VoiceCallPhase.aiSpeaking);
      _notifyService();
    }
    _tts.speak(sentence).catchError((Object e) {
      log.err('TTS speak error: $e');
      _onSentenceDone();
    });
  }

  /// Called when a sentence finishes naturally, is cancelled (barge-in), or
  /// errors. Advances the queue, or aborts it when a barge-in is in progress.
  void _onSentenceDone() {
    if (_callEnded) {
      _ttsSpeaking = false;
      _currentTtsSentence = '';
      _ttsQueue.clear();
      return;
    }
    if (!_ttsSpeaking) return;
    log.tts('TTS sentence done');
    _ttsSpeaking = false;
    _currentTtsSentence = '';
    _ttsTailEndsAt = DateTime.now().add(_effectiveTtsTailGuard);
    if (_bargeInRequested) {
      _bargeInRequested = false;
      if (_interruptPending) {
        // Verification in progress — keep ROSE's frozen queue intact so we can
        // resume the exact sentence she was on if this turns out to be echo.
        log.tts('ROSE paused awaiting echo verification (queue preserved)');
      } else {
        log.tts('Barge-in in progress — clearing TTS queue');
        _ttsQueue.clear();
        // Mic gate removed; VAD processes continuously
        if (mounted && !_userIsSpeaking && !_processingActive) {
          setState(() => _phase = VoiceCallPhase.listening);
          _notifyService();
        }
      }
      return;
    }
    // Schedule anything here if needed after TTS tail guard
    // Previously we scheduled mic gate to open here.
    _pumpTts();
  }

  // ── Whisper artifact filter ──────────────────────────────────────────────────
  // Whisper frequently hallucinates short, plausible-sounding phrases on
  // silence/background noise ("Thank you.", "Bye bye.", "The."). These must
  // never become user commands — they are dropped before reaching the AI.

  static const Set<String> _whisperArtifacts = {
    'thank you',
    'thank you.',
    'thanks',
    'thanks for watching',
    'thanks for watching!',
    'thank you for watching',
    'thanks for listening',
    'bye',
    'bye bye',
    'goodbye',
    'goodbye.',
    'you',
    'the',
    'okay',
    'ok',
    'okay.',
    'no',
    'yes',
    'so',
    'um',
    'uh',
    'mm-hmm',
    'uh-huh',
    "i'm sorry",
    'sorry',
    'hmm',
    'please subscribe',
    "you're welcome",
  };

  bool _isWhisperArtifact(String text) {
    final t = text.trim().toLowerCase();
    if (t.isEmpty) return true;
    if (t.length < 3) return true;
    if (_whisperArtifacts.contains(t)) return true;
    // A single short word is rarely a real command.
    if (!t.contains(' ') && t.length <= 4) return true;
    return false;
  }

  // ── Echo filter ────────────────────────────────────────────────────────────
  // The final safety net: if the "user" transcript mostly re-says the words
  // ROSE has just spoken, the mic picked up the speaker, not the user. That
  // capture is dropped — it never becomes a user command.

  bool _isLikelyAiEcho(String text, Duration dur) {
    final t = text.trim();
    if (t.isEmpty) return true;
    final tail = _spokenTail.trim();
    final curr = _currentTtsSentence.trim().toLowerCase();

    final tokens = _words(t);
    if (tokens.isEmpty) return false;

    // Direct match against current TTS sentence
    if (curr.isNotEmpty) {
      int currOverlap = 0;
      for (final w in tokens) {
        if (curr.contains(w)) currOverlap++;
      }
      if (currOverlap >= 2 && (currOverlap / tokens.length) >= 0.4) {
        log.vad('STT text is AI echo of current sentence: "$t"');
        return true;
      }
    }

    if (tail.length < 10) return false;

    var overlap = 0;
    for (final w in tokens) {
      if (tail.contains(w)) overlap++;
    }
    final ratio = overlap / tokens.length;

    final aiJustStopped = _lastAiInterruptAt != null &&
        DateTime.now().difference(_lastAiInterruptAt!) <
            const Duration(seconds: 4);

    if (ratio >= 0.5) return true;
    if (ratio >= 0.35 && aiJustStopped) return true;
    if (tokens.length <= 4 && overlap >= 2) return true;
    return false;
  }

  List<String> _words(String s) => s
      .toLowerCase()
      .split(RegExp(r'[^a-z0-9]+'))
      .where((w) => w.length >= 3)
      .toList();

  String _cleanTextForTts(String text) {
    // Strip markdown links like [Open in Google Maps](url) -> ""
    var clean = text.replaceAll(RegExp(r'\[(?:Open in )?[^\]]+\]\([^\)]+\)', caseSensitive: false), '');
    clean = clean.replaceAll(RegExp(r'https?://\S+'), '');
    clean = clean.replaceAll(RegExp(r'[*_#`]'), '');
    clean = clean.replaceAll(
      RegExp(
        r'[\u{1F600}-\u{1F64F}\u{1F300}-\u{1F5FF}\u{1F680}-\u{1F6FF}'
        r'\u{2600}-\u{26FF}\u{2700}-\u{27BF}\u{1F900}-\u{1F9FF}'
        r'\u{1FA70}-\u{1FAFF}]',
        unicode: true,
      ),
      '',
    );
    return clean.trim();
  }

  // ── Intro / manual interrupt ───────────────────────────────────────────────

  Future<void> _fetchAndSpeakIntro() async {
    if (_callEnded) return;
    if (_introFetched && _segments.isNotEmpty) return;
    String? intro;
    try {
      log.tts('Fetching call intro...');
      final res = await ApiService.instance.get(
        '/api/voice/call-intro',
        queryParams: {
          'conversation_id': widget.conversationId,
          if (widget.briefing) 'briefing': 'true',
        },
      );
      if (_callEnded) return;
      intro = res.data['intro'] as String?;
      log.tts('Call intro received: "${intro ?? ""}"');
    } catch (e) {
      log.err('Intro fetch error: $e');
    }
    if (_callEnded) return;
    final text = (intro != null && intro.isNotEmpty)
        ? intro
        : widget.briefing
            ? "Hi! Let me check your tasks for today."
            : "Hi! I'm here and ready to help. What's on your mind?";
    log.tts('TTS intro queued: "$text"');
    _enqueueTts(_cleanTextForTts(text));
  }

  void _manualInterrupt() {
    log.btn('Manual interrupt tapped (orb tap)');
    if (_phase != VoiceCallPhase.aiSpeaking &&
        _phase != VoiceCallPhase.processing &&
        _ttsQueue.isEmpty &&
        !_processingActive) {
      log.btn('Manual interrupt: nothing to interrupt');
      return;
    }
    log.btn('Manual interrupt → aborting AI turn');
    _abortAiTurn();
    if (mounted) {
      setState(() => _phase = VoiceCallPhase.listening);
      _notifyService();
    }
  }

  // ── Call lifecycle ───────────────────────────────────────────────────────────

  void _notifyService() {
    final s = VoiceCallService();
    switch (_phase) {
      case VoiceCallPhase.aiSpeaking:
        s.updateListeningState(CallListeningState.aiSpeaking);
        break;
      case VoiceCallPhase.userSpeaking:
      case VoiceCallPhase.listening:
        s.updateListeningState(CallListeningState.listening);
        break;
      case VoiceCallPhase.processing:
        s.updateListeningState(CallListeningState.processing);
        break;
      case VoiceCallPhase.connecting:
      case VoiceCallPhase.idle:
        s.updateListeningState(CallListeningState.idle);
        break;
    }
  }

  void _toggleMute() {
    final next = !_isMuted;
    log.btn('Mute button: $_isMuted → $next');
    setState(() => _isMuted = next);
  }

  Future<void> _toggleSpeaker() async {
    final next = !_isSpeaker;
    log.btn(
        'Speaker button: $_isSpeaker → $next (earpiece→${!next}/loudspeaker→$next)');
    setState(() => _isSpeaker = next);
    await _tts.setVolume(1.0);
    await _setSpeakerphone(next);
  }

  void _startCallTimer() {
    _callDurationTimer?.cancel();
    _callDurationTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && !_callEnded) {
        setState(() => _callDuration += const Duration(seconds: 1));
      }
    });
  }

  Future<void> _endCall() async {
    log.btn('=== END CALL BUTTON PRESSED ===');
    if (_callEnded) {
      log.btn('End call already in progress — ignoring');
      return;
    }
    _callEnded = true;

    _callDurationTimer?.cancel();
    _turn++;
    log.sys('Ending voice call...');
    _messageToken?.cancel();
    _partialToken?.cancel();
    _partialInFlight = false;
    _userIsSpeaking = false;
    _processingActive = false;
    _ttsSpeaking = false;
    _bargeInRequested = false;
    _currentTtsSentence = '';
    _ttsQueue.clear();
    _unspokenBuffer = '';
    try {
      await _tts.stop();
    } catch (_) {}
    _ttsQueue.clear();
    try {
      await FlutterCallkitIncoming.endAllCalls();
    } catch (_) {}
    log.tts('TTS stopped');
    await _stopMicStream();

    try {
      await _audioChannel.invokeMethod('setSpeakerphone', {'enabled': false});
      await _audioChannel.invokeMethod('releaseCallMode');
      log.sys('Audio channel released');
    } catch (_) {}

    final summary = _segments
        .map((s) => '${s.isUser ? "User" : "Assistant"}: ${s.text}')
        .join('\n');
    if (summary.trim().isNotEmpty) {
      log.sys(
          'Saving call transcript (${_segments.length} segments) — fire and forget');
      // Fire-and-forget: don't await, don't block end-call navigation.
      () async {
        try {
          await ApiService.instance.post(
            '/api/voice/save-call',
            data: {
              'conversation_id': widget.conversationId,
              'transcript': summary,
            },
          );
        } catch (e) {
          log.err('save-call failed: $e');
        }
      }();
    }

    VoiceCallService().endCall();
    log.sys('VoiceCallService ended');
    log.wrp('Restoring wake word — wakeWordAllowed=true, callActive=false');
    ref.read(wakeWordAllowedProvider.notifier).state = true;
    ref.read(callActiveProvider.notifier).state = false;

    log.btn('=== VOICE CALL ENDED — navigating to /chat ===');
    if (mounted) {
      setState(() => _phase = VoiceCallPhase.idle);
      context.go('/chat');
    }
  }

  String _formatDuration(Duration d) {
    final m = d.inMinutes.remainder(60).toString().padLeft(2, '0');
    final s = d.inSeconds.remainder(60).toString().padLeft(2, '0');
    return '$m:$s';
  }

// ── UI ─────────────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final aiName = ref.watch(currentUserProvider)?.aiName ?? 'Rose';

    return Scaffold(
      backgroundColor: const Color(0xFF090A15),
      resizeToAvoidBottomInset: false,
      body: Stack(
        children: [
          // Background: Camera feed (if active) or dynamic animated cosmos
          if (_isVisionActive && _latestCameraFrame != null) ...[
            Positioned.fill(
              child: Image.memory(
                base64Decode(_latestCameraFrame!),
                fit: BoxFit.cover,
                gaplessPlayback: true,
              ),
            ),
            Positioned.fill(
              child: Container(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: [
                      Colors.black.withValues(alpha: 0.65),
                      Colors.black.withValues(alpha: 0.40),
                      Colors.black.withValues(alpha: 0.85),
                    ],
                  ),
                ),
              ),
            ),
          ] else ...[
            const Positioned.fill(
              child: AnimatedGradientBackground(child: SizedBox()),
            ),
            const Positioned(
              top: -120,
              right: -60,
              child: GlowOrb(
                color: Color(0xFF9B7FE8),
                size: 320,
                opacity: 0.18,
              ),
            ),
            const Positioned(
              bottom: -80,
              left: -60,
              child: GlowOrb(
                color: Color(0xFF5B8DEF),
                size: 300,
                opacity: 0.14,
              ),
            ),
            const Positioned(
              top: 260,
              right: -100,
              child: GlowOrb(
                color: Color(0xFFFF6B9D),
                size: 260,
                opacity: 0.10,
              ),
            ),
          ],

          // Main Call Interface
          SafeArea(
            child: Column(
              children: [
                _buildHeader(context, aiName),
                const SizedBox(height: 8),
                _buildHeroVisualizer(context),
                const SizedBox(height: 8),
                _buildStatusPill(context),
                const SizedBox(height: 12),
                Expanded(
                  child: _buildTranscriptBox(context, aiName),
                ),
                const SizedBox(height: 14),
                _buildCallControls(),
                const SizedBox(height: 14),
              ],
            ),
          ),

          // OCR Document / Camera Vision Overlay
          if (_ocrData != null)
            CameraVisionPanel(
              ocrData: _ocrData,
              onClose: () => setState(() => _ocrData = null),
              onRetake: _captureSnapshot,
            ),
        ],
      ),
    );
  }

  Widget _buildHeader(BuildContext context, String aiName) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
      child: Row(
        children: [
          // Minimize / Close Button
          Material(
            color: Colors.transparent,
            child: InkWell(
              onTap: () {
                HapticFeedback.lightImpact();
                _endCall();
              },
              borderRadius: BorderRadius.circular(20),
              child: Container(
                width: 40,
                height: 40,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: Colors.white.withValues(alpha: 0.08),
                  border: Border.all(
                    color: Colors.white.withValues(alpha: 0.12),
                    width: 1,
                  ),
                ),
                child: const Icon(
                  Icons.keyboard_arrow_down_rounded,
                  color: Colors.white,
                  size: 26,
                ),
              ),
            ),
          ),
          const SizedBox(width: 14),
          // Caller Title & Status
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Row(
                  children: [
                    Text(
                      aiName,
                      style: const TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.w700,
                        color: Colors.white,
                        letterSpacing: 0.3,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: const Color(0xFF6366F1).withValues(alpha: 0.2),
                        borderRadius: BorderRadius.circular(6),
                        border: Border.all(
                          color:
                              const Color(0xFF818CF8).withValues(alpha: 0.4),
                          width: 0.8,
                        ),
                      ),
                      child: const Text(
                        'AI CALL',
                        style: TextStyle(
                          fontSize: 9,
                          fontWeight: FontWeight.w700,
                          color: Color(0xFFA5B4FC),
                          letterSpacing: 0.8,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 2),
                Row(
                  children: [
                    Container(
                      width: 7,
                      height: 7,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: _phase == VoiceCallPhase.connecting
                            ? const Color(0xFFFF9F0A)
                            : const Color(0xFF30D158),
                        boxShadow: [
                          BoxShadow(
                            color: (_phase == VoiceCallPhase.connecting
                                    ? const Color(0xFFFF9F0A)
                                    : const Color(0xFF30D158))
                                .withValues(alpha: 0.6),
                            blurRadius: 6,
                            spreadRadius: 1,
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 6),
                    Text(
                      _phase == VoiceCallPhase.connecting
                          ? 'Connecting…'
                          : _formatDuration(_callDuration),
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: Colors.white.withValues(alpha: 0.7),
                        fontFeatures: const [FontFeature.tabularFigures()],
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          // Audio Mode Chip (Speaker vs Earpiece)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
            decoration: BoxDecoration(
              color: (_isSpeaker
                      ? const Color(0xFF30D158)
                      : Colors.white)
                  .withValues(alpha: 0.1),
              borderRadius: BorderRadius.circular(16),
              border: Border.all(
                color: (_isSpeaker
                        ? const Color(0xFF30D158)
                        : Colors.white)
                    .withValues(alpha: 0.2),
                width: 1,
              ),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  _isSpeaker ? Icons.volume_up_rounded : Icons.hearing_rounded,
                  size: 14,
                  color:
                      _isSpeaker ? const Color(0xFF30D158) : Colors.white70,
                ),
                const SizedBox(width: 4),
                Text(
                  _isSpeaker ? 'Speaker' : 'Earpiece',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color:
                        _isSpeaker ? const Color(0xFF30D158) : Colors.white70,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildHeroVisualizer(BuildContext context) {
    final isAiSpeaking = _phase == VoiceCallPhase.aiSpeaking;
    final isUserSpeaking = _phase == VoiceCallPhase.userSpeaking;
    final isProcessing = _phase == VoiceCallPhase.processing;

    return GestureDetector(
      onTap: () {
        HapticFeedback.lightImpact();
        _manualInterrupt();
      },
      child: AnimatedBuilder(
        animation: _orb,
        builder: (context, child) {
          final micBoost = isUserSpeaking
              ? (_currentLevel * 35.0).clamp(0.0, 28.0)
              : 0.0;
          final orbPulse = _orb.value; // 0.0 to 1.0

          List<Color> gradientColors;
          List<BoxShadow> glowShadows;

          if (isAiSpeaking) {
            gradientColors = const [
              Color(0xFFFF3366),
              Color(0xFF9333EA),
              Color(0xFF4F46E5),
            ];
            glowShadows = [
              BoxShadow(
                color: const Color(0xFFFF3366).withValues(alpha: 0.45),
                blurRadius: 36 + orbPulse * 16,
                spreadRadius: 4 + orbPulse * 4,
              ),
              BoxShadow(
                color: const Color(0xFF9333EA).withValues(alpha: 0.35),
                blurRadius: 60 + orbPulse * 20,
                spreadRadius: 8 + orbPulse * 6,
              ),
            ];
          } else if (isUserSpeaking) {
            gradientColors = const [
              Color(0xFF00F2FE),
              Color(0xFF0EA5E9),
              Color(0xFF3B82F6),
            ];
            glowShadows = [
              BoxShadow(
                color: const Color(0xFF00F2FE).withValues(alpha: 0.55),
                blurRadius: 32 + micBoost,
                spreadRadius: 4 + micBoost * 0.4,
              ),
              BoxShadow(
                color: const Color(0xFF0EA5E9).withValues(alpha: 0.35),
                blurRadius: 50 + micBoost * 1.5,
                spreadRadius: 8 + micBoost * 0.5,
              ),
            ];
          } else if (isProcessing) {
            gradientColors = const [
              Color(0xFFF59E0B),
              Color(0xFFD946EF),
              Color(0xFF6366F1),
            ];
            glowShadows = [
              BoxShadow(
                color: const Color(0xFFD946EF).withValues(alpha: 0.45),
                blurRadius: 35 + orbPulse * 12,
                spreadRadius: 4 + orbPulse * 3,
              ),
            ];
          } else {
            gradientColors = const [
              Color(0xFF8B5CF6),
              Color(0xFF6366F1),
              Color(0xFF3B82F6),
            ];
            glowShadows = [
              BoxShadow(
                color: const Color(0xFF8B5CF6)
                    .withValues(alpha: 0.3 + orbPulse * 0.15),
                blurRadius: 28 + orbPulse * 14,
                spreadRadius: 2 + orbPulse * 3,
              ),
            ];
          }

          return Center(
            child: SizedBox(
              width: 170,
              height: 170,
              child: Stack(
                alignment: Alignment.center,
                children: [
                  // Outer ripple ring 1 (Reactive to audio energy & pulse)
                  Container(
                    width:
                        160 + (isUserSpeaking ? micBoost * 1.2 : orbPulse * 14),
                    height:
                        160 + (isUserSpeaking ? micBoost * 1.2 : orbPulse * 14),
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      border: Border.all(
                        color: (isUserSpeaking
                                ? const Color(0xFF00F2FE)
                                : isAiSpeaking
                                    ? const Color(0xFFFF3366)
                                    : const Color(0xFF8B5CF6))
                            .withValues(
                                alpha: (0.25 - (orbPulse * 0.15))
                                    .clamp(0.05, 0.3)),
                        width: 1.5,
                      ),
                    ),
                  ),
                  // Outer ripple ring 2
                  Container(
                    width:
                        142 + (isUserSpeaking ? micBoost * 0.7 : orbPulse * 8),
                    height:
                        142 + (isUserSpeaking ? micBoost * 0.7 : orbPulse * 8),
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      border: Border.all(
                        color: (isUserSpeaking
                                ? const Color(0xFF38BDF8)
                                : isAiSpeaking
                                    ? const Color(0xFFD946EF)
                                    : const Color(0xFFA855F7))
                            .withValues(
                                alpha: (0.35 - (orbPulse * 0.1))
                                    .clamp(0.1, 0.4)),
                        width: 1.5,
                      ),
                    ),
                  ),
                  // Core Orb with gradient & radiant glow
                  Container(
                    width: 114 + (isUserSpeaking ? micBoost * 0.3 : 0.0),
                    height: 114 + (isUserSpeaking ? micBoost * 0.3 : 0.0),
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      gradient: RadialGradient(
                        center: const Alignment(-0.25, -0.3),
                        radius: 0.9,
                        colors: gradientColors,
                      ),
                      boxShadow: glowShadows,
                    ),
                    child: Center(
                      child: // Center animation / wave bars
                         isAiSpeaking
                          ? _AudioWaveform(pulse: orbPulse)
                          : isUserSpeaking
                              ? const Icon(
                                  Icons.mic_rounded,
                                  size: 38,
                                  color: Colors.white,
                                )
                              : isProcessing
                                  ? RotationTransition(
                                      turns: _orb,
                                      child: const Icon(
                                        Icons.auto_awesome,
                                        size: 34,
                                        color: Colors.white,
                                      ),
                                    )
                                  : const Icon(
                                      Icons.graphic_eq_rounded,
                                      size: 34,
                                      color: Colors.white,
                                    ),
                    ),
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }

  Widget _buildStatusPill(BuildContext context) {
    Color pillBg;
    Color borderColor;
    Color textColor;
    IconData icon;
    String text;

    switch (_phase) {
      case VoiceCallPhase.connecting:
        pillBg = const Color(0xFFFF9F0A).withValues(alpha: 0.15);
        borderColor = const Color(0xFFFF9F0A).withValues(alpha: 0.4);
        textColor = const Color(0xFFFFD60A);
        icon = Icons.sync_rounded;
        text = 'Connecting to ROSE…';
        break;
      case VoiceCallPhase.listening:
        pillBg = const Color(0xFF30D158).withValues(alpha: 0.14);
        borderColor = const Color(0xFF30D158).withValues(alpha: 0.35);
        textColor = const Color(0xFF68D391);
        icon = Icons.graphic_eq_rounded;
        text = 'Listening… Speak anytime';
        break;
      case VoiceCallPhase.userSpeaking:
        pillBg = const Color(0xFF00F2FE).withValues(alpha: 0.16);
        borderColor = const Color(0xFF00F2FE).withValues(alpha: 0.45);
        textColor = const Color(0xFF7DD3FC);
        icon = Icons.mic_rounded;
        text = 'Listening to you…';
        break;
      case VoiceCallPhase.processing:
        pillBg = const Color(0xFFD946EF).withValues(alpha: 0.16);
        borderColor = const Color(0xFFD946EF).withValues(alpha: 0.45);
        textColor = const Color(0xFFF0ABFC);
        icon = Icons.auto_awesome;
        text = 'Thinking…';
        break;
      case VoiceCallPhase.aiSpeaking:
        pillBg = const Color(0xFFFF3366).withValues(alpha: 0.15);
        borderColor = const Color(0xFFFF3366).withValues(alpha: 0.4);
        textColor = const Color(0xFFFDA4AF);
        icon = Icons.volume_up_rounded;
        text = 'Speaking • Tap orb to interrupt';
        break;
      case VoiceCallPhase.idle:
        pillBg = Colors.white.withValues(alpha: 0.08);
        borderColor = Colors.white.withValues(alpha: 0.15);
        textColor = Colors.white70;
        icon = Icons.check_circle_outline_rounded;
        text = 'Ready';
        break;
    }

    return Center(
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 250),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 7),
        decoration: BoxDecoration(
          color: pillBg,
          borderRadius: BorderRadius.circular(24),
          border: Border.all(color: borderColor, width: 1),
          boxShadow: [
            BoxShadow(
              color: borderColor.withValues(alpha: 0.2),
              blurRadius: 12,
              spreadRadius: 1,
            ),
          ],
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 15, color: textColor),
            const SizedBox(width: 8),
            Text(
              text,
              style: TextStyle(
                fontSize: 12.5,
                fontWeight: FontWeight.w600,
                color: textColor,
                letterSpacing: 0.2,
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildTranscriptBox(BuildContext context, String aiName) {
    final display = _displaySegments();

    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 18),
      child: Container(
        decoration: BoxDecoration(
          color: const Color(0xFF0F111E).withValues(alpha: 0.65),
          borderRadius: BorderRadius.circular(22),
          border: Border.all(
            color: Colors.white.withValues(alpha: 0.1),
            width: 1,
          ),
          boxShadow: [
            BoxShadow(
              color: Colors.black.withValues(alpha: 0.3),
              blurRadius: 20,
              offset: const Offset(0, 4),
            ),
          ],
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(22),
          child: BackdropFilter(
            filter: ImageFilter.blur(sigmaX: 16, sigmaY: 16),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(14, 12, 14, 10),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // Transcript card header
                  Row(
                    children: [
                      Container(
                        width: 6,
                        height: 6,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: _phase == VoiceCallPhase.aiSpeaking ||
                                  _phase == VoiceCallPhase.userSpeaking
                              ? const Color(0xFF30D158)
                              : Colors.white38,
                          boxShadow: [
                            if (_phase == VoiceCallPhase.aiSpeaking ||
                                _phase == VoiceCallPhase.userSpeaking)
                              const BoxShadow(
                                color: Color(0xFF30D158),
                                blurRadius: 6,
                              ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 8),
                      Text(
                        'CONVERSATION',
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.w700,
                          letterSpacing: 1.2,
                          color: Colors.white.withValues(alpha: 0.5),
                        ),
                      ),
                      const Spacer(),
                      if (display.isNotEmpty)
                        Container(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 6, vertical: 2),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.08),
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: Text(
                            '${display.length} turns',
                            style: TextStyle(
                              fontSize: 10,
                              fontWeight: FontWeight.w500,
                              color: Colors.white.withValues(alpha: 0.5),
                            ),
                          ),
                        ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  // Transcript message list
                  Expanded(
                    child: display.isEmpty
                        ? Center(
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(
                                  Icons.graphic_eq_rounded,
                                  size: 28,
                                  color: Colors.white.withValues(alpha: 0.25),
                                ),
                                const SizedBox(height: 8),
                                Text(
                                  'Speak naturally to $aiName',
                                  style: TextStyle(
                                    fontSize: 13,
                                    fontWeight: FontWeight.w600,
                                    color: Colors.white.withValues(alpha: 0.7),
                                  ),
                                ),
                                const SizedBox(height: 3),
                                Text(
                                  'Your conversation will appear here in real-time.',
                                  textAlign: TextAlign.center,
                                  style: TextStyle(
                                    fontSize: 11,
                                    color: Colors.white.withValues(alpha: 0.4),
                                  ),
                                ),
                              ],
                            ),
                          )
                        : Scrollbar(
                            controller: _transcriptScroll,
                            thumbVisibility: false,
                            radius: const Radius.circular(8),
                            child: ListView.builder(
                              controller: _transcriptScroll,
                              reverse: true,
                              physics: const BouncingScrollPhysics(),
                              itemCount: display.length,
                              itemBuilder: (context, i) {
                                final idx = display.length - 1 - i;
                                final s = display[idx];
                                final isUser = s.isUser;
                                final isLive = idx == display.length - 1 &&
                                    ((isUser && _liveUserText.isNotEmpty) ||
                                        (!isUser && _liveAiText.isNotEmpty));

                                return Padding(
                                  padding: const EdgeInsets.only(bottom: 10),
                                  child: Align(
                                    alignment: isUser
                                        ? Alignment.centerRight
                                        : Alignment.centerLeft,
                                    child: Container(
                                      constraints: BoxConstraints(
                                        maxWidth:
                                            MediaQuery.sizeOf(context).width *
                                                0.76,
                                      ),
                                      padding: const EdgeInsets.symmetric(
                                          horizontal: 12, vertical: 8),
                                      decoration: BoxDecoration(
                                        color: isUser
                                            ? const Color(0xFF1E293B)
                                                .withValues(alpha: 0.8)
                                            : const Color(0xFF2E1065)
                                                .withValues(alpha: 0.75),
                                        borderRadius: BorderRadius.only(
                                          topLeft: const Radius.circular(16),
                                          topRight: const Radius.circular(16),
                                          bottomLeft:
                                              Radius.circular(isUser ? 16 : 4),
                                          bottomRight:
                                              Radius.circular(isUser ? 4 : 16),
                                        ),
                                        border: Border.all(
                                          color: (isUser
                                                  ? const Color(0xFF38BDF8)
                                                  : const Color(0xFFA855F7))
                                              .withValues(
                                                  alpha: isLive ? 0.45 : 0.2),
                                          width: 1,
                                        ),
                                      ),
                                      child: Column(
                                        crossAxisAlignment: isUser
                                            ? CrossAxisAlignment.end
                                            : CrossAxisAlignment.start,
                                        mainAxisSize: MainAxisSize.min,
                                        children: [
                                          Row(
                                            mainAxisSize: MainAxisSize.min,
                                            children: [
                                              Text(
                                                isUser
                                                    ? 'YOU'
                                                    : aiName.toUpperCase(),
                                                style: TextStyle(
                                                  fontSize: 9,
                                                  fontWeight: FontWeight.w700,
                                                  letterSpacing: 0.8,
                                                  color: isUser
                                                      ? const Color(0xFF38BDF8)
                                                      : const Color(0xFFD8B4FE),
                                                ),
                                              ),
                                              if (isLive) ...[
                                                const SizedBox(width: 4),
                                                Container(
                                                  width: 5,
                                                  height: 5,
                                                  decoration: BoxDecoration(
                                                    shape: BoxShape.circle,
                                                    color: isUser
                                                        ? const Color(0xFF38BDF8)
                                                        : const Color(0xFFD8B4FE),
                                                  ),
                                                ),
                                              ],
                                            ],
                                          ),
                                          const SizedBox(height: 4),
                                          Text(
                                            s.text,
                                            style: TextStyle(
                                              fontSize: 13,
                                              height: 1.4,
                                              fontStyle: (s.text == 'Listening...' || s.text == 'Processing...')
                                                  ? FontStyle.italic
                                                  : FontStyle.normal,
                                              color: (s.text == 'Listening...' || s.text == 'Processing...')
                                                  ? Colors.white70
                                                  : Colors.white,
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                  ),
                                );
                              },
                            ),
                          ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  // ── Camera Vision ─────────────────────────────────────────────────────────

  Future<void> _toggleVision() async {
    const channel = MethodChannel('rose/camera');
    if (_isVisionActive) {
      await channel.invokeMethod('stopCameraStream');
      _cameraStreamSub?.cancel();
      setState(() {
        _isVisionActive = false;
        _latestCameraFrame = null;
        _ocrData = null;
      });
    } else {
      final status = await Permission.camera.request();
      if (status.isGranted) {
        await channel.invokeMethod('startCameraStream');
        _cameraStreamSub = const EventChannel('rose/camera_stream').receiveBroadcastStream().listen((event) {
          if (event is String && mounted) {
            setState(() => _latestCameraFrame = event);
          }
        });
        setState(() => _isVisionActive = true);
        _captureSnapshot(); // Take an initial snapshot for OCR
      }
    }
  }

  Future<void> _captureSnapshot() async {
    try {
      const channel = MethodChannel('rose/camera');
      final base64Image = await channel.invokeMethod<String>('captureSnapshot');
      // In a real flow, this image could be sent to Gemini via WebSocket for OCR.
      // We simulate receiving OCR data here, but real implementation would wait
      // for the backend to return extracted fields via the WebSocket stream.
      // (The native BillOcrHelper handles 'ocrFromPath' for offline gallery picks).
      
      // Let's assume the LLM backend responds with a JSON tool call that updates OCR:
      // For now, we just indicate we took the snapshot.
      log.sys('Captured snapshot size: ${base64Image?.length ?? 0} chars');
    } catch (e) {
      log.err('Failed to capture snapshot: $e');
    }
  }

  /// Single source for the transcript list: the finished conversation plus the
  /// CURRENT live speech (user live-STT + AI streaming text) so everything the
  /// AI says and the user says appears instantly in the one scrollable box.
  List<_CallSegment> _displaySegments() {
    final list = <_CallSegment>[..._segments];
    if (_liveUserText.trim().isNotEmpty) {
      list.add(_CallSegment(isUser: true, text: _liveUserText.trim()));
    }
    if (_liveAiText.trim().isNotEmpty) {
      list.add(_CallSegment(isUser: false, text: _liveAiText.trim()));
    }
    return list;
  }

  Widget _buildCallControls() {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 24),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceEvenly,
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          // Mute Toggle
          _CallDockButton(
            icon: _isMuted ? Icons.mic_off_rounded : Icons.mic_rounded,
            label: _isMuted ? 'Muted' : 'Mute',
            isActive: _isMuted,
            activeColor: const Color(0xFFFF453A),
            onTap: _toggleMute,
          ),
          // Speakerphone Toggle
          _CallDockButton(
            icon: _isSpeaker ? Icons.volume_up_rounded : Icons.hearing_rounded,
            label: _isSpeaker ? 'Speaker' : 'Earpiece',
            isActive: _isSpeaker,
            activeColor: const Color(0xFF30D158),
            onTap: _toggleSpeaker,
          ),
          // Vision Camera Toggle
          _CallDockButton(
            icon: _isVisionActive
                ? Icons.videocam_rounded
                : Icons.videocam_outlined,
            label: 'Vision',
            isActive: _isVisionActive,
            activeColor: const Color(0xFF00F2FE),
            onTap: _toggleVision,
          ),
          // End Call Hero Button
          GestureDetector(
            onTap: () {
              HapticFeedback.mediumImpact();
              _endCall();
            },
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  width: 62,
                  height: 62,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: const LinearGradient(
                      colors: [Color(0xFFFF3B30), Color(0xFFD70015)],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                    boxShadow: [
                      BoxShadow(
                        color: const Color(0xFFFF3B30).withValues(alpha: 0.5),
                        blurRadius: 20,
                        spreadRadius: 2,
                      ),
                    ],
                  ),
                  child: const Icon(
                    Icons.call_end_rounded,
                    color: Colors.white,
                    size: 28,
                  ),
                ),
                const SizedBox(height: 6),
                const Text(
                  'End',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: Color(0xFFFF453A),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _AudioWaveform extends StatelessWidget {
  final double pulse;
  const _AudioWaveform({required this.pulse});

  @override
  Widget build(BuildContext context) {
    final heights = [
      12.0 + sin(pulse * pi * 2) * 8.0,
      22.0 + cos(pulse * pi * 2) * 12.0,
      32.0 + sin(pulse * pi * 2 + 1.0) * 14.0,
      24.0 + cos(pulse * pi * 2 + 2.0) * 10.0,
      14.0 + sin(pulse * pi * 2 + 3.0) * 8.0,
    ];

    return Row(
      mainAxisSize: MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.center,
      children: List.generate(5, (index) {
        return Container(
          margin: const EdgeInsets.symmetric(horizontal: 2.5),
          width: 4,
          height: heights[index].clamp(6.0, 42.0),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(4),
            boxShadow: [
              BoxShadow(
                color: Colors.white.withValues(alpha: 0.5),
                blurRadius: 4,
              ),
            ],
          ),
        );
      }),
    );
  }
}

class _CallDockButton extends StatelessWidget {
  final IconData icon;
  final String label;
  final bool isActive;
  final Color activeColor;
  final VoidCallback onTap;

  const _CallDockButton({
    required this.icon,
    required this.label,
    required this.isActive,
    required this.activeColor,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: () {
        HapticFeedback.selectionClick();
        onTap();
      },
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 54,
            height: 54,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: isActive
                  ? activeColor.withValues(alpha: 0.2)
                  : Colors.white.withValues(alpha: 0.08),
              border: Border.all(
                color: isActive
                    ? activeColor.withValues(alpha: 0.8)
                    : Colors.white.withValues(alpha: 0.15),
                width: 1.5,
              ),
              boxShadow: [
                if (isActive)
                  BoxShadow(
                    color: activeColor.withValues(alpha: 0.35),
                    blurRadius: 12,
                    spreadRadius: 1,
                  ),
              ],
            ),
            child: Icon(
              icon,
              color: isActive ? activeColor : Colors.white70,
              size: 23,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            label,
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w500,
              color: isActive ? activeColor : Colors.white60,
            ),
          ),
        ],
      ),
    );
  }
}

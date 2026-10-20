import 'dart:async';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../utils/debug_logger.dart';

typedef WakeWordCallback = void Function(String wakeWord);

class WakeWordService {
  static final WakeWordService _instance = WakeWordService._internal();
  factory WakeWordService() => _instance;
  WakeWordService._internal();

  static const MethodChannel _channel = MethodChannel('rose/wakeword');
  static const EventChannel _eventChannel = EventChannel('rose/wakeword_events');
  
  bool _isInitialized = false;
  bool _isListening = false;
  String _wakeWord = 'wake up rose';
  WakeWordCallback? _onWakeWordDetected;
  StreamSubscription? _eventSubscription;

  bool get isListening => _isListening;
  bool get isInitialized => _isInitialized;

  Future<void> init() async {
    if (_isInitialized) return;
    log.wrp('WakeWordService.init() — bridged to native Android foreground service');
    
    _eventSubscription = _eventChannel.receiveBroadcastStream().listen((event) {
      if (event is Map && event['event'] == 'wake_word_detected') {
        log.wrp('Native WakeWordService detected wake word!');
        _onWakeWordDetected?.call(_wakeWord);
      }
    }, onError: (error) {
      log.err('WakeWord event error: $error');
    });

    _isInitialized = true;
  }

  void setWakeWord(String wakeWord) {
    _wakeWord = wakeWord.toLowerCase().trim();
  }

  void setCallback(WakeWordCallback callback) {
    _onWakeWordDetected = callback;
  }

  Future<void> startListening() async {
    if (!_isInitialized) await init();
    if (_isListening) return;

    log.wrp('startListening: starting native foreground WakeWordService...');
    try {
      final prefs = await SharedPreferences.getInstance();
      final picovoiceKey = prefs.getString('picovoice_key') ?? '';
      
      if (picovoiceKey.trim().isEmpty) {
        log.wrp('startListening: Picovoice Access Key is missing! Cannot start service.');
        return;
      }

      await _channel.invokeMethod('startWakeWord', {
        'picovoice_key': picovoiceKey.trim(), 
      });
      _isListening = true;
      log.wrp('Native WakeWordService started successfully.');
    } catch (e) {
      log.err('startListening failed: $e');
      _isListening = false;
    }
  }

  void stopListening() {
    if (!_isListening) return;
    
    log.wrp('stopListening: stopping native foreground WakeWordService');
    try {
      _channel.invokeMethod('stopWakeWord');
      _isListening = false;
    } catch (e) {
      log.err('stopListening failed: $e');
    }
  }

  void dispose() {
    stopListening();
    _eventSubscription?.cancel();
  }
}

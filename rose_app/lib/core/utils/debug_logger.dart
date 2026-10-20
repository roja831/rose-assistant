import 'package:flutter/foundation.dart';

class DebugLogger {
  static final DebugLogger _instance = DebugLogger._internal();
  factory DebugLogger() => _instance;
  DebugLogger._internal();

  String _fmt(DateTime t) =>
      '${t.hour.toString().padLeft(2, '0')}:'
      '${t.minute.toString().padLeft(2, '0')}:'
      '${t.second.toString().padLeft(2, '0')}.'
      '${t.millisecond.toString().padLeft(3, '0')}';

  void _log(String level, String tag, String msg) {
    final now = DateTime.now();
    final ts = _fmt(now);
    final line = '🌹 [$ts] [$level] [$tag] $msg';
    debugPrint(line);
  }

  void user(String msg) => _log('USER', 'ROSE', msg);
  void ai(String msg)  => _log('AI',   'ROSE', msg);
  void sys(String msg) => _log('SYS',  'ROSE', msg);
  void mic(String msg) => _log('MIC',  'ROSE', msg);
  void vad(String msg) => _log('VAD',  'ROSE', msg);
  void tts(String msg) => _log('TTS',  'ROSE', msg);
  void stt(String msg) => _log('STT',  'ROSE', msg);
  void echo(String msg) => _log('ECHO', 'ROSE', msg);
  void btn(String msg) => _log('BTN',  'ROSE', msg);
  void err(String msg) => _log('ERR',  'ROSE', msg);
  void wrp(String msg) => _log('WRP',  'ROSE', msg);
  void cht(String msg) => _log('CHT',  'ROSE', msg);
}

final log = DebugLogger();

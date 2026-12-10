import 'dart:async';

import 'package:speech_to_text/speech_to_text.dart' as stt;

/// Reconocimiento de voz EN EL CELULAR. Solo viaja texto a la laptop (no audio).
class VoiceService {
  final stt.SpeechToText _stt = stt.SpeechToText();
  bool available = false;
  bool listening = false; // lo que el usuario quiere (el motor se reinicia solo en modo continuo)
  bool continuous = true;
  String localeId = 'es_PE';
  List<stt.LocaleName> locales = [];
  String status = '';

  void Function(String text, bool isFinal)? onText;
  void Function()? onChanged;
  bool _starting = false;

  Future<bool> init() async {
    try {
      available = await _stt.initialize(
        onStatus: _onStatus,
        onError: (e) {
          status = 'error: ${e.errorMsg}';
          onChanged?.call();
          if (listening && continuous) _scheduleRestart();
        },
      );
      if (available) {
        locales = await _stt.locales();
        localeId = _pickLocale(localeId);
      }
    } catch (_) {
      available = false;
    }
    onChanged?.call();
    return available;
  }

  String _norm(String s) => s.replaceAll('-', '_').toLowerCase();

  String _pickLocale(String want) {
    final w = _norm(want);
    for (final l in locales) {
      if (_norm(l.localeId) == w) return l.localeId;
    }
    for (final l in locales) {
      if (_norm(l.localeId).startsWith('es')) return l.localeId;
    }
    return want;
  }

  void setLocale(String id) => localeId = _pickLocale(id);

  Future<void> start() async {
    if (!available) return;
    listening = true;
    onChanged?.call();
    await _listen();
  }

  Future<void> stop() async {
    listening = false;
    try {
      await _stt.stop();
    } catch (_) {}
    onChanged?.call();
  }

  Future<void> _listen() async {
    if (_starting || _stt.isListening) return;
    _starting = true;
    try {
      await _stt.listen(
        onResult: (r) => onText?.call(r.recognizedWords, r.finalResult),
        localeId: localeId,
        listenFor: const Duration(seconds: 30),
        pauseFor: const Duration(seconds: 3),
        listenOptions: stt.SpeechListenOptions(
          partialResults: true,
          cancelOnError: false,
          listenMode: stt.ListenMode.dictation,
        ),
      );
    } catch (_) {
      // se reintenta en el próximo ciclo si sigue en modo continuo
    } finally {
      _starting = false;
    }
  }

  void _onStatus(String s) {
    status = s;
    if ((s == 'done' || s == 'notListening') && listening) {
      if (continuous) {
        _scheduleRestart();
      } else {
        listening = false; // modo "una frase"
      }
    }
    onChanged?.call();
  }

  void _scheduleRestart() {
    Future.delayed(const Duration(milliseconds: 400), () {
      if (listening && continuous) _listen();
    });
  }
}

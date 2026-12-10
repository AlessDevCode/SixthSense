import 'dart:async';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:wakelock_plus/wakelock_plus.dart';

import 'camera/camera_service.dart';
import 'core/net_utils.dart';
import 'core/protocol.dart';
import 'server/bridge_server.dart';
import 'voice/voice_service.dart';

/// Combinaciones resolución/fps/calidad pensadas para equipos modestos.
/// `set_camera` acepta {"preset": "fluido|equilibrado|nitido"}; resolution/fps/quality explícitos mandan sobre el preset.
class StreamPreset {
  final String name;
  final int width, height, fps, quality;
  const StreamPreset(this.name, this.width, this.height, this.fps, this.quality);
}

const List<StreamPreset> kPresets = [
  StreamPreset('fluido', 320, 240, 20, 65),
  StreamPreset('equilibrado', 720, 480, 15, 65),
  StreamPreset('nitido', 1280, 720, 10, 75),
];

class AppController extends ChangeNotifier {
  final CameraService camera = CameraService();
  final VoiceService voice = VoiceService();
  BridgeServer? server;

  final String pin = (Random.secure().nextInt(900000) + 100000).toString();
  List<LocalAddress> addresses = [];
  String phase = 'Iniciando...';
  String? error;
  String partial = '';
  String lastNotice = '';
  String activePreset = 'equilibrado';
  bool previewEnabled = true; // apagar la vista previa libera GPU/CPU y sube los FPS
  final List<String> log = [];
  Timer? _statsTimer;

  int _cmdId = 0;
  String _lastFinal = '';
  DateTime _lastFinalAt = DateTime.fromMillisecondsSinceEpoch(0);

  int get wsClients => server?.wsClients ?? 0;
  int get videoClients => server?.videoClients ?? 0;

  Future<void> init() async {
    try {
      phase = 'Pidiendo permisos...';
      notifyListeners();
      final st = await [Permission.camera, Permission.microphone].request();
      if (st[Permission.camera] != PermissionStatus.granted) {
        throw 'Falta el permiso de camara.';
      }
      await WakelockPlus.enable();

      addresses = await localIPv4();
      server = BridgeServer(
        pin: pin,
        infoProvider: info,
        onMessage: _onMessage,
        onClientsChanged: notifyListeners,
      );
      await server!.start();
      _log('Servidor escuchando en el puerto $kPort');

      phase = 'Detectando resoluciones soportadas...';
      notifyListeners();
      camera.onChanged = notifyListeners;
      camera.shouldEncode = () => server?.hasConsumers ?? false;
      await camera.init();
      camera.frames.listen((jpg) => server?.pushFrame(jpg));
      await applyCamera({'preset': 'equilibrado'});

      voice.onText = _onVoiceText;
      voice.onChanged = notifyListeners;
      await voice.init();

      _statsTimer = Timer.periodic(const Duration(seconds: 1), (_) {
        camera.refreshStats();
        notifyListeners();
      });
      phase = 'Listo';
    } catch (e) {
      error = '$e';
      phase = 'Error';
    }
    notifyListeners();
  }

  @override
  void dispose() {
    _statsTimer?.cancel();
    super.dispose();
  }

  // ------------------------------------------------------------ info
  double _r1(double v) => double.parse(v.toStringAsFixed(1));

  Map<String, dynamic> cameraInfo() => {
        'lens': camera.lens?.lensDirection.name,
        'sensor_orientation': camera.lens?.sensorOrientation,
        'profiles': camera.profiles.map((p) => p.toJson()).toList(),
        'current': camera.current?.id,
        'frame': [camera.frameWidth, camera.frameHeight],
        'settings': camera.settings.toJson(),
        'zoom': {'min': camera.minZoom, 'max': camera.maxZoom},
        'preset': activePreset,
        'presets': [
          for (final p in kPresets)
            {'name': p.name, 'resolution': '${p.width}x${p.height}', 'fps': p.fps, 'quality': p.quality}
        ],
        'preview': previewEnabled,
        'torch': torchInfo(),
        // estadísticas (measured_fps se conserva por compatibilidad con mobile_link.py)
        'sent_fps': _r1(camera.sentFps),
        'measured_fps': _r1(camera.sentFps),
        'encode_ms': _r1(camera.encodeMs),
        'encoder': camera.encoderName,
        'dropped_net': server?.droppedNet ?? 0,
        'consumers': server?.hasConsumers ?? false,
        'locks': {
          'focus': camera.focusLocked,
          'exposure': camera.exposureLocked,
          'focus_supported': camera.focusLockOk,
          'exposure_supported': camera.exposureLockOk,
        },
      };

  /// on = estado real; requested = lo pedido; supported = true / false / null (aún no probada).
  Map<String, dynamic> torchInfo() => {
        'on': camera.torchOn,
        'requested': camera.settings.torch,
        'supported': camera.torchSupported,
      };

  Map<String, dynamic> voiceInfo() => {
        'available': voice.available,
        'locale': voice.localeId,
        'locales': voice.locales.map((l) => l.localeId).toList(),
        'listening': voice.listening,
        'continuous': voice.continuous,
      };

  Map<String, dynamic> info() => {
        'protocol': kProtocolVersion,
        'app': 'sixthsense_mobile',
        'video_path': '/video',
        'camera': cameraInfo(),
        'voice': voiceInfo(),
      };

  // ------------------------------------------------------------ mensajes de la laptop
  Future<Map<String, dynamic>?> _onMessage(Map<String, dynamic> m) async {
    switch (m['type']) {
      case 'ping':
        return {'type': 'pong'};
      case 'get_info':
        return {'type': 'info', ...info()};
      case 'set_camera':
        await applyCamera(m);
        return {'type': 'camera_applied', ...cameraInfo()};
      case 'set_torch': // {"type":"set_torch","on":true}
        await applyTorch((m['on'] ?? m['torch']) == true);
        return {'type': 'torch_applied', ...torchInfo()};
      case 'set_voice':
        await applyVoice(m);
        return {'type': 'voice_applied', ...voiceInfo()};
      case 'notice':
        lastNotice = '${m['text'] ?? ''}';
        notifyListeners();
        return null;
      case 'ack':
        _log('✓ laptop recibió #${m['id']}');
        notifyListeners();
        return null;
      default:
        return null;
    }
  }

  // ------------------------------------------------------------ ajustes de cámara
  List<int>? _parseRes(String s) {
    final m = RegExp(r'^(\d+)\s*[xX]\s*(\d+)$').firstMatch(s.trim());
    if (m == null) return null;
    return [int.parse(m.group(1)!), int.parse(m.group(2)!)];
  }

  /// Perfil soportado más cercano (por cantidad de píxeles) a lo pedido.
  CameraProfile? _nearest(int w, int h) {
    CameraProfile? best;
    var bestDiff = 1 << 40;
    for (final p in camera.profiles) {
      final d = (p.width * p.height - w * h).abs();
      if (d < bestDiff) {
        best = p;
        bestDiff = d;
      }
    }
    return best;
  }

  /// Aplica ajustes (UI o laptop). fps/quality/preview son inmediatos; solo cambiar de
  /// resolución reinicia la cámara (~1 s). Los bloqueos de enfoque/exposición se aplican en segundo
  /// plano y, al terminar, se avisa con un `camera_applied` adicional.
  /// Si la resolución pedida no existe en el equipo, se usa la más cercana y `current` informa cuál.
  Future<void> applyCamera(Map<String, dynamic> m) async {
    StreamPreset? preset;
    if (m['preset'] is String) {
      for (final p in kPresets) {
        if (p.name == m['preset']) preset = p;
      }
    }
    if (preset != null) {
      activePreset = preset.name;
      camera.settings.fps = preset.fps;
      camera.settings.quality = preset.quality;
    }

    CameraProfile? target;
    if (m['resolution'] is String) {
      final wh = _parseRes(m['resolution'] as String);
      if (wh != null) target = _nearest(wh[0], wh[1]);
    } else if (preset != null) {
      target = _nearest(preset.width, preset.height);
    }

    var custom = false;
    if (m['fps'] is num) {
      camera.settings.fps = (m['fps'] as num).round().clamp(1, 30).toInt();
      custom = true;
    }
    if (m['quality'] is num) {
      camera.settings.quality = (m['quality'] as num).round().clamp(30, 95).toInt();
      custom = true;
    }
    if (m['resolution'] is String) custom = true;
    if (custom && preset == null) activePreset = 'personalizado';

    var locks = false;
    if (m['lock_focus'] is bool) {
      camera.settings.lockFocus = m['lock_focus'] as bool;
      locks = true;
    }
    if (m['lock_exposure'] is bool) {
      camera.settings.lockExposure = m['lock_exposure'] as bool;
      locks = true;
    }
    if (m['preview'] is bool) previewEnabled = m['preview'] as bool;

    try {
      if (target != null) await camera.start(target);
    } catch (e) {
      _log('Error de camara: $e');
    }
    if (m['torch'] is bool) await applyTorch(m['torch'] as bool);
    if (locks) {
      camera.applyLocks().then((_) {
        server?.broadcast({'type': 'camera_applied', ...cameraInfo()});
        notifyListeners();
      });
    }
    notifyListeners();
  }

  /// Linterna: la UI refleja el deseo al instante; el estado real llega cuando el hardware responde.
  Future<void> applyTorch(bool on) async {
    final f = camera.setTorch(on);
    notifyListeners();
    await f;
    if (on && camera.torchSupported == false) _log('Linterna no disponible en este equipo');
    notifyListeners();
  }

  /// Desde la UI: además avisa a la laptop conectada.
  Future<void> setTorch(bool on) async {
    await applyTorch(on);
    server?.broadcast({'type': 'torch_applied', ...torchInfo()});
  }

  void setPreview(bool v) {
    previewEnabled = v;
    notifyListeners();
  }

  Future<void> applyVoice(Map<String, dynamic> m) async {
    if (m['locale'] is String) voice.setLocale(m['locale'] as String);
    if (m['continuous'] is bool) voice.continuous = m['continuous'] as bool;
    if (m['enabled'] is bool) {
      (m['enabled'] as bool) ? await voice.start() : await voice.stop();
    }
    notifyListeners();
  }

  Future<void> toggleVoice() async {
    voice.listening ? await voice.stop() : await voice.start();
    notifyListeners();
  }

  // ------------------------------------------------------------ comandos
  void _onVoiceText(String text, bool isFinal) {
    final t = text.trim();
    if (t.isEmpty) return;
    if (!isFinal) {
      partial = t;
      server?.broadcast({'type': 'partial', 'text': t});
      notifyListeners();
      return;
    }
    final now = DateTime.now();
    if (t == _lastFinal && now.difference(_lastFinalAt).inMilliseconds < 1500) return;
    _lastFinal = t;
    _lastFinalAt = now;
    partial = '';
    sendCommand(t, 'voice');
  }

  int sendCommand(String text, String source) {
    final t = text.trim();
    if (t.isEmpty) return 0;
    final id = ++_cmdId;
    final n = server?.broadcast({
          'type': 'command',
          'id': id,
          'text': t,
          'source': source,
          'ts': DateTime.now().millisecondsSinceEpoch,
        }) ??
        0;
    _log(n > 0 ? '→ #$id "$t" ($source)' : '✗ sin laptop conectada: "$t"');
    notifyListeners();
    return n;
  }

  void _log(String s) {
    log.insert(0, s);
    if (log.length > 30) log.removeLast();
  }
}

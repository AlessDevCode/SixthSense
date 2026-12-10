import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' show Offset;

import 'package:camera/camera.dart';

import 'jpeg_encoder.dart';
import 'yuv_to_jpeg.dart';

class CameraProfile {
  final String id; // "1280x720"
  final ResolutionPreset preset;
  final int width;
  final int height;
  const CameraProfile(this.id, this.preset, this.width, this.height);

  Map<String, dynamic> toJson() =>
      {'id': id, 'preset': preset.name, 'width': width, 'height': height};
}

class CameraSettings {
  int fps;
  int quality;
  bool lockFocus;
  bool lockExposure;
  bool torch; // linterna deseada (se reaplica sola si la cámara se reinicia)
  // Bloqueos APAGADOS por defecto: el bloqueo de enfoque dispara un AF-trigger que en algunos
  // equipos (p. ej. Moto G20) termina en triggerFocusTimeout. Se activan cuando ya está encuadrado.
  CameraSettings({this.fps = 15, this.quality = 65, this.lockFocus = false, this.lockExposure = false, this.torch = false});

  Map<String, dynamic> toJson() => {
        'fps': fps,
        'quality': quality,
        'lock_focus': lockFocus,
        'lock_exposure': lockExposure,
        'torch': torch,
      };
}

/// Cámara -> JPEG, con política "siempre el frame más reciente":
///  * máximo UN frame en codificación; los que llegan mientras tanto se descartan (nada de cola);
///  * la conversión/compresión corre fuera del hilo de UI (nativo en Kotlin, o isolate como respaldo);
///  * no se codifica nada mientras no haya quien consuma el video (ahorra CPU, batería y calor).
class CameraService {
  List<CameraDescription> cameras = [];
  CameraDescription? lens;
  List<CameraProfile> profiles = [];
  CameraProfile? current;
  CameraController? controller;
  double minZoom = 1.0, maxZoom = 1.0;
  final CameraSettings settings = CameraSettings();
  void Function()? onChanged;

  /// El controlador responde si hay clientes de /video (o un /snapshot reciente).
  bool Function()? shouldEncode;

  // ---- estadísticas
  int frameWidth = 0, frameHeight = 0;
  double sentFps = 0; // FPS realmente codificados
  double encodeMs = 0; // tiempo medio por frame (envío al codificador -> JPEG listo)
  String get encoderName => _encoder.name;

  final JpegEncoder _encoder = JpegEncoder();
  final _frames = StreamController<Uint8List>.broadcast();
  Stream<Uint8List> get frames => _frames.stream;

  final Stopwatch _clock = Stopwatch()..start();
  bool _encoding = false;
  int _lastAcceptUs = 0, _winStartUs = 0, _lastDoneUs = 0, _count = 0;

  // ---- bloqueos de enfoque/exposición (nunca bloquean el flujo de frames)
  static const _lockTimeout = Duration(seconds: 3);
  bool _focusLocked = false, _exposureLocked = false;
  bool focusLockOk = true, exposureLockOk = true;
  int _focusFails = 0, _exposureFails = 0;
  bool get focusLocked => _focusLocked;
  bool get exposureLocked => _exposureLocked;
  Future<void> _lockChain = Future.value();

  // ---- linterna. torchSupported: null = aún no probada; false = la cámara rechazó el modo torch.
  // (El plugin no expone "¿tiene flash?": se averigua al primer intento de encenderla.)
  bool? torchSupported;
  bool _torchOn = false;
  bool get torchOn => _torchOn;

  // ---- control del ciclo de vida (serializado para evitar carreras entre UI y WebSocket)
  Future<void> _ctlChain = Future.value();
  CameraProfile? _wanted;

  Future<void> init() async {
    cameras = await availableCameras();
    if (cameras.isEmpty) throw 'Este dispositivo no reporta camaras.';
    lens = cameras.firstWhere(
      (c) => c.lensDirection == CameraLensDirection.back,
      orElse: () => cameras.first,
    );
    await _probeProfiles();
  }

  /// El plugin solo expone presets; cada uno se mapea al tamaño real más cercano del hardware.
  Future<void> _probeProfiles() async {
    final found = <String, CameraProfile>{};
    const presets = [
      ResolutionPreset.low,
      ResolutionPreset.medium,
      ResolutionPreset.high,
      ResolutionPreset.veryHigh,
      ResolutionPreset.ultraHigh,
    ];
    for (final p in presets) {
      final c = CameraController(lens!, p,
          enableAudio: false, imageFormatGroup: ImageFormatGroup.yuv420);
      try {
        await c.initialize();
        final s = c.value.previewSize;
        if (s != null) {
          final w = math.max(s.width, s.height).round();
          final h = math.min(s.width, s.height).round();
          found.putIfAbsent('${w}x$h', () => CameraProfile('${w}x$h', p, w, h));
        }
        minZoom = await c.getMinZoomLevel();
        maxZoom = await c.getMaxZoomLevel();
      } catch (_) {
        // preset no soportado
      } finally {
        await c.dispose();
      }
    }
    profiles = found.values.toList()
      ..sort((a, b) => (a.width * a.height).compareTo(b.width * b.height));
  }

  // ------------------------------------------------------------ ciclo de vida
  Future<void> _serial(Future<void> Function() job) {
    final next = _ctlChain.then<void>((_) => job());
    _ctlChain = next.catchError((_) {});
    return next;
  }

  /// Cambia de perfil. Si llegan varias peticiones seguidas, solo la ÚLTIMA se ejecuta
  /// y si ya es el perfil activo no hace nada (reiniciar la cámara cuesta ~1 s).
  Future<void> start(CameraProfile profile) {
    _wanted = profile;
    return _serial(() => _start(profile));
  }

  Future<void> stop() => _serial(_stop);

  Future<void> _start(CameraProfile profile) async {
    if (!identical(_wanted, profile)) return; // reemplazada por una petición más nueva
    if (current?.id == profile.id && controller?.value.isInitialized == true) return;
    await _stop();
    final c = CameraController(lens!, profile.preset,
        enableAudio: false, imageFormatGroup: ImageFormatGroup.yuv420);
    await c.initialize();
    _focusLocked = false;
    _exposureLocked = false;
    _torchOn = false; // una cámara nueva arranca con la linterna apagada
    controller = c;
    current = profile;
    await c.startImageStream(_onImage);
    onChanged?.call();
    if (settings.torch) _enqueueLock(_applyTorch); // al cambiar de perfil la linterna se vuelve a encender
    if (settings.lockFocus || settings.lockExposure) {
      // Se deja converger el AF/AE antes de bloquear; en segundo plano, sin frenar frames.
      Future.delayed(const Duration(milliseconds: 1500), applyLocks);
    }
  }

  Future<void> _stop() async {
    final c = controller;
    controller = null;
    current = null;
    _torchOn = false;
    onChanged?.call();
    if (c == null) return;
    await Future.delayed(const Duration(milliseconds: 80)); // que la UI suelte el preview
    try {
      if (c.value.isStreamingImages) await c.stopImageStream();
    } catch (_) {}
    await c.dispose();
  }

  // ------------------------------------------------------------ enfoque / exposición
  Future<void> _enqueueLock(Future<void> Function() job) {
    _lockChain = _lockChain.then<void>((_) => job()).catchError((_) {});
    return _lockChain;
  }

  /// Sincroniza el hardware con settings.lockFocus/lockExposure. Cola propia, con timeout por
  /// llamada: si el AF-trigger se cuelga, el flujo de frames sigue y tras 2 fallos se desactiva el bloqueo.
  Future<void> applyLocks() => _enqueueLock(() async {
        await _setFocusLock(settings.lockFocus);
        await _setExposureLock(settings.lockExposure);
        onChanged?.call();
      });

  /// Desbloquea, dispara AF al centro, espera y vuelve a bloquear si el bloqueo está activo.
  Future<void> refocus() => _enqueueLock(() async {
        final c = controller;
        if (c == null || !c.value.isInitialized) return;
        final relock = settings.lockFocus;
        await _setFocusLock(false);
        try {
          await c.setFocusPoint(const Offset(0.5, 0.5)).timeout(_lockTimeout);
        } catch (_) {}
        await Future.delayed(const Duration(milliseconds: 1200));
        if (relock) await _setFocusLock(true);
        onChanged?.call();
      });

  Future<void> _setFocusLock(bool lock) async {
    final c = controller;
    if (c == null || !c.value.isInitialized || !focusLockOk || _focusLocked == lock) return;
    try {
      await c.setFocusMode(lock ? FocusMode.locked : FocusMode.auto).timeout(_lockTimeout);
      _focusLocked = lock;
    } catch (_) {
      if (++_focusFails >= 2) {
        focusLockOk = false;
        settings.lockFocus = false;
      }
    }
  }

  Future<void> _setExposureLock(bool lock) async {
    final c = controller;
    if (c == null || !c.value.isInitialized || !exposureLockOk || _exposureLocked == lock) return;
    try {
      await c.setExposureMode(lock ? ExposureMode.locked : ExposureMode.auto).timeout(_lockTimeout);
      _exposureLocked = lock;
    } catch (_) {
      if (++_exposureFails >= 2) {
        exposureLockOk = false;
        settings.lockExposure = false;
      }
    }
  }

  // ------------------------------------------------------------ linterna
  /// Enciende/apaga la linterna de la cámara trasera. Guarda el deseo y, si la cámara está
  /// reiniciándose, se aplica cuando termine. Comparte la cola de hardware con enfoque/exposición,
  /// así que nunca se pisan llamadas ni se frena el flujo de frames.
  Future<void> setTorch(bool on) {
    settings.torch = on && torchSupported != false;
    onChanged?.call();
    return _enqueueLock(_applyTorch);
  }

  Future<void> _applyTorch() async {
    final want = settings.torch;
    final c = controller;
    if (c == null || !c.value.isInitialized) return; // se reaplica en _start
    if (torchSupported == false) {
      settings.torch = false;
      return;
    }
    if (_torchOn == want) return;
    try {
      await c.setFlashMode(want ? FlashMode.torch : FlashMode.off).timeout(_lockTimeout);
      _torchOn = want;
      if (want) torchSupported = true;
    } catch (_) {
      if (want) {
        torchSupported = false; // sin linterna (o el equipo la rechaza)
        settings.torch = false;
      }
    }
    onChanged?.call();
  }

  // ------------------------------------------------------------ frames
  void _onImage(CameraImage img) {
    if (_encoding) return; // un frame en proceso: este se descarta (no hay cola)
    final gate = shouldEncode;
    if (gate != null && !gate()) return; // nadie mirando: no se gasta CPU
    final nowUs = _clock.elapsedMicroseconds;
    // 0.85: tolerancia a la irregularidad de la cámara (30 fps nominales); sin ella un objetivo de
    // 15 fps caía a ~10 porque un frame llegaba 1 ms "antes de tiempo" y se perdía el siguiente.
    final gapUs = (1000000 / settings.fps * 0.85).round();
    if (nowUs - _lastAcceptUs < gapUs) return;
    if (img.planes.length < 3) return;
    _encoding = true;
    _lastAcceptUs = nowUs;
    frameWidth = img.width;
    frameHeight = img.height;

    final p0 = img.planes[0], p1 = img.planes[1], p2 = img.planes[2];
    final frame = YuvFrame(
      width: img.width,
      height: img.height,
      y: p0.bytes, // sin copias: el plugin entrega un búfer nuevo por frame
      u: p1.bytes,
      v: p2.bytes,
      yRowStride: p0.bytesPerRow,
      uvRowStride: p1.bytesPerRow,
      uvPixelStride: p1.bytesPerPixel ?? 1,
      quality: settings.quality,
    );
    _encoder.encode(frame).then<void>((jpg) {
      final done = _clock.elapsedMicroseconds;
      final ms = (done - nowUs) / 1000.0;
      encodeMs = encodeMs == 0 ? ms : 0.8 * encodeMs + 0.2 * ms;
      _count++;
      _lastDoneUs = done;
      if (_winStartUs == 0) _winStartUs = done;
      if (done - _winStartUs >= 1000000) {
        sentFps = _count * 1000000 / (done - _winStartUs);
        _count = 0;
        _winStartUs = done;
      }
      if (!_frames.isClosed) _frames.add(jpg);
    }).catchError((_) {}).whenComplete(() => _encoding = false);
  }

  /// Llamar ~1 vez por segundo: pone los FPS a 0 si hace rato que no se codifica nada.
  void refreshStats() {
    if (_clock.elapsedMicroseconds - _lastDoneUs > 2000000) {
      sentFps = 0;
      _count = 0;
      _winStartUs = 0;
    }
  }
}

import 'dart:typed_data';

import 'package:flutter/services.dart';

import 'yuv_to_jpeg.dart';

/// YUV -> JPEG. Usa el codificador NATIVO (Kotlin, ver MainActivity.kt: YuvImage.compressToJpeg,
/// en un hilo propio) y, si el canal no existe, cae al codificador en Dart (mucho más lento).
class JpegEncoder {
  static const MethodChannel _ch = MethodChannel('sixthsense/jpeg');
  bool _native = true;

  String get name => _native ? 'nativo' : 'dart';

  Future<Uint8List> encode(YuvFrame f) async {
    if (_native) {
      try {
        final r = await _ch.invokeMethod<Uint8List>('encode', {
          'width': f.width,
          'height': f.height,
          'y': f.y,
          'u': f.u,
          'v': f.v,
          'yRowStride': f.yRowStride,
          'uvRowStride': f.uvRowStride,
          'uvPixelStride': f.uvPixelStride,
          'quality': f.quality,
        });
        if (r != null) return r;
      } on MissingPluginException {
        _native = false; // MainActivity.kt sin aplicar: se usa el respaldo en Dart
      }
    }
    return yuvToJpeg(f);
  }
}

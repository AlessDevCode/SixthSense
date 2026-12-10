import 'dart:typed_data';

import 'package:flutter/foundation.dart' show compute;
import 'package:image/image.dart' as img;

/// Datos mínimos de un CameraImage YUV_420_888 (se copian para poder enviarlos a otro isolate).
class YuvFrame {
  final int width;
  final int height;
  final Uint8List y;
  final Uint8List u;
  final Uint8List v;
  final int yRowStride;
  final int uvRowStride;
  final int uvPixelStride;
  final int quality;
  const YuvFrame({
    required this.width,
    required this.height,
    required this.y,
    required this.u,
    required this.v,
    required this.yRowStride,
    required this.uvRowStride,
    required this.uvPixelStride,
    required this.quality,
  });
}

int _c(int v) => v < 0 ? 0 : (v > 255 ? 255 : v);

Uint8List _encode(YuvFrame f) {
  final w = f.width, h = f.height;
  final rgb = Uint8List(w * h * 3);
  var o = 0;
  for (var y = 0; y < h; y++) {
    final yRow = y * f.yRowStride;
    final uvRow = (y >> 1) * f.uvRowStride;
    for (var x = 0; x < w; x++) {
      final yy = f.y[yRow + x];
      final uvIdx = uvRow + (x >> 1) * f.uvPixelStride;
      final u = f.u[uvIdx] - 128;
      final v = f.v[uvIdx] - 128;
      rgb[o++] = _c(yy + ((1436 * v) >> 10));
      rgb[o++] = _c(yy - ((352 * u + 731 * v) >> 10));
      rgb[o++] = _c(yy + ((1814 * u) >> 10));
    }
  }
  final image = img.Image.fromBytes(
    width: w,
    height: h,
    bytes: rgb.buffer,
    numChannels: 3,
  );
  return Uint8List.fromList(img.encodeJpg(image, quality: f.quality));
}

/// Convierte en un isolate aparte para no bloquear la interfaz.
/// OJO: esta ruta en Dart puro limita los FPS (ver README, "Siguiente paso: Kotlin").
Future<Uint8List> yuvToJpeg(YuvFrame f) => compute(_encode, f);

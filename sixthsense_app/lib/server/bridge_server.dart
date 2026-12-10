import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import '../core/protocol.dart';

typedef MessageHandler = Future<Map<String, dynamic>?> Function(Map<String, dynamic> msg);

class _VideoClient {
  _VideoClient(this.socket);
  final Socket socket;
  bool busy = false; // hay un frame en vuelo hacia este cliente
}

/// Servidor HTTP/WebSocket EN EL CELULAR (la laptop es el cliente):
///   GET /info  /snapshot  /video (MJPEG)  /ws (control)
/// Todas piden HTTP Basic (usuario fijo + PIN).
///
/// /video va por un socket "desprendido" de HttpServer: sin chunked, con TCP_NODELAY y con el
/// búfer de envío acotado. Un cliente lento se salta frames (siempre recibe el MÁS reciente)
/// en lugar de acumular una cola que se traduce en segundos de retraso.
class BridgeServer {
  BridgeServer({
    required this.pin,
    required this.infoProvider,
    required this.onMessage,
    this.onClientsChanged,
  });

  final String pin;
  final Map<String, dynamic> Function() infoProvider;
  final MessageHandler onMessage;
  final void Function()? onClientsChanged;

  HttpServer? _server;
  final Set<_VideoClient> _video = {};
  final Set<WebSocket> _sockets = {};
  Uint8List? _lastJpeg;
  Uint8List? _lastPacket;
  DateTime _lastJpegAt = DateTime.fromMillisecondsSinceEpoch(0);
  DateTime _snapshotUntil = DateTime.fromMillisecondsSinceEpoch(0);

  int droppedNet = 0; // frames descartados porque el cliente seguía recibiendo el anterior
  int framesSent = 0;

  int get videoClients => _video.length;
  int get wsClients => _sockets.length;

  /// ¿Alguien necesita frames ahora mismo? (cliente de /video o un /snapshot reciente)
  bool get hasConsumers => _video.isNotEmpty || DateTime.now().isBefore(_snapshotUntil);

  Future<void> start() async {
    _server = await HttpServer.bind(InternetAddress.anyIPv4, kPort, shared: true);
    _server!.listen(_handle, onError: (_) {});
  }

  Future<void> stop() async {
    for (final ws in _sockets.toList()) {
      await ws.close();
    }
    for (final c in _video.toList()) {
      _drop(c);
    }
    await _server?.close(force: true);
  }

  bool _authorized(HttpRequest r) {
    final h = r.headers.value(HttpHeaders.authorizationHeader);
    if (h == null || !h.startsWith('Basic ')) return false;
    try {
      return utf8.decode(base64.decode(h.substring(6))) == '$kAuthUser:$pin';
    } catch (_) {
      return false;
    }
  }

  Future<void> _handle(HttpRequest req) async {
    try {
      if (!_authorized(req)) {
        req.response.statusCode = HttpStatus.unauthorized;
        req.response.headers.set(HttpHeaders.wwwAuthenticateHeader, 'Basic realm="SixthSense"');
        await req.response.close();
        return;
      }
      switch (req.uri.path) {
        case '/info':
          req.response.headers.contentType = ContentType.json;
          req.response.write(jsonEncode(infoProvider()));
          await req.response.close();
          break;
        case '/snapshot':
          final f = await _snapshot();
          if (f == null) {
            req.response.statusCode = HttpStatus.serviceUnavailable;
          } else {
            req.response.headers.contentType = ContentType('image', 'jpeg');
            req.response.add(f);
          }
          await req.response.close();
          break;
        case '/video':
          await _startVideo(req);
          break;
        case '/ws':
          final ws = await WebSocketTransformer.upgrade(req);
          _attach(ws);
          break;
        default:
          req.response.statusCode = HttpStatus.notFound;
          await req.response.close();
      }
    } catch (_) {
      try {
        await req.response.close();
      } catch (_) {}
    }
  }

  Future<Uint8List?> _snapshot() async {
    final t0 = DateTime.now();
    _snapshotUntil = t0.add(const Duration(seconds: 5)); // despierta el codificador
    if (_lastJpeg != null && t0.difference(_lastJpegAt).inMilliseconds < 1000) return _lastJpeg;
    for (var i = 0; i < 20; i++) {
      await Future.delayed(const Duration(milliseconds: 100));
      if (_lastJpeg != null && _lastJpegAt.isAfter(t0)) return _lastJpeg;
    }
    return null;
  }

  // ---------------------------------------------------------------- video
  Future<void> _startVideo(HttpRequest req) async {
    final Socket socket = await req.response.detachSocket(writeHeaders: false);
    try {
      socket.setOption(SocketOption.tcpNoDelay, true); // sin retardo de Nagle
    } catch (_) {}
    try {
      // SO_SNDBUF acotado (SOL_SOCKET=1, SO_SNDBUF=7 en Linux/Android): el kernel no puede
      // esconder muchos frames viejos en su búfer si la red va lenta.
      socket.setRawOption(RawSocketOption.fromInt(1, 7, 256 * 1024));
    } catch (_) {}

    final client = _VideoClient(socket);
    socket.add(utf8.encode('HTTP/1.1 200 OK\r\n'
        'Content-Type: multipart/x-mixed-replace; boundary=frame\r\n'
        'Cache-Control: no-cache, no-store\r\n'
        'Pragma: no-cache\r\n'
        'Connection: close\r\n\r\n'));
    _video.add(client);
    onClientsChanged?.call();
    socket.listen((_) {}, onDone: () => _drop(client), onError: (_) => _drop(client), cancelOnError: true);
    socket.done.catchError((_) {}).whenComplete(() => _drop(client));
    final p = _lastPacket;
    if (p != null) _send(client, p);
  }

  void _drop(_VideoClient c) {
    if (_video.remove(c)) onClientsChanged?.call();
    try {
      c.socket.destroy();
    } catch (_) {}
  }

  void _send(_VideoClient c, Uint8List packet) {
    if (c.busy) {
      droppedNet++;
      return;
    }
    c.busy = true;
    try {
      c.socket.add(packet);
      c.socket.flush().then<void>((_) {
        c.busy = false;
        framesSent++;
      }).catchError((_) => _drop(c));
    } catch (_) {
      _drop(c);
    }
  }

  /// Un único buffer por frame (cabecera MJPEG + JPEG + CRLF) compartido por todos los clientes.
  void pushFrame(Uint8List jpeg) {
    _lastJpeg = jpeg;
    _lastJpegAt = DateTime.now();
    if (_video.isEmpty) {
      _lastPacket = null;
      return;
    }
    final head = utf8.encode(
        '--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ${jpeg.length}\r\n\r\n');
    final packet = Uint8List(head.length + jpeg.length + 2);
    packet.setRange(0, head.length, head);
    packet.setRange(head.length, head.length + jpeg.length, jpeg);
    packet[packet.length - 2] = 13;
    packet[packet.length - 1] = 10;
    _lastPacket = packet;
    for (final c in _video.toList()) {
      _send(c, packet);
    }
  }

  // ------------------------------------------------------------ websocket
  void _attach(WebSocket ws) {
    ws.pingInterval = const Duration(seconds: 10);
    _sockets.add(ws);
    onClientsChanged?.call();
    ws.add(jsonEncode({'type': 'hello', ...infoProvider()}));
    ws.listen(
      (data) async {
        try {
          final msg = jsonDecode(data as String);
          if (msg is Map<String, dynamic>) {
            final reply = await onMessage(msg);
            if (reply != null) ws.add(jsonEncode(reply));
          }
        } catch (_) {}
      },
      onDone: () {
        _sockets.remove(ws);
        onClientsChanged?.call();
      },
      onError: (_) {
        _sockets.remove(ws);
        onClientsChanged?.call();
      },
      cancelOnError: true,
    );
  }

  int broadcast(Map<String, dynamic> msg) {
    final s = jsonEncode(msg);
    var n = 0;
    for (final ws in _sockets.toList()) {
      try {
        ws.add(s);
        n++;
      } catch (_) {}
    }
    return n;
  }
}

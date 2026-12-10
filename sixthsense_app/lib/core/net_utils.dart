import 'dart:io';

class LocalAddress {
  final String iface;
  final String ip;
  final String kind;
  const LocalAddress(this.iface, this.ip, this.kind);
}

String _kindOf(String name) {
  final n = name.toLowerCase();
  if (n.startsWith('wlan')) return 'Wi-Fi (misma red)';
  if (n.startsWith('ap') || n.startsWith('swlan')) return 'Hotspot del celular';
  if (n.startsWith('rndis') || n.startsWith('usb')) return 'USB tethering';
  if (n.startsWith('rmnet') || n.startsWith('ccmni')) return 'Datos moviles (no sirve para la laptop)';
  return 'Otra';
}

/// Todas las IPv4 del celular (sin loopback). Con hotspot activo suele aparecer
/// una interfaz "ap0"/"swlan0" (p. ej. 192.168.43.1) a la que se conecta la laptop.
Future<List<LocalAddress>> localIPv4() async {
  final result = <LocalAddress>[];
  try {
    final ifaces = await NetworkInterface.list(
      type: InternetAddressType.IPv4,
      includeLoopback: false,
      includeLinkLocal: false,
    );
    for (final i in ifaces) {
      for (final a in i.addresses) {
        result.add(LocalAddress(i.name, a.address, _kindOf(i.name)));
      }
    }
  } catch (_) {}
  return result;
}

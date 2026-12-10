import 'package:camera/camera.dart';
import 'package:flutter/material.dart';

import '../app_controller.dart';
import '../core/protocol.dart';

// ------------------------------------------------------------------ helpers de presentación
const _hintStyle = TextStyle(fontSize: 12.5, color: Colors.white70);

Widget _section(String title, List<Widget> children, {String? hint}) => Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
            if (hint != null)
              Padding(padding: const EdgeInsets.only(top: 4), child: Text(hint, style: _hintStyle)),
            const SizedBox(height: 8),
            ...children,
          ],
        ),
      ),
    );

Widget _expand(String title, List<Widget> children, {bool open = false}) => Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ExpansionTile(
        title: Text(title, style: const TextStyle(fontWeight: FontWeight.bold)),
        initiallyExpanded: open,
        childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        children: children,
      ),
    );

Widget _pill(IconData icon, String text, Color color) => Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: color.withAlpha(40),
        border: Border.all(color: color),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        Icon(icon, size: 14, color: color),
        const SizedBox(width: 6),
        Text(text, style: const TextStyle(fontSize: 12.5)),
      ]),
    );

/// Mantiene vivo el contenido de cada pestaña (p. ej. lo escrito en el cuadro de comandos).
class _KeepAlive extends StatefulWidget {
  const _KeepAlive({required this.child});
  final Widget child;
  @override
  State<_KeepAlive> createState() => _KeepAliveState();
}

class _KeepAliveState extends State<_KeepAlive> with AutomaticKeepAliveClientMixin {
  @override
  bool get wantKeepAlive => true;
  @override
  Widget build(BuildContext context) {
    super.build(context);
    return widget.child;
  }
}

// ------------------------------------------------------------------ página principal
class HomePage extends StatefulWidget {
  const HomePage({super.key, required this.c});
  final AppController c;
  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> with SingleTickerProviderStateMixin {
  late final TabController _tab = TabController(length: 4, vsync: this);
  AppController get c => widget.c;

  @override
  void initState() {
    super.initState();
    _tab.addListener(() => setState(() {}));
  }

  @override
  void dispose() {
    _tab.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('SixthSense móvil'),
        bottom: TabBar(
          controller: _tab,
          tabs: const [
            Tab(icon: Icon(Icons.wifi), text: 'Conexión'),
            Tab(icon: Icon(Icons.videocam), text: 'Cámara'),
            Tab(icon: Icon(Icons.mic), text: 'Voz'),
            Tab(icon: Icon(Icons.tune), text: 'Avanzado'),
          ],
        ),
      ),
      body: SafeArea(
        child: ListenableBuilder(
          listenable: c,
          builder: (context, _) => Column(
            children: [
              _StatusBar(c: c),
              Expanded(
                child: TabBarView(
                  controller: _tab,
                  children: [
                    _KeepAlive(child: _ConnectionTab(c: c)),
                    // La vista previa solo se dibuja mientras se mira la pestaña Cámara.
                    _KeepAlive(child: _CameraTab(c: c, showPreview: _tab.index == 1)),
                    _KeepAlive(child: _VoiceTab(c: c)),
                    _KeepAlive(child: _AdvancedTab(c: c)),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// ------------------------------------------------------------------ estado de un vistazo
class _StatusBar extends StatelessWidget {
  const _StatusBar({required this.c});
  final AppController c;

  @override
  Widget build(BuildContext context) {
    final cam = c.camera;
    final linked = c.wsClients > 0;
    final videoOnly = !linked && c.videoClients > 0;
    final link = linked ? 'Conectado' : (videoOnly ? 'Solo video' : 'Esperando laptop');
    final linkColor =
        linked ? Colors.greenAccent : (videoOnly ? Colors.lightBlueAccent : Colors.orangeAccent);

    String torch;
    if (cam.torchSupported == false) {
      torch = 'no disponible';
    } else if (cam.settings.torch && !cam.torchOn) {
      torch = 'encendiendo…';
    } else {
      torch = cam.torchOn ? 'encendida' : 'apagada';
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(spacing: 8, runSpacing: 6, children: [
            _pill(linked ? Icons.link : Icons.link_off, link, linkColor),
            _pill(Icons.videocam, '${c.activePreset} · ${cam.current?.id ?? '—'} · ${cam.settings.fps} fps',
                Colors.tealAccent),
            _pill(cam.torchOn ? Icons.flashlight_on : Icons.flashlight_off, 'Linterna: $torch',
                cam.torchOn ? Colors.amberAccent : Colors.grey),
          ]),
          if (c.phase != 'Listo' && c.error == null)
            Padding(padding: const EdgeInsets.only(top: 4), child: Text(c.phase, style: _hintStyle)),
          if (c.error != null)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(c.error!, style: const TextStyle(color: Colors.redAccent)),
            ),
        ],
      ),
    );
  }
}

// ------------------------------------------------------------------ pestaña: Conexión
class _ConnectionTab extends StatelessWidget {
  const _ConnectionTab({required this.c});
  final AppController c;

  @override
  Widget build(BuildContext context) {
    return ListView(padding: const EdgeInsets.all(12), children: [
      _section(
        'Conexión con la laptop',
        [
          Text('Usuario: $kAuthUser   ·   PIN: ${c.pin}',
              style: const TextStyle(fontWeight: FontWeight.bold)),
          Text('Control (WebSocket): ${c.wsClients}   ·   Video: ${c.videoClients}'),
          const SizedBox(height: 8),
          if (c.addresses.isEmpty)
            const Text('Sin IPv4 de red: conecta el Wi-Fi, activa el hotspot o usa USB.'),
          for (final a in c.addresses)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: SelectableText(
                  '${a.kind} (${a.iface})\nhttp://$kAuthUser:${c.pin}@${a.ip}:$kPort/video'),
            ),
        ],
        hint: 'La laptop se conecta a este celular. Copia la dirección de tu red y úsala con '
            'python main.py --source <dirección>.',
      ),
      _section(
        'Por USB (sin Wi-Fi)',
        [
          Text('En la laptop:\nadb forward tcp:$kPort tcp:$kPort\n'
              'http://$kAuthUser:${c.pin}@127.0.0.1:$kPort/video'),
        ],
        hint: 'Más estable y con menos retraso. Requiere depuración USB activada.',
      ),
    ]);
  }
}

// ------------------------------------------------------------------ pestaña: Cámara + Linterna
class _CameraTab extends StatelessWidget {
  const _CameraTab({required this.c, required this.showPreview});
  final AppController c;
  final bool showPreview;

  @override
  Widget build(BuildContext context) {
    final cam = c.camera;
    final ctrl = cam.controller;
    final ids = cam.profiles.map((p) => p.id).toList();
    final cur = cam.current?.id;

    final torchUnavailable = cam.torchSupported == false;
    final torchSubtitle = torchUnavailable
        ? 'No disponible en este equipo'
        : (cam.settings.torch && !cam.torchOn
            ? 'Encendiendo…'
            : (cam.torchOn ? 'Encendida' : 'Apagada'));

    return ListView(padding: const EdgeInsets.all(12), children: [
      _section('Linterna', [
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          secondary: Icon(cam.torchOn ? Icons.flashlight_on : Icons.flashlight_off,
              size: 32, color: cam.torchOn ? Colors.amberAccent : null),
          title: const Text('Linterna (cámara trasera)', style: TextStyle(fontWeight: FontWeight.bold)),
          subtitle: Text(torchSubtitle),
          value: cam.settings.torch,
          onChanged: torchUnavailable ? null : c.setTorch,
        ),
      ], hint: 'Ayuda con poca luz. Se mantiene al cambiar de perfil (se reenciende sola).'),
      _section('Cámara', [
        if (showPreview && c.previewEnabled && ctrl != null && ctrl.value.isInitialized)
          SizedBox(height: 200, child: Center(child: RepaintBoundary(child: CameraPreview(ctrl)))),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Vista previa'),
          subtitle: const Text('Apágala para ganar FPS; el video a la laptop no se ve afectado.'),
          value: c.previewEnabled,
          onChanged: c.setPreview,
        ),
        const Text('Perfil'),
        Wrap(spacing: 8, children: [
          for (final p in kPresets)
            ChoiceChip(
              label: Text('${p.name} ${p.width}x${p.height}'),
              selected: c.activePreset == p.name,
              onSelected: (_) => c.applyCamera({'preset': p.name}),
            ),
        ]),
        Row(children: [
          const Text('Resolución: '),
          DropdownButton<String>(
            value: ids.contains(cur) ? cur : null,
            hint: const Text('—'),
            items: [for (final id in ids) DropdownMenuItem(value: id, child: Text(id))],
            onChanged: (v) {
              if (v != null) c.applyCamera({'resolution': v});
            },
          ),
        ]),
        Text('Enviando ${cam.sentFps.toStringAsFixed(1)} fps',
            style: const TextStyle(fontWeight: FontWeight.bold)),
        Text(c.videoClients > 0
            ? 'La laptop está recibiendo video.'
            : 'Nadie está viendo el video: la cámara no codifica (ahorra batería).'),
        if (cam.encoderName == 'dart')
          const Text('⚠ Codificador en Dart (lento). Revisa MainActivity.kt (docs/android_setup.md).',
              style: TextStyle(color: Colors.orangeAccent)),
      ], hint: 'fluido = más FPS y menos detalle · nítido = más detalle y menos FPS.'),
    ]);
  }
}

// ------------------------------------------------------------------ pestaña: Voz y comandos
class _VoiceTab extends StatelessWidget {
  const _VoiceTab({required this.c});
  final AppController c;

  @override
  Widget build(BuildContext context) {
    final v = c.voice;
    final es = v.locales.where((l) => l.localeId.toLowerCase().startsWith('es')).toList();
    final ids = es.map((l) => l.localeId).toList();
    return ListView(padding: const EdgeInsets.all(12), children: [
      _section('Voz', [
        if (!v.available)
          const Text('Reconocimiento de voz no disponible (permiso de micrófono o servicio de Google).'),
        FilledButton.icon(
          onPressed: v.available ? c.toggleVoice : null,
          icon: Icon(v.listening ? Icons.mic : Icons.mic_none),
          label: Text(v.listening ? 'Escuchando (tocar para pausar)' : 'Escuchar'),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Escucha continua'),
          subtitle: const Text('Si la apagas, escucha una sola frase por pulsación.'),
          value: v.continuous,
          onChanged: (x) => c.applyVoice({'continuous': x}),
        ),
        if (ids.isNotEmpty)
          Row(children: [
            const Text('Idioma: '),
            DropdownButton<String>(
              value: ids.contains(v.localeId) ? v.localeId : null,
              hint: Text(v.localeId),
              items: [for (final id in ids) DropdownMenuItem(value: id, child: Text(id))],
              onChanged: (x) {
                if (x != null) c.applyVoice({'locale': x});
              },
            ),
          ]),
        if (c.partial.isNotEmpty) Text('… ${c.partial}'),
      ], hint: 'El reconocimiento ocurre en el celular; a la laptop solo viaja el texto.'),
      _CommandCard(c: c),
    ]);
  }
}

class _CommandCard extends StatefulWidget {
  const _CommandCard({required this.c});
  final AppController c;
  @override
  State<_CommandCard> createState() => _CommandCardState();
}

class _CommandCardState extends State<_CommandCard> {
  final _text = TextEditingController();

  void _send(String t, String source) {
    widget.c.sendCommand(t, source);
    if (source == 'text') _text.clear();
  }

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return _section('Comandos', [
      Row(children: [
        Expanded(
          child: FilledButton.icon(
            onPressed: () => _send('Proceder', 'text'),
            icon: const Icon(Icons.check),
            label: const Text('Proceder'),
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: OutlinedButton.icon(
            onPressed: () => _send('Cancelar', 'text'),
            icon: const Icon(Icons.close),
            label: const Text('Cancelar'),
          ),
        ),
      ]),
      Container(
        margin: const EdgeInsets.only(top: 8),
        padding: const EdgeInsets.all(8),
        decoration: BoxDecoration(color: Colors.black26, borderRadius: BorderRadius.circular(8)),
        child: const Text(
          'Cuando un comando va a modificar archivos (crear carpeta, mover, eliminar), la laptop '
          'primero muestra una vista previa y espera tu respuesta. «Proceder» lo ejecuta y '
          '«Cancelar» lo descarta. Si no respondes en unos 20 s, se descarta solo.',
          style: _hintStyle,
        ),
      ),
      const SizedBox(height: 8),
      Wrap(spacing: 8, children: [
        for (final w in const ['listar', 'ayuda'])
          ActionChip(label: Text(w), onPressed: () => _send(w, 'text')),
      ]),
      TextField(
        controller: _text,
        decoration: InputDecoration(
          hintText: 'mover captura 1 a calculos',
          helperText: 'Escribe un comando y envíalo; la laptop lo trata como si lo escribieras en su terminal.',
          helperMaxLines: 2,
          suffixIcon: IconButton(icon: const Icon(Icons.send), onPressed: () => _send(_text.text, 'text')),
        ),
        onSubmitted: (t) => _send(t, 'text'),
      ),
      if (widget.c.lastNotice.isNotEmpty) ...[
        const SizedBox(height: 8),
        const Text('Respuesta de la laptop:'),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(8),
          color: Colors.black26,
          child: Text(widget.c.lastNotice, style: const TextStyle(fontFamily: 'monospace', fontSize: 12)),
        ),
      ],
    ]);
  }
}

// ------------------------------------------------------------------ pestaña: Avanzado
class _AdvancedTab extends StatelessWidget {
  const _AdvancedTab({required this.c});
  final AppController c;

  @override
  Widget build(BuildContext context) {
    final cam = c.camera;
    return ListView(padding: const EdgeInsets.all(12), children: [
      const Padding(
        padding: EdgeInsets.only(bottom: 8),
        child: Text('Ajustes finos y diagnóstico. Úsalos solo si el video va lento o la imagen '
            'cambia de brillo; lo de uso diario está en las otras pestañas.', style: _hintStyle),
      ),
      _expand('Rendimiento del stream', [
        Text('FPS objetivo: ${cam.settings.fps}'),
        Slider(
          min: 1,
          max: 30,
          divisions: 29,
          value: cam.settings.fps.toDouble(),
          onChanged: (v) => c.applyCamera({'fps': v.round()}),
        ),
        Text('Calidad JPEG: ${cam.settings.quality}'),
        Slider(
          min: 30,
          max: 95,
          divisions: 65,
          value: cam.settings.quality.toDouble(),
          onChanged: (v) => c.applyCamera({'quality': v.round()}),
        ),
        const Text('Más FPS y menos calidad = video más fluido. Los cambios se aplican al instante.',
            style: _hintStyle),
      ], open: true),
      _expand('Enfoque y exposición', [
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Bloquear enfoque'),
          subtitle: cam.focusLockOk ? null : const Text('No soportado en este equipo (desactivado)'),
          value: cam.settings.lockFocus,
          onChanged: cam.focusLockOk ? (v) => c.applyCamera({'lock_focus': v}) : null,
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Bloquear exposición'),
          subtitle: cam.exposureLockOk ? null : const Text('No soportado en este equipo (desactivado)'),
          value: cam.settings.lockExposure,
          onChanged: cam.exposureLockOk ? (v) => c.applyCamera({'lock_exposure': v}) : null,
        ),
        OutlinedButton.icon(
          onPressed: cam.refocus,
          icon: const Icon(Icons.center_focus_strong),
          label: const Text('Reenfocar'),
        ),
        const SizedBox(height: 4),
        const Text('Bloquear evita que la imagen "respire". Actívalo cuando la hoja ya esté encuadrada.',
            style: _hintStyle),
      ]),
      _expand('Diagnóstico', [
        Text('Codificación: ${cam.encodeMs.toStringAsFixed(0)} ms por frame · encoder ${cam.encoderName}'),
        Text('Frame real: ${cam.frameWidth}x${cam.frameHeight} · sensor ${cam.lens?.sensorOrientation ?? '?'}°'),
        Text('Frames descartados por red: ${c.server?.droppedNet ?? 0}'),
        Text('Bloqueos: enfoque ${cam.focusLocked ? 'sí' : 'no'} · exposición ${cam.exposureLocked ? 'sí' : 'no'}'),
      ]),
      _expand('Registro', [
        if (c.log.isEmpty) const Text('Sin eventos todavía.', style: _hintStyle),
        for (final l in c.log)
          Text(l, style: const TextStyle(fontFamily: 'monospace', fontSize: 12)),
      ]),
    ]);
  }
}

# Protocolo SixthSense móvil <-> escritorio (v1)

El **celular es el servidor** (puerto 8080). La laptop solo hace conexiones salientes.
Autenticación: HTTP Basic, usuario `sixthsense`, contraseña = PIN que muestra la app.

| Ruta | Uso |
|---|---|
| `GET /info` | JSON con capacidades y estado (cámara, perfiles, voz, ajustes) |
| `GET /video` | MJPEG `multipart/x-mixed-replace; boundary=frame` -> `python main.py --source http://sixthsense:PIN@IP:8080/video` |
| `GET /snapshot` | Último frame JPEG |
| `GET /ws` | WebSocket de control (mensajes JSON, abajo) |

## Celular -> laptop
- `{"type":"hello", ...info}` al conectar.
- `{"type":"command","id":N,"text":"mover captura 1 a calculos","source":"voice|text","ts":ms}` (texto final).
- `{"type":"partial","text":"..."}` transcripción parcial (solo informativa).
- `{"type":"camera_applied", ...camera}` / `{"type":"voice_applied", ...voice}` tras un `set_*`.
- `{"type":"info", ...}` / `{"type":"pong"}`.

## Laptop -> celular
- `{"type":"ack","id":N}` comando recibido.
- `{"type":"set_camera","resolution":"1280x720","fps":15,"quality":75,"lock_focus":true,"lock_exposure":true}`
  (todos opcionales; el celular valida contra su hardware y responde `camera_applied` con lo realmente aplicado).
- `{"type":"set_voice","locale":"es_PE","continuous":true,"enabled":true}`.
- `{"type":"notice","kind":"preview|result","text":"..."}` texto que el celular muestra (vista previa de "Proceder", resultado).
- `{"type":"get_info"}` / `{"type":"ping"}`.

## Regla de coordinación
El celular **propone** (capacidades en `/info`), la laptop **elige**, el celular **aplica y confirma**.
Los `width/height/fps` de `CameraConfig` en config.py se ignoran con URL (ya documentado), así que no hay conflicto;
`rotation` y `stale_timeout_s` siguen aplicando del lado de la laptop.

## Linterna (añadido, compatible hacia atrás)
- Laptop -> celular: `{"type":"set_torch","on":true}` (también vale `"torch":true` dentro de `set_camera`).
- Celular -> laptop: `{"type":"torch_applied","on":bool,"requested":bool,"supported":true|false|null}`
  `on` = estado real; `requested` = lo pedido (puede diferir unos instantes si la cámara se está reiniciando);
  `supported` = `null` mientras no se haya probado, `false` si el equipo rechazó el modo linterna.
- `/info` y los mensajes `camera_applied` incluyen `camera.torch` con el mismo contenido.
- Al cambiar de perfil (reinicio de cámara) la linterna se apaga un instante y se vuelve a encender sola.
- Mensajes desconocidos se ignoran: `mobile_link.py` actual sigue funcionando sin cambios.

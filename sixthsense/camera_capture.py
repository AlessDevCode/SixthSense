"""
camera_capture.py
=================
Captura de video en un hilo aparte. La fuente puede ser:
    - un ÍNDICE numérico (int)  -> webcam local, p. ej. 0
    - una URL (str)             -> stream de red (celular), p. ej. "http://192.168.1.50:8080/video"

¿Por qué un hilo? cv2.VideoCapture.read() bloquea hasta que llega un frame y
los drivers/streams acumulan un búfer: si el procesamiento tarda, la imagen se
va quedando "atrasada" (lag). Con un hilo que lee continuamente y guarda solo
el ÚLTIMO frame, el programa principal siempre ve la imagen más reciente.

Robustez para streams de red:
    - Se usa el backend FFMPEG de forma explícita (si está disponible) con
      tiempos de espera, para que una URL inalcanzable no congele el programa.
    - Si el stream se corta (Wi-Fi, app del celular cerrada), el hilo
      reconecta solo. Mientras no hay señal, read() devuelve (False, None):
      así nunca se procesa ni se captura un frame viejo "congelado".

Uso:
    cam = CameraCapture(config.camera)
    cam.start()
    ok, frame = cam.read()      # espera (poco) a que llegue un frame NUEVO
    cam.stop()
"""
import platform
import re
import sys
import threading
import time
from typing import Union

import cv2

from config import CameraConfig

# Rotaciones soportadas (grados horarios -> constante de OpenCV; None = sin rotar)
_ROTATIONS = {
    0: None,
    90: cv2.ROTATE_90_CLOCKWISE,
    180: cv2.ROTATE_180,
    270: cv2.ROTATE_90_COUNTERCLOCKWISE,
}


def normalize_source(source: Union[int, str]) -> Union[int, str]:
    """Texto numérico -> int (índice de webcam). Otro texto se deja como URL/ruta."""
    if isinstance(source, str):
        s = source.strip()
        if not s:
            raise ValueError("La fuente de video está vacía (índice o URL).")
        return int(s) if s.isdigit() else s
    return int(source)


def _mask_credentials(url: str) -> str:
    """Oculta usuario:clave de 'http://usuario:clave@host/...' para no filtrarlas en mensajes."""
    return re.sub(r"(://)[^/@\s]+@", r"\1***@", url)


class CameraCapture:
    # Lecturas fallidas seguidas antes de reconectar. En streams cada fallo ya puede
    # haber esperado el timeout de lectura, por eso el umbral es bajo.
    _MAX_FAILS_STREAM = 3
    _MAX_FAILS_DEVICE = 30

    def __init__(self, cfg: CameraConfig):
        self.cfg = cfg
        self.source = normalize_source(cfg.index)
        self.is_stream = isinstance(self.source, str)
        if cfg.rotation not in _ROTATIONS:
            raise ValueError(f"rotation debe ser 0, 90, 180 o 270 (recibido: {cfg.rotation}).")

        self._cap = None
        self._frame = None
        self._frame_t = 0.0        # Momento (monotonic) del último frame recibido
        self._frame_id = 0         # Se incrementa con cada frame nuevo
        self._returned_id = 0      # Último frame entregado por read()
        self._cond = threading.Condition()
        self._running = False
        self._thread = None
        self.actual_size = (0, 0)  # (ancho, alto) real del primer frame, ya con rotación aplicada

    # ------------------------------------------------------------------
    # Información
    # ------------------------------------------------------------------
    @property
    def source_label(self) -> str:
        """Descripción legible de la fuente (con credenciales ocultas)."""
        if self.is_stream:
            return f"stream {_mask_credentials(self.source)}"
        return f"camara #{self.source}"

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Abre la fuente y arranca el hilo de lectura. Lanza RuntimeError con un mensaje claro si falla."""
        cap, frame = self._connect()
        if cap is None:
            raise RuntimeError(self._open_error_message())

        frame = self._rotate(frame)
        self._cap = cap
        self._publish(frame)
        self.actual_size = (frame.shape[1], frame.shape[0])

        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Detiene el hilo. El hilo es el dueño de la cámara y la libera al terminar."""
        self._running = False
        if self._thread is not None:
            wait = (self.cfg.stream_timeout_ms / 1000.0 + 1.0) if self.is_stream else 1.0
            self._thread.join(timeout=wait)
            self._thread = None

    def read(self):
        """
        Devuelve (ok, frame_BGR). No modificar el frame in-place.

        - Espera (máx. 0.1 s) a que llegue un frame NUEVO, de modo que el bucle principal
          avance al ritmo real de la cámara (importante para contar "frames quieta"
          cuando el celular transmite a pocos FPS).
        - Devuelve (False, None) si no hay frames recientes (sin señal / reconectando).
        """
        with self._cond:
            if self._frame is None:
                return False, None
            if self._frame_id == self._returned_id:
                self._cond.wait(timeout=0.1)
            if time.monotonic() - self._frame_t > self.cfg.stale_timeout_s:
                return False, None
            self._returned_id = self._frame_id
            return True, self._frame

    # ------------------------------------------------------------------
    # Apertura de la fuente
    # ------------------------------------------------------------------
    def _open(self):
        """Abre el VideoCapture según el tipo de fuente. Devuelve el objeto abierto o None."""
        if self.is_stream:
            cap = self._open_stream()
        else:
            # Webcam local: en Windows DirectShow abre mucho más rápido que MSMF.
            # (DirectShow solo sirve para ÍNDICES; con URL se usa otro backend.)
            backend = cv2.CAP_DSHOW if platform.system() == "Windows" else cv2.CAP_ANY
            cap = cv2.VideoCapture(self.source, backend)
            if cap.isOpened():
                self._apply_device_props(cap)

        if cap is not None and not cap.isOpened():
            cap.release()
            return None
        return cap

    def _open_stream(self):
        """Abre una URL (HTTP/MJPEG, RTSP...). No se tocan propiedades de captura: no aplican a streams."""
        try:
            available = cv2.videoio_registry.getBackends()
        except Exception:
            available = []
        backend = cv2.CAP_FFMPEG if cv2.CAP_FFMPEG in available else cv2.CAP_ANY

        # OpenCV >= 4.5.2 permite pasar timeouts al abrir; sin ellos una URL caída puede bloquear ~30 s.
        params = [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, int(self.cfg.stream_timeout_ms),
            cv2.CAP_PROP_READ_TIMEOUT_MSEC, int(self.cfg.stream_timeout_ms),
        ]
        try:
            return cv2.VideoCapture(self.source, backend, params)
        except (TypeError, cv2.error):
            return cv2.VideoCapture(self.source, backend)  # OpenCV antiguo: sin timeouts

    def _apply_device_props(self, cap) -> None:
        """Propiedades válidas solo para webcams locales."""
        if self.cfg.use_mjpg:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.height)
        cap.set(cv2.CAP_PROP_FPS, self.cfg.fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # No todos los drivers lo respetan, pero ayuda

    def _connect(self):
        """Abre la fuente y lee un primer frame. Devuelve (cap, frame) o (None, None)."""
        cap = self._open()
        if cap is None:
            return None, None

        # Lectura de calentamiento: algunas cámaras devuelven frames negros/vacíos al inicio.
        attempts = 3 if self.is_stream else 10
        frame = None
        for _ in range(attempts):
            ok, f = cap.read()
            if ok and f is not None:
                frame = f
                break
            time.sleep(0.05)
        if frame is None:
            cap.release()
            return None, None
        return cap, frame

    def _open_error_message(self) -> str:
        if self.is_stream:
            msg = (
                f"No se pudo abrir el stream: {_mask_credentials(self.source)}\n"
                "  - Verifica que la app del celular esté transmitiendo (y la pantalla encendida).\n"
                "  - Celular y laptop deben estar en la misma red (ojo: algunas redes de campus aíslan "
                "los dispositivos), o usa USB con `adb forward tcp:8080 tcp:8080`.\n"
                "  - Prueba abrir la misma URL en el navegador del laptop: debería mostrar el video."
            )
            if "://" not in self.source:
                msg += "\n  - La fuente no tiene esquema: ¿falta 'http://' al inicio?"
            return msg
        return (
            f"No se pudo abrir la cámara con índice {self.source}. "
            "Cierra otras apps que la usen (Zoom, Teams...) o prueba otro índice (python main.py --list-cameras)."
        )

    # ------------------------------------------------------------------
    # Hilo de lectura
    # ------------------------------------------------------------------
    def _rotate(self, frame):
        code = _ROTATIONS[self.cfg.rotation]
        return frame if code is None else cv2.rotate(frame, code)

    def _publish(self, frame) -> None:
        """Guarda el frame más reciente y avisa a read()."""
        with self._cond:
            self._frame = frame  # Se reemplaza la referencia; el array anterior no se modifica
            self._frame_t = time.monotonic()
            self._frame_id += 1
            self._cond.notify_all()

    def _loop(self) -> None:
        max_fails = self._MAX_FAILS_STREAM if self.is_stream else self._MAX_FAILS_DEVICE
        fails = 0
        try:
            while self._running:
                ok, frame = self._cap.read()
                if ok and frame is not None:
                    fails = 0
                    self._publish(self._rotate(frame))
                    continue

                fails += 1
                time.sleep(0.01)
                if fails >= max_fails:
                    print(f"[camara] Se perdio la senal de {self.source_label}. Reconectando...")
                    if not self._reconnect():
                        break
                    fails = 0
        finally:
            if self._cap is not None:
                self._cap.release()
                self._cap = None

    def _reconnect(self) -> bool:
        """Reintenta abrir la fuente cada segundo hasta lograrlo o hasta que se llame a stop()."""
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        while self._running:
            cap, frame = self._connect()
            if cap is not None:
                self._cap = cap
                self._publish(self._rotate(frame))
                print("[camara] Reconectado.")
                return True
            time.sleep(1.0)
        return False


def list_cameras(max_index: int = 5):
    """Utilidad: devuelve los índices de webcam que abren correctamente."""
    found = []
    for i in range(max_index):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            found.append(i)
        cap.release()
    return found


if __name__ == "__main__":
    # Prueba aislada del módulo:
    #   python camera_capture.py                          -> usa config.py
    #   python camera_capture.py 1                        -> webcam índice 1
    #   python camera_capture.py http://IP:8080/video     -> celular
    from config import AppConfig

    cfg = AppConfig().camera
    if len(sys.argv) > 1:
        cfg.index = sys.argv[1]

    cam = CameraCapture(cfg)
    try:
        cam.start()
    except (RuntimeError, ValueError) as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    print(f"Fuente: {cam.source_label} | Resolución real: {cam.actual_size}")
    while True:
        ok, f = cam.read()
        if ok:
            cv2.imshow("Prueba de camara (q para salir)", f)
        if cv2.waitKey(1) & 0xFF in (27, ord("q")):
            break
    cam.stop()
    cv2.destroyAllWindows()

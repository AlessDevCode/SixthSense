"""
mobile_bridge.py
================
Conecta el puente del celular (mobile_link.py, WebSocket /ws + /info + /video) con el escritorio.

    celular --"command"--> MobileBridge --> CommandService.enviar() --> CommandManager (modo seguro)
    celular --"partial"--> MobileBridge --> interfaz (subtítulo en vivo)
    CommandManager (vista previa / resultados) --> MobileBridge.enviar_notice() --> pantalla del celular

El celular transcribe la voz por su cuenta y manda TEXTO ya transcrito ("command" / "partial"); este módulo
no recibe audio crudo. La normalización de números hablados ("captura uno") la hace command_parser, así
que también aplica a lo que llega del celular.

No modifica mobile_link.py: lo usa tal cual. Se busca (en este orden) como módulo importable, junto a este
archivo, en ./tools/, en ../movil_flutter/tools/ y en la ruta de la variable SIXTHSENSE_MOBILE_LINK.
Requiere:  pip install websockets
"""
import importlib.util
import os
import queue
import threading
import time
from collections import deque
from typing import Callable, Optional

_FUENTES_TEXTO = {"text", "texto", "keyboard", "teclado", "typed", "type"}


def descubrir_mobile_link():
    """Devuelve la clase MobileLink, donde sea que esté mobile_link.py."""
    try:
        import mobile_link                                  # noqa: PLC0415 (ya está en el path)
        return mobile_link.MobileLink
    except ImportError:
        pass
    base = os.path.dirname(os.path.abspath(__file__))
    candidatos = [os.environ.get("SIXTHSENSE_MOBILE_LINK", ""),
                  os.path.join(base, "mobile_link.py"),
                  os.path.join(base, "tools", "mobile_link.py"),
                  os.path.join(base, "..", "movil_flutter", "tools", "mobile_link.py"),
                  os.path.join(base, "..", "tools", "mobile_link.py")]
    for ruta in candidatos:
        if ruta and os.path.isfile(ruta):
            spec = importlib.util.spec_from_file_location("mobile_link", ruta)
            modulo = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modulo)
            return modulo.MobileLink
    raise RuntimeError("No encuentro mobile_link.py. Cópialo junto a app.py (o a una carpeta tools/), "
                       "o define la variable de entorno SIXTHSENSE_MOBILE_LINK con su ruta.")


class MobileBridge:
    def __init__(self, host_port: str, pin: str,
                 al_comando: Callable[[str, str, float], None],
                 al_parcial: Optional[Callable[[str], None]] = None,
                 al_log: Optional[Callable[[str], None]] = None,
                 dedupe: int = 64, fabrica=None):
        if fabrica is None:
            if importlib.util.find_spec("websockets") is None:
                raise RuntimeError("Falta la librería del puente móvil: pip install websockets")
            fabrica = descubrir_mobile_link()
        self.host_port = host_port
        self.link = fabrica(host_port, pin)
        self.link.on_command = self._on_command
        self.link.on_partial = self._on_partial
        self._al_comando = al_comando
        self._al_parcial = al_parcial
        self._log = al_log or (lambda _t: None)
        self._vistos = deque(maxlen=max(1, dedupe))     # ids de comandos ya procesados
        self._detenido = False
        # Los avisos al celular salen por un hilo propio: si la red se atasca, el gestor de comandos y la
        # interfaz NO se quedan esperando.
        self._avisos: "queue.Queue" = queue.Queue(maxsize=50)
        threading.Thread(target=self._enviar_avisos, daemon=True, name="movil-avisos").start()

    # ------------------------------------------------------------------
    @property
    def video_url(self) -> str:
        return self.link.video_url

    @property
    def conectado(self) -> bool:
        """¿Hay un WebSocket abierto con el celular ahora mismo?"""
        valor = getattr(self.link, "connected", None)       # si MobileLink define `connected`, se usa
        if valor is not None:
            return bool(valor)
        return getattr(self.link, "_ws", None) is not None

    def fetch_info(self) -> dict:
        return self.link.fetch_info()

    def iniciar(self) -> None:
        self.link.start()

    def detener(self) -> None:
        self._detenido = True
        try:
            self._avisos.put_nowait(None)                       # despierta y termina el hilo de avisos
        except queue.Full:
            pass
        try:
            self.link.stop()
        except Exception:  # noqa: BLE001
            pass

    # ---- hacia el celular ----
    def enviar_notice(self, texto: str, tipo: str = "preview") -> bool:
        """Encola un aviso para el celular y vuelve de inmediato. False si no hay conexión (no se encola)."""
        if not self.conectado:
            return False
        try:
            self._avisos.put_nowait((texto, tipo))
        except queue.Full:
            try:
                self._avisos.get_nowait()                       # descarta el más viejo
                self._avisos.put_nowait((texto, tipo))
            except (queue.Empty, queue.Full):
                return False
        return True

    def _enviar_avisos(self) -> None:
        while True:
            item = self._avisos.get()
            if item is None or self._detenido:
                return
            try:
                self.link.notice(item[0], item[1])
            except Exception:  # noqa: BLE001 - un fallo de red nunca debe afectar al gestor de comandos
                pass

    def set_camera(self, **kw) -> bool:
        try:
            return bool(self.link.set_camera(**kw))
        except Exception:  # noqa: BLE001
            return False

    def set_voice(self, **kw) -> bool:
        try:
            return bool(self.link.set_voice(**kw))
        except Exception:  # noqa: BLE001
            return False

    def aplicar_al_conectar(self, **kw) -> None:
        """Aplica ajustes de cámara apenas el WebSocket esté conectado (espera hasta 15 s en segundo plano)."""
        def esperar():
            limite = time.monotonic() + 15.0
            while not self._detenido and time.monotonic() < limite:
                if self.conectado and self.set_camera(**kw):
                    self._log(f"[móvil] ajustes de cámara enviados: {kw}")
                    return
                time.sleep(0.3)
            self._log("[móvil] no se pudieron aplicar los ajustes de cámara (sin conexión).")
        threading.Thread(target=esperar, daemon=True, name="movil-ajustes").start()

    # ---- desde el celular (hilo del WebSocket) ----
    def _on_command(self, texto: str, msg: dict) -> None:
        mid = msg.get("id")
        if mid is not None:
            if mid in self._vistos:
                return                                       # el celular reenvió un comando ya recibido
            self._vistos.append(mid)
        texto = (texto or "").strip()
        if not texto:
            return
        origen = str(msg.get("source", "")).strip().lower()
        fuente = "texto" if origen in _FUENTES_TEXTO else "voz"
        self._log(f'[móvil] comando ({fuente}): "{texto}"')
        self._al_comando(texto, fuente, time.monotonic())

    def _on_partial(self, texto: str) -> None:
        if self._al_parcial:
            self._al_parcial(texto)

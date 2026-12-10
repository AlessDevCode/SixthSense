"""
core.py
=======
Núcleo de SixthSense (sin ventanas): une cámara, visión, comandos, OCR y el puente del celular.

    celular (voz/texto) --> MobileBridge --\
    interfaz (texto/botones) ---------------+--> CommandService --> CommandManager --> registro / OCR
    micrófono local (--voz) ---------------/         (números hablados -> dígitos en command_parser;
                                                      modo seguro: vista previa + "Proceder")
    CommandManager/OCR --(salida)--> cola de mensajes de la interfaz + terminal + pantalla del celular

    CameraCapture --> VisionPipeline (hilo) --> vistas para la interfaz / capturas

La interfaz (gui.py) solo lee `mensajes`, `eventos`, `pipeline.ultima()` y `estado()`, y llama a los métodos
públicos de esta clase. Así todo lo importante se puede probar sin pantalla.
"""
import os
import queue
import threading
from typing import Callable, Optional

from camera_capture import CameraCapture
from capture_handler import obtener_registro
from command_manager import CommandService, imprimir
from config import AppConfig
from document_detector import DocumentDetector
from mobile_bridge import MobileBridge
from ocr_service import OcrService
from vision_pipeline import VisionPipeline


def clasificar(texto: str) -> str:
    """Etiqueta de color para el registro de la interfaz."""
    t = texto.lstrip()
    if "VISTA PREVIA" in texto:
        return "preview"
    if t.startswith("Se ejecutó"):
        return "ok"
    if t.startswith(("[!]", "No se pudo", "[tiempo agotado]", "[ERROR]")):
        return "error"
    if t.startswith(("[móvil]", "[voz]")):
        return "movil"
    return "info"


class SixthSenseCore:
    def __init__(self, cfg: Optional[AppConfig] = None, *, movil: Optional[str] = None, pin: Optional[str] = None,
                 fuente=None, usar_voz: bool = False, preset: Optional[str] = None, motor_ocr=None,
                 consola: bool = True, fabrica_camara=CameraCapture, fabrica_bridge=MobileBridge):
        self.cfg = cfg or AppConfig()
        self._movil, self._pin, self._fuente = movil, pin, fuente
        self._usar_voz, self._preset, self._motor_ocr = usar_voz, preset, motor_ocr
        self._consola = consola
        self._fabrica_camara, self._fabrica_bridge = fabrica_camara, fabrica_bridge

        self.mensajes: "queue.Queue" = queue.Queue()    # (etiqueta, texto) -> registro de la interfaz
        self.eventos: "queue.Queue" = queue.Queue()     # ("captura"|"ocr"|"parcial"|"aviso"|"error", datos)

        self.cam = None
        self.detector = None
        self.registro = None
        self.ocr: Optional[OcrService] = None
        self.commands: Optional[CommandService] = None
        self.pipeline: Optional[VisionPipeline] = None
        self.bridge: Optional[MobileBridge] = None
        self.info_movil: Optional[dict] = None
        self._voz_movil: Optional[bool] = None
        self._lock = threading.Lock()
        self._iniciado = False

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def iniciar(self) -> None:
        """Arranca todo. Lanza RuntimeError con un mensaje claro si no hay cámara/celular."""
        cfg = self.cfg

        if self._movil:
            self.bridge = self._fabrica_bridge(self._movil, self._pin or "", self._desde_movil, self._parcial,
                                               self._log, dedupe=cfg.mobile.dedupe_ids)
            try:
                self.info_movil = self.bridge.fetch_info()
            except Exception as e:  # noqa: BLE001
                raise RuntimeError(
                    f"No se pudo contactar al celular en {self._movil}: {e}\n"
                    "  - Revisa que la app del celular esté abierta y transmitiendo, y el PIN.\n"
                    "  - Mismo Wi-Fi/hotspot, o por USB: adb forward tcp:8080 tcp:8080  (usa 127.0.0.1:8080).") from e
            voz = (self.info_movil or {}).get("voice", {})
            self._voz_movil = bool(voz.get("enabled", True))
            cfg.camera.index = self._fuente if self._fuente is not None else self.bridge.video_url
        elif self._fuente is not None:
            cfg.camera.index = self._fuente

        self.cam = self._fabrica_camara(cfg.camera)
        self.cam.start()

        self.registro = obtener_registro(cfg.flow)
        if cfg.ocr.enabled:
            self.ocr = OcrService(cfg.ocr, os.path.join(self.registro.root, cfg.ocr.output_dir), motor=self._motor_ocr)
            self.ocr.al_resultado = lambda r: self.eventos.put(("ocr", r))

        cfg.commands.terminal_input = False
        self.commands = CommandService(self.registro, cfg.commands, salida=self._salida, ocr=self.ocr)
        self.commands.start(usar_voz=self._usar_voz, usar_terminal=False)

        self.detector = DocumentDetector(cfg.detector)
        self.pipeline = VisionPipeline(self.cam, self.detector, cfg, self._evento_vision)
        self.pipeline.start()

        if self.bridge is not None:
            self.bridge.iniciar()
            if self._preset:
                self.bridge.aplicar_al_conectar(preset=self._preset)

        self._iniciado = True
        self._log(f"Fuente: {self.cam.source_label} | resolución {self.cam.actual_size[0]}x{self.cam.actual_size[1]}")
        if self.ocr is None:
            self._log("OCR desactivado (config.ocr.enabled = False).")
        self._log('Escribe o di un comando. "ayuda" muestra la lista. Las acciones que modifican archivos '
                  'piden "Proceder".')

    def detener(self) -> None:
        if self.pipeline is not None:
            self.pipeline.detener()
            if self.pipeline.is_alive():
                self.pipeline.join(timeout=2.0)          # que no quede dentro de OpenCV al cerrar el programa
        if self.commands is not None:
            self.commands.stop()
        if self.bridge is not None:
            self.bridge.detener()
        if self.ocr is not None:
            self.ocr.cerrar()
        if self.cam is not None:
            self.cam.stop()
        self._iniciado = False

    # ------------------------------------------------------------------
    # Acciones (las llama la interfaz)
    # ------------------------------------------------------------------
    def enviar_comando(self, texto: str, fuente: str = "ui") -> None:
        texto = (texto or "").strip()
        if texto and self.commands is not None:
            self.commands.enviar(texto, fuente)

    def capturar(self) -> None:
        if self.pipeline is not None:
            self.pipeline.solicitar_captura()

    @property
    def auto(self) -> bool:
        return bool(self.pipeline.auto) if self.pipeline else False

    def set_auto(self, activo: bool) -> None:
        if self.pipeline is not None:
            self.pipeline.auto = bool(activo)

    def seleccionar(self, captura_id: Optional[int]) -> None:
        if self.commands is not None:
            self.commands.seleccionar(captura_id)

    def alternar_voz(self) -> Optional[bool]:
        """Pausa/reanuda la voz: la del celular si está conectado; si no, el micrófono local (--voz)."""
        if self.bridge is not None and self.bridge.conectado:
            nuevo = not bool(self._voz_movil)
            if self.bridge.set_voice(enabled=nuevo):
                self._voz_movil = nuevo
                self._log(f"[móvil] voz {'activada' if nuevo else 'en pausa'}")
            else:
                self._log("[móvil] no se pudo cambiar el estado de la voz (sin conexión).")
            return self._voz_movil
        if self.commands is not None:
            return self.commands.alternar_voz()
        return None

    def set_calidad_movil(self, preset: str) -> bool:
        """fluido | equilibrado | nitido (solo con celular)."""
        if self.bridge is None:
            return False
        ok = self.bridge.set_camera(preset=preset)
        self._log(f"[móvil] calidad de video: {preset}" if ok else "[móvil] no se pudo cambiar la calidad (sin conexión).")
        return ok

    def estado(self) -> dict:
        m = self.commands.manager if self.commands else None
        movil = None if self.bridge is None else self.bridge.conectado
        if self.bridge is not None and movil:
            voz, voz_origen = self._voz_movil, "celular"
        else:
            voz, voz_origen = (self.commands.voz_activa if self.commands else None), "micrófono local"
        return {
            "fuente": self.cam.source_label if self.cam else "-",
            "resolucion": self.cam.actual_size if self.cam else (0, 0),
            "movil": movil, "voz": voz, "voz_origen": voz_origen,
            "auto": self.auto,
            "pendiente": m.pendiente if m else None,
            "restante": m.segundos_restantes() if m else None,
            "seleccion": m.seleccion if m else None,
            "carpeta": m.carpeta_actual if m else "",
            "ocr_ocupado": bool(self.ocr and self.ocr.ocupado),
            "ocr_disponible": self.ocr is not None,
        }

    # ------------------------------------------------------------------
    # Entradas/salidas internas (se llaman desde otros hilos)
    # ------------------------------------------------------------------
    def _salida(self, texto: str) -> None:
        """Todo lo que dice el gestor de comandos: registro de la interfaz, terminal y pantalla del celular."""
        self.mensajes.put((clasificar(texto), texto))
        if self._consola:
            imprimir(texto)
        if self.bridge is not None and self.cfg.mobile.send_notices:
            self.bridge.enviar_notice(texto, "preview" if "VISTA PREVIA" in texto else "result")

    def _log(self, texto: str) -> None:
        self.mensajes.put((clasificar(texto), texto))
        if self._consola:
            imprimir(texto)

    def _desde_movil(self, texto: str, fuente: str, momento: float) -> None:
        if self.commands is not None:
            self.commands.enviar(texto, fuente, momento)

    def _parcial(self, texto: str) -> None:
        self.eventos.put(("parcial", texto))

    def _evento_vision(self, tipo: str, datos: dict) -> None:
        if tipo == "captura":
            self.seleccionar(datos["id"])                 # los comandos sin número apuntan a la recién capturada
            self._log(f"Captura guardada: {datos['nombre']}")
        elif tipo in ("aviso", "error"):
            self._log(("[!] " if tipo == "error" else "") + datos["texto"])
        self.eventos.put((tipo, datos))

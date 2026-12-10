"""
vision_pipeline.py
==================
Hilo de visión: cámara -> detección de hoja -> vistas listas para mostrar -> captura.

Es el mismo flujo que antes vivía en el bucle de main.py, pero en un hilo propio para que la
interfaz gráfica nunca espere al video (y el video nunca espere a la interfaz). Publica SIEMPRE la
vista más reciente (`ultima()`); si la interfaz va más lenta que la cámara, simplemente salta frames.

No usa Tk ni ninguna ventana: se puede probar sin pantalla.
"""
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

import cv2
import numpy as np

import ui
from capture_handler import procesar_captura
from config import AppConfig
from document_detector import DocumentDetector


@dataclass
class VistaFrame:
    id: int
    camara: np.ndarray                 # RGB, ya reducida al tamaño del panel, con el contorno dibujado
    hoja: Optional[np.ndarray]         # RGB, vista cenital (None si no hay hoja)
    bordes: Optional[np.ndarray]       # gris; solo se calcula si mostrar_bordes está activo
    estado: str
    encontrada: bool = False
    retenida: bool = False
    area_pct: float = 0.0
    estable: int = 0
    fps: float = 0.0
    sin_senal: bool = False
    resolucion: Tuple[int, int] = (0, 0)


def _ajustar(img: np.ndarray, ancho: int, alto: int) -> Tuple[np.ndarray, float]:
    """Reduce `img` para que quepa en ancho x alto (sin agrandar). Devuelve (imagen, escala)."""
    h, w = img.shape[:2]
    esc = min(1.0, max(1, ancho) / float(w), max(1, alto) / float(h))
    if esc >= 1.0:
        return img, 1.0
    return cv2.resize(img, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA), esc


class VisionPipeline(threading.Thread):
    def __init__(self, cam, detector: DocumentDetector, cfg: AppConfig,
                 al_evento: Optional[Callable[[str, dict], None]] = None):
        super().__init__(daemon=True, name="vision")
        self.cam = cam
        self.detector = detector
        self.cfg = cfg
        self._evento = al_evento or (lambda _t, _d: None)

        # ---- controles (los cambia la interfaz; lecturas/escrituras atómicas) ----
        self.display_size = (960, 540)       # tamaño máximo de la vista de cámara
        self.hoja_size = (360, 480)          # tamaño máximo de la vista cenital
        self.mostrar_bordes = cfg.ui.show_debug_edges
        self.auto = cfg.flow.auto_capture

        self._detener = threading.Event()
        self._pedir = threading.Event()
        self._lock = threading.Lock()
        self._vista: Optional[VistaFrame] = None
        self._vista_id = 0

    # ---- API ----
    def solicitar_captura(self) -> None:
        self._pedir.set()

    def ultima(self) -> Optional[VistaFrame]:
        with self._lock:
            return self._vista

    def detener(self) -> None:
        self._detener.set()

    # ---- hilo ----
    def run(self) -> None:
        flow = self.cfg.flow
        fps, t_prev = 0.0, time.perf_counter()
        armado = True                 # evita capturas automáticas repetidas de la misma hoja quieta
        ultima_captura_t = 0.0
        flash_hasta = 0.0

        while not self._detener.is_set():
            try:
                ok, frame = self.cam.read()
                if not ok:
                    self.detector.reset()
                    armado = True
                    if self._pedir.is_set():
                        self._pedir.clear()
                        self._evento("aviso", {"texto": "Sin señal de la cámara: no se puede capturar."})
                    w, h = self.display_size
                    self._publicar(VistaFrame(0, cv2.cvtColor(
                        ui.placeholder(max(2, w), max(2, h), "Sin senal de la camara - reconectando..."),
                        cv2.COLOR_BGR2RGB), None, None, "Sin señal de la cámara (reconectando...)", sin_senal=True))
                    time.sleep(0.05)
                    continue

                resultado = self.detector.detect(frame)

                # ---- captura manual ----
                if self._pedir.is_set():
                    self._pedir.clear()
                    if resultado.found:
                        self._capturar(frame, resultado, "manual")
                        ultima_captura_t = time.time()
                        flash_hasta = ultima_captura_t + 0.25
                    else:
                        self._evento("aviso", {"texto": "No hay hoja detectada para capturar."})

                # ---- captura automática por estabilidad ----
                if self.auto:
                    if resultado.stable_frames == 0:
                        armado = True
                    if (resultado.found and not resultado.held and armado
                            and resultado.stable_frames >= flow.stable_frames_required
                            and time.time() - ultima_captura_t > flow.auto_capture_cooldown_s):
                        self._capturar(frame, resultado, "auto")
                        ultima_captura_t = time.time()
                        flash_hasta = ultima_captura_t + 0.25
                        armado = False

                # ---- vistas para la interfaz ----
                dw, dh = self.display_size
                reducida, esc = _ajustar(frame, dw, dh)
                vis = ui.draw_detection(reducida, resultado, esc)
                if time.time() < flash_hasta:
                    vis = ui.flash(vis)
                camara = cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)

                hoja = None
                if resultado.found:
                    plano = self.detector.warp(frame, resultado.corners)
                    plano, _ = _ajustar(plano, *self.hoja_size)
                    hoja = cv2.cvtColor(plano, cv2.COLOR_BGR2RGB)

                bordes = resultado.debug_image if (self.mostrar_bordes and resultado.debug_image is not None) else None

                ahora = time.perf_counter()
                fps = 0.9 * fps + 0.1 * (1.0 / max(ahora - t_prev, 1e-6))
                t_prev = ahora

                if resultado.found and not resultado.held:
                    estado = f"Hoja detectada ({resultado.area_ratio * 100:.0f}% de la imagen)"
                elif resultado.held:
                    estado = "Reteniendo la última detección..."
                else:
                    estado = "Buscando la hoja..."
                self._publicar(VistaFrame(0, camara, hoja, bordes, estado, resultado.found and not resultado.held,
                                          resultado.held, resultado.area_ratio * 100.0, resultado.stable_frames,
                                          fps, False, (frame.shape[1], frame.shape[0])))
            except Exception as e:  # noqa: BLE001 - un frame defectuoso no debe parar el video
                self._evento("error", {"texto": f"Error en la visión: {e.__class__.__name__}: {e}"})
                time.sleep(0.2)

    # ---- internos ----
    def _publicar(self, vista: VistaFrame) -> None:
        with self._lock:
            self._vista_id += 1
            vista.id = self._vista_id
            self._vista = vista

    def _capturar(self, frame, resultado, origen: str) -> None:
        try:
            # La captura se rectifica desde el frame ORIGINAL a mayor resolución que la vista previa.
            doc = self.detector.warp(frame, resultado.corners, self.cfg.detector.capture_long_side)
            info = procesar_captura(doc, self.cfg.flow, {"area_ratio": resultado.area_ratio, "origen": origen})
            self._evento("captura", info)
        except Exception as e:  # noqa: BLE001
            self._evento("error", {"texto": f"No se pudo guardar la captura: {e}"})

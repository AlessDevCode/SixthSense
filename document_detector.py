"""
document_detector.py
====================
Núcleo de visión: detecta la hoja, estabiliza sus esquinas y la rectifica.

Pipeline de detección (sobre una copia reducida del frame para ir fluido):
    BGR -> gris -> desenfoque gaussiano -> Canny -> dilatación/cierre
        -> contornos -> casco convexo -> aproximación a 4 vértices -> filtros
    Respaldo: si Canny no encuentra nada, segmenta por brillo (Otsu) y repite.

Después:
    esquinas -> orden (TL, TR, BR, BL) -> suavizado temporal -> homografía (warp)

Este módulo NO usa ventanas ni teclado: solo recibe imágenes y devuelve
resultados. Así se puede probar y calibrar sin tocar la interfaz.
"""
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

from config import DetectorConfig


@dataclass
class DetectionResult:
    found: bool                          # ¿Hay una hoja (detectada ahora o retenida)?
    corners: Optional[np.ndarray]        # (4, 2) float32, coords del frame ORIGINAL, orden TL, TR, BR, BL
    held: bool = False                   # True si es la última detección retenida (se perdió un instante)
    area_ratio: float = 0.0              # Área de la hoja / área del frame
    stable_frames: int = 0               # Frames consecutivos con la hoja prácticamente quieta
    debug_image: Optional[np.ndarray] = None  # Imagen de bordes/máscara usada (para depurar)


def order_points(pts: np.ndarray) -> np.ndarray:
    """Ordena 4 puntos como: superior-izq, superior-der, inferior-der, inferior-izq."""
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1)               # x + y
    d = np.diff(pts, axis=1).ravel()  # y - x
    rect = np.zeros((4, 2), dtype=np.float32)
    rect[0] = pts[np.argmin(s)]  # TL: menor x+y
    rect[2] = pts[np.argmax(s)]  # BR: mayor x+y
    rect[1] = pts[np.argmin(d)]  # TR: menor y-x
    rect[3] = pts[np.argmax(d)]  # BL: mayor y-x
    return rect


class DocumentDetector:
    def __init__(self, cfg: DetectorConfig):
        self.cfg = cfg  # Se guarda la referencia: si cambian cfg en vivo (trackbars), se aplica al instante
        self._kernel = np.ones((3, 3), np.uint8)
        self._smoothed: Optional[np.ndarray] = None
        self._lost = 0
        self._stable = 0

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------
    def detect(self, frame: np.ndarray) -> DetectionResult:
        cfg = self.cfg
        h, w = frame.shape[:2]

        # 1) Reducir para acelerar
        scale = min(1.0, cfg.process_width / float(w))
        small = frame if scale == 1.0 else cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

        # 2) Gris + desenfoque + Canny
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        k = self._odd(cfg.blur_kernel)
        blur = cv2.GaussianBlur(gray, (k, k), 0)
        edges = cv2.Canny(blur, cfg.canny_low, max(cfg.canny_high, cfg.canny_low + 1))
        if cfg.dilate_iterations > 0:
            edges = cv2.dilate(edges, self._kernel, iterations=cfg.dilate_iterations)
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, self._kernel)  # Cierra pequeños huecos

        # 3) Buscar cuadrilátero
        quad = self._find_quad(edges, small.shape[:2])
        debug = edges

        # 4) Respaldo por brillo (hoja blanca vs. mesa más oscura)
        if quad is None and cfg.use_threshold_fallback:
            mask = self._bright_mask(blur)
            quad = self._find_quad(mask, small.shape[:2])
            if quad is not None:
                debug = mask

        if quad is None:
            return self._handle_loss(debug)

        self._lost = 0
        corners = order_points(quad) / scale  # Volver a coordenadas del frame original
        return self._update_tracking(corners, (h, w), debug)

    def warp(self, frame: np.ndarray, corners: np.ndarray, long_side: Optional[int] = None) -> np.ndarray:
        """Transformación de perspectiva: devuelve la hoja plana (vista cenital)."""
        cfg = self.cfg
        long_side = long_side or cfg.preview_long_side
        tl, tr, br, bl = corners.astype(np.float32)

        w = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2.0
        h = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2.0
        portrait = h >= w
        if cfg.force_orientation == "portrait":
            portrait = True
        elif cfg.force_orientation == "landscape":
            portrait = False

        short_side = int(round(long_side / cfg.paper_aspect))
        out_w, out_h = (short_side, long_side) if portrait else (long_side, short_side)

        dst = np.array([[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1], [0, out_h - 1]], dtype=np.float32)
        M = cv2.getPerspectiveTransform(corners.astype(np.float32), dst)
        return cv2.warpPerspective(frame, M, (out_w, out_h), flags=cv2.INTER_LINEAR)

    def reset(self) -> None:
        self._smoothed, self._lost, self._stable = None, 0, 0

    # ------------------------------------------------------------------
    # Internos
    # ------------------------------------------------------------------
    @staticmethod
    def _odd(k: int) -> int:
        k = max(1, int(k))
        return k if k % 2 == 1 else k + 1

    def _bright_mask(self, blur_gray: np.ndarray) -> np.ndarray:
        """Segmentación por brillo con Otsu: útil con hoja blanca sobre mesa oscura/mate."""
        _, mask = cv2.threshold(blur_gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self._kernel, iterations=2)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, self._kernel, iterations=3)
        return mask

    def _find_quad(self, binary: np.ndarray, shape_hw) -> Optional[np.ndarray]:
        """Busca el contorno más grande que se aproxime a un cuadrilátero convexo plausible."""
        cfg = self.cfg
        frame_area = float(shape_hw[0] * shape_hw[1])
        contours = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[-2]  # compat. OpenCV 3/4
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:8]

        for c in contours:
            ratio = cv2.contourArea(c) / frame_area
            if ratio < cfg.min_area_ratio:
                break  # Están ordenados por área: el resto es aún más chico
            if ratio > cfg.max_area_ratio:
                continue

            hull = cv2.convexHull(c)  # El casco convexo "rellena" dedos/objetos que tapan una esquina
            peri = cv2.arcLength(hull, True)
            approx = None
            for mult in (1.0, 1.5, 2.0, 3.0):  # Si no sale de 4 vértices, se relaja la tolerancia
                cand = cv2.approxPolyDP(hull, cfg.approx_epsilon * mult * peri, True)
                if len(cand) == 4:
                    approx = cand
                    break
            if approx is None:
                continue

            quad = approx.reshape(4, 2).astype(np.float32)
            if self._is_plausible(quad):
                return quad
        return None

    def _is_plausible(self, quad: np.ndarray) -> bool:
        """Descarta cuadriláteros degenerados o con proporciones imposibles para una hoja."""
        tl, tr, br, bl = order_points(quad)
        top, bottom = np.linalg.norm(tr - tl), np.linalg.norm(br - bl)
        left, right = np.linalg.norm(bl - tl), np.linalg.norm(br - tr)
        if min(top, bottom, left, right) < 20:
            return False
        w, h = (top + bottom) / 2.0, (left + right) / 2.0
        if max(w, h) / min(w, h) > self.cfg.max_aspect_ratio:
            return False
        if max(top, bottom) / min(top, bottom) > 2.5 or max(left, right) / min(left, right) > 2.5:
            return False  # Lados opuestos muy distintos: probablemente no es una hoja
        return True

    def _update_tracking(self, corners: np.ndarray, hw, debug) -> DetectionResult:
        """Suaviza las esquinas (EMA) y cuenta cuántos frames lleva quieta la hoja."""
        cfg = self.cfg
        h, w = hw
        diag = float(np.hypot(w, h))

        if self._smoothed is None or self._dist(corners, self._smoothed) > cfg.jump_ratio * diag:
            new = corners          # Primera detección o salto grande: no suavizar
            self._stable = 0
        else:
            new = cfg.smoothing_alpha * corners + (1.0 - cfg.smoothing_alpha) * self._smoothed
            motion = self._dist(new, self._smoothed)
            self._stable = self._stable + 1 if motion <= cfg.stable_motion_px else 0

        self._smoothed = new.astype(np.float32)
        area_ratio = float(cv2.contourArea(self._smoothed) / (w * h))
        return DetectionResult(True, self._smoothed.copy(), False, area_ratio, self._stable, debug)

    def _handle_loss(self, debug) -> DetectionResult:
        """Si se pierde la hoja un instante, retiene la última posición unos frames (evita parpadeo)."""
        self._lost += 1
        self._stable = 0
        if self._smoothed is not None and self._lost <= self.cfg.lost_tolerance_frames:
            return DetectionResult(True, self._smoothed.copy(), True, 0.0, 0, debug)
        self._smoothed = None
        return DetectionResult(False, None, False, 0.0, 0, debug)

    @staticmethod
    def _dist(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.linalg.norm(a - b, axis=1).max())

"""
ui.py
=====
Todo lo visual: dibujo del contorno, texto en pantalla, barras de ajuste en
vivo y paneles de reemplazo. No contiene lógica de visión.
"""
import cv2
import numpy as np

from config import DetectorConfig
from document_detector import DetectionResult

FONT = cv2.FONT_HERSHEY_SIMPLEX
GREEN, YELLOW, WHITE, BLACK = (0, 255, 0), (0, 220, 255), (255, 255, 255), (0, 0, 0)
WIN_CTRL = "Ajustes"


def _noop(_):
    pass


# ---------------------------------------------------------------- dibujo
def draw_detection(frame: np.ndarray, result: DetectionResult, scale: float = 1.0) -> np.ndarray:
    """
    Devuelve una COPIA del frame con el contorno y las esquinas numeradas (1=sup-izq, sentido horario).

    `scale` convierte las esquinas (coordenadas del frame original) a las del `frame` recibido,
    por si se dibuja sobre una versión reducida (p. ej. celular en 1080p/4K).
    """
    vis = frame.copy()
    if result.found and result.corners is not None:
        color = YELLOW if result.held else GREEN  # Amarillo = retenida; verde = detección directa
        pts = (result.corners * scale).astype(np.int32)
        cv2.polylines(vis, [pts.reshape(-1, 1, 2)], True, color, 3, cv2.LINE_AA)
        for i, (x, y) in enumerate(pts):
            cv2.circle(vis, (int(x), int(y)), 7, color, -1, cv2.LINE_AA)
            cv2.putText(vis, str(i + 1), (int(x) + 9, int(y) - 9), FONT, 0.6, color, 2, cv2.LINE_AA)
    return vis


def draw_hud(img: np.ndarray, lines, origin=(10, 24)) -> None:
    """Texto con borde negro para que se lea sobre cualquier fondo."""
    x, y = origin
    for text in lines:
        cv2.putText(img, text, (x, y), FONT, 0.6, BLACK, 3, cv2.LINE_AA)
        cv2.putText(img, text, (x, y), FONT, 0.6, WHITE, 1, cv2.LINE_AA)
        y += 24


def draw_progress_bar(img: np.ndarray, progress: float, label: str) -> None:
    """Barra inferior que se llena mientras la hoja permanece quieta (disparo automático)."""
    h, w = img.shape[:2]
    bar_w, bar_h, x0, y0 = int(w * 0.5), 14, int(w * 0.25), h - 30
    cv2.rectangle(img, (x0, y0), (x0 + bar_w, y0 + bar_h), BLACK, -1)
    cv2.rectangle(img, (x0, y0), (x0 + int(bar_w * min(1.0, progress)), y0 + bar_h), GREEN, -1)
    cv2.rectangle(img, (x0, y0), (x0 + bar_w, y0 + bar_h), WHITE, 1)
    draw_hud(img, [label], origin=(x0, y0 - 8))


def flash(img: np.ndarray, strength: float = 0.6) -> np.ndarray:
    """Efecto de 'flash' blanco al capturar."""
    white = np.full_like(img, 255)
    return cv2.addWeighted(img, 1.0 - strength, white, strength, 0)


def placeholder(width: int, height: int, text: str) -> np.ndarray:
    img = np.full((height, width, 3), 40, np.uint8)
    (tw, th), _ = cv2.getTextSize(text, FONT, 0.7, 2)
    cv2.putText(img, text, ((width - tw) // 2, (height + th) // 2), FONT, 0.7, (200, 200, 200), 2, cv2.LINE_AA)
    return img


# ---------------------------------------------------------- ajustes en vivo
def create_controls(cfg: DetectorConfig) -> None:
    """Ventana con barras para calibrar en la demo sin reiniciar."""
    cv2.namedWindow(WIN_CTRL, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WIN_CTRL, 460, 220)
    cv2.createTrackbar("Canny bajo", WIN_CTRL, int(cfg.canny_low), 255, _noop)
    cv2.createTrackbar("Canny alto", WIN_CTRL, int(cfg.canny_high), 255, _noop)
    cv2.createTrackbar("Area min %", WIN_CTRL, int(cfg.min_area_ratio * 100), 90, _noop)
    cv2.createTrackbar("Blur (1-15)", WIN_CTRL, int(cfg.blur_kernel), 15, _noop)
    cv2.createTrackbar("Dilatacion", WIN_CTRL, int(cfg.dilate_iterations), 5, _noop)


def read_controls(cfg: DetectorConfig) -> None:
    """Lee las barras y actualiza la configuración del detector en caliente."""
    low = cv2.getTrackbarPos("Canny bajo", WIN_CTRL)
    high = cv2.getTrackbarPos("Canny alto", WIN_CTRL)
    cfg.canny_low = low
    cfg.canny_high = max(high, low + 1)
    cfg.min_area_ratio = max(1, cv2.getTrackbarPos("Area min %", WIN_CTRL)) / 100.0
    cfg.blur_kernel = max(1, cv2.getTrackbarPos("Blur (1-15)", WIN_CTRL))
    cfg.dilate_iterations = cv2.getTrackbarPos("Dilatacion", WIN_CTRL)

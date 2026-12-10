"""
capture_handler.py
==================
PUNTO DE ENGANCHE para la Fase 2 (IA) y punto de alta de capturas.

`procesar_captura(imagen_recortada)` recibe la hoja YA rectificada (imagen BGR
de OpenCV/NumPy), la guarda con nombre `captura_N` (original y mejorada) y la
da de alta en el índice (capture_registry.py). Cuando integren la IA, el único
lugar a modificar es el bloque marcado "FASE 2" de abajo; el resto del programa
(cámara, detección, interfaz, comandos) no necesita cambios.
"""
import os
from datetime import datetime
from typing import Optional

import cv2
import numpy as np

from capture_registry import CaptureRegistry, get_registry
from config import FlowConfig

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def obtener_registro(flow_cfg: Optional[FlowConfig] = None) -> CaptureRegistry:
    """Registro (índice) de capturas compartido por todo el programa."""
    flow_cfg = flow_cfg or FlowConfig()
    return get_registry(os.path.join(BASE_DIR, flow_cfg.save_dir), flow_cfg.trash_dir_name)


def mejorar_legibilidad(img: np.ndarray) -> np.ndarray:
    """Mejora contraste local (CLAHE sobre luminosidad) y un poco de nitidez. Útil antes de OCR/IA."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l)
    out = cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)
    blur = cv2.GaussianBlur(out, (0, 0), 2)
    return cv2.addWeighted(out, 1.5, blur, -0.5, 0)


def procesar_captura(imagen_recortada: np.ndarray,
                     flow_cfg: Optional[FlowConfig] = None,
                     metadata: Optional[dict] = None) -> dict:
    """
    Parámetros
    ----------
    imagen_recortada : hoja rectificada (BGR, numpy.ndarray)
    flow_cfg         : configuración de guardado (carpeta, versión mejorada)
    metadata         : datos opcionales (p. ej. área detectada, resolución)

    Devuelve un dict con: id, nombre ("captura_3"), imagen, ruta, ruta_mejorada, timestamp y
    metadata. En la Fase 2 se puede añadir aquí la respuesta de la IA.
    """
    flow_cfg = flow_cfg or FlowConfig()
    registro = obtener_registro(flow_cfg)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    n = registro.reservar_id()          # número único; no se reutiliza aunque se elimine la captura
    nombre = f"captura_{n}"
    archivos = {"original": f"{nombre}.png"}
    ruta = os.path.join(registro.root, archivos["original"])
    if not cv2.imwrite(ruta, imagen_recortada):
        raise RuntimeError(f"No se pudo guardar la captura en {ruta}")

    ruta_mejorada = None
    if flow_cfg.save_enhanced:
        archivos["mejorada"] = f"{nombre}_mejorada.png"
        ruta_mejorada = os.path.join(registro.root, archivos["mejorada"])
        cv2.imwrite(ruta_mejorada, mejorar_legibilidad(imagen_recortada))

    meta = dict(metadata or {})
    meta["timestamp"] = ts
    registro.agregar(n, archivos, meta)

    resultado = {
        "id": n,
        "nombre": nombre,
        "timestamp": ts,
        "imagen": imagen_recortada,
        "ruta": ruta,
        "ruta_mejorada": ruta_mejorada,
        "metadata": metadata or {},
    }

    # ==================== FASE 2: INTEGRACIÓN CON IA ====================
    # Aquí se enviará `imagen_recortada` (o la mejorada) al modelo y se
    # guardará la respuesta, por ejemplo:
    #     resultado["respuesta_ia"] = enviar_a_ia(imagen_recortada, prompt)
    # =====================================================================

    return resultado

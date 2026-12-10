"""
ocr_service.py
==============
OCR local (sin internet después de instalar) de las capturas, con exportación a TXT/PDF/DOCX.

Motores soportados (se elige con config.ocr.engine; "auto" usa el mejor que esté instalado):
    rapidocr   pip install rapidocr-onnxruntime   Ligero (ONNX), modelos incluidos, sin descargas ni torch.
                                                  Su modelo base es chino/inglés: las tildes suelen salir bien,
                                                  la ñ puede fallar.
    easyocr    pip install easyocr                Entrenado con español ("es"); más fiel con tildes y ñ, pero
                                                  pesado (PyTorch) y descarga sus modelos la primera vez.
    tesseract  pip install pytesseract            Clásico; requiere instalar además el programa Tesseract
                                                  y el idioma "spa". Muy bueno con texto impreso.

Pensado para texto IMPRESO o bien escrito a máquina/imprenta. La letra manuscrita se reconoce mal en
todos los motores locales.

El trabajo corre en un hilo aparte (no congela la interfaz ni el video) y de a uno por vez.
"""
import importlib.util
import os
import shutil
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from config import OcrConfig
from ocr_export import ExportError, FORMATOS, exportar

Item = Tuple[Sequence[Sequence[float]], str, Optional[float]]    # (caja de 4 puntos, texto, confianza 0-1)


class OCRError(Exception):
    """Problema del OCR (el mensaje es para mostrar al usuario)."""


@dataclass
class ResultadoOCR:
    captura: str
    texto: str
    lineas: int
    caracteres: int
    confianza: Optional[float]
    motor: str
    segundos: float
    formato: str = ""
    archivo: str = ""


# ----------------------------------------------------------------------
# Motores
# ----------------------------------------------------------------------
class RapidOcrMotor:
    nombre = "rapidocr"

    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR
        self._motor = RapidOCR()

    def leer(self, img_bgr: np.ndarray) -> List[Item]:
        resultado, _ = self._motor(img_bgr)
        items: List[Item] = []
        for caja, texto, conf in (resultado or []):
            try:
                conf = float(conf)            # algunas versiones devuelven la confianza como texto
            except (TypeError, ValueError):
                conf = None
            items.append((caja, str(texto), conf))
        return items


class EasyOcrMotor:
    nombre = "easyocr"

    def __init__(self, idiomas: Sequence[str]):
        import easyocr
        self._lector = easyocr.Reader(list(idiomas), gpu=False, verbose=False)

    def leer(self, img_bgr: np.ndarray) -> List[Item]:
        return [(caja, str(texto), float(conf)) for caja, texto, conf in self._lector.readtext(img_bgr)]


class TesseractMotor:
    nombre = "tesseract"

    def __init__(self, idiomas: str):
        import pytesseract
        self._pt = pytesseract
        self._idiomas = idiomas

    def leer(self, img_bgr: np.ndarray) -> List[Item]:
        from pytesseract import Output
        d = self._pt.image_to_data(img_bgr[:, :, ::-1], lang=self._idiomas, output_type=Output.DICT)
        items: List[Item] = []
        for i, texto in enumerate(d["text"]):
            if not texto or not texto.strip():
                continue
            try:
                conf = float(d["conf"][i]) / 100.0
            except (TypeError, ValueError):
                conf = None
            if conf is not None and conf < 0:
                continue
            x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
            items.append(([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], texto, conf))
        return items


def _instalado(motor: str) -> bool:
    if motor == "rapidocr":
        return importlib.util.find_spec("rapidocr_onnxruntime") is not None
    if motor == "easyocr":
        return importlib.util.find_spec("easyocr") is not None
    if motor == "tesseract":
        return importlib.util.find_spec("pytesseract") is not None and shutil.which("tesseract") is not None
    return False


MENSAJE_SIN_MOTOR = (
    "No hay un motor OCR instalado. Instala uno:\n"
    "    pip install rapidocr-onnxruntime     (ligero y sin descargas; recomendado para empezar)\n"
    "    pip install easyocr                  (mejor con español; pesado)\n"
    "  y vuelve a intentarlo."
)


def elegir_motor(preferido: str) -> Optional[str]:
    """Nombre del motor a usar según la preferencia y lo instalado (None si no hay ninguno)."""
    if preferido != "auto":
        return preferido if _instalado(preferido) else None
    for nombre in ("easyocr", "rapidocr", "tesseract"):     # orden de preferencia en "auto"
        if _instalado(nombre):
            return nombre
    return None


def crear_motor(cfg: OcrConfig):
    nombre = elegir_motor(cfg.engine)
    if nombre is None:
        if cfg.engine != "auto":
            raise OCRError(f'El motor OCR "{cfg.engine}" no está instalado.\n{MENSAJE_SIN_MOTOR}')
        raise OCRError(MENSAJE_SIN_MOTOR)
    if nombre == "rapidocr":
        return RapidOcrMotor()
    if nombre == "easyocr":
        return EasyOcrMotor(cfg.languages)
    return TesseractMotor(cfg.tesseract_lang)


# ----------------------------------------------------------------------
# Reconstrucción del texto en orden de lectura
# ----------------------------------------------------------------------
def ordenar_texto(items: Sequence[Item], salto_parrafo: float = 1.6) -> str:
    """
    Une los fragmentos del OCR en líneas (de arriba abajo, de izquierda a derecha) y deja una línea
    en blanco donde el espacio entre líneas es mucho mayor que el habitual (cambio de párrafo).
    `salto_parrafo` = cuántas veces el espaciado típico entre líneas cuenta como párrafo nuevo.
    """
    cajas = []
    for caja, texto, _conf in items:
        texto = (texto or "").strip()
        if not texto:
            continue
        xs = [p[0] for p in caja]
        ys = [p[1] for p in caja]
        cajas.append({"cy": (min(ys) + max(ys)) / 2.0, "h": max(1.0, max(ys) - min(ys)),
                      "x": min(xs), "t": texto})
    if not cajas:
        return ""

    alturas = sorted(c["h"] for c in cajas)
    mediana = alturas[len(alturas) // 2]
    cajas.sort(key=lambda c: c["cy"])

    lineas: List[dict] = []
    for c in cajas:
        if lineas and abs(c["cy"] - lineas[-1]["cy"]) <= 0.6 * mediana:
            ln = lineas[-1]
            ln["items"].append(c)
            ln["cy"] = sum(i["cy"] for i in ln["items"]) / len(ln["items"])
        else:
            lineas.append({"cy": c["cy"], "items": [c]})

    # Espaciado típico entre líneas = mediana de las distancias entre líneas consecutivas.
    # (Más fiable que la altura de las cajas, que cambia mucho según el motor OCR.)
    distancias = [b["cy"] - a["cy"] for a, b in zip(lineas, lineas[1:])]
    tipica = statistics.median_low(distancias) if distancias else 0.0

    salida: List[str] = []
    previa = None
    for ln in lineas:
        ln["items"].sort(key=lambda c: c["x"])
        if previa is not None and tipica > 0 and ln["cy"] - previa > salto_parrafo * tipica:
            salida.append("")
        salida.append(" ".join(i["t"] for i in ln["items"]))
        previa = ln["cy"]
    return "\n".join(salida)


# ----------------------------------------------------------------------
# Servicio asíncrono
# ----------------------------------------------------------------------
class OcrService:
    def __init__(self, cfg: OcrConfig, carpeta_salida: str, motor=None):
        self.cfg = cfg
        self.carpeta_salida = carpeta_salida
        self._motor = motor                         # se crea al primer uso (cargar modelos tarda unos segundos)
        self._ejecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr")
        self._cond = threading.Condition()
        self._trabajos = 0
        self.ultimo: Optional[ResultadoOCR] = None
        self.al_resultado: Optional[Callable[[ResultadoOCR], None]] = None   # lo usa la interfaz

    @property
    def ocupado(self) -> bool:
        return self._trabajos > 0

    def verificar(self, formato: str) -> Optional[str]:
        """None si todo está listo; si falta algo, el mensaje con lo que hay que instalar."""
        if formato not in FORMATOS:
            return f'Formato no soportado: "{formato}". Usa txt, pdf o docx.'
        if self._motor is None and elegir_motor(self.cfg.engine) is None:
            if self.cfg.engine != "auto":
                return f'El motor OCR "{self.cfg.engine}" no está instalado.\n{MENSAJE_SIN_MOTOR}'
            return MENSAJE_SIN_MOTOR
        if formato == "pdf" and importlib.util.find_spec("reportlab") is None:
            return "Para exportar a PDF falta una librería: pip install reportlab"
        if formato == "docx" and importlib.util.find_spec("docx") is None:
            return "Para exportar a DOCX falta una librería: pip install python-docx"
        return None

    def transcribir(self, nombre: str, ruta_imagen: str, formato: str,
                    al_terminar: Callable[[Optional[ResultadoOCR], Optional[str]], None]) -> None:
        """Encola la transcripción y vuelve de inmediato. `al_terminar(resultado, error)` corre en el hilo OCR."""
        with self._cond:
            self._trabajos += 1
        self._ejecutor.submit(self._trabajo, nombre, ruta_imagen, formato, al_terminar)

    def esperar(self, timeout: float = 60.0) -> bool:
        """Espera a que no queden trabajos (útil en pruebas). True si terminaron a tiempo."""
        with self._cond:
            return self._cond.wait_for(lambda: self._trabajos == 0, timeout=timeout)

    def cerrar(self) -> None:
        self._ejecutor.shutdown(wait=False)

    # ---- interno ----
    def _trabajo(self, nombre, ruta_imagen, formato, al_terminar) -> None:
        resultado, error = None, None
        try:
            resultado = self._transcribir(nombre, ruta_imagen, formato)
            self.ultimo = resultado
            if self.al_resultado:
                self.al_resultado(resultado)
        except (OCRError, ExportError) as e:
            error = str(e)
        except Exception as e:  # noqa: BLE001 - cualquier fallo del motor se informa sin tumbar nada
            error = f"{e.__class__.__name__}: {e}"
        try:
            al_terminar(resultado, error)
        finally:
            with self._cond:
                self._trabajos -= 1
                self._cond.notify_all()

    def _transcribir(self, nombre: str, ruta_imagen: str, formato: str) -> ResultadoOCR:
        t0 = time.perf_counter()
        if not os.path.isfile(ruta_imagen):
            raise OCRError(f"No se pudo leer la imagen (no existe): {ruta_imagen}")
        img = cv2.imdecode(np.fromfile(ruta_imagen, dtype=np.uint8), cv2.IMREAD_COLOR)   # seguro con tildes en la ruta
        if img is None:
            raise OCRError(f"No se pudo leer la imagen: {ruta_imagen}")
        if self._motor is None:
            self._motor = crear_motor(self.cfg)
        items = [(c, t, p) for c, t, p in self._motor.leer(img)
                 if t.strip() and (p is None or p >= self.cfg.min_confidence)]
        texto = ordenar_texto(items)
        confs = [p for _c, _t, p in items if p is not None]
        archivo = ""
        if texto.strip():
            archivo = exportar(texto, formato, self.carpeta_salida, f"{nombre}_ocr", f"Transcripción - {nombre}")
        lineas = len([l for l in texto.splitlines() if l.strip()])
        return ResultadoOCR(captura=nombre, texto=texto, lineas=lineas, caracteres=len(texto.strip()),
                            confianza=(sum(confs) / len(confs)) if confs else None,
                            motor=getattr(self._motor, "nombre", "?"), segundos=time.perf_counter() - t0,
                            formato=formato, archivo=archivo)

"""
text_utils.py
=============
Utilidades de texto compartidas por el parser de comandos y el registro:
normalización (sin tildes, minúsculas, sin signos) y similitud tolerante.

Todo lo que se compara (lo que se dice/escribe vs. nombres de carpetas o
palabras clave) pasa primero por `normalizar()`, así "Cálculos", "CALCULOS" y
"calculos" son lo mismo, y "captura_1", "captura1" y "captura 1" también.
"""
import re
import unicodedata
from difflib import SequenceMatcher


def normalizar(texto: str) -> str:
    """minúsculas, sin tildes/diéresis, signos -> espacio, letras y números separados."""
    t = unicodedata.normalize("NFKD", str(texto).lower())
    t = "".join(c for c in t if not unicodedata.combining(c))          # quita tildes (ñ -> n)
    t = re.sub(r"(?<=[a-z])(?=[0-9])|(?<=[0-9])(?=[a-z])", " ", t)     # captura1 -> captura 1
    t = re.sub(r"[^a-z0-9]+", " ", t)                                   # _ - . , ! ? -> espacio
    return t.strip()


def similitud(a: str, b: str) -> float:
    """Parecido entre 0 y 1 (1 = idénticos)."""
    return SequenceMatcher(None, a, b).ratio()


def coincide(token: str, palabras, umbral: float = 0.8) -> bool:
    """
    ¿`token` es una de `palabras`, o se le parece mucho? (tolera errores del reconocimiento de voz).
    Los tokens cortos (<4 letras) solo coinciden exactos para evitar falsos positivos.
    """
    if token in palabras:
        return True
    if len(token) < 4:
        return False
    return any(similitud(token, p) >= umbral for p in palabras)


def slug_carpeta(texto: str, max_len: int = 40) -> str:
    """'Cálculos II' -> 'calculos_ii' (nombre seguro para usar como carpeta)."""
    return "_".join(normalizar(texto).split())[:max_len].strip("_")

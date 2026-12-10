"""
numeros_es.py
=============
Convierte números dichos en español a dígitos, para que lo que transcribe la voz
("captura uno", "captura treinta y dos") se entienda igual que lo escrito
("captura 1", "captura 32").

Trabaja sobre texto YA normalizado (minúsculas, sin tildes; ver text_utils.normalizar):

    "captura veintiuno"               -> "captura 21"
    "mover captura treinta y dos a x" -> "mover captura 32 a x"
    "captura ciento cinco"            -> "captura 105"
    "captura una"                     -> "captura 1"      ("una carpeta" NO cambia)
    "crear carpeta tema dos"          -> "crear carpeta tema 2"

Cubre 1-999: unidades, 10-29 (incluye "veintiuno", "veintiún"), decenas con "y"
("treinta y dos", "veinte y dos") y centenas ("ciento veinte", "doscientos uno").
Los ordinales ("primera captura") los resuelve command_parser.
"""
from typing import List, Optional, Tuple

_UNIDADES = {"uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
             "seis": 6, "siete": 7, "ocho": 8, "nueve": 9}
_ESPECIALES = {"diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
               "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19,
               "veintiuno": 21, "veintiun": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24,
               "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29}
_DECENAS = {"veinte": 20, "treinta": 30, "cuarenta": 40, "cincuenta": 50,
            "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90}
_CENTENAS = {"cien": 100, "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400,
             "quinientos": 500, "seiscientos": 600, "setecientos": 700, "ochocientos": 800,
             "novecientos": 900}
# "un"/"una" solo valen 1 justo después de estas palabras ("captura una"), no en "una carpeta"
_CONTEXTO_UN = {"captura", "capturas", "numero", "nro", "n"}


def _leer_numero(tokens: List[str], i: int) -> Optional[Tuple[int, int]]:
    """Intenta leer un número que empiece en tokens[i]. Devuelve (valor, tokens_consumidos) o None."""
    n = len(tokens)
    j, total, leido = i, 0, False

    if tokens[j] in _CENTENAS:
        total += _CENTENAS[tokens[j]]
        j += 1
        leido = True

    if j < n:
        t = tokens[j]
        if t in _DECENAS:
            valor = _DECENAS[t]
            if j + 2 < n and tokens[j + 1] == "y" and tokens[j + 2] in _UNIDADES:
                valor += _UNIDADES[tokens[j + 2]]       # "treinta y dos"
                j += 2
            total += valor
            j += 1
            leido = True
        elif t in _ESPECIALES:
            total += _ESPECIALES[t]
            j += 1
            leido = True
        elif t in _UNIDADES:
            total += _UNIDADES[t]
            j += 1
            leido = True

    return (total, j - i) if leido else None


def normalizar_numeros(texto_normalizado: str) -> str:
    """Reemplaza los números dichos con palabras por dígitos (el resto del texto no cambia)."""
    tokens = texto_normalizado.split()
    salida: List[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in ("un", "una") and salida and salida[-1] in _CONTEXTO_UN:
            salida.append("1")
            i += 1
            continue
        r = _leer_numero(tokens, i)
        if r is not None:
            salida.append(str(r[0]))
            i += r[1]
        else:
            salida.append(t)
            i += 1
    return " ".join(salida)

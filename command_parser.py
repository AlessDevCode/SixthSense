"""
command_parser.py
=================
Convierte una frase en español (dicha o escrita) en un `Comando` estructurado,
de forma tolerante: sin tildes ni mayúsculas, con muletillas, con el verbo antes
o después, con números en dígitos o en palabras y con errores leves de
reconocimiento ("mueven" -> "mueve", "capturas" -> "captura").

Frases que entiende (entre otras):
    crear carpeta calculos            | crea una carpeta llamada Cálculos
    mover captura 1 a calculos        | mueve captura 1 a calculos | captura 1 mover a calculos
    mover a calculos                  (usa la captura seleccionada)
    eliminar captura 1                | captura 1 eliminar | borra la captura uno
    captura 1  |  1  |  captura uno   (selecciona y muestra)
    listar | listar carpetas | ayuda

Transcripción (OCR) de una captura a TXT / PDF / DOCX:
    transcribir captura 1 en txt | transcribir captura uno a pdf | transcribir captura 2 en docs
    transcribir (usa la captura seleccionada y el formato por defecto)

Los números dichos con palabras se convierten antes de interpretar ("captura treinta y dos" = captura 32).

Navegación y filtrado por carpetas (solo lectura, sin confirmación):
    entrar a calculos | entrar carpeta calculos | ir a calculos | abrir calculos
    salir | salir de la carpeta | volver | subir | ir a raiz
    ver calculos | filtrar calculos | listar calculos | ver | filtrar | ver papelera
    donde estoy | carpeta actual

Este módulo NO toca archivos: solo interpreta. Si la frase no se entiende o está
incompleta lanza `ErrorComando` con un mensaje claro para el usuario.
"""
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from numeros_es import normalizar_numeros
from text_utils import coincide, normalizar, similitud


class ErrorComando(Exception):
    """Comando no entendido o inválido (el mensaje se muestra tal cual al usuario)."""


@dataclass(frozen=True)
class Referencia:
    numero: Optional[int] = None      # captura 3 -> 3
    especial: Optional[str] = None    # "ultima" | "actual"


@dataclass
class Comando:
    accion: str                       # crear_carpeta | mover | eliminar | seleccionar | listar | ayuda
                                      # | entrar | salir | ver | donde   (las 4 últimas: navegación, solo lectura)
    ref: Optional[Referencia] = None  # captura a la que aplica (None = la seleccionada)
    carpeta: str = ""                 # nombre (crear/entrar/ver) o destino (mover), ya normalizado
    destino_raiz: bool = False        # "mover a raíz" / "ver raiz"
    que: str = "capturas"             # para listar: "capturas" | "carpetas"
    usar_activa: bool = False         # "ver" sin carpeta: usar la carpeta activa de navegación
    formato: Optional[str] = None     # transcribir: "txt" | "pdf" | "docx" (None = el predeterminado)
    papelera: bool = False            # "ver papelera" / "entrar a la papelera"
    texto: str = ""                   # frase original


# ----------------------------------------------------------------- vocabulario
VERBOS = {
    "crear_carpeta": ("crear", "crea", "creo", "nueva", "nuevo", "agregar", "agrega", "anadir", "anade"),
    "mover": ("mover", "mueve", "muevo", "mueva", "pasar", "pasa", "trasladar", "traslada",
              "llevar", "lleva", "enviar", "envia", "mandar", "manda"),
    "eliminar": ("eliminar", "elimina", "borrar", "borra", "quitar", "quita", "suprimir", "suprime"),
    "listar": ("listar", "lista", "listado", "indice", "indices"),
    "ayuda": ("ayuda", "ayudame", "comandos", "help"),
    "entrar": ("entrar", "entra", "entro", "ingresar", "ingresa", "abrir", "abre", "abro", "ir"),
    "salir": ("salir", "sal", "sale", "salgo", "volver", "vuelve", "vuelvo", "subir", "sube",
              "retroceder", "retrocede", "atras"),
    "ver": ("ver", "filtrar", "filtra", "filtro", "mostrar", "muestra", "muestrame", "mostrame"),
    "transcribir": ("transcribir", "transcribe", "transcribo", "transcripcion", "ocr",
                    "extraer", "extrae", "digitalizar", "digitaliza"),
}
FORMATOS = {"txt": "txt", "texto": "txt", "plano": "txt", "pdf": "pdf",
            "docx": "docx", "doc": "docx", "docs": "docx", "word": "docx", "documento": "docx"}
_PRIORIDAD_FORMATO = ("pdf", "docx", "doc", "docs", "word", "txt", "plano", "documento", "texto")
_FORMATOS_LETRAS = {"txt": "txt", "pdf": "pdf", "docx": "docx", "doc": "docx"}      # "p d f", "t x t"
_FORMATOS_DELETREADO = {"pe de efe": "pdf", "te equis te": "txt"}                  # "pe de efe"
RELLENO = {"por", "favor", "porfa", "quiero", "quisiera", "necesito", "puedes", "podrias",
           "ahora", "entonces", "pues", "oye", "hey", "bueno"}
MARCADORES_DESTINO = {"a", "en", "hacia", "para", "dentro"}
PARAR_DESTINO = {"la", "el", "los", "las", "carpeta", "carpetas", "folder", "directorio", "llamada", "llamado",
                 "de", "del", "dentro", "en", "a", "al", "una", "un"}
PARAR_NOMBRE = PARAR_DESTINO | {"con", "nombre", "que", "se", "llame", "llamar", "nueva", "nuevo", "para"}
CARPETA_PALABRAS = ("carpeta", "carpetas", "directorio", "directorios", "folder")
PLURAL_CARPETAS = {"carpetas", "directorios", "folders"}
MARCAS_ACTIVA = {"actual", "activa", "aqui", "aca", "esta"}          # "ver carpeta actual"
PARAR_VER = PARAR_DESTINO | {"captura", "capturas"}                  # "ver capturas de calculos"
ALIAS_PAPELERA = ("papelera", "basura", "reciclaje")
ALIAS_RAIZ = ("raiz", "principal", "inicio")
NEUTROS_REF = {"numero", "nro", "n", "no", "mejorada", "original", "version", "la", "el", "esa", "ese",
               "esta", "este", "de", "y"}

_UNIDADES = {"uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9}
_ESPECIALES = {"diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
               "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
               "veintiuno": 21, "veintiun": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24,
               "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29}
_DECENAS = {"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60,
            "setenta": 70, "ochenta": 80, "noventa": 90}
_ORDINALES = {"primero": 1, "primera": 1, "primer": 1, "segundo": 2, "segunda": 2, "tercero": 3, "tercera": 3,
              "tercer": 3, "cuarto": 4, "cuarta": 4, "quinto": 5, "quinta": 5, "sexto": 6, "sexta": 6,
              "septimo": 7, "septima": 7, "octavo": 8, "octava": 8, "noveno": 9, "novena": 9,
              "decimo": 10, "decima": 10}
_ULTIMA = {"ultima", "ultimo", "reciente"}
_ACTUAL = {"actual", "seleccionada", "seleccionado"}


# ----------------------------------------------------------------- helpers
def _es_captura(token: str) -> bool:
    return token in ("captura", "capturas") or (len(token) >= 5 and similitud(token, "captura") >= 0.78)


def _es_token_numero(token: str) -> bool:
    return (token.isdigit() or token in _UNIDADES or token in _ESPECIALES
            or token in _DECENAS or token in _ORDINALES)


def _detectar_accion(tokens: Sequence[str]) -> Tuple[int, Optional[str]]:
    """Primer verbo (de izquierda a derecha) que coincida, tolerando errores leves."""
    for i, t in enumerate(tokens):
        for accion, palabras in VERBOS.items():
            if coincide(t, palabras):
                return i, accion
    return -1, None


def _quitar_inicio(tokens: List[str], paradas: set) -> List[str]:
    i = 0
    while i < len(tokens) and tokens[i] in paradas:
        i += 1
    return tokens[i:]


def extraer_referencia(tokens: Sequence[str]) -> Optional[Referencia]:
    """Busca un número de captura (1, uno, veintiuno, treinta y dos, primera...) o 'última'/'actual'."""
    numeros: List[int] = []
    especial = None
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t.isdigit():
            numeros.append(int(t))
        elif t in _DECENAS:
            valor = _DECENAS[t]
            if i + 2 < len(tokens) and tokens[i + 1] == "y" and tokens[i + 2] in _UNIDADES:
                valor += _UNIDADES[tokens[i + 2]]
                i += 2
            numeros.append(valor)
        elif t in _ESPECIALES:
            numeros.append(_ESPECIALES[t])
        elif t in _UNIDADES:
            numeros.append(_UNIDADES[t])
        elif t in _ORDINALES:
            numeros.append(_ORDINALES[t])
        elif t in _ULTIMA:
            especial = "ultima"
        elif t in _ACTUAL:
            especial = "actual"
        i += 1
    if len(set(numeros)) > 1:
        raise ErrorComando("Indica una sola captura por comando (por ahora).")
    if numeros:
        return Referencia(numero=numeros[0])
    if especial:
        return Referencia(especial=especial)
    return None


def _solo_referencia(tokens: Sequence[str]) -> bool:
    return all(_es_token_numero(t) or _es_captura(t) or t in NEUTROS_REF or t in _ULTIMA or t in _ACTUAL
               for t in tokens)


def _detectar_formato(tokens: Sequence[str]) -> Optional[str]:
    """txt / pdf / docx dicho de varias formas: 'pdf', 'docs', 'word', 'p d f', 'pe de efe'..."""
    for palabra in _PRIORIDAD_FORMATO:            # "texto" es ambiguo ("extrae el texto ... como pdf"): va al final
        if palabra in tokens:
            return FORMATOS[palabra]
    corrida: List[str] = []                       # letras sueltas consecutivas: "a p d f"
    for t in list(tokens) + [""]:
        if len(t) == 1 and t.isalpha():
            corrida.append(t)
            continue
        for k in range(len(corrida)):
            unido = "".join(corrida[k:])
            if unido in _FORMATOS_LETRAS:
                return _FORMATOS_LETRAS[unido]
        corrida = []
    frase = " ".join(tokens)
    for dicho, formato in _FORMATOS_DELETREADO.items():
        if dicho in frase:
            return formato
    return None


def _pide_ubicacion(tokens: Sequence[str]) -> bool:
    """'donde estoy', 'carpeta actual', 'en que carpeta estoy', 'ubicacion actual'."""
    if any(coincide(t, ("donde",)) for t in tokens) or "ubicacion" in tokens:
        return True
    habla_de_carpeta = any(coincide(t, CARPETA_PALABRAS) for t in tokens)
    return habla_de_carpeta and any(t in ("estoy", "actual", "activa") for t in tokens)


def _interpretar_entrar(resto: List[str], texto: str) -> Comando:
    """entrar a X | entrar carpeta X | ir a X | abrir X  (ir a raiz == salir)."""
    if any(_es_captura(t) for t in resto):                    # "abrir captura 2" -> mostrar esa captura
        ref = extraer_referencia(resto)
        if ref is not None:
            return Comando("seleccionar", ref=ref, texto=texto)
    nombre = _quitar_inicio(list(resto), PARAR_VER)
    if not nombre:
        raise ErrorComando('Falta la carpeta. Ejemplo: "entrar a calculos".')
    if len(nombre) == 1 and coincide(nombre[0], ALIAS_RAIZ):
        return Comando("salir", texto=texto)
    if len(nombre) == 1 and coincide(nombre[0], ALIAS_PAPELERA):
        return Comando("entrar", papelera=True, texto=texto)
    return Comando("entrar", carpeta=" ".join(nombre), texto=texto)


def _interpretar_ver(accion: str, resto: List[str], texto: str) -> Comando:
    """
    ver/filtrar/listar [<carpeta>].
        "listar" solo           -> panorama general (comportamiento original)
        "listar carpetas"       -> lista de carpetas (comportamiento original)
        "ver" / "filtrar"       -> carpeta activa de navegación
        "ver calculos" / "listar calculos" -> capturas de esa carpeta
        "ver captura 2"         -> muestra esa captura
    """
    if any(_es_captura(t) for t in resto):
        ref = extraer_referencia(resto)
        if ref is not None:
            return Comando("seleccionar", ref=ref, texto=texto)
    nombre = _quitar_inicio(list(resto), PARAR_VER)
    if not nombre:
        if any(t in PLURAL_CARPETAS for t in resto):
            return Comando("listar", que="carpetas", texto=texto)
        if accion == "listar":
            return Comando("listar", que="capturas", texto=texto)
        return Comando("ver", usar_activa=True, texto=texto)
    if all(t in MARCAS_ACTIVA for t in nombre):
        return Comando("ver", usar_activa=True, texto=texto)
    if len(nombre) == 1 and coincide(nombre[0], ALIAS_RAIZ):
        return Comando("ver", destino_raiz=True, texto=texto)
    if len(nombre) == 1 and coincide(nombre[0], ALIAS_PAPELERA):
        return Comando("ver", papelera=True, texto=texto)
    return Comando("ver", carpeta=" ".join(nombre), texto=texto)


# ----------------------------------------------------------------- interpretación
def interpretar(texto: str) -> Comando:
    tokens = [t for t in normalizar_numeros(normalizar(texto)).split() if t not in RELLENO]
    if not tokens:
        raise ErrorComando("No se entendió ningún comando.")

    pos, accion = _detectar_accion(tokens)

    # Sin verbo: "captura 1", "1", "captura uno" -> seleccionar
    if accion is None:
        if _pide_ubicacion(tokens):
            return Comando("donde", texto=texto)
        ref = extraer_referencia(tokens)
        if ref is not None and _solo_referencia(tokens):
            return Comando("seleccionar", ref=ref, texto=texto)
        raise ErrorComando(f'No entendí "{texto.strip()}". Di o escribe "ayuda" para ver los comandos.')

    sin_verbo = tokens[:pos] + tokens[pos + 1:]

    if accion == "ayuda":
        return Comando("ayuda", texto=texto)

    if accion in ("listar", "ver"):
        return _interpretar_ver(accion, sin_verbo, texto)

    if accion == "salir":
        return Comando("salir", texto=texto)

    if accion == "transcribir":
        return Comando("transcribir", ref=extraer_referencia(sin_verbo),
                       formato=_detectar_formato(sin_verbo), texto=texto)

    if accion == "entrar":
        return _interpretar_entrar(sin_verbo, texto)

    if accion == "crear_carpeta":
        idx = next((i for i, t in enumerate(sin_verbo) if coincide(t, CARPETA_PALABRAS)), None)
        crudo = sin_verbo[idx + 1:] if idx is not None else sin_verbo
        nombre = _quitar_inicio(list(crudo), PARAR_NOMBRE)
        if not nombre:                      # p. ej. "crear carpeta nueva": "nueva" ES el nombre
            nombre = _quitar_inicio(list(crudo), PARAR_DESTINO)
        if not nombre:
            raise ErrorComando('Falta el nombre de la carpeta. Ejemplo: "crear carpeta calculos".')
        return Comando("crear_carpeta", carpeta=" ".join(nombre), texto=texto)

    if accion == "eliminar":
        ref = extraer_referencia(sin_verbo)
        if ref is None and any(coincide(t, CARPETA_PALABRAS) for t in sin_verbo):
            raise ErrorComando("Por seguridad solo se pueden eliminar capturas (no carpetas).")
        return Comando("eliminar", ref=ref, texto=texto)

    # accion == "mover"
    j = next((k for k in range(pos + 1, len(tokens)) if tokens[k] in MARCADORES_DESTINO), None)
    if j is None:
        raise ErrorComando('Falta la carpeta destino. Ejemplo: "mover captura 1 a calculos".')
    destino = _quitar_inicio(tokens[j + 1:], PARAR_DESTINO)
    if not destino:
        raise ErrorComando('Falta la carpeta destino. Ejemplo: "mover captura 1 a calculos".')
    ref = extraer_referencia(tokens[:pos] + tokens[pos + 1:j])

    if len(destino) == 1 and coincide(destino[0], ALIAS_PAPELERA):
        return Comando("eliminar", ref=ref, texto=texto)       # "mover a la papelera" == eliminar
    if len(destino) == 1 and coincide(destino[0], ALIAS_RAIZ):
        return Comando("mover", ref=ref, destino_raiz=True, texto=texto)
    return Comando("mover", ref=ref, carpeta=" ".join(destino), texto=texto)


# ----------------------------------------------------------------- búsqueda tolerante de carpetas
@dataclass
class ResultadoCarpeta:
    estado: str                                   # "encontrada" | "ambigua" | "ninguna"
    carpeta: str = ""
    candidatos: List[str] = field(default_factory=list)
    parecida: str = ""                            # mejor candidato que NO alcanzó el umbral (para avisar)


def _puntaje(q: str, f: str) -> float:
    """Parecido entre lo pedido (q) y el nombre de una carpeta (f); ambos ya normalizados."""
    if q == f:
        return 1.0
    qs, fs = q.replace(" ", ""), f.replace(" ", "")
    if qs == fs:
        return 1.0
    if len(qs) >= 3 and fs.startswith(qs):
        return 0.90                                # "calc" -> "calculos"
    if len(fs) >= 4 and qs.startswith(fs):
        return 0.88                                # "calculos diferencial" -> "calculos"
    if len(qs) >= 3 and qs in fs:
        return 0.82
    if len(fs) >= 4 and fs in qs:
        return 0.80
    mejor = similitud(q, f)
    if " " not in q:                               # palabra suelta contra cada palabra del nombre
        for ft in f.split():
            if len(q) >= 4 and len(ft) >= 4:
                mejor = max(mejor, similitud(q, ft) * 0.95)
    return mejor


def buscar_carpeta(consulta: str, carpetas: Sequence[str], umbral: float = 0.75) -> ResultadoCarpeta:
    """Elige la carpeta que mejor coincide con lo dicho; avisa si hay varias igual de buenas o ninguna."""
    q = normalizar(consulta)
    if not q or not carpetas:
        return ResultadoCarpeta("ninguna")
    puntajes = sorted(((_puntaje(q, normalizar(f)), f) for f in carpetas), reverse=True)
    mejor, nombre = puntajes[0]
    if mejor < umbral:
        return ResultadoCarpeta("ninguna", parecida=nombre if mejor >= 0.5 else "")
    if mejor >= 1.0:
        return ResultadoCarpeta("encontrada", carpeta=nombre)
    cercanos = [f for p, f in puntajes if p >= umbral and mejor - p < 0.08]
    if len(cercanos) > 1:
        return ResultadoCarpeta("ambigua", candidatos=cercanos)
    return ResultadoCarpeta("encontrada", carpeta=nombre)

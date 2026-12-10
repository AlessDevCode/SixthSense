"""
ocr_export.py
=============
Guarda el texto transcrito como TXT, PDF o DOCX dentro de capturas/_transcripciones/.

    exportar(texto, "pdf", carpeta, "captura_1", "Transcripción - captura_1") -> ruta del archivo

- Nunca sobrescribe: si el archivo existe agrega _2, _3...
- TXT no necesita nada extra. PDF requiere `reportlab`; DOCX requiere `python-docx`.
"""
import os
from typing import List
from xml.sax.saxutils import escape

FORMATOS = {"txt": ".txt", "pdf": ".pdf", "docx": ".docx"}


class ExportError(Exception):
    """No se pudo exportar (el mensaje es para mostrar al usuario)."""


def ruta_unica(carpeta: str, base: str, extension: str) -> str:
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, base + extension)
    n = 2
    while os.path.exists(ruta):
        ruta = os.path.join(carpeta, f"{base}_{n}{extension}")
        n += 1
    return ruta


def _bloques(texto: str) -> List[List[str]]:
    """Párrafos separados por líneas en blanco; cada párrafo es una lista de líneas."""
    bloques, actual = [], []
    for linea in texto.splitlines():
        if linea.strip():
            actual.append(linea.rstrip())
        elif actual:
            bloques.append(actual)
            actual = []
    if actual:
        bloques.append(actual)
    return bloques


def _latin1(s: str) -> str:
    """Las fuentes estándar de PDF usan cp1252 (tildes, ñ, ¿, ¡ incluidas); lo demás se reemplaza por '?'."""
    return s.encode("cp1252", "replace").decode("cp1252")


def exportar_txt(texto: str, ruta: str, titulo: str = "") -> None:
    with open(ruta, "w", encoding="utf-8", newline="\n") as f:
        f.write(texto.rstrip() + "\n")


def exportar_pdf(texto: str, ruta: str, titulo: str) -> None:
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    except ImportError as e:
        raise ExportError("Para exportar a PDF falta la librería: pip install reportlab") from e

    estilos = getSampleStyleSheet()
    cuerpo = ParagraphStyle("cuerpo", parent=estilos["BodyText"], fontName="Helvetica", fontSize=11, leading=15)
    historia = [Paragraph(escape(_latin1(titulo)), estilos["Title"]), Spacer(1, 0.4 * cm)]
    for bloque in _bloques(texto):
        historia.append(Paragraph("<br/>".join(escape(_latin1(l)) for l in bloque), cuerpo))
        historia.append(Spacer(1, 0.25 * cm))
    doc = SimpleDocTemplate(ruta, pagesize=A4, title=_latin1(titulo), author="SixthSense",
                            leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm)
    doc.build(historia)


def exportar_docx(texto: str, ruta: str, titulo: str) -> None:
    try:
        from docx import Document
    except ImportError as e:
        raise ExportError("Para exportar a DOCX falta la librería: pip install python-docx") from e

    doc = Document()
    doc.core_properties.title = titulo
    doc.core_properties.author = "SixthSense"
    doc.add_heading(titulo, level=1)
    for bloque in _bloques(texto):
        doc.add_paragraph("\n".join(bloque))          # "\n" dentro de un párrafo = salto de línea
    doc.save(ruta)


def exportar(texto: str, formato: str, carpeta: str, base: str, titulo: str) -> str:
    """Guarda `texto` en `carpeta` como `base`.<formato>. Devuelve la ruta creada."""
    formato = (formato or "").lower()
    if formato not in FORMATOS:
        raise ExportError(f'Formato no soportado: "{formato}". Usa txt, pdf o docx.')
    ruta = ruta_unica(carpeta, base, FORMATOS[formato])
    try:
        {"txt": exportar_txt, "pdf": exportar_pdf, "docx": exportar_docx}[formato](texto, ruta, titulo)
    except ExportError:
        raise
    except OSError as e:
        raise ExportError(f"No se pudo guardar {os.path.basename(ruta)}: {e.strerror or e}") from e
    return ruta

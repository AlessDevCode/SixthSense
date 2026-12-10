"""OCR: orden del texto, exportación TXT/PDF/DOCX, servicio asíncrono y comando 'transcribir' (sin motores pesados)."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ocr_service                                                       # noqa: E402
from capture_handler import obtener_registro, procesar_captura           # noqa: E402
from command_manager import CommandManager                               # noqa: E402
from config import CommandConfig, FlowConfig, OcrConfig                  # noqa: E402
from ocr_export import ExportError, exportar, ruta_unica                 # noqa: E402
from ocr_service import OcrService, ordenar_texto                        # noqa: E402


def caja(x, y, w=80, h=20):
    return [[x, y - h / 2], [x + w, y - h / 2], [x + w, y + h / 2], [x, y + h / 2]]


ITEMS = [
    (caja(300, 50), "mundo", 0.95),               # desordenado a propósito: "mundo" antes que "Hola"
    (caja(100, 50), "Hola", 0.97),
    (caja(100, 90, 300), "Segunda línea con ñandú", 0.90),
    (caja(100, 200), "Nuevo", 0.93),
    (caja(200, 201), "párrafo", 0.92),
    (caja(500, 300), "ruido", 0.05),              # baja confianza: se descarta en el servicio
]
ESPERADO = "Hola mundo\nSegunda línea con ñandú\n\nNuevo párrafo"


class MotorFalso:
    nombre = "falso"

    def __init__(self, items):
        self.items = items

    def leer(self, img):
        return list(self.items)


class TestOrdenarTexto(unittest.TestCase):
    def test_orden_lineas_y_parrafos(self):
        self.assertEqual(ordenar_texto([i for i in ITEMS if i[1] != "ruido"]), ESPERADO)

    def test_interlineado_uniforme_no_inserta_lineas_en_blanco(self):
        # cajas de 20 px de alto y 45 px entre líneas (2.25x): con cajas ajustadas es lo normal, no un párrafo
        items = [(caja(100, 40 + 45 * i), f"linea {i}", 0.9) for i in range(6)]
        self.assertEqual(ordenar_texto(items), "\n".join(f"linea {i}" for i in range(6)))

    def test_vacio(self):
        self.assertEqual(ordenar_texto([]), "")
        self.assertEqual(ordenar_texto([(caja(0, 0), "   ", 1.0)]), "")


class TestExportar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_txt_pdf_docx(self):
        txt = exportar(ESPERADO, "txt", self.tmp, "captura_1_ocr", "T")
        with open(txt, encoding="utf-8") as f:
            self.assertEqual(f.read(), ESPERADO + "\n")

        pdf = exportar(ESPERADO + " “comillas” — raya", "pdf", self.tmp, "captura_1_ocr", "Transcripción - captura_1")
        with open(pdf, "rb") as f:
            self.assertEqual(f.read(5), b"%PDF-")

        docx = exportar(ESPERADO, "docx", self.tmp, "captura_1_ocr", "Transcripción - captura_1")
        from docx import Document
        textos = [p.text for p in Document(docx).paragraphs]
        self.assertIn("Transcripción - captura_1", textos)
        self.assertIn("Hola mundo\nSegunda línea con ñandú", textos)
        self.assertIn("Nuevo párrafo", textos)

    def test_no_sobrescribe(self):
        a = exportar("uno", "txt", self.tmp, "x", "T")
        b = exportar("dos", "txt", self.tmp, "x", "T")
        c = exportar("tres", "txt", self.tmp, "x", "T")
        self.assertEqual([os.path.basename(r) for r in (a, b, c)], ["x.txt", "x_2.txt", "x_3.txt"])
        with open(a) as f:
            self.assertEqual(f.read().strip(), "uno")

    def test_formato_invalido(self):
        with self.assertRaises(ExportError):
            exportar("x", "rtf", self.tmp, "x", "T")
        self.assertEqual(os.path.basename(ruta_unica(self.tmp, "nuevo", ".pdf")), "nuevo.pdf")


class BaseOcr(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir = os.path.join(self.tmp, "capturas")
        self.flow = FlowConfig(save_dir=self.dir)
        for _ in range(2):
            procesar_captura(np.full((60, 90, 3), 230, np.uint8), self.flow)
        self.reg = obtener_registro(self.flow)
        self.out = []
        self.cfg = OcrConfig()
        self.ocr = OcrService(self.cfg, os.path.join(self.dir, self.cfg.output_dir), motor=MotorFalso(ITEMS))
        self.cmd = CommandManager(self.reg, CommandConfig(), self.out.append, ocr=self.ocr)

    def tearDown(self):
        self.ocr.cerrar()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def dicho(self, texto):
        self.out.clear()
        self.cmd.procesar_texto(texto)
        self.ocr.esperar(30)
        return "\n".join(self.out)

    def ruta(self, *p):
        return os.path.join(self.dir, *p)


class TestServicio(BaseOcr):
    def test_filtra_baja_confianza_y_exporta(self):
        resultado = []
        self.ocr.transcribir("captura_1", self.reg.rutas(self.reg.get(1))["original"], "txt",
                             lambda r, e: resultado.append((r, e)))
        self.assertTrue(self.ocr.esperar(30))
        r, e = resultado[0]
        self.assertIsNone(e)
        self.assertEqual(r.texto, ESPERADO)
        self.assertNotIn("ruido", r.texto)
        self.assertEqual((r.lineas, r.motor), (3, "falso"))
        self.assertTrue(os.path.isfile(r.archivo))
        self.assertIs(self.ocr.ultimo, r)

    def test_imagen_inexistente(self):
        resultado = []
        self.ocr.transcribir("x", os.path.join(self.tmp, "no_existe.png"), "txt", lambda r, e: resultado.append((r, e)))
        self.ocr.esperar(30)
        self.assertIsNone(resultado[0][0])
        self.assertIn("No se pudo leer la imagen", resultado[0][1])


class TestComandoTranscribir(BaseOcr):
    def test_pdf_con_numero_hablado(self):
        out = self.dicho("Transcribir captura uno a PDF")
        self.assertIn("Transcribiendo captura_1 a PDF", out)
        self.assertIn("Se ejecutó: TRANSCRIBIR captura_1 -> PDF", out)
        self.assertIn("capturas/_transcripciones/captura_1_ocr.pdf", out)
        self.assertIn("Vista previa del texto", out)
        self.assertIn("| Hola mundo", out)
        self.assertTrue(os.path.isfile(self.ruta("_transcripciones", "captura_1_ocr.pdf")))
        self.assertNotIn("VISTA PREVIA", out)               # no pide confirmación
        self.assertIsNone(self.cmd.pendiente)

    def test_txt_y_docx(self):
        self.dicho("Transcribir captura 1 en TXT")
        self.dicho("Transcribir captura 2 en docs")
        self.assertTrue(os.path.isfile(self.ruta("_transcripciones", "captura_1_ocr.txt")))
        self.assertTrue(os.path.isfile(self.ruta("_transcripciones", "captura_2_ocr.docx")))

    def test_usa_seleccion_y_formato_por_defecto(self):
        self.cmd.seleccionar(2)
        out = self.dicho("transcribir")
        self.assertIn("captura_2_ocr.txt", out)
        self.assertEqual(self.cmd.seleccion, 2)

    def test_sin_seleccion(self):
        self.assertIn("No hay captura seleccionada", self.dicho("transcribir en pdf"))

    def test_repetir_no_sobrescribe(self):
        self.dicho("transcribir captura 1 en txt")
        self.dicho("transcribir captura 1 en txt")
        self.assertTrue(os.path.isfile(self.ruta("_transcripciones", "captura_1_ocr_2.txt")))

    def test_sin_texto_no_crea_archivo(self):
        self.ocr._motor = MotorFalso([])
        out = self.dicho("transcribir captura 1 en pdf")
        self.assertIn("No se detectó texto", out)
        self.assertFalse(os.path.exists(self.ruta("_transcripciones")))

    def test_vista_previa_se_trunca(self):
        muchas = [(caja(100, 30 * i + 20), f"linea numero {i}", 0.9) for i in range(40)]
        self.ocr._motor = MotorFalso(muchas)
        out = self.dicho("transcribir captura 1 en txt")
        self.assertIn("línea(s) más en el archivo", out)
        self.assertLess(out.count("| linea numero"), 12)

    def test_no_toca_capturas_ni_pendientes(self):
        self.dicho("captura 2 eliminar")
        self.assertIsNotNone(self.cmd.pendiente)
        antes = sorted(os.listdir(self.dir))
        self.dicho("transcribir captura 1 en txt")
        self.assertIsNotNone(self.cmd.pendiente)            # el pendiente sigue ahí
        archivos = sorted(os.listdir(self.dir))
        self.assertEqual([a for a in archivos if a != "_transcripciones"], antes)
        self.assertIn("Se ejecutó", self.dicho("proceder"))  # y el modo seguro sigue funcionando
        self.assertTrue(os.path.isfile(self.ruta("_papelera", "captura_2.png")))

    def test_captura_inexistente(self):
        self.assertIn("No existe captura_9", self.dicho("transcribir captura 9"))

    def test_sin_motor_instalado_dice_que_instalar(self):
        self.ocr._motor = None
        with mock.patch("ocr_service._instalado", return_value=False):
            out = self.dicho("transcribir captura 1 en txt")
        self.assertIn("pip install rapidocr-onnxruntime", out)
        self.assertIn("pip install easyocr", out)
        self.assertFalse(os.path.exists(self.ruta("_transcripciones")))

    def test_falta_libreria_de_exportacion(self):
        real = ocr_service.importlib.util.find_spec
        with mock.patch("ocr_service.importlib.util.find_spec",
                        side_effect=lambda n, *a: None if n == "reportlab" else real(n, *a)):
            out = self.dicho("transcribir captura 1 en pdf")
        self.assertIn("pip install reportlab", out)

    def test_ocr_desactivado(self):
        cmd = CommandManager(self.reg, CommandConfig(), self.out.append, ocr=None)
        self.out.clear()
        cmd.procesar_texto("transcribir captura 1")
        self.assertIn("OCR está desactivado", "\n".join(self.out))

    def test_ayuda_menciona_transcribir(self):
        self.assertIn("transcribir captura", self.dicho("ayuda"))


@unittest.skipUnless(ocr_service._instalado("tesseract"), "Tesseract no está instalado")
class TestTesseractReal(unittest.TestCase):
    """Prueba de humo con un motor OCR real (solo si hay Tesseract)."""

    def test_lee_texto_renderizado(self):
        from PIL import Image, ImageDraw, ImageFont
        fuente = None
        for ruta in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf",
                     "/Library/Fonts/Arial.ttf"):
            if os.path.isfile(ruta):
                fuente = ImageFont.truetype(ruta, 44)
                break
        if fuente is None:
            self.skipTest("No hay una fuente TrueType para renderizar el texto de prueba")
        img = Image.new("RGB", (1100, 240), "white")
        d = ImageDraw.Draw(img)
        d.text((40, 40), "Hello world from SixthSense", fill="black", font=fuente)
        d.text((40, 115), "Second line of the test", fill="black", font=fuente)
        tmp = tempfile.mkdtemp()
        try:
            ruta = os.path.join(tmp, "prueba.png")
            img.save(ruta)
            res = []
            svc = OcrService(OcrConfig(engine="tesseract", tesseract_lang="eng"), os.path.join(tmp, "out"))
            svc.transcribir("captura_1", ruta, "docx", lambda r, e: res.append((r, e)))
            self.assertTrue(svc.esperar(60))
            r, e = res[0]
            self.assertIsNone(e)
            self.assertEqual(r.motor, "tesseract")
            bajo = r.texto.lower()
            for palabra in ("hello", "world", "second", "line", "test"):
                self.assertIn(palabra, bajo)
            self.assertEqual(len(r.texto.splitlines()), 2)
            self.assertTrue(r.archivo.endswith(".docx") and os.path.isfile(r.archivo))
            svc.cerrar()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

"""Números hablados -> dígitos y comando 'transcribir' (parser). Sin cámara ni micrófono."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from command_parser import ErrorComando, interpretar      # noqa: E402
from numeros_es import normalizar_numeros                 # noqa: E402
from text_utils import normalizar                         # noqa: E402


def nn(frase: str) -> str:
    return normalizar_numeros(normalizar(frase))


class TestNumerosEs(unittest.TestCase):
    def test_unidades_y_especiales(self):
        self.assertEqual(nn("captura uno"), "captura 1")
        self.assertEqual(nn("captura nueve"), "captura 9")
        self.assertEqual(nn("captura diez"), "captura 10")
        self.assertEqual(nn("captura quince"), "captura 15")
        self.assertEqual(nn("captura diecisiete"), "captura 17")

    def test_veintes_y_decenas(self):
        self.assertEqual(nn("captura veinte"), "captura 20")
        self.assertEqual(nn("captura veintiuno"), "captura 21")
        self.assertEqual(nn("captura veintiún"), "captura 21")
        self.assertEqual(nn("captura veintitrés"), "captura 23")
        self.assertEqual(nn("captura veinte y dos"), "captura 22")
        self.assertEqual(nn("captura treinta y dos"), "captura 32")
        self.assertEqual(nn("captura noventa y nueve"), "captura 99")
        self.assertEqual(nn("captura cuarenta"), "captura 40")

    def test_centenas(self):
        self.assertEqual(nn("captura cien"), "captura 100")
        self.assertEqual(nn("captura ciento cinco"), "captura 105")
        self.assertEqual(nn("captura ciento veinte"), "captura 120")
        self.assertEqual(nn("captura doscientos treinta y cuatro"), "captura 234")
        self.assertEqual(nn("captura novecientos noventa y nueve"), "captura 999")

    def test_un_una_solo_tras_captura(self):
        self.assertEqual(nn("captura una"), "captura 1")
        self.assertEqual(nn("captura un"), "captura 1")
        self.assertEqual(nn("crear una carpeta"), "crear una carpeta")      # artículo: no cambia
        self.assertEqual(nn("mover un archivo"), "mover un archivo")

    def test_no_toca_lo_demas(self):
        self.assertEqual(nn("mover captura 1 a calculos"), "mover captura 1 a calculos")
        self.assertEqual(nn("Crear carpeta Cálculos"), "crear carpeta calculos")
        self.assertEqual(nn("dos tres"), "2 3")                              # números separados no se fusionan
        self.assertEqual(nn("y"), "y")
        self.assertEqual(nn(""), "")

    def test_en_comandos(self):
        self.assertEqual(nn("mover captura tres a calculos"), "mover captura 3 a calculos")
        self.assertEqual(nn("crear carpeta tema dos"), "crear carpeta tema 2")


class TestParserConNumerosHablados(unittest.TestCase):
    def test_captura_uno_equivale_a_captura_1(self):
        for hablado, escrito in [("captura uno", "captura 1"), ("captura_1", "captura 1"),
                                 ("captura veintiuno eliminar", "captura 21 eliminar"),
                                 ("Mueve la captura treinta y dos a calculos", "mueve la captura 32 a calculos"),
                                 ("elimina captura cien", "elimina captura 100")]:
            a, b = interpretar(hablado), interpretar(escrito)
            self.assertEqual((a.accion, a.ref, a.carpeta), (b.accion, b.ref, b.carpeta), hablado)

    def test_numeros_grandes(self):
        self.assertEqual(interpretar("captura ciento cinco").ref.numero, 105)
        self.assertEqual(interpretar("eliminar captura doscientos uno").ref.numero, 201)

    def test_dos_numeros_distintos_sigue_siendo_error(self):
        with self.assertRaises(ErrorComando):
            interpretar("mover captura uno y dos a calculos")

    def test_carpeta_con_numero_hablado(self):
        self.assertEqual(interpretar("crear carpeta tema dos").carpeta, "tema 2")
        self.assertEqual(interpretar("entrar a tema dos").carpeta, "tema 2")


class TestParserTranscribir(unittest.TestCase):
    def test_formatos(self):
        casos = [("Transcribir captura 1 en TXT", 1, "txt"), ("Transcribir captura uno a PDF", 1, "pdf"),
                 ("Transcribir captura 2 en docs", 2, "docx"), ("transcribir captura 3 en .docx", 3, "docx"),
                 ("transcribe la captura dos en word", 2, "docx"), ("transcribir captura 4 a texto", 4, "txt"),
                 ("ocr captura 5 en pdf", 5, "pdf"), ("transcribir captura tres a p d f", 3, "pdf"),
                 ("transcribir captura 6 en t x t", 6, "txt"), ("transcribir captura 7 en pe de efe", 7, "pdf"),
                 ("extrae el texto de la captura 8 como documento", 8, "docx"),
                 ("extrae el texto de la captura 9 en pdf", 9, "pdf")]
        for frase, n, fmt in casos:
            c = interpretar(frase)
            self.assertEqual((c.accion, c.ref.numero, c.formato), ("transcribir", n, fmt), frase)

    def test_sin_numero_o_sin_formato(self):
        c = interpretar("transcribir en pdf")
        self.assertEqual((c.accion, c.ref, c.formato), ("transcribir", None, "pdf"))
        c = interpretar("transcribir")
        self.assertEqual((c.ref, c.formato), (None, None))
        c = interpretar("transcribir captura 2")
        self.assertEqual((c.ref.numero, c.formato), (2, None))

    def test_otros_comandos_no_se_confunden(self):
        self.assertEqual(interpretar("mover captura 1 a pdf").accion, "mover")      # carpeta llamada "pdf"
        self.assertEqual(interpretar("captura 1 eliminar").accion, "eliminar")
        self.assertEqual(interpretar("ver calculos").accion, "ver")


if __name__ == "__main__":
    unittest.main()

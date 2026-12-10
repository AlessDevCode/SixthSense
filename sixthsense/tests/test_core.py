"""
Núcleo (sin ventanas): celular -> comandos, números hablados, avisos al celular, visión/captura y OCR.
Usa una cámara falsa y un "celular" falso; no necesita hardware, websockets ni motores OCR.
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mobile_bridge                                   # noqa: E402
from config import AppConfig                           # noqa: E402
from core import SixthSenseCore, clasificar            # noqa: E402
from mobile_bridge import MobileBridge, descubrir_mobile_link   # noqa: E402

QUAD = [(380, 120), (900, 160), (950, 620), (330, 580)]


def escena():
    img = np.full((720, 1280, 3), 50, np.uint8)
    cv2.fillPoly(img, [np.array(QUAD, np.int32)], (235, 235, 235))
    for y in range(280, 500, 30):
        cv2.line(img, (430, y), (850, y), (60, 60, 60), 3)
    return img


class CamaraFalsa:
    """Mismo contrato que CameraCapture: start/stop/read/source_label/actual_size."""
    source_label = "camara falsa"
    actual_size = (1280, 720)

    def __init__(self, cfg=None, con_senal=True):
        self.frame = escena()
        self.con_senal = con_senal

    def start(self):
        pass

    def stop(self):
        pass

    def read(self):
        time.sleep(0.01)
        return (True, self.frame) if self.con_senal else (False, None)


class EnlaceFalso:
    """Simula mobile_link.MobileLink."""
    def __init__(self, host_port, pin):
        self.host_port, self.video_url = host_port, f"http://sixthsense:{pin}@{host_port}/video"
        self.on_command = self.on_partial = None
        self._ws = None
        self.notices, self.camara, self.voz = [], [], []
        self.fallar_info = False

    def fetch_info(self):
        if self.fallar_info:
            raise OSError("sin ruta al host")
        return {"camera": {"profiles": [{"id": "fluido"}], "current": "fluido"}, "voice": {"locale": "es_PE", "available": True}}

    def start(self):
        self._ws = object()

    def stop(self):
        self._ws = None

    def notice(self, text, kind="preview"):
        self.notices.append((kind, text))
        return True

    def set_camera(self, **kw):
        self.camara.append(kw)
        return True

    def set_voice(self, **kw):
        self.voz.append(kw)
        return True


class MotorFalso:
    nombre = "falso"

    def leer(self, img):
        c = lambda x, y: [[x, y - 10], [x + 80, y - 10], [x + 80, y + 10], [x, y + 10]]
        return [(c(100, 50), "Hola", 0.9), (c(200, 50), "mundo", 0.9), (c(100, 90), "Segunda línea", 0.9)]


def esperar(cond, t=6.0):
    fin = time.monotonic() + t
    while time.monotonic() < fin:
        if cond():
            return True
        time.sleep(0.02)
    return False


class BaseCore(unittest.TestCase):
    con_movil = True

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = AppConfig()
        self.cfg.flow.save_dir = os.path.join(self.tmp, "capturas")
        self.cfg.flow.stable_frames_required = 5
        self.cfg.flow.auto_capture_cooldown_s = 0.2
        self.cfg.commands.confirm_timeout_s = 20
        self.enlace = None

        def fabrica_bridge(host, pin, al_comando, al_parcial, al_log, dedupe=64):
            b = MobileBridge(host, pin, al_comando, al_parcial, al_log, dedupe, fabrica=EnlaceFalso)
            self.enlace = b.link
            return b

        self.core = SixthSenseCore(
            self.cfg, movil="10.0.0.5:8080" if self.con_movil else None, pin="123456", motor_ocr=MotorFalso(),
            consola=False, fabrica_camara=CamaraFalsa, fabrica_bridge=fabrica_bridge)
        self.core.iniciar()
        self.dir = self.cfg.flow.save_dir

    def tearDown(self):
        self.core.detener()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def textos(self):
        out = []
        while not self.core.mensajes.empty():
            out.append(self.core.mensajes.get_nowait()[1])
        self._acum = getattr(self, "_acum", []) + out
        return "\n".join(self._acum)

    def hay_texto(self, frag, t=6.0):
        return esperar(lambda: frag in self.textos(), t)

    def capturar(self):
        self.core.capturar()
        self.assertTrue(esperar(lambda: self.core.registro.get(1) is not None), "no se guardó la captura")

    def vista(self, cond, t=8.0):
        """Espera a que la última vista del pipeline cumpla `cond` (y exista)."""
        def f():
            v = self.core.pipeline.ultima()
            return v is not None and cond(v)
        return esperar(f, t)

    def desde_celular(self, texto, i=[0], fuente="voice"):
        i[0] += 1
        self.enlace.on_command(texto, {"id": f"m{i[0]}", "source": fuente})


class TestCelularAComandos(BaseCore):
    def test_voz_del_celular_ejecuta_con_proceder(self):
        self.desde_celular("crear carpeta calculos")
        self.assertTrue(self.hay_texto("VISTA PREVIA"))
        self.assertFalse(os.path.isdir(os.path.join(self.dir, "calculos")))      # aún nada
        self.desde_celular("Proceder")
        self.assertTrue(esperar(lambda: os.path.isdir(os.path.join(self.dir, "calculos"))))
        self.assertTrue(self.hay_texto("Se ejecutó: CREAR carpeta"))

    def test_captura_uno_por_voz_es_captura_1(self):
        self.capturar()
        self.desde_celular("captura uno")
        self.assertTrue(self.hay_texto("captura_1 | carpeta: raíz"))
        self.assertEqual(self.core.estado()["seleccion"], 1)

    def test_mover_y_eliminar_con_numeros_hablados(self):
        self.capturar()
        self.desde_celular("crear carpeta calculos"); self.desde_celular("proceder")
        self.assertTrue(esperar(lambda: os.path.isdir(os.path.join(self.dir, "calculos"))))
        self.desde_celular("mueve la captura uno a calculos")
        self.assertTrue(self.hay_texto("Se hará: MOVER captura_1"))
        self.desde_celular("proceder")
        self.assertTrue(esperar(lambda: os.path.isfile(os.path.join(self.dir, "calculos", "captura_1.png"))))
        self.desde_celular("captura uno eliminar"); self.desde_celular("proceder")
        self.assertTrue(esperar(lambda: os.path.isfile(os.path.join(self.dir, "_papelera", "captura_1.png"))))

    def test_navegacion_por_voz(self):
        self.desde_celular("crear carpeta calculos"); self.desde_celular("proceder")
        self.assertTrue(esperar(lambda: os.path.isdir(os.path.join(self.dir, "calculos"))))
        self.desde_celular("entrar a calculos")
        self.assertTrue(esperar(lambda: self.core.estado()["carpeta"] == "calculos"))
        self.desde_celular("salir")
        self.assertTrue(esperar(lambda: self.core.estado()["carpeta"] == ""))

    def test_comando_repetido_con_el_mismo_id_se_ignora(self):
        for _ in range(3):
            self.enlace.on_command("crear carpeta unica", {"id": "mismo", "source": "voice"})
        self.assertTrue(self.hay_texto("VISTA PREVIA"))
        time.sleep(0.3)
        self.assertEqual(self.textos().count("VISTA PREVIA"), 1)

    def test_fuente_voz_o_texto(self):
        self.desde_celular("crear carpeta a1", fuente="voice")
        self.assertTrue(self.hay_texto("Escuché:"))
        self.desde_celular("crear carpeta b2", fuente="text")
        self.assertTrue(self.hay_texto("Escribiste:"))

    def test_avisos_al_celular(self):
        self.desde_celular("crear carpeta calculos")
        self.assertTrue(esperar(lambda: any(k == "preview" and "VISTA PREVIA" in t for k, t in self.enlace.notices)))
        self.desde_celular("proceder")
        self.assertTrue(esperar(lambda: any(k == "result" and "Se ejecutó" in t for k, t in self.enlace.notices)))

    def test_no_enviar_avisos_si_se_desactiva(self):
        self.cfg.mobile.send_notices = False
        self.desde_celular("ayuda")
        self.assertTrue(self.hay_texto("Comandos"))
        self.assertEqual(self.enlace.notices, [])

    def test_partial_llega_a_la_interfaz(self):
        self.enlace.on_partial("crear carp")
        self.assertEqual(self.core.eventos.get(timeout=2), ("parcial", "crear carp"))

    def test_texto_vacio_se_ignora(self):
        self.enlace.on_command("   ", {"id": "x", "source": "voice"})
        time.sleep(0.2)
        self.assertEqual(self.textos().count("VISTA PREVIA"), 0)


class TestVisionYCaptura(BaseCore):
    def test_captura_manual_selecciona_y_avisa(self):
        self.capturar()
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "captura_1_mejorada.png")))
        self.assertEqual(self.core.estado()["seleccion"], 1)
        tipos = []
        while not self.core.eventos.empty():
            tipos.append(self.core.eventos.get_nowait()[0])
        self.assertIn("captura", tipos)
        self.assertTrue(self.hay_texto("Captura guardada: captura_1"))

    def test_vistas_para_la_interfaz(self):
        self.assertTrue(self.vista(lambda v: v.encontrada))
        v = self.core.pipeline.ultima()
        self.assertEqual(v.camara.ndim, 3)
        self.assertIsNotNone(v.hoja)
        self.assertIsNone(v.bordes)                       # diagnóstico apagado por defecto: no se calcula
        self.core.pipeline.mostrar_bordes = True
        self.assertTrue(self.vista(lambda v: v.bordes is not None))
        self.core.pipeline.mostrar_bordes = False
        self.assertTrue(self.vista(lambda v: v.bordes is None))

    def test_captura_automatica_una_sola_vez(self):
        self.core.set_auto(True)
        self.assertTrue(esperar(lambda: self.core.registro.get(1) is not None))
        time.sleep(0.8)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "captura_2.png")))   # hoja quieta: no repite

    def test_ajustes_en_vivo_llegan_al_detector(self):
        self.cfg.detector.min_area_ratio = 0.9            # exige una hoja enorme: ya no la encuentra
        self.assertTrue(self.vista(lambda v: not v.encontrada))

    def test_tamano_de_paneles(self):
        self.core.pipeline.display_size = (320, 180)
        self.assertTrue(self.vista(lambda v: v.camara.shape[1] <= 320))


class TestOcrPorVoz(BaseCore):
    def test_transcribir_captura_uno_a_pdf(self):
        self.capturar()
        self.desde_celular("transcribir captura uno a PDF")
        self.assertTrue(self.hay_texto("Se ejecutó: TRANSCRIBIR captura_1 -> PDF", 15))
        self.assertTrue(self.hay_texto("| Hola mundo"))
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "_transcripciones", "captura_1_ocr.pdf")))
        evento = None
        t0 = time.monotonic()
        while time.monotonic() - t0 < 3 and evento is None:
            try:
                tipo, datos = self.core.eventos.get(timeout=0.2)
                if tipo == "ocr":
                    evento = datos
            except Exception:  # noqa: BLE001
                pass
        self.assertIsNotNone(evento)
        self.assertEqual(evento.texto.splitlines()[0], "Hola mundo")


class TestVozYEstado(BaseCore):
    def test_estado_con_celular(self):
        est = self.core.estado()
        self.assertTrue(est["movil"])
        self.assertTrue(est["ocr_disponible"])
        self.assertEqual(est["carpeta"], "")
        self.assertTrue(est["voz"])

    def test_alternar_voz_del_celular(self):
        self.assertFalse(self.core.alternar_voz())
        self.assertEqual(self.enlace.voz[-1], {"enabled": False})
        self.assertTrue(self.core.alternar_voz())
        self.assertEqual(self.enlace.voz[-1], {"enabled": True})

    def test_calidad_del_celular(self):
        self.assertTrue(self.core.set_calidad_movil("nitido"))
        self.assertEqual(self.enlace.camara[-1], {"preset": "nitido"})

    def test_pendiente_y_cuenta_regresiva(self):
        self.core.enviar_comando("crear carpeta calculos")
        self.assertTrue(esperar(lambda: self.core.estado()["pendiente"] is not None))
        est = self.core.estado()
        self.assertIn("calculos", est["pendiente"].titulo)
        self.assertTrue(0 < est["restante"] <= 20)
        self.core.enviar_comando("Cancelar")
        self.assertTrue(esperar(lambda: self.core.estado()["pendiente"] is None))

    def test_comando_escrito_en_la_interfaz_usa_el_mismo_camino(self):
        self.core.enviar_comando("crear carpeta calculos")
        self.core.enviar_comando("Proceder")
        self.assertTrue(esperar(lambda: os.path.isdir(os.path.join(self.dir, "calculos"))))


class TestSinCelular(BaseCore):
    con_movil = False

    def test_sin_celular(self):
        est = self.core.estado()
        self.assertIsNone(est["movil"])
        self.assertIsNone(est["voz"])
        self.assertIsNone(self.core.alternar_voz())
        self.assertFalse(self.core.set_calidad_movil("fluido"))


class TestErrores(unittest.TestCase):
    def test_celular_inalcanzable_da_mensaje_claro(self):
        def fabrica(host, pin, al_comando, al_parcial, al_log, dedupe=64):
            b = MobileBridge(host, pin, al_comando, al_parcial, al_log, dedupe, fabrica=EnlaceFalso)
            b.link.fallar_info = True
            return b
        core = SixthSenseCore(AppConfig(), movil="1.2.3.4:8080", pin="1", consola=False,
                              fabrica_camara=CamaraFalsa, fabrica_bridge=fabrica)
        with self.assertRaises(RuntimeError) as cm:
            core.iniciar()
        self.assertIn("No se pudo contactar al celular", str(cm.exception))
        core.detener()                                    # no debe fallar aunque no se haya iniciado nada

    def test_sin_senal_no_captura(self):
        tmp = tempfile.mkdtemp()
        try:
            cfg = AppConfig()
            cfg.flow.save_dir = os.path.join(tmp, "capturas")
            core = SixthSenseCore(cfg, consola=False, fabrica_camara=lambda c: CamaraFalsa(c, con_senal=False))
            core.iniciar()
            self.assertTrue(esperar(lambda: core.pipeline.ultima() is not None and core.pipeline.ultima().sin_senal))
            core.capturar()
            ev = core.eventos.get(timeout=3)
            self.assertEqual(ev[0], "aviso")
            self.assertFalse(os.path.exists(os.path.join(cfg.flow.save_dir, "captura_1.png")))
            core.detener()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestPuente(unittest.TestCase):
    def test_avisos_lentos_no_bloquean(self):
        class Lento(EnlaceFalso):
            def notice(self, text, kind="preview"):
                time.sleep(1.0)                              # red atascada
                return super().notice(text, kind)
        b = MobileBridge("h:1", "1", lambda *a: None, fabrica=Lento)
        b.iniciar()
        t0 = time.monotonic()
        for i in range(10):
            self.assertTrue(b.enviar_notice(f"aviso {i}", "result"))
        self.assertLess(time.monotonic() - t0, 0.3)           # encolar es instantáneo
        b.detener()

    def test_sin_conexion_no_se_encola(self):
        b = MobileBridge("h:1", "1", lambda *a: None, fabrica=EnlaceFalso)     # sin iniciar(): sin WebSocket
        self.assertFalse(b.enviar_notice("hola"))
        b.detener()

    def test_clasificar(self):
        self.assertEqual(clasificar("=== VISTA PREVIA ==="), "preview")
        self.assertEqual(clasificar("Se ejecutó: X"), "ok")
        self.assertEqual(clasificar("[!] error"), "error")
        self.assertEqual(clasificar('[móvil] comando (voz): "x"'), "movil")
        self.assertEqual(clasificar("hola"), "info")

    def test_falta_websockets_da_instruccion(self):
        with mock.patch("mobile_bridge.importlib.util.find_spec", return_value=None):
            with self.assertRaises(RuntimeError) as cm:
                MobileBridge("h:1", "1", lambda *a: None)
        self.assertIn("pip install websockets", str(cm.exception))

    def test_usa_mobile_link_real(self):
        """Con el mobile_link.py de la app (sin modificar) se arma el puente y las URLs correctas."""
        ruta = "/mnt/user-data/uploads/mobile_link.py"
        if not os.path.isfile(ruta):
            self.skipTest("no está mobile_link.py de referencia")
        with mock.patch.dict(os.environ, {"SIXTHSENSE_MOBILE_LINK": ruta}), \
                mock.patch.dict(sys.modules, {"mobile_link": None}):
            clase = descubrir_mobile_link()
        b = MobileBridge("127.0.0.1:8080", "123456", lambda *a: None, fabrica=clase)
        self.assertEqual(b.video_url, "http://sixthsense:123456@127.0.0.1:8080/video")
        self.assertFalse(b.conectado)
        self.assertIs(b.link.on_command.__self__, b)              # el callback del puente quedó enganchado
        self.assertFalse(b.enviar_notice("hola"))                 # sin conexión: no lanza, devuelve False

    def test_callbacks_de_mobile_link_real(self):
        ruta = "/mnt/user-data/uploads/mobile_link.py"
        if not os.path.isfile(ruta):
            self.skipTest("no está mobile_link.py de referencia")
        with mock.patch.dict(os.environ, {"SIXTHSENSE_MOBILE_LINK": ruta}), \
                mock.patch.dict(sys.modules, {"mobile_link": None}):
            clase = descubrir_mobile_link()
        recibidos, parciales = [], []
        b = MobileBridge("h:1", "1", lambda t, f, m: recibidos.append((t, f)), parciales.append, fabrica=clase)
        b.link._handle('{"type":"command","id":7,"text":"captura uno","source":"voice"}')
        b.link._handle('{"type":"partial","text":"capt"}')
        self.assertEqual(recibidos, [("captura uno", "voz")])
        self.assertEqual(parciales, ["capt"])


if __name__ == "__main__":
    unittest.main()

"""
Prueba de humo de gui.py con un Tkinter SIMULADO.

Ojo: esto NO valida cómo se ve ni cómo se comporta Tk de verdad; solo ejecuta todo el código de la interfaz
(construcción, refresco, botones, árbol, OCR, ajustes) para detectar nombres mal escritos, métodos que no
existen o errores de lógica de la propia interfaz. La prueba real es abrir `python app.py`.
"""
import os
import shutil
import sys
import tempfile
import time
import types
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# ------------------------------------------------------------------ Tk simulado
class _W:
    """Widget simulado: acepta cualquier método y devuelve valores razonables."""
    _num = {"winfo_width": 640, "winfo_height": 360}
    _tuplas = {"get_children", "selection"}

    def __init__(self, *a, **k):
        self.kw = dict(k)
        self.llamadas = []

    def __getattr__(self, nombre):
        if nombre.startswith("__"):
            raise AttributeError(nombre)

        def f(*a, **k):
            self.llamadas.append((nombre, a, k))
            if nombre in self._num:
                return self._num[nombre]
            if nombre in self._tuplas:
                return ()
            if nombre in ("get", "focus", "cget"):
                return ""
            if nombre == "index":
                return "3.0"
            if nombre in ("exists", "instate"):
                return True
            if nombre in ("focus_get", "type"):
                return None
            return _W()
        return f


class _Var:
    def __init__(self, master=None, value=None, **k):
        self.v = value

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class _Raiz(_W):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.after_cbs = []

    def after(self, ms, fn=None, *a):
        self.after_cbs.append(fn)
        return "id"


def _instalar_tk_falso():
    tk = types.ModuleType("tkinter")
    ttk = types.ModuleType("tkinter.ttk")
    for nombre in ("Canvas", "Text", "Frame", "Label", "Entry", "Button"):
        setattr(tk, nombre, type(nombre, (_W,), {}))
    tk.Tk = _Raiz
    tk.StringVar = tk.BooleanVar = tk.DoubleVar = tk.IntVar = _Var
    tk.PhotoImage = lambda *a, **k: _W()
    tk.TclError = type("TclError", (Exception,), {})
    for nombre in ("Frame", "LabelFrame", "Label", "Button", "Checkbutton", "Entry", "Combobox", "Scale",
                   "Scrollbar", "Treeview", "Notebook", "Progressbar", "Style"):
        setattr(ttk, nombre, type(nombre, (_W,), {}))
    tk.ttk = ttk
    sys.modules["tkinter"], sys.modules["tkinter.ttk"] = tk, ttk
    return tk


_TK = _instalar_tk_falso()
sys.modules.pop("gui", None)
import gui                                                       # noqa: E402
gui.a_photo = lambda rgb: _W()                                   # sin Pillow/Tk reales

from config import AppConfig                                     # noqa: E402
from core import SixthSenseCore                                  # noqa: E402
from mobile_bridge import MobileBridge                           # noqa: E402
from ocr_service import ResultadoOCR                             # noqa: E402
from test_core import CamaraFalsa, EnlaceFalso, MotorFalso, esperar   # noqa: E402


class TestGuiHumo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        cfg = AppConfig()
        cfg.flow.save_dir = os.path.join(self.tmp, "capturas")

        def fabrica(host, pin, al_comando, al_parcial, al_log, dedupe=64):
            b = MobileBridge(host, pin, al_comando, al_parcial, al_log, dedupe, fabrica=EnlaceFalso)
            self.enlace = b.link
            return b
        self.core = SixthSenseCore(cfg, movil="1.2.3.4:8080", pin="1", motor_ocr=MotorFalso(), consola=False,
                                   fabrica_camara=CamaraFalsa, fabrica_bridge=fabrica)
        self.core.iniciar()
        self.gui = gui.SixthSenseGUI(self.core)

    def tearDown(self):
        self.gui._cerrar()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ticks(self, n=5, pausa=0.05):
        for _ in range(n):
            self.gui._t_lento = 0.0                              # fuerza también el refresco lento
            self.gui._tick()
            time.sleep(pausa)

    def test_construye_y_agenda_su_bucle(self):
        self.assertEqual(len(self.gui.root.after_cbs), 1)
        self.ticks(3)
        self.assertGreaterEqual(len(self.gui.root.after_cbs), 4)    # cada tick se vuelve a agendar

    def test_pasa_el_tamano_de_paneles_y_dibuja_video(self):
        self.assertTrue(esperar(lambda: self.core.pipeline.ultima() is not None))
        self.ticks(6)
        self.assertEqual(self.core.pipeline.display_size, (638, 358))
        self.assertIn("cam", self.gui._fotos)
        self.assertIn("hoja", self.gui._fotos)

    def test_diagnostico_bordes_apagado_por_defecto(self):
        self.assertFalse(self.gui.var_bordes.get())
        self.assertFalse(self.core.pipeline.mostrar_bordes)
        self.ticks(4)
        self.assertNotIn("bordes", self.gui._fotos)
        self.gui.var_bordes.set(True)
        self.gui._alternar_bordes()
        self.assertTrue(esperar(lambda: self.core.pipeline.ultima().bordes is not None))
        self.ticks(4)
        self.assertIn("bordes", self.gui._fotos)

    def test_ajustes_tecnicos_ocultos_y_presets(self):
        self.assertFalse(self.gui.var_tecnicos.get())
        d = self.core.cfg.detector
        self.gui._aplicar_preset("Poco contraste")
        self.assertEqual((d.canny_low, d.canny_high, d.dilate_iterations), (30, 90, 3))
        self.gui._aplicar_preset("Hoja lejos")
        self.assertAlmostEqual(d.min_area_ratio, 0.03)
        self.gui._aplicar_ajuste("canny_low", 120)               # el valor alto nunca queda por debajo del bajo
        self.assertGreater(d.canny_high, d.canny_low)
        self.gui._aplicar_ajuste("min_area_pct", 20)
        self.assertAlmostEqual(d.min_area_ratio, 0.20)

    def test_texto_enviado_y_boton_proceder(self):
        self.gui.var_cmd.set("crear carpeta calculos")
        self.gui._enviar()
        self.assertEqual(self.gui.var_cmd.get(), "")
        self.assertTrue(esperar(lambda: self.core.estado()["pendiente"] is not None))
        self.ticks(3)
        self.assertTrue(any(c[0] == "configure" and c[2].get("state") == "normal"
                            for c in self.gui.btn_proceder.llamadas))        # botón habilitado
        self.core.enviar_comando("Proceder")                                   # lo que hace el botón
        self.assertTrue(esperar(lambda: os.path.isdir(os.path.join(self.core.cfg.flow.save_dir, "calculos"))))
        self.ticks(8)
        self.assertEqual(self.gui._hist, ["crear carpeta calculos"])

    def test_registro_muestra_mensajes(self):
        self.core.enviar_comando("ayuda")
        self.assertTrue(esperar(lambda: not self.core.mensajes.empty()))
        self.ticks(2)
        self.assertTrue(any(c[0] == "insert" for c in self.gui.txt_log.llamadas))

    def test_arbol_seleccion_miniatura_y_ocr(self):
        self.core.capturar()
        self.assertTrue(esperar(lambda: self.core.registro.get(1) is not None))
        self.ticks(4)
        self.assertEqual(self.gui._sel_visto, 1)                  # la captura nueva quedó seleccionada
        self.assertIn("mini", self.gui._fotos)
        self.assertIsNotNone(self.gui._ruta_sel)
        self.gui._transcribir("pdf")
        self.assertTrue(esperar(lambda: self.core.ocr.ultimo is not None, 10))
        self.ticks(6)
        self.assertIsNotNone(self.gui._ultimo_ocr)
        self.assertEqual(self.gui._ultimo_ocr.texto.splitlines()[0], "Hola mundo")

    def test_seleccion_y_doble_click_en_el_arbol(self):
        self.core.capturar()
        self.assertTrue(esperar(lambda: self.core.registro.get(1) is not None))
        self.ticks(3)
        self.gui.tree.selection = lambda: ("cap:1",)
        self.gui._al_seleccionar_arbol(None)
        self.assertEqual(self.core.estado()["seleccion"], 1)
        self.gui.tree.focus = lambda: "carpeta:calculos"
        self.gui._doble_click_arbol(None)
        self.assertTrue(esperar(lambda: any("No existe una carpeta" in t for _tag, t in list(self.core.mensajes.queue))))

    def test_mostrar_ocr_directo(self):
        r = ResultadoOCR("captura_2", "Linea uno\nLinea dos", 2, 18, 0.9, "falso", 0.1, "docx", "/tmp/x.docx")
        self.gui._mostrar_ocr(r)
        self.assertIs(self.gui._ultimo_ocr, r)
        r2 = ResultadoOCR("captura_2", "", 0, 0, None, "falso", 0.1, "docx", "")
        self.gui._mostrar_ocr(r2)

    def test_voz_calidad_atajos_y_parcial(self):
        self.gui._alternar_voz()
        self.assertEqual(self.enlace.voz[-1], {"enabled": False})
        self.gui.combo_calidad.get = lambda: "nitido"
        self.core.set_calidad_movil(self.gui.combo_calidad.get())
        self.assertEqual(self.enlace.camara[-1], {"preset": "nitido"})
        self.enlace.on_partial("crear car")
        self.ticks(2)
        self.assertEqual(self.gui.var_parcial.get(), "Escuchando: crear car")
        ev = types.SimpleNamespace(char="a")
        self.gui._tecla(ev)                                       # atajo A: captura automática
        self.assertTrue(self.core.auto)

    def test_cerrar_detiene_todo(self):
        self.gui._cerrar()
        self.assertFalse(self.core.pipeline.is_alive())


if __name__ == "__main__":
    unittest.main()

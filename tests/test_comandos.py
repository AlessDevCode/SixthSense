"""
Pruebas del módulo de comandos y de la navegación por carpetas (no necesitan cámara ni micrófono).
Ejecutar desde la carpeta del proyecto:   python -m unittest discover -s tests -v
"""
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from capture_handler import obtener_registro, procesar_captura          # noqa: E402
from capture_registry import CaptureRegistry                            # noqa: E402
from command_manager import CommandManager                              # noqa: E402
from command_parser import ErrorComando, buscar_carpeta, interpretar    # noqa: E402
from config import CommandConfig, FlowConfig                            # noqa: E402
from text_utils import normalizar                                       # noqa: E402


class TestTexto(unittest.TestCase):
    def test_normalizar(self):
        self.assertEqual(normalizar("Cálculos  Diferenciales!"), "calculos diferenciales")
        self.assertEqual(normalizar("captura_1_mejorada"), "captura 1 mejorada")
        self.assertEqual(normalizar("Captura1"), "captura 1")
        self.assertEqual(normalizar("AÑO"), "ano")


class TestParser(unittest.TestCase):
    def test_mover_variantes(self):
        for frase in ["captura 1 mover a calculos", "mueve captura 1 a calculos", "Mueve la captura uno a Cálculos",
                      "por favor mover captura 1 a la carpeta calculos", "mueven capturas 1 a calculos"]:
            c = interpretar(frase)
            self.assertEqual((c.accion, c.ref.numero, c.carpeta), ("mover", 1, "calculos"), frase)

    def test_mover_sin_captura_usa_seleccion(self):
        c = interpretar("mover a calculos")
        self.assertEqual((c.accion, c.ref, c.carpeta), ("mover", None, "calculos"))

    def test_nombre_compuesto_y_numeros(self):
        self.assertEqual(interpretar("mover captura 3 a la carpeta física general").carpeta, "fisica general")
        self.assertEqual(interpretar("borra la captura veintiuno").ref.numero, 21)
        self.assertEqual(interpretar("captura treinta y dos eliminar").ref.numero, 32)
        self.assertEqual(interpretar("elimina la primera captura").ref.numero, 1)

    def test_eliminar(self):
        for frase in ["captura 2 eliminar", "elimina captura 2", "ELIMINAR LA CAPTURA DOS"]:
            c = interpretar(frase)
            self.assertEqual((c.accion, c.ref.numero), ("eliminar", 2), frase)
        self.assertIsNone(interpretar("eliminar").ref)
        self.assertEqual(interpretar("mover captura 1 a papelera").accion, "eliminar")

    def test_seleccionar(self):
        for frase in ["1", "captura 1", "captura uno", "captura_1", "Captura1"]:
            c = interpretar(frase)
            self.assertEqual((c.accion, c.ref.numero), ("seleccionar", 1), frase)

    def test_crear(self):
        self.assertEqual(interpretar("crear carpeta calculos").carpeta, "calculos")
        self.assertEqual(interpretar("crea una carpeta llamada Cálculos II").carpeta, "calculos ii")
        self.assertEqual(interpretar("nueva carpeta fisica").accion, "crear_carpeta")
        self.assertEqual(interpretar("crear carpeta nueva").carpeta, "nueva")      # "nueva" también puede ser el nombre
        self.assertEqual(interpretar("crea carpeta nueva calculos").carpeta, "calculos")

    def test_errores(self):
        for frase in ["crear carpeta", "hola mundo", "mover captura 1", "", "mover a", "eliminar carpeta calculos",
                      "mover captura 1 y 2 a calculos"]:
            with self.assertRaises(ErrorComando, msg=frase):
                interpretar(frase)

    def test_raiz_y_listar(self):
        self.assertTrue(interpretar("mover captura 1 a raiz").destino_raiz)
        self.assertEqual(interpretar("listar carpetas").que, "carpetas")
        self.assertEqual(interpretar("listar").que, "capturas")
        self.assertEqual(interpretar("ayuda").accion, "ayuda")


class TestParserNavegacion(unittest.TestCase):
    def test_entrar(self):
        for frase in ["entrar a calculos", "entrar carpeta calculos", "ir a calculos", "abrir calculos",
                      "Abre la carpeta Cálculos", "ingresa a la carpeta CALCULOS", "por favor entra a calculos"]:
            c = interpretar(frase)
            self.assertEqual((c.accion, c.carpeta), ("entrar", "calculos"), frase)
        self.assertTrue(interpretar("entrar a la papelera").papelera)

    def test_entrar_a_raiz_equivale_a_salir(self):
        for frase in ["ir a raiz", "ir a la raíz", "entrar a raiz", "ir a inicio"]:
            self.assertEqual(interpretar(frase).accion, "salir", frase)

    def test_salir(self):
        for frase in ["salir", "Salir de la carpeta", "volver", "subir", "sal", "vuelve"]:
            self.assertEqual(interpretar(frase).accion, "salir", frase)

    def test_ver_con_carpeta(self):
        for frase in ["ver calculos", "filtrar calculos", "listar calculos", "ver la carpeta Cálculos",
                      "muestra calc", "ver capturas de calculos", "filtra capturas de la carpeta calculos"]:
            c = interpretar(frase)
            self.assertEqual(c.accion, "ver", frase)
            self.assertFalse(c.usar_activa, frase)
            self.assertTrue(c.carpeta.startswith("calc"), frase)

    def test_ver_sin_carpeta_usa_activa(self):
        for frase in ["ver", "filtrar", "ver capturas", "ver carpeta actual", "filtrar aqui"]:
            c = interpretar(frase)
            self.assertEqual((c.accion, c.usar_activa), ("ver", True), frase)

    def test_ver_raiz_y_papelera(self):
        self.assertTrue(interpretar("ver raiz").destino_raiz)
        self.assertTrue(interpretar("filtrar papelera").papelera)
        self.assertTrue(interpretar("listar papelera").papelera)

    def test_listar_original_no_cambia(self):
        self.assertEqual((interpretar("listar").accion, interpretar("listar").que), ("listar", "capturas"))
        self.assertEqual(interpretar("listar carpetas").que, "carpetas")
        self.assertEqual(interpretar("ver carpetas").accion, "listar")
        self.assertEqual(interpretar("ver captura 2").accion, "seleccionar")

    def test_donde(self):
        for frase in ["donde estoy", "¿Dónde estoy?", "carpeta actual", "en qué carpeta estoy", "ubicacion actual"]:
            self.assertEqual(interpretar(frase).accion, "donde", frase)

    def test_errores_navegacion(self):
        for frase in ["entrar", "ir a", "abrir"]:
            with self.assertRaises(ErrorComando, msg=frase):
                interpretar(frase)

    def test_comandos_con_modo_seguro_no_se_confunden(self):
        self.assertEqual(interpretar("mover captura 1 a calculos").accion, "mover")
        self.assertEqual(interpretar("captura 1 eliminar").accion, "eliminar")
        self.assertEqual(interpretar("crear carpeta calculos").accion, "crear_carpeta")
        self.assertEqual(interpretar("mover captura 1 a la carpeta entrada").carpeta, "entrada")


class TestBuscarCarpeta(unittest.TestCase):
    CARPETAS = ["calculos", "fisica_general", "fisica_cuantica", "quimica"]

    def test_exacta_y_sin_tildes(self):
        self.assertEqual(buscar_carpeta("Cálculos", self.CARPETAS).carpeta, "calculos")

    def test_parcial_y_similar(self):
        self.assertEqual(buscar_carpeta("calc", self.CARPETAS).carpeta, "calculos")
        self.assertEqual(buscar_carpeta("calculus", self.CARPETAS).carpeta, "calculos")
        self.assertEqual(buscar_carpeta("fisica general", self.CARPETAS).carpeta, "fisica_general")

    def test_ambigua_y_ninguna(self):
        r = buscar_carpeta("fisica", self.CARPETAS)
        self.assertEqual(r.estado, "ambigua")
        self.assertEqual(sorted(r.candidatos), ["fisica_cuantica", "fisica_general"])
        self.assertEqual(buscar_carpeta("historia", self.CARPETAS).estado, "ninguna")
        self.assertEqual(buscar_carpeta("algo", []).estado, "ninguna")


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class BaseFlujo(unittest.TestCase):
    """Prepara una carpeta temporal con 3 capturas y un CommandManager con reloj controlable."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir = os.path.join(self.tmp, "capturas")
        self.flow = FlowConfig(save_dir=self.dir)
        self.img = np.full((40, 30, 3), 200, np.uint8)
        for _ in range(3):
            procesar_captura(self.img, self.flow)
        self.reg = obtener_registro(self.flow)
        self.salida = []
        self.reloj = Reloj()
        self.cmd = CommandManager(self.reg, CommandConfig(), self.salida.append, self.reloj)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ruta(self, *partes):
        return os.path.join(self.dir, *partes)

    def dicho(self, texto, **kw):
        self.salida.clear()
        self.cmd.procesar_texto(texto, **kw)
        return "\n".join(self.salida)


class TestFlujoSeguro(BaseFlujo):
    # ---- nombres e índice ----
    def test_nombres_original_y_mejorada(self):
        for n in (1, 2, 3):
            self.assertTrue(os.path.isfile(self.ruta(f"captura_{n}.png")))
            self.assertTrue(os.path.isfile(self.ruta(f"captura_{n}_mejorada.png")))
        self.assertTrue(os.path.isfile(self.ruta("indice.json")))
        self.assertEqual([c.id for c in self.reg.todas()], [1, 2, 3])

    # ---- modo seguro ----
    def test_crear_carpeta_requiere_proceder(self):
        out = self.dicho("crear carpeta Cálculos")
        self.assertIn("VISTA PREVIA", out)
        self.assertIn("Se hará: CREAR carpeta \"calculos\"", out)
        self.assertFalse(os.path.isdir(self.ruta("calculos")))        # nada se hizo todavía
        out = self.dicho("Proceder")
        self.assertIn("Se ejecutó", out)
        self.assertTrue(os.path.isdir(self.ruta("calculos")))

    def test_mover_vista_previa_y_ejecucion(self):
        self.dicho("crear carpeta calculos"); self.dicho("proceder")
        out = self.dicho("mueve captura 1 a calculo")                  # nombre parcial/similar
        self.assertIn("capturas/captura_1.png", out)
        self.assertIn("-> capturas/calculos/captura_1.png", out)
        self.assertIn("-> capturas/calculos/captura_1_mejorada.png", out)
        self.assertTrue(os.path.isfile(self.ruta("captura_1.png")))    # sin mover aún
        out = self.dicho("procede")                                    # variante tolerada
        self.assertIn("Se ejecutó", out)
        self.assertFalse(os.path.exists(self.ruta("captura_1.png")))
        self.assertTrue(os.path.isfile(self.ruta("calculos", "captura_1.png")))
        self.assertTrue(os.path.isfile(self.ruta("calculos", "captura_1_mejorada.png")))
        self.assertEqual(self.reg.get(1).carpeta, "calculos")

    def test_cancelar_y_proceder_sin_pendiente(self):
        self.dicho("captura 2 eliminar")
        self.assertIn("Cancelado", self.dicho("cancelar"))
        self.assertTrue(os.path.isfile(self.ruta("captura_2.png")))
        self.assertIn("No hay ningún comando pendiente", self.dicho("proceder"))

    def test_expiracion(self):
        self.dicho("captura 2 eliminar")
        self.reloj.t += 25                                              # > 20 s
        out = self.dicho("proceder")
        self.assertIn("tiempo agotado", out)
        self.assertTrue(os.path.isfile(self.ruta("captura_2.png")))     # no se ejecutó nada atrasado

    def test_proceder_dicho_a_tiempo_aunque_se_procese_tarde(self):
        t0 = self.reloj.t
        self.dicho("captura 2 eliminar")
        self.reloj.t += 22                                              # la transcripción llegó tarde...
        out = self.dicho("proceder", fuente="voz", momento=t0 + 5)      # ...pero se dijo a los 5 s
        self.assertIn("Se ejecutó", out)

    def test_nuevo_comando_reemplaza_pendiente_y_ruido_no(self):
        self.dicho("captura 1 eliminar")
        out = self.dicho("blablabla")
        self.assertIn("Sigue pendiente", out)                           # el ruido no descarta
        out = self.dicho("captura 2 eliminar")
        self.assertIn("Se descartó el comando pendiente", out)
        self.dicho("proceder")
        self.assertTrue(os.path.isfile(self.ruta("captura_1.png")))
        self.assertFalse(os.path.isfile(self.ruta("captura_2.png")))

    # ---- papelera ----
    def test_eliminar_va_a_papelera_y_no_reutiliza_ids(self):
        self.dicho("captura 3 eliminar"); out = self.dicho("proceder")
        self.assertIn("papelera", out)
        self.assertTrue(os.path.isfile(self.ruta("_papelera", "captura_3.png")))
        self.assertTrue(os.path.isfile(self.ruta("_papelera", "captura_3_mejorada.png")))
        self.assertTrue(self.reg.en_papelera(self.reg.get(3)))
        info = procesar_captura(self.img, self.flow)
        self.assertEqual(info["id"], 4)                                 # el 3 no se reutiliza
        self.assertIn("ya está en la papelera", self.dicho("captura 3 eliminar"))

    def test_restaurar_desde_papelera(self):
        self.dicho("captura 3 eliminar"); self.dicho("proceder")
        self.dicho("crear carpeta calculos"); self.dicho("proceder")
        out = self.dicho("mover captura 3 a calculos")
        self.assertIn("se restaurará", out)
        self.dicho("proceder")
        self.assertTrue(os.path.isfile(self.ruta("calculos", "captura_3.png")))

    # ---- selección implícita, destinos y errores ----
    def test_seleccion_implicita(self):
        self.dicho("crear carpeta calculos"); self.dicho("proceder")
        self.cmd.seleccionar(2)                                         # p. ej. la recién capturada
        self.assertIn("captura_2", self.dicho("mover a calculos"))
        self.dicho("proceder")
        self.assertEqual(self.reg.get(2).carpeta, "calculos")

    def test_captura_solo_con_numero_selecciona(self):
        out = self.dicho("1")
        self.assertIn("captura_1", out)
        self.assertEqual(self.cmd.seleccion, 1)
        self.assertIsNone(self.cmd.pendiente)                           # lectura: sin confirmación

    def test_sin_seleccion_ni_numero(self):
        self.assertIn("No hay captura seleccionada", self.dicho("eliminar"))

    def test_carpeta_inexistente_se_propone_crear(self):
        out = self.dicho("mover captura 2 a historia")
        self.assertIn("Crear carpeta: capturas/historia", out)
        self.assertIn("se creará", out)
        self.dicho("proceder")
        self.assertTrue(os.path.isfile(self.ruta("historia", "captura_2.png")))

    def test_ambigua_misma_carpeta_y_captura_inexistente(self):
        for n in ("fisica general", "fisica cuantica"):
            self.dicho(f"crear carpeta {n}"); self.dicho("proceder")
        self.assertIn("coincide con varias", self.dicho("mover captura 1 a fisica"))
        self.dicho("mover captura 1 a raiz")
        self.assertIn("ya está en raíz", self.dicho("mover captura 1 a raiz"))
        self.assertIn("No existe captura_9", self.dicho("captura 9 eliminar"))

    def test_carpeta_reservada_y_duplicada(self):
        self.assertIn("reservado", self.dicho("crear carpeta papelera"))
        self.dicho("crear carpeta calculos"); self.dicho("proceder")
        self.assertIn("ya existe", self.dicho("crear carpeta Cálculos"))

    def test_listar(self):
        out = self.dicho("listar")
        self.assertIn("captura_1", out)
        self.assertIn("Carpetas:", out)

    # ---- robustez del índice ----
    def test_reconciliar_movimiento_manual_y_reconstruccion(self):
        os.makedirs(self.ruta("manual"))
        shutil.move(self.ruta("captura_1.png"), self.ruta("manual", "captura_1.png"))
        shutil.move(self.ruta("captura_1_mejorada.png"), self.ruta("manual", "captura_1_mejorada.png"))
        reg2 = CaptureRegistry(self.dir)                                # nueva sesión
        self.assertEqual(reg2.get(1).carpeta, "manual")
        os.remove(self.ruta("indice.json"))                             # índice perdido
        reg3 = CaptureRegistry(self.dir)
        self.assertEqual([c.id for c in reg3.todas()], [1, 2, 3])
        self.assertEqual(reg3.get(1).carpeta, "manual")
        with open(self.ruta("indice.json"), "w") as f:                  # índice dañado
            f.write("{no es json")
        reg4 = CaptureRegistry(self.dir)
        self.assertEqual(len(reg4.todas()), 3)


class TestNavegacion(BaseFlujo):
    """Navegación/filtrado por carpetas: solo lectura, sin vista previa ni 'Proceder'."""

    def setUp(self):
        super().setUp()
        for nombre in ("calculos", "fisica_general", "fisica_cuantica", "vacia"):
            self.reg.crear_carpeta(nombre)
        self.reg.mover(1, "calculos")
        self.reg.mover(2, "calculos")                 # captura_3 queda en la raíz

    def instantanea(self):
        """Estado completo en disco (archivos + índice) para comprobar que NO se modificó nada."""
        archivos = []
        for dirpath, dirs, files in os.walk(self.dir):
            for d in dirs:
                archivos.append(os.path.relpath(os.path.join(dirpath, d), self.dir) + "/")
            for f in files:
                archivos.append(os.path.relpath(os.path.join(dirpath, f), self.dir))
        with open(self.ruta("indice.json"), "rb") as f:
            indice = f.read()
        return sorted(archivos), indice

    # ---- carpeta_actual ----
    def test_inicia_en_raiz(self):
        self.assertEqual(self.cmd.carpeta_actual, "")
        self.assertIn("Estás en: raíz", self.dicho("donde estoy"))

    def test_entrar_variantes_y_parciales(self):
        for frase in ["entrar a calculos", "entrar carpeta Cálculos", "ir a calculos", "abrir calculos",
                      "entra a calc", "ingresa a la carpeta calculos"]:
            self.cmd.carpeta_actual = ""
            out = self.dicho(frase)
            self.assertEqual(self.cmd.carpeta_actual, "calculos", frase)
            self.assertIn("Estás en: calculos", out)
            self.assertIn("captura_1, captura_2", out)

    def test_entrar_no_pide_confirmacion(self):
        out = self.dicho("entrar a calculos")
        self.assertNotIn("VISTA PREVIA", out)
        self.assertNotIn("Proceder", out)
        self.assertIsNone(self.cmd.pendiente)

    def test_entrar_a_carpeta_inexistente_no_cambia_nada(self):
        antes = self.instantanea()
        out = self.dicho("entrar a historia")
        self.assertIn("No existe una carpeta llamada \"historia\"", out)
        self.assertIn("Carpetas disponibles", out)
        self.assertIn("Sigues en raíz", out)
        self.assertEqual(self.cmd.carpeta_actual, "")
        self.assertEqual(self.instantanea(), antes)
        self.assertFalse(os.path.exists(self.ruta("historia")))      # tampoco la crea

    def test_entrar_fallido_conserva_la_carpeta_actual(self):
        self.dicho("entrar a calculos")
        out = self.dicho("ir a historia")
        self.assertIn("Sigues en calculos", out)
        self.assertEqual(self.cmd.carpeta_actual, "calculos")

    def test_entrar_ambigua_muestra_candidatos(self):
        out = self.dicho("entrar a fisica")
        self.assertIn("coincide con varias carpetas", out)
        self.assertIn("fisica_cuantica", out)
        self.assertIn("fisica_general", out)
        self.assertEqual(self.cmd.carpeta_actual, "")
        self.dicho("entrar a fisica general")                        # con el nombre completo sí
        self.assertEqual(self.cmd.carpeta_actual, "fisica_general")

    def test_entrar_a_la_misma_carpeta(self):
        self.dicho("entrar a calculos")
        self.assertIn("Ya estás en calculos", self.dicho("entrar a calculos"))

    # ---- salir ----
    def test_salir_vuelve_a_raiz_y_muestra_resumen(self):
        for frase in ["salir", "salir de la carpeta", "volver", "subir", "ir a raiz"]:
            self.dicho("entrar a calculos")
            out = self.dicho(frase)
            self.assertEqual(self.cmd.carpeta_actual, "", frase)
            self.assertIn("Saliste de calculos", out, frase)
            self.assertIn("Estás en: raíz", out, frase)
            self.assertIn("Carpetas: calculos (2)", out, frase)

    def test_salir_estando_en_raiz(self):
        out = self.dicho("salir")
        self.assertIn("Ya estás en la raíz", out)
        self.assertIn("Estás en: raíz", out)

    # ---- ver / filtrar ----
    def test_ver_carpeta_filtra_y_no_navega(self):
        for frase in ["ver calculos", "filtrar calculos", "listar calculos", "ver la carpeta calc"]:
            out = self.dicho(frase)
            self.assertIn("captura_1", out, frase)
            self.assertIn("captura_2", out, frase)
            self.assertNotIn("captura_3", out, frase)
            self.assertEqual(self.cmd.carpeta_actual, "", frase)     # filtrar no cambia la carpeta activa
            self.assertIsNone(self.cmd.pendiente)

    def test_ver_sin_argumentos_usa_activa_o_raiz(self):
        out = self.dicho("ver")                                      # sin carpeta activa -> raíz
        self.assertIn("captura_3", out)
        self.assertNotIn("captura_1", out)
        self.dicho("entrar a calculos")
        for frase in ["ver", "filtrar", "ver capturas"]:
            out = self.dicho(frase)
            self.assertIn("captura_1", out, frase)
            self.assertNotIn("captura_3", out, frase)

    def test_ver_carpeta_vacia_e_inexistente(self):
        self.assertIn("está vacía", self.dicho("ver vacia"))
        out = self.dicho("filtrar historia")
        self.assertIn("No existe una carpeta llamada", out)
        self.assertNotIn("Sigues en", out)                           # ver no navega

    def test_ver_raiz_y_listar_original(self):
        self.assertIn("captura_3", self.dicho("ver raiz"))
        self.dicho("entrar a calculos")
        out = self.dicho("ver raiz")
        self.assertIn("captura_3", out)
        self.assertNotIn("captura_1", out)
        self.assertIn("captura_1", self.dicho("listar"))             # "listar" sigue siendo el panorama global
        self.assertIn("Carpetas:", self.dicho("listar carpetas"))

    def test_ver_papelera(self):
        self.assertIn("papelera está vacía", self.dicho("ver papelera"))
        self.dicho("captura 3 eliminar"); self.dicho("proceder")
        out = self.dicho("ver papelera")
        self.assertIn("captura_3", out)
        self.assertIn("venía de: raíz", out)

    def test_ver_marca_la_captura_seleccionada(self):
        self.cmd.seleccionar(1)
        self.assertIn("* captura_1", self.dicho("ver calculos"))

    # ---- donde estoy ----
    def test_donde_estoy(self):
        self.dicho("entrar a calculos")
        for frase in ["donde estoy", "¿Dónde estoy?", "carpeta actual", "en qué carpeta estoy"]:
            out = self.dicho(frase)
            self.assertIn("Estás en: calculos (capturas/calculos)", out, frase)
            self.assertIn("Capturas aquí (2)", out, frase)

    def test_donde_en_carpeta_vacia(self):
        self.dicho("entrar a vacia")
        self.assertIn("carpeta vacía", self.dicho("donde estoy"))

    def test_carpeta_activa_desaparecida_vuelve_a_raiz(self):
        self.dicho("entrar a vacia")
        os.rmdir(self.ruta("vacia"))                                 # la borran a mano
        out = self.dicho("donde estoy")
        self.assertIn("ya no existe", out)
        self.assertIn("Estás en: raíz", out)
        self.assertEqual(self.cmd.carpeta_actual, "")

    def test_entrar_a_papelera(self):
        self.dicho("entrar a la papelera")
        self.assertEqual(self.cmd.carpeta_actual, "_papelera")
        self.assertIn("PAPELERA", self.dicho("donde estoy"))

    def test_propiedad_carpeta_actual(self):
        self.cmd.carpeta_actual = "calculos"
        self.assertEqual(self.cmd.carpeta_actual, "calculos")
        self.cmd.carpeta_actual = None
        self.assertEqual(self.cmd.carpeta_actual, "")

    # ---- son de solo lectura ----
    def test_la_navegacion_no_modifica_nada(self):
        antes = self.instantanea()
        for frase in ["entrar a calculos", "ver", "filtrar calculos", "donde estoy", "ver vacia", "ver papelera",
                      "entrar a historia", "entrar a fisica", "ver raiz", "carpeta actual", "salir", "1", "listar"]:
            self.dicho(frase)
        self.assertEqual(self.instantanea(), antes)
        self.assertIsNone(self.cmd.pendiente)

    def test_navegacion_no_cambia_la_seleccion(self):
        self.cmd.seleccionar(3)
        for frase in ["entrar a calculos", "ver", "salir", "donde estoy", "ver calculos"]:
            self.dicho(frase)
        self.assertEqual(self.cmd.seleccion, 3)

    # ---- el modo seguro sigue intacto ----
    def test_navegar_no_descarta_ni_confirma_un_comando_pendiente(self):
        self.dicho("captura 3 eliminar")
        self.assertIsNotNone(self.cmd.pendiente)
        for frase in ["entrar a calculos", "ver", "donde estoy", "salir"]:
            self.dicho(frase)
            self.assertIsNotNone(self.cmd.pendiente, frase)
        self.assertTrue(os.path.isfile(self.ruta("captura_3.png")))   # sigue sin ejecutarse
        self.assertIn("Se ejecutó", self.dicho("proceder"))
        self.assertTrue(os.path.isfile(self.ruta("_papelera", "captura_3.png")))

    def test_pendiente_expira_aunque_se_navegue(self):
        self.dicho("captura 3 eliminar")
        self.dicho("entrar a calculos")
        self.reloj.t += 25
        self.assertIn("tiempo agotado", self.dicho("proceder"))
        self.assertTrue(os.path.isfile(self.ruta("captura_3.png")))

    def test_crear_mover_eliminar_siguen_pidiendo_proceder_dentro_de_una_carpeta(self):
        self.dicho("entrar a calculos")
        out = self.dicho("crear carpeta nueva")
        self.assertIn("VISTA PREVIA", out)
        self.assertFalse(os.path.isdir(self.ruta("nueva")))
        self.dicho("proceder")
        self.assertTrue(os.path.isdir(self.ruta("nueva")))

        out = self.dicho("mover captura 3 a nueva")
        self.assertIn("VISTA PREVIA", out)
        self.assertTrue(os.path.isfile(self.ruta("captura_3.png")))
        self.dicho("cancelar")
        self.assertTrue(os.path.isfile(self.ruta("captura_3.png")))

        out = self.dicho("captura 1 eliminar")
        self.assertIn("VISTA PREVIA", out)
        self.assertTrue(os.path.isfile(self.ruta("calculos", "captura_1.png")))
        self.dicho("proceder")
        self.assertTrue(os.path.isfile(self.ruta("_papelera", "captura_1.png")))
        self.assertEqual(self.cmd.carpeta_actual, "calculos")         # ejecutar no altera la navegación

    def test_ver_refleja_los_cambios_tras_ejecutar(self):
        self.dicho("mover captura 3 a calculos"); self.dicho("proceder")
        out = self.dicho("ver calculos")
        self.assertIn("captura_3", out)
        self.assertIn("Capturas en calculos (capturas/calculos): 3", out)

    def test_ayuda_menciona_la_navegacion(self):
        out = self.dicho("ayuda")
        for palabra in ("entrar a", "salir", "ver papelera", "donde estoy"):
            self.assertIn(palabra, out)


if __name__ == "__main__":
    unittest.main()

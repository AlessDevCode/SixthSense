"""
command_manager.py
==================
Gestión de capturas por comandos (voz o texto) en MODO SEGURO.

Flujo de cada comando que modifica archivos:

    1. Se interpreta la frase (command_parser.py) y se arma un PLAN.
    2. Se muestra en la terminal una VISTA PREVIA: acción, capturas/archivos
       implicados y ruta origen -> destino. Todavía no se ha tocado nada.
    3. Solo si dices/escribes "Proceder" se ejecuta. "Cancelar" lo descarta.
       Si pasa el tiempo (config.commands.confirm_timeout_s) se descarta solo,
       para que un "Proceder" tardío no ejecute un comando viejo.
    4. Al terminar se muestra un resumen: "Se ejecutó: ...".

Los comandos de solo lectura (listar, ayuda, "captura 1") no piden confirmación.
La transcripción OCR ("transcribir captura 1 en pdf") tampoco la pide: solo CREA un archivo nuevo en
capturas/_transcripciones/ (nunca sobrescribe ni mueve nada) y corre en segundo plano.
Tampoco la navegación por carpetas (entrar/salir/ver/dónde estoy): solo cambian la
"carpeta activa" de consulta (`carpeta_actual`) y nunca modifican archivos ni descartan
un comando pendiente de confirmación.

Piezas:
    CommandManager : lógica (interpreta, previsualiza, confirma, ejecuta). Sin hilos ni micrófono.
    CommandService : arranca los hilos de entrada (terminal/voz) y una cola; úsalo desde main.py.
"""
import os
import queue
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from capture_registry import Captura, CaptureRegistry, RegistroError
from command_parser import Comando, ErrorComando, buscar_carpeta, interpretar
from config import CommandConfig
from text_utils import coincide, normalizar, slug_carpeta
from voice_input import TerminalListener, VoiceListener

GRACIA_VOZ_S = 3.0    # margen para que un "Proceder" ya dicho alcance a transcribirse antes de expirar
SOLO_LECTURA = ("listar", "ayuda", "seleccionar", "entrar", "salir", "ver", "donde")
_RELLENO_CONFIRMACION = {"si", "ok", "okay", "por", "favor", "ya", "entonces", "pues", "bueno", "dale"}

AYUDA = """\
Comandos (di o escribe; los que modifican archivos piden confirmar con "Proceder"):
  crear carpeta <nombre>          ej: crear carpeta calculos
  mover captura <n> a <carpeta>   ej: mueve captura 1 a calculos  |  captura 1 mover a calculos
  eliminar captura <n>            ej: captura 1 eliminar  (va a la papelera, no se borra)
  captura <n>   o   <n>           selecciona y muestra una captura
  listar [carpetas]               muestra capturas y carpetas
Transcripción (OCR) sin confirmación; crea un archivo nuevo, no modifica nada:
  transcribir captura <n> en txt|pdf|docx   ej: transcribir captura uno a pdf | transcribir captura 2 en docs
  transcribir                     usa la captura seleccionada y el formato por defecto
Navegación por carpetas (solo consulta, sin confirmación):
  entrar a <carpeta>              ej: entrar a calculos | ir a calculos | abrir calculos
  salir                           ej: salir | volver | subir | ir a raiz  (vuelve a la raíz)
  ver [<carpeta>]                 ej: ver calculos | filtrar calculos | ver  (carpeta activa)
  ver papelera                    capturas eliminadas (recuperables)
  donde estoy                     muestra la carpeta activa
  Si omites la captura se usa la seleccionada (la última capturada o consultada).
  mover a raiz / mover a papelera también funcionan.
  Proceder / Cancelar             confirma o descarta el comando pendiente"""


def imprimir(mensaje: str) -> None:
    """print() que no se cae si la consola no soporta algún carácter."""
    try:
        print(mensaje, flush=True)
    except UnicodeEncodeError:
        print(mensaje.encode("ascii", "replace").decode("ascii"), flush=True)


@dataclass
class Accion:
    tipo: str                         # "crear_carpeta" | "mover" | "papelera"
    descripcion: str = ""
    carpeta: str = ""                 # carpeta a crear / destino del movimiento
    captura_id: Optional[int] = None
    pares: List[Tuple[str, str]] = field(default_factory=list)   # (origen, destino): solo para la vista previa


@dataclass
class Plan:
    titulo: str
    acciones: List[Accion]
    avisos: List[str]
    texto: str                        # lo que se dijo/escribió
    fuente: str                       # "voz" | "texto"
    expira: float                     # instante (reloj del manager) en que se descarta


class CommandManager:
    def __init__(self, registro: CaptureRegistry, cfg: Optional[CommandConfig] = None,
                 salida: Callable[[str], None] = imprimir, reloj: Callable[[], float] = time.monotonic,
                 ocr=None):
        self.reg = registro
        self.ocr = ocr                     # OcrService (o None si el OCR está desactivado)
        self.cfg = cfg or CommandConfig()
        self.out = salida
        self._reloj = reloj
        self._lock = threading.RLock()
        self._pendiente: Optional[Plan] = None
        self._seleccion: Optional[int] = None
        self._carpeta_actual: str = ""     # carpeta de navegación ("" = raíz); solo afecta a ver/filtrar

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------
    @property
    def pendiente(self) -> Optional[Plan]:
        return self._pendiente

    @property
    def seleccion(self) -> Optional[int]:
        return self._seleccion

    @property
    def carpeta_actual(self) -> str:
        """Carpeta en la que navega el usuario ("" = raíz). Lectura/escritura seguras entre hilos."""
        with self._lock:
            return self._carpeta_actual

    @carpeta_actual.setter
    def carpeta_actual(self, carpeta: str) -> None:
        with self._lock:
            self._carpeta_actual = carpeta or ""

    def seleccionar(self, captura_id: Optional[int]) -> None:
        """La captura 'actual' sobre la que actúan los comandos sin número (p. ej. la recién capturada)."""
        with self._lock:
            self._seleccion = captura_id

    def segundos_restantes(self) -> Optional[float]:
        """Segundos que le quedan al comando pendiente para confirmarse (None si no hay pendiente)."""
        plan = self._pendiente
        return None if plan is None else max(0.0, plan.expira - self._reloj())

    def tick(self) -> None:
        """Llamar periódicamente: descarta el comando pendiente si venció el tiempo."""
        with self._lock:
            self._revisar_expiracion(self._reloj() - GRACIA_VOZ_S)

    def procesar_texto(self, texto: str, fuente: str = "texto", momento: Optional[float] = None) -> None:
        """Punto de entrada único para lo que se dice o escribe."""
        with self._lock:
            ahora = self._reloj() if momento is None else momento
            self._revisar_expiracion(ahora)
            norm = normalizar(texto)
            if not norm:
                return
            if self._es_palabra(norm, self.cfg.confirm_words):
                self._confirmar()
            elif self._es_palabra(norm, self.cfg.cancel_words):
                self._cancelar()
            else:
                self._nuevo_comando(texto, fuente, ahora)

    # ------------------------------------------------------------------
    # Confirmación / cancelación / expiración
    # ------------------------------------------------------------------
    @staticmethod
    def _es_palabra(norm: str, palabras) -> bool:
        tokens = [t for t in norm.split() if t not in _RELLENO_CONFIRMACION]
        return len(tokens) == 1 and coincide(tokens[0], palabras, 0.85)

    def _revisar_expiracion(self, ahora: float) -> None:
        if self._pendiente is not None and ahora > self._pendiente.expira:
            self.out(f"[tiempo agotado] Se descartó el comando pendiente: {self._pendiente.titulo}\n"
                     "                Nada fue modificado.")
            self._pendiente = None

    def _confirmar(self) -> None:
        if self._pendiente is None:
            self.out("No hay ningún comando pendiente de confirmación.")
            return
        plan, self._pendiente = self._pendiente, None
        self._ejecutar(plan)

    def _cancelar(self) -> None:
        if self._pendiente is None:
            self.out("No hay ningún comando pendiente que cancelar.")
            return
        self.out(f"Cancelado: {self._pendiente.titulo}. Nada fue modificado.")
        self._pendiente = None

    # ------------------------------------------------------------------
    # Nuevo comando
    # ------------------------------------------------------------------
    def _nuevo_comando(self, texto: str, fuente: str, ahora: float) -> None:
        try:
            cmd = interpretar(texto)
            if cmd.accion in SOLO_LECTURA:
                self._lectura(cmd)                    # no pide confirmación ni descarta el pendiente
                return
            if cmd.accion == "transcribir":
                self._transcribir(cmd)                # crea un archivo nuevo; no pide confirmación
                return
            plan = self._construir_plan(cmd, texto, fuente, ahora)
        except (ErrorComando, RegistroError) as e:
            self.out(f"[!] {e}")
            if self._pendiente is not None:
                self.out(f'    Sigue pendiente: {self._pendiente.titulo}. Di o escribe "Proceder" o "Cancelar".')
            return

        if self._pendiente is not None:
            self.out(f"Se descartó el comando pendiente: {self._pendiente.titulo}")
        self._pendiente = plan
        self.out(self._formatear_plan(plan))

    # ---- comandos de solo lectura ----
    def _lectura(self, cmd: Comando) -> None:
        if cmd.accion == "ayuda":
            self.out(AYUDA)
        elif cmd.accion == "listar":
            self.out(self._texto_listado(cmd.que))
        elif cmd.accion == "entrar":
            self.out(self._entrar(cmd))
        elif cmd.accion == "salir":
            self.out(self._salir())
        elif cmd.accion == "ver":
            self.out(self._ver(cmd))
        elif cmd.accion == "donde":
            self.out(self._resumen_ubicacion())
        else:  # seleccionar
            c = self._resolver_captura(cmd.ref)
            self.out(self._texto_captura(c))

    def _texto_captura(self, c: Captura) -> str:
        lineas = [f"{c.nombre} | carpeta: {self._etiqueta_carpeta(c.carpeta)} | creada: {c.creada or '?'}"]
        for tipo, ruta in self.reg.rutas(c).items():
            lineas.append(f"  {tipo}: {self.reg.mostrar(ruta)}")
        lineas.append("  (captura seleccionada: los comandos sin número se aplican a esta)")
        return "\n".join(lineas)

    def _texto_listado(self, que: str) -> str:
        capturas = self.reg.todas()
        carpetas = self.reg.carpetas()
        lineas = []
        if que == "capturas":
            lineas.append(f"Capturas ({len(capturas)}):" if capturas else "Aún no hay capturas (usa la tecla C).")
            for c in capturas:
                marca = "*" if c.id == self._seleccion else " "
                versiones = "+".join(c.archivos) or "-"
                lineas.append(f" {marca} {c.nombre:<12} [{self._etiqueta_carpeta(c.carpeta)}]  "
                              f"{c.creada}  ({versiones})")
            if capturas and self._seleccion is not None:
                lineas.append("   (* = seleccionada)")
        cuenta = {}
        for c in capturas:
            cuenta[c.carpeta] = cuenta.get(c.carpeta, 0) + 1
        if carpetas:
            lineas.append("Carpetas: " + ", ".join(f"{n} ({cuenta.get(n, 0)})" for n in carpetas))
        else:
            lineas.append("Carpetas: (ninguna todavía; prueba: crear carpeta calculos)")
        if cuenta.get(self.reg.papelera):
            lineas.append(f"Papelera: {cuenta[self.reg.papelera]} captura(s)")
        return "\n".join(lineas)

    # ------------------------------------------------------------------
    # Transcripción OCR (crea un archivo NUEVO; no modifica ni mueve nada)
    # ------------------------------------------------------------------
    def _transcribir(self, cmd: Comando) -> None:
        if self.ocr is None:
            raise ErrorComando("El OCR está desactivado en esta ejecución.")
        c = self._resolver_captura(cmd.ref)
        formato = cmd.formato or self.ocr.cfg.default_format
        problema = self.ocr.verificar(formato)
        if problema:
            raise ErrorComando(problema)

        rutas = self.reg.rutas(c)
        ruta = rutas.get(self.ocr.cfg.source_version) or rutas.get("original")
        if not ruta or not os.path.isfile(ruta):
            raise ErrorComando(f"No se encuentra la imagen de {c.nombre} en disco.")

        self.out(f"Transcribiendo {c.nombre} a {formato.upper()}... (en segundo plano; "
                 "la primera vez tarda más porque carga el motor OCR)")
        self.ocr.transcribir(c.nombre, ruta, formato, self._ocr_terminado)

    def _vista_previa_texto(self, texto: str) -> List[str]:
        cfg = self.ocr.cfg
        lineas = [l.strip() for l in texto.splitlines() if l.strip()]
        mostradas, usados = [], 0
        for l in lineas[:cfg.preview_lines]:
            l = l if len(l) <= 110 else l[:107] + "..."
            if usados + len(l) > cfg.preview_chars:
                break
            mostradas.append(l)
            usados += len(l)
        if len(mostradas) < len(lineas):
            mostradas.append(f"(... {len(lineas) - len(mostradas)} línea(s) más en el archivo)")
        return mostradas

    def _ocr_terminado(self, res, error: Optional[str]) -> None:
        """Se llama desde el hilo del OCR cuando termina (bien o mal)."""
        if error:
            self.out(f"[!] No se pudo transcribir: {error}")
            return
        if not res.texto.strip():
            self.out(f"[!] No se detectó texto en {res.captura} (motor {res.motor}). Prueba con una captura más "
                     'nítida o con mejor luz; la letra manuscrita casi no se reconoce.')
            return
        conf = f" | confianza {res.confianza * 100:.0f}%" if res.confianza is not None else ""
        lineas = [f"Se ejecutó: TRANSCRIBIR {res.captura} -> {res.formato.upper()}",
                  f"  [OK] Guardado en: {self.reg.mostrar(res.archivo)}",
                  f"  Motor: {res.motor} | {res.lineas} línea(s) | {res.caracteres} caracteres{conf} | {res.segundos:.1f} s",
                  "  Vista previa del texto:"]
        lineas += [f"    | {l}" for l in self._vista_previa_texto(res.texto)]
        self.out("\n".join(lineas))

    # ------------------------------------------------------------------
    # Navegación por carpetas (solo lectura; nunca tocan archivos ni el índice)
    # ------------------------------------------------------------------
    def _capturas_en(self, carpeta: str) -> List[Captura]:
        return [c for c in self.reg.todas() if c.carpeta == carpeta]

    def _carpeta_vigente(self) -> str:
        """Carpeta activa; si la borraron o movieron a mano, vuelve a la raíz avisando."""
        actual = self._carpeta_actual
        if actual in ("", self.reg.papelera):
            return actual
        if actual not in self.reg.carpetas():
            self.out(f'[!] La carpeta activa "{actual}" ya no existe; se volvió a la raíz.')
            self._carpeta_actual = ""
            return ""
        return actual

    def _resolver_carpeta_nav(self, cmd: Comando) -> str:
        """Carpeta a la que se refiere un comando de navegación ('' = raíz) o ErrorComando."""
        if cmd.destino_raiz:
            return ""
        if cmd.papelera:
            return self.reg.papelera
        if cmd.usar_activa:
            return self._carpeta_vigente()
        existentes = self.reg.carpetas()
        res = buscar_carpeta(cmd.carpeta, existentes, self.cfg.folder_match_threshold)
        if res.estado == "encontrada":
            return res.carpeta
        if res.estado == "ambigua":
            raise ErrorComando(f'"{cmd.carpeta}" coincide con varias carpetas: {", ".join(res.candidatos)}. '
                               "Di el nombre completo.")
        msg = f'No existe una carpeta llamada "{cmd.carpeta}".'
        if res.parecida:
            msg += f' ¿Querías decir "{res.parecida}"?'
        if existentes:
            msg += f" Carpetas disponibles: {', '.join(existentes)}."
        else:
            msg += ' Aún no hay carpetas (crea una con: "crear carpeta <nombre>").'
        raise ErrorComando(msg)

    def _linea_captura(self, c: Captura, con_origen: bool = False) -> str:
        marca = "*" if c.id == self._seleccion else " "
        versiones = "+".join(c.archivos) or "-"
        extra = f" (venía de: {c.carpeta_previa or 'raíz'})" if con_origen else ""
        return f" {marca} {c.nombre:<12} {c.creada}  ({versiones}){extra}"

    def _resumen_ubicacion(self) -> str:
        carpeta = self._carpeta_vigente()
        ruta = self.reg.mostrar(self.reg.ruta_carpeta(carpeta))
        aqui = self._capturas_en(carpeta)
        lineas = [f"Estás en: {self._etiqueta_carpeta(carpeta)} ({ruta})"]
        if aqui:
            nombres = ", ".join(c.nombre for c in aqui[:10]) + (" ..." if len(aqui) > 10 else "")
            lineas.append(f"  Capturas aquí ({len(aqui)}): {nombres}")
        else:
            lineas.append("  Capturas aquí: ninguna" + (" (carpeta vacía)" if carpeta else ""))
        if carpeta == "":
            cuenta = {}
            for c in self.reg.todas():
                cuenta[c.carpeta] = cuenta.get(c.carpeta, 0) + 1
            carpetas = self.reg.carpetas()
            if carpetas:
                lineas.append("  Carpetas: " + ", ".join(f"{n} ({cuenta.get(n, 0)})" for n in carpetas))
            else:
                lineas.append("  Carpetas: (ninguna todavía)")
            if cuenta.get(self.reg.papelera):
                lineas.append(f"  Papelera: {cuenta[self.reg.papelera]} captura(s)")
            lineas.append("  Comandos: entrar a <carpeta> | ver <carpeta> | ver papelera")
        else:
            lineas.append("  Comandos: ver | salir (volver a la raíz)")
        return "\n".join(lineas)

    def _entrar(self, cmd: Comando) -> str:
        try:
            destino = self._resolver_carpeta_nav(cmd)
        except ErrorComando as e:
            raise ErrorComando(f"{e} Sigues en {self._etiqueta_carpeta(self._carpeta_actual)}.") from None
        if destino == self._carpeta_actual:
            return f"Ya estás en {self._etiqueta_carpeta(destino)}.\n" + self._resumen_ubicacion()
        self._carpeta_actual = destino
        return self._resumen_ubicacion()

    def _salir(self) -> str:
        previa = self._carpeta_vigente()
        self._carpeta_actual = ""
        if previa == "":
            encabezado = "Ya estás en la raíz."
        else:
            encabezado = f"Saliste de {self._etiqueta_carpeta(previa)}."
        return encabezado + "\n" + self._resumen_ubicacion()

    def _ver(self, cmd: Comando) -> str:
        """Capturas de una carpeta (filtro). No cambia la carpeta activa."""
        carpeta = self._resolver_carpeta_nav(cmd)
        ruta = self.reg.mostrar(self.reg.ruta_carpeta(carpeta))
        capturas = self._capturas_en(carpeta)
        if not capturas:
            if carpeta == "":
                return 'La raíz no tiene capturas sueltas ("listar" muestra todas, incluidas las de carpetas).'
            if carpeta == self.reg.papelera:
                return "La papelera está vacía."
            return f'La carpeta "{carpeta}" está vacía ({ruta}).'
        en_papelera = carpeta == self.reg.papelera
        lineas = [f"Capturas en {self._etiqueta_carpeta(carpeta)} ({ruta}): {len(capturas)}"]
        lineas += [self._linea_captura(c, con_origen=en_papelera) for c in capturas]
        if any(c.id == self._seleccion for c in capturas):
            lineas.append("   (* = seleccionada)")
        return "\n".join(lineas)

    # ------------------------------------------------------------------
    # Construcción de planes (sin modificar nada)
    # ------------------------------------------------------------------
    def _construir_plan(self, cmd: Comando, texto: str, fuente: str, ahora: float) -> Plan:
        if cmd.accion == "crear_carpeta":
            titulo, acciones, avisos = self._plan_crear(cmd)
        elif cmd.accion == "mover":
            titulo, acciones, avisos = self._plan_mover(cmd)
        else:  # eliminar
            titulo, acciones, avisos = self._plan_eliminar(cmd)
        return Plan(titulo, acciones, avisos, texto, fuente, ahora + self.cfg.confirm_timeout_s)

    def _resolver_captura(self, ref) -> Captura:
        if ref is None or ref.especial == "actual":
            if self._seleccion is None:
                raise ErrorComando('No hay captura seleccionada. Indica cuál, por ejemplo: "captura 1".')
            c = self.reg.get(self._seleccion)
            if c is None:
                raise ErrorComando("La captura seleccionada ya no existe. Indica cuál, por ejemplo: \"captura 1\".")
        elif ref.especial == "ultima":
            ultima = self.reg.ultima_id()
            c = self.reg.get(ultima) if ultima is not None else None
            if c is None:
                raise ErrorComando("Aún no hay capturas (usa la tecla C).")
        else:
            c = self.reg.get(ref.numero)
            if c is None:
                ids = [x.nombre for x in self.reg.todas()]
                detalle = f" Disponibles: {', '.join(ids[:12])}." if ids else " Aún no hay capturas (usa la tecla C)."
                raise ErrorComando(f"No existe captura_{ref.numero}.{detalle}")
        self._seleccion = c.id
        return c

    def _etiqueta_carpeta(self, carpeta: str) -> str:
        if carpeta == "":
            return "raíz"
        if carpeta == self.reg.papelera:
            return "PAPELERA"
        return carpeta

    def _pares(self, c: Captura, destino: str) -> List[Tuple[str, str]]:
        origen, final = self.reg.rutas(c), self.reg.rutas(c, destino)
        return [(origen[t], final[t]) for t in c.archivos]

    def _plan_crear(self, cmd: Comando):
        nombre = slug_carpeta(cmd.carpeta)
        self.reg.validar_nombre_carpeta(nombre)
        existentes = self.reg.carpetas()
        if nombre in existentes:
            raise ErrorComando(f'La carpeta "{nombre}" ya existe.')
        avisos = []
        parecida = buscar_carpeta(nombre.replace("_", " "), existentes, self.cfg.folder_match_threshold)
        if parecida.estado != "ninguna":
            cercanas = parecida.candidatos or [parecida.carpeta]
            avisos.append(f"Ya existe una carpeta parecida: {', '.join(cercanas)}.")
        ruta = self.reg.mostrar(self.reg.ruta_carpeta(nombre))
        accion = Accion("crear_carpeta", f"Crear carpeta: {ruta}", carpeta=nombre)
        return f'CREAR carpeta "{nombre}"', [accion], avisos

    def _plan_mover(self, cmd: Comando):
        c = self._resolver_captura(cmd.ref)
        acciones: List[Accion] = []
        avisos: List[str] = []

        if cmd.destino_raiz:
            destino = ""
        else:
            res = buscar_carpeta(cmd.carpeta, self.reg.carpetas(), self.cfg.folder_match_threshold)
            if res.estado == "encontrada":
                destino = res.carpeta
            elif res.estado == "ambigua":
                raise ErrorComando(f'"{cmd.carpeta}" coincide con varias carpetas: {", ".join(res.candidatos)}. '
                                   "Di el nombre completo.")
            else:
                destino = slug_carpeta(cmd.carpeta)
                self.reg.validar_nombre_carpeta(destino)
                ruta = self.reg.mostrar(self.reg.ruta_carpeta(destino))
                acciones.append(Accion("crear_carpeta", f"Crear carpeta: {ruta}", carpeta=destino))
                aviso = f'No existe una carpeta parecida a "{cmd.carpeta}"; se creará "{destino}".'
                if res.parecida:
                    aviso += f' (¿Querías decir "{res.parecida}"? Cancela y repite el comando.)'
                avisos.append(aviso)

        if c.carpeta == destino:
            raise ErrorComando(f"{c.nombre} ya está en {self._etiqueta_carpeta(destino)}.")
        if self.reg.en_papelera(c):
            avisos.append(f"{c.nombre} está en la papelera: se restaurará.")

        n = len(c.archivos)
        acciones.append(Accion("mover", f"Mover {c.nombre} ({n} archivo{'s' if n != 1 else ''}):",
                               carpeta=destino, captura_id=c.id, pares=self._pares(c, destino)))
        destino_txt = "la raíz" if destino == "" else f'la carpeta "{destino}"'
        return f"MOVER {c.nombre} -> {destino_txt}", acciones, avisos

    def _plan_eliminar(self, cmd: Comando):
        c = self._resolver_captura(cmd.ref)
        if self.reg.en_papelera(c):
            raise ErrorComando(f"{c.nombre} ya está en la papelera.")
        n = len(c.archivos)
        accion = Accion("papelera", f"Enviar {c.nombre} a la papelera ({n} archivo{'s' if n != 1 else ''}):",
                        carpeta=self.reg.papelera, captura_id=c.id, pares=self._pares(c, self.reg.papelera))
        avisos = ["No se borra definitivamente: queda en la papelera y se puede recuperar con "
                  f'"mover {c.nombre.replace("_", " ")} a <carpeta>".']
        return f"ELIMINAR {c.nombre} (enviar a la papelera)", [accion], avisos

    # ------------------------------------------------------------------
    # Presentación
    # ------------------------------------------------------------------
    def _formatear_plan(self, plan: Plan) -> str:
        barra = "=" * 66
        origen = "Escuché" if plan.fuente == "voz" else "Escribiste"
        lineas = [barra, "VISTA PREVIA  (todavía no se ha modificado nada)",
                  f'{origen}: "{plan.texto.strip()}"', f"Se hará: {plan.titulo}"]
        for i, a in enumerate(plan.acciones, 1):
            lineas.append(f"  {i}) {a.descripcion}")
            for origen_ruta, destino_ruta in a.pares:
                lineas.append(f"       {self.reg.mostrar(origen_ruta)}")
                lineas.append(f"         -> {self.reg.mostrar(destino_ruta)}")
        for aviso in plan.avisos:
            lineas.append(f"  [!] {aviso}")
        lineas.append(f'Di o escribe "Proceder" para ejecutar, o "Cancelar" para descartar '
                      f"(expira en {self.cfg.confirm_timeout_s:.0f} s).")
        lineas.append(barra)
        return "\n".join(lineas)

    # ------------------------------------------------------------------
    # Ejecución
    # ------------------------------------------------------------------
    def _ejecutar(self, plan: Plan) -> None:
        resultados: List[str] = []
        completo = True
        for a in plan.acciones:
            try:
                if a.tipo == "crear_carpeta":
                    ruta = self.reg.crear_carpeta(a.carpeta)
                    resultados.append(f"[OK] Carpeta creada: {self.reg.mostrar(ruta)}")
                elif a.tipo == "mover":
                    c, rutas = self.reg.mover(a.captura_id, a.carpeta)
                    dest = "la raíz" if a.carpeta == "" else self.reg.mostrar(self.reg.ruta_carpeta(a.carpeta))
                    resultados.append(f"[OK] {c.nombre} movida a {dest} ({len(rutas)} archivo(s))")
                    self._seleccion = c.id
                elif a.tipo == "papelera":
                    c, rutas = self.reg.enviar_a_papelera(a.captura_id)
                    resultados.append(f"[OK] {c.nombre} enviada a la papelera: "
                                      f"{self.reg.mostrar(self.reg.ruta_carpeta(self.reg.papelera))} (recuperable)")
                    self._seleccion = c.id
            except RegistroError as e:
                resultados.append(f"[ERROR] {e}")
                completo = False
                break

        if completo:
            cabecera = f"Se ejecutó: {plan.titulo}"
        else:
            cabecera = f"No se pudo completar: {plan.titulo}"
            resultados.append("Los pasos restantes no se ejecutaron.")
        self.out("\n".join([cabecera] + [f"  {r}" for r in resultados]))


# ======================================================================
# Servicio: hilos de entrada + cola + hilo de trabajo (se usa desde main.py)
# ======================================================================
class CommandService:
    def __init__(self, registro: CaptureRegistry, cfg: CommandConfig, salida: Callable[[str], None] = imprimir,
                 ocr=None):
        self.cfg = cfg
        self.out = salida
        self.manager = CommandManager(registro, cfg, salida, ocr=ocr)
        self._cola: "queue.Queue" = queue.Queue()
        self._detener = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, daemon=True, name="comandos-worker")
        self._terminal: Optional[TerminalListener] = None
        self._voz: Optional[VoiceListener] = None

    def start(self, usar_voz: bool = False, usar_terminal: bool = True) -> None:
        self._hilo.start()
        if not usar_terminal:
            pass                                   # la interfaz gráfica envía los comandos con enviar()
        elif sys.stdin is not None and sys.stdin.isatty():
            self._terminal = TerminalListener(self._encolar)
            self._terminal.start()
            self.out('[comandos] Escribe un comando en esta terminal (ej. "crear carpeta calculos") y Enter. '
                     '"ayuda" muestra la lista.')
        else:
            self.out("[comandos] La terminal no es interactiva: los comandos por texto no estarán disponibles.")
        if usar_voz:
            self._voz = VoiceListener(self.cfg, self._encolar, self.out)
            self._voz.start()

    def stop(self) -> None:
        self._detener.set()
        if self._voz is not None:
            self._voz.detener()

    def seleccionar(self, captura_id: Optional[int]) -> None:
        self.manager.seleccionar(captura_id)

    def enviar(self, texto: str, fuente: str = "ui", momento: Optional[float] = None) -> None:
        """Entrada para la interfaz gráfica y el puente móvil. Seguro entre hilos."""
        self._encolar(texto, fuente, momento)

    @property
    def voz_activa(self) -> Optional[bool]:
        """None = sin voz (no solicitada o falló al iniciar) | True = escuchando | False = pausada."""
        if self._voz is None or not self._voz.is_alive():
            return None
        return not self._voz.pausado

    def alternar_voz(self) -> Optional[bool]:
        if self.voz_activa is None:
            return None
        return self._voz.alternar()

    # ---- internos ----
    def _encolar(self, texto: str, fuente: str = "texto", momento: Optional[float] = None) -> None:
        self._cola.put((texto, fuente, time.monotonic() if momento is None else momento))

    def _bucle(self) -> None:
        while not self._detener.is_set():
            try:
                texto, fuente, momento = self._cola.get(timeout=0.5)
            except queue.Empty:
                self.manager.tick()
                continue
            try:
                self.manager.procesar_texto(texto, fuente, momento)
            except Exception as e:  # noqa: BLE001 - un comando defectuoso no debe tumbar el hilo
                self.out(f"[!] Error interno al procesar el comando: {e}")

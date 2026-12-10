"""
capture_registry.py
===================
Índice/registro de capturas: nombres `captura_N`, ubicación (carpeta) de cada
una y operaciones de archivos (crear carpeta, mover, enviar a papelera).

Estructura en disco (dentro de `capturas/`):

    capturas/
    ├── indice.json                 <- registro (se reconstruye solo desde los archivos si se pierde)
    ├── captura_1.png               <- original
    ├── captura_1_mejorada.png      <- versión con contraste mejorado
    ├── calculos/                   <- carpetas creadas por comandos
    │   └── captura_2.png ...
    └── _papelera/                  <- "eliminar" mueve aquí; nada se borra de golpe

Reglas:
- Los números NUNCA se reutilizan (aunque una captura vaya a la papelera), así
  "captura 3" siempre se refiere a la misma imagen.
- Este módulo no sabe de voz ni de confirmaciones: solo ejecuta operaciones
  validadas. La seguridad (vista previa + "Proceder") vive en command_manager.py.
- Es seguro entre hilos (la captura corre en el hilo principal y los comandos en otro).
"""
import json
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

INDICE_NOMBRE = "indice.json"
_PATRON_ARCHIVO = re.compile(r"^captura_(\d+)(_mejorada)?\.png$")
_PATRON_CARPETA = re.compile(r"^[a-z0-9][a-z0-9_]{0,39}$")

# Nombres que no se permiten para carpetas (alias de comandos y nombres reservados de Windows)
RESERVADOS = {"papelera", "basura", "reciclaje", "raiz", "principal", "inicio",
              "con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


class RegistroError(Exception):
    """Operación imposible o rechazada (el mensaje es para mostrar al usuario)."""


@dataclass
class Captura:
    id: int
    creada: str = ""
    carpeta: str = ""                 # "" = raíz de capturas/ | "calculos" | "_papelera"
    carpeta_previa: str = ""          # de dónde venía antes de ir a la papelera
    archivos: Dict[str, str] = field(default_factory=dict)   # {"original": "captura_1.png", "mejorada": "..."}
    metadata: dict = field(default_factory=dict)

    @property
    def nombre(self) -> str:
        return f"captura_{self.id}"


class CaptureRegistry:
    def __init__(self, raiz: str, papelera: str = "_papelera"):
        self.root = os.path.abspath(raiz)          # .../capturas
        self.base = os.path.dirname(self.root)     # carpeta del proyecto (para mostrar rutas relativas)
        self.papelera = papelera
        self._lock = threading.RLock()
        self._capturas: Dict[int, Captura] = {}
        self._siguiente = 1
        self.avisos: List[str] = []

        os.makedirs(self.root, exist_ok=True)
        self._cargar()
        self.avisos += self.reconciliar()
        self._guardar()
        for aviso in self.avisos:
            print(f"[registro] {aviso}")

    # ------------------------------------------------------------------
    # Consulta
    # ------------------------------------------------------------------
    @property
    def _ruta_indice(self) -> str:
        return os.path.join(self.root, INDICE_NOMBRE)

    def get(self, captura_id: int) -> Optional[Captura]:
        with self._lock:
            return self._capturas.get(captura_id)

    def todas(self) -> List[Captura]:
        with self._lock:
            return sorted(self._capturas.values(), key=lambda c: c.id)

    def ultima_id(self) -> Optional[int]:
        """Id de la captura más reciente que NO está en la papelera."""
        with self._lock:
            ids = [c.id for c in self._capturas.values() if not self.en_papelera(c)]
            return max(ids) if ids else None

    def en_papelera(self, c: Captura) -> bool:
        return c.carpeta == self.papelera

    def carpetas(self) -> List[str]:
        """Carpetas de usuario existentes en disco (excluye papelera y ocultas)."""
        with self._lock:
            try:
                nombres = os.listdir(self.root)
            except OSError:
                return []
            return sorted(n for n in nombres
                          if os.path.isdir(os.path.join(self.root, n)) and not n.startswith(("_", ".")))

    def _dir(self, carpeta: str) -> str:
        return self.root if not carpeta else os.path.join(self.root, *carpeta.split("/"))

    def ruta_carpeta(self, carpeta: str) -> str:
        return self._dir(carpeta)

    def rutas(self, c: Captura, carpeta: Optional[str] = None) -> Dict[str, str]:
        """Rutas absolutas de los archivos de la captura (en su carpeta actual o en `carpeta`)."""
        base = self._dir(c.carpeta if carpeta is None else carpeta)
        return {tipo: os.path.join(base, fn) for tipo, fn in c.archivos.items()}

    def mostrar(self, ruta: str) -> str:
        """Ruta relativa al proyecto con '/', para mostrar en terminal."""
        try:
            return os.path.relpath(ruta, self.base).replace(os.sep, "/")
        except ValueError:
            return ruta

    # ------------------------------------------------------------------
    # Altas (las usa capture_handler.procesar_captura)
    # ------------------------------------------------------------------
    def reservar_id(self) -> int:
        with self._lock:
            n = self._siguiente
            self._siguiente += 1
            self._guardar()
            return n

    def agregar(self, captura_id: int, archivos: Dict[str, str], metadata: Optional[dict] = None) -> Captura:
        with self._lock:
            c = Captura(id=captura_id, creada=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        carpeta="", archivos=dict(archivos), metadata=dict(metadata or {}))
            self._capturas[captura_id] = c
            self._guardar()
            return c

    # ------------------------------------------------------------------
    # Operaciones de archivos
    # ------------------------------------------------------------------
    @staticmethod
    def validar_nombre_carpeta(nombre: str) -> None:
        if not nombre:
            raise RegistroError("El nombre de la carpeta está vacío.")
        if not _PATRON_CARPETA.match(nombre):
            raise RegistroError(f'Nombre de carpeta no válido: "{nombre}" (usa letras y números, máx. 40).')
        if nombre in RESERVADOS:
            raise RegistroError(f'"{nombre}" es un nombre reservado; elige otro.')

    def crear_carpeta(self, nombre: str) -> str:
        with self._lock:
            self.validar_nombre_carpeta(nombre)
            ruta = self._dir(nombre)
            if os.path.exists(ruta):
                raise RegistroError(f'La carpeta "{nombre}" ya existe.')
            try:
                os.makedirs(ruta)
            except OSError as e:
                raise RegistroError(f"No se pudo crear la carpeta: {e.strerror or e}") from e
            return ruta

    def mover(self, captura_id: int, carpeta: str) -> Tuple[Captura, Dict[str, str]]:
        """Mueve TODOS los archivos de la captura a `carpeta` ("" = raíz). Con reversión si algo falla."""
        with self._lock:
            c = self._capturas.get(captura_id)
            if c is None:
                raise RegistroError(f"captura_{captura_id} no existe en el índice.")
            if carpeta == c.carpeta:
                raise RegistroError(f"{c.nombre} ya está en esa carpeta.")

            destino_dir = self._dir(carpeta)
            if carpeta == self.papelera:
                os.makedirs(destino_dir, exist_ok=True)
            elif not os.path.isdir(destino_dir):
                raise RegistroError(f'La carpeta "{carpeta}" no existe.')

            pares = []
            for tipo, fn in c.archivos.items():
                origen = os.path.join(self._dir(c.carpeta), fn)
                destino = os.path.join(destino_dir, fn)
                if not os.path.isfile(origen):
                    raise RegistroError(f"No se encuentra {self.mostrar(origen)} (¿lo movieron a mano?).")
                if os.path.exists(destino):
                    raise RegistroError(f"Ya existe {self.mostrar(destino)}; no se sobrescribe.")
                pares.append((origen, destino))

            hechos = []
            try:
                for origen, destino in pares:
                    os.replace(origen, destino)
                    hechos.append((origen, destino))
            except OSError as e:
                for origen, destino in reversed(hechos):   # revertir lo ya movido
                    try:
                        os.replace(destino, origen)
                    except OSError:
                        pass
                raise RegistroError(
                    f"No se pudo mover ({e.strerror or e}). ¿Está abierta la imagen en otro programa?") from e

            if carpeta == self.papelera:
                c.carpeta_previa = c.carpeta
            else:
                c.carpeta_previa = ""
            c.carpeta = carpeta
            self._guardar()
            return c, self.rutas(c)

    def enviar_a_papelera(self, captura_id: int) -> Tuple[Captura, Dict[str, str]]:
        with self._lock:
            c = self._capturas.get(captura_id)
            if c is not None and self.en_papelera(c):
                raise RegistroError(f"{c.nombre} ya está en la papelera.")
            return self.mover(captura_id, self.papelera)

    # ------------------------------------------------------------------
    # Persistencia y recuperación
    # ------------------------------------------------------------------
    def _guardar(self) -> None:
        datos = {"version": 1, "siguiente_id": self._siguiente,
                 "capturas": [asdict(c) for c in sorted(self._capturas.values(), key=lambda c: c.id)]}
        tmp = self._ruta_indice + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=2, default=str)
            os.replace(tmp, self._ruta_indice)   # escritura atómica: nunca queda un índice a medias
        except OSError as e:
            print(f"[registro] No se pudo guardar el índice: {e}")

    def _cargar(self) -> None:
        if not os.path.isfile(self._ruta_indice):
            self._reconstruir_desde_disco()
            return
        try:
            with open(self._ruta_indice, "r", encoding="utf-8") as f:
                datos = json.load(f)
            capturas = {}
            for d in datos.get("capturas", []):
                c = Captura(id=int(d["id"]), creada=str(d.get("creada", "")),
                            carpeta=str(d.get("carpeta", "")), carpeta_previa=str(d.get("carpeta_previa", "")),
                            archivos=dict(d.get("archivos", {})), metadata=dict(d.get("metadata", {})))
                capturas[c.id] = c
            self._capturas = capturas
            self._siguiente = max(int(datos.get("siguiente_id", 1)), max(capturas, default=0) + 1)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            respaldo = f"{self._ruta_indice}.corrupto-{datetime.now():%Y%m%d_%H%M%S}"
            try:
                os.replace(self._ruta_indice, respaldo)
            except OSError:
                pass
            self.avisos.append(f"El índice estaba dañado ({e.__class__.__name__}); se guardó una copia "
                               "y se reconstruyó a partir de los archivos.")
            self._reconstruir_desde_disco()

    def _reconstruir_desde_disco(self) -> None:
        """Rearma el índice leyendo los archivos captura_N*.png que existan bajo capturas/."""
        capturas: Dict[int, Captura] = {}
        for dirpath, _dirs, files in os.walk(self.root):
            rel = os.path.relpath(dirpath, self.root)
            carpeta = "" if rel == "." else rel.replace(os.sep, "/")
            for fn in files:
                m = _PATRON_ARCHIVO.match(fn)
                if not m:
                    continue
                n = int(m.group(1))
                c = capturas.get(n)
                if c is None:
                    try:
                        creada = datetime.fromtimestamp(os.path.getmtime(os.path.join(dirpath, fn)))
                        creada = creada.strftime("%Y-%m-%d %H:%M:%S")
                    except OSError:
                        creada = ""
                    c = capturas[n] = Captura(id=n, creada=creada, carpeta=carpeta)
                c.archivos["mejorada" if m.group(2) else "original"] = fn
                if not m.group(2):
                    c.carpeta = carpeta   # la ubicación del original manda
        self._capturas = capturas
        self._siguiente = max(capturas, default=0) + 1
        if capturas:
            self.avisos.append(f"Índice reconstruido desde disco: {len(capturas)} captura(s).")

    def reconciliar(self) -> List[str]:
        """
        Sincroniza el índice con el disco: si movieron archivos a mano, actualiza la carpeta;
        si ya no existen, quita la captura del índice. Devuelve avisos para mostrar.
        """
        avisos: List[str] = []
        with self._lock:
            en_disco: Dict[str, str] = {}   # nombre de archivo -> carpeta relativa
            for dirpath, _dirs, files in os.walk(self.root):
                rel = os.path.relpath(dirpath, self.root)
                carpeta = "" if rel == "." else rel.replace(os.sep, "/")
                for fn in files:
                    en_disco.setdefault(fn, carpeta)

            for c in list(self._capturas.values()):
                presentes = {t: fn for t, fn in c.archivos.items() if fn in en_disco}
                if not presentes:
                    avisos.append(f"{c.nombre}: sus archivos ya no existen; se quitó del índice.")
                    del self._capturas[c.id]
                    continue
                if len(presentes) < len(c.archivos):
                    avisos.append(f"{c.nombre}: falta alguna de sus versiones en disco.")
                c.archivos = presentes
                primero = next(iter(presentes.values()))
                real = en_disco[primero]
                if real != c.carpeta:
                    avisos.append(f"{c.nombre}: detectada en otra ubicación ({real or 'raíz'}); índice actualizado.")
                    c.carpeta = real
        return avisos


# ----------------------------------------------------------------------
# Un único registro por carpeta de capturas (lo comparten main, capture_handler y los comandos)
# ----------------------------------------------------------------------
_REGISTROS: Dict[str, CaptureRegistry] = {}
_REGISTROS_LOCK = threading.Lock()


def get_registry(raiz: str, papelera: str = "_papelera") -> CaptureRegistry:
    clave = os.path.normcase(os.path.abspath(raiz))
    with _REGISTROS_LOCK:
        if clave not in _REGISTROS:
            _REGISTROS[clave] = CaptureRegistry(raiz, papelera)
        return _REGISTROS[clave]

"""
gui.py
======
Interfaz de escritorio ÚNICA de SixthSense (Tkinter: viene con Python en Windows/macOS; en Linux
puede requerir `sudo apt install python3-tk`).

    +-------------------------------------------------------------------------+
    | Capturar | Captura automática | Voz | Celular: conectado | Calidad       |
    +--------------------------------------+----------------------------------+
    |  Cámara (con el contorno de la hoja) |  Hoja detectada (vista cenital)  |
    |                                      +----------------------------------+
    +--------------------------------------+  [Capturas][Texto OCR][Ajustes]  |
    |  Comandos y voz (registro)           |  [Diagnóstico]                   |
    |  [escribe aquí...] [Enviar]          |                                  |
    |  Pendiente: ...  [Proceder][Cancelar]|                                  |
    +--------------------------------------+----------------------------------+

Todo pasa por SixthSenseCore: esta clase solo dibuja y reenvía clics/texto. Los comandos escritos,
los dichos al celular y los botones usan el mismo camino (y el mismo modo seguro con "Proceder").
Solo el hilo de Tk toca los widgets; los demás hilos entregan datos por colas (core.mensajes/eventos).
"""
import os
import subprocess
import sys
import time
import tkinter as tk
import traceback
from tkinter import ttk
from typing import Optional

import cv2
import numpy as np

from ui_texts import AJUSTES, AJUSTES_INTRO, BORDES_AYUDA, COMANDOS_EJEMPLO, PRESETS

try:                                         # Pillow hace el dibujado más rápido; sin él se usa PPM nativo de Tk
    from PIL import Image, ImageTk
    _PIL = True
except Exception:  # noqa: BLE001
    _PIL = False

COLOR_FONDO_VIDEO = "#111111"
COLORES_LOG = {"preview": ("#0b3d91", "#eaf1ff"), "ok": ("#1b6e2e", None), "error": ("#b00020", None),
               "movil": ("#6a1b9a", None), "info": ("#333333", None)}


def a_photo(rgb: np.ndarray):
    """ndarray RGB -> imagen para un Canvas de Tk."""
    if _PIL:
        return ImageTk.PhotoImage(Image.fromarray(rgb))
    h, w = rgb.shape[:2]
    return tk.PhotoImage(data=b"P6 %d %d 255\n" % (w, h) + rgb.tobytes(), format="PPM")


def abrir_ruta(ruta: str) -> None:
    """Abre un archivo o carpeta con el programa predeterminado del sistema."""
    try:
        if sys.platform == "win32":
            os.startfile(ruta)                                   # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", ruta])
        else:
            subprocess.Popen(["xdg-open", ruta])
    except Exception as e:  # noqa: BLE001
        print(f"No se pudo abrir {ruta}: {e}")


class SixthSenseGUI:
    def __init__(self, core):
        self.core = core
        self.cfg = core.cfg
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(1)     # texto nítido en pantallas de alta densidad
            except Exception:  # noqa: BLE001
                pass

        self.root = tk.Tk()
        self.root.title(self.cfg.ui.title)
        self.root.geometry(self.cfg.ui.window_size)
        self.root.minsize(1100, 680)
        try:
            ttk.Style().theme_use("clam")
        except tk.TclError:
            pass

        self._fotos = {}               # referencias a las imágenes (si no, Tk las borra)
        self._items = {}               # id del dibujo de cada canvas
        self._ultimo_id = 0
        self._parcial_t = 0.0
        self._t_lento = 0.0
        self._firma = None
        self._sel_visto = None
        self._ignorar_sel = False
        self._ruta_sel = None
        self._hist, self._hist_i = [], 0
        self._ultimo_ocr = None
        self._texto_hoja = False
        self._texto_bordes = False
        self._vista = None

        self._construir()
        self.root.protocol("WM_DELETE_WINDOW", self._cerrar)
        self.root.bind("<KeyPress>", self._tecla)
        self.root.after(self.cfg.ui.refresh_ms, self._tick)

    def run(self) -> None:
        self.root.mainloop()

    # ==================================================================
    # Construcción
    # ==================================================================
    def _construir(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)
        self._barra_superior()

        cuerpo = ttk.Frame(self.root, padding=(8, 0, 8, 0))
        cuerpo.grid(row=1, column=0, sticky="nsew")
        cuerpo.columnconfigure(0, weight=3, uniform="col")
        cuerpo.columnconfigure(1, weight=2, uniform="col")
        cuerpo.rowconfigure(0, weight=1)

        izq = ttk.Frame(cuerpo)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        izq.columnconfigure(0, weight=1)
        izq.rowconfigure(0, weight=3)
        izq.rowconfigure(1, weight=2)
        marco = ttk.LabelFrame(izq, text=" Cámara ")
        marco.grid(row=0, column=0, sticky="nsew")
        self.cv_cam = tk.Canvas(marco, bg=COLOR_FONDO_VIDEO, highlightthickness=0, width=640, height=360)
        self.cv_cam.pack(fill="both", expand=True, padx=4, pady=4)
        self._panel_comandos(izq).grid(row=1, column=0, sticky="nsew", pady=(6, 0))

        der = ttk.Frame(cuerpo)
        der.grid(row=0, column=1, sticky="nsew")
        der.columnconfigure(0, weight=1)
        der.rowconfigure(0, weight=2)
        der.rowconfigure(1, weight=3)
        marco_h = ttk.LabelFrame(der, text=" Hoja detectada (vista cenital) ")
        marco_h.grid(row=0, column=0, sticky="nsew")
        self.cv_hoja = tk.Canvas(marco_h, bg=COLOR_FONDO_VIDEO, highlightthickness=0, width=360, height=260)
        self.cv_hoja.pack(fill="both", expand=True, padx=4, pady=4)

        self.nb = ttk.Notebook(der)
        self.nb.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        self._tab_capturas()
        self._tab_ocr()
        self._tab_ajustes()
        self._tab_diagnostico()

        barra = ttk.Frame(self.root, padding=(8, 4))
        barra.grid(row=2, column=0, sticky="ew")
        barra.columnconfigure(0, weight=1)
        self.var_estado = tk.StringVar(value="Iniciando...")
        self.var_seleccion = tk.StringVar(value="")
        ttk.Label(barra, textvariable=self.var_estado).grid(row=0, column=0, sticky="w")
        ttk.Label(barra, textvariable=self.var_seleccion).grid(row=0, column=1, sticky="e")

    def _barra_superior(self) -> None:
        barra = ttk.Frame(self.root, padding=(8, 8, 8, 6))
        barra.grid(row=0, column=0, sticky="ew")
        ttk.Button(barra, text="Capturar hoja  (C)", command=self.core.capturar).pack(side="left")
        self.var_auto = tk.BooleanVar(value=self.core.auto)
        ttk.Checkbutton(barra, text="Captura automática (A)", variable=self.var_auto,
                        command=lambda: self.core.set_auto(self.var_auto.get())).pack(side="left", padx=(12, 0))
        self.btn_voz = ttk.Button(barra, text="Voz: no disponible", command=self._alternar_voz)
        self.btn_voz.pack(side="left", padx=(12, 0))

        self.lbl_movil = ttk.Label(barra, text="")
        self.lbl_movil.pack(side="right")
        self.combo_calidad = None
        if self.core.bridge is not None:
            self.combo_calidad = ttk.Combobox(barra, values=["fluido", "equilibrado", "nitido"],
                                              state="readonly", width=12)
            self.combo_calidad.set("Calidad del video")
            self.combo_calidad.bind("<<ComboboxSelected>>",
                                    lambda _e: self.core.set_calidad_movil(self.combo_calidad.get()))
            self.combo_calidad.pack(side="right", padx=(0, 10))

    def _panel_comandos(self, padre) -> ttk.LabelFrame:
        marco = ttk.LabelFrame(padre, text=" Comandos y voz ")
        marco.columnconfigure(0, weight=1)
        marco.rowconfigure(0, weight=1)

        cont = ttk.Frame(marco)
        cont.grid(row=0, column=0, sticky="nsew", padx=4, pady=(4, 2))
        cont.columnconfigure(0, weight=1)
        cont.rowconfigure(0, weight=1)
        self.txt_log = tk.Text(cont, height=8, wrap="word", state="disabled", font=("Consolas", 10),
                               relief="flat", background="#fafafa")
        barra = ttk.Scrollbar(cont, orient="vertical", command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=barra.set)
        self.txt_log.grid(row=0, column=0, sticky="nsew")
        barra.grid(row=0, column=1, sticky="ns")
        for tag, (fg, bg) in COLORES_LOG.items():
            self.txt_log.tag_configure(tag, foreground=fg, **({"background": bg} if bg else {}))

        self.var_parcial = tk.StringVar(value="")
        ttk.Label(marco, textvariable=self.var_parcial, foreground="#6a1b9a").grid(row=1, column=0, sticky="w", padx=6)

        fila = ttk.Frame(marco)
        fila.grid(row=2, column=0, sticky="ew", padx=4, pady=2)
        fila.columnconfigure(0, weight=1)
        self.var_cmd = tk.StringVar()
        self.entry = ttk.Entry(fila, textvariable=self.var_cmd)
        self.entry.grid(row=0, column=0, sticky="ew")
        self.entry.bind("<Return>", lambda _e: self._enviar())
        self.entry.bind("<Up>", lambda _e: self._historial(-1))
        self.entry.bind("<Down>", lambda _e: self._historial(1))
        ttk.Button(fila, text="Enviar", command=self._enviar).grid(row=0, column=1, padx=(6, 0))

        ttk.Label(marco, text=COMANDOS_EJEMPLO, foreground="#666666", wraplength=640).grid(
            row=3, column=0, sticky="w", padx=6)

        self.fr_pend = tk.Frame(marco, bg="#f2f2f2")
        self.fr_pend.grid(row=4, column=0, sticky="ew", padx=4, pady=(4, 6))
        self.fr_pend.columnconfigure(0, weight=1)
        self.lbl_pend = tk.Label(self.fr_pend, text="Sin acciones pendientes de confirmar", bg="#f2f2f2",
                                 fg="#666666", anchor="w", justify="left", wraplength=520)
        self.lbl_pend.grid(row=0, column=0, sticky="ew", padx=6, pady=4)
        self.btn_proceder = ttk.Button(self.fr_pend, text="Proceder", state="disabled",
                                       command=lambda: self.core.enviar_comando("Proceder"))
        self.btn_cancelar = ttk.Button(self.fr_pend, text="Cancelar", state="disabled",
                                       command=lambda: self.core.enviar_comando("Cancelar"))
        self.btn_proceder.grid(row=0, column=1, padx=3)
        self.btn_cancelar.grid(row=0, column=2, padx=(3, 6))
        return marco

    def _tab_capturas(self) -> None:
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text=" Capturas ")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(tab, columns=("creada", "versiones"), show="tree headings", height=8,
                                 selectmode="browse")
        self.tree.heading("#0", text="Carpeta / captura")
        self.tree.heading("creada", text="Creada")
        self.tree.heading("versiones", text="Versiones")
        self.tree.column("#0", width=180)
        self.tree.column("creada", width=130)
        self.tree.column("versiones", width=110)
        self.tree.grid(row=0, column=0, sticky="nsew")
        barra = ttk.Scrollbar(tab, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=barra.set)
        barra.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self._al_seleccionar_arbol)
        self.tree.bind("<Double-1>", self._doble_click_arbol)

        ttk.Label(tab, text="Doble clic en una carpeta = entrar a ella. Mover o eliminar se hace con "
                            "comandos (piden Proceder).", foreground="#666666", wraplength=420).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        inf = ttk.Frame(tab)
        inf.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.cv_mini = tk.Canvas(inf, bg=COLOR_FONDO_VIDEO, width=200, height=130, highlightthickness=0)
        self.cv_mini.grid(row=0, column=0, rowspan=3)
        self.var_cap_info = tk.StringVar(value="Selecciona una captura")
        ttk.Label(inf, textvariable=self.var_cap_info, wraplength=220).grid(row=0, column=1, sticky="w", padx=8)
        botones = ttk.Frame(inf)
        botones.grid(row=1, column=1, sticky="w", padx=8)
        self.botones_ocr = []
        for fmt in ("txt", "pdf", "docx"):
            b = ttk.Button(botones, text=fmt.upper(), width=6, state="disabled",
                           command=lambda f=fmt: self._transcribir(f))
            b.pack(side="left", padx=(0, 4))
            self.botones_ocr.append(b)
        ttk.Label(inf, text="Transcribir captura a:", foreground="#666666").grid(row=2, column=1, sticky="w", padx=8)
        self.btn_abrir_img = ttk.Button(inf, text="Abrir imagen", state="disabled",
                                        command=lambda: self._ruta_sel and abrir_ruta(self._ruta_sel))
        self.btn_abrir_img.grid(row=3, column=0, sticky="w", pady=(4, 0))

    def _tab_ocr(self) -> None:
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text=" Texto (OCR) ")
        self.tab_ocr = tab
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)
        self.var_ocr_info = tk.StringVar(value='Aquí aparece el texto leído de una captura. Di o escribe, por ejemplo: '
                                               '"transcribir captura 1 en pdf".')
        ttk.Label(tab, textvariable=self.var_ocr_info, wraplength=430, justify="left").grid(row=0, column=0, sticky="w")
        self.pb_ocr = ttk.Progressbar(tab, mode="indeterminate")
        self.pb_ocr.grid(row=1, column=0, sticky="ew", pady=4)
        cont = ttk.Frame(tab)
        cont.grid(row=2, column=0, sticky="nsew")
        cont.columnconfigure(0, weight=1)
        cont.rowconfigure(0, weight=1)
        self.txt_ocr = tk.Text(cont, wrap="word", height=10, font=("Segoe UI", 10), relief="flat", background="#fafafa")
        barra = ttk.Scrollbar(cont, orient="vertical", command=self.txt_ocr.yview)
        self.txt_ocr.configure(yscrollcommand=barra.set)
        self.txt_ocr.grid(row=0, column=0, sticky="nsew")
        barra.grid(row=0, column=1, sticky="ns")
        fila = ttk.Frame(tab)
        fila.grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Button(fila, text="Copiar texto", command=self._copiar_ocr).pack(side="left")
        self.btn_ocr_archivo = ttk.Button(fila, text="Abrir archivo", state="disabled",
                                          command=lambda: self._ultimo_ocr and abrir_ruta(self._ultimo_ocr.archivo))
        self.btn_ocr_archivo.pack(side="left", padx=6)
        self.btn_ocr_carpeta = ttk.Button(fila, text="Abrir carpeta", state="disabled", command=self._abrir_carpeta_ocr)
        self.btn_ocr_carpeta.pack(side="left")

    def _tab_ajustes(self) -> None:
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text=" Ajustes ")
        ttk.Label(tab, text=AJUSTES_INTRO, wraplength=430, justify="left").pack(anchor="w")

        ttk.Label(tab, text="Perfiles rápidos:", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(8, 2))
        fila = ttk.Frame(tab)
        fila.pack(anchor="w")
        for nombre in PRESETS:
            ttk.Button(fila, text=nombre, command=lambda n=nombre: self._aplicar_preset(n)).pack(side="left", padx=(0, 4))

        self.var_tecnicos = tk.BooleanVar(value=self.cfg.ui.show_technical_settings)
        ttk.Checkbutton(tab, text="Mostrar ajustes técnicos", variable=self.var_tecnicos,
                        command=self._alternar_tecnicos).pack(anchor="w", pady=(10, 2))

        self.fr_tec = ttk.Frame(tab)
        self._vars_ajuste, self._lbl_valor = {}, {}
        for aj in AJUSTES:
            clave = aj["clave"]
            caja = ttk.Frame(self.fr_tec)
            caja.pack(fill="x", pady=(4, 0))
            cab = ttk.Frame(caja)
            cab.pack(fill="x")
            ttk.Label(cab, text=aj["titulo"], font=("Segoe UI", 9, "bold")).pack(side="left")
            self._lbl_valor[clave] = ttk.Label(cab, text="")
            self._lbl_valor[clave].pack(side="right")
            var = tk.DoubleVar(value=self._leer_ajuste(clave))
            self._vars_ajuste[clave] = var
            ttk.Scale(caja, from_=aj["min"], to=aj["max"], variable=var, orient="horizontal",
                      command=lambda v, k=clave: self._aplicar_ajuste(k, v)).pack(fill="x")
            ttk.Label(caja, text=aj["texto"], foreground="#666666", wraplength=430, justify="left").pack(anchor="w")
            self._lbl_valor[clave].config(text=str(int(round(var.get()))))
        self._alternar_tecnicos()

    def _tab_diagnostico(self) -> None:
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text=" Diagnóstico ")
        ttk.Label(tab, text=BORDES_AYUDA, wraplength=430, justify="left").pack(anchor="w")
        self.var_bordes = tk.BooleanVar(value=self.cfg.ui.show_debug_edges)
        ttk.Checkbutton(tab, text="Mostrar vista de bordes (diagnóstico)", variable=self.var_bordes,
                        command=self._alternar_bordes).pack(anchor="w", pady=(8, 4))
        self.cv_bordes = tk.Canvas(tab, bg=COLOR_FONDO_VIDEO, width=400, height=225, highlightthickness=0)
        self.cv_bordes.pack(anchor="w")
        self.var_stats = tk.StringVar(value="")
        ttk.Label(tab, textvariable=self.var_stats, font=("Consolas", 9), justify="left").pack(anchor="w", pady=(8, 0))
        self._alternar_bordes()

    # ==================================================================
    # Ajustes técnicos
    # ==================================================================
    def _leer_ajuste(self, clave: str) -> float:
        d = self.cfg.detector
        return d.min_area_ratio * 100 if clave == "min_area_pct" else float(getattr(d, clave))

    def _aplicar_ajuste(self, clave: str, valor) -> None:
        d = self.cfg.detector
        v = int(round(float(valor)))
        if clave == "min_area_pct":
            d.min_area_ratio = max(1, v) / 100.0
        elif clave == "canny_low":
            d.canny_low = v
            d.canny_high = max(d.canny_high, v + 1)
        elif clave == "canny_high":
            d.canny_high = max(v, d.canny_low + 1)
        elif clave == "blur_kernel":
            d.blur_kernel = max(1, v)
        elif clave == "dilate_iterations":
            d.dilate_iterations = v
        self._lbl_valor[clave].config(text=str(v))

    def _aplicar_preset(self, nombre: str) -> None:
        for clave, valor in PRESETS[nombre].items():
            self._vars_ajuste[clave].set(valor)
            self._aplicar_ajuste(clave, valor)
        self._sincronizar_sliders()
        self.core._log(f'Perfil de detección: "{nombre}"')

    def _sincronizar_sliders(self) -> None:
        for clave, var in self._vars_ajuste.items():
            valor = self._leer_ajuste(clave)
            var.set(valor)
            self._lbl_valor[clave].config(text=str(int(round(valor))))

    def _alternar_tecnicos(self) -> None:
        if self.var_tecnicos.get():
            self.fr_tec.pack(fill="x", pady=(2, 0))
        else:
            self.fr_tec.pack_forget()

    def _alternar_bordes(self) -> None:
        activo = self.var_bordes.get()
        if self.core.pipeline is not None:
            self.core.pipeline.mostrar_bordes = activo
        if not activo:
            self._texto_en_canvas(self.cv_bordes, "Vista de bordes desactivada", "bordes")
            self._texto_bordes = True
        else:
            self._texto_bordes = False

    # ==================================================================
    # Comandos
    # ==================================================================
    def _enviar(self) -> None:
        texto = self.var_cmd.get().strip()
        if not texto:
            return
        self._hist.append(texto)
        self._hist_i = len(self._hist)
        self.var_cmd.set("")
        self._log("info", f"> {texto}")
        self.core.enviar_comando(texto)

    def _historial(self, paso: int) -> None:
        if not self._hist:
            return
        self._hist_i = max(0, min(len(self._hist), self._hist_i + paso))
        self.var_cmd.set(self._hist[self._hist_i] if self._hist_i < len(self._hist) else "")
        self.entry.icursor("end")

    def _transcribir(self, formato: str) -> None:
        cid = self._sel_visto
        if cid is not None:
            self._log("info", f"> transcribir captura {cid} en {formato}")
            self.core.enviar_comando(f"transcribir captura {cid} en {formato}")

    def _alternar_voz(self) -> None:
        r = self.core.alternar_voz()
        if r is None:
            self._log("info", "La voz no está disponible: conecta el celular (--movil) o inicia con --voz.")

    def _log(self, tag: str, texto: str) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", texto + "\n", tag)
        lineas = int(self.txt_log.index("end-1c").split(".")[0])
        if lineas > self.cfg.ui.log_max_lines:
            self.txt_log.delete("1.0", f"{lineas - self.cfg.ui.log_max_lines}.0")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    # ==================================================================
    # Capturas (árbol y miniatura)
    # ==================================================================
    def _refrescar_arbol(self) -> None:
        reg = self.core.registro
        if reg is None:
            return
        capturas = reg.todas()
        carpetas = reg.carpetas()
        firma = (tuple((c.id, c.carpeta) for c in capturas), tuple(carpetas))
        if firma == self._firma:
            return
        self._firma = firma
        self._ignorar_sel = True
        try:
            self.tree.delete(*self.tree.get_children())
            raiz = self.tree.insert("", "end", iid="carpeta:", text="Raíz (capturas)", open=True)
            nodos = {"": raiz}
            for nombre in carpetas:
                nodos[nombre] = self.tree.insert(raiz, "end", iid=f"carpeta:{nombre}", text=nombre, open=True)
            if any(c.carpeta == reg.papelera for c in capturas):
                nodos[reg.papelera] = self.tree.insert(raiz, "end", iid=f"carpeta:{reg.papelera}",
                                                       text="Papelera", open=False)
            for c in capturas:
                padre = nodos.get(c.carpeta)
                if padre is not None:
                    self.tree.insert(padre, "end", iid=f"cap:{c.id}", text=c.nombre,
                                     values=(c.creada, "+".join(c.archivos)))
            self._sel_visto = None            # fuerza a re-sincronizar la selección
        finally:
            self._ignorar_sel = False

    def _sincronizar_seleccion(self, sel: Optional[int]) -> None:
        """Refleja en el árbol/miniatura la captura seleccionada por comandos o recién capturada."""
        if sel == self._sel_visto:
            return
        self._sel_visto = sel
        self._ignorar_sel = True
        try:
            if sel is not None and self.tree.exists(f"cap:{sel}"):
                self.tree.selection_set(f"cap:{sel}")
                self.tree.see(f"cap:{sel}")
        finally:
            self._ignorar_sel = False
        self._mostrar_miniatura(sel)

    def _al_seleccionar_arbol(self, _evento) -> None:
        if self._ignorar_sel:
            return
        sel = self.tree.selection()
        if sel and sel[0].startswith("cap:"):
            cid = int(sel[0][4:])
            self.core.seleccionar(cid)
            self._sel_visto = cid
            self._mostrar_miniatura(cid)

    def _doble_click_arbol(self, _evento) -> None:
        iid = self.tree.focus()
        if not iid.startswith("carpeta:"):
            return
        nombre = iid[len("carpeta:"):]
        if nombre == "":
            self.core.enviar_comando("salir")
        elif nombre == self.core.registro.papelera:
            self.core.enviar_comando("entrar a la papelera")
        else:
            self.core.enviar_comando(f"entrar a {nombre}")

    def _mostrar_miniatura(self, cid: Optional[int]) -> None:
        reg = self.core.registro
        c = reg.get(cid) if (reg is not None and cid is not None) else None
        habilitar = "normal" if c is not None else "disabled"
        for b in self.botones_ocr:
            b.configure(state=habilitar if self.core.ocr is not None else "disabled")
        self.btn_abrir_img.configure(state=habilitar)
        if c is None:
            self.var_cap_info.set("Selecciona una captura")
            self._ruta_sel = None
            self._texto_en_canvas(self.cv_mini, "", "mini")
            return
        ruta = reg.rutas(c).get("original")
        self._ruta_sel = ruta
        donde = "raíz" if c.carpeta == "" else ("papelera" if c.carpeta == reg.papelera else c.carpeta)
        self.var_cap_info.set(f"{c.nombre}\n{donde}\n{c.creada}")
        try:
            img = cv2.imdecode(np.fromfile(ruta, dtype=np.uint8), cv2.IMREAD_COLOR)
        except OSError:
            img = None
        if img is None:
            self._texto_en_canvas(self.cv_mini, "(imagen no disponible)", "mini")
            return
        h, w = img.shape[:2]
        esc = min(200.0 / w, 130.0 / h)
        mini = cv2.resize(img, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
        self._dibujar(self.cv_mini, "mini", cv2.cvtColor(mini, cv2.COLOR_BGR2RGB))

    # ==================================================================
    # OCR
    # ==================================================================
    def _mostrar_ocr(self, res) -> None:
        self._ultimo_ocr = res
        self.txt_ocr.delete("1.0", "end")
        self.txt_ocr.insert("1.0", res.texto if res.texto.strip() else "(no se detectó texto)")
        conf = f" · confianza {res.confianza * 100:.0f}%" if res.confianza is not None else ""
        if res.archivo:
            self.var_ocr_info.set(f"{res.captura} → {res.formato.upper()} · {res.lineas} líneas · motor {res.motor}"
                                  f"{conf}\nGuardado en: {res.archivo}")
        else:
            self.var_ocr_info.set(f"{res.captura}: no se detectó texto (motor {res.motor}).")
        estado = "normal" if res.archivo else "disabled"
        self.btn_ocr_archivo.configure(state=estado)
        self.btn_ocr_carpeta.configure(state=estado)
        self.nb.select(self.tab_ocr)

    def _copiar_ocr(self) -> None:
        texto = self.txt_ocr.get("1.0", "end").strip()
        if texto:
            self.root.clipboard_clear()
            self.root.clipboard_append(texto)
            self._log("info", "Texto copiado al portapapeles.")

    def _abrir_carpeta_ocr(self) -> None:
        if self._ultimo_ocr and self._ultimo_ocr.archivo:
            abrir_ruta(os.path.dirname(self._ultimo_ocr.archivo))

    # ==================================================================
    # Bucle de refresco
    # ==================================================================
    def _tick(self) -> None:
        try:
            est = self.core.estado()
            self._drenar_mensajes()
            self._drenar_eventos()
            self._actualizar_video()
            self._actualizar_pendiente(est)
            if time.monotonic() - self._t_lento > 0.5:
                self._t_lento = time.monotonic()
                self._actualizar_lento(est)
        except Exception:  # noqa: BLE001 - un error de dibujo no debe congelar la interfaz
            traceback.print_exc()
        finally:
            try:
                self.root.after(self.cfg.ui.refresh_ms, self._tick)
            except tk.TclError:
                pass                                          # la ventana ya se cerró

    def _drenar_mensajes(self) -> None:
        for _ in range(60):
            try:
                tag, texto = self.core.mensajes.get_nowait()
            except Exception:  # noqa: BLE001 (queue.Empty)
                return
            self._log(tag, texto)

    def _drenar_eventos(self) -> None:
        for _ in range(30):
            try:
                tipo, datos = self.core.eventos.get_nowait()
            except Exception:  # noqa: BLE001
                return
            if tipo == "parcial":
                self.var_parcial.set("Escuchando: " + str(datos))
                self._parcial_t = time.monotonic()
            elif tipo == "ocr":
                self._mostrar_ocr(datos)
            elif tipo == "captura":
                self._firma = None                            # fuerza a refrescar el árbol
        if self.var_parcial.get() and time.monotonic() - self._parcial_t > 4.0:
            self.var_parcial.set("")

    def _actualizar_video(self) -> None:
        pipe = self.core.pipeline
        if pipe is None:
            return
        w, h = self.cv_cam.winfo_width(), self.cv_cam.winfo_height()
        if w > 20 and h > 20:
            pipe.display_size = (w - 2, h - 2)
        hw, hh = self.cv_hoja.winfo_width(), self.cv_hoja.winfo_height()
        if hw > 20 and hh > 20:
            pipe.hoja_size = (hw - 2, hh - 2)

        v = pipe.ultima()
        if v is None or v.id == self._ultimo_id:
            return
        self._ultimo_id = v.id
        self._dibujar(self.cv_cam, "cam", v.camara)
        if v.hoja is not None:
            self._dibujar(self.cv_hoja, "hoja", v.hoja)
            self._texto_hoja = False
        elif not self._texto_hoja:
            self._texto_en_canvas(self.cv_hoja, "Aún no se detecta la hoja", "hoja")
            self._texto_hoja = True
        if self.var_bordes.get() and v.bordes is not None:
            vista = cv2.cvtColor(v.bordes, cv2.COLOR_GRAY2RGB)
            esc = min(400.0 / vista.shape[1], 225.0 / vista.shape[0], 1.0)
            if esc < 1.0:
                vista = cv2.resize(vista, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
            self._dibujar(self.cv_bordes, "bordes", vista)
            self._texto_bordes = False
        self._vista = v

    def _actualizar_pendiente(self, est: dict) -> None:
        plan = est["pendiente"]
        if plan is None:
            if self.btn_proceder.instate(["!disabled"]):
                self.btn_proceder.configure(state="disabled")
                self.btn_cancelar.configure(state="disabled")
            self.fr_pend.configure(bg="#f2f2f2")
            self.lbl_pend.configure(text="Sin acciones pendientes de confirmar", bg="#f2f2f2", fg="#666666")
            return
        resto = est["restante"] or 0.0
        self.fr_pend.configure(bg="#fff3c4")
        self.lbl_pend.configure(text=f"Pendiente: {plan.titulo}\nRevisa la vista previa y confirma "
                                     f"(expira en {resto:.0f} s)", bg="#fff3c4", fg="#5a4500")
        self.btn_proceder.configure(state="normal")
        self.btn_cancelar.configure(state="normal")

    def _actualizar_lento(self, est: dict) -> None:
        # --- barra superior ---
        if est["movil"] is None:
            self.lbl_movil.configure(text="")
        elif est["movil"]:
            self.lbl_movil.configure(text="● Celular conectado", foreground="#1b6e2e")
        else:
            self.lbl_movil.configure(text="● Celular sin conexión (reintentando)", foreground="#b00020")
        voz = est["voz"]
        if voz is None:
            self.btn_voz.configure(text="Voz: no disponible")
        else:
            self.btn_voz.configure(text=f"Voz ({est['voz_origen']}): " + ("escuchando - pausar (V)" if voz
                                                                         else "en pausa - activar (V)"))
        if self.var_auto.get() != est["auto"]:
            self.var_auto.set(est["auto"])

        # --- barra de estado ---
        v = self._vista
        if v is not None:
            self.var_estado.set(f"{v.estado}   |   {v.fps:.0f} FPS   |   {est['fuente']}")
            self.var_stats.set(
                f"FPS: {v.fps:.1f}\nResolución: {v.resolucion[0]}x{v.resolucion[1]}\n"
                f"Hoja: {'sí' if v.encontrada else ('retenida' if v.retenida else 'no')} ({v.area_pct:.0f}% de la imagen)\n"
                f"Estable: {v.estable}/{self.cfg.flow.stable_frames_required} cuadros\nFuente: {est['fuente']}")
        carpeta = est["carpeta"]
        donde = "raíz" if carpeta == "" else ("PAPELERA" if carpeta == "_papelera" else carpeta)
        sel = est["seleccion"]
        self.var_seleccion.set(f"Seleccionada: {'captura_%d' % sel if sel else '-'}   |   Carpeta activa: {donde}")

        # --- OCR en curso ---
        if est["ocr_ocupado"]:
            self.pb_ocr.start(12)
        else:
            self.pb_ocr.stop()

        # --- capturas ---
        self._refrescar_arbol()
        self._sincronizar_seleccion(sel)

    # ==================================================================
    # Utilidades de dibujo
    # ==================================================================
    def _dibujar(self, canvas, clave: str, rgb: np.ndarray) -> None:
        foto = a_photo(rgb)
        self._fotos[clave] = foto                             # sin esta referencia Tk borraría la imagen
        x, y = max(1, canvas.winfo_width()) // 2, max(1, canvas.winfo_height()) // 2
        item = self._items.get(clave)
        if item is None:
            self._items[clave] = canvas.create_image(x, y, image=foto, anchor="center")
        else:
            canvas.itemconfigure(item, image=foto)
            canvas.coords(item, x, y)
        canvas.delete("texto")

    def _texto_en_canvas(self, canvas, texto: str, clave: str = "") -> None:
        """Vacía un canvas y (opcionalmente) escribe un texto centrado. `clave` = su imagen, para olvidarla."""
        canvas.delete("all")
        self._items.pop(clave, None)
        if texto:
            canvas.create_text(max(1, canvas.winfo_width()) // 2, max(1, canvas.winfo_height()) // 2,
                               text=texto, fill="#aaaaaa", font=("Segoe UI", 11), tags="texto")

    def _tecla(self, evento) -> None:
        foco = self.root.focus_get()
        if isinstance(foco, (ttk.Entry, tk.Entry, tk.Text, ttk.Combobox)):
            return                                            # escribiendo: no interpretar atajos
        tecla = (evento.char or "").lower()
        if tecla == "c":
            self.core.capturar()
        elif tecla == "a":
            self.var_auto.set(not self.var_auto.get())
            self.core.set_auto(self.var_auto.get())
        elif tecla == "v":
            self._alternar_voz()

    def _cerrar(self) -> None:
        try:
            self.core.detener()
        finally:
            self.root.destroy()

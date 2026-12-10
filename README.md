# SixthSense – escritorio (`sixthsense_desk`)

Una sola interfaz: cámara (webcam o celular) → hoja detectada y rectificada → comandos por texto o voz →
capturas ordenadas en carpetas → transcripción OCR a TXT / PDF / DOCX.

## Arranque

```bash
pip install -r requirements.txt

python app.py                                           # webcam del laptop
python app.py --movil 192.168.1.50:8080 --pin 123456    # celular: video + voz + avisos en su pantalla
python app.py --movil 127.0.0.1:8080 --pin 123456       # celular por USB (adb forward tcp:8080 tcp:8080)
python app.py --movil IP:8080 --preset fluido           # fluido | equilibrado | nitido  (PIN: se pregunta)
python app.py --voz                                     # micrófono del laptop (opcional)
python app.py --ocr easyocr                             # auto | rapidocr | easyocr | tesseract
```

`main.py` (ventanas sueltas de OpenCV) sigue funcionando como antes, pero la interfaz nueva es `app.py`.
`mobile_link.py` se usa tal cual lo tienes en `movil_flutter/tools/` (se busca solo; ver `mobile_bridge.py`).

## Cómo está armado

```
celular (voz transcrita) ─┐
interfaz (texto/botones) ─┼─> command_parser ──> CommandManager ──> registro de capturas / OCR
micrófono del laptop ─────┘   (números hablados      (modo seguro: vista previa + "Proceder")
                               -> dígitos)                  │
                                                            └─> mensajes: interfaz + terminal + pantalla del celular
cámara ─> VisionPipeline (hilo) ─> vistas ─> interfaz         (el video nunca espera a la interfaz)
```

| Archivo | Para qué |
|---|---|
| `app.py` | Arranque único (argumentos, PIN, errores claros). |
| `core.py` | Une todo sin ventanas (se prueba sin pantalla). |
| `gui.py`, `ui_texts.py` | La interfaz (Tkinter) y sus textos de ayuda. |
| `vision_pipeline.py` | Hilo de visión: detección, vistas, captura manual/automática. |
| `mobile_bridge.py` | Celular → comandos; avisos → celular; sin bloquear si la red se atasca. |
| `numeros_es.py` | "captura treinta y dos" → `captura 32`. |
| `command_parser.py`, `command_manager.py` | Comandos, navegación, modo seguro, OCR. |
| `ocr_service.py`, `ocr_export.py` | Motores OCR, orden de lectura y exportación. |
| `capture_registry.py`, `capture_handler.py` | Índice `captura_N`, carpetas y papelera. |
| `camera_capture.py`, `document_detector.py` | Cámara y detección (sin cambios). |

## Comandos (escritos o dichos)

Los que **modifican archivos** (`crear carpeta`, `mover`, `eliminar`) muestran una vista previa y esperan
**`Proceder`** (o `Cancelar`; en la interfaz hay botones). Expiran a los 20 s. El resto se ejecuta al instante.

| Comando | Qué hace |
|---|---|
| `crear carpeta calculos` | Crea la carpeta (pide Proceder). |
| `mover captura uno a calculos` · `mover a calculos` | Mueve (sin número: la seleccionada). Pide Proceder. |
| `captura uno eliminar` | Va a la papelera, no se borra. Pide Proceder. |
| `captura uno` · `1` · `captura_1` | Selecciona y muestra dónde está. |
| `entrar a calculos` · `salir` · `ver` · `ver papelera` · `donde estoy` | Navegar y filtrar (solo lectura). |
| `transcribir captura 1 en txt` · `transcribir captura uno a pdf` · `transcribir captura 2 en docs` | OCR → archivo nuevo en `capturas/_transcripciones/` + vista previa del texto. Sin número: la seleccionada. Sin formato: TXT. |
| `listar` · `ayuda` | Panorama general / lista de comandos. |

Números dichos: 1–999 ("uno", "veintiuno", "treinta y dos", "ciento cinco"); "captura una" también vale 1.
La transcripción **no pide Proceder** porque solo crea un archivo nuevo (nunca sobrescribe: agrega `_2`, `_3`…).

## OCR: qué instalar

Instala **uno** de estos (si falta, el comando te dice qué instalar):

| Motor | Instalación | Notas |
|---|---|---|
| RapidOCR | `pip install rapidocr-onnxruntime` | Ligero, modelos incluidos, sin descargas. Su modelo base es chino/inglés: las tildes suelen salir bien, **la ñ puede fallar**. |
| EasyOCR | `pip install easyocr` | Entrenado con español, más fiel con tildes y ñ. Pesado (PyTorch) y descarga modelos la primera vez. |
| Tesseract | `pip install pytesseract` + programa Tesseract con idioma `spa` | Muy bueno con texto impreso; requiere instalación aparte. |

`engine = "auto"` usa EasyOCR si está instalado, si no RapidOCR, si no Tesseract. Para exportar: `python-docx` (DOCX) y
`reportlab` (PDF); TXT no necesita nada. **Límites:** funciona con texto impreso o muy claro; la letra manuscrita se
reconoce mal en todos los motores locales. En `config.py` (`OcrConfig`) puedes leer la versión `"mejorada"` en vez de la original.

## Ajustes y Diagnóstico (en palabras simples)

- **Ajustes:** la detección ya viene calibrada. Hay perfiles rápidos (*Normal, Poco contraste, Mesa con textura, Hoja lejos*)
  y los controles finos están **ocultos** hasta marcar "Mostrar ajustes técnicos". Cada uno explica qué hace:
  *sensibilidad a bordes débiles* (Canny bajo), *exigencia para bordes seguros* (Canny alto), *tamaño mínimo de la hoja*
  (Área min %), *suavizado* (Blur) y *engrosar bordes* (Dilatación).
- **Diagnóstico → vista de bordes:** es lo que "ve" el programa antes de buscar la hoja: una imagen en blanco y negro con
  los contornos que encontró. Sirve solo para saber por qué no detecta tu hoja (su contorno debería verse como un
  rectángulo cerrado). **Está desactivada por defecto** y, apagada, no gasta recursos.

## Celular

El celular manda **texto ya transcrito** (`command` / `partial`); no hay audio crudo en el protocolo. Lo que dices al celular
entra por el mismo camino que lo escrito (incluida la confirmación `Proceder`). La vista previa y los resultados se
reenvían a su pantalla (`notice` con tipo `preview` / `result`; se puede apagar con `mobile.send_notices = False`).
La interfaz muestra el estado de conexión y deja cambiar la calidad (`fluido / equilibrado / nitido`) y pausar la voz.
No hace falta el `--source`: con `--movil` el video sale de la URL del celular. Seguridad: el PIN no queda en la línea de
comandos si lo escribes cuando se pide; no uses redes públicas sin protección.

## Pruebas(ignorar)

```bash
python -m unittest discover -s tests -v
```

Cubren parser, números hablados, navegación, modo seguro, OCR (con motor simulado y, si hay Tesseract, uno real), núcleo con
cámara y celular simulados, y una prueba de humo de la interfaz con un Tk simulado. **La interfaz real (Tk) hay que probarla
abriendo `python app.py`.**

## Comando de Ejecución

```bash
python app.py --movil 127.0.0.1:8080 --pin <PIN_ACTUAL> --preset equilibrado
```
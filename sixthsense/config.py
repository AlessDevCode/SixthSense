"""
config.py
=========
Todos los parámetros ajustables del proyecto en UN solo lugar.

Cómo se usa:
- Editen los valores por defecto aquí para cambiar el comportamiento base.
- En ejecución, los parámetros más sensibles a la iluminación (Canny, área
  mínima, blur, dilatación) se pueden mover EN VIVO con las barras de la
  ventana "Ajustes" (ver ui.py), sin reiniciar el programa.
- La fuente de video se puede elegir sin editar nada:
      python main.py --source 0
      python main.py --source http://192.168.1.50:8080/video
"""
from dataclasses import dataclass, field
from typing import Optional, Union


@dataclass
class CameraConfig:
    # Fuente de video:
    #   int  -> webcam local (0 = integrada; prueba 1, 2... para USB o cámaras virtuales)
    #   str  -> URL de stream de red, p. ej. el celular:
    #           "http://127.0.0.1:8080/video"      (USB + `adb forward tcp:8080 tcp:8080`)
    #           "http://192.168.1.50:8080/video"   (misma red Wi-Fi / hotspot del celular)
    #   Un texto numérico ("0") se interpreta como índice.
    index: Union[int, str] = 0

    # --- Solo aplican a webcams (índice int). Con URL se IGNORAN: en el celular la
    #     resolución, calidad y FPS se eligen en la app de transmisión. ---
    width: int = 1280           # Resolución pedida a la cámara (la real puede variar)
    height: int = 720
    fps: int = 30
    use_mjpg: bool = True       # MJPG suele dar más FPS por USB/webcam que el formato YUY2 por defecto

    # --- Aplican a cualquier fuente ---
    rotation: int = 0           # 0 | 90 | 180 | 270 (horario). Útil si el celular transmite girado
    stale_timeout_s: float = 2.0    # Si no llegan frames nuevos en este tiempo, se considera "sin señal"

    # --- Solo streams (URL) ---
    stream_timeout_ms: int = 5000   # Tiempo máx. para abrir/leer el stream antes de dar error o reconectar


@dataclass
class DetectorConfig:
    # --- Rendimiento ---
    process_width: int = 640    # La detección se hace en una copia reducida a este ancho (más rápido)

    # --- Pipeline de bordes ---
    blur_kernel: int = 5        # Desenfoque gaussiano (impar). Sube si hay mucho ruido/textura de mesa
    canny_low: int = 50         # Umbral bajo de Canny. Baja si el borde de la hoja no aparece
    canny_high: int = 150       # Umbral alto de Canny. Sube si aparecen demasiados bordes falsos
    dilate_iterations: int = 2  # Engrosa bordes para cerrar huecos en el contorno de la hoja

    # --- Filtros de contorno ---
    min_area_ratio: float = 0.08    # Área mínima de la hoja respecto al frame (8 %). Sube para ignorar objetos chicos
    max_area_ratio: float = 0.95    # Área máxima (evita detectar el borde completo del frame)
    approx_epsilon: float = 0.02    # Tolerancia al aproximar el contorno a un polígono (fracción del perímetro)
    max_aspect_ratio: float = 2.2   # Descarta cuadriláteros demasiado alargados (una hoja ronda 1.41)
    use_threshold_fallback: bool = True  # Si Canny falla, intenta segmentar por brillo (hoja blanca sobre mesa oscura)

    # --- Rectificación (vista cenital) ---
    paper_aspect: float = 1.4142    # A4 = 1.4142 | Carta/Letter = 1.294
    force_orientation: Optional[str] = None  # None = automática | "portrait" | "landscape"
    preview_long_side: int = 700    # Tamaño de la vista previa rectificada (liviana, en vivo)
    capture_long_side: int = 1600   # Tamaño de la captura guardada (alta calidad, se calcula solo al capturar)

    # --- Estabilización temporal ---
    smoothing_alpha: float = 0.4    # 0-1. Más alto = sigue más rápido pero tiembla más
    jump_ratio: float = 0.12        # Si las esquinas saltan más de este % de la diagonal, se reinicia el suavizado
    lost_tolerance_frames: int = 6  # Frames que se "retiene" la última detección si se pierde un instante
    stable_motion_px: float = 3.0   # Movimiento máx. (px) entre frames para considerar la hoja "quieta"


@dataclass
class FlowConfig:
    save_dir: str = "capturas"          # Carpeta (relativa al proyecto) donde se guardan las capturas
    auto_capture: bool = False          # Disparo automático cuando la hoja está quieta (tecla A para alternar)
    stable_frames_required: int = 25    # Frames seguidos "quieta" para disparar (~1 s a 25-30 FPS)
    auto_capture_cooldown_s: float = 3.0
    save_enhanced: bool = True          # Guarda además una versión con contraste mejorado para lectura
    display_max_width: int = 1280       # Ancho máx. de la ventana de cámara (solo visual; con celular 1080p/4K evita ventanas gigantes)
    trash_dir_name: str = "_papelera"   # Subcarpeta de capturas/ donde "eliminar" envía las capturas (nunca se borran de golpe)


@dataclass
class CommandConfig:
    """Gestión de capturas por comandos (terminal y/o voz). Ver command_manager.py."""
    enabled: bool = True                # Comandos por texto en la terminal (escribe y Enter)
    voice_enabled: bool = False         # Micrófono. También se activa con: python main.py --voz
    language: str = "es-PE"             # Idioma del reconocimiento de voz: es-PE, es-ES, es-MX, es-AR...
    mic_index: Optional[int] = None     # None = micrófono por defecto (ver: python voice_input.py)

    terminal_input: bool = True         # Leer comandos escritos en la terminal (la interfaz gráfica lo desactiva)

    # --- Modo seguro ---
    confirm_timeout_s: float = 20.0     # Tiempo para decir/escribir "Proceder"; después el comando se descarta
    confirm_words: tuple = ("proceder",)                              # (tolera: procede, proceda)
    cancel_words: tuple = ("cancelar", "descartar", "anular", "no")   # (tolera: cancela, descarta...)

    # --- Coincidencia tolerante de carpetas ---
    folder_match_threshold: float = 0.75   # 0-1. Más bajo = más permisivo (riesgo de elegir la carpeta equivocada)

    # --- Micrófono (solo voz) ---
    ambient_calibration_s: float = 1.0     # Segundos de silencio al iniciar para calibrar el ruido ambiente
    phrase_time_limit_s: float = 6.0       # Duración máxima de una frase


@dataclass
class OcrConfig:
    """Transcripción de capturas (comando: "transcribir captura 1 en pdf"). Ver ocr_service.py."""
    enabled: bool = True
    engine: str = "auto"               # auto | rapidocr | easyocr | tesseract  (auto = el mejor instalado)
    default_format: str = "txt"        # formato si no se dice ninguno: txt | pdf | docx
    source_version: str = "original"   # imagen que se lee: "original" o "mejorada" (contraste mejorado)
    languages: tuple = ("es", "en")    # idiomas para EasyOCR
    tesseract_lang: str = "spa+eng"    # idiomas para Tesseract (requiere el paquete de idioma instalado)
    min_confidence: float = 0.35       # descarta fragmentos que el motor considera poco fiables
    output_dir: str = "_transcripciones"   # dentro de capturas/ ("_" = no aparece como carpeta de usuario)
    preview_lines: int = 10            # líneas de vista previa en la terminal/chat
    preview_chars: int = 700


@dataclass
class UiConfig:
    """Interfaz gráfica unificada (app.py / gui.py)."""
    title: str = "SixthSense"
    window_size: str = "1360x820"
    refresh_ms: int = 30                   # cada cuántos ms se redibuja la interfaz (~33 fps)
    show_technical_settings: bool = False  # ajustes técnicos de visión plegados por defecto
    show_debug_edges: bool = False         # vista "Bordes" desactivada por defecto
    log_max_lines: int = 600


@dataclass
class MobileConfig:
    """Puente con la app del celular (mobile_bridge.py)."""
    send_notices: bool = True          # reenviar al celular la vista previa y resultados del gestor de comandos
    dedupe_ids: int = 64               # ignora comandos repetidos (mismo id) que reenvíe el celular


@dataclass
class AppConfig:
    camera: CameraConfig = field(default_factory=CameraConfig)
    detector: DetectorConfig = field(default_factory=DetectorConfig)
    flow: FlowConfig = field(default_factory=FlowConfig)
    commands: CommandConfig = field(default_factory=CommandConfig)
    ocr: OcrConfig = field(default_factory=OcrConfig)
    ui: UiConfig = field(default_factory=UiConfig)
    mobile: MobileConfig = field(default_factory=MobileConfig)

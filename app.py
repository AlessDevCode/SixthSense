"""
app.py
======
Arranque ÚNICO de SixthSense escritorio (interfaz gráfica unificada).

    python app.py                                              # webcam del laptop
    python app.py --movil 192.168.1.50:8080 --pin 123456       # celular (video + voz + avisos)
    python app.py --movil 127.0.0.1:8080 --pin 123456          # celular por USB (adb forward tcp:8080 tcp:8080)
    python app.py --movil IP:8080 --pin 123456 --preset fluido # fluido | equilibrado | nitido
    python app.py --source http://IP:8080/video                # solo video por URL
    python app.py --voz                                        # micrófono del laptop (SpeechRecognition)
    python app.py --ocr easyocr                                # motor OCR: auto | rapidocr | easyocr | tesseract
    python app.py --list-cameras

Si omites --pin con --movil, se pide por teclado (o usa la variable SIXTHSENSE_PIN). El antiguo main.py
(ventanas sueltas de OpenCV) sigue funcionando igual.
"""
import argparse
import getpass
import os
import sys

from camera_capture import list_cameras
from config import AppConfig
from core import SixthSenseCore


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="SixthSense - escritorio (interfaz unificada)")
    p.add_argument("--movil", metavar="IP:PUERTO", help="celular con la app SixthSense (ej. 192.168.1.50:8080)")
    p.add_argument("--pin", help="PIN del celular (si se omite: variable SIXTHSENSE_PIN o se pregunta)")
    p.add_argument("--source", "-s", help="índice de webcam (0) o URL de video; con --movil reemplaza al video del celular")
    p.add_argument("--preset", choices=["fluido", "equilibrado", "nitido"], help="calidad de video del celular")
    p.add_argument("--voz", action="store_true", help="comandos por voz con el micrófono del laptop")
    p.add_argument("--ocr", choices=["auto", "rapidocr", "easyocr", "tesseract"], help="motor OCR a usar")
    p.add_argument("--sin-ocr", action="store_true", help="desactiva el OCR")
    p.add_argument("--list-cameras", action="store_true", help="lista las webcams disponibles y sale")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    if args.list_cameras:
        print("Índices de webcam disponibles:", list_cameras())
        return

    cfg = AppConfig()
    if args.ocr:
        cfg.ocr.engine = args.ocr
    if args.sin_ocr:
        cfg.ocr.enabled = False

    pin = args.pin or os.environ.get("SIXTHSENSE_PIN")
    if args.movil and not pin:
        pin = getpass.getpass("PIN del celular: ")

    core = SixthSenseCore(cfg, movil=args.movil, pin=pin, fuente=args.source, usar_voz=args.voz, preset=args.preset)
    try:
        core.iniciar()
    except (RuntimeError, ValueError) as e:
        print(f"ERROR: {e}")
        core.detener()
        sys.exit(1)

    try:
        from gui import SixthSenseGUI
    except ImportError as e:
        core.detener()
        print(f"ERROR: no se pudo cargar la interfaz gráfica ({e}).\n"
              "  Tkinter viene con Python en Windows/macOS. En Linux: sudo apt install python3-tk\n"
              "  Para dibujar el video más rápido: pip install pillow")
        sys.exit(1)

    SixthSenseGUI(core).run()


if __name__ == "__main__":
    main()

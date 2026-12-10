"""
main.py
=======
Orquesta el flujo: cámara -> detección -> vistas -> captura -> gestión por comandos.

Teclas (ventana de la cámara):
    C        capturar la hoja (rectificada, alta calidad) -> procesar_captura()  => captura_N
    A        activar/desactivar disparo AUTOMÁTICO (cuando la hoja queda quieta)
    D        mostrar/ocultar la ventana de depuración (bordes de Canny / máscara)
    V        pausar/reanudar el micrófono (solo con --voz)
    Q / ESC  salir

Comandos (en la TERMINAL, escritos o por voz con --voz; piden "Proceder" para ejecutarse):
    crear carpeta calculos | mover captura 1 a calculos | captura 1 eliminar | listar | ayuda

Ejecutar:
    python main.py                                           # fuente de config.py
    python main.py --source 0                                # webcam del laptop
    python main.py --source http://192.168.1.50:8080/video   # celular (URL del stream)
    python main.py --voz                                     # además, comandos por micrófono
    python main.py --list-cameras                            # lista índices de webcam disponibles
"""
import argparse
import sys
import time

import cv2

import ui
from camera_capture import CameraCapture, list_cameras
from capture_handler import obtener_registro, procesar_captura
from command_manager import CommandService
from config import AppConfig
from document_detector import DocumentDetector

WIN_CAM = "SixthSense - Camara"
WIN_DOC = "SixthSense - Hoja rectificada"
WIN_DEBUG = "Debug - bordes"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="SixthSense - Fase 1: detección y captura de hoja")
    p.add_argument("--source", "-s", default=None,
                   help="Índice de webcam (ej. 0) o URL del stream del celular (ej. http://IP:8080/video). "
                        "Si se omite, se usa CameraConfig.index de config.py")
    p.add_argument("--list-cameras", action="store_true",
                   help="Muestra los índices de webcam que abren correctamente y sale")
    p.add_argument("--voz", action="store_true",
                   help="Activa los comandos por voz (micrófono). Requiere SpeechRecognition y PyAudio")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    if args.list_cameras:
        print("Índices de webcam disponibles:", list_cameras())
        return

    cfg = AppConfig()
    if args.source is not None:
        cfg.camera.index = args.source  # CameraCapture distingue int (webcam) de URL (celular)

    cam = CameraCapture(cfg.camera)
    try:
        cam.start()
    except (RuntimeError, ValueError) as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    print(f"Fuente lista: {cam.source_label} | Resolución real: {cam.actual_size}")

    # ---- Gestión de capturas por comandos (terminal / voz) ----
    commands = None
    if cfg.commands.enabled:
        commands = CommandService(obtener_registro(cfg.flow), cfg.commands)
        commands.start(usar_voz=args.voz or cfg.commands.voice_enabled)

    detector = DocumentDetector(cfg.detector)
    ui.create_controls(cfg.detector)

    prev_w = int(cfg.detector.preview_long_side / cfg.detector.paper_aspect)
    prev_h = cfg.detector.preview_long_side

    show_debug = False
    auto = cfg.flow.auto_capture
    armed = True                 # Evita capturas repetidas de la misma hoja quieta
    last_capture_t = 0.0
    flash_until = 0.0
    message, message_until = "", 0.0
    fps, t_prev = 0.0, time.perf_counter()

    def capturar(frame, result) -> None:
        nonlocal flash_until, message, message_until, last_capture_t
        # La captura se rectifica desde el frame ORIGINAL a mayor resolución que la vista previa
        doc = detector.warp(frame, result.corners, cfg.detector.capture_long_side)
        info = procesar_captura(doc, cfg.flow, {"area_ratio": result.area_ratio})
        if commands is not None:
            commands.seleccionar(info["id"])   # los comandos sin número ("mover a calculos") apuntan a esta
        last_capture_t = time.time()
        flash_until = last_capture_t + 0.25
        message, message_until = f"Guardada: {info['nombre']}", last_capture_t + 3.0
        print(f"Captura guardada: {info['nombre']} -> {info['ruta']}")

    try:
        while True:
            ok, frame = cam.read()
            if not ok:
                # Sin señal (stream caído / reconectando): no se procesa ni se captura nada.
                detector.reset()
                armed = True
                cv2.imshow(WIN_CAM, ui.placeholder(960, 540, "Sin senal de la camara - reconectando..."))
                if cv2.waitKey(30) & 0xFF in (27, ord("q")):
                    break
                if cv2.getWindowProperty(WIN_CAM, cv2.WND_PROP_VISIBLE) < 1:
                    break
                continue

            ui.read_controls(cfg.detector)
            result = detector.detect(frame)

            # ---- Vista rectificada en vivo (liviana) ----
            if result.found:
                rectified = detector.warp(frame, result.corners)
            else:
                rectified = ui.placeholder(prev_w, prev_h, "Sin hoja detectada")

            # ---- Vista de cámara con contorno (reducida solo para mostrar) ----
            dscale = min(1.0, cfg.flow.display_max_width / float(frame.shape[1]))
            disp = frame if dscale == 1.0 else cv2.resize(frame, None, fx=dscale, fy=dscale,
                                                          interpolation=cv2.INTER_AREA)
            vis = ui.draw_detection(disp, result, dscale)

            now = time.perf_counter()
            fps = 0.9 * fps + 0.1 * (1.0 / max(now - t_prev, 1e-6))
            t_prev = now

            if result.found and not result.held:
                estado = f"Hoja detectada ({result.area_ratio * 100:.0f}% del frame)"
            elif result.held:
                estado = "Reteniendo ultima deteccion..."
            else:
                estado = "Buscando hoja..."
            lineas_hud = [
                f"FPS: {fps:4.1f} | {estado}",
                f"Auto: {'ON' if auto else 'OFF'} (A) | Capturar: C | Debug: D | Salir: Q",
            ]
            if commands is not None:
                voz = commands.voz_activa
                if voz is None:
                    lineas_hud.append("Comandos: terminal")
                else:
                    lineas_hud.append(f"Comandos: terminal + voz {'ESCUCHANDO' if voz else 'PAUSADA'} (V)")
            ui.draw_hud(vis, lineas_hud)

            # ---- Disparo automático por estabilidad ----
            required = cfg.flow.stable_frames_required
            if auto:
                ui.draw_progress_bar(vis, result.stable_frames / required, "Mantén la hoja quieta...")
                if result.stable_frames == 0:
                    armed = True  # Se movió o se perdió: puede volver a disparar
                if (result.found and not result.held and armed
                        and result.stable_frames >= required
                        and time.time() - last_capture_t > cfg.flow.auto_capture_cooldown_s):
                    capturar(frame, result)
                    armed = False

            if time.time() < message_until:
                ui.draw_hud(vis, [message], origin=(10, vis.shape[0] - 50))
            if time.time() < flash_until:
                vis = ui.flash(vis)

            cv2.imshow(WIN_CAM, vis)
            cv2.imshow(WIN_DOC, rectified)

            if show_debug and result.debug_image is not None:
                cv2.imshow(WIN_DEBUG, result.debug_image)

            # ---- Teclado ----
            key = cv2.waitKey(1) & 0xFF
            if key in (27, ord("q")):
                break
            elif key == ord("c"):
                if result.found:
                    capturar(frame, result)
                else:
                    message, message_until = "No hay hoja detectada para capturar", time.time() + 2.0
            elif key == ord("a"):
                auto = not auto
                armed = True
            elif key == ord("d"):
                show_debug = not show_debug
                if not show_debug:
                    cv2.destroyWindow(WIN_DEBUG)
            elif key == ord("v") and commands is not None:
                escuchando = commands.alternar_voz()
                if escuchando is not None:
                    message = "Voz: ESCUCHANDO" if escuchando else "Voz: PAUSADA"
                    message_until = time.time() + 2.0
                    print(f"[voz] {'Escuchando.' if escuchando else 'Pausada.'}")

            if cv2.getWindowProperty(WIN_CAM, cv2.WND_PROP_VISIBLE) < 1:
                break  # Cerraron la ventana con la X
    finally:
        if commands is not None:
            commands.stop()
        cam.stop()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

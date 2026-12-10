"""
voice_input.py
==============
Entradas de comandos:
    - TerminalListener: lo que escribes en la terminal (y Enter).
    - VoiceListener:    lo que dices al micrófono (opcional).

Ambas entregan el texto a un callback `al_recibir(texto, fuente, momento)`; no
interpretan nada. Quien decide qué hacer es command_manager.py.

Voz: usa la librería SpeechRecognition con el reconocedor web de Google. Importante:
    * necesita INTERNET y envía el audio a Google para transcribirlo;
    * necesita un micrófono y PyAudio:  pip install SpeechRecognition PyAudio
      (si PyAudio falla al instalar, mira su documentación para tu versión de Python/SO).
Si más adelante quieren reconocimiento OFFLINE (p. ej. Vosk), basta con reemplazar el
interior de `VoiceListener.run()` manteniendo el mismo callback.

Prueba aislada del micrófono:   python voice_input.py
"""
import sys
import threading
import time
from typing import Callable

from config import CommandConfig

Callback = Callable[[str, str, float], None]   # (texto, fuente "voz"|"texto", instante monotonic)


class TerminalListener(threading.Thread):
    """Lee líneas de la terminal sin bloquear el programa principal."""

    def __init__(self, al_recibir: Callback):
        super().__init__(daemon=True, name="comandos-terminal")
        self.al_recibir = al_recibir

    def run(self) -> None:
        while True:
            try:
                linea = sys.stdin.readline()
            except (OSError, ValueError):
                break
            if not linea:          # EOF: no hay terminal interactiva
                break
            linea = linea.strip()
            if linea:
                self.al_recibir(linea, "texto", time.monotonic())


class VoiceListener(threading.Thread):
    """Escucha el micrófono y entrega cada frase reconocida. Se puede pausar/reanudar."""

    def __init__(self, cfg: CommandConfig, al_recibir: Callback, salida: Callable[[str], None] = print):
        super().__init__(daemon=True, name="comandos-voz")
        self.cfg = cfg
        self.al_recibir = al_recibir
        self.salida = salida
        self._detener = threading.Event()
        self._pausa = threading.Event()

    @property
    def pausado(self) -> bool:
        return self._pausa.is_set()

    def alternar(self) -> bool:
        """Pausa/reanuda la escucha. Devuelve True si queda ESCUCHANDO."""
        if self._pausa.is_set():
            self._pausa.clear()
        else:
            self._pausa.set()
        return not self._pausa.is_set()

    def detener(self) -> None:
        self._detener.set()

    def run(self) -> None:
        try:
            import speech_recognition as sr
        except ImportError:
            self.salida("[voz] Falta la librería de voz. Instala:  pip install SpeechRecognition PyAudio\n"
                        "      (mientras tanto puedes escribir los comandos en esta terminal)")
            return

        reconocedor = sr.Recognizer()
        try:
            microfono = sr.Microphone(device_index=self.cfg.mic_index)
        except (OSError, AttributeError) as e:
            self.salida(f"[voz] No se pudo abrir el micrófono ({e}). ¿Está instalado PyAudio y hay un micrófono? "
                        "Prueba: python voice_input.py")
            return

        try:
            with microfono as fuente:
                self.salida("[voz] Calibrando ruido ambiente... guarda silencio un momento.")
                reconocedor.adjust_for_ambient_noise(fuente, duration=self.cfg.ambient_calibration_s)
                self.salida(f"[voz] Escuchando ({self.cfg.language}). Di un comando, p. ej. "
                            '"crear carpeta calculos". Tecla V = pausar/reanudar.')
                while not self._detener.is_set():
                    if self._pausa.is_set():
                        time.sleep(0.2)
                        continue
                    try:
                        audio = reconocedor.listen(fuente, timeout=1.0,
                                                   phrase_time_limit=self.cfg.phrase_time_limit_s)
                    except sr.WaitTimeoutError:
                        continue
                    momento = time.monotonic()        # cuándo se dijo (no cuándo termina la transcripción)
                    try:
                        texto = reconocedor.recognize_google(audio, language=self.cfg.language)
                    except sr.UnknownValueError:
                        continue                      # ruido / no se entendió
                    except sr.RequestError as e:
                        self.salida(f"[voz] Sin servicio de reconocimiento (¿internet?): {e}")
                        time.sleep(2.0)
                        continue
                    self.salida(f'[voz] Escuché: "{texto}"')
                    self.al_recibir(texto, "voz", momento)
        except Exception as e:  # noqa: BLE001 - el hilo de voz nunca debe tumbar el programa
            self.salida(f"[voz] La escucha se detuvo por un error: {e}")


if __name__ == "__main__":
    # Prueba aislada: lista micrófonos y muestra lo que reconoce.
    try:
        import speech_recognition as sr
        print("Micrófonos disponibles (usa el número en config.commands.mic_index):")
        for i, nombre in enumerate(sr.Microphone.list_microphone_names()):
            print(f"  {i}: {nombre}")
    except Exception as e:  # noqa: BLE001
        print(f"No se pudo listar micrófonos: {e}")
        sys.exit(1)

    escuchador = VoiceListener(CommandConfig(), lambda t, f, m: print(f"  -> recibido: {t}"))
    escuchador.start()
    try:
        while escuchador.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        escuchador.detener()

"""
mobile_link.py
==============
Cliente del puente SixthSense móvil (herramienta de prueba y base de la futura integración).
NO modifica main.py: sirve para probar la app del celular por partes.

    pip install websockets
    python tools/mobile_link.py 192.168.1.50:8080 123456
    python tools/mobile_link.py 127.0.0.1:8080 123456 --res 1280x720 --fps 15 --quality 75
    python tools/mobile_link.py IP:8080 PIN --preset fluido --stats     # fluido | equilibrado | nitido

Imprime las capacidades del celular, los comandos de voz/texto que llegan y la URL de video que
hay que pasarle a main.py:  python main.py --source <URL de video>
"""
import argparse
import base64
import json
import threading
import time
import urllib.request


class MobileLink:
    def __init__(self, host_port: str, pin: str, user: str = "sixthsense"):
        self.host_port = host_port
        self.ws_url = f"ws://{user}:{pin}@{host_port}/ws"          # websockets convierte user:pin en Basic auth
        self.video_url = f"http://{user}:{pin}@{host_port}/video"  # CameraCapture ya oculta user:pin en sus mensajes
        self._auth = "Basic " + base64.b64encode(f"{user}:{pin}".encode()).decode()
        self.on_command = None   # callable(texto: str, msg: dict)
        self.on_partial = None   # callable(texto: str)
        self.info = None
        self._ws = None
        self._lock = threading.Lock()
        self._running = False
        self._thread = None

    def fetch_info(self, timeout: float = 5.0) -> dict:
        req = urllib.request.Request(f"http://{self.host_port}/info", headers={"Authorization": self._auth})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            self.info = json.load(r)
        return self.info

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=3.0)

    def send(self, msg: dict) -> bool:
        with self._lock:
            if self._ws is None:
                return False
            try:
                self._ws.send(json.dumps(msg))
                return True
            except Exception:
                return False

    def set_camera(self, **kw) -> bool:
        """resolution='1280x720', fps=15, quality=75, lock_focus=True, lock_exposure=True"""
        return self.send({"type": "set_camera", **kw})

    def set_voice(self, **kw) -> bool:
        """locale='es_PE', continuous=True, enabled=True"""
        return self.send({"type": "set_voice", **kw})

    def notice(self, text: str, kind: str = "preview") -> bool:
        """Muestra en el celular la vista previa/resultado del CommandManager."""
        return self.send({"type": "notice", "kind": kind, "text": text})

    # ------------------------------------------------------------------
    def _run(self) -> None:
        from websockets.sync.client import connect
        while self._running:
            try:
                with connect(self.ws_url, open_timeout=5) as ws:
                    with self._lock:
                        self._ws = ws
                    print("[movil] conectado")
                    while self._running:
                        try:
                            raw = ws.recv(timeout=1.0)
                        except TimeoutError:
                            continue
                        self._handle(raw)
            except Exception as e:
                if self._running:
                    print(f"[movil] sin conexion ({e}); reintentando...")
                    time.sleep(2.0)
            finally:
                with self._lock:
                    self._ws = None

    def _handle(self, raw) -> None:
        try:
            msg = json.loads(raw)
        except (TypeError, ValueError):
            return
        t = msg.get("type")
        if t == "command":
            self.send({"type": "ack", "id": msg.get("id")})
            if self.on_command:
                self.on_command(str(msg.get("text", "")), msg)
        elif t == "partial":
            if self.on_partial:
                self.on_partial(str(msg.get("text", "")))
        elif t in ("hello", "info"):
            self.info = msg
        elif t == "camera_applied":
            print(f"[movil] camara aplicada: {msg.get('current')} {msg.get('settings')}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Prueba del puente SixthSense móvil")
    ap.add_argument("host_port", help="IP:PUERTO del celular (o 127.0.0.1:8080 con adb forward)")
    ap.add_argument("pin")
    ap.add_argument("--res")
    ap.add_argument("--fps", type=int)
    ap.add_argument("--quality", type=int)
    ap.add_argument("--preset", choices=["fluido", "equilibrado", "nitido"])
    ap.add_argument("--stats", action="store_true", help="imprime FPS reales, ms de codificacion y descartes cada 2 s")
    args = ap.parse_args()

    link = MobileLink(args.host_port, args.pin)
    info = link.fetch_info()
    cam = info["camera"]
    print("Perfiles del celular:", [p["id"] for p in cam["profiles"]], "| actual:", cam["current"])
    print("Voz:", info["voice"]["locale"], "| disponible:", info["voice"]["available"])
    print("URL de video para main.py:", link.video_url)

    link.on_command = lambda text, m: print(f'[movil] comando ({m.get("source")}): "{text}"')
    link.on_partial = lambda text: print(f"[movil] ... {text}", end="\r")
    link.start()
    time.sleep(1.0)
    kw = {k: v for k, v in (("preset", args.preset), ("resolution", args.res),
                            ("fps", args.fps), ("quality", args.quality)) if v}
    if kw:
        link.set_camera(**kw)
    try:
        while True:
            time.sleep(2.0)
            if args.stats:
                try:
                    c = link.fetch_info()["camera"]
                    print(f"[stats] {c['current']} | {c['sent_fps']} fps | codif {c['encode_ms']} ms "
                          f"| encoder {c['encoder']} | descartados red {c['dropped_net']} "
                          f"| consumidores {c['consumers']} | locks {c['locks']}")
                except Exception as e:
                    print(f"[stats] sin datos ({e})")
    except KeyboardInterrupt:
        link.stop()

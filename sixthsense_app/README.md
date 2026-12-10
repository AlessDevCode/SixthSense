# movil_flutter — SixthSense móvil (Android)

Convierte el celular en cámara + micrófono de SixthSense. Autocontenido: no toca nada fuera de esta carpeta.

## Instalación (una vez)
```bash
# desde la raíz del proyecto (junto a capturas/ y main.py)
flutter create --org pe.sixthsense --project-name sixthsense_mobile --platforms android movil_flutter
# descomprime este zip encima (sobrescribe lib/main.dart)
cd movil_flutter
flutter pub add camera speech_to_text permission_handler image wakelock_plus
# aplica docs/android_setup.md
flutter run        # celular con depuración USB
```

## Prueba por partes
1. **App sola:** abre la app, acepta permisos. Debe listar IPs, PIN y resoluciones detectadas.
   En el navegador de la laptop: `http://sixthsense:PIN@IP:8080/video` (y `/info`).
2. **Video en main.py (sin cambios):** `python main.py --source http://sixthsense:PIN@IP:8080/video`
   Si la hoja sale girada: `camera.rotation = 90/180/270` en config.py (la app reporta `sensor_orientation`).
3. **Control + voz:** `pip install websockets` y `python tools/mobile_link.py IP:8080 PIN --res 1280x720 --fps 15`.
   Habla o escribe en el celular: el comando aparece en la terminal de la laptop.
4. **Integración con CommandManager:** pendiente (ver docs/PROTOCOL.md).

Por USB: `adb forward tcp:8080 tcp:8080` y usa `127.0.0.1:8080`.

## Límites conocidos
- El plugin `camera` solo ofrece presets; el listado sale de probar cada preset y leer el tamaño real.
- La conversión YUV->JPEG en Dart limita los FPS (esperable ~5-12 a 720p según el equipo).
  Siguiente paso si hace falta: conversión nativa (Kotlin `YuvImage.compressToJpeg`) vía MethodChannel,
  y listado exacto de tamaños con Camera2 `StreamConfigurationMap`.
- El código no se ha compilado en un dispositivo real: si algún nombre de API del plugin difiere de tu versión, pega el error.

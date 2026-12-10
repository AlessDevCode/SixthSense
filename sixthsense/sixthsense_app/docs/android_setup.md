# Ajustes de Android (después de `flutter create`)

`android/app/src/main/AndroidManifest.xml`, dentro de `<manifest>` (antes de `<application>`):

```xml
<uses-permission android:name="android.permission.INTERNET"/>
<uses-permission android:name="android.permission.CAMERA"/>
<uses-permission android:name="android.permission.RECORD_AUDIO"/>
<uses-permission android:name="android.permission.WAKE_LOCK"/>

<queries>
    <intent>
        <action android:name="android.speech.RecognitionService"/>
    </intent>
</queries>
```

`android/app/build.gradle(.kts)`: `minSdk = 24` (en vez de `flutter.minSdkVersion`).

No hace falta `usesCleartextTraffic`: eso es para conexiones SALIENTES en HTTP; aquí el celular solo escucha.

## Codificador JPEG nativo (rendimiento)

Copia `android/app/src/main/kotlin/pe/sixthsense/sixthsense_mobile/MainActivity.kt` sobre tu `MainActivity.kt`
(si tu `package` es otro, conserva la primera línea de TU archivo). Sin este paso la app sigue funcionando pero
usa el codificador en Dart y la pantalla lo avisa ("encoder dart").
Prueba siempre con `flutter run --release` (el modo debug es 10-30x más lento en Dart).

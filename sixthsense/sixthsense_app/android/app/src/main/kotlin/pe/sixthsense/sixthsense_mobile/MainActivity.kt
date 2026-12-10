package pe.sixthsense.sixthsense_mobile
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.os.Handler
import android.os.Looper
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors

/**
 * Codificador YUV_420_888 -> JPEG nativo. Un solo hilo de trabajo (los frames se procesan de a uno;
 * Dart ya descarta los que llegan mientras uno está en proceso) y un búfer NV21 reutilizado
 * para no generar basura por frame.
 */
class MainActivity : FlutterActivity() {
    private val worker = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())
    private var nv21: ByteArray? = null
    private val out = ByteArrayOutputStream(256 * 1024)

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "sixthsense/jpeg")
            .setMethodCallHandler { call, result ->
                if (call.method != "encode") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                val w = call.argument<Int>("width")!!
                val h = call.argument<Int>("height")!!
                val y = call.argument<ByteArray>("y")!!
                val u = call.argument<ByteArray>("u")!!
                val v = call.argument<ByteArray>("v")!!
                val yRow = call.argument<Int>("yRowStride")!!
                val uvRow = call.argument<Int>("uvRowStride")!!
                val uvPix = call.argument<Int>("uvPixelStride")!!
                val quality = call.argument<Int>("quality")!!
                worker.execute {
                    try {
                        val jpeg = encode(w, h, y, u, v, yRow, uvRow, uvPix, quality)
                        mainHandler.post { result.success(jpeg) }
                    } catch (e: Throwable) {
                        mainHandler.post { result.error("encode", e.message, null) }
                    }
                }
            }
    }

    private fun encode(
        w: Int, h: Int, y: ByteArray, u: ByteArray, v: ByteArray,
        yRow: Int, uvRow: Int, uvPix: Int, quality: Int
    ): ByteArray {
        val cw = w / 2
        val ch = h / 2
        val size = w * h + 2 * cw * ch
        var buf = nv21
        if (buf == null || buf.size != size) {
            buf = ByteArray(size)
            nv21 = buf
        }
        // Plano Y
        if (yRow == w) {
            System.arraycopy(y, 0, buf, 0, w * h)
        } else {
            for (r in 0 until h) System.arraycopy(y, r * yRow, buf, r * w, w)
        }
        // Croma: NV21 = V,U intercalados
        var o = w * h
        for (r in 0 until ch) {
            var i = r * uvRow
            for (c in 0 until cw) {
                buf[o++] = v[i]
                buf[o++] = u[i]
                i += uvPix
            }
        }
        out.reset()
        YuvImage(buf, ImageFormat.NV21, w, h, null)
            .compressToJpeg(Rect(0, 0, w, h), quality.coerceIn(30, 95), out)
        return out.toByteArray()
    }
}

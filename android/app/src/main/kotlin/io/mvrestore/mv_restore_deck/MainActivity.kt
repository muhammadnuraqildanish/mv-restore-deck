package io.mvrestore.mv_restore_deck

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.DocumentsContract
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.view.WindowCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.io.FileOutputStream
import kotlin.math.PI
import kotlin.math.exp
import kotlin.math.sin

class MainActivity : FlutterActivity() {
    companion object {
        private const val CHANNEL = "io.mvrestore.mv_restore_deck/native"
        private const val TILT_CHANNEL = "io.mvrestore.mv_restore_deck/tilt"
        private const val REQ_POST_NOTIFICATIONS = 4041
    }

    private var nativeChannel: MethodChannel? = null
    private var pendingShortcut: String? = null
    private val mainHandler = Handler(Looper.getMainLooper())
    private var tiltHandler: TiltStreamHandler? = null
    private val soundSynth = AeroPcmSoundPlayer()

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        WindowCompat.setDecorFitsSystemWindows(window, false)
        super.onCreate(savedInstanceState)
        extractShortcut(intent)
    }

    override fun onPause() {
        super.onPause()
        tiltHandler?.pauseSensor()
    }

    override fun onResume() {
        super.onResume()
        tiltHandler?.resumeSensor()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val shortcut = extractShortcut(intent)
        if (shortcut != null) {
            nativeChannel?.invokeMethod("onAppShortcut", shortcut)
        }
    }

    private fun extractShortcut(intent: Intent?): String? {
        val action = intent?.getStringExtra("mv_shortcut_action")?.trim()
        if (!action.isNullOrEmpty()) {
            pendingShortcut = action
            return action
        }
        return null
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        nativeChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger, CHANNEL)
        nativeChannel?.setMethodCallHandler { call, result ->
            when (call.method) {
                "consumeInitialShortcut" -> {
                    val v = pendingShortcut
                    pendingShortcut = null
                    result.success(v)
                }
                "updateJobNotification" -> {
                    ensureNotificationPermission()
                    val title = call.argument<String>("title") ?: "MV Restore Deck"
                    val detail = call.argument<String>("detail") ?: ""
                    val ongoing = call.argument<Boolean>("ongoing") ?: false
                    val done = call.argument<Int>("completedChunks") ?: 0
                    val total = call.argument<Int>("totalChunks") ?: 0
                    val acc = call.argument<String>("accelerator") ?: ""
                    try {
                        JobForegroundService.update(
                            this,
                            title,
                            detail,
                            ongoing,
                            done,
                            total,
                            acc
                        )
                        result.success(null)
                    } catch (e: Exception) {
                        result.error("NOTIFY_ERR", e.message, null)
                    }
                }
                "clearJobNotification" -> {
                    JobForegroundService.clear(this)
                    result.success(null)
                }
                "playAeroSound" -> {
                    val kind = call.argument<String>("kind") ?: "click"
                    soundSynth.play(kind)
                    result.success(null)
                }
                "shareText" -> {
                    val subject = call.argument<String>("subject") ?: "MV Restore Deck"
                    val text = call.argument<String>("text") ?: ""
                    val shareIntent = Intent(Intent.ACTION_SEND).apply {
                        type = "text/plain"
                        putExtra(Intent.EXTRA_SUBJECT, subject)
                        putExtra(Intent.EXTRA_TEXT, text)
                    }
                    startActivity(Intent.createChooser(shareIntent, subject))
                    result.success(null)
                }
                "shareFile" -> {
                    val rawPath = call.argument<String>("path") ?: ""
                    val text = call.argument<String>("text") ?: ""
                    if (rawPath.isEmpty()) {
                        result.error("BAD_PATH", "Missing file path to share.", null)
                        return@setMethodCallHandler
                    }
                    try {
                        val srcFile = File(rawPath)
                        if (!srcFile.exists() || !srcFile.isFile) {
                            result.error("NO_FILE", "File not found: $rawPath", null)
                            return@setMethodCallHandler
                        }
                        val authority = "$packageName.fileprovider"
                        val contentUri = try {
                            FileProvider.getUriForFile(this, authority, srcFile)
                        } catch (_: IllegalArgumentException) {
                            val stagingDir = File(cacheDir, "shared_exports").apply { mkdirs() }
                            val staged = File(stagingDir, srcFile.name)
                            srcFile.copyTo(staged, overwrite = true)
                            FileProvider.getUriForFile(this, authority, staged)
                        }
                        val lower = srcFile.name.lowercase()
                        val mime = when {
                            lower.endsWith(".mp4") -> "video/mp4"
                            lower.endsWith(".mov") -> "video/quicktime"
                            lower.endsWith(".mkv") -> "video/x-matroska"
                            lower.endsWith(".png") -> "image/png"
                            lower.endsWith(".jpg") || lower.endsWith(".jpeg") -> "image/jpeg"
                            lower.endsWith(".wav") -> "audio/wav"
                            lower.endsWith(".flac") -> "audio/flac"
                            else -> "*/*"
                        }
                        val shareIntent = Intent(Intent.ACTION_SEND).apply {
                            type = mime
                            putExtra(Intent.EXTRA_STREAM, contentUri)
                            if (text.isNotEmpty()) putExtra(Intent.EXTRA_TEXT, text)
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                        startActivity(Intent.createChooser(shareIntent, srcFile.name))
                        result.success(null)
                    } catch (e: Exception) {
                        result.error("SHARE_ERR", e.message ?: e.toString(), null)
                    }
                }
                "stageAndroidDirectoryUri" -> {
                    val uriStr = call.argument<String>("uri") ?: ""
                    if (uriStr.isEmpty()) {
                        result.error("BAD_URI", "Missing Android SAF directory URI.", null)
                        return@setMethodCallHandler
                    }
                    Thread {
                        try {
                            val stagedPath = stageSafDirectoryToCache(Uri.parse(uriStr))
                            mainHandler.post { result.success(stagedPath) }
                        } catch (e: Exception) {
                            mainHandler.post {
                                result.error("SAF_STAGE_ERR", e.message ?: e.toString(), null)
                            }
                        }
                    }.start()
                }
                else -> result.notImplemented()
            }
        }

        // Low-overhead smoothed device gravity/tilt stream for unified Aero 3D light rig
        val handler = TiltStreamHandler(this)
        tiltHandler = handler
        EventChannel(flutterEngine.dartExecutor.binaryMessenger, TILT_CHANNEL)
            .setStreamHandler(handler)
    }

    /**
     * Reads an Android Storage Access Framework (SAF) `content://` tree URI returned by
     * `FilePicker.pickDirectory()` (either `VIDEO_TS/` directly or a parent DVD folder
     * containing a `VIDEO_TS/` child folder) and stages all regular files into an
     * app-readable cache folder `<cacheDir>/staged_video_ts/VIDEO_TS` so pure-Dart
     * `Directory` / chunked upload works cleanly under Android 11+ Scoped Storage.
     */
    private fun stageSafDirectoryToCache(treeUri: Uri): String {
        val rootDocId = DocumentsContract.getTreeDocumentId(treeUri)
        val rootEntries = querySafChildren(treeUri, rootDocId)

        val hasDirectDvd = rootEntries.any { !it.isDir && (
            it.name.equals("VIDEO_TS.IFO", ignoreCase = true) ||
            it.name.endsWith(".VOB", ignoreCase = true) ||
            it.name.endsWith(".IFO", ignoreCase = true)
        )}
        val targetEntries = if (hasDirectDvd) {
            rootEntries
        } else {
            val childVts = rootEntries.firstOrNull {
                it.isDir && it.name.equals("VIDEO_TS", ignoreCase = true)
            }
            if (childVts != null) {
                querySafChildren(treeUri, childVts.docId)
            } else {
                rootEntries
            }
        }

        val stageRoot = File(cacheDir, "staged_video_ts")
        if (stageRoot.exists()) {
            stageRoot.deleteRecursively()
        }
        val vtsOutDir = File(stageRoot, "VIDEO_TS")
        vtsOutDir.mkdirs()

        val buffer = ByteArray(256 * 1024)
        for (entry in targetEntries) {
            if (entry.isDir || entry.name.startsWith(".")) continue
            val safeName = entry.name.replace('/', '_').replace('\\', '_')
            val docUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, entry.docId)
            val dst = File(vtsOutDir, safeName)
            contentResolver.openInputStream(docUri)?.use { input ->
                FileOutputStream(dst).use { output ->
                    while (true) {
                        val read = input.read(buffer)
                        if (read <= 0) break
                        output.write(buffer, 0, read)
                    }
                }
            }
        }
        return vtsOutDir.absolutePath
    }

    private data class SafChild(val docId: String, val name: String, val isDir: Boolean)

    private fun querySafChildren(treeUri: Uri, parentDocId: String): List<SafChild> {
        val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, parentDocId)
        val projection = arrayOf(
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE
        )
        val out = mutableListOf<SafChild>()
        contentResolver.query(childrenUri, projection, null, null, null)?.use { cursor ->
            val idIdx = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DOCUMENT_ID)
            val nameIdx = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
            val mimeIdx = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_MIME_TYPE)
            while (cursor.moveToNext()) {
                val id = if (idIdx >= 0) cursor.getString(idIdx) ?: continue else continue
                val name = if (nameIdx >= 0) cursor.getString(nameIdx) ?: continue else continue
                val mime = if (mimeIdx >= 0) cursor.getString(mimeIdx) ?: "" else ""
                val isDir = mime == DocumentsContract.Document.MIME_TYPE_DIR
                out.add(SafChild(id, name, isDir))
            }
        }
        return out
    }

    private fun ensureNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) {
                ActivityCompat.requestPermissions(
                    this,
                    arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                    REQ_POST_NOTIFICATIONS
                )
            }
        }
    }
}

/**
 * Streams smoothed, battery-safe gravity/tilt vectors (`[nx, ny]` in `-1..1`)
 * for the global Windows 7 Aero optical glass lighting rig.
 */
private class TiltStreamHandler(context: Context) : EventChannel.StreamHandler, SensorEventListener {
    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as? SensorManager
    private val sensor: Sensor? =
        sensorManager?.getDefaultSensor(Sensor.TYPE_GRAVITY)
            ?: sensorManager?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    private var sink: EventChannel.EventSink? = null
    private var smoothX = 0.0
    private var smoothY = 0.0
    private var lastEmitMs = 0L

    override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
        sink = events
        resumeSensor()
    }

    override fun onCancel(arguments: Any?) {
        pauseSensor()
        sink = null
    }

    fun resumeSensor() {
        if (sink != null && sensor != null) {
            sensorManager?.registerListener(this, sensor, SensorManager.SENSOR_DELAY_GAME)
        }
    }

    fun pauseSensor() {
        sensorManager?.unregisterListener(this)
    }

    override fun onSensorChanged(event: SensorEvent) {
        val now = System.currentTimeMillis()
        if (now - lastEmitMs < 32L) return // ~30Hz throttle for silky motion + low battery
        lastEmitMs = now
        val rawX = (-event.values[0] / 6.5).coerceIn(-1.0, 1.0)
        val rawY = ((event.values[1] - 4.5) / 6.5).coerceIn(-1.0, 1.0)
        smoothX += (rawX - smoothX) * 0.22
        smoothY += (rawY - smoothY) * 0.22
        sink?.success(listOf(smoothX, smoothY))
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}
}

/**
 * Zero-dependency synthesized 2000s Windows 7 / Frutiger Aero crystal glass audio cues
 * rendered directly to 44.1 kHz 16-bit PCM AudioTrack buffers on a background thread.
 */
private class AeroPcmSoundPlayer {
    private val sampleRate = 44100
    private val cache = mutableMapOf<String, ShortArray>()

    fun play(kind: String) {
        val samples = synchronized(cache) {
            cache.getOrPut(kind) { synthesize(kind) }
        }
        Thread {
            try {
                val byteLen = samples.size * 2
                val attrs = AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ASSISTANCE_SONIFICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build()
                val fmt = AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(sampleRate)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
                val track = AudioTrack.Builder()
                    .setAudioAttributes(attrs)
                    .setAudioFormat(fmt)
                    .setBufferSizeInBytes(byteLen)
                    .setTransferMode(AudioTrack.MODE_STATIC)
                    .build()
                track.write(samples, 0, samples.size)
                track.play()
                val durationMs = (samples.size * 1000L) / sampleRate + 30L
                Thread.sleep(durationMs)
                track.stop()
                track.release()
            } catch (_: Exception) {
                // Non-fatal if device audio output is busy/unavailable
            }
        }.start()
    }

    private fun synthesize(kind: String): ShortArray {
        return when (kind) {
            "switch" -> buildTone(0.058, listOf(1174.66 to 0.20, 1760.0 to 0.14, 2349.32 to 0.08), 38.0)
            "complete" -> buildArpeggio(listOf(1046.50, 1318.51, 1567.98, 2093.00), 0.068, 0.36)
            "warn" -> buildArpeggio(listOf(523.25, 392.00), 0.070, 0.19)
            else -> buildTone(0.032, listOf(1864.66 to 0.18, 2793.83 to 0.10), 75.0) // crisp crystal click
        }
    }

    private fun buildTone(
        durationSec: Double,
        harmonics: List<Pair<Double, Double>>,
        decayRate: Double
    ): ShortArray {
        val count = (sampleRate * durationSec).toInt().coerceAtLeast(256)
        val out = ShortArray(count)
        for (i in 0 until count) {
            val t = i.toDouble() / sampleRate
            val attack = (t / 0.0025).coerceAtMost(1.0)
            val env = attack * exp(-t * decayRate)
            var v = 0.0
            for ((freq, amp) in harmonics) {
                v += sin(2.0 * PI * freq * t) * amp
            }
            out[i] = (v * env * 32767.0).toInt().coerceIn(-32767, 32767).toShort()
        }
        return out
    }

    private fun buildArpeggio(
        notes: List<Double>,
        stepSec: Double,
        totalSec: Double
    ): ShortArray {
        val count = (sampleRate * totalSec).toInt().coerceAtLeast(512)
        val out = ShortArray(count)
        for (i in 0 until count) {
            val t = i.toDouble() / sampleRate
            var v = 0.0
            notes.forEachIndexed { idx, freq ->
                val localT = t - idx * stepSec
                if (localT >= 0.0) {
                    val attack = (localT / 0.004).coerceAtMost(1.0)
                    val env = attack * exp(-localT * 11.5)
                    v += (sin(2.0 * PI * freq * localT) * 0.16 +
                        sin(2.0 * PI * freq * 2.0 * localT) * 0.05) * env
                }
            }
            out[i] = (v * 32767.0).toInt().coerceIn(-32767, 32767).toShort()
        }
        return out
    }
}

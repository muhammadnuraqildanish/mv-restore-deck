package io.mvrestore.mv_restore_deck

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.DocumentsContract
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.view.WindowCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.io.FileOutputStream

class MainActivity : FlutterActivity() {
    companion object {
        private const val CHANNEL = "io.mvrestore.mv_restore_deck/native"
        private const val REQ_POST_NOTIFICATIONS = 4041
    }

    private var nativeChannel: MethodChannel? = null
    private var pendingShortcut: String? = null
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        WindowCompat.setDecorFitsSystemWindows(window, false)
        super.onCreate(savedInstanceState)
        extractShortcut(intent)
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

        // Check whether root itself has VIDEO_TS files or a child VIDEO_TS folder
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

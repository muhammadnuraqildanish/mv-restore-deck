package io.mvrestore.mv_restore_deck

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.view.WindowCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    companion object {
        private const val CHANNEL = "io.mvrestore.mv_restore_deck/native"
        private const val REQ_POST_NOTIFICATIONS = 4041
    }

    private var nativeChannel: MethodChannel? = null
    private var pendingShortcut: String? = null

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
                else -> result.notImplemented()
            }
        }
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

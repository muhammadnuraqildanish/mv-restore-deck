package io.mvrestore.deck

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.util.concurrent.CopyOnWriteArraySet
import java.util.concurrent.Executors

/**
 * Bridge object passed into embedded Python so OAuth 2.0 PKCE and external
 * links launch directly in Android's system browser (Chrome / Custom Tabs).
 */
class AndroidUrlBridge(private val appContext: Context) {
    fun openExternalUrl(url: String): Boolean {
        return try {
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            appContext.startActivity(intent)
            true
        } catch (exc: Exception) {
            Log.e("MVRestoreDeck", "Failed to open external URL: $url", exc)
            false
        }
    }
}

/**
 * Foreground Service hosting the embedded CPython MV Restore Deck studio server.
 *
 * Keeping the server in a foreground service guarantees that Google OAuth
 * loopback callbacks and long-running Google Colab Public API job monitors
 * (plus auto-disconnect safety nets) stay alive while Chrome is in front or
 * when the phone screen locks.
 */
class StudioService : Service() {

    companion object {
        const val ACTION_START = "io.mvrestore.deck.ACTION_START"
        const val ACTION_STOP = "io.mvrestore.deck.ACTION_STOP"
        const val CHANNEL_ID = "mv_restore_studio"
        const val NOTIFICATION_ID = 2201
        private const val TAG = "MVRestoreDeckService"

        @Volatile
        var currentUrl: String? = null
            private set

        @Volatile
        var startupError: String? = null
            private set

        private val mainHandler = Handler(Looper.getMainLooper())
        private val listeners = CopyOnWriteArraySet<(String?, String?) -> Unit>()
        private val executor = Executors.newSingleThreadExecutor()

        fun addListener(listener: (url: String?, error: String?) -> Unit) {
            listeners.add(listener)
            val url = currentUrl
            val err = startupError
            if (url != null || err != null) {
                mainHandler.post { listener(url, err) }
            }
        }

        fun removeListener(listener: (url: String?, error: String?) -> Unit) {
            listeners.remove(listener)
        }

        private fun notifyListeners(url: String?, error: String?) {
            mainHandler.post {
                for (listener in listeners) {
                    listener(url, error)
                }
            }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        ensureNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            shutdownServerAndStop()
            return START_NOT_STICKY
        }

        val initialText = currentUrl?.let { "Studio ready · $it" }
            ?: getString(R.string.notif_text_starting)
        startForegroundCompat(buildNotification(initialText))

        if (currentUrl == null) {
            startupError = null
            executor.execute { bootEmbeddedStudio() }
        } else {
            notifyListeners(currentUrl, null)
        }

        return START_STICKY
    }

    private fun bootEmbeddedStudio() {
        try {
            if (!Python.isStarted()) {
                Python.start(AndroidPlatform(applicationContext))
            }
            val py = Python.getInstance()
            val bootstrap = py.getModule("android_bootstrap")

            val configDir = File(filesDir, "config").apply { mkdirs() }
            val stagingDir = File(cacheDir, "uploads").apply { mkdirs() }
            val downloadsBase = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS)
                ?: File(filesDir, "downloads")
            downloadsBase.mkdirs()

            val url = bootstrap.callAttr(
                "start_server",
                configDir.absolutePath,
                stagingDir.absolutePath,
                downloadsBase.absolutePath,
                7860,
                AndroidUrlBridge(applicationContext),
            ).toString()

            currentUrl = url
            startupError = null
            updateNotification("Studio ready · $url")
            notifyListeners(url, null)
        } catch (t: Throwable) {
            Log.e(TAG, "Failed to boot embedded Python studio", t)
            currentUrl = null
            startupError = t.message ?: t.toString()
            updateNotification("Boot error — tap to retry")
            notifyListeners(null, startupError)
        }
    }

    private fun shutdownServerAndStop() {
        executor.execute {
            try {
                if (Python.isStarted()) {
                    Python.getInstance().getModule("android_bootstrap").callAttr("stop_server")
                }
            } catch (t: Throwable) {
                Log.w(TAG, "Error stopping Python server", t)
            } finally {
                currentUrl = null
                startupError = null
                notifyListeners(null, null)
                mainHandler.post {
                    ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
                    stopSelf()
                }
            }
        }
    }

    private fun ensureNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                getString(R.string.notif_channel_name),
                NotificationManager.IMPORTANCE_LOW,
            ).apply {
                description = getString(R.string.notif_channel_desc)
                setShowBadge(false)
            }
            val nm = getSystemService(NotificationManager::class.java)
            nm?.createNotificationChannel(channel)
        }
    }

    private fun buildNotification(statusText: String): Notification {
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pendingFlags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val openPending = PendingIntent.getActivity(this, 100, openIntent, pendingFlags)

        val stopIntent = Intent(this, StudioService::class.java).apply {
            action = ACTION_STOP
        }
        val stopPending = PendingIntent.getService(this, 101, stopIntent, pendingFlags)

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_deck)
            .setContentTitle(getString(R.string.notif_title))
            .setContentText(statusText)
            .setOngoing(true)
            .setSilent(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setContentIntent(openPending)
            .addAction(0, getString(R.string.notif_action_open), openPending)
            .addAction(0, getString(R.string.notif_action_stop), stopPending)
            .build()
    }

    private fun startForegroundCompat(notification: Notification) {
        val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
        } else {
            0
        }
        ServiceCompat.startForeground(this, NOTIFICATION_ID, notification, type)
    }

    private fun updateNotification(statusText: String) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
        nm?.notify(NOTIFICATION_ID, buildNotification(statusText))
    }
}

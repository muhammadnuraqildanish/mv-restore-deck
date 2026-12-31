package io.mvrestore.deck

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import androidx.browser.customtabs.CustomTabColorSchemeParams
import androidx.browser.customtabs.CustomTabsIntent
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.util.concurrent.CopyOnWriteArraySet
import java.util.concurrent.Executors

/**
 * Bridge object passed into embedded Python so OAuth 2.0 PKCE and external links
 * launch inside a Material 3 themed Chrome Custom Tab (styled to match Titanium
 * or Silver Deck), falling back safely to the system default browser.
 */
class AndroidUrlBridge(private val appContext: Context) {
    fun openExternalUrl(url: String): Boolean {
        val uri = try {
            Uri.parse(url)
        } catch (exc: Exception) {
            Log.e("MVRestoreDeck", "Malformed URL: $url", exc)
            return false
        }

        val isSilver = StudioService.currentTheme.equals("silver", ignoreCase = true)
        val toolbarColor = Color.parseColor(if (isSilver) "#D9DFE7" else "#252B33")
        val navColor = Color.parseColor(if (isSilver) "#E6EBF1" else "#1C2128")

        try {
            val colorScheme = CustomTabColorSchemeParams.Builder()
                .setToolbarColor(toolbarColor)
                .setNavigationBarColor(navColor)
                .build()
            val customTabs = CustomTabsIntent.Builder()
                .setDefaultColorSchemeParams(colorScheme)
                .setColorScheme(
                    if (isSilver) CustomTabsIntent.COLOR_SCHEME_LIGHT
                    else CustomTabsIntent.COLOR_SCHEME_DARK
                )
                .setShowTitle(true)
                .setUrlBarHidingEnabled(true)
                .build()
            customTabs.intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            customTabs.launchUrl(appContext, uri)
            return true
        } catch (exc: Exception) {
            Log.w("MVRestoreDeck", "Custom Tabs unavailable, falling back to ACTION_VIEW", exc)
        }

        return try {
            val intent = Intent(Intent.ACTION_VIEW, uri).apply {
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
 * Keeps Google OAuth loopback callbacks, active Google Colab Public API monitors,
 * live notification progress bars, and AUTO_DISCONNECT safety nets alive while
 * Chrome Custom Tabs are open or when the device screen locks.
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

        @Volatile
        var currentTheme: String = "titanium"

        @Volatile
        private var activeInstance: StudioService? = null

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

        fun updateJobNotification(
            title: String,
            detail: String,
            running: Boolean,
            chunks: Int,
        ) {
            val svc = activeInstance ?: return
            mainHandler.post {
                val safeTitle = title.ifBlank { svc.getString(R.string.notif_title) }
                val safeDetail = when {
                    detail.isNotBlank() -> detail
                    running && chunks > 0 -> "Processing on Colab GPU · $chunks chunk(s) verified"
                    running -> "Colab GPU job running…"
                    else -> currentUrl?.let { "Studio ready · $it" }
                        ?: svc.getString(R.string.notif_text_starting)
                }
                svc.updateNotification(
                    title = safeTitle,
                    statusText = safeDetail,
                    showProgress = running,
                )
            }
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
        activeInstance = this
        ensureNotificationChannel()
    }

    override fun onDestroy() {
        if (activeInstance === this) {
            activeInstance = null
        }
        super.onDestroy()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            shutdownServerAndStop()
            return START_NOT_STICKY
        }

        val initialText = currentUrl?.let { "Studio ready · $it" }
            ?: getString(R.string.notif_text_starting)
        startForegroundCompat(
            buildNotification(
                title = getString(R.string.notif_title),
                statusText = initialText,
                showProgress = currentUrl == null,
            )
        )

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
            updateNotification(
                title = getString(R.string.notif_title),
                statusText = "Studio ready · $url",
                showProgress = false,
            )
            notifyListeners(url, null)
        } catch (t: Throwable) {
            Log.e(TAG, "Failed to boot embedded Python studio", t)
            currentUrl = null
            startupError = t.message ?: t.toString()
            updateNotification(
                title = getString(R.string.notif_title),
                statusText = "Boot error — tap to retry",
                showProgress = false,
            )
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

    private fun buildNotification(
        title: String,
        statusText: String,
        showProgress: Boolean,
    ): Notification {
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pendingFlags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val openPending = PendingIntent.getActivity(this, 100, openIntent, pendingFlags)

        val stopIntent = Intent(this, StudioService::class.java).apply {
            action = ACTION_STOP
        }
        val stopPending = PendingIntent.getService(this, 101, stopIntent, pendingFlags)

        val builder = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_deck)
            .setColor(Color.parseColor("#5EEAD4"))
            .setContentTitle(title)
            .setContentText(statusText)
            .setStyle(NotificationCompat.BigTextStyle().bigText(statusText))
            .setOngoing(true)
            .setSilent(true)
            .setOnlyAlertOnce(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setContentIntent(openPending)
            .addAction(0, getString(R.string.notif_action_open), openPending)
            .addAction(0, getString(R.string.notif_action_stop), stopPending)

        if (showProgress) {
            builder.setProgress(0, 0, true)
        } else {
            builder.setProgress(0, 0, false)
        }
        return builder.build()
    }

    private fun startForegroundCompat(notification: Notification) {
        val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
        } else {
            0
        }
        ServiceCompat.startForeground(this, NOTIFICATION_ID, notification, type)
    }

    private fun updateNotification(title: String, statusText: String, showProgress: Boolean) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
        nm?.notify(NOTIFICATION_ID, buildNotification(title, statusText, showProgress))
    }
}

package io.mvrestore.mv_restore_deck

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat

/**
 * Persistent Android Foreground Service (dataSync) keeping multi-hour Google Colab
 * restoration jobs, live log polling, and local 24 MB chunk transfers alive in background.
 */
class JobForegroundService : Service() {

    companion object {
        const val CHANNEL_ID = "mv_restore_deck_jobs"
        const val NOTIFICATION_ID = 3001
        const val ACTION_UPDATE = "io.mvrestore.mv_restore_deck.ACTION_UPDATE_JOB"
        const val ACTION_STOP = "io.mvrestore.mv_restore_deck.ACTION_STOP_JOB_NOTIFY"

        const val EXTRA_TITLE = "title"
        const val EXTRA_DETAIL = "detail"
        const val EXTRA_ONGOING = "ongoing"
        const val EXTRA_DONE_CHUNKS = "completedChunks"
        const val EXTRA_TOTAL_CHUNKS = "totalChunks"
        const val EXTRA_ACCELERATOR = "accelerator"

        fun update(
            context: Context,
            title: String,
            detail: String,
            ongoing: Boolean,
            completedChunks: Int,
            totalChunks: Int,
            accelerator: String
        ) {
            val intent = Intent(context, JobForegroundService::class.java).apply {
                action = ACTION_UPDATE
                putExtra(EXTRA_TITLE, title)
                putExtra(EXTRA_DETAIL, detail)
                putExtra(EXTRA_ONGOING, ongoing)
                putExtra(EXTRA_DONE_CHUNKS, completedChunks)
                putExtra(EXTRA_TOTAL_CHUNKS, totalChunks)
                putExtra(EXTRA_ACCELERATOR, accelerator)
            }
            if (ongoing && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun clear(context: Context) {
            val intent = Intent(context, JobForegroundService::class.java).apply {
                action = ACTION_STOP
            }
            context.startService(intent)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        ensureChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent == null || intent.action == ACTION_STOP) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }

        val title = intent.getStringExtra(EXTRA_TITLE) ?: "MV Restore Deck"
        val detail = intent.getStringExtra(EXTRA_DETAIL) ?: "Remote Colab job active"
        val ongoing = intent.getBooleanExtra(EXTRA_ONGOING, true)
        val done = intent.getIntExtra(EXTRA_DONE_CHUNKS, 0)
        val total = intent.getIntExtra(EXTRA_TOTAL_CHUNKS, 0)
        val acc = intent.getStringExtra(EXTRA_ACCELERATOR) ?: ""

        val notification = buildNotification(title, detail, ongoing, done, total, acc)
        if (ongoing) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                    NOTIFICATION_ID,
                    notification,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
                )
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
            return START_STICKY
        } else {
            stopForeground(STOP_FOREGROUND_DETACH)
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            nm.notify(NOTIFICATION_ID, notification)
            stopSelf()
            return START_NOT_STICKY
        }
    }

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            if (nm.getNotificationChannel(CHANNEL_ID) == null) {
                val ch = NotificationChannel(
                    CHANNEL_ID,
                    "Colab Restoration Jobs",
                    NotificationManager.IMPORTANCE_LOW
                ).apply {
                    description = "Live chunk progress and active GPU status for MV Restore Deck jobs."
                    setShowBadge(false)
                }
                nm.createNotificationChannel(ch)
            }
        }
    }

    private fun buildNotification(
        title: String,
        detail: String,
        ongoing: Boolean,
        done: Int,
        total: Int,
        accelerator: String
    ): Notification {
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra("mv_shortcut_action", "active_jobs")
        }
        val openPending = PendingIntent.getActivity(
            this,
            0,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val stopGpuIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra("mv_shortcut_action", "stop_all_gpus")
        }
        val stopPending = PendingIntent.getActivity(
            this,
            1,
            stopGpuIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val builder = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_aero_orb)
            .setContentTitle(if (accelerator.isNotEmpty()) "$title [$accelerator]" else title)
            .setContentText(detail)
            .setStyle(NotificationCompat.BigTextStyle().bigText(detail))
            .setOngoing(ongoing)
            .setOnlyAlertOnce(true)
            .setContentIntent(openPending)
            .setColor(0xFF0EA5E9.toInt())
            .addAction(0, "Open Console", openPending)

        if (ongoing) {
            builder.addAction(0, "Stop GPUs", stopPending)
            if (total > 0) {
                builder.setProgress(total, done.coerceIn(0, total), false)
            } else {
                builder.setProgress(0, 0, true)
            }
        }
        return builder.build()
    }
}

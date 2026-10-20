package com.rose.assistant.rose_app

import ai.picovoice.porcupine.PorcupineException
import ai.picovoice.porcupine.PorcupineManager
import ai.picovoice.porcupine.PorcupineManagerCallback
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import androidx.core.app.NotificationCompat

/**
 * ROSE Wake-Word Detection Service
 *
 * Runs as an Android ForegroundService with `foregroundServiceType=microphone` so
 * the Porcupine engine can capture audio 24/7 (including with screen off or on the
 * lock screen).
 *
 * When "Hey Rose" is detected:
 *   1. A short WakeLock is acquired so the display wakes up.
 *   2. MainActivity is launched with FLAG_ACTIVITY_NEW_TASK + FLAG_ACTIVITY_CLEAR_TOP
 *      and an extra `rose_wake_word=true` that triggers the voice-call screen.
 *
 * Lifecycle:
 *   Flutter calls `startService(WakeWordService)` once after the user grants
 *   RECORD_AUDIO. The service then runs indefinitely (START_STICKY) and only
 *   stops when Flutter calls `stopService`.
 *
 * Porcupine key:
 *   Place your Picovoice AccessKey in `local.properties` as:
 *     PICOVOICE_ACCESS_KEY=<your-key>
 *   and reference it via BuildConfig (see build.gradle.kts) OR store it in
 *   SharedPreferences set from Flutter for a zero-rebuild rotation.
 */
class WakeWordService : Service() {

    private val TAG = "RoseWakeWord"
    private val CHANNEL_ID = "rose_wake_word_channel"
    private val NOTIFICATION_ID = 7001

    private var porcupineManager: PorcupineManager? = null
    private var wakeLock: PowerManager.WakeLock? = null

    // ─── Porcupine callback ───────────────────────────────────────────────────
    private val wakeCallback = PorcupineManagerCallback { keywordIndex ->
        if (keywordIndex == 0) {
            Log.i(TAG, "\"Hey Rose\" detected — launching voice screen")
            onWakeWordDetected()
        }
    }

    // ─── Lifecycle ────────────────────────────────────────────────────────────
    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        startForeground(NOTIFICATION_ID, buildNotification())
        initPorcupine()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Restart automatically if the OS kills us for memory.
        return START_STICKY
    }

    override fun onDestroy() {
        super.onDestroy()
        releasePorcupine()
        wakeLock?.release()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    // ─── Porcupine init ───────────────────────────────────────────────────────
    private fun initPorcupine() {
        val prefs = getSharedPreferences("RosePrefs", Context.MODE_PRIVATE)
        val accessKey = prefs.getString("picovoice_access_key", "") ?: ""

        if (accessKey.isBlank()) {
            Log.w(TAG, "Picovoice access key not set — wake-word disabled. " +
                    "Call 'setPicovoiceKey' from Flutter to configure.")
            stopSelf()
            return
        }

        try {
            porcupineManager = PorcupineManager.Builder()
                .setAccessKey(accessKey)
                // Built-in "Hey Siri" style keyword — use Porcupine's built-in
                // or drop a custom .ppn file in assets/wakeword/hey_rose.ppn.
                // Built-in options: "hey barista", "hey google", "ok google", etc.
                // For "Hey Rose" you must train a custom model at console.picovoice.ai.
                .setKeywordPath("wakeword/hey_rose_android.ppn")
                .setSensitivity(0.6f)   // 0 = fewer false positives, 1 = never misses
                .build(applicationContext, wakeCallback)

            porcupineManager?.start()
            Log.i(TAG, "Porcupine started — listening for \"Hey Rose\"")
        } catch (e: PorcupineException) {
            Log.e(TAG, "Porcupine init failed: ${e.message}")
            stopSelf()
        } catch (e: Exception) {
            Log.e(TAG, "Unexpected error starting Porcupine: ${e.message}")
            stopSelf()
        }
    }

    private fun releasePorcupine() {
        try {
            porcupineManager?.stop()
            porcupineManager?.delete()
        } catch (e: Exception) {
            Log.w(TAG, "Error releasing Porcupine: ${e.message}")
        }
        porcupineManager = null
    }

    // ─── Wake-word action ─────────────────────────────────────────────────────
    private fun onWakeWordDetected() {
        // 1. Acquire a short WakeLock so the screen turns on.
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock?.release()
        wakeLock = pm.newWakeLock(
            PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP,
            "rose:wakeword"
        ).also { it.acquire(5_000L) }   // auto-release after 5 s

        // 2. Launch MainActivity (which hosts Flutter) with the wake-word flag.
        //    MainActivity passes this intent extra to Flutter via onNewIntent.
        val intent = Intent(this, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)
            addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
            putExtra("rose_wake_word", true)
            // Tell Android to show this over the lock screen.
            putExtra("show_over_lock_screen", true)
        }
        startActivity(intent)
    }

    // ─── Notification helpers ──────────────────────────────────────────────────
    private fun createNotificationChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            "ROSE Wake-Word",
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = "Keeps ROSE listening for \"Hey Rose\""
            setSound(null, null)
            enableLights(false)
            enableVibration(false)
        }
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(channel)
    }

    private fun buildNotification(): Notification {
        val tapIntent = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("ROSE is listening")
            .setContentText("Say \"Hey Rose\" to start")
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setOngoing(true)
            .setSilent(true)
            .setContentIntent(tapIntent)
            .build()
    }

    companion object {
        /** Called from MainActivity to store the Picovoice key before starting the service. */
        fun setAccessKey(context: Context, key: String) {
            context.getSharedPreferences("RosePrefs", Context.MODE_PRIVATE)
                .edit()
                .putString("picovoice_access_key", key)
                .apply()
        }
    }
}

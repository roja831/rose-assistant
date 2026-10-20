package com.rose.assistant.rose_app

import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import io.flutter.plugin.common.EventChannel

class RoseNotificationListenerService : NotificationListenerService() {
    private val TAG = "RoseNotificationListener"

    /**
     * Package names that ROSE monitors for auto-logging.
     * Only SMS/messaging apps and email apps are watched.
     * The user can expand this list in settings.
     */
    private val MONITORED_PACKAGES = setOf(
        // Default SMS / Messages apps
        "com.google.android.apps.messaging",   // Google Messages
        "com.android.mms",                      // AOSP Messages
        "com.samsung.android.messaging",        // Samsung Messages
        "com.oneplus.mms",                      // OnePlus Messages
        "com.miui.sms",                         // Xiaomi Messages
        "com.realme.messaging",                 // Realme Messages
        // Email
        "com.google.android.gm",               // Gmail
        "com.microsoft.office.outlook",         // Outlook
        "com.yahoo.mobile.client.android.mail", // Yahoo Mail
        "org.thoughtcrime.securesms",           // Signal (SMS fallback)
    )

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        sbn ?: return

        val packageName = sbn.packageName

        // ── Filter: only watch SMS & email apps ──────────────────────────────
        if (!MONITORED_PACKAGES.contains(packageName)) return

        try {
            val extras = sbn.notification.extras
            val title = extras.getCharSequence("android.title")?.toString() ?: ""
            val text = extras.getCharSequence("android.text")?.toString() ?: ""
            val timestamp = sbn.postTime

            // Extract sender ID from title (bank SMS sender is often the title)
            val sender = title.trim()

            Log.d(TAG, "Monitored notification from $packageName: $title / ${text.take(60)}")

            val app = getAppAlias(packageName)
            val event = NotificationEvent(packageName, title, text, timestamp, app, sender)

            NotificationStore.add(event)
            NotificationStore.lastNotification = event

            // Push to Flutter when the EventChannel is listening.
            NotificationStore.pushToFlutter(event)
        } catch (e: Exception) {
            Log.e(TAG, "Error processing notification: ${e.message}")
        }
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification?) {
        sbn ?: return
        // Only log for monitored packages
        if (MONITORED_PACKAGES.contains(sbn.packageName)) {
            Log.d(TAG, "Notification removed: ${sbn.packageName}")
        }
    }

    private fun getAppAlias(packageName: String): String {
        return when (packageName) {
            "com.google.android.gm", "com.android.email",
            "com.yahoo.mobile.client.android.mail",
            "com.microsoft.office.outlook" -> "gmail"
            "com.whatsapp" -> "whatsapp"
            "com.google.android.apps.messaging", "com.android.mms",
            "com.samsung.android.messaging", "com.oneplus.mms",
            "com.miui.sms", "com.realme.messaging",
            "org.thoughtcrime.securesms" -> "sms"
            else -> packageName.substringAfterLast(".")
        }
    }
}

data class NotificationEvent(
    val packageName: String,
    val title: String,
    val text: String,
    val timestamp: Long,
    val app: String = "",
    val sender: String = "",    // SMS sender ID (e.g. HDFCBK, AD-SBIPSG)
)

object NotificationStore {
    private val _notifications = mutableListOf<NotificationEvent>()
    val notifications: List<NotificationEvent> get() = _notifications.toList()

    var lastNotification: NotificationEvent? = null

    /** Live bridge to Flutter's EventChannel (set by MainActivity when the
     *  proactive notification stream is listening). Null when no Dart listener
     *  is active. */
    var eventSink: EventChannel.EventSink? = null

    fun add(event: NotificationEvent) {
        _notifications.add(0, event)
        if (_notifications.size > 100) {
            _notifications.removeAt(_notifications.lastIndex)
        }
    }

    fun pushToFlutter(event: NotificationEvent) {
        try {
            eventSink?.success(
                mapOf(
                    "packageName" to event.packageName,
                    "title" to event.title,
                    "text" to event.text,
                    "timestamp" to event.timestamp,
                    "app" to event.app,
                    "sender" to event.sender,
                )
            )
        } catch (e: Exception) {
            Log.e("NotificationStore", "Failed to push to Flutter: ${e.message}")
        }
    }

    fun clear() {
        _notifications.clear()
    }
}


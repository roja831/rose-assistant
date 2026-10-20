package com.rose.assistant.rose_app

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.MediaStore
import android.provider.Settings
import android.util.Log

/**
 * RoseAppControlHelper
 *
 * Handles OS-level app control commands dispatched by the backend as structured
 * JSON tool-calls. The backend (LLM) produces output like:
 *
 *   { "action": "open_app",       "app": "youtube"                              }
 *   { "action": "search_play",    "app": "youtube", "query": "Believer Imagine" }
 *   { "action": "open_settings"                                                  }
 *   { "action": "open_url",       "url": "https://..."                          }
 *
 * Flutter passes these via the `rose/appcontrol` MethodChannel → here.
 *
 * App-to-package mapping covers the most common Indian + global apps.
 * Unknown app names fall back to a Play Store search.
 */
object RoseAppControlHelper {

    private val TAG = "RoseAppControl"

    // ── Well-known package names ───────────────────────────────────────────────
    private val APP_PACKAGES = mapOf(
        "youtube"        to "com.google.android.youtube",
        "youtube music"  to "com.google.android.apps.youtube.music",
        "spotify"        to "com.spotify.music",
        "whatsapp"       to "com.whatsapp",
        "instagram"      to "com.instagram.android",
        "twitter"        to "com.twitter.android",
        "x"              to "com.twitter.android",
        "facebook"       to "com.facebook.katana",
        "messenger"      to "com.facebook.orca",
        "telegram"       to "org.telegram.messenger",
        "gmail"          to "com.google.android.gm",
        "chrome"         to "com.android.chrome",
        "maps"           to "com.google.android.apps.maps",
        "google maps"    to "com.google.android.apps.maps",
        "phone"          to "com.google.android.dialer",
        "dialer"         to "com.google.android.dialer",
        "camera"         to "com.android.camera2",
        "calculator"     to "com.google.android.calculator",
        "calendar"       to "com.google.android.calendar",
        "settings"       to "com.android.settings",
        "files"          to "com.google.android.apps.nbu.files",
        "play store"     to "com.android.vending",
        "netflix"        to "com.netflix.mediaclient",
        "amazon prime"   to "com.amazon.avod.thirdpartyclient",
        "hotstar"        to "in.startv.hotstar",
        "disney"         to "in.startv.hotstar",
        "swiggy"         to "in.swiggy.android",
        "zomato"         to "app.zomato",
        "phonepay"       to "com.phonepe.app",
        "gpay"           to "com.google.android.apps.nbu.paisa.user",
        "google pay"     to "com.google.android.apps.nbu.paisa.user",
        "paytm"          to "net.one97.paytm",
        "amazon"         to "in.amazon.mShop.android.shopping",
        "flipkart"       to "com.flipkart.android",
        "ola"            to "com.olacabs.customer",
        "uber"           to "com.ubercab",
        "zoom"           to "us.zoom.videomeetings",
        "meet"           to "com.google.android.apps.meetings",
        "google meet"    to "com.google.android.apps.meetings",
        "clock"          to "com.google.android.deskclock",
        "contacts"       to "com.google.android.contacts",
        "messages"       to "com.google.android.apps.messaging",
    )

    // ── Dispatch ───────────────────────────────────────────────────────────────

    /**
     * Execute an app-control action from a backend tool-call map.
     *
     * @param context  Activity or Application context.
     * @param params   Map decoded from the backend JSON tool-call.
     * @return A short string describing what was done (sent back to the LLM).
     */
    fun dispatch(context: Context, params: Map<String, Any?>): String {
        return when (val action = params["action"]?.toString()?.lowercase()) {
            "open_app"     -> openApp(context, params["app"]?.toString() ?: "")
            "search_play"  -> searchPlay(context,
                                         params["app"]?.toString() ?: "",
                                         params["query"]?.toString() ?: "")
            "open_url"     -> openUrl(context, params["url"]?.toString() ?: "")
            "open_settings"-> openSettings(context, params["setting"]?.toString())
            "share_text"   -> shareText(context,
                                        params["text"]?.toString() ?: "",
                                        params["app"]?.toString())
            else           -> "Unknown app control action: $action"
        }
    }

    // ── Actions ───────────────────────────────────────────────────────────────

    /** Launch an app by name or package. Falls back to Play Store search. */
    fun openApp(context: Context, appName: String): String {
        val pkg = resolvePackage(appName)
        val pm = context.packageManager

        // Try direct launch intent
        val launchIntent = pkg?.let { pm.getLaunchIntentForPackage(it) }
        if (launchIntent != null) {
            launchIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(launchIntent)
            Log.i(TAG, "Opened $appName ($pkg)")
            return "Opened $appName. What would you like to do?"
        }

        // App not installed → search on Play Store
        Log.w(TAG, "App '$appName' not installed — opening Play Store search")
        val playIntent = Intent(Intent.ACTION_VIEW,
            Uri.parse("market://search?q=$appName")).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        return try {
            context.startActivity(playIntent)
            "$appName is not installed. Opening Play Store to find it."
        } catch (_: Exception) {
            "Could not find or open $appName."
        }
    }

    /**
     * Search & play content inside an app.
     * YouTube: uses deep link + ACTION_SEARCH. Spotify: uses media intent.
     */
    fun searchPlay(context: Context, appName: String, query: String): String {
        val lowerApp = appName.lowercase()
        val intent: Intent? = when {
            lowerApp.contains("youtube") -> youtubeSearchIntent(query)
            lowerApp.contains("spotify") -> spotifySearchIntent(query)
            else -> genericMediaIntent(query)
        }

        return if (intent != null) {
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            try {
                context.startActivity(intent)
                "Searching for \"$query\" on $appName."
            } catch (_: Exception) {
                // Fallback to opening the app, then tell LLM to instruct user.
                openApp(context, appName)
                "Opened $appName. Please search for \"$query\" manually."
            }
        } else {
            openApp(context, appName)
        }
    }

    fun openUrl(context: Context, url: String): String {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        return try {
            context.startActivity(intent)
            "Opened $url in browser."
        } catch (_: Exception) {
            "Could not open URL: $url"
        }
    }

    fun openSettings(context: Context, setting: String?): String {
        val action = when (setting?.lowercase()) {
            "wifi", "network"    -> Settings.ACTION_WIFI_SETTINGS
            "bluetooth"          -> Settings.ACTION_BLUETOOTH_SETTINGS
            "location", "gps"    -> Settings.ACTION_LOCATION_SOURCE_SETTINGS
            "notifications"      -> Settings.ACTION_APP_NOTIFICATION_SETTINGS
            "battery"            -> Settings.ACTION_BATTERY_SAVER_SETTINGS
            "display", "screen"  -> Settings.ACTION_DISPLAY_SETTINGS
            "sound", "volume"    -> Settings.ACTION_SOUND_SETTINGS
            "storage"            -> Settings.ACTION_INTERNAL_STORAGE_SETTINGS
            "accessibility"      -> Settings.ACTION_ACCESSIBILITY_SETTINGS
            else                 -> Settings.ACTION_SETTINGS
        }
        val intent = Intent(action).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
        return try {
            context.startActivity(intent)
            "Opened ${setting ?: "device"} settings."
        } catch (_: Exception) {
            "Could not open settings."
        }
    }

    fun shareText(context: Context, text: String, appName: String?): String {
        val pkg = appName?.let { resolvePackage(it) }
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, text)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            if (pkg != null) setPackage(pkg)
        }
        return try {
            context.startActivity(Intent.createChooser(intent, "Share via").apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            })
            "Sharing text."
        } catch (_: Exception) {
            "Could not share text."
        }
    }

    // ── Helpers ───────────────────────────────────────────────────────────────

    private fun resolvePackage(appName: String): String? {
        val lower = appName.lowercase().trim()
        return APP_PACKAGES[lower]
            ?: APP_PACKAGES.entries.firstOrNull { (k, _) -> lower.contains(k) }?.value
    }

    private fun youtubeSearchIntent(query: String) =
        Intent(Intent.ACTION_SEARCH).apply {
            setPackage("com.google.android.youtube")
            putExtra("query", query)
        }

    private fun spotifySearchIntent(query: String) =
        Intent(Intent.ACTION_VIEW, Uri.parse("spotify:search:${Uri.encode(query)}"))

    private fun genericMediaIntent(query: String) =
        Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH).apply {
            putExtra(MediaStore.EXTRA_MEDIA_FOCUS, "vnd.android.cursor.item/*")
            putExtra(MediaStore.EXTRA_MEDIA_TITLE, query)
            putExtra("query", query)
        }
}

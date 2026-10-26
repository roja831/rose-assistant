package com.rose.assistant.rose_app

import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.provider.Settings
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val AUDIO_CHANNEL       = "rose/audio"
    private val NOTIFICATION_CHANNEL = "rose/notifications"
    private val WAKEWORD_CHANNEL    = "rose/wakeword"
    private val APP_CONTROL_CHANNEL = "rose/appcontrol"
    private val CAMERA_CHANNEL      = "rose/camera"

    // Forwarded to Flutter when this activity is (re)launched by WakeWordService.
    private var pendingWakeWord = false
    private var wakeWordEventSink: EventChannel.EventSink? = null

    // Streaming engines
    private var audioEngine: VoiceCallAudioEngine? = null
    private var cameraManager: CameraVisionManager? = null

    private var audioEventSink: EventChannel.EventSink? = null
    private var cameraEventSink: EventChannel.EventSink? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        // Check for a wake-word launch before Flutter is ready.
        pendingWakeWord = intent?.getBooleanExtra("rose_wake_word", false) == true

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, AUDIO_CHANNEL)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "setSpeakerphone" -> {
                        val enabled = call.argument<Boolean>("enabled") ?: false
                        try {
                            val audioManager =
                                getSystemService(Context.AUDIO_SERVICE) as AudioManager
                            audioManager.mode = AudioManager.MODE_IN_COMMUNICATION
                            audioManager.isSpeakerphoneOn = enabled
                            result.success(null)
                        } catch (e: Exception) {
                            result.error("AUDIO_ERROR", e.message, null)
                        }
                    }
                    "releaseCallMode" -> {
                        try {
                            val audioManager =
                                getSystemService(Context.AUDIO_SERVICE) as AudioManager
                            audioManager.isSpeakerphoneOn = false
                            audioManager.mode = AudioManager.MODE_NORMAL
                            audioManager.isWiredHeadsetOn = false
                            result.success(null)
                        } catch (e: Exception) {
                            result.error("AUDIO_ERROR", e.message, null)
                        }
                    }
                    "isNotificationListenerEnabled" -> {
                        val enabled = Settings.Secure.getString(
                            contentResolver,
                            "enabled_notification_listeners"
                        )?.contains(packageName) ?: false
                        result.success(enabled)
                    }
                    "openNotificationAccessSettings" -> {
                        try {
                            val intent = android.content.Intent(
                                "android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS"
                            )
                            intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                            startActivity(intent)
                            result.success(true)
                        } catch (e: Exception) {
                            result.error("SETTINGS_ERROR", e.message, null)
                        }
                    }
                    "sendSms" -> {
                        // Fully automatic SMS via native SmsManager (no user tap).
                        // Requires SEND_SMS runtime permission.
                        val phone = call.argument<String>("phone")
                        val message = call.argument<String>("message")
                        if (phone == null || message == null) {
                            result.error("SMS_ERROR", "phone and message required", null)
                        } else {
                            try {
                                val smsManager = android.telephony.SmsManager.getDefault()
                                smsManager.sendTextMessage(phone, null, message, null, null)
                                result.success(true)
                            } catch (e: SecurityException) {
                                result.error("SMS_PERMISSION", "SEND_SMS permission not granted", null)
                            } catch (e: Exception) {
                                result.error("SMS_ERROR", e.message, null)
                            }
                        }
                    }
                    "openAccessibilitySettings" -> {
                        try {
                            val intent = android.content.Intent(
                                android.provider.Settings.ACTION_ACCESSIBILITY_SETTINGS
                            )
                            intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                            startActivity(intent)
                            result.success(true)
                        } catch (e: Exception) {
                            result.error("A11Y_OPEN_ERROR", e.message, null)
                        }
                    }
                    "isAccessibilityEnabled" -> {
                        try {
                            val enabled = Settings.Secure.getString(
                                contentResolver,
                                "enabled_accessibility_services"
                            ).orEmpty().split(':').any { it.contains(packageName) }
                            result.success(enabled)
                        } catch (e: Exception) {
                            result.error("A11Y_CHECK_ERROR", e.message, null)
                        }
                    }
                    "armAccessibilityForSend" -> {
                        // Flutter calls this right before opening the WhatsApp
                        // deep link; the accessibility service taps Send once
                        // the pre-filled compose screen appears.
                        try {
                            (RoseAccessibilityService.lastInstance as? RoseAccessibilityController)?.armForSend()
                            result.success(true)
                        } catch (e: Exception) {
                            result.error("A11Y_ERROR", e.message, null)
                        }
                    }
                    "armAccessibilityForCall" -> {
                        // Flutter calls this right before opening a WhatsApp chat
                        // for a voice/video call; the accessibility service taps
                        // the call button once the chat header appears.
                        try {
                            val video = call.argument<Boolean>("video") ?: false
                            (RoseAccessibilityService.lastInstance as? RoseAccessibilityController)?.armForCall(video)
                            result.success(true)
                        } catch (e: Exception) {
                            result.error("A11Y_ERROR", e.message, null)
                        }
                    }
                    "makeWhatsAppCall" -> {
                        val phone = call.argument<String>("phone")
                        val video = call.argument<Boolean>("video") ?: false
                        if (phone.isNullOrBlank()) {
                            result.error("CALL_ERROR", "phone required", null)
                        } else {
                            var launchedDirect = false
                            try {
                                val cleanDigits = phone.replace(Regex("[^0-9]"), "")
                                val targetPhone = if (cleanDigits.length >= 10) cleanDigits.takeLast(10) else cleanDigits
                                val resolver = contentResolver
                                val uri = android.provider.ContactsContract.Data.CONTENT_URI
                                val mime = if (video) "vnd.android.cursor.item/vnd.com.whatsapp.video.call" else "vnd.android.cursor.item/vnd.com.whatsapp.voip.call"
                                val projection = arrayOf(android.provider.ContactsContract.Data._ID)
                                val selection = "${android.provider.ContactsContract.Data.MIMETYPE} = ? AND ${android.provider.ContactsContract.Data.DATA1} LIKE ?"
                                val selectionArgs = arrayOf(mime, "%$targetPhone%")
                                resolver.query(uri, projection, selection, selectionArgs, null)?.use { cursor ->
                                    if (cursor.moveToFirst()) {
                                        val idIndex = cursor.getColumnIndex(android.provider.ContactsContract.Data._ID)
                                        val dataId = cursor.getLong(idIndex)
                                        val dataUri = android.net.Uri.parse("content://com.android.contacts/data/$dataId")
                                        val intent = Intent().apply {
                                            action = Intent.ACTION_VIEW
                                            setDataAndType(dataUri, mime)
                                            setPackage("com.whatsapp")
                                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                                        }
                                        startActivity(intent)
                                        launchedDirect = true
                                        result.success(true)
                                    }
                                }
                            } catch (e: Exception) {
                                android.util.Log.w("MainActivity", "Direct WhatsApp VoIP query failed: ${e.message}")
                            }
                            if (!launchedDirect) {
                                // Arm accessibility service for auto-tap fallback
                                (RoseAccessibilityService.lastInstance as? RoseAccessibilityController)?.armForCall(video)
                                result.success(false)
                            }
                        }
                    }
                    "sendWhatsAppVoiceNote" -> {
                        // Speak the text into a real audio file and hand it to
                        // WhatsApp as an audio attachment (with the accessibility
                        // service armed by the Dart layer to tap Send).
                        val phone = call.argument<String>("phone")
                        val ttsText = call.argument<String>("tts_text")
                        val contactName = call.argument<String>("contact_name")
                        if (phone.isNullOrBlank() || ttsText.isNullOrBlank()) {
                            result.success(
                                mapOf(
                                    "success" to false,
                                    "error" to "phone and tts_text are required"
                                )
                            )
                        } else {
                            RoseVoiceNote.send(this, phone, ttsText, contactName) { error ->
                                if (error == null) {
                                    result.success(mapOf("success" to true))
                                } else {
                                    result.success(mapOf("success" to false, "error" to error))
                                }
                            }
                        }
                    }
                    "startAudioStream" -> {
                        if (audioEngine == null) {
                            audioEngine = VoiceCallAudioEngine(this)
                        }
                        if (audioEngine?.prepare() == true) {
                            audioEngine?.start { pcmChunk ->
                                runOnUiThread {
                                    audioEventSink?.success(pcmChunk)
                                }
                            }
                            result.success(true)
                        } else {
                            result.error("AUDIO_ENGINE", "Failed to prepare AudioEngine", null)
                        }
                    }
                    "stopAudioStream" -> {
                        audioEngine?.release()
                        audioEngine = null
                        result.success(true)
                    }
                    "makeCall" -> {
                        // Fully automatic phone call via ACTION_CALL (no confirm dialog).
                        // Requires CALL_PHONE runtime permission. Prepend +91 for normal calls in India.
                        val phone = call.argument<String>("phone")
                        if (phone == null) {
                            result.error("CALL_ERROR", "phone required", null)
                        } else {
                            try {
                                val digits = phone.replace(Regex("\\D"), "")
                                val dialPhone = when {
                                    digits.length == 10 -> "+91$digits"
                                    digits.length == 11 && digits.startsWith("0") -> "+91" + digits.substring(1)
                                    digits.length == 12 && digits.startsWith("91") -> "+$digits"
                                    phone.startsWith("+") -> "+$digits"
                                    else -> if (digits.length >= 10) "+91$digits" else if (digits.isNotEmpty()) "+$digits" else phone
                                }
                                val intent = android.content.Intent(
                                    android.content.Intent.ACTION_CALL,
                                    android.net.Uri.parse("tel:$dialPhone")
                                )
                                intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                                startActivity(intent)
                                result.success(true)
                            } catch (e: SecurityException) {
                                result.error("CALL_PERMISSION", "CALL_PHONE permission not granted", null)
                            } catch (e: Exception) {
                                result.error("CALL_ERROR", e.message, null)
                            }
                        }
                    }
                    "getLastNotification" -> {
                        val last = NotificationStore.lastNotification
                        if (last != null) {
                            result.success(mapOf(
                                "packageName" to last.packageName,
                                "title" to last.title,
                                "text" to last.text,
                                "timestamp" to last.timestamp,
                                "app" to last.app
                            ))
                        } else {
                            result.success(null)
                        }
                    }
                    "getAllNotifications" -> {
                        val notifications = NotificationStore.notifications.map { n ->
                            mapOf(
                                "packageName" to n.packageName,
                                "title" to n.title,
                                "text" to n.text,
                                "timestamp" to n.timestamp,
                                "app" to n.app
                            )
                        }
                        result.success(notifications)
                    }
                    "setDrivingMode" -> {
                        val active = call.argument<Boolean>("active") ?: false
                        val autoReply = call.argument<String>("auto_reply")
                        
                        val prefs = getSharedPreferences("RosePrefs", Context.MODE_PRIVATE)
                        with (prefs.edit()) {
                            putBoolean("driving_mode_active", active)
                            if (autoReply != null) {
                                putString("driving_mode_reply", autoReply)
                            }
                            apply()
                        }
                        result.success(true)
                    }
                    "setBusyMode" -> {
                        val active = call.argument<Boolean>("active") ?: false
                        val autoReply = call.argument<String>("auto_reply")
                        val activity = call.argument<String>("activity") ?: "busy"

                        val prefs = getSharedPreferences("RosePrefs", Context.MODE_PRIVATE)
                        with (prefs.edit()) {
                            putBoolean("busy_mode_active", active)
                            putString("busy_mode_activity", activity)
                            if (autoReply != null) {
                                putString("busy_mode_reply", autoReply)
                            }
                            apply()
                        }
                        result.success(true)
                    }
                    "interceptCallAndReply" -> {
                        // This can be triggered manually from Flutter, but usually
                        // the RoseCallReceiver will handle it automatically.
                        val autoReply = call.argument<String>("auto_reply")
                        RoseCallReceiver.triggerAutoAnswer(this, autoReply ?: "I am driving.")
                        result.success(true)
                    }
                    else -> result.notImplemented()
                }
            }

        // ── Gallery MediaStore Channel (queries ALL photos in phone gallery) ─────
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "rose/gallery")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "getAllPhoneGalleryPhotos" -> {
                        try {
                            val photoPaths = mutableListOf<String>()
                            val projection = arrayOf(
                                android.provider.MediaStore.Images.Media._ID,
                                android.provider.MediaStore.Images.Media.DATA
                            )
                            val cursor = contentResolver.query(
                                android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                                projection,
                                null,
                                null,
                                "${android.provider.MediaStore.Images.Media.DATE_ADDED} DESC"
                            )
                            cursor?.use { c ->
                                val dataIndex = c.getColumnIndex(android.provider.MediaStore.Images.Media.DATA)
                                while (c.moveToNext()) {
                                    if (dataIndex != -1) {
                                        val path = c.getString(dataIndex)
                                        if (!path.isNullOrBlank() && java.io.File(path).exists()) {
                                            photoPaths.add(path)
                                        }
                                    }
                                }
                            }
                            result.success(photoPaths)
                        } catch (e: Exception) {
                            result.error("GALLERY_ERROR", e.message, null)
                        }
                    }
                    else -> result.notImplemented()
                }
            }

        // ── Wake-Word Service Channel ──────────────────────────────────────────
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, WAKEWORD_CHANNEL)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "startWakeWord" -> {
                        val key = call.argument<String>("picovoice_key")
                        if (!key.isNullOrBlank()) WakeWordService.setAccessKey(this, key)
                        try {
                            val svcIntent = Intent(this, WakeWordService::class.java)
                            startForegroundService(svcIntent)
                            result.success(true)
                        } catch (e: Exception) {
                            result.error("WW_START", e.message, null)
                        }
                    }
                    "stopWakeWord" -> {
                        try {
                            stopService(Intent(this, WakeWordService::class.java))
                            result.success(true)
                        } catch (e: Exception) {
                            result.error("WW_STOP", e.message, null)
                        }
                    }
                    "setPicovoiceKey" -> {
                        val key = call.argument<String>("key") ?: ""
                        WakeWordService.setAccessKey(this, key)
                        result.success(true)
                    }
                    else -> result.notImplemented()
                }
            }

        // ── App Control Channel ────────────────────────────────────────────────
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, APP_CONTROL_CHANNEL)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "dispatch" -> {
                        @Suppress("UNCHECKED_CAST")
                        val params = (call.arguments as? Map<String, Any?>) ?: emptyMap()
                        val reply = RoseAppControlHelper.dispatch(this, params)
                        result.success(reply)
                    }
                    "openApp" -> {
                        val appName = call.argument<String>("app") ?: ""
                        result.success(RoseAppControlHelper.openApp(this, appName))
                    }
                    "searchPlay" -> {
                        val app = call.argument<String>("app") ?: ""
                        val query = call.argument<String>("query") ?: ""
                        result.success(RoseAppControlHelper.searchPlay(this, app, query))
                    }
                    else -> result.notImplemented()
                }
            }

        // ── Camera / OCR Channel ───────────────────────────────────────────────
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, CAMERA_CHANNEL)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    // Quick OCR from a file path (used when user picks from gallery)
                    "ocrFromPath" -> {
                        val path = call.argument<String>("path")
                        if (path == null) {
                            result.error("OCR_ERROR", "path is required", null)
                            return@setMethodCallHandler
                        }
                        val bitmap = android.graphics.BitmapFactory.decodeFile(path)
                        if (bitmap == null) {
                            result.error("OCR_ERROR", "Could not decode image at $path", null)
                            return@setMethodCallHandler
                        }
                        BillOcrHelper.recognize(bitmap) { ocrResult ->
                            if (ocrResult == null) {
                                result.error("OCR_FAILED", "ML Kit returned no result", null)
                            } else {
                                result.success(mapOf(
                                    "raw_text"       to ocrResult.rawText,
                                    "merchant"       to ocrResult.fields.merchantName,
                                    "total_amount"   to ocrResult.fields.totalAmount,
                                    "due_date"       to ocrResult.fields.dueDate,
                                    "account_number" to ocrResult.fields.accountNumber,
                                ))
                            }
                        }
                    }
                    "startCameraStream" -> {
                        if (cameraManager == null) {
                            cameraManager = CameraVisionManager(
                                context = this,
                                lifecycleOwner = this,
                                onFrame = { base64 ->
                                    runOnUiThread {
                                        cameraEventSink?.success(base64)
                                    }
                                }
                            )
                        }
                        cameraManager?.startLiveVision(null) // Headless mode
                        result.success(true)
                    }
                    "captureSnapshot" -> {
                        cameraManager?.captureSnapshotBase64 { base64 ->
                            runOnUiThread {
                                if (base64 != null) {
                                    result.success(base64)
                                } else {
                                    result.error("CAMERA", "Failed to capture snapshot", null)
                                }
                            }
                        }
                    }
                    "stopCameraStream" -> {
                        cameraManager?.release()
                        cameraManager = null
                        result.success(true)
                    }
                    else -> result.notImplemented()
                }
            }

        // ── Wake-Word Event Channel (fires when WakeWordService detects keyword) ─
        EventChannel(flutterEngine.dartExecutor.binaryMessenger, "rose/wakeword_events")
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
                    wakeWordEventSink = events
                    // If the activity was launched by a wake-word before Flutter
                    // was ready, deliver the event now.
                    if (pendingWakeWord) {
                        events?.success(mapOf("event" to "wake_word_detected"))
                        pendingWakeWord = false
                    }
                }
                override fun onCancel(arguments: Any?) { wakeWordEventSink = null }
            })

        EventChannel(flutterEngine.dartExecutor.binaryMessenger, NOTIFICATION_CHANNEL)
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
                    NotificationStore.eventSink = events
                }
                override fun onCancel(arguments: Any?) {
                    NotificationStore.eventSink = null
                }
            })

        // ── Audio & Camera Event Channels ───────────────────────────────────────
        EventChannel(flutterEngine.dartExecutor.binaryMessenger, "rose/audio_stream")
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
                    audioEventSink = events
                }
                override fun onCancel(arguments: Any?) { audioEventSink = null }
            })

        EventChannel(flutterEngine.dartExecutor.binaryMessenger, "rose/camera_stream")
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
                    cameraEventSink = events
                }
                override fun onCancel(arguments: Any?) { cameraEventSink = null }
            })
    }

    // ── Handle re-launches from WakeWordService ────────────────────────────────
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getBooleanExtra("rose_wake_word", false)) {
            wakeWordEventSink?.success(mapOf("event" to "wake_word_detected"))
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        audioEngine?.release()
        cameraManager?.release()
    }
}

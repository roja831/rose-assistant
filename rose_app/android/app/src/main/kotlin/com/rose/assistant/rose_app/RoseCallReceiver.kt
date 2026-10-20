package com.rose.assistant.rose_app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.telecom.TelecomManager
import android.telephony.TelephonyManager
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.util.Locale

/**
 * Auto-answers incoming calls while Busy Mode is armed, speaks the user's own
 * message so the CALLER hears it, then hangs up and posts a summary to the
 * backend.
 *
 * HOW THE CALLER HEARS THE MESSAGE
 * --------------------------------
 * Android gives third-party apps NO API to write into a cellular uplink, so the
 * only mechanism available is ACOUSTIC: put the call on the loudspeaker, play
 * the message out of that speaker at full volume, and let the phone's own
 * microphone pick it up. The caller then hears it the same way they would hear
 * loud music playing next to the phone.
 *
 * WHY THE OLD ROUTING PRODUCED SILENCE
 * ------------------------------------
 * The speech used to be rendered with `USAGE_VOICE_COMMUNICATION` /
 * `STREAM_VOICE_CALL` while `MODE_IN_COMMUNICATION` was active. That is the
 * DOWNLINK path - the direction that carries the caller's voice TOWARDS you.
 * Two consequences:
 *
 *   1. the audio is played into the user's ear/speaker as call audio, and
 *   2. precisely because the platform classifies it as call audio it *is* the
 *      in-call echo canceller's reference signal, so the platform subtracts it
 *      from the uplink.
 *
 * Net result: the user heard ROSE clearly, the caller heard silence. Routing the
 * message over the MEDIA path onto the loudspeaker is what makes it audible on
 * the other end.
 */
class RoseCallReceiver : BroadcastReceiver(), TextToSpeech.OnInitListener {

    companion object {
        private const val TAG = "RoseCallReceiver"

        /** How long to wait for the call to connect before speaking. */
        private const val CONNECT_GRACE_MS = 2500L
        private const val CONNECT_RETRY_MS = 1500L
        private const val MAX_CONNECT_ATTEMPTS = 4

        /** Fallbacks used when RosePrefs has no stored message yet. */
        private const val DEFAULT_BUSY_REPLY =
            "I am busy right now. I will call you back shortly."
        private const val DEFAULT_DRIVING_REPLY =
            "The user is currently driving and will call you back later."

        var tts: TextToSpeech? = null
        var pendingReply: String? = null

        /** Sticky copy used for the post-call summary (pendingReply is cleared). */
        var lastReplyUsed: String? = null
        var currentContext: Context? = null
        var pendingCallerNumber: String? = null
        var pendingActivity: String? = null
        private var connectAttempts = 0

        fun triggerAutoAnswer(
            context: Context,
            autoReply: String,
            callerNumber: String? = null,
            activity: String = "busy"
        ) {
            val telecomManager = context.getSystemService(Context.TELECOM_SERVICE) as TelecomManager
            try {
                if (androidx.core.app.ActivityCompat.checkSelfPermission(
                        context,
                        android.Manifest.permission.ANSWER_PHONE_CALLS
                    ) == android.content.pm.PackageManager.PERMISSION_GRANTED
                ) {
                    telecomManager.acceptRingingCall()
                    Log.d(TAG, "Call accepted; preparing audio path")

                    val audioManager = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                    prepareCallAudio(audioManager)

                    pendingReply = autoReply
                    lastReplyUsed = autoReply
                    pendingCallerNumber = callerNumber
                    pendingActivity = activity
                    currentContext = context.applicationContext
                    connectAttempts = 0

                    if (tts == null) {
                        // onInit() calls speakReply() once the engine is ready.
                        tts = TextToSpeech(context.applicationContext, RoseCallReceiver())
                    } else {
                        speakReply()
                    }
                } else {
                    Log.e(TAG, "ANSWER_PHONE_CALLS permission not granted")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to auto answer: ${e.message}")
            }
        }

        fun triggerDrivingAutoAnswer(context: Context) {
            val telecomManager = context.getSystemService(Context.TELECOM_SERVICE) as TelecomManager
            try {
                if (androidx.core.app.ActivityCompat.checkSelfPermission(
                        context,
                        android.Manifest.permission.ANSWER_PHONE_CALLS
                    ) == android.content.pm.PackageManager.PERMISSION_GRANTED
                ) {
                    telecomManager.acceptRingingCall()
                    Log.d(TAG, "Driving Mode: Call accepted; turning on speakerphone")

                    val audioManager = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                    // Apply immediately just in case
                    prepareCallAudio(audioManager)
                    
                    // Re-apply after the call connects, because Android resets audio routing
                    // when transitioning from RINGING to OFFHOOK.
                    Handler(Looper.getMainLooper()).postDelayed({
                        try {
                            prepareCallAudio(audioManager)
                            Log.d(TAG, "Driving Mode: Speakerphone re-applied after delay")
                        } catch (e: Exception) {
                            Log.e(TAG, "Driving Mode delay error: ${e.message}")
                        }
                    }, 2500L)
                } else {
                    Log.e(TAG, "ANSWER_PHONE_CALLS permission not granted")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to auto answer (driving): ${e.message}")
            }
        }

        /**
         * Puts the call on the loudspeaker and maxes the streams that actually
         * feed the microphone acoustically.
         *
         * The message reaches the caller by being *heard through the mic*, so
         * the loudspeaker must be on and STREAM_MUSIC (the stream the TTS is
         * rendered on) must be at maximum.
         */
        fun prepareCallAudio(audioManager: AudioManager) {
            try {
                audioManager.mode = AudioManager.MODE_IN_COMMUNICATION
                // Loudspeaker, not the earpiece: this is what lets the phone's
                // own microphone hear ROSE and pass it on to the caller.
                audioManager.isSpeakerphoneOn = true
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    // Belt and braces on Android 12+, where isSpeakerphoneOn can
                    // be ignored in favour of the newer routing API.
                    try {
                        audioManager.availableCommunicationDevices
                            .firstOrNull {
                                it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
                            }
                            ?.let { audioManager.setCommunicationDevice(it) }
                    } catch (_: Exception) {
                    }
                }
                // STREAM_MUSIC carries the spoken message - it MUST be maxed.
                maxStreamVolume(audioManager, AudioManager.STREAM_MUSIC)
                // The call stream stays maxed too so the user side is unaffected.
                maxStreamVolume(audioManager, AudioManager.STREAM_VOICE_CALL)
                Log.d(
                    TAG,
                    "Audio prepared: MODE_IN_COMMUNICATION, speaker ON, " +
                        "STREAM_MUSIC maxed (message is carried to the caller " +
                        "through the microphone)"
                )
            } catch (e: Exception) {
                Log.e(TAG, "prepareCallAudio failed: ${e.message}")
            }
        }

        private fun maxStreamVolume(audioManager: AudioManager, stream: Int) {
            try {
                val max = audioManager.getStreamMaxVolume(stream)
                audioManager.setStreamVolume(stream, max, 0)
            } catch (_: Exception) {
                // Not settable on every ROM - safe to ignore.
            }
        }

        /**
         * Routes the spoken message over the MEDIA path onto the loudspeaker.
         *
         * This is the single most important setting for the caller to hear it,
         * and it is deliberately the OPPOSITE of the voice-call path: audio
         * tagged as call audio is played into the user's ear and is used as the
         * echo canceller's reference, so the platform strips it out of the
         * uplink. Media audio goes out of the loudspeaker, the microphone picks
         * it up, and the caller hears it.
         */
        private fun applySpeechAudioAttributes(ttsRef: TextToSpeech) {
            try {
                ttsRef.setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                Log.d(TAG, "TTS routed to USAGE_MEDIA (speaker -> mic -> caller)")
                return
            } catch (e: Exception) {
                Log.w(TAG, "USAGE_MEDIA attributes rejected: ${e.message}")
            }
            try {
                ttsRef.setAudioAttributes(
                    AudioAttributes.Builder()
                        .setLegacyStreamType(AudioManager.STREAM_MUSIC)
                        .build()
                )
                Log.d(TAG, "TTS routed to legacy STREAM_MUSIC")
            } catch (e2: Exception) {
                Log.e(TAG, "Could not set TTS audio attributes: ${e2.message}")
            }
        }

        /** True while a call is connected (so it is safe to speak). */
        private fun isCallActive(): Boolean {
            val tm = currentContext?.getSystemService(Context.TELEPHONY_SERVICE) as? TelephonyManager
                ?: return true // assume connected rather than staying silent
            return try {
                tm.callState == TelephonyManager.CALL_STATE_OFFHOOK
            } catch (_: Exception) {
                true
            }
        }

        fun speakReply() {
            val reply = pendingReply ?: return
            val ttsRef = tts ?: return

            Handler(Looper.getMainLooper()).postDelayed({
                // A ringing -> offhook transition is not instant. If the call is
                // not connected yet, wait and retry instead of talking into a
                // dial tone (which the caller would never hear).
                if (!isCallActive() && connectAttempts < MAX_CONNECT_ATTEMPTS) {
                    connectAttempts++
                    Log.d(TAG, "Call not connected yet - retry $connectAttempts")
                    Handler(Looper.getMainLooper()).postDelayed({
                        speakReply()
                    }, CONNECT_RETRY_MS)
                    return@postDelayed
                }

                // Re-assert the audio route right before speaking.
                currentContext?.let { ctx ->
                    prepareCallAudio(
                        ctx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                    )
                }

                // Re-apply the media-path attributes immediately before speak():
                // some ROMs reset TTS audio attributes when the call transitions
                // to OFFHOOK, which would silently drop us back onto the call
                // path where the echo canceller eats the audio.
                applySpeechAudioAttributes(ttsRef)

                ttsRef.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        Log.d(TAG, "Speaking reply to caller: $reply")
                    }

                    override fun onDone(utteranceId: String?) {
                        Log.d(TAG, "Reply finished - ending call")
                        Handler(Looper.getMainLooper()).postDelayed({
                            val ctx = currentContext
                            if (ctx != null) {
                                endCall(ctx)
                                postCallSummary(ctx)
                            }
                        }, 1000)
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        Log.e(TAG, "TTS error - ending call")
                        Handler(Looper.getMainLooper()).postDelayed({
                            currentContext?.let { endCall(it) }
                        }, 1000)
                    }
                })

                val queued = ttsRef.speak(reply, TextToSpeech.QUEUE_FLUSH, null, "rose_busy_reply")
                Log.d(TAG, "speak() queued=$queued (len=${reply.length})")
                if (queued == TextToSpeech.ERROR) {
                    // Engine refused: end the call rather than leave the caller
                    // on a silent line.
                    currentContext?.let { endCall(it) }
                }
            }, CONNECT_GRACE_MS)

            pendingReply = null
        }

        fun endCall(context: Context?) {
            if (context == null) return
            try {
                val telecomManager = context.getSystemService(Context.TELECOM_SERVICE) as TelecomManager
                if (androidx.core.app.ActivityCompat.checkSelfPermission(
                        context,
                        android.Manifest.permission.ANSWER_PHONE_CALLS
                    ) == android.content.pm.PackageManager.PERMISSION_GRANTED
                ) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                        telecomManager.endCall()
                        Log.d(TAG, "Call ended")
                    }
                }
                val audioManager = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                audioManager.isSpeakerphoneOn = false
                audioManager.mode = AudioManager.MODE_NORMAL
            } catch (e: Exception) {
                Log.e(TAG, "Failed to end call: ${e.message}")
            }
        }

        /**
         * POST a summary of the intercepted call to the backend so ROSE can
         * display it as a chat message and store it in history.
         */
        fun postCallSummary(context: Context) {
            val callerNumber = pendingCallerNumber ?: "Unknown"
            val activity = pendingActivity ?: "busy"
            val replyUsed = lastReplyUsed ?: "(auto-reply)"
            Log.d(TAG, "Posting call summary: caller=$callerNumber activity=$activity")

            val prefs = context.getSharedPreferences("RosePrefs", Context.MODE_PRIVATE)
            val token = prefs.getString("auth_token", null) ?: return
            val baseUrl = prefs.getString("base_url", "http://10.0.2.2:8000")
                ?: "http://10.0.2.2:8000"

            CoroutineScope(Dispatchers.IO).launch {
                try {
                    val json = JSONObject().apply {
                        put("conversation_id", "main")
                        put("caller_number", callerNumber)
                        put("activity", activity)
                        put("auto_reply_used", replyUsed)
                    }
                    val url = URL("$baseUrl/api/voice/busy-call-summary")
                    val conn = (url.openConnection() as HttpURLConnection).apply {
                        requestMethod = "POST"
                        setRequestProperty("Content-Type", "application/json")
                        setRequestProperty("Authorization", "Bearer $token")
                        doOutput = true
                        connectTimeout = 8000
                        readTimeout = 8000
                    }
                    OutputStreamWriter(conn.outputStream).use { it.write(json.toString()) }
                    Log.d(TAG, "Posted call summary: ${conn.responseCode}")
                    conn.disconnect()
                } catch (e: Exception) {
                    Log.e(TAG, "Failed to post call summary: ${e.message}")
                }
            }
        }

    }

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == TelephonyManager.ACTION_PHONE_STATE_CHANGED) {
            val state = intent.getStringExtra(TelephonyManager.EXTRA_STATE)

            if (state == TelephonyManager.EXTRA_STATE_RINGING) {
                val incomingNumber = intent.getStringExtra(TelephonyManager.EXTRA_INCOMING_NUMBER)
                Log.d(TAG, "Incoming call from: $incomingNumber")

                val prefs = context.getSharedPreferences("RosePrefs", Context.MODE_PRIVATE)

                val isBusy = prefs.getBoolean("busy_mode_active", false)
                val busyReply = prefs.getString(
                    "busy_mode_reply",
                    "I am busy right now. I will call you back shortly."
                )
                val busyActivity = prefs.getString("busy_mode_activity", "busy") ?: "busy"

                val isDriving = prefs.getBoolean("driving_mode_active", false)
                val drivingReply = prefs.getString(
                    "driving_mode_reply",
                    "The user is currently driving and will call you back later."
                )

                when {
                    isBusy -> {
                        Log.d(TAG, "BUSY MODE - intercepting call (activity=$busyActivity)")
                        triggerAutoAnswer(
                            context, busyReply ?: DEFAULT_BUSY_REPLY,
                            incomingNumber, busyActivity)
                    }
                    isDriving -> {
                        Log.d(TAG, "DRIVING MODE - auto-answering call on speaker")
                        triggerDrivingAutoAnswer(context)
                    }
                    else -> Log.d(TAG, "No call mode armed - ignoring")
                }
            } else if (state == TelephonyManager.EXTRA_STATE_IDLE) {
                Log.d(TAG, "Call ended/idle")
                endCall(context)
            }
        }
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            tts?.let { engine ->
                engine.language = Locale.US
                // Route speech through the voice-call path BEFORE speaking.
                applySpeechAudioAttributes(engine)
            }
            speakReply()
        } else {
            Log.e(TAG, "TTS init failed (status=$status) - caller would hear nothing")
        }
    }
}

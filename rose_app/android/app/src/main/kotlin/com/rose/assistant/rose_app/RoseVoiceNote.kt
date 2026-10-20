package com.rose.assistant.rose_app

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import androidx.core.content.FileProvider
import java.io.File
import java.util.Locale

/**
 * ROSE voice notes: speaks `ttsText` into a real audio file and hands it to
 * WhatsApp as a voice note.
 *
 * WhatsApp has no public API for "send this audio to +91xxxxxxxxxx", so ROSE:
 *   1. synthesises the speech to `cacheDir/rose_voice/rose_vn_*.wav` (Android TTS),
 *   2. shares that file with `ACTION_SEND` (+ `jid` = the recipient's WhatsApp id,
 *      which makes WhatsApp open THAT chat with the audio attached),
 *   3. the ROSE accessibility service (armed via `armAccessibilityForSend`)
 *      taps the Send button so the note goes out hands-free.
 *
 * Every failure is reported back as a human-readable string so the Dart layer can
 * fall back to opening the chat instead of silently doing nothing.
 */
object RoseVoiceNote {
    private const val TAG = "RoseVoiceNote"
    private const val WHATSAPP_PKG = "com.whatsapp"
    private const val WHATSAPP_BUSINESS_PKG = "com.whatsapp.w4b"

    /**
     * Synthesise and share. [onResult] gets null on success, or an error text.
     * Runs fully off the caller's flow: the TTS engine is asynchronous.
     */
    fun send(context: Context, rawPhone: String, ttsText: String, contactName: String? = null, onResult: (String?) -> Unit) {
        val phone = normalizePhone(rawPhone)
        if (phone == null) {
            onResult("invalid phone number")
            return
        }
        if (ttsText.isBlank()) {
            onResult("nothing to say")
            return
        }

        val dir = File(context.cacheDir, "rose_voice").apply { mkdirs() }
        val out = File(dir, "rose_vn_${System.currentTimeMillis()}.wav")

        Synthesizer(context.applicationContext, ttsText, out) { audio ->
            if (audio == null) {
                onResult("Text-to-speech could not create the audio file (is a TTS engine installed?)")
            } else {
                onResult(share(context, phone, audio, contactName))
            }
        }.start()
    }

    /** "0..." → "91...", strip everything that is not a digit. */
    private fun normalizePhone(raw: String): String? {
        var digits = raw.replace(Regex("[^\\d+]"), "")
        if (digits.isEmpty()) return null
        digits = digits.replace("+", "")
        if (digits.startsWith("0")) {
            digits = "91" + digits.substring(1)
        } else if (digits.length == 10) {
            digits = "91$digits"
        }
        if (digits.length < 10) return null
        return digits
    }

    /** Hand the audio to WhatsApp. Returns null on success, else an error text. */
    private fun share(context: Context, phone: String, audio: File, contactName: String?): String? {
        val uri: Uri = try {
            FileProvider.getUriForFile(context, "${context.packageName}.rosefileprovider", audio)
        } catch (e: Exception) {
            Log.w(TAG, "FileProvider failed: ${e.message}")
            return "could not expose the audio file: ${e.message}"
        }

        val jid = "$phone@s.whatsapp.net"
        for (pkg in listOf(WHATSAPP_PKG, WHATSAPP_BUSINESS_PKG)) {
            val intent = Intent(Intent.ACTION_SEND).apply {
                // WhatsApp renders audio/* as a playable audio attachment.
                type = "audio/wav"
                putExtra(Intent.EXTRA_STREAM, uri)
                putExtra("jid", jid)
                putExtra("phone", phone)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                setPackage(pkg)
            }
            try {
                context.grantUriPermission(pkg, uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            } catch (_: Exception) {
                // Not installed / not resolvable — startActivity below decides.
            }
            // Arm the auto-tap NOW: the audio is ready and WhatsApp is about to
            // open, so the accessibility service's retry window starts at the
            // right moment (a pre-arm from Dart would expire during synthesis).
            // SHARE mode → tap the "Share with X?" dialog's OK first, then the
            // chat's Send button. A plain SEND arm would leave the dialog open.
            try {
                (RoseAccessibilityService.lastInstance as? RoseAccessibilityController)?.armForShare(contactName)
            } catch (_: Exception) {
                // Accessibility service disabled — the user taps Send manually.
            }
            try {
                context.startActivity(intent)
                Log.i(TAG, "Voice note handed to $pkg for $phone")
                return null
            } catch (e: Exception) {
                Log.w(TAG, "WhatsApp ($pkg) unavailable: ${e.message}")
            }
        }

        // Last resort: the system share sheet, so the audio is never lost.
        return try {
            val chooser = Intent.createChooser(
                Intent(Intent.ACTION_SEND).apply {
                    type = "audio/wav"
                    putExtra(Intent.EXTRA_STREAM, uri)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                },
                "Send ROSE voice note",
            )
            chooser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(chooser)
            Log.i(TAG, "Voice note handed to the system share sheet")
            null
        } catch (e: Exception) {
            "WhatsApp is not installed and no share target accepted the audio"
        }
    }

    /**
     * One-shot Android TTS session.
     *
     * The TextToSpeech instance MUST outlive the asynchronous synthesis, so it is
     * held as a field instead of a local — a local that is garbage collected
     * mid-synthesis makes `onDone` never fire and the note is never sent.
     */
    private class Synthesizer(
        private val context: Context,
        private val text: String,
        private val out: File,
        private val onDone: (File?) -> Unit,
    ) : TextToSpeech.OnInitListener, UtteranceProgressListener() {

        private val handler = Handler(Looper.getMainLooper())
        private var tts: TextToSpeech? = null
        private var finished = false
        private var started = false
        private val timeoutTask = Runnable { if (!started) finish(null) }

        fun start() {
            try {
                tts = TextToSpeech(context, this)
            } catch (e: Exception) {
                Log.w(TAG, "TextToSpeech init threw: ${e.message}")
                finish(null)
                return
            }
            // Safety net: never leave the caller hanging if the engine stays silent.
            handler.postDelayed(timeoutTask, 10000)
        }

        override fun onInit(status: Int) {
            if (status != TextToSpeech.SUCCESS) {
                Log.w(TAG, "TextToSpeech init failed (status=$status)")
                finish(null)
                return
            }
            val engine = tts
            if (engine == null) {
                finish(null)
                return
            }
            try {
                if (engine.isLanguageAvailable(Locale.US) >= TextToSpeech.LANG_AVAILABLE) {
                    engine.language = Locale.US
                }
            } catch (e: Exception) {
                Log.w(TAG, "Voice selection failed: ${e.message}")
            }
            engine.setOnUtteranceProgressListener(this)
            try {
                val rc = engine.synthesizeToFile(text, Bundle(), out, "rose_vn_${System.currentTimeMillis()}")
                if (rc != TextToSpeech.SUCCESS) {
                    finish(null)
                } else {
                    started = true
                    // Synthesis is underway — the timeout must not fire mid-speech.
                    handler.removeCallbacks(timeoutTask)
                }
            } catch (e: Exception) {
                Log.w(TAG, "synthesizeToFile failed: ${e.message}")
                finish(null)
            }
        }

        override fun onStart(utteranceId: String?) {}

        override fun onDone(utteranceId: String?) {
            finish(if (out.exists() && out.length() > 0) out else null)
        }

        @Deprecated("Deprecated in Java")
        override fun onError(utteranceId: String?) {
            finish(null)
        }

        override fun onError(utteranceId: String?, errorCode: Int) {
            Log.w(TAG, "TTS error code $errorCode")
            finish(null)
        }

        private fun finish(result: File?) {
            if (finished) return
            finished = true
            val delay = if (result != null) 1000L else 0L
            handler.postDelayed({
                onDone(result)
                try {
                    tts?.stop()
                    tts?.shutdown()
                } catch (_: Exception) {
                }
                tts = null
            }, delay)
        }
    }
}

package com.rose.assistant.rose_app

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.NoiseSuppressor
import android.util.Log
import androidx.core.content.ContextCompat
import java.util.concurrent.Executors
import java.util.concurrent.Future
import java.util.concurrent.atomic.AtomicBoolean

/**
 * VoiceCallAudioEngine
 *
 * Low-level PCM capture pipeline with hardware AEC, NS, and AGC.
 *
 * The Flutter `record` package does apply Android's built-in effects at the
 * Flutter plugin layer, but they are attached to a DIFFERENT AudioRecord session
 * than the one ROSE uses internally. This class owns a native AudioRecord and
 * explicitly attaches all three effects to the SAME session — this is the only
 * way to guarantee AEC applies to exactly the audio being sent.
 *
 * Delivered PCM: signed 16-bit, mono, 16 kHz — the format expected by the
 * backend voice stream endpoint and by Gemini Multimodal Live.
 *
 * Usage:
 *   val engine = VoiceCallAudioEngine(context)
 *   engine.start { pcmChunk -> sendToWebSocket(pcmChunk) }
 *   ...
 *   engine.stop()
 *   engine.release()
 */
class VoiceCallAudioEngine(private val context: Context) {

    private val TAG = "VoiceAudioEngine"

    // ── PCM format ────────────────────────────────────────────────────────────
    val SAMPLE_RATE = 16_000
    private val CHANNEL_CONFIG = AudioFormat.CHANNEL_IN_MONO
    private val AUDIO_FORMAT = AudioFormat.ENCODING_PCM_16BIT

    /** Chunk size sent to the callback: 20 ms of audio = 320 samples = 640 bytes. */
    private val CHUNK_FRAMES = SAMPLE_RATE / 50   // 20 ms
    private val CHUNK_BYTES = CHUNK_FRAMES * 2    // 16-bit = 2 bytes/sample

    // ── Internal state ────────────────────────────────────────────────────────
    private var audioRecord: AudioRecord? = null
    private var aec: AcousticEchoCanceler? = null
    private var ns: NoiseSuppressor? = null
    private var agc: AutomaticGainControl? = null

    private val isRecording = AtomicBoolean(false)
    private val executor = Executors.newSingleThreadExecutor()
    private var recordingFuture: Future<*>? = null

    // ─── Public API ───────────────────────────────────────────────────────────

    /**
     * Initialise the AudioRecord and attach hardware AEC / NS / AGC.
     * Call this once before [start].
     */
    fun prepare(): Boolean {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO)
            != PackageManager.PERMISSION_GRANTED) {
            Log.e(TAG, "RECORD_AUDIO permission not granted")
            return false
        }

        val minBuffer = AudioRecord.getMinBufferSize(SAMPLE_RATE, CHANNEL_CONFIG, AUDIO_FORMAT)
        val bufferSize = maxOf(minBuffer, CHUNK_BYTES * 8)   // at least 8 chunks buffered

        val record = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION,   // enables hardware AEC path
            SAMPLE_RATE,
            CHANNEL_CONFIG,
            AUDIO_FORMAT,
            bufferSize
        )

        if (record.state != AudioRecord.STATE_INITIALIZED) {
            Log.e(TAG, "AudioRecord failed to initialise")
            record.release()
            return false
        }

        val sessionId = record.audioSessionId

        // ── Attach hardware effects to THIS session ────────────────────────────
        if (AcousticEchoCanceler.isAvailable()) {
            aec = AcousticEchoCanceler.create(sessionId)?.also {
                it.enabled = true
                Log.i(TAG, "AcousticEchoCanceler attached (sessionId=$sessionId)")
            } ?: run { Log.w(TAG, "AEC not supported on this device"); null }
        }

        if (NoiseSuppressor.isAvailable()) {
            ns = NoiseSuppressor.create(sessionId)?.also {
                it.enabled = true
                Log.i(TAG, "NoiseSuppressor attached")
            } ?: run { Log.w(TAG, "NS not supported on this device"); null }
        }

        if (AutomaticGainControl.isAvailable()) {
            agc = AutomaticGainControl.create(sessionId)?.also {
                it.enabled = true
                Log.i(TAG, "AutomaticGainControl attached")
            } ?: run { Log.w(TAG, "AGC not supported on this device"); null }
        }

        // Put audio routing into COMMUNICATION mode so AEC knows which speaker
        // playback session to cancel from.
        val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am.mode = AudioManager.MODE_IN_COMMUNICATION

        audioRecord = record
        Log.i(TAG, "VoiceCallAudioEngine prepared (buffer=$bufferSize bytes)")
        return true
    }

    /**
     * Start recording and deliver 20 ms PCM chunks to [onChunk].
     * [onChunk] is called on a dedicated background thread.
     */
    fun start(onChunk: (ByteArray) -> Unit) {
        val record = audioRecord ?: run {
            Log.e(TAG, "Call prepare() before start()")
            return
        }
        if (isRecording.getAndSet(true)) return

        record.startRecording()
        Log.i(TAG, "Recording started")

        val buffer = ByteArray(CHUNK_BYTES)
        recordingFuture = executor.submit {
            while (isRecording.get()) {
                val read = record.read(buffer, 0, buffer.size)
                if (read > 0) {
                    onChunk(buffer.copyOf(read))
                } else if (read == AudioRecord.ERROR_INVALID_OPERATION) {
                    Log.e(TAG, "AudioRecord.read: ERROR_INVALID_OPERATION — stopping")
                    break
                }
            }
        }
    }

    /** Pause capture without releasing resources (can be resumed with [start]). */
    fun stop() {
        if (!isRecording.getAndSet(false)) return
        audioRecord?.stop()
        recordingFuture?.cancel(false)
        Log.i(TAG, "Recording stopped")
    }

    /** Release all native resources. Do not reuse after this call. */
    fun release() {
        stop()
        aec?.release(); aec = null
        ns?.release();  ns  = null
        agc?.release(); agc = null
        audioRecord?.release(); audioRecord = null

        val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am.mode = AudioManager.MODE_NORMAL

        executor.shutdownNow()
        Log.i(TAG, "VoiceCallAudioEngine released")
    }

    // ─── Status helpers ───────────────────────────────────────────────────────

    val isActive: Boolean get() = isRecording.get()
    val hasAec: Boolean   get() = aec?.enabled == true
    val hasNs: Boolean    get() = ns?.enabled  == true
    val hasAgc: Boolean   get() = agc?.enabled == true

    fun statusSummary(): String =
        "AEC=${hasAec}, NS=${hasNs}, AGC=${hasAgc}, active=${isActive}"
}

package com.rose.assistant.rose_app

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageFormat
import android.graphics.Matrix
import android.graphics.Rect
import android.graphics.YuvImage
import android.media.Image
import android.util.Base64
import android.util.Log
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import java.io.ByteArrayOutputStream
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * CameraVisionManager
 *
 * Manages a CameraX session for ROSE's live vision and document/bill reading features.
 *
 * Two modes:
 *   1. LIVE STREAM  — ImageAnalysis usecase at ~1 fps, frames encoded as JPEG
 *                     base64 strings delivered to [onFrame]. The backend (Gemini
 *                     Multimodal Live) can describe what it sees in real time.
 *
 *   2. SNAPSHOT     — Full-resolution ImageCapture; used for "Read this bill" /
 *                     "What does this say?" — a single high-quality frame is
 *                     passed to [BillOcrHelper] AND optionally sent to the backend.
 *
 * Usage from Flutter (via MethodChannel `rose/camera`):
 *   startLiveVision(previewView)   → starts streaming
 *   captureSnapshot()              → one-shot capture → triggers onSnapshot
 *   stopVision()                   → tears down CameraX session
 */
class CameraVisionManager(
    private val context: Context,
    private val lifecycleOwner: LifecycleOwner,
    /** Callback: base64-encoded JPEG, called on a background thread ~1/sec during live mode. */
    private val onFrame: ((String) -> Unit)? = null,
    /** Callback: full-res Bitmap on snapshot capture. */
    private val onSnapshot: ((Bitmap) -> Unit)? = null,
) {
    private val TAG = "CameraVisionManager"

    private var cameraProvider: ProcessCameraProvider? = null
    private var imageCapture: ImageCapture? = null
    private val analysisExecutor: ExecutorService = Executors.newSingleThreadExecutor()

    // Throttle: only send a frame every FRAME_INTERVAL_MS in live mode.
    private val FRAME_INTERVAL_MS = 1000L   // 1 fps
    private var lastFrameAt = 0L

    // ─── Start / Stop ─────────────────────────────────────────────────────────

    @SuppressLint("MissingPermission")
    fun startLiveVision(previewView: PreviewView?, lensFacing: Int = CameraSelector.LENS_FACING_BACK) {
        val providerFuture = ProcessCameraProvider.getInstance(context)
        providerFuture.addListener({
            try {
                val provider = providerFuture.get()
                cameraProvider = provider
                provider.unbindAll()

                val cameraSelector = CameraSelector.Builder()
                    .requireLensFacing(lensFacing)
                    .build()

                // Preview usecase (optional — only if a PreviewView is supplied)
                val usecases = buildList {
                    if (previewView != null) {
                        add(Preview.Builder().build().also {
                            it.setSurfaceProvider(previewView.surfaceProvider)
                        })
                    }

                    // ImageCapture usecase — for snapshot
                    imageCapture = ImageCapture.Builder()
                        .setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY)
                        .build()
                    add(imageCapture!!)

                    // ImageAnalysis usecase — for live 1 fps streaming
                    if (onFrame != null) {
                        add(buildAnalysisUsecase())
                    }
                }

                provider.bindToLifecycle(lifecycleOwner, cameraSelector, *usecases.toTypedArray())
                Log.i(TAG, "CameraX session started (lensFacing=$lensFacing)")
            } catch (e: Exception) {
                Log.e(TAG, "CameraX bind failed: ${e.message}")
            }
        }, ContextCompat.getMainExecutor(context))
    }

    fun stopVision() {
        cameraProvider?.unbindAll()
        cameraProvider = null
        imageCapture = null
        Log.i(TAG, "CameraX session stopped")
    }

    // ─── Snapshot ─────────────────────────────────────────────────────────────

    /**
     * Capture a single full-resolution JPEG and deliver it to [onSnapshot].
     * Returns immediately; [onSnapshot] is called asynchronously.
     */
    fun captureSnapshot(onDone: ((Bitmap?, String?) -> Unit)? = null) {
        val capture = imageCapture ?: run {
            Log.w(TAG, "captureSnapshot: no ImageCapture usecase — call startLiveVision first")
            onDone?.invoke(null, "Camera not started")
            return
        }

        capture.takePicture(
            analysisExecutor,
            object : ImageCapture.OnImageCapturedCallback() {
                override fun onCaptureSuccess(image: ImageProxy) {
                    try {
                        val bitmap = imageToBitmap(image)
                        image.close()
                        onSnapshot?.invoke(bitmap)
                        onDone?.invoke(bitmap, null)
                    } catch (e: Exception) {
                        Log.e(TAG, "Snapshot decode failed: ${e.message}")
                        onDone?.invoke(null, e.message)
                    }
                }

                override fun onError(exception: ImageCaptureException) {
                    Log.e(TAG, "Snapshot capture error: ${exception.message}")
                    onDone?.invoke(null, exception.message)
                }
            }
        )
    }

    /** Encode the latest camera frame as a base64 JPEG for sending over WebSocket. */
    fun captureSnapshotBase64(quality: Int = 85, callback: (String?) -> Unit) {
        captureSnapshot { bitmap, error ->
            if (bitmap == null || error != null) {
                callback(null)
                return@captureSnapshot
            }
            callback(bitmapToBase64(bitmap, quality))
        }
    }

    // ─── Analysis usecase (live 1 fps) ────────────────────────────────────────

    private fun buildAnalysisUsecase(): ImageAnalysis {
        return ImageAnalysis.Builder()
            .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
            .build()
            .also { analysis ->
                analysis.setAnalyzer(analysisExecutor) { imageProxy ->
                    val now = System.currentTimeMillis()
                    if (now - lastFrameAt >= FRAME_INTERVAL_MS) {
                        lastFrameAt = now
                        try {
                            val base64 = imageProxyToBase64(imageProxy, quality = 60)
                            onFrame?.invoke(base64)
                        } catch (e: Exception) {
                            Log.w(TAG, "Frame encode failed: ${e.message}")
                        }
                    }
                    imageProxy.close()
                }
            }
    }

    // ─── Image conversion helpers ─────────────────────────────────────────────

    /**
     * Convert an ImageProxy (YUV_420_888) to a base64-encoded JPEG string.
     * This is the format expected by the Gemini Multimodal Live WebSocket payload.
     */
    private fun imageProxyToBase64(imageProxy: ImageProxy, quality: Int = 60): String {
        val bitmap = imageToBitmap(imageProxy)
        return bitmapToBase64(bitmap, quality)
    }

    private fun imageToBitmap(imageProxy: ImageProxy): Bitmap {
        val format = imageProxy.format
        return if (format == ImageFormat.YUV_420_888) {
            yuvToBitmap(imageProxy.image!!, imageProxy.imageInfo.rotationDegrees)
        } else {
            // JPEG or other: decode via BitmapFactory
            val buffer = imageProxy.planes[0].buffer
            val bytes = ByteArray(buffer.remaining())
            buffer.get(bytes)
            val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
            rotateBitmap(bmp, imageProxy.imageInfo.rotationDegrees)
        }
    }

    private fun yuvToBitmap(image: Image, rotationDegrees: Int): Bitmap {
        val yBuffer = image.planes[0].buffer
        val uBuffer = image.planes[1].buffer
        val vBuffer = image.planes[2].buffer

        val ySize = yBuffer.remaining()
        val uSize = uBuffer.remaining()
        val vSize = vBuffer.remaining()

        val nv21 = ByteArray(ySize + uSize + vSize)
        yBuffer.get(nv21, 0, ySize)
        vBuffer.get(nv21, ySize, vSize)
        uBuffer.get(nv21, ySize + vSize, uSize)

        val yuvImage = YuvImage(nv21, ImageFormat.NV21, image.width, image.height, null)
        val out = ByteArrayOutputStream()
        yuvImage.compressToJpeg(Rect(0, 0, image.width, image.height), 90, out)
        val raw = out.toByteArray()
        val bmp = BitmapFactory.decodeByteArray(raw, 0, raw.size)
        return rotateBitmap(bmp, rotationDegrees)
    }

    private fun rotateBitmap(bitmap: Bitmap, degrees: Int): Bitmap {
        if (degrees == 0) return bitmap
        val matrix = Matrix().apply { postRotate(degrees.toFloat()) }
        return Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, matrix, true)
    }

    fun bitmapToBase64(bitmap: Bitmap, quality: Int = 85): String {
        val out = ByteArrayOutputStream()
        bitmap.compress(Bitmap.CompressFormat.JPEG, quality, out)
        return Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
    }

    fun release() {
        stopVision()
        try {
            analysisExecutor.shutdownNow()
            analysisExecutor.awaitTermination(1, TimeUnit.SECONDS)
        } catch (_: InterruptedException) {}
    }
}

package com.rose.assistant.rose_app

import android.graphics.Bitmap
import android.util.Log
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions

/**
 * BillOcrHelper
 *
 * On-device OCR using Google ML Kit Text Recognition. No network required.
 *
 * Used as a fast fallback when:
 *   - The device is offline, or
 *   - The user says "Read this bill" and we want instant local extraction
 *     before (or instead of) sending to Gemini Vision.
 *
 * Structured extraction:
 *   After raw text is available, [extractBillFields] applies simple regex
 *   heuristics to pull out the fields most useful to ROSE:
 *     - Merchant / payee name
 *     - Total amount due
 *     - Due date
 *     - Account / reference number
 *
 * Usage:
 *   BillOcrHelper.recognize(bitmap) { result ->
 *       val rawText = result.rawText
 *       val fields = result.fields
 *   }
 */
object BillOcrHelper {

    private val TAG = "BillOcrHelper"

    private val recognizer by lazy {
        TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
    }

    data class OcrResult(
        val rawText: String,
        val fields: BillFields,
    )

    data class BillFields(
        val merchantName: String?,
        val totalAmount: String?,
        val dueDate: String?,
        val accountNumber: String?,
    )

    // ─── Public API ───────────────────────────────────────────────────────────

    /**
     * Run ML Kit OCR on [bitmap] and call [callback] with the result.
     * Runs on the ML Kit internal thread pool; [callback] may be called on
     * a background thread.
     */
    fun recognize(bitmap: Bitmap, callback: (OcrResult?) -> Unit) {
        val image = InputImage.fromBitmap(bitmap, 0)

        recognizer.process(image)
            .addOnSuccessListener { visionText ->
                val raw = visionText.text
                Log.d(TAG, "OCR raw (${raw.length} chars): ${raw.take(200)}")
                val fields = extractBillFields(raw)
                callback(OcrResult(rawText = raw, fields = fields))
            }
            .addOnFailureListener { e ->
                Log.e(TAG, "ML Kit OCR failed: ${e.message}")
                callback(null)
            }
    }

    // ─── Field extraction heuristics ──────────────────────────────────────────

    /**
     * Extract structured bill fields from raw OCR text using regex patterns.
     * These cover most Indian utility bills, mobile recharge receipts, and
     * generic invoices.
     */
    fun extractBillFields(text: String): BillFields {
        return BillFields(
            merchantName = extractMerchant(text),
            totalAmount  = extractAmount(text),
            dueDate      = extractDueDate(text),
            accountNumber = extractAccountNumber(text),
        )
    }

    // ── Amount ────────────────────────────────────────────────────────────────
    private val AMOUNT_PATTERNS = listOf(
        Regex("""(?i)(?:total\s*(?:amount)?\s*(?:due|payable|paid)?|amount\s*due|net\s*payable|grand\s*total)\s*[:\-]?\s*(?:rs\.?|₹|inr)?\s*([\d,]+(?:\.\d{1,2})?)"""),
        Regex("""(?i)(?:rs\.?|₹|inr)\s*([\d,]+(?:\.\d{1,2})?)(?:\s*(?:only|/-|-))?"""),
        Regex("""(?i)total\s*[:\-]?\s*([\d,]+(?:\.\d{1,2})?)"""),
    )

    private fun extractAmount(text: String): String? {
        for (pattern in AMOUNT_PATTERNS) {
            val match = pattern.find(text)
            if (match != null) {
                val raw = match.groupValues.getOrNull(1) ?: continue
                val cleaned = raw.replace(",", "").trim()
                if (cleaned.isNotEmpty()) return "₹$cleaned"
            }
        }
        return null
    }

    // ── Due date ──────────────────────────────────────────────────────────────
    private val DATE_PATTERNS = listOf(
        Regex("""(?i)(?:due\s*(?:date|by|on|before)?|pay\s*by|payment\s*due)\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"""),
        Regex("""(?i)(?:due\s*(?:date|by|on|before)?|pay\s*by|payment\s*due)\s*[:\-]?\s*(\d{1,2}\s+\w+\s+\d{2,4})"""),
        // Standalone date-like strings as fallback
        Regex("""(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"""),
    )

    private fun extractDueDate(text: String): String? {
        for (pattern in DATE_PATTERNS) {
            val match = pattern.find(text)
            if (match != null) {
                return match.groupValues.getOrNull(1)?.trim()
            }
        }
        return null
    }

    // ── Merchant name ─────────────────────────────────────────────────────────
    // Strategy: first meaningful line (all-caps or title case) with >= 3 chars,
    // before any amount line. Excludes pure-number lines.
    private fun extractMerchant(text: String): String? {
        val lines = text.lines()
            .map { it.trim() }
            .filter { it.length >= 3 && !it.matches(Regex("^[\\d\\s,.:/-]+$")) }

        // Prefer a line that looks like a company name (title case or ALL CAPS)
        val candidate = lines.firstOrNull { line ->
            line.matches(Regex("^[A-Z][a-zA-Z\\s&.,()-]+$")) ||
            line.matches(Regex("^[A-Z][A-Z\\s&.,()-]+$"))
        } ?: lines.firstOrNull()

        return candidate?.take(60)
    }

    // ── Account / reference number ────────────────────────────────────────────
    private val ACCOUNT_PATTERNS = listOf(
        Regex("""(?i)(?:account\s*(?:no\.?|number|#)?|consumer\s*no\.?|ref(?:erence)?\s*no\.?|bill\s*no\.?|invoice\s*no\.?)\s*[:\-]?\s*([\w\d/-]{4,20})"""),
    )

    private fun extractAccountNumber(text: String): String? {
        for (pattern in ACCOUNT_PATTERNS) {
            val match = pattern.find(text)
            if (match != null) return match.groupValues.getOrNull(1)?.trim()
        }
        return null
    }
}

package com.rose.assistant.rose_app

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Intent
import android.graphics.Path
import android.graphics.Rect
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo

/**
 * ROSE Accessibility auto-tap for WhatsApp (and, as a fallback, any app where we
 * pre-filled a message and just need "Send" pressed).
 *
 * Flow:
 *   1. Flutter opens the WhatsApp deep link with a pre-filled message.
 *   2. THIS service receives window-state events from WhatsApp's share/inbox.
 *   3. It locates the "Send" button (content-desc/text/clickable) and performs a
 *      tap via the Accessibility API.
 *   4. It then clears its own "armed" flag so it never taps unrelated Send buttons.
 *
 * Security: the service is ONLY active (armed) while ROSE has just opened a chat
 * deep link. If the user opens WhatsApp manually, we never touch anything.
 */
interface RoseAccessibilityController {
    fun armForSend()
    fun armForShare(contactName: String? = null)
    fun armForCall(video: Boolean)
}

class RoseAccessibilityService : AccessibilityService(), RoseAccessibilityController {
    private val tag = "RoseAccessibility"
    private val mainHandler = Handler(Looper.getMainLooper())

    private enum class ArmMode { NONE, SEND, SHARE_CONFIRM, VOICE_CALL, VIDEO_CALL, CALL_CONFIRM }
    private var armMode = ArmMode.NONE
    private var attempts = 0
    private var lastScanAt = 0L

    /**
     * True once ROSE has answered a confirmation dialog in this arm cycle
     * ("Share with Arya?" → OK). From then on only a REAL Send button is
     * tapped — no blind coordinate fallback, because in that screen the
     * bottom-right corner is WhatsApp's microphone button.
     */
    private var dialogHandled = false

    /** How many geometry-based dialog-OK taps were attempted this cycle (max 2). */
    private var dialogCoordTaps = 0

    private var targetContactName: String? = null
    private var contactTapped = false

    /** WhatsApp confirmation-dialog positive buttons (exact ids, no guessing). */
    private val DIALOG_POSITIVE_IDS = listOf(
        "com.whatsapp:id/ok_btn",
        "com.whatsapp:id/positive_button",
        "com.whatsapp:id/dialog_button_positive",
        "com.whatsapp:id/dialog_positive_button",
        "com.whatsapp:id/button_positive",
        "com.whatsapp:id/confirm_button",
        "com.whatsapp:id/ok",
        "com.whatsapp:id/btn_ok",
        "android:id/button1"
    )

    private val DIALOG_NEGATIVE_IDS = listOf(
        "com.whatsapp:id/cancel_btn",
        "com.whatsapp:id/negative_button",
        "com.whatsapp:id/dialog_button_negative",
        "android:id/button2"
    )

    private val POSITIVE_LABELS = setOf(
        "ok", "okay", "share", "send", "yes", "allow", "continue", "confirm", "agree", "done", "got it"
    )

    /**
     * Labels that identify the positive half of a dialog. "send" is deliberately
     * excluded here (it is also a chat-window button label), so this stricter
     * set is the one used to CONFIRM that a negative label really belongs to a
     * dialog and not to a chat bubble.
     */
    private val DIALOG_PAIR_POSITIVE_LABELS = setOf(
        "ok", "okay", "share", "allow", "yes", "confirm", "agree", "continue", "got it"
    )

    private val NEGATIVE_LABELS = setOf(
        "cancel", "no", "not now", "later", "dismiss", "deny", "don't allow", "dont allow",
        "don't share", "dont share", "decline", "no thanks", "never"
    )

    companion object {
        @Volatile
        var lastInstance: RoseAccessibilityController? = null

        /**
         * User hardware-measured WhatsApp call button touch coordinates:
         * Screen: 720 x 1600. Measured tap: X = 594, Y = 146.
         */
        const val WHATSAPP_CALL_RAW_X = 594f
        const val WHATSAPP_CALL_RAW_Y = 146f
        const val BASELINE_SCREEN_WIDTH = 720f
        const val BASELINE_SCREEN_HEIGHT = 1600f
    }

    /** Return calibrated screen coordinates for WhatsApp Call icon */
    private fun getWhatsAppCallCoordinates(isVideo: Boolean = false): Pair<Float, Float> {
        val dm = resources.displayMetrics
        val x = if (isVideo) (dm.widthPixels - dp(120)).toFloat() else (dm.widthPixels - dp(72)).toFloat()
        val statusBar = statusBarHeightPx()
        val y = (statusBar + dp(28)).toFloat() // center of 56dp action bar
        return Pair(x, y)
    }

    override fun onServiceConnected() {
        Log.i(tag, "Accessibility service connected")
        lastInstance = this
    }

    private fun arm(mode: ArmMode, contactName: String? = null) {
        armMode = mode
        attempts = 0
        lastScanAt = 0
        dialogHandled = false
        dialogCoordTaps = 0
        targetContactName = contactName
        contactTapped = false
        // Give WhatsApp's window a moment to appear before the first scan.
        mainHandler.postDelayed({ maybePressTarget() }, 600)
        Log.i(tag, "ROSE accessibility armed for $mode${if (contactName != null) " (target: $contactName)" else ""}")
    }

    /** Retry budget per mode: the share dialog + chat hand-off needs more time. */
    private fun maxAttempts(): Int = when (armMode) {
        ArmMode.SHARE_CONFIRM -> 30
        ArmMode.SEND -> 18
        ArmMode.CALL_CONFIRM -> 8
        else -> 15
    }

    override fun armForSend() = arm(ArmMode.SEND)
    override fun armForShare(contactName: String?) = arm(ArmMode.SHARE_CONFIRM, contactName)
    override fun armForCall(video: Boolean) = arm(if (video) ArmMode.VIDEO_CALL else ArmMode.VOICE_CALL)

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        event ?: return
        if (armMode == ArmMode.NONE) return

        // Only react to the app we opened (WhatsApp).
        val pkg = event.packageName?.toString() ?: return
        if (!pkg.contains("whatsapp")) return

        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED ||
            event.eventType == AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED
        ) {
            maybePressTarget()
        }
    }

    private fun maybePressTarget() {
        if (armMode == ArmMode.NONE) return
        val now = System.currentTimeMillis()
        if (now - lastScanAt < 700L) {
            // Keep the chain alive. An idle dialog sends NO accessibility events,
            // so returning here without rescheduling stalled the whole scan: the
            // dialog sat untouched for ~16s in the 10:16 log until the user
            // tapped something. Rescheduling gives a steady ~700ms cadence.
            mainHandler.postDelayed({ maybePressTarget() }, 250)
            return
        }
        lastScanAt = now

        attempts++
        if (attempts > maxAttempts()) {
            disarm()
            Log.w(tag, "Gave up looking for $armMode after $attempts attempts")
            return
        }

        val roots = candidateRoots()
        if (roots.isEmpty()) {
            // WhatsApp window not ready yet — retry shortly.
            mainHandler.postDelayed({ maybePressTarget() }, 700)
            return
        }

        // Give WhatsApp a moment to finish layout so the tap lands on a fully
        // interactive node, not a half-drawn one.
        if (attempts <= 2) {
            mainHandler.postDelayed({ maybePressTarget() }, 350)
            return
        }

        var target: AccessibilityNodeInfo? = null
        var fallback: Pair<Float, Float>? = null
        // WhatsApp shows its confirmation dialog ("Share with Arya?" / "Send
        // message?") in its OWN window. Relying on rootInActiveWindow alone
        // silently missed it, ROSE then tapped the chat instead and started a
        // stray voice recording. Every window is scanned now.
        val dialogRoot = roots.firstOrNull { isDialogOpen(it) }
        val dialogOpen = dialogRoot != null

        when (armMode) {
            ArmMode.SHARE_CONFIRM, ArmMode.SEND -> {
                // ── Step 1: WhatsApp's confirmation dialog ───────────────────
                // The SHARE flow ("send a voice note") shows "Share with Arya?"
                // with CANCEL / OK. The Send button does not exist yet at that
                // point, so the dialog MUST be answered first — otherwise the
                // user has to tap OK by hand.
                //   • dialog windows → full node-based search,
                //   • every other window → id-only search (safe anywhere).
                val dialogOk = (dialogRoot?.let { findDialogPositiveButton(it) })
                    ?: roots.firstNotNullOfOrNull { findDialogOkById(it) }
                if (dialogRoot != null && attempts <= 3) {
                    // Makes it possible to tune the button matching for a
                    // WhatsApp build we cannot see here.
                    Log.i(tag, "Dialog on screen — buttons: ${describeButtons(dialogRoot)}")
                }
                if (dialogOk != null) {
                    val tappedOk = tapNode(dialogOk)
                    Log.i(tag, "Tapped WhatsApp dialog OK (attempt $attempts, ok=$tappedOk)")
                    // Audio files are sent immediately upon dialog confirmation!
                    armMode = ArmMode.NONE
                    dialogHandled = true
                    return
                }

                // ── Step 1b: dialog open but its OK node unreachable ─────────
                // Tap the POSITIVE half of the CANCEL button's row — computed
                // from real node geometry, still inside the dialog, so this can
                // never hit the chat behind it (and never the mic).
                val cancelNode = dialogRoot?.let { findCancelButton(it) }
                if (cancelNode != null && dialogCoordTaps < 2) {
                    val point = dialogPositivePoint(cancelNode, dialogRoot)
                    if (point != null) {
                        dialogCoordTaps++
                        val tappedCoord = dispatchTapAt(point.first, point.second)
                        Log.i(
                            tag,
                            "Dialog OK coordinate tap at $point (try $dialogCoordTaps, ok=$tappedCoord)"
                        )
                        if (tappedCoord) {
                            armMode = ArmMode.SEND
                            dialogHandled = true
                            attempts = 0
                            lastScanAt = 0
                            mainHandler.postDelayed({ maybePressTarget() }, 1200)
                            return
                        }
                    }
                }

                // ── Step 1c: Contact Picker fallback ─────────────────────────
                // If WhatsApp ignored the jid extra, it opens the Contact Picker.
                if (targetContactName != null && dialogRoot == null) {
                    // If contact is selected, the FAB appears at the bottom right.
                    // We check for the FAB FIRST. If it's there, we don't need to tap the contact.
                    val fab = roots.firstNotNullOfOrNull { findById(it, listOf("com.whatsapp:id/send", "com.whatsapp:id/fab")) }
                    if (fab != null) {
                        if (tapNode(fab)) {
                            Log.i(tag, "Tapped Contact Picker FAB (attempt $attempts)")
                            // We don't return here, we let it transition or reset.
                            // Actually, tapping the FAB will open the chat or dialog.
                            // We should clear the targetContactName so we don't repeat this.
                            targetContactName = null
                            attempts = 0
                            lastScanAt = 0
                            mainHandler.postDelayed({ maybePressTarget() }, 1000)
                            return
                        }
                    } else if (!contactTapped) {
                        // FAB not visible, try to tap the contact to select it.
                        val contactNode = roots.firstNotNullOfOrNull { findByText(it, targetContactName!!, true) }
                            ?: roots.firstNotNullOfOrNull { findByText(it, targetContactName!!, false) }
                        
                        if (contactNode != null) {
                            val clickable = firstClickableAncestorOrSelf(contactNode)
                            if (clickable != null) {
                                if (tapNode(clickable)) {
                                    Log.i(tag, "Tapped contact $targetContactName in picker")
                                    contactTapped = true
                                    // Wait for the FAB to appear on the next accessibility events
                                    lastScanAt = 0
                                    mainHandler.postDelayed({ maybePressTarget() }, 500)
                                    return
                                }
                            } else {
                                Log.w(tag, "Contact $targetContactName found, but no clickable ancestor.")
                            }
                        } else {
                            Log.w(tag, "Contact $targetContactName not found on screen yet (attempt $attempts).")
                            
                            val searchField = roots.firstNotNullOfOrNull { findById(it, listOf("com.whatsapp:id/search_src_text")) }
                            if (searchField != null) {
                                val currentText = searchField.text?.toString() ?: ""
                                if (currentText.lowercase() != targetContactName!!.lowercase()) {
                                    val args = android.os.Bundle()
                                    args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, targetContactName)
                                    searchField.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
                                    Log.i(tag, "Typed $targetContactName into search field")
                                    lastScanAt = 0
                                    mainHandler.postDelayed({ maybePressTarget() }, 800)
                                    return
                                } else {
                                    // Search is populated. Tap the first contact result.
                                    // Usually it's the first clickable layout inside the ListView/RecyclerView.
                                    val listNode = roots.firstNotNullOfOrNull { findScrollable(it) }
                                    if (listNode != null) {
                                        for (i in 0 until listNode.childCount) {
                                            val child = listNode.getChild(i)
                                            val clickable = child?.let { firstClickableAncestorOrSelf(it) }
                                            if (clickable != null) {
                                                if (tapNode(clickable)) {
                                                    Log.i(tag, "Tapped first search result for $targetContactName")
                                                    contactTapped = true
                                                    lastScanAt = 0
                                                    mainHandler.postDelayed({ maybePressTarget() }, 500)
                                                    return
                                                }
                                            }
                                        }
                                    }
                                }
                            } else {
                                val searchIcon = roots.firstNotNullOfOrNull { findById(it, listOf("com.whatsapp:id/menuitem_search")) }
                                if (searchIcon != null && tapNode(searchIcon)) {
                                    Log.i(tag, "Tapped search icon")
                                    lastScanAt = 0
                                    mainHandler.postDelayed({ maybePressTarget() }, 500)
                                    return
                                } else if (attempts > 0 && attempts % 3 == 0) {
                                    val listNode = roots.firstNotNullOfOrNull { findScrollable(it) }
                                    if (listNode != null) {
                                        listNode.performAction(AccessibilityNodeInfo.ACTION_SCROLL_FORWARD)
                                        Log.i(tag, "Scrolled contact picker to find $targetContactName")
                                    }
                                }
                            }
                        }
                    }
                }

                // ── Step 2: the chat's Send button ───────────────────────────
                target = roots.firstNotNullOfOrNull { findSendButton(it) }
                // The blind bottom-right tap may ONLY fire when the message box
                // really contains text: that is the only state where WhatsApp
                // shows the Send arrow there. With an empty box that corner is
                // the MIC button — tapping it starts a stray voice recording.
                val entryHasText = roots.any {
                    findEntryField(it)?.text?.toString()?.isNotBlank() == true
                }
                if (target == null && attempts >= 6 && !dialogOpen && !dialogHandled && entryHasText) {
                    // Deterministic fallback: WhatsApp's Send arrow always sits in
                    // the bottom-right of the screen (above the keyboard / entry bar).
                    val dm = resources.displayMetrics
                    val screenW = dm.widthPixels.toFloat()
                    val screenH = dm.heightPixels.toFloat()
                    fallback = Pair(
                        (screenW * 0.92f).coerceAtMost(screenW - 8f),
                        (screenH * 0.90f).coerceAtMost(screenH - 8f)
                    )
                }
            }
            ArmMode.VOICE_CALL -> {
                // If a confirmation dialog is already open, auto-confirm it!
                val callDialogOk = dialogRoot?.let { findCallDialogPositiveButton(it) }
                    ?: roots.firstNotNullOfOrNull { findCallDialogPositiveButton(it) }
                if (callDialogOk != null) {
                    target = callDialogOk
                } else {
                    target = roots.firstNotNullOfOrNull { findCallButton(it, "voice call") }
                    if (target == null) {
                        fallback = getWhatsAppCallCoordinates(isVideo = false)
                    }
                }
            }
            ArmMode.VIDEO_CALL -> {
                val callDialogOk = dialogRoot?.let { findCallDialogPositiveButton(it) }
                    ?: roots.firstNotNullOfOrNull { findCallDialogPositiveButton(it) }
                if (callDialogOk != null) {
                    target = callDialogOk
                } else {
                    target = roots.firstNotNullOfOrNull { findCallButton(it, "video call") }
                    if (target == null) {
                        fallback = getWhatsAppCallCoordinates(isVideo = true)
                    }
                }
            }
            ArmMode.CALL_CONFIRM -> {
                val callDialogOk = dialogRoot?.let { findCallDialogPositiveButton(it) }
                    ?: roots.firstNotNullOfOrNull { findCallDialogPositiveButton(it) }
                if (callDialogOk != null) {
                    target = callDialogOk
                } else {
                    val cancelNode = dialogRoot?.let { findCancelButton(it) }
                    if (cancelNode != null) {
                        fallback = dialogPositivePoint(cancelNode, dialogRoot)
                    } else if (attempts >= 5) {
                        // No confirmation dialog appeared after ~2s; WhatsApp placed the call directly
                        Log.i(tag, "No confirmation dialog needed; WhatsApp call initiated.")
                        disarm()
                        return
                    }
                }
            }
            ArmMode.NONE -> return
        }

        var tapped = false
        if (target != null && isRecordControl(target)) {
            Log.w(tag, "Refusing to tap a record/mic control for $armMode — stray recording guard")
            target = null
        }
        if (target != null) {
            tapped = tapNode(target)
            if (tapped) {
                Log.i(tag, "Tapped $armMode button (attempt $attempts)")
            } else {
                Log.w(tag, "$armMode button found but tapNode failed (attempt $attempts)")
                if (fallback != null) {
                    tapped = dispatchTapAt(fallback.first, fallback.second)
                    if (tapped) {
                        Log.i(tag, "Coordinate fallback tap for $armMode at $fallback after node tap failed")
                    }
                }
            }
        } else if (fallback != null) {
            tapped = dispatchTapAt(fallback.first, fallback.second)
            if (tapped) {
                Log.i(tag, "Coordinate fallback tap for $armMode at $fallback")
            } else {
                Log.w(tag, "Coordinate fallback dispatch failed for $armMode")
            }
        }

        if (!tapped && target == null) {
            mainHandler.postDelayed({ maybePressTarget() }, 800)
            return
        }

        if (target != null || tapped) {
            val currentMode = armMode
            if (armMode == ArmMode.VOICE_CALL || armMode == ArmMode.VIDEO_CALL) {
                // WhatsApp may show a confirmation dialog ("Call Amma? [Cancel] [Call]").
                // Transition to CALL_CONFIRM to tap the confirm button if the dialog appears.
                armMode = ArmMode.CALL_CONFIRM
                attempts = 0
                lastScanAt = 0
                mainHandler.postDelayed({ maybePressTarget() }, 400)
                Log.i(tag, "Tapped $currentMode button, armed for CALL_CONFIRM to handle dialog")
                return
            } else if (armMode == ArmMode.CALL_CONFIRM) {
                Log.i(tag, "Auto-confirmed WhatsApp call dialog (attempt $attempts, ok=$tapped)")
                disarm()
                return
            }
            Log.i(tag, "Auto-tapped $currentMode (attempt $attempts, ok=$tapped)")
            disarm()
        }
    }

    /** Return the WhatsApp message-entry field (the text box above Send). */
    private fun findEntryField(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        val ids = listOf(
            "com.whatsapp:id/entry",
            "com.whatsapp:id/input_text",
            "com.whatsapp:id/message_input"
        )
        return findById(root, ids)
    }

    /**
     * Every window's root that ROSE is allowed to inspect: the active one plus
     * all interactive windows (WhatsApp renders dialogs in their own window, so
     * the active window alone is not enough).
     */
    private fun candidateRoots(): List<AccessibilityNodeInfo> {
        val found = LinkedHashMap<String, AccessibilityNodeInfo>()
        rootInActiveWindow?.let { if (isWhatsAppRoot(it)) found["active"] = it }
        try {
            for (window in windows) {
                val root = window.root ?: continue
                // Only WhatsApp's own windows (chat + its dialogs). The dialog
                // ROSE must answer belongs to WhatsApp, so nothing else may ever
                // be considered — a system window must never be tapped.
                if (!isWhatsAppRoot(root)) continue
                found[window.id.toString()] = root
            }
        } catch (e: Exception) {
            Log.w(tag, "Window enumeration failed: ${e.message}")
        }
        return found.values.toList()
    }

    private fun isWhatsAppRoot(root: AccessibilityNodeInfo): Boolean {
        return root.packageName?.toString()?.contains("whatsapp", ignoreCase = true) == true
    }

    /** The CANCEL button of a confirmation dialog (id first, then exact label). */
    private fun findCancelButton(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        findById(root, DIALOG_NEGATIVE_IDS)?.let {
            if (hasNegativeLabel(it)) return firstClickableAncestorOrSelf(it)
        }
        findByExactText(root, setOf("cancel"), false)?.let { return firstClickableAncestorOrSelf(it) }
        findByExactText(root, setOf("cancel"), true)?.let { return firstClickableAncestorOrSelf(it) }
        // Broader negative wording only when a dialog positive exists as well.
        val hasPairPositive =
            findByExactText(root, DIALOG_PAIR_POSITIVE_LABELS, false) != null ||
                findByExactText(root, DIALOG_PAIR_POSITIVE_LABELS, true) != null
        if (!hasPairPositive) return null
        return findByExactText(root, NEGATIVE_LABELS, false)?.let { firstClickableAncestorOrSelf(it) }
            ?: findByExactText(root, NEGATIVE_LABELS, true)?.let { firstClickableAncestorOrSelf(it) }
    }

    /**
     * Screen point of a dialog's POSITIVE button, derived from the CANCEL button
     * ROSE can actually see. Both sit on the same row; Material dialogs
     * right-align them, so "just right of CANCEL" is tried first and the
     * dialog's right edge second. The point always stays inside the dialog, so
     * it can never reach the chat (or the mic) behind it.
     */
    private fun dialogPositivePoint(
        negative: AccessibilityNodeInfo,
        dialogRoot: AccessibilityNodeInfo?,
    ): Pair<Float, Float>? {
        val nb = Rect()
        negative.getBoundsInScreen(nb)
        if (nb.isEmpty || nb.width() <= 0) return null

        val db = Rect()
        dialogRoot?.getBoundsInScreen(db)
        val screenW = resources.displayMetrics.widthPixels.toFloat()
        val screenH = resources.displayMetrics.heightPixels.toFloat()
        val rightEdge = if (db.width() > 0) db.right.toFloat() else screenW
        val leftEdge = if (db.width() > 0) db.left.toFloat() else 0f
        // Sanity: a dialog box never covers the whole screen. If "dialog" bounds
        // are full-screen, this is an activity window that merely CONTAINS
        // leftover dialog button nodes — no coordinate tap may be fired there.
        if (db.width() >= screenW * 0.98f && db.height() >= screenH * 0.98f) return null
        val rightLimit = (rightEdge - dp(10)).coerceAtLeast(leftEdge)
        val y = ((nb.top + nb.bottom) / 2f)

        val gap = (nb.width() / 2f).coerceAtLeast(dp(40).toFloat())
        var x = if (dialogCoordTaps == 0) nb.right + gap else rightLimit - dp(40)
        x = x.coerceIn(leftEdge + dp(10), rightLimit)
        if (x <= leftEdge || x >= screenW) return null
        return Pair(x, y)
    }

    /** Dispatch a raw coordinate tap (delivers even if the node isn't clickable). */
    private fun dispatchTapAt(x: Float, y: Float): Boolean {
        val path = Path().apply { moveTo(x, y) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, 80))
            .build()
        return dispatchGesture(gesture, null, null)
    }

    private fun findSendButton(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        // WhatsApp "Send" is usually a button with content-desc "Send"/"send",
        // or a view with text "Send" whose PARENT is the actual clickable button.
        val byDesc = findByText(root, "send", true)
        if (byDesc != null) return firstClickableAncestorOrSelf(byDesc)

        val byText = findByText(root, "send", false)
        if (byText != null && !byText.text.toString().contains("Send to", ignoreCase = true)) {
            return firstClickableAncestorOrSelf(byText)
        }

        // Media-composer send control: with a shared audio attached, WhatsApp
        // labels the bottom-right button "upload" (id=control_btn). Two guards
        // keep this from firing anywhere else: the node must sit in the
        // bottom-right corner, and the same screen must still show the caption
        // entry field (WhatsApp's audio PLAYER reuses the id without an entry).
        val upload = findByExactText(root, setOf("upload"), true)
            ?: findByExactText(root, setOf("upload"), false)
        if (upload != null && findEntryField(root) != null) {
            val button = firstClickableAncestorOrSelf(upload)
            if (button != null && isBottomRight(button)) return button
        }

        // Fallback: any clickable node with a "send" resource id.
        return findByContentDescOrId(root)
    }

    /** True when the node's centre sits in the bottom-right quadrant (Send/mic area). */
    private fun isBottomRight(node: AccessibilityNodeInfo): Boolean {
        val rect = Rect()
        node.getBoundsInScreen(rect)
        if (rect.isEmpty) return false
        val dm = resources.displayMetrics
        val cx = (rect.left + rect.right) / 2f
        val cy = (rect.top + rect.bottom) / 2f
        return cx > dm.widthPixels * 0.6f && cy > dm.heightPixels * 0.5f
    }

    /**
     * True for WhatsApp controls that START AN AUDIO RECORDING (the chat's mic /
     * "record voice message" / "hold to record"). ROSE must never tap those —
     * doing so left the user with a recording in progress and nothing sent.
     */
    private fun isRecordControl(node: AccessibilityNodeInfo): Boolean {
        val label = (node.contentDescription?.toString() ?: node.text?.toString() ?: "").lowercase()
        val id = (node.viewIdResourceName ?: "").lowercase()
        if (label.isEmpty() && id.isEmpty()) return false
        // "send voice message" labels are still sends
        val alsoSends = label.contains("send") || label.contains("upload")
        // WhatsApp's HOLD-to-record mic (the one that starts a stray recording).
        val recordish = label.contains("record") || label.contains("mic") ||
            label.contains("voice message") || label.contains("hold to") ||
            // The composer mic button has NO visible label at all — its id is
            // `control_btn`, the SAME id WhatsApp reuses for the Send/upload arrow.
            // This was the exact button ROSE kept tapping: visible=false and
            // identical id to the send button. Treat a label-less `control_btn`
            // as a record control unless we positively identified it as "upload".
            (id.contains("control_btn") && label.isEmpty() && !id.contains("upload")) ||
            (id.contains("control_btn") && label == "upload" && !isRealSendNode(node))
        val explicitlyNotMic = label == "upload" && id.contains("control_btn")
        return recordish && !alsoSends && !explicitlyNotMic
    }

    /** WhatsApp's Send/upload arrow: id must be control_btn AND text/desc "upload". */
    private fun isRealSendNode(node: AccessibilityNodeInfo): Boolean {
        if (node.viewIdResourceName?.lowercase()?.contains("control_btn") != true) return false
        val label = (node.contentDescription?.toString() ?: node.text?.toString() ?: "")
                .trim().lowercase()
        // "upload" = Send the attachment. Anything else sharing that id (record mic,
        // play voice message) is NOT a send control.
        return label == "upload" || label == "send" || label.contains("send")
    }

    /**
     * True when a modal confirmation dialog is on screen. Blind coordinate taps
     * must be suppressed while this is true — tapping outside a dialog cancels
     * it, which would silently drop ROSE's voice note.
     */
    private fun isDialogOpen(root: AccessibilityNodeInfo): Boolean {
        // A real confirmation dialog ALWAYS shows both halves: CANCEL and OK.
        // Requiring both — and requiring them to be VISIBLE — is what keeps a
        // normal chat window from being mistaken for a dialog. WhatsApp leaves
        // invisible `android:id/button1/button2` nodes behind after a dialog is
        // dismissed, and those leftovers previously passed the old id-only test,
        // making ROSE blind-tap into the chat (and start a voice recording).
        if (findCancelButton(root) == null) return false
        return findDialogPositiveButton(root) != null
    }

    /** Normalised label of a button node ("OK\u200e" → "ok"). */
    private fun dialogLabel(node: AccessibilityNodeInfo): String {
        val raw = node.text?.toString() ?: node.contentDescription?.toString() ?: ""
        return raw.trim().lowercase().trim('.', '!', ':', '\u200e')
    }

    /**
     * Positive button of a confirmation dialog, using ONLY dialog-specific view
     * ids (and requiring a real OK/SHARE label on the node or its child).
     *
     * The label requirement is essential: WhatsApp leaves UNLABELLED
     * `android:id/button1` nodes inside ordinary windows, and an id-only match
     * tapped one of those instead of the dialog (visible in the 10:16 log).
     */
    private fun findDialogOkById(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        findById(root, DIALOG_POSITIVE_IDS)?.let {
            if (hasPositiveLabel(it)) return firstClickableAncestorOrSelf(it)
        }
        findIdContaining(
            root,
            listOf("positive", "dialog_ok", "ok_btn", "button1", "confirm_button", "dialog_button")
        )?.let {
            if (hasPositiveLabel(it)) return firstClickableAncestorOrSelf(it)
        }
        return null
    }

    /** True when this node (or a direct child) is labelled like an OK / positive button. */
    private fun hasPositiveLabel(node: AccessibilityNodeInfo): Boolean {
        if (dialogLabel(node) in POSITIVE_LABELS) return true
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            if (dialogLabel(child) in POSITIVE_LABELS) return true
        }
        return false
    }

    /** True when this node (or a direct child) is labelled like a CANCEL button. */
    private fun hasNegativeLabel(node: AccessibilityNodeInfo): Boolean {
        val label = dialogLabel(node)
        if (label == "cancel" || label in NEGATIVE_LABELS) return true
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            val childLabel = dialogLabel(child)
            if (childLabel == "cancel" || childLabel in NEGATIVE_LABELS) return true
        }
        return false
    }

    /**
     * Positive button of WhatsApp's confirmation dialog ("Share with Arya?").
     *
     * Call this ONLY with a root that `isDialogOpen` already confirmed: the label
     * searches below must never run against a plain chat window, where an "ok"
     * message text is not a button.
     *
     * Three strategies: dialog-only view ids → exact positive label inside the
     * dialog → structural (the positive is the clickable SIBLING of CANCEL).
     * A CANCEL button is never returned.
     */
    private fun findDialogPositiveButton(dialogRoot: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        findDialogOkById(dialogRoot)?.let { return it }

        findByExactText(dialogRoot, POSITIVE_LABELS, false)?.let { return firstClickableAncestorOrSelf(it) }
        findByExactText(dialogRoot, POSITIVE_LABELS, true)?.let { return firstClickableAncestorOrSelf(it) }

        val negative = findCancelButton(dialogRoot) ?: return null
        // A button bar holds 2–6 children; a bigger container is the dialog body
        // (title etc.) and guessing there could tap the wrong thing.
        val container = negative.parent ?: return null
        if (container.childCount > 6) return null

        var best: AccessibilityNodeInfo? = null
        var bestScore = 0
        for (i in 0 until container.childCount) {
            val child = container.getChild(i) ?: continue
            if (child == negative) continue
            val label = dialogLabel(child)
            val vid = (child.viewIdResourceName ?: "").lowercase()
            val score = when {
                vid.contains("positive") || vid.contains("ok") || vid.contains("button1") ||
                    vid.contains("confirm") -> 4
                label in POSITIVE_LABELS -> 3
                label.isEmpty() || label in NEGATIVE_LABELS -> 0
                else -> 1
            }
            if (score > bestScore) {
                bestScore = score
                best = child
            }
        }
        if (best == null || bestScore == 0) return null
        return firstClickableAncestorOrSelf(best)
    }

    /** Depth-first search for a node whose text/content-desc EQUALS a needle. */
    /** "OK|id=cancel_btn|CANCEL" style dump of a dialog's clickable labels. */
    private fun describeButtons(root: AccessibilityNodeInfo): String {
        val labels = ArrayList<String>()
        collectButtonLabels(root, labels, 8)
        return if (labels.isEmpty()) "(none found)" else labels.joinToString(" | ")
    }

    private fun collectButtonLabels(node: AccessibilityNodeInfo, out: MutableList<String>, limit: Int) {
        if (out.size >= limit) return
        val label = dialogLabel(node)
        val clickable = node.isClickable || node.parent?.isClickable == true
        if (label.isNotEmpty() && clickable) {
            val id = node.viewIdResourceName?.substringAfterLast('/') ?: ""
            out.add(if (id.isNotEmpty()) "$label(id=$id)" else label)
        }
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            collectButtonLabels(child, out, limit)
        }
    }

    private fun findByExactText(
        node: AccessibilityNodeInfo,
        needles: Set<String>,
        desc: Boolean,
    ): AccessibilityNodeInfo? {
        val value = (if (desc) node.contentDescription?.toString() else node.text?.toString())
            ?.trim()?.lowercase()?.trim('.', '!', ':', '\u200e')
        if (value != null && value in needles && node.isVisibleToUser) return node
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            findByExactText(child, needles, desc)?.let { return it }
        }
        return null
    }

    /** If a node is clickable/actionable return it; otherwise walk up to the
     *  nearest clickable ancestor (the real tappable button). */
    private fun firstClickableAncestorOrSelf(node: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        var cur: AccessibilityNodeInfo? = node
        while (cur != null) {
            if (cur.isClickable) return cur
            val actions = cur.actionList
            if (actions?.contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK) == true) {
                return cur
            }
            cur = cur.parent
        }
        return node
    }

    private fun findByText(node: AccessibilityNodeInfo, needle: String, desc: Boolean): AccessibilityNodeInfo? {
        if (node == null) return null
        val value = if (desc) node.contentDescription?.toString() else node.text?.toString()
        if (value != null && value.lowercase().contains(needle.lowercase())) {
            val r = Rect()
            node.getBoundsInScreen(r)
            val visible = node.isVisibleToUser || (!r.isEmpty && r.width() > 0 && r.height() > 0)
            if (visible) {
                if (needle == "call" && value.lowercase().contains("video")) {
                    // skip video call when searching for a generic call button
                } else {
                    return node
                }
            }
        }
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            val found = findByText(child, needle, desc)
            if (found != null) return found
        }
        return null
    }

    private val CALL_DIALOG_POSITIVE_LABELS = setOf(
        "call", "voice call", "video call", "start", "start voice call", "start video call", "ok", "okay", "yes", "continue", "confirm"
    )

    private fun findCallDialogPositiveButton(dialogRoot: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        val callDialogIds = listOf(
            "android:id/button1",
            "com.whatsapp:id/ok_btn",
            "com.whatsapp:id/positive_button",
            "com.whatsapp:id/dialog_button_positive",
            "com.whatsapp:id/dialog_positive_button",
            "com.whatsapp:id/button_positive",
            "com.whatsapp:id/confirm_button",
            "com.whatsapp:id/btn_call",
            "com.whatsapp:id/call_button"
        )
        findById(dialogRoot, callDialogIds)?.let {
            return firstClickableAncestorOrSelf(it)
        }
        findByExactText(dialogRoot, CALL_DIALOG_POSITIVE_LABELS, false)?.let { return firstClickableAncestorOrSelf(it) }
        findByExactText(dialogRoot, CALL_DIALOG_POSITIVE_LABELS, true)?.let { return firstClickableAncestorOrSelf(it) }

        val negative = findCancelButton(dialogRoot)
        if (negative != null) {
            val container = negative.parent
            if (container != null && container.childCount in 2..6) {
                for (i in 0 until container.childCount) {
                    val child = container.getChild(i) ?: continue
                    if (child == negative) continue
                    val label = dialogLabel(child)
                    val vid = (child.viewIdResourceName ?: "").lowercase()
                    if (vid.contains("button1") || vid.contains("positive") || vid.contains("call") || vid.contains("ok") || label in CALL_DIALOG_POSITIVE_LABELS) {
                        return firstClickableAncestorOrSelf(child)
                    }
                }
            }
        }
        return null
    }

    private fun hasCallPositiveLabel(node: AccessibilityNodeInfo): Boolean {
        if (dialogLabel(node) in CALL_DIALOG_POSITIVE_LABELS) return true
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            if (dialogLabel(child) in CALL_DIALOG_POSITIVE_LABELS) return true
        }
        return false
    }

    /** Locate WhatsApp's voice/video call icon (content-desc/text/resource-id). */
    private fun findCallButton(root: AccessibilityNodeInfo, needle: String): AccessibilityNodeInfo? {
        val isVideo = needle.contains("video")
        
        // 1. By ID first (modern + legacy WhatsApp)
        val ids = if (isVideo) listOf(
            "com.whatsapp:id/menuitem_video_call",
            "com.whatsapp:id/action_video_call",
            "com.whatsapp:id/video_call",
            "com.whatsapp:id/call_video",
            "com.whatsapp:id/video_call_button",
            "com.whatsapp:id/action_call_video",
            "com.whatsapp:id/btn_video_call",
            "com.whatsapp:id/conversational_bottom_bar_call_button",
            "com.whatsapp:id/call_button"
        ) else listOf(
            "com.whatsapp:id/menuitem_call",
            "com.whatsapp:id/menuitem_voice_call",
            "com.whatsapp:id/action_call",
            "com.whatsapp:id/action_call_voice",
            "com.whatsapp:id/voice_call",
            "com.whatsapp:id/call_voice",
            "com.whatsapp:id/voice_call_button",
            "com.whatsapp:id/voice_call_btn",
            "com.whatsapp:id/btn_call",
            "com.whatsapp:id/call",
            "com.whatsapp:id/conversational_bottom_bar_call_button",
            "com.whatsapp:id/call_button"
        )
        val byId = findById(root, ids)
        if (byId != null) return firstClickableAncestorOrSelf(byId)

        // 2. By contentDescription / text in header
        val descVariations = if (isVideo) {
            listOf("video call", "call video", "video", "videochat", "video chat", "start video call")
        } else {
            listOf("voice call", "call voice", "audio call", "start voice call", "call", "voice")
        }
        for (desc in descVariations) {
            val byDesc = findByText(root, desc, true)
            if (byDesc != null) {
                if (desc in setOf("call", "voice") && !isInHeader(byDesc)) {
                    continue
                }
                return firstClickableAncestorOrSelf(byDesc)
            }
            val byText = findByText(root, desc, false)
            if (byText != null) {
                if (desc in setOf("call", "voice") && !isInHeader(byText)) {
                    continue
                }
                return firstClickableAncestorOrSelf(byText)
            }
        }

        // 3. Header inspection fallback
        val headerNode = findHeaderCallNode(root, isVideo)
        if (headerNode != null) return firstClickableAncestorOrSelf(headerNode)

        // 4. Structural scan of top right action items in toolbar
        val actionButtons = findTopHeaderActionButtons(root)
        if (actionButtons.isNotEmpty()) {
            if (isVideo) {
                return firstClickableAncestorOrSelf(actionButtons.first())
            } else {
                // If 3 buttons [Video, Voice, Overflow], voice is index 1
                // If 2 buttons [Voice, Overflow], voice is index 0
                val targetIndex = if (actionButtons.size >= 3) 1 else 0
                return firstClickableAncestorOrSelf(actionButtons[targetIndex])
            }
        }

        return null
    }

    private fun findTopHeaderActionButtons(root: AccessibilityNodeInfo): List<AccessibilityNodeInfo> {
        val dm = resources.displayMetrics
        val screenH = dm.heightPixels
        val screenW = dm.widthPixels
        val buttons = ArrayList<AccessibilityNodeInfo>()

        fun walk(node: AccessibilityNodeInfo?) {
            if (node == null) return
            val rect = Rect()
            node.getBoundsInScreen(rect)
            if (!rect.isEmpty && rect.centerY() < screenH * 0.22f && rect.centerX() > screenW * 0.45f) {
                val clickable = node.isClickable || node.actionList?.contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK) == true
                if (clickable && rect.width() in dp(20)..dp(90) && rect.height() in dp(20)..dp(90)) {
                    buttons.add(node)
                }
            }
            for (i in 0 until node.childCount) {
                walk(node.getChild(i))
            }
        }
        walk(root)
        buttons.sortBy {
            val r = Rect()
            it.getBoundsInScreen(r)
            r.centerX()
        }
        return buttons
    }

    private fun isInHeader(node: AccessibilityNodeInfo): Boolean {
        val rect = Rect()
        node.getBoundsInScreen(rect)
        if (rect.isEmpty) return false
        val screenH = resources.displayMetrics.heightPixels
        return rect.centerY() < screenH * 0.20f
    }

    private fun findHeaderCallNode(root: AccessibilityNodeInfo, isVideo: Boolean): AccessibilityNodeInfo? {
        val rect = Rect()
        root.getBoundsInScreen(rect)
        val screenH = resources.displayMetrics.heightPixels
        val inHeader = rect.centerY() < screenH * 0.20f

        val vid = (root.viewIdResourceName ?: "").lowercase()
        val desc = (root.contentDescription?.toString() ?: "").lowercase()
        val text = (root.text?.toString() ?: "").lowercase()

        val matchesCall = (vid.contains("call") || desc.contains("call") || text.contains("call"))
        val matchesVideo = (vid.contains("video") || desc.contains("video") || text.contains("video"))

        if (inHeader && root.isVisibleToUser) {
            if (isVideo && matchesCall && matchesVideo) return root
            if (!isVideo && matchesCall && !matchesVideo) return root
        }

        for (i in 0 until root.childCount) {
            val child = root.getChild(i) ?: continue
            val found = findHeaderCallNode(child, isVideo)
            if (found != null) return found
        }
        return null
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private fun statusBarHeightPx(): Int {
        return try {
            val res = resources.getIdentifier("status_bar_height", "dimen", "android")
            if (res > 0) resources.getDimensionPixelSize(res) else dp(24)
        } catch (e: Exception) {
            dp(24)
        }
    }

    private fun findScrollable(node: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        if (node.isScrollable) return node
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            val found = findScrollable(child)
            if (found != null) return found
        }
        return null
    }

    private fun findByContentDescOrId(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        // Try common WhatsApp send-button resource ids.
        val ids = listOf(
            "com.whatsapp:id/send",
            "com.whatsapp:id/fab_send"
        )
        val button = findById(root, ids)?.let { firstClickableAncestorOrSelf(it) }
        
        if (button != null) {
            // STRAY RECORDING GUARD: If this button is on the chat screen,
            // it is ONLY a send button if the entry field has text.
            // If the entry field is empty, it's the mic button!
            val entryField = findEntryField(root)
            if (entryField != null && entryField.text?.toString()?.isNotBlank() != true) {
                // Chat screen with empty text box -> it's the mic button. Reject it.
                return null
            }
        }
        
        return button
    }

    private fun findById(node: AccessibilityNodeInfo, ids: List<String>): AccessibilityNodeInfo? {
        if (node == null) return null
        val vid = node.viewIdResourceName
        if (vid != null && ids.any { it.equals(vid, ignoreCase = true) }) {
            val r = Rect()
            node.getBoundsInScreen(r)
            if (node.isVisibleToUser || (!r.isEmpty && r.width() > 0 && r.height() > 0)) {
                return node
            }
        }
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            val found = findById(child, ids)
            if (found != null) return found
        }
        return null
    }

    /** Depth-first search for a node whose view id CONTAINS any of `needles`. */
    private fun findIdContaining(node: AccessibilityNodeInfo, needles: List<String>): AccessibilityNodeInfo? {
        val vid = node.viewIdResourceName?.lowercase()
        if (vid != null && needles.any { vid.contains(it) }) {
            return node
        }
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            findIdContaining(child, needles)?.let { return it }
        }
        return null
    }

    /** Tap a node: try ACTION_CLICK first (most robust), fall back to a screen
     *  gesture at the node's centre. Returns true if a tap was dispatched. */
    private fun tapNode(node: AccessibilityNodeInfo): Boolean {
        // 1) Direct accessibility click (works even on some hardened layouts).
        try {
            if (node.isClickable &&
                node.performAction(AccessibilityNodeInfo.ACTION_CLICK)
            ) {
                return true
            }
        } catch (e: Exception) {
            Log.w(tag, "ACTION_CLICK failed: ${e.message}")
        }

        // 2) Coordinates gesture (needs canPerformGestures=true).
        try {
            val rect = Rect()
            node.getBoundsInScreen(rect)
            if (rect.isEmpty || rect.right <= rect.left || rect.bottom <= rect.top) return false
            val cx = (rect.left + rect.right) / 2f
            val cy = (rect.top + rect.bottom) / 2f

            val path = Path().apply { moveTo(cx, cy) }
            val gesture = GestureDescription.Builder()
                .addStroke(GestureDescription.StrokeDescription(path, 0, 80))
                .build()
            return dispatchGesture(gesture, null, null)
        } catch (e: Exception) {
            Log.w(tag, "dispatchGesture failed: ${e.message}")
        }
        return false
    }

    /** Called from Flutter to arm the auto-tap before opening a WhatsApp deep link. */
    override fun onInterrupt() {}

    override fun onUnbind(intent: Intent?): Boolean {
        disarm()
        return super.onUnbind(intent)
    }

    private fun disarm() {
        armMode = ArmMode.NONE
        attempts = 0
        dialogHandled = false
        dialogCoordTaps = 0
    }
}
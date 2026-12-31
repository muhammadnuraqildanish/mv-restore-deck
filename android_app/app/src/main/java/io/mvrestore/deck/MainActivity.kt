package io.mvrestore.deck

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Message
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.JsResult
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.TextView
import androidx.activity.BackEventCompat
import androidx.activity.OnBackPressedCallback
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.coordinatorlayout.widget.CoordinatorLayout
import androidx.core.content.ContextCompat
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.updatePadding
import androidx.dynamicanimation.animation.DynamicAnimation
import androidx.dynamicanimation.animation.SpringAnimation
import androidx.dynamicanimation.animation.SpringForce
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.color.DynamicColors
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.materialswitch.MaterialSwitch
import com.google.android.material.progressindicator.LinearProgressIndicator
import com.google.android.material.snackbar.Snackbar
import org.json.JSONObject

/**
 * Native Android Material Design 3 host for MV Restore Deck.
 *
 * Preserves 100% of MV Restore Deck's 2000s-modern Titanium & Silver Deck UI design
 * while upgrading the native Android platform layer with:
 * - Android 12+ SplashScreen API + Material 3 Spring physics animations
 * - True Edge-to-Edge system bars synced live to Titanium / Silver Deck
 * - Android 14/15/16 Predictive Back gesture physics with spring bounce-back
 * - Chrome Custom Tabs for Google OAuth 2.0 PKCE & external links
 * - Native Material 3 Modal Bottom Sheet (Android Deck Controls)
 * - Native Material 3 Snackbars, MaterialAlertDialogs, Sharesheet & Haptics
 * - Android Home-Screen Launcher Shortcuts & Live Progress Notifications
 */
class MainActivity : AppCompatActivity() {

    companion object {
        private const val PREFS_NAME = "mv_restore_android_prefs"
        private const val KEY_HAPTICS = "haptics_enabled"
        private const val KEY_KEEP_AWAKE = "keep_screen_awake"
        private const val KEY_DYNAMIC_COLOR = "dynamic_color_enabled"
    }

    private lateinit var rootContainer: CoordinatorLayout
    private lateinit var webView: WebView
    private lateinit var splashOverlay: View
    private lateinit var splashCard: MaterialCardView
    private lateinit var bootProgress: LinearProgressIndicator
    private lateinit var bootStatus: TextView
    private lateinit var retryButton: MaterialButton

    private var loadedUrl: String? = null
    private var pageReady: Boolean = false
    private var pendingNavigateView: String? = null
    private var currentTheme: String = "titanium"
    private var filePathCallback: ValueCallback<Array<Uri>>? = null

    private val prefs by lazy { getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE) }
    private val urlBridge by lazy { AndroidUrlBridge(applicationContext) }

    private val filePickerLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val callback = filePathCallback
        filePathCallback = null
        if (callback == null) return@registerForActivityResult

        if (result.resultCode != Activity.RESULT_OK || result.data == null) {
            callback.onReceiveValue(null)
            return@registerForActivityResult
        }

        val data = result.data
        val uris = mutableListOf<Uri>()
        val clip = data?.clipData
        if (clip != null && clip.itemCount > 0) {
            for (i in 0 until clip.itemCount) {
                clip.getItemAt(i)?.uri?.let { uris.add(it) }
            }
        } else {
            data?.data?.let { uris.add(it) }
        }
        callback.onReceiveValue(if (uris.isEmpty()) null else uris.toTypedArray())
    }

    private val notifPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {
        // Service continues running regardless of notification permission outcome.
    }

    private val serviceListener: (String?, String?) -> Unit = { url, error ->
        when {
            !url.isNullOrBlank() -> onServerReady(url)
            !error.isNullOrBlank() -> onServerError(error)
        }
    }

    inner class DeckJsBridge {
        @JavascriptInterface
        fun isNativeApk(): Boolean = true

        @JavascriptInterface
        fun setTheme(theme: String) {
            runOnUiThread { applySystemBarTheme(theme) }
        }

        @JavascriptInterface
        fun openExternal(url: String) {
            runOnUiThread { urlBridge.openExternalUrl(url) }
        }

        @JavascriptInterface
        fun haptic(kind: String) {
            runOnUiThread { triggerHaptic(kind) }
        }

        @JavascriptInterface
        fun showSnackbar(message: String, tone: String) {
            runOnUiThread { showMaterialSnackbar(message, tone) }
        }

        @JavascriptInterface
        fun shareText(title: String, text: String) {
            runOnUiThread { openNativeSharesheet(title, text) }
        }

        @JavascriptInterface
        fun openNativeControls() {
            runOnUiThread {
                triggerHaptic("tap")
                showAndroidControlsSheet()
            }
        }

        @JavascriptInterface
        fun updateJobNotification(title: String, detail: String, running: Boolean, chunks: Int) {
            StudioService.updateJobNotification(title, detail, running, chunks)
        }

        @JavascriptInterface
        fun stopServiceAndExit() {
            runOnUiThread { confirmStopServerAndExit() }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        val splashScreen = installSplashScreen()
        // Smooth Material 3 spring exit when handing off from OS SplashScreen to our boot card
        splashScreen.setOnExitAnimationListener { provider ->
            val iconView = try {
                provider.iconView
            } catch (_: Exception) {
                null
            }
            if (iconView != null) {
                SpringAnimation(iconView, DynamicAnimation.SCALE_X, 1.15f).apply {
                    spring.stiffness = SpringForce.STIFFNESS_LOW
                    spring.dampingRatio = SpringForce.DAMPING_RATIO_MEDIUM_BOUNCY
                    start()
                }
                SpringAnimation(iconView, DynamicAnimation.SCALE_Y, 1.15f).apply {
                    spring.stiffness = SpringForce.STIFFNESS_LOW
                    spring.dampingRatio = SpringForce.DAMPING_RATIO_MEDIUM_BOUNCY
                    start()
                }
            }
            provider.view.animate()
                .alpha(0f)
                .setDuration(200L)
                .withEndAction { provider.remove() }
                .start()
        }

        // Optional Material You dynamic color for native Android dialogs/switches ONLY (OFF by default
        // so MV Restore Deck's exact 2000s Titanium & VFD Cyan visual identity stays untouched).
        if (prefs.getBoolean(KEY_DYNAMIC_COLOR, false)) {
            DynamicColors.applyToActivityIfAvailable(this)
        }

        super.onCreate(savedInstanceState)
        applySystemBarTheme("titanium")
        setContentView(R.layout.activity_main)

        rootContainer = findViewById(R.id.root_container)
        webView = findViewById(R.id.studio_webview)
        splashOverlay = findViewById(R.id.splash_overlay)
        splashCard = findViewById(R.id.splash_card)
        bootProgress = findViewById(R.id.boot_progress)
        bootStatus = findViewById(R.id.boot_status)
        retryButton = findViewById(R.id.btn_retry_boot)

        applyKeepAwakeFlag(prefs.getBoolean(KEY_KEEP_AWAKE, false))
        animateBootCardEntrance()
        setupWindowInsets()
        configureWebView()
        setupPredictiveBackNavigation()

        retryButton.setOnClickListener {
            triggerHaptic("tap")
            retryButton.visibility = View.GONE
            bootProgress.visibility = View.VISIBLE
            bootStatus.text = getString(R.string.boot_status_starting)
            startStudioService()
        }

        if (handleIncomingIntent(intent)) {
            return
        }

        requestNotificationPermissionIfNeeded()
        StudioService.addListener(serviceListener)
        startStudioService()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingIntent(intent)
    }

    override fun onDestroy() {
        StudioService.removeListener(serviceListener)
        filePathCallback?.onReceiveValue(null)
        filePathCallback = null
        webView.destroy()
        super.onDestroy()
    }

    /** Returns true if the activity is shutting down immediately (e.g. Stop Server shortcut). */
    private fun handleIncomingIntent(intent: Intent?): Boolean {
        val uri = intent?.data ?: return false
        if (uri.scheme != "mvrestoredeck") return false

        when (uri.host?.lowercase()) {
            "oauth-done" -> {
                triggerHaptic("confirm")
                if (pageReady) {
                    webView.post {
                        webView.evaluateJavascript("window.dispatchEvent(new Event('focus'));", null)
                    }
                    showMaterialSnackbar("Google Colab API authorized!", "ok")
                }
            }
            "view" -> {
                val target = uri.pathSegments.firstOrNull()?.lowercase() ?: "restore"
                if (pageReady) {
                    navigateWebViewTo(target)
                } else {
                    pendingNavigateView = target
                }
            }
            "action" -> {
                if (uri.pathSegments.firstOrNull()?.lowercase() == "stop") {
                    stopServiceNowAndExit()
                    return true
                }
            }
        }
        return false
    }

    private fun navigateWebViewTo(viewName: String) {
        val quoted = JSONObject.quote(viewName)
        webView.post {
            webView.evaluateJavascript(
                "window.AndroidDeckNavigate && window.AndroidDeckNavigate($quoted);",
                null,
            )
        }
    }

    private fun animateBootCardEntrance() {
        splashCard.scaleX = 0.92f
        splashCard.scaleY = 0.92f
        splashCard.alpha = 0f
        splashCard.animate().alpha(1f).setDuration(240L).start()
        SpringAnimation(splashCard, DynamicAnimation.SCALE_X, 1f).apply {
            spring.stiffness = SpringForce.STIFFNESS_LOW
            spring.dampingRatio = SpringForce.DAMPING_RATIO_MEDIUM_BOUNCY
            start()
        }
        SpringAnimation(splashCard, DynamicAnimation.SCALE_Y, 1f).apply {
            spring.stiffness = SpringForce.STIFFNESS_LOW
            spring.dampingRatio = SpringForce.DAMPING_RATIO_MEDIUM_BOUNCY
            start()
        }
    }

    private fun setupWindowInsets() {
        ViewCompat.setOnApplyWindowInsetsListener(rootContainer) { view, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime()
            )
            view.updatePadding(
                left = bars.left,
                top = bars.top,
                right = bars.right,
                bottom = bars.bottom,
            )
            insets
        }
    }

    private fun requestNotificationPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) {
                notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    private fun startStudioService() {
        val intent = Intent(this, StudioService::class.java).apply {
            action = StudioService.ACTION_START
        }
        ContextCompat.startForegroundService(this, intent)
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun configureWebView() {
        webView.setBackgroundColor(Color.parseColor("#1C2128"))
        webView.overScrollMode = View.OVER_SCROLL_IF_CONTENT_SCROLLS

        val settings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.databaseEnabled = true
        settings.allowFileAccess = true
        settings.allowContentAccess = true
        settings.mediaPlaybackRequiresUserGesture = false
        settings.useWideViewPort = true
        settings.loadWithOverviewMode = true
        settings.builtInZoomControls = false
        settings.displayZoomControls = false
        settings.setSupportMultipleWindows(true)
        settings.cacheMode = WebSettings.LOAD_DEFAULT

        webView.addJavascriptInterface(DeckJsBridge(), "AndroidDeck")

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(
                view: WebView?,
                request: WebResourceRequest?,
            ): Boolean {
                val uri = request?.url ?: return false
                val host = uri.host?.lowercase() ?: ""
                if (host == "127.0.0.1" || host == "localhost") {
                    return false
                }
                urlBridge.openExternalUrl(uri.toString())
                return true
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                pageReady = true
                if (webView.visibility != View.VISIBLE) {
                    webView.alpha = 0f
                    webView.scaleX = 0.985f
                    webView.scaleY = 0.985f
                    webView.visibility = View.VISIBLE

                    // Material 3 emphasized spring reveal of the Studio Deck
                    webView.animate().alpha(1f).setDuration(240L).start()
                    SpringAnimation(webView, DynamicAnimation.SCALE_X, 1f).apply {
                        spring.stiffness = SpringForce.STIFFNESS_MEDIUM
                        spring.dampingRatio = SpringForce.DAMPING_RATIO_NO_BOUNCY
                        start()
                    }
                    SpringAnimation(webView, DynamicAnimation.SCALE_Y, 1f).apply {
                        spring.stiffness = SpringForce.STIFFNESS_MEDIUM
                        spring.dampingRatio = SpringForce.DAMPING_RATIO_NO_BOUNCY
                        start()
                    }

                    splashCard.animate()
                        .scaleX(1.04f)
                        .scaleY(1.04f)
                        .alpha(0f)
                        .setDuration(220L)
                        .start()
                    splashOverlay.animate()
                        .alpha(0f)
                        .setDuration(240L)
                        .withEndAction { splashOverlay.visibility = View.GONE }
                        .start()
                }
                pendingNavigateView?.let { target ->
                    pendingNavigateView = null
                    navigateWebViewTo(target)
                }
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView?,
                callback: ValueCallback<Array<Uri>>?,
                params: FileChooserParams?,
            ): Boolean {
                triggerHaptic("tap")
                filePathCallback?.onReceiveValue(null)
                filePathCallback = callback

                val allowMultiple = params?.mode == FileChooserParams.MODE_OPEN_MULTIPLE
                val openIntent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, allowMultiple)
                }

                return try {
                    filePickerLauncher.launch(Intent.createChooser(openIntent, "Select file"))
                    true
                } catch (_: Exception) {
                    filePathCallback?.onReceiveValue(null)
                    filePathCallback = null
                    false
                }
            }

            override fun onCreateWindow(
                view: WebView?,
                isDialog: Boolean,
                isUserGesture: Boolean,
                resultMsg: Message?,
            ): Boolean {
                val href = view?.hitTestResult?.extra
                if (!href.isNullOrBlank()) {
                    urlBridge.openExternalUrl(href)
                }
                return false
            }

            override fun onJsAlert(
                view: WebView?,
                url: String?,
                message: String?,
                result: JsResult?,
            ): Boolean {
                if (isFinishing || isDestroyed) {
                    result?.confirm()
                    return true
                }
                var handled = false
                MaterialAlertDialogBuilder(this@MainActivity)
                    .setTitle(R.string.app_name)
                    .setMessage(message ?: "")
                    .setPositiveButton(android.R.string.ok) { _, _ ->
                        if (!handled) {
                            handled = true
                            result?.confirm()
                        }
                    }
                    .setOnDismissListener {
                        if (!handled) {
                            handled = true
                            result?.confirm()
                        }
                    }
                    .show()
                return true
            }

            override fun onJsConfirm(
                view: WebView?,
                url: String?,
                message: String?,
                result: JsResult?,
            ): Boolean {
                if (isFinishing || isDestroyed) {
                    result?.cancel()
                    return true
                }
                var handled = false
                MaterialAlertDialogBuilder(this@MainActivity)
                    .setTitle(R.string.app_name)
                    .setMessage(message ?: "")
                    .setPositiveButton(android.R.string.ok) { _, _ ->
                        if (!handled) {
                            handled = true
                            triggerHaptic("confirm")
                            result?.confirm()
                        }
                    }
                    .setNegativeButton(android.R.string.cancel) { _, _ ->
                        if (!handled) {
                            handled = true
                            result?.cancel()
                        }
                    }
                    .setOnCancelListener {
                        if (!handled) {
                            handled = true
                            result?.cancel()
                        }
                    }
                    .setOnDismissListener {
                        if (!handled) {
                            handled = true
                            result?.cancel()
                        }
                    }
                    .show()
                return true
            }
        }
    }

    /**
     * Android 14 / 15 / 16 Predictive Back gesture physics with spring bounce-back.
     */
    private fun setupPredictiveBackNavigation() {
        val density = resources.displayMetrics.density
        val maxShiftPx = 22f * density

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackProgressed(backEvent: BackEventCompat) {
                if (webView.visibility != View.VISIBLE) return
                val p = backEvent.progress.coerceIn(0f, 1f)
                val scale = 1f - (0.055f * p)
                val dir = if (backEvent.swipeEdge == BackEventCompat.EDGE_LEFT) 1f else -1f
                webView.scaleX = scale
                webView.scaleY = scale
                webView.translationX = dir * maxShiftPx * p
            }

            override fun handleOnBackCancelled() {
                springResetWebViewTransform()
            }

            override fun handleOnBackPressed() {
                springResetWebViewTransform()
                triggerHaptic("tick")
                if (webView.visibility == View.VISIBLE) {
                    webView.evaluateJavascript(
                        "(function(){return window.AndroidDeckHandleBack ? Boolean(window.AndroidDeckHandleBack()) : false;})()"
                    ) { result ->
                        if (result == "true") {
                            return@evaluateJavascript
                        }
                        if (webView.canGoBack()) {
                            webView.goBack()
                        } else {
                            // Keep Foreground Service alive for active Colab GPU restores
                            moveTaskToBack(true)
                        }
                    }
                } else {
                    moveTaskToBack(true)
                }
            }
        })
    }

    private fun springResetWebViewTransform() {
        SpringAnimation(webView, DynamicAnimation.SCALE_X, 1f).apply {
            spring.stiffness = SpringForce.STIFFNESS_MEDIUM
            spring.dampingRatio = SpringForce.DAMPING_RATIO_MEDIUM_BOUNCY
            start()
        }
        SpringAnimation(webView, DynamicAnimation.SCALE_Y, 1f).apply {
            spring.stiffness = SpringForce.STIFFNESS_MEDIUM
            spring.dampingRatio = SpringForce.DAMPING_RATIO_MEDIUM_BOUNCY
            start()
        }
        SpringAnimation(webView, DynamicAnimation.TRANSLATION_X, 0f).apply {
            spring.stiffness = SpringForce.STIFFNESS_MEDIUM
            spring.dampingRatio = SpringForce.DAMPING_RATIO_MEDIUM_BOUNCY
            start()
        }
    }

    private fun onServerReady(url: String) {
        if (loadedUrl == url) return
        loadedUrl = url
        bootStatus.text = "Connecting to $url …"
        webView.loadUrl(url)
    }

    private fun onServerError(error: String) {
        bootProgress.visibility = View.GONE
        retryButton.visibility = View.VISIBLE
        bootStatus.text = "Startup failed:\n$error"
        triggerHaptic("reject")
    }

    private fun applySystemBarTheme(theme: String) {
        val isSilver = theme.equals("silver", ignoreCase = true)
        currentTheme = if (isSilver) "silver" else "titanium"
        StudioService.currentTheme = currentTheme

        val statusColor = Color.parseColor(if (isSilver) "#D9DFE7" else "#252B33")
        val navColor = Color.parseColor(if (isSilver) "#D9DFE7" else "#1C2128")

        if (isSilver) {
            enableEdgeToEdge(
                statusBarStyle = SystemBarStyle.light(statusColor, statusColor),
                navigationBarStyle = SystemBarStyle.light(navColor, navColor),
            )
        } else {
            enableEdgeToEdge(
                statusBarStyle = SystemBarStyle.dark(statusColor),
                navigationBarStyle = SystemBarStyle.dark(navColor),
            )
        }

        if (::rootContainer.isInitialized) {
            rootContainer.setBackgroundColor(Color.parseColor(if (isSilver) "#E6EBF1" else "#1C2128"))
            webView.setBackgroundColor(Color.parseColor(if (isSilver) "#E6EBF1" else "#1C2128"))
        }
    }

    private fun triggerHaptic(kind: String) {
        if (!prefs.getBoolean(KEY_HAPTICS, true)) return
        val constant = when (kind.lowercase()) {
            "confirm" -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                HapticFeedbackConstants.CONFIRM
            } else {
                HapticFeedbackConstants.VIRTUAL_KEY
            }
            "reject", "error" -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                HapticFeedbackConstants.REJECT
            } else {
                HapticFeedbackConstants.LONG_PRESS
            }
            "tick" -> HapticFeedbackConstants.CLOCK_TICK
            "heavy" -> HapticFeedbackConstants.LONG_PRESS
            else -> HapticFeedbackConstants.KEYBOARD_TAP
        }
        rootContainer.performHapticFeedback(constant)
    }

    private fun showMaterialSnackbar(message: String, tone: String) {
        if (message.isBlank() || isFinishing || isDestroyed) return
        val isSilver = currentTheme == "silver"
        val bgHex = when (tone.lowercase()) {
            "err", "error" -> if (isSilver) "#7F1D1D" else "#451A1F"
            "warn" -> if (isSilver) "#78350F" else "#3F2B13"
            "ok", "success" -> if (isSilver) "#0F3D3E" else "#123438"
            else -> if (isSilver) "#252B33" else "#2D343E"
        }
        val actionHex = when (tone.lowercase()) {
            "err", "error" -> "#FCA5A5"
            "warn" -> "#FCD34D"
            else -> "#5EEAD4"
        }

        val snackbar = Snackbar.make(rootContainer, message, Snackbar.LENGTH_SHORT)
            .setBackgroundTint(Color.parseColor(bgHex))
            .setTextColor(Color.parseColor("#E6EDF3"))
            .setActionTextColor(Color.parseColor(actionHex))
            .setAction("OK") { }

        // Keep snackbar elevated above the Handheld Bottom Hardware Dock
        val snackView = snackbar.view
        val lp = snackView.layoutParams as? ViewGroup.MarginLayoutParams
        if (lp != null) {
            val dockOffset = (74 * resources.displayMetrics.density).toInt()
            val sideMargin = (12 * resources.displayMetrics.density).toInt()
            lp.setMargins(sideMargin, lp.topMargin, sideMargin, dockOffset)
            snackView.layoutParams = lp
        }
        snackbar.show()
    }

    private fun openNativeSharesheet(title: String, text: String) {
        if (text.isBlank()) return
        triggerHaptic("tap")
        val sendIntent = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_SUBJECT, title.ifBlank { "MV Restore Deck" })
            putExtra(Intent.EXTRA_TEXT, text)
        }
        startActivity(Intent.createChooser(sendIntent, title.ifBlank { "Share from MV Restore Deck" }))
    }

    private fun applyKeepAwakeFlag(enabled: Boolean) {
        if (enabled) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    /**
     * Native Material 3 Modal Bottom Sheet styled in MV Restore Deck's exact Titanium / Silver Deck
     * surface tokens (with drag handle, predictive back scaling, and native MaterialSwitch controls).
     */
    private fun showAndroidControlsSheet() {
        if (isFinishing || isDestroyed) return
        val dialog = BottomSheetDialog(this)
        val view = layoutInflater.inflate(R.layout.dialog_android_controls, null)
        dialog.setContentView(view)

        val isSilver = currentTheme == "silver"
        val bgColor = ContextCompat.getColor(this, if (isSilver) R.color.silver_bar else R.color.titanium_bar)
        val cardColor = ContextCompat.getColor(this, if (isSilver) R.color.silver_panel else R.color.titanium_panel)
        val outlineColor = ContextCompat.getColor(this, if (isSilver) R.color.silver_outline else R.color.titanium_outline)
        val titleColor = ContextCompat.getColor(this, if (isSilver) R.color.accent_blue else R.color.vfd_cyan)
        val textColor = ContextCompat.getColor(this, if (isSilver) R.color.silver_text else R.color.titanium_text)
        val mutedColor = ContextCompat.getColor(this, if (isSilver) R.color.silver_muted else R.color.titanium_muted)

        view.setBackgroundColor(bgColor)
        view.findViewById<TextView>(R.id.sheet_title).setTextColor(titleColor)
        view.findViewById<TextView>(R.id.sheet_subtitle).setTextColor(mutedColor)
        view.findViewById<TextView>(R.id.sheet_server_label).setTextColor(mutedColor)

        val urlTextView = view.findViewById<TextView>(R.id.sheet_server_url)
        val liveUrl = loadedUrl ?: StudioService.currentUrl ?: "Starting…"
        urlTextView.text = liveUrl
        urlTextView.setTextColor(titleColor)

        for (cardId in intArrayOf(R.id.sheet_server_card, R.id.sheet_toggles_card)) {
            view.findViewById<MaterialCardView>(cardId).apply {
                setCardBackgroundColor(cardColor)
                strokeColor = outlineColor
            }
        }
        for (divId in intArrayOf(R.id.div_1, R.id.div_2)) {
            view.findViewById<View>(divId).setBackgroundColor(outlineColor)
        }
        for (tId in intArrayOf(R.id.txt_haptics_title, R.id.txt_awake_title, R.id.txt_dynamic_title)) {
            view.findViewById<TextView>(tId).setTextColor(textColor)
        }
        for (dId in intArrayOf(R.id.txt_haptics_desc, R.id.txt_awake_desc, R.id.txt_dynamic_desc)) {
            view.findViewById<TextView>(dId).setTextColor(mutedColor)
        }

        view.findViewById<MaterialButton>(R.id.btn_sheet_copy_url).setOnClickListener {
            triggerHaptic("confirm")
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
            cm?.setPrimaryClip(ClipData.newPlainText("MV Restore Deck URL", liveUrl))
            dialog.dismiss()
            showMaterialSnackbar("Copied $liveUrl", "ok")
        }

        val swHaptics = view.findViewById<MaterialSwitch>(R.id.switch_haptics)
        swHaptics.isChecked = prefs.getBoolean(KEY_HAPTICS, true)
        swHaptics.setOnCheckedChangeListener { _, checked ->
            prefs.edit().putBoolean(KEY_HAPTICS, checked).apply()
            if (checked) triggerHaptic("confirm")
        }

        val swAwake = view.findViewById<MaterialSwitch>(R.id.switch_keep_awake)
        swAwake.isChecked = prefs.getBoolean(KEY_KEEP_AWAKE, false)
        swAwake.setOnCheckedChangeListener { _, checked ->
            prefs.edit().putBoolean(KEY_KEEP_AWAKE, checked).apply()
            applyKeepAwakeFlag(checked)
            triggerHaptic("tick")
        }

        val swDynamic = view.findViewById<MaterialSwitch>(R.id.switch_dynamic_color)
        val supportsDynamic = DynamicColors.isDynamicColorAvailable()
        swDynamic.isEnabled = supportsDynamic
        swDynamic.isChecked = supportsDynamic && prefs.getBoolean(KEY_DYNAMIC_COLOR, false)
        swDynamic.setOnCheckedChangeListener { _, checked ->
            prefs.edit().putBoolean(KEY_DYNAMIC_COLOR, checked).apply()
            triggerHaptic("tick")
            dialog.dismiss()
            showMaterialSnackbar(
                if (checked) "Material You native accent enabled (applies on next relaunch)."
                else "Restored classic Studio Titanium native accent.",
                "info",
            )
        }

        val btnReload = view.findViewById<MaterialButton>(R.id.btn_sheet_reload)
        btnReload.setTextColor(textColor)
        btnReload.strokeColor = ColorStateList.valueOf(outlineColor)
        btnReload.setOnClickListener {
            triggerHaptic("tap")
            dialog.dismiss()
            loadedUrl?.let { webView.loadUrl(it) }
            showMaterialSnackbar("Reloaded MV Restore Deck", "info")
        }

        view.findViewById<MaterialButton>(R.id.btn_sheet_stop_exit).setOnClickListener {
            triggerHaptic("heavy")
            dialog.dismiss()
            confirmStopServerAndExit()
        }

        dialog.show()
    }

    private fun confirmStopServerAndExit() {
        if (isFinishing || isDestroyed) return
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.confirm_stop_title)
            .setMessage(R.string.confirm_stop_msg)
            .setPositiveButton(R.string.notif_action_stop) { _, _ ->
                triggerHaptic("heavy")
                stopServiceNowAndExit()
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun stopServiceNowAndExit() {
        val stopIntent = Intent(this, StudioService::class.java).apply {
            action = StudioService.ACTION_STOP
        }
        startService(stopIntent)
        finishAffinity()
    }
}

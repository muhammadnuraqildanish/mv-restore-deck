package io.mvrestore.deck

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Message
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.updatePadding

/**
 * Native Android shell hosting the MV Restore Deck Web GUI inside a hardware-accelerated
 * WebView backed by the embedded CPython StudioService (zero Termux required).
 */
class MainActivity : AppCompatActivity() {

    private lateinit var rootContainer: View
    private lateinit var webView: WebView
    private lateinit var splashOverlay: View
    private lateinit var bootSpinner: ProgressBar
    private lateinit var bootStatus: TextView
    private lateinit var retryButton: Button

    private var loadedUrl: String? = null
    private var filePathCallback: ValueCallback<Array<Uri>>? = null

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
        // Service already runs regardless of whether notifications are displayed.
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
            runOnUiThread { openExternalBrowser(url) }
        }

        @JavascriptInterface
        fun stopServiceAndExit() {
            runOnUiThread {
                val stopIntent = Intent(this@MainActivity, StudioService::class.java).apply {
                    action = StudioService.ACTION_STOP
                }
                startService(stopIntent)
                finishAffinity()
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        rootContainer = findViewById(R.id.root_container)
        webView = findViewById(R.id.studio_webview)
        splashOverlay = findViewById(R.id.splash_overlay)
        bootSpinner = findViewById(R.id.boot_spinner)
        bootStatus = findViewById(R.id.boot_status)
        retryButton = findViewById(R.id.btn_retry_boot)

        applySystemBarTheme("titanium")
        setupWindowInsets()
        configureWebView()
        setupBackNavigation()

        retryButton.setOnClickListener {
            retryButton.visibility = View.GONE
            bootSpinner.visibility = View.VISIBLE
            bootStatus.text = getString(R.string.boot_status_starting)
            startStudioService()
        }

        requestNotificationPermissionIfNeeded()
        StudioService.addListener(serviceListener)
        startStudioService()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        // Returning from Chrome Google OAuth via mvrestoredeck://oauth-done
        if (intent.data?.scheme == "mvrestoredeck" && loadedUrl != null) {
            webView.post {
                webView.evaluateJavascript(
                    "window.dispatchEvent(new Event('focus'));",
                    null,
                )
            }
        }
    }

    override fun onDestroy() {
        StudioService.removeListener(serviceListener)
        filePathCallback?.onReceiveValue(null)
        filePathCallback = null
        webView.destroy()
        super.onDestroy()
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
                openExternalBrowser(uri.toString())
                return true
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                if (webView.visibility != View.VISIBLE) {
                    webView.visibility = View.VISIBLE
                    splashOverlay.animate()
                        .alpha(0f)
                        .setDuration(220L)
                        .withEndAction { splashOverlay.visibility = View.GONE }
                        .start()
                }
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView?,
                callback: ValueCallback<Array<Uri>>?,
                params: FileChooserParams?,
            ): Boolean {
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
                    openExternalBrowser(href)
                    return false
                }
                return false
            }
        }
    }

    private fun setupBackNavigation() {
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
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
                            // Keep foreground studio service alive in background
                            moveTaskToBack(true)
                        }
                    }
                } else {
                    moveTaskToBack(true)
                }
            }
        })
    }

    private fun onServerReady(url: String) {
        if (loadedUrl == url) return
        loadedUrl = url
        bootStatus.text = "Connecting to $url …"
        webView.loadUrl(url)
    }

    private fun onServerError(error: String) {
        bootSpinner.visibility = View.GONE
        retryButton.visibility = View.VISIBLE
        bootStatus.text = "Startup failed:\n$error"
    }

    @Suppress("DEPRECATION")
    private fun applySystemBarTheme(theme: String) {
        val isSilver = theme.equals("silver", ignoreCase = true)
        val statusColor = Color.parseColor(if (isSilver) "#D9DFE7" else "#252B33")
        val navColor = Color.parseColor(if (isSilver) "#D9DFE7" else "#1C2128")
        window.statusBarColor = statusColor
        window.navigationBarColor = navColor
        val insetsController = WindowCompat.getInsetsController(window, window.decorView)
        insetsController.isAppearanceLightStatusBars = isSilver
        insetsController.isAppearanceLightNavigationBars = isSilver
    }

    private fun openExternalBrowser(url: String) {
        try {
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(intent)
        } catch (_: Exception) {
            // Ignore malformed URLs
        }
    }
}

package dev.mediarelay

import android.app.Activity
import android.os.Bundle
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Explicit, device-only login. Credentials are entered into Instagram's own
 * HTTPS page rather than MediaRelay fields. Cookies from other Android apps
 * are inaccessible to this WebView.
 *
 * https://developer.android.com/reference/android/webkit/CookieManager#getCookie(java.lang.String)
 * https://developer.android.com/develop/ui/views/layout/webapps/webview
 */
object InstagramSession {
    private const val ORIGIN = "https://www.instagram.com/"

    // Return a short-lived in-memory header only to the Instagram extractor.
    // WebView owns persistence within MediaRelay's private app data.
    fun cookieHeader(): String {
        val raw = try {
            CookieManager.getInstance().getCookie(ORIGIN)
        } catch (_: Exception) { null }
        if (raw.isNullOrBlank() || raw.length > 8192) return ""
        return if (Regex("""(?:^|;\s*)sessionid=[^;\s]+""").containsMatchIn(raw)) raw else ""
    }

    fun hasSession(): Boolean = cookieHeader().isNotEmpty()

    fun clear(onComplete: () -> Unit) {
        CookieManager.getInstance().removeAllCookies {
            CookieManager.getInstance().flush()
            onComplete()
        }
    }
}

class InstagramLoginActivity : Activity() {
    private var browser: WebView? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)

        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val pad = (12 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad, pad, pad)
        }
        val message = TextView(this).apply {
            text = "Вход непосредственно на instagram.com. MediaRelay использует только сессию этого окна для скачивания. Вход не гарантирует доступ ко всем публикациям."
        }
        val status = TextView(this).apply {
            text = if (InstagramSession.hasSession()) "Сессия обнаружена." else
                "Войди в Instagram и вернись в MediaRelay."
        }
        val done = Button(this).apply {
            text = "Готово — вернуться в MediaRelay"
            setOnClickListener { finish() }
        }
        val web = WebView(this)
        browser = web
        web.settings.apply {
            javaScriptEnabled = true  // Instagram's login page requires JavaScript.
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            allowFileAccessFromFileURLs = false
            allowUniversalAccessFromFileURLs = false
            javaScriptCanOpenWindowsAutomatically = false
            setSupportMultipleWindows(false)
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        }
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false)
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(
                view: WebView, request: WebResourceRequest
            ): Boolean {
                if (!request.isForMainFrame) return false
                val uri = request.url
                val host = uri.host?.lowercase() ?: return true
                // Do not allow an off-domain login page to steal credentials.
                return !(uri.scheme == "https"
                    && (host == "instagram.com" || host.endsWith(".instagram.com")))
            }

            override fun onPageFinished(view: WebView, url: String) {
                super.onPageFinished(view, url)
                if (InstagramSession.hasSession()) {
                    status.text = "Сессия обнаружена. Вернись в MediaRelay."
                }
            }
        }
        panel.addView(message)
        panel.addView(status)
        panel.addView(done)
        panel.addView(web, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(panel)
        web.loadUrl("https://www.instagram.com/accounts/login/")
    }

    override fun onDestroy() {
        browser?.destroy()
        browser = null
        super.onDestroy()
    }
}

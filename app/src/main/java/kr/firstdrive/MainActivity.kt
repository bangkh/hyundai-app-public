package kr.firstdrive

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.webkit.*
import android.view.View
import android.widget.FrameLayout
import android.widget.TextView
import org.json.JSONObject
import java.util.Locale

class MainActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var lock: TextView
    private lateinit var port: VehiclePort
    private val handler = Handler(Looper.getMainLooper())
    private var ready = false
    private var active = false
    private var speech: TextToSpeech? = null
    private var dialog: AlertDialog? = null
    private var busy = false
    private var proposalAt = 0L
    private val tick = object : Runnable {
        override fun run() {
            if (!active) return
            if (!BuildConfig.SIMULATION) {
                val permitted = port.canInteract()
                lock.visibility = if (permitted) View.GONE else View.VISIBLE
                if (!permitted) { dialog?.dismiss(); dialog = null; speech?.stop() }
                if (ready) web.evaluateJavascript("window.receiveVehicle(${port.snapshot()})", null)
            }
            handler.postDelayed(this, 500)
        }
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        port = PortFactory.create(this)
        web = WebView(this)
        lock = TextView(this).apply {
            text = "안전하게 주차한 뒤 이용해 주세요\n\n정차·주차 상태를 확인할 수 없으면 화면을 잠급니다."
            textSize = 25f; setTextColor(0xffeff5f7.toInt()); setBackgroundColor(0xff101d29.toInt())
            gravity = android.view.Gravity.CENTER; isClickable = true; isFocusable = true
            visibility = if (BuildConfig.SIMULATION) View.GONE else View.VISIBLE
        }
        val root = FrameLayout(this)
        root.addView(web); root.addView(lock, FrameLayout.LayoutParams(-1,-1)); setContentView(root)
        web.settings.apply {
            javaScriptEnabled = true; domStorageEnabled = false
            allowFileAccess = false; allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        }
        web.addJavascriptInterface(Bridge(), "FirstDriveNative")
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
                val path = request.url.path.orEmpty()
                if (request.url.host != "app.firstdrive.local" || !path.matches(Regex("/ui/[a-zA-Z0-9._-]+")))
                    return WebResourceResponse("text/plain", "UTF-8", "Blocked".byteInputStream())
                return try {
                    val mime = when { path.endsWith(".js") -> "application/javascript"; path.endsWith(".css") -> "text/css"; else -> "text/html" }
                    WebResourceResponse(mime, "UTF-8", assets.open(path.removePrefix("/")))
                } catch (e: Exception) { WebResourceResponse("text/plain", "UTF-8", "Missing asset".byteInputStream()) }
            }
            override fun onPageFinished(view: WebView, url: String) {
                ready = true
                web.evaluateJavascript("window.setMode(${BuildConfig.SIMULATION})", null)
            }
        }
        speech = TextToSpeech(this) { status -> if (status == TextToSpeech.SUCCESS) speech?.language = Locale.KOREAN }
        web.loadUrl("https://app.firstdrive.local/ui/index.html")
        if (!BuildConfig.SIMULATION && checkSelfPermission("android.car.permission.CAR_SPEED") != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf("android.car.permission.CAR_SPEED"), 101)
        }
    }
    inner class Bridge {
        @JavascriptInterface fun requestAction(action: String) = runOnUiThread {
            if (!active || BuildConfig.SIMULATION || busy || dialog != null || !port.canInteract() || action != "defog") return@runOnUiThread
            proposalAt = android.os.SystemClock.elapsedRealtime()
            dialog = AlertDialog.Builder(this@MainActivity)
                .setTitle("외기 전환 및 앞유리 김서림 제거")
                .setMessage("차량의 공조 설정을 변경할까요? 실행 뒤 각 상태를 확인합니다.")
                .setNegativeButton("취소", null)
                .setPositiveButton("동의하고 실행") { _, _ ->
                    if (port.canInteract() && android.os.SystemClock.elapsedRealtime() - proposalAt <= 30000L && active) {
                        busy = true
                        port.execute(action) { result -> runOnUiThread {
                            busy = false
                            if (ready && active) web.evaluateJavascript("window.actionResult(${JSONObject.quote(result)})", null)
                        } }
                    }
                }.create().also { it.setOnDismissListener { dialog = null }; it.show() }
        }
        @JavascriptInterface fun speak(text: String) = runOnUiThread {
            if (active && (BuildConfig.SIMULATION || port.canInteract())) {
                speech?.speak(text.take(180), TextToSpeech.QUEUE_FLUSH, null, "firstdrive")
            }
        }
    }
    override fun onResume() { super.onResume(); active = true; port.start(); handler.post(tick) }
    override fun onPause() {
        active = false; handler.removeCallbacks(tick); dialog?.dismiss(); speech?.stop(); port.stop()
        if (ready) web.evaluateJavascript("window.clearSession()", null)
        super.onPause()
    }
    override fun onDestroy() { port.close(); web.removeJavascriptInterface("FirstDriveNative"); web.destroy(); speech?.shutdown(); super.onDestroy() }
}

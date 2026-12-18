package org.openkungfuturtle.app

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Bundle
import android.view.WindowManager
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import kotlin.concurrent.thread

/**
 * The robot's web app in a WebView, with the screen kept on. The robot is
 * found by its discovery broadcast, or at the address last used, or one the
 * user types when nothing answers. Traffic is kept on Wi-Fi so the robot's
 * hotspot, which has no internet, isn't bypassed for mobile data. The page is
 * padded clear of the system bars, cutout and keyboard. Back is the page's to
 * handle; it exits when the page has nowhere left to go.
 */
class MainActivity : ComponentActivity() {
    private lateinit var web: WebView
    private val prefs by lazy { getSharedPreferences("turtle", MODE_PRIVATE) }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.mediaPlaybackRequiresUserGesture = false
        web.setBackgroundColor(BACKGROUND)
        web.webViewClient = object : WebViewClient() {
            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) find()
            }
        }
        setContentView(frame(web))
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                web.evaluateJavascript("window.robotBack?.() ?? false") { handled ->
                    if (handled != "true") finish()
                }
            }
        })
        useWifi()
        val saved = prefs.getString(URL, null)
        if (saved != null) web.loadUrl(saved) else find()
    }

    private fun frame(web: WebView): FrameLayout {
        val frame = FrameLayout(this)
        frame.setBackgroundColor(BACKGROUND)
        frame.addView(web)
        ViewCompat.setOnApplyWindowInsetsListener(frame) { view, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or
                    WindowInsetsCompat.Type.displayCutout() or
                    WindowInsetsCompat.Type.ime()
            )
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        return frame
    }

    /** Sends the whole app's traffic over Wi-Fi when connected, else the default network. */
    @Suppress("DEPRECATION")
    private fun useWifi() {
        val cm = getSystemService(ConnectivityManager::class.java)
        val wifi = cm.allNetworks.firstOrNull {
            cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
        }
        cm.bindProcessToNetwork(wifi)
    }

    /** Looks for a robot on the network; asks for an address when none answers. */
    private fun find() {
        thread {
            useWifi()
            val url = discover()
            runOnUiThread { if (url != null) open(url) else ask() }
        }
    }

    /** Broadcasts the query, and sends it to the hotspot address in case broadcasts are dropped. */
    private fun discover(): String? = try {
        DatagramSocket().use { socket ->
            socket.broadcast = true
            socket.soTimeout = 1500
            val query = QUERY.toByteArray()
            for (host in listOf("255.255.255.255", HOTSPOT_IP)) {
                socket.send(DatagramPacket(query, query.size, InetAddress.getByName(host), DISCOVERY_PORT))
            }
            val buffer = ByteArray(1024)
            val packet = DatagramPacket(buffer, buffer.size)
            socket.receive(packet)
            val reply = JSONObject(String(packet.data, 0, packet.length))
            val ip = reply.optString("ip").ifEmpty { packet.address.hostAddress }
            "http://$ip/"
        }
    } catch (e: Exception) {
        null
    }

    private fun open(url: String) {
        prefs.edit().putString(URL, url).apply()
        web.loadUrl(url)
    }

    private fun ask() {
        val field = EditText(this)
        field.hint = HOTSPOT_IP
        field.setText(prefs.getString(URL, "")?.removePrefix("http://")?.trimEnd('/'))
        AlertDialog.Builder(this)
            .setTitle("Robot address")
            .setMessage("No robot answered on this network.")
            .setView(field)
            .setPositiveButton("Open") { _, _ ->
                val typed = field.text.toString().trim()
                if (typed.isNotEmpty()) open(if (typed.contains("://")) typed else "http://$typed/")
            }
            .setNeutralButton("Search again") { _, _ -> find() }
            .show()
    }

    companion object {
        private const val URL = "url"
        private const val QUERY = "kung-fu"
        private const val DISCOVERY_PORT = 47220
        private const val HOTSPOT_IP = "192.168.4.1"
        private const val BACKGROUND = 0xffffffff.toInt()
    }
}

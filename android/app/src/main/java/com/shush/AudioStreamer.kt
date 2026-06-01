package com.shush

import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
// (ByteString used for encrypted binary frames)
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/**
 * Captures the mic as PCM16 mono 16kHz and streams it to the Shush server over
 * a WebSocket, while parsing the verdict JSON the server streams back.
 *
 * The phone stays dumb: it sends audio, it receives {state, level, speakers,
 * reason}. All intelligence lives on the laptop.
 */
class AudioStreamer(
    private val onVerdict: (Verdict) -> Unit,
    private val onStatus: (String) -> Unit,
) {
    companion object {
        const val SAMPLE_RATE = 16_000
    }

    private val client = OkHttpClient.Builder()
        .readTimeout(0, TimeUnit.MILLISECONDS) // keep the socket open
        .pingInterval(20, TimeUnit.SECONDS)
        .build()

    @Volatile private var running = false
    private var socket: WebSocket? = null
    private var recordThread: Thread? = null
    private var crypto: Crypto? = null
    private var cfgLanguage = "en"
    private var cfgSensitivity = 0.5f
    private var cfgRecord = true

    fun start(url: String, language: String, sensitivity: Float, record: Boolean, token: String) {
        if (running) return
        running = true
        crypto = if (token.isNotBlank()) Crypto(token) else null
        cfgLanguage = language; cfgSensitivity = sensitivity; cfgRecord = record
        onStatus("connecting…")

        val request = Request.Builder().url(url).build()
        socket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                onStatus("connected")
                sendControl(webSocket, configJson())  // push settings for this session
                startMic(webSocket)
            }

            // plaintext mode: verdicts arrive as text
            override fun onMessage(webSocket: WebSocket, text: String) {
                parseVerdict(text)
            }

            // encrypted mode: verdicts arrive as binary AES-GCM blobs
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                val c = crypto ?: return
                val (type, payload) = c.decrypt(bytes.toByteArray()) ?: return
                if (type == Crypto.TYPE_JSON) parseVerdict(String(payload, Charsets.UTF_8))
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                onStatus("error: ${t.message}")
                running = false
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                onStatus("disconnected")
                running = false
            }
        })
    }

    private fun startMic(webSocket: WebSocket) {
        val minBuf = AudioRecord.getMinBufferSize(
            SAMPLE_RATE,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        val bufSize = maxOf(minBuf, SAMPLE_RATE / 5 * 2) // ~200ms
        recordThread = thread(name = "shush-mic") {
            @Suppress("MissingPermission")
            val recorder = AudioRecord(
                MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                bufSize,
            )
            val frame = ShortArray(SAMPLE_RATE / 10) // 100ms frames
            try {
                recorder.startRecording()
                while (running) {
                    val n = recorder.read(frame, 0, frame.size)
                    if (n > 0) {
                        val pcm = shortsToBytes(frame, n)
                        val c = crypto
                        if (c != null) webSocket.send(c.encrypt(Crypto.TYPE_AUDIO, pcm).toByteString())
                        else webSocket.send(pcm.toByteString())
                    }
                }
            } catch (_: Throwable) {
                // mic lost / permission revoked
            } finally {
                runCatching { recorder.stop() }
                runCatching { recorder.release() }
            }
        }
    }

    /** Little-endian PCM16 bytes, the format the server's numpy decoder expects. */
    private fun shortsToBytes(src: ShortArray, count: Int): ByteArray {
        val out = ByteArray(count * 2)
        for (i in 0 until count) {
            val s = src[i].toInt()
            out[i * 2] = (s and 0xFF).toByte()
            out[i * 2 + 1] = ((s shr 8) and 0xFF).toByte()
        }
        return out
    }

    private fun configJson(): String =
        "{\"type\":\"config\",\"language\":\"$cfgLanguage\"," +
            "\"sensitivity\":$cfgSensitivity,\"record\":$cfgRecord}"

    private fun sendControl(webSocket: WebSocket, json: String) {
        val c = crypto
        if (c != null) webSocket.send(c.encrypt(Crypto.TYPE_JSON, json.toByteArray()).toByteString())
        else webSocket.send(json)
    }

    private fun parseVerdict(text: String) {
        runCatching {
            val j = JSONObject(text)
            onVerdict(
                Verdict(
                    state = j.optString("state", "calm"),
                    level = j.optDouble("level", 0.0).toFloat(),
                    speakers = j.optInt("speakers", 0),
                    reason = j.optString("reason", ""),
                    trend = j.optString("trend", "steady"),
                    text = j.optString("text", ""),
                )
            )
        }
    }

    /** Live-update this session's settings on the server (no reconnect). */
    fun sendConfig(language: String, sensitivity: Float, record: Boolean) {
        cfgLanguage = language; cfgSensitivity = sensitivity; cfgRecord = record
        socket?.let { sendControl(it, configJson()) }
    }

    fun stop() {
        running = false
        socket?.close(1000, "bye")
        socket = null
        recordThread = null
        onStatus("idle")
    }
}

data class Verdict(
    val state: String,
    val level: Float,
    val speakers: Int,
    val reason: String,
    val trend: String = "steady",  // easing | steady | rising
    val text: String = "",         // latest recognized phrase (live)
)

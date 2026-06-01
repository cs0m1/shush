package com.shush

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Talks to the laptop's HTTP port (8766) to list past sessions, read their
 * transcripts, and locate the stored audio for playback. This is the
 * "read back the transcript / play the stored voices" side of the app.
 */
data class SessionMeta(
    val id: String,
    val start: String,
    val durationSec: Double,
    val lines: Int,
    val name: String?,   // friendly name if renamed
) {
    /** What to show as the title. */
    val title: String get() = name?.takeIf { it.isNotBlank() } ?: start.replace("T", "  ")
}

data class TxLine(
    val t: Double,        // seconds offset into the recording (for seek)
    val text: String,
    val state: String,
    val speakers: Int,
    val speaker: String?, // pyannote label (A/B/C) if diarized, else null
)

object History {
    private val client = OkHttpClient.Builder()
        .callTimeout(15, TimeUnit.SECONDS)
        .build()

    /** ws://host:8765  ->  http://host:8766 */
    fun httpBaseFrom(wsUrl: String): String {
        val noScheme = wsUrl.removePrefix("ws://").removePrefix("wss://")
        val host = noScheme.substringBefore(":").substringBefore("/")
        return "http://$host:8766"
    }

    private fun q(token: String) = if (token.isBlank()) "" else "?token=$token"

    fun audioUrl(httpBase: String, id: String, token: String): String =
        "$httpBase/$id/audio.wav${q(token)}"

    /** Quick reachability check for the status dot. */
    fun ping(httpBase: String, token: String): Boolean =
        get("$httpBase/sessions.json${q(token)}") != null

    /** Trust-on-first-use: fetch the token from a freshly-discovered server.
     * Returns the token, or null if pairing is already closed / unavailable. */
    fun pair(httpBase: String): String? {
        val body = get("$httpBase/pair") ?: return null
        return runCatching { JSONObject(body).optString("token", null) }.getOrNull()
    }

    fun deleteSession(httpBase: String, id: String, token: String): Boolean = runCatching {
        client.newCall(
            Request.Builder().url("$httpBase/$id${q(token)}").delete().build()
        ).execute().use { it.isSuccessful }
    }.getOrDefault(false)

    fun renameSession(httpBase: String, id: String, name: String, token: String): Boolean = runCatching {
        val body = JSONObject().put("name", name).toString()
            .toRequestBody("application/json".toMediaType())
        client.newCall(
            Request.Builder().url("$httpBase/$id/rename${q(token)}").post(body).build()
        ).execute().use { it.isSuccessful }
    }.getOrDefault(false)

    fun sessions(httpBase: String, token: String): List<SessionMeta> {
        val body = get("$httpBase/sessions.json${q(token)}") ?: return emptyList()
        val arr = JSONArray(body)
        return buildList {
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                add(
                    SessionMeta(
                        id = o.optString("id"),
                        start = o.optString("start"),
                        durationSec = o.optDouble("duration_sec", 0.0),
                        lines = o.optInt("lines", 0),
                        name = if (o.isNull("name")) null else o.optString("name", null),
                    )
                )
            }
        }
    }

    fun transcript(httpBase: String, id: String, token: String): List<TxLine> {
        val body = get("$httpBase/$id/transcript.jsonl${q(token)}") ?: return emptyList()
        return body.lineSequence()
            .filter { it.isNotBlank() }
            .mapNotNull { line ->
                runCatching {
                    val o = org.json.JSONObject(line)
                    TxLine(
                        t = o.optDouble("t", 0.0),
                        text = o.optString("text"),
                        state = o.optString("state", "calm"),
                        speakers = o.optInt("speakers", 0),
                        speaker = if (o.isNull("speaker")) null else o.optString("speaker", null),
                    )
                }.getOrNull()
            }
            .toList()
    }

    private fun get(url: String): String? = runCatching {
        client.newCall(Request.Builder().url(url).build()).execute().use { resp ->
            if (resp.isSuccessful) resp.body?.string() else null
        }
    }.getOrNull()
}

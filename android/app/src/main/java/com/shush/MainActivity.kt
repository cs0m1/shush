package com.shush

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private val Cream = Color(0xFFFAF9F5)
private val Ink = Color(0xFF2B2A27)
private val Muted = Color(0xFF8A867D)
private val Online = Color(0xFF3FA45B)
private val Alert = Color(0xFFD1493C)
private val Coral = Color(0xFFE07A5F)

// Must stay in sync with config.SUPPORTED_LANGUAGES on the server.
val LANGUAGES = listOf("en" to "English", "hu" to "Magyar", "et" to "Eesti")

class MainActivity : ComponentActivity() {

    private var level by mutableFloatStateOf(0f)
    private var speakers by mutableIntStateOf(0)
    private var state by mutableStateOf("calm")
    private var trend by mutableStateOf("steady")
    private var reason by mutableStateOf("")
    private var recognized by mutableStateOf("")
    private var status by mutableStateOf("idle")
    private var connected by mutableStateOf(false)
    private var serverUrl by mutableStateOf("ws://10.1.1.233:8765")
    private var screen by mutableStateOf("live")
    private var language by mutableStateOf("en")
    private var sensitivity by mutableFloatStateOf(0.5f)
    private var recordEnabled by mutableStateOf(true)
    private var token by mutableStateOf("")
    private var setupDone by mutableStateOf(false)

    private var inOnboarding = false
    private lateinit var streamer: AudioStreamer
    private var discovery: ServerDiscovery? = null

    private val prefs by lazy { getSharedPreferences("shush", Context.MODE_PRIVATE) }

    private val askMic = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (inOnboarding) {
            inOnboarding = false
            prefs.edit().putBoolean("setup_done", true).apply()
            setupDone = true
        } else if (granted) {
            beginStreaming()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        language = prefs.getString("language", "en") ?: "en"
        serverUrl = prefs.getString("server_url", serverUrl) ?: serverUrl
        sensitivity = prefs.getFloat("sensitivity", 0.5f)
        recordEnabled = prefs.getBoolean("record", true)
        token = prefs.getString("token", "") ?: ""
        setupDone = prefs.getBoolean("setup_done", false)

        streamer = AudioStreamer(
            onVerdict = { v ->
                runOnUiThread {
                    level = v.level; speakers = v.speakers
                    state = v.state; trend = v.trend; reason = v.reason
                    if (v.text.isNotBlank()) recognized = v.text
                }
            },
            onStatus = { s ->
                runOnUiThread {
                    status = s
                    connected = s == "connected"
                    if (!connected) resetSignals()
                }
            },
        )

        // auto-find the laptop server on the LAN; fill the address, and if we
        // don't have a token yet, auto-pair (trust-on-first-use) to fetch it.
        discovery = ServerDiscovery(this) { url ->
            runOnUiThread {
                if (connected) return@runOnUiThread
                updateServerUrl(url)
                if (token.isBlank()) lifecycleScope.launch {
                    val t = withContext(Dispatchers.IO) {
                        History.pair(History.httpBaseFrom(url))
                    }
                    if (!t.isNullOrBlank()) applyToken(t)
                }
            }
        }
        discovery?.start()

        setContent {
            when {
                !setupDone -> Onboarding(
                    selected = language,
                    onPick = { chooseLanguage(it) },
                    onFinish = { requestMicForSetup() },
                )
                screen == "history" -> HistoryScreen(
                    httpBase = History.httpBaseFrom(serverUrl),
                    token = token,
                    onBack = { screen = "live" },
                )
                else -> LiveScreen(
                    level = level, speakers = speakers, state = state, trend = trend,
                    reason = reason, recognized = recognized, status = status,
                    listening = connected, url = serverUrl, language = language,
                    sensitivity = sensitivity, record = recordEnabled, token = token,
                    onUrlChange = { updateServerUrl(it) },
                    onLanguageChange = { chooseLanguage(it) },
                    onSensitivityChange = { applySensitivity(it) },
                    onRecordChange = { setRecord(it) },
                    onTokenChange = { applyToken(it) },
                    onToggleListen = { toggle() },
                    onOpenHistory = { screen = "history" },
                )
            }
        }
    }

    private fun chooseLanguage(code: String) { language = code; persist("language", code); pushConfig() }
    private fun applySensitivity(v: Float) { sensitivity = v; prefs.edit().putFloat("sensitivity", v).apply(); pushConfig() }
    private fun setRecord(b: Boolean) { recordEnabled = b; prefs.edit().putBoolean("record", b).apply(); pushConfig() }
    private fun updateServerUrl(u: String) { serverUrl = u; persist("server_url", u) }
    private fun applyToken(t: String) {
        token = t.trim(); persist("token", token)
        if (connected) streamer.stop()  // reconnect needed to apply new key
    }
    private fun persist(k: String, v: String) { prefs.edit().putString(k, v).apply() }

    /** Apply settings live to the running session (no reconnect needed). */
    private fun pushConfig() {
        if (connected) streamer.sendConfig(language, sensitivity, recordEnabled)
    }

    private fun requestMicForSetup() {
        inOnboarding = true
        askMic.launch(Manifest.permission.RECORD_AUDIO)
    }

    private fun resetSignals() {
        level = 0f; speakers = 0; state = "calm"; trend = "steady"
        reason = ""; recognized = ""
    }

    private fun toggle() {
        if (connected || status == "connecting…") { streamer.stop(); return }
        val granted = ContextCompat.checkSelfPermission(
            this, Manifest.permission.RECORD_AUDIO
        ) == PackageManager.PERMISSION_GRANTED
        if (granted) beginStreaming() else askMic.launch(Manifest.permission.RECORD_AUDIO)
    }

    private fun beginStreaming() =
        streamer.start(serverUrl, language, sensitivity, recordEnabled, token)

    override fun onStop() {
        super.onStop()
        streamer.stop()
    }

    override fun onDestroy() {
        super.onDestroy()
        discovery?.stop()
    }
}

@Composable
private fun Onboarding(selected: String, onPick: (String) -> Unit, onFinish: () -> Unit) {
    Box(Modifier.fillMaxSize().background(Cream).padding(28.dp)) {
        Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
            Text("Shush", color = Ink, fontSize = 34.sp, fontWeight = FontWeight.Light)
            Spacer(Modifier.size(8.dp))
            Text("Pick the language you'll be speaking.",
                 color = Muted, fontSize = 15.sp, textAlign = TextAlign.Center)
            Spacer(Modifier.size(24.dp))
            LANGUAGES.forEach { (code, name) ->
                val sel = code == selected
                Box(
                    Modifier.fillMaxWidth().padding(vertical = 6.dp)
                        .clip(RoundedCornerShape(14.dp))
                        .background(if (sel) Ink else Color(0xFFF1EFE7))
                        .clickable { onPick(code) }
                        .padding(vertical = 16.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(name, color = if (sel) Cream else Ink, fontSize = 17.sp)
                }
            }
        }
        Column(Modifier.align(Alignment.BottomCenter), horizontalAlignment = Alignment.CenterHorizontally) {
            Box(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
                    .background(Ink).clickable { onFinish() }.padding(vertical = 18.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text("Allow microphone & continue", color = Cream, fontSize = 16.sp)
            }
            Spacer(Modifier.size(10.dp))
            Text("Audio is processed on your own self-hosted server — nothing leaves your network.",
                 color = Muted, fontSize = 12.sp, textAlign = TextAlign.Center)
        }
    }
}

@Composable
private fun LiveScreen(
    level: Float, speakers: Int, state: String, trend: String, reason: String,
    recognized: String, status: String, listening: Boolean, url: String, language: String,
    sensitivity: Float, record: Boolean, token: String,
    onUrlChange: (String) -> Unit, onLanguageChange: (String) -> Unit,
    onSensitivityChange: (Float) -> Unit, onRecordChange: (Boolean) -> Unit,
    onTokenChange: (String) -> Unit,
    onToggleListen: () -> Unit, onOpenHistory: () -> Unit,
) {
    var serverOnline by remember { mutableStateOf(false) }
    var showPanel by remember { mutableStateOf(false) }
    LaunchedEffect(url, token) {
        val base = History.httpBaseFrom(url)
        while (true) {
            serverOnline = listening || withContext(Dispatchers.IO) { History.ping(base, token) }
            delay(3000)
        }
    }

    Box(modifier = Modifier.fillMaxSize().background(Cream)) {
        // full-screen visual only (NOT tappable, so the corners stay free)
        MoodRing(level = level, state = state, speakers = speakers,
                 trend = trend, listening = listening)
        // the listen control is confined to the circle, so reaching for the
        // gear / history doesn't accidentally start a session
        Box(
            modifier = Modifier.align(Alignment.Center).size(300.dp)
                .clip(CircleShape)
                .clickable(
                    indication = null,
                    interactionSource = remember { MutableInteractionSource() },
                ) { onToggleListen() },
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = if (listening) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                contentDescription = if (listening) "stop" else "listen",
                tint = if (listening) Ink else Muted,
                modifier = Modifier.size(44.dp),
            )
        }

        Column(
            modifier = Modifier.align(Alignment.Center).padding(top = 230.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            if (listening) {
                Text(state.uppercase(), color = Ink, fontSize = 30.sp, fontWeight = FontWeight.Light)
                if (reason.isNotBlank())
                    Text(reason, color = Muted, fontSize = 15.sp, textAlign = TextAlign.Center)
                Text(
                    if (speakers == 0) "listening…"
                    else "$speakers speaker${if (speakers == 1) "" else "s"}",
                    color = Muted, fontSize = 13.sp,
                )
            } else {
                Text("tap to listen", color = Muted, fontSize = 15.sp)
            }
        }

        if (listening && recognized.isNotBlank()) {
            Text(
                text = recognized, color = Color(0xFF6E6A61), fontSize = 15.sp,
                textAlign = TextAlign.Center,
                modifier = Modifier.align(Alignment.BottomCenter)
                    .fillMaxWidth().padding(horizontal = 28.dp, vertical = 28.dp),
            )
        }

        // top-left: GEAR = settings; its colour is the health light
        // (green = server reachable & all good, red = not reachable). Big target.
        Box(
            modifier = Modifier.align(Alignment.TopStart).padding(12.dp).size(48.dp)
                .clickable(
                    indication = null,
                    interactionSource = remember { MutableInteractionSource() },
                ) { showPanel = !showPanel },
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Filled.Settings, contentDescription = "settings",
                 tint = if (serverOnline) Online else Alert,
                 modifier = Modifier.size(26.dp))
        }
        // top-right: history, with a generous touch target
        Box(
            modifier = Modifier.align(Alignment.TopEnd).padding(6.dp)
                .clickable(
                    indication = null,
                    interactionSource = remember { MutableInteractionSource() },
                ) { onOpenHistory() }
                .padding(horizontal = 18.dp, vertical = 16.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text("history", color = Muted, fontSize = 15.sp)
        }

        if (showPanel) {
            SettingsPanel(
                modifier = Modifier.align(Alignment.TopCenter)
                    .padding(top = 54.dp, start = 22.dp, end = 22.dp),
                url = url, serverOnline = serverOnline, language = language,
                sensitivity = sensitivity, record = record, token = token,
                onUrlChange = onUrlChange, onLanguageChange = onLanguageChange,
                onSensitivityChange = onSensitivityChange, onRecordChange = onRecordChange,
                onTokenChange = onTokenChange,
            )
        }
    }
}

@Composable
private fun SettingsPanel(
    modifier: Modifier, url: String, serverOnline: Boolean, language: String,
    sensitivity: Float, record: Boolean, token: String,
    onUrlChange: (String) -> Unit, onLanguageChange: (String) -> Unit,
    onSensitivityChange: (Float) -> Unit, onRecordChange: (Boolean) -> Unit,
    onTokenChange: (String) -> Unit,
) {
    Column(
        modifier.clip(RoundedCornerShape(16.dp)).background(Color(0xFFF1EFE7)).padding(16.dp),
    ) {
        OutlinedTextField(
            value = url, onValueChange = onUrlChange,
            label = { Text("server address", color = Muted) },
            singleLine = true, shape = RoundedCornerShape(12.dp),
            colors = TextFieldDefaults.colors(
                focusedTextColor = Ink, unfocusedTextColor = Ink,
                focusedContainerColor = Cream, unfocusedContainerColor = Cream,
            ),
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = token, onValueChange = onTokenChange,
            label = { Text("server token (shown by the server)", color = Muted) },
            singleLine = true, shape = RoundedCornerShape(12.dp),
            colors = TextFieldDefaults.colors(
                focusedTextColor = Ink, unfocusedTextColor = Ink,
                focusedContainerColor = Cream, unfocusedContainerColor = Cream,
            ),
            modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
        )
        Text(
            if (serverOnline) "● connected — encrypted" else "● not reachable / wrong token",
            color = if (serverOnline) Online else Alert, fontSize = 12.sp,
            modifier = Modifier.padding(top = 6.dp, bottom = 12.dp),
        )

        Text("Language", color = Ink, fontSize = 13.sp, fontWeight = FontWeight.Medium)
        Spacer(Modifier.size(6.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            LANGUAGES.forEach { (code, name) ->
                val sel = code == language
                Box(
                    Modifier.clip(RoundedCornerShape(20.dp))
                        .background(if (sel) Ink else Cream)
                        .border(1.dp, if (sel) Ink else Muted, RoundedCornerShape(20.dp))
                        .clickable { onLanguageChange(code) }
                        .padding(horizontal = 14.dp, vertical = 8.dp),
                ) { Text(name, color = if (sel) Cream else Ink, fontSize = 13.sp) }
            }
        }

        Spacer(Modifier.size(14.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Sensitivity", color = Ink, fontSize = 13.sp, fontWeight = FontWeight.Medium)
            Spacer(Modifier.size(8.dp))
            Text(sensitivityLabel(sensitivity), color = Muted, fontSize = 12.sp)
        }
        Slider(
            value = sensitivity, onValueChange = onSensitivityChange,
            valueRange = 0f..1f,
            colors = androidx.compose.material3.SliderDefaults.colors(
                thumbColor = Coral, activeTrackColor = Coral,
            ),
        )

        Row(
            Modifier.fillMaxWidth().padding(top = 6.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Save recordings", color = Ink, fontSize = 13.sp, fontWeight = FontWeight.Medium)
            Switch(
                checked = record, onCheckedChange = onRecordChange,
                colors = androidx.compose.material3.SwitchDefaults.colors(
                    checkedThumbColor = Cream, checkedTrackColor = Coral,
                ),
            )
        }
    }
}

private fun sensitivityLabel(v: Float): String = when {
    v < 0.25f -> "calm — only strong escalation"
    v < 0.55f -> "balanced"
    v < 0.8f -> "eager"
    else -> "very eager — warns early"
}

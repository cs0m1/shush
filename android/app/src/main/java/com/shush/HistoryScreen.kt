package com.shush

import android.media.MediaPlayer
import androidx.compose.animation.core.Animatable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.roundToInt

private val Cream = Color(0xFFFAF9F5)
private val Card = Color(0xFFF1EFE7)
private val Ink = Color(0xFF2B2A27)
private val Muted = Color(0xFF8A867D)
private val Red = Color(0xFFD1493C)

/** List of past recorded sessions; swipe a row left to delete, long-press to rename. */
@Composable
fun HistoryScreen(httpBase: String, token: String, onBack: () -> Unit) {
    val sessions = remember { mutableStateListOf<SessionMeta>() }
    var open by remember { mutableStateOf<SessionMeta?>(null) }
    var loading by remember { mutableStateOf(true) }
    var renaming by remember { mutableStateOf<SessionMeta?>(null) }
    val scope = rememberCoroutineScope()

    LaunchedEffect(httpBase) {
        loading = true
        val fetched = withContext(Dispatchers.IO) { History.sessions(httpBase, token) }
        sessions.clear(); sessions.addAll(fetched)
        loading = false
    }

    val current = open
    if (current != null) {
        SessionDetail(httpBase, token, current, onBack = { open = null })
        return
    }

    Column(Modifier.fillMaxSize().background(Cream).padding(16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, "back", tint = Ink)
            }
            Text("history", color = Ink, fontSize = 22.sp, fontWeight = FontWeight.Light)
        }
        Spacer(Modifier.size(8.dp))
        when {
            loading -> Text("loading…", color = Muted)
            sessions.isEmpty() -> Text(
                "no recordings yet — start a session on the live screen.",
                color = Muted, fontSize = 14.sp,
            )
            else -> LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                items(sessions, key = { it.id }) { s ->
                    SwipeableSessionRow(
                        meta = s,
                        onOpen = { open = s },
                        onRename = { renaming = s },
                        onDelete = {
                            sessions.remove(s)
                            scope.launch(Dispatchers.IO) {
                                History.deleteSession(httpBase, s.id, token)
                            }
                        },
                    )
                }
            }
        }
    }

    // rename dialog
    val target = renaming
    if (target != null) {
        var text by remember(target.id) { mutableStateOf(target.name ?: "") }
        AlertDialog(
            onDismissRequest = { renaming = null },
            containerColor = Cream,
            title = { Text("Rename", color = Ink) },
            text = {
                OutlinedTextField(
                    value = text, onValueChange = { text = it },
                    singleLine = true,
                    placeholder = { Text("e.g. kitchen argument", color = Muted) },
                    colors = TextFieldDefaults.colors(
                        focusedTextColor = Ink, unfocusedTextColor = Ink,
                        focusedContainerColor = Cream, unfocusedContainerColor = Cream,
                    ),
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    val name = text.trim()
                    val idx = sessions.indexOfFirst { it.id == target.id }
                    if (idx >= 0) sessions[idx] = sessions[idx].copy(name = name)
                    scope.launch(Dispatchers.IO) {
                        History.renameSession(httpBase, target.id, name, token)
                    }
                    renaming = null
                }) { Text("Save", color = Ink) }
            },
            dismissButton = {
                TextButton(onClick = { renaming = null }) { Text("Cancel", color = Muted) }
            },
        )
    }
}

/** A session row that slides left under a drag to reveal a red delete button. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun SwipeableSessionRow(
    meta: SessionMeta,
    onOpen: () -> Unit,
    onRename: () -> Unit,
    onDelete: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val revealPx = with(LocalDensity.current) { 84.dp.toPx() }
    val offsetX = remember(meta.id) { Animatable(0f) }

    Box(Modifier.fillMaxWidth()) {
        // red delete affordance, behind the card on the right
        Box(
            Modifier.matchParentSize().clip(RoundedCornerShape(14.dp)),
            contentAlignment = Alignment.CenterEnd,
        ) {
            Box(
                Modifier.width(84.dp).fillMaxHeight().background(Red)
                    .clickable {
                        scope.launch { offsetX.animateTo(0f) }
                        onDelete()
                    },
                contentAlignment = Alignment.Center,
            ) {
                Icon(Icons.Filled.Delete, "delete", tint = Color.White,
                     modifier = Modifier.size(26.dp))
            }
        }

        // foreground card
        Column(
            Modifier
                .offset { IntOffset(offsetX.value.roundToInt(), 0) }
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(Card)
                .pointerInput(meta.id) {
                    detectHorizontalDragGestures(
                        onHorizontalDrag = { change, dx ->
                            change.consume()
                            scope.launch {
                                offsetX.snapTo((offsetX.value + dx).coerceIn(-revealPx, 0f))
                            }
                        },
                        onDragEnd = {
                            scope.launch {
                                offsetX.animateTo(if (offsetX.value < -revealPx / 2f) -revealPx else 0f)
                            }
                        },
                    )
                }
                .combinedClickable(
                    onClick = {
                        if (offsetX.value != 0f) scope.launch { offsetX.animateTo(0f) }
                        else onOpen()
                    },
                    onLongClick = onRename,
                )
                .padding(16.dp),
        ) {
            Text(meta.title, color = Ink, fontSize = 16.sp)
            Text("${fmtDuration(meta.durationSec)} · ${meta.lines} lines  ·  hold to rename",
                 color = Muted, fontSize = 13.sp)
        }
    }
}

/** Transcript + audio playback for one session. Tap a line to seek there. */
@Composable
fun SessionDetail(httpBase: String, token: String, meta: SessionMeta, onBack: () -> Unit) {
    var lines by remember { mutableStateOf<List<TxLine>>(emptyList()) }
    var playing by remember { mutableStateOf(false) }
    var positionMs by remember { mutableStateOf(0) }
    var ready by remember { mutableStateOf(false) }

    val player = remember { MediaPlayer() }

    LaunchedEffect(meta.id) {
        lines = withContext(Dispatchers.IO) { History.transcript(httpBase, meta.id, token) }
        runCatching {
            player.setDataSource(History.audioUrl(httpBase, meta.id, token))
            player.setOnPreparedListener { ready = true }
            player.setOnCompletionListener { playing = false }
            player.prepareAsync()
        }
    }
    LaunchedEffect(playing) {
        while (playing) {
            positionMs = runCatching { player.currentPosition }.getOrDefault(0)
            delay(200)
        }
    }
    DisposableEffect(Unit) { onDispose { runCatching { player.release() } } }

    Box(Modifier.fillMaxSize().background(Cream)) {
        Column(Modifier.fillMaxSize().padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onBack) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, "back", tint = Ink)
                }
                Text(meta.title, color = Ink, fontSize = 16.sp)
            }
            Spacer(Modifier.size(8.dp))
            LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                items(lines) { line ->
                    val active = positionMs >= line.t * 1000 &&
                        positionMs < (line.t * 1000 + 6000)
                    Row(
                        Modifier.fillMaxWidth().clickable {
                            runCatching {
                                player.seekTo((line.t * 1000).toInt())
                                if (!playing) { player.start(); playing = true }
                            }
                        }.padding(vertical = 4.dp),
                    ) {
                        Box(Modifier.padding(top = 6.dp).size(8.dp).clip(CircleShape)
                            .background(stateColor(line.state)))
                        Spacer(Modifier.width(10.dp))
                        Column {
                            Row {
                                if (line.speaker != null) {
                                    Text("Speaker ${line.speaker}",
                                         color = stateColor(line.state),
                                         fontSize = 11.sp, fontWeight = FontWeight.Medium)
                                    Spacer(Modifier.width(8.dp))
                                }
                                Text(fmtDuration(line.t), color = Muted, fontSize = 11.sp)
                            }
                            Text(line.text,
                                 color = if (active) Ink else Color(0xFF6E6A61),
                                 fontSize = 16.sp,
                                 fontWeight = if (active) FontWeight.Medium else FontWeight.Normal)
                        }
                    }
                }
            }
            Row(Modifier.fillMaxWidth().padding(top = 8.dp),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically) {
                IconButton(
                    enabled = ready,
                    onClick = {
                        runCatching {
                            if (playing) { player.pause(); playing = false }
                            else { player.start(); playing = true }
                        }
                    },
                ) {
                    Icon(
                        if (playing) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                        contentDescription = "play/pause",
                        tint = if (ready) Ink else Muted,
                        modifier = Modifier.size(40.dp),
                    )
                }
            }
        }
    }
}

private fun fmtDuration(seconds: Double): String {
    val s = seconds.toInt()
    return "%d:%02d".format(s / 60, s % 60)
}

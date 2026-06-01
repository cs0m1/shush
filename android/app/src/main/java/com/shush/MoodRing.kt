package com.shush

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin

// Light, calm palette to sit on the cream background.
val CalmColor = Color(0xFF4F9D89)   // sage teal
val TenseColor = Color(0xFFE08A4B)  // warm amber
val StopColor = Color(0xFFD1493C)   // red
private val IdleRing = Color(0xFFCBC6BB)

fun stateColor(state: String): Color = when (state) {
    "stop" -> StopColor
    "tense" -> TenseColor
    else -> CalmColor
}

/**
 * The whole UI, really: one breathing circle.
 *  - not [listening]  -> a small, empty, colorless ring (idle).
 *  - listening        -> radius pulses with [level], color tracks [state],
 *                        a dot per [speaker], and the ring throbs when [trend]
 *                        is "rising" (the predictive ease-up cue).
 */
@Composable
fun MoodRing(
    level: Float,
    state: String,
    speakers: Int,
    trend: String = "steady",
    listening: Boolean = true,
) {
    // Spring (not tween) makes the size respond like something physical — it
    // overshoots and settles instead of snapping, which reads as "fluid".
    val animatedLevel by animateFloatAsState(
        targetValue = if (listening) level.coerceIn(0f, 1f) else 0f,
        animationSpec = spring(
            dampingRatio = 0.62f,             // a little bounce
            stiffness = Spring.StiffnessLow,  // soft, unhurried
        ),
        label = "level",
    )
    val color by animateColorAsState(
        targetValue = if (listening) stateColor(state) else IdleRing,
        animationSpec = tween(600),
        label = "color",
    )

    val infinite = rememberInfiniteTransition(label = "pulse")
    // gentle, always-on breathing so the circle is alive even in silence
    val breathe by infinite.animateFloat(
        initialValue = 0.975f,
        targetValue = 1.03f,
        animationSpec = infiniteRepeatable(tween(2400), RepeatMode.Reverse),
        label = "breathe",
    )
    // faster, bigger throb when the conversation is rising (predictive cue)
    val pulse by infinite.animateFloat(
        initialValue = 1f,
        targetValue = 1.12f,
        animationSpec = infiniteRepeatable(tween(450), RepeatMode.Reverse),
        label = "pulseScale",
    )
    val pulseScale = (if (listening && trend == "rising") pulse else 1f) *
        (if (listening) breathe else 1f)

    Canvas(modifier = Modifier.fillMaxSize()) {
        val center = Offset(size.width / 2f, size.height / 2f)
        val maxR = min(size.width, size.height) * 0.34f

        if (!listening) {
            // idle: a quiet, empty ring
            drawCircle(
                color = IdleRing,
                radius = maxR * 0.42f,
                center = center,
                style = Stroke(width = 4f),
            )
            return@Canvas
        }

        val baseR = maxR * 0.55f
        val radius = (baseR + (maxR - baseR) * animatedLevel) * pulseScale

        // soft outer glow that grows with loudness
        drawCircle(
            color = color.copy(alpha = 0.10f + 0.16f * animatedLevel),
            radius = radius * 1.5f,
            center = center,
        )
        // main ring
        drawCircle(
            color = color,
            radius = radius,
            center = center,
            style = Stroke(width = 8f + 12f * animatedLevel),
        )
        // filled core
        drawCircle(
            color = color.copy(alpha = 0.14f),
            radius = radius * 0.82f,
            center = center,
        )

        // one dot per detected speaker, evenly spaced just outside the ring
        if (speakers > 0) {
            val dotOrbit = maxR * 1.28f
            for (i in 0 until speakers) {
                val angle = (-Math.PI / 2) + (2 * Math.PI * i / speakers)
                val dx = center.x + dotOrbit * cos(angle).toFloat()
                val dy = center.y + dotOrbit * sin(angle).toFloat()
                drawCircle(color = color, radius = 9f, center = Offset(dx, dy))
            }
        }
    }
}

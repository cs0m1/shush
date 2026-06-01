package com.shush

import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * Matches server/crypto.py: AES-256-GCM with key = SHA-256(token).
 * Wire frame = [12-byte nonce][ciphertext+16-byte tag]; plaintext = [type][payload].
 * type 1 = PCM audio, type 2 = UTF-8 JSON.
 */
class Crypto(token: String) {
    private val key = SecretKeySpec(
        MessageDigest.getInstance("SHA-256").digest(token.toByteArray(Charsets.UTF_8)),
        "AES",
    )
    private val rng = SecureRandom()

    fun encrypt(type: Byte, payload: ByteArray): ByteArray {
        val nonce = ByteArray(12).also { rng.nextBytes(it) }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key, GCMParameterSpec(128, nonce))
        val pt = ByteArray(1 + payload.size)
        pt[0] = type
        System.arraycopy(payload, 0, pt, 1, payload.size)
        val ct = cipher.doFinal(pt)
        return nonce + ct
    }

    /** Returns (type, payload) or null if authentication/decryption fails. */
    fun decrypt(blob: ByteArray): Pair<Byte, ByteArray>? = runCatching {
        val nonce = blob.copyOfRange(0, 12)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, nonce))
        val pt = cipher.doFinal(blob.copyOfRange(12, blob.size))
        pt[0] to pt.copyOfRange(1, pt.size)
    }.getOrNull()

    companion object {
        const val TYPE_AUDIO: Byte = 1
        const val TYPE_JSON: Byte = 2
    }
}

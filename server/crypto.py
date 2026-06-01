"""End-to-end-ish encryption for the live stream.

Everything on the WebSocket — the phone's audio AND the verdicts coming back
(which contain transcript text) — is encrypted with AES-256-GCM using a key
derived from a shared token. Effects:
  * a Wi-Fi sniffer can't read the audio or the transcript;
  * only a phone that has the token can take part (frames it can't produce/decrypt
    are rejected) — so it doubles as authentication.

Wire format per WebSocket *binary* message:
    [ 12-byte random nonce ][ AES-GCM(key, nonce, plaintext) + 16-byte tag ]
where plaintext = [ 1 type byte ][ payload ]:
    type 0x01 = raw PCM16 audio (phone -> server)
    type 0x02 = UTF-8 JSON   (control phone -> server, or verdict server -> phone)

If no token is configured the server runs in plaintext mode (back-compat).
"""
from __future__ import annotations

import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

TYPE_AUDIO = 0x01
TYPE_JSON = 0x02


def key_from_token(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()  # 32 bytes -> AES-256


def encrypt(key: bytes, type_byte: int, payload: bytes) -> bytes:
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, bytes([type_byte]) + payload, None)
    return nonce + ct


def decrypt(key: bytes, blob: bytes) -> tuple[int, bytes]:
    """Returns (type_byte, payload). Raises on auth failure / wrong key."""
    nonce, ct = blob[:12], blob[12:]
    pt = AESGCM(key).decrypt(nonce, ct, None)
    return pt[0], pt[1:]

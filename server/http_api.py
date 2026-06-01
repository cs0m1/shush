"""Tiny HTTP server for transcript/recording playback + management.

The WebSocket port (8765) carries live audio + verdicts. This HTTP port (8766)
serves recordings and lets the phone manage them:

  GET    /sessions.json                 -> list of past sessions
  GET    /<id>/transcript.jsonl         -> transcript lines
  GET    /<id>/audio.wav                -> stored audio (range/seek supported)
  DELETE /<id>                          -> delete a session
  POST   /<id>/rename   {"name": "..."} -> give a session a friendly name

Local LAN only.
"""
from __future__ import annotations

import json
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config


def _safe_session_dir(root: Path, raw_id: str) -> Path | None:
    """Resolve <id> to a session dir under root, rejecting path traversal."""
    sid = raw_id.strip("/").split("/")[0]
    if not sid or sid in (".", "..") or "/" in sid or "\\" in sid:
        return None
    target = (root / sid).resolve()
    if target.parent != root.resolve() or not target.is_dir():
        return None
    return target


class _Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def log_message(self, *args):  # quiet
        pass

    @property
    def _root(self) -> Path:
        return Path(self.directory)

    def _authorized(self) -> bool:
        """Recordings are private: require the shared token (?token=...)."""
        if not config.ENCRYPTION_ON:
            return True
        qs = parse_qs(urlparse(self.path).query)
        return qs.get("token", [None])[0] == config.TOKEN

    def do_GET(self):  # noqa: N802
        if urlparse(self.path).path == "/pair":
            return self._pair()
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        super().do_GET()

    def _pair(self):
        """Trust-on-first-use: hand the token to the first device that asks,
        then lock pairing. No token required (it's the bootstrap)."""
        if config.pairing_open():
            config.mark_paired()
            print(f"[pair] {self.client_address[0]} paired & received the token; "
                  "pairing now LOCKED (set SHUSH_REPAIR=1 to allow another device).")
            return self._json(200, {"token": config.TOKEN})
        return self._json(403, {"error": "pairing closed"})

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _reindex(self) -> None:
        from .pipeline import recorder
        recorder.write_sessions_index(self._root)

    def do_DELETE(self):  # noqa: N802
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        target = _safe_session_dir(self._root, urlparse(self.path).path)
        if target is None:
            return self._json(404, {"error": "no such session"})
        shutil.rmtree(target, ignore_errors=True)
        self._reindex()
        self._json(200, {"deleted": target.name})

    def do_POST(self):  # noqa: N802
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        path = urlparse(self.path).path
        if not path.endswith("/rename"):
            return self._json(404, {"error": "unknown endpoint"})
        raw_id = path[: -len("/rename")]
        target = _safe_session_dir(self._root, raw_id)
        if target is None:
            return self._json(404, {"error": "no such session"})
        length = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            name = str(data.get("name", "")).strip()[:80]
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"error": "bad body"})
        meta_path = target / "meta.json"
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        meta["name"] = name
        meta_path.write_text(json.dumps(meta, indent=2))
        self._reindex()
        self._json(200, {"renamed": target.name, "name": name})


def start(recordings_dir: Path) -> ThreadingHTTPServer:
    recordings_dir.mkdir(parents=True, exist_ok=True)
    handler = partial(_Handler, directory=str(recordings_dir))
    httpd = ThreadingHTTPServer((config.HOST, config.HTTP_PORT), handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True, name="shush-http")
    t.start()
    return httpd

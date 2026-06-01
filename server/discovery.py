"""Advertise the Shush server on the local network via mDNS / Zeroconf.

So phones can find the laptop automatically (no typing an IP). The Android app
browses for the service type `_shush._tcp` and reads the host + port.

Optional: if the `zeroconf` package isn't installed, this no-ops and users just
type the address manually.
"""
from __future__ import annotations

import socket

from . import config

_zc = None
_info = None


def _local_ip() -> str:
    """Best-effort primary LAN IP (the one used to reach the internet)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def register() -> bool:
    """Advertise this server. Returns True if advertising started."""
    global _zc, _info
    try:
        from zeroconf import ServiceInfo, Zeroconf
    except Exception:  # noqa: BLE001
        print("[discovery] zeroconf not installed; auto-discovery off "
              "(phones can still connect by address).")
        return False
    try:
        import os
        ip = _local_ip()
        host = socket.gethostname().split(".")[0]
        # unique instance name (pid suffix) so a stale registration from a
        # previously-killed server doesn't cause a name clash.
        _info = ServiceInfo(
            "_shush._tcp.local.",
            f"Shush ({host}) {os.getpid()}._shush._tcp.local.",
            addresses=[socket.inet_aton(ip)],
            port=config.PORT,
            properties={"http": str(config.HTTP_PORT), "ws": str(config.PORT),
                        "name": f"Shush ({host})"},
            server=f"shush-{host}-{os.getpid()}.local.",
        )
        _zc = Zeroconf()
        _zc.register_service(_info)
        print(f"[discovery] advertising _shush._tcp at {ip}:{config.PORT} "
              "(phones will find it automatically)")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[discovery] could not advertise: {type(exc).__name__}: {exc}")
        return False


def unregister() -> None:
    if _zc is not None and _info is not None:
        try:
            _zc.unregister_service(_info)
            _zc.close()
        except Exception:  # noqa: BLE001
            pass

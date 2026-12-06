"""
Application only (the API process), never used by Systems A-E or the research harness.

On laptop-a Ollama (11434), Qdrant (6333) and Neo4j (7687) listen on 127.0.0.1 only, but
"localhost" resolves to ::1 first: every new Python connection waited ~2.1 s for the IPv6 attempt
to fail before trying IPv4 (MEASURED 2026-12-06: 2,407 ms to localhost:11434 vs 283 ms to
127.0.0.1). HTTP clients drop idle connections after a few seconds, so each chat question paid this
again. `prefer_ipv4_localhost()` makes "localhost" try IPv4 first in this process only; addresses,
ports and results are unchanged. Enabled by `app.api.prefer_ipv4_localhost` in configs/inference.yaml.
"""

from __future__ import annotations

import socket

_ORIGINAL = socket.getaddrinfo


def prefer_ipv4_localhost() -> bool:
    """IPv4 results first for 'localhost' (all results kept). Idempotent; returns True when active."""
    if getattr(socket.getaddrinfo, "_eih_ipv4_first", False):
        return True

    def getaddrinfo(host, *args, **kwargs):
        res = _ORIGINAL(host, *args, **kwargs)
        if isinstance(host, (str, bytes)) and host in ("localhost", b"localhost"):
            res = sorted(res, key=lambda r: r[0] != socket.AF_INET)  # stable: order otherwise kept
        return res

    getaddrinfo._eih_ipv4_first = True  # type: ignore[attr-defined]
    socket.getaddrinfo = getaddrinfo
    return True


def restore() -> None:
    """Undo prefer_ipv4_localhost() (tests)."""
    socket.getaddrinfo = _ORIGINAL

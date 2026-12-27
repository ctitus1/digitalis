"""Ollama, for the command, the AI panel and the console: where it listens, and questions to it."""
from __future__ import annotations

import functools
import json
import os
import re


def address() -> tuple[str, str, int]:
    """Return (scheme, host, port) from $OLLAMA_HOST, read as Ollama reads it.

    It takes "host", "host:port", ":port", "[::1]:port", "::1" and "http://host:port/path". The port
    is 11434 if there is none or it is impossible, but 80 or 443 after a scheme. For a server on
    every address (0.0.0.0, ::), the host is 127.0.0.1.
    """
    raw, scheme, port = os.environ.get("OLLAMA_HOST", "").strip().strip("\"'"), "http", 11434
    if "://" in raw:
        scheme, raw = raw.split("://", 1)
        port = {"http": 80, "https": 443}.get(scheme, port)
    host, given = raw.split("/", 1)[0], ""
    if host.startswith("["):
        host, _, given = host[1:].partition("]")
        given = given.lstrip(":")
    elif host.count(":") == 1:
        host, _, given = host.partition(":")
    if re.fullmatch(r"[0-9]{1,5}", given) and 0 < int(given) < 65536:
        port = int(given)
    return scheme, "127.0.0.1" if host in ("", "0.0.0.0", "::") else host, port


def url() -> str:
    scheme, host, port = address()
    return f"{scheme}://{f'[{host}]' if ':' in host else host}:{port}"


@functools.cache
def _direct():
    """Return an opener that doesn't use the session's http_proxy. no_proxy often lacks 127.0.0.1."""
    import urllib.request
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path: str, body: dict | None = None, timeout: float | None = None):
    """Return the answer of Ollama's API. Raise OSError or ValueError without one. Blocks.

    The time limit is 2 s, or 20 s with a body.
    """
    import urllib.request                                # late: it takes 20 ms, and most never ask
    asked = urllib.request.Request(f"{url()}/api/{path}", json.dumps(body).encode() if body is not None else None,
                                   {"Content-Type": "application/json"} if body is not None else {})
    with _direct().open(asked, timeout=timeout or (2 if body is None else 20)) as r:
        return json.load(r)

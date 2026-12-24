"""Local models: what Ollama holds in memory."""
from __future__ import annotations

import json
import socket

from . import base  # noqa: F401 (it puts widgets/ on sys.path)
from common.ollama import address as ollama_address


def ollama_loaded(timeout: float = 0.6) -> list | None:
    """Return the models that Ollama holds in memory, or None if it doesn't answer.

    This is a bare HTTP/1.0 request, because urllib alone takes 18 ms to import. The server closes
    the connection after its answer.
    """
    host, port = ollama_address()[1:]
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.sendall(f"GET /api/ps HTTP/1.0\r\nHost: {f'[{host}]' if ':' in host else host}\r\n\r\n".encode())
            data = b""
            while chunk := s.recv(65536):
                data += chunk
        head, _, body = data.partition(b"\r\n\r\n")
        if head.split(b"\r\n", 1)[0].split()[1:2] != [b"200"]:
            return None
        return json.loads(body).get("models") or []
    except (OSError, ValueError, AttributeError):
        return None

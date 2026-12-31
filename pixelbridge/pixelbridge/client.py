"""Tiny JSON-over-HTTP client used by the CLI and the MCP server."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from .util import BridgeError, DEFAULT_URL


def base_url() -> str:
    return os.environ.get("PIXELBRIDGE_URL", DEFAULT_URL).rstrip("/")


def call(method: str, path: str, payload: dict[str, Any] | None = None,
         timeout: float = 30.0) -> dict[str, Any]:
    url = base_url() + path
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {"ok": False, "error": body or str(exc)}
        raise BridgeError(parsed.get("error", f"HTTP {exc.code}")) from None
    except urllib.error.URLError as exc:
        raise BridgeError(f"cannot reach pixelbridge daemon at {url}: {exc.reason}") from None
    try:
        parsed = json.loads(body)
    except Exception:
        raise BridgeError(f"invalid response from pixelbridge: {body[:300]!r}") from None
    if not parsed.get("ok", False):
        raise BridgeError(parsed.get("error", "pixelbridge request failed"))
    return parsed

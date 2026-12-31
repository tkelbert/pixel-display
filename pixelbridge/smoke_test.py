#!/usr/bin/env python3
"""Smoke test for the pixelbridge daemon and CLI (run on the bridge host)."""
import json
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8787"


def call(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def main():
    print("status:", call("GET", "/status"))
    print("brightness:", call("POST", "/brightness", {"value": 30}))
    print("color:", call("POST", "/color", {"color": "#2050c0"}))
    time.sleep(1)
    print("text:", call("POST", "/text", {"text": "PIXELBRIDGE OK", "mode": "marquee", "speed": 80, "color": "#00ff88"}))
    time.sleep(1.5)


if __name__ == "__main__":
    main()

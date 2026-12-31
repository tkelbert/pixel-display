"""Pixel Pet command line interface."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

CONTROL_URL = os.environ.get("PIXELPET_URL", "http://127.0.0.1:8791").rstrip("/")


class PetError(RuntimeError):
    pass


def call(method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(CONTROL_URL + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        try:
            parsed = json.loads(body)
            raise PetError(parsed.get("error", body)) from None
        except json.JSONDecodeError:
            raise PetError(body or str(exc)) from None
    except urllib.error.URLError as exc:
        raise PetError(f"cannot reach pixelpet daemon at {CONTROL_URL}: {exc.reason}") from None
    parsed = json.loads(body)
    if not parsed.get("ok"):
        raise PetError(parsed.get("error", "request failed"))
    return parsed


def _print_status(s: dict[str, Any], full: bool = True) -> None:
    if not full:
        print(json.dumps(s, indent=2))
        return
    pet = s.get("pet", {})
    lines = [
        f"{pet.get('name', 'Pet')} (level {pet.get('level')}, xp {pet.get('xp')}"
        + (f"/{pet.get('xp_next')}" if pet.get("xp_next") else "") + ")",
        f"  state: {s.get('displayed_state')} (desired {s.get('desired_state')})",
        f"  energy: {pet.get('energy')}  happiness: {pet.get('happiness')}"
        + ("  sleeping" if pet.get("sleeping") else ""),
        f"  fed: {pet.get('total_fed')}  pets: {pet.get('total_pets')}  plays: {pet.get('total_plays')}",
    ]
    ch = s.get("chase") or {}
    if ch.get("active"):
        lines.append(f"  chase: active {ch.get('remaining_s')}s left, catches {ch.get('catches')}, frames {ch.get('frames')}")
    print("\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pixelpet", description="Pixel Pet (Mochi) — an ambient cat for the pixel display.")
    p.add_argument("--url", help="control API URL (default: $PIXELPET_URL or http://127.0.0.1:8791)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--url", default=argparse.SUPPRESS, help="control API URL")

    sp = sub.add_parser("serve", help="Run the pixelpet daemon")
    sp.add_argument("--host", default=os.environ.get("PIXELPET_HOST", "127.0.0.1"))
    sp.add_argument("--port", type=int, default=int(os.environ.get("PIXELPET_PORT", "8791")))

    sp = sub.add_parser("status", help="Show pet status")
    sp.add_argument("--json", action="store_true")
    common(sp)
    for name, help_ in [
        ("pet", "Pet Mochi (happy animation)"),
        ("feed", "Feed Mochi (eat animation)"),
        ("play", "Play with Mochi (happy animation, burns energy)"),
        ("sleep", "Tell Mochi to sleep"),
        ("wake", "Wake Mochi up"),
    ]:
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--json", action="store_true")
        common(sp)

    sp = sub.add_parser("chase", help="Make Mochi chase the mouse pointer for N seconds")
    sp.add_argument("seconds", nargs="?", type=float, default=30.0)
    sp.add_argument("--stop", action="store_true", help="stop the chase")
    sp.add_argument("--json", action="store_true")
    common(sp)

    sp = sub.add_parser("event", help="Set a temporary state event (happy, eat)")
    sp.add_argument("name")
    sp.add_argument("--duration", type=float, default=6.0)
    sp.add_argument("--json", action="store_true")
    common(sp)

    sp = sub.add_parser("preview", help="Render the sprite sheet preview to a PNG")
    sp.add_argument("out", default="pixelpet_preview.png", nargs="?")
    common(sp)

    args = p.parse_args(argv)
    if getattr(args, "url", None):
        global CONTROL_URL
        CONTROL_URL = args.url.rstrip("/")

    cmd = args.cmd
    if cmd == "serve":
        from .server import serve
        serve(host=args.host, port=args.port)
        return 0
    if cmd == "preview":
        from .sprites import preview_sheet
        preview_sheet(args.out)
        print(f"wrote {args.out}")
        return 0
    try:
        if cmd == "status":
            s = call("GET", "/status")
        elif cmd in ("pet", "feed", "play", "sleep", "wake"):
            s = call("POST", f"/{cmd}", {})
        elif cmd == "chase":
            if args.stop:
                s = call("POST", "/chase/stop", {})
            else:
                s = call("POST", "/chase", {"seconds": args.seconds})
        elif cmd == "event":
            s = call("POST", "/event", {"name": args.name, "duration": args.duration})
        else:
            p.error(f"unknown command: {cmd}")
            return 2
    except PetError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(s, indent=2))
    else:
        _print_status(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())

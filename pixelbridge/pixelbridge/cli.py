"""PixelBridge command line interface."""

from __future__ import annotations

import argparse
import base64
import json
import sys
from typing import Any

from .client import call
from .util import BridgeError, DEFAULT_HOST, DEFAULT_MAC, DEFAULT_PORT


def _print(data: dict[str, Any]) -> None:
    print(json.dumps(data, indent=2, sort_keys=False))


def _run(fn, *args, **kwargs) -> int:
    try:
        data = fn(*args, **kwargs)
    except BridgeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    _print(data)
    return 0


def _bool_arg(value: str) -> bool:
    v = value.strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    raise argparse.ArgumentTypeError("expected on/off (or true/false)")


def _parse_onoff(value: str) -> str:
    return "on" if _bool_arg(value) else "off"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pixelbridge", description="Control an iDotMatrix 32x32 BLE pixel display via the pixelbridge daemon.")
    p.add_argument("--url", help="daemon URL (default: $PIXELBRIDGE_URL or http://127.0.0.1:8787)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--url", default=argparse.SUPPRESS, help="daemon URL")
        sp.add_argument("--hold", type=int, default=0,
                        help="keep pixelpet paused for N seconds after this command (pin the content)")

    sp = sub.add_parser("serve", help="Run the pixelbridge daemon (BLE + HTTP API)")
    sp.add_argument("--host", default=DEFAULT_HOST)
    sp.add_argument("--port", type=int, default=DEFAULT_PORT)
    sp.add_argument("--mac", default=DEFAULT_MAC)

    sp = sub.add_parser("status", help="Show daemon / display connection status")
    add_common(sp)

    sp = sub.add_parser("text", help="Show scrolling or static text")
    sp.add_argument("text", nargs="+")
    sp.add_argument("--mode", default="marquee", help="replace/fixed, marquee, reversed_marquee, vertical_rising_marquee, vertical_lowering_marquee, blinking, fading, tetris, filling (or 0-8)")
    sp.add_argument("--speed", type=int, default=95)
    sp.add_argument("--size", "--font-size", dest="font_size", type=int, default=16, choices=[16, 32])
    sp.add_argument("--color", help="#RRGGBB")
    sp.add_argument("--bg", "--bg-color", dest="bg_color", help="#RRGGBB")
    sp.add_argument("--color-mode", default="white", help="white, rgb, rainbow_1..4")
    add_common(sp)

    sp = sub.add_parser("color", help="Fill the display with a solid color")
    sp.add_argument("color", help="#RRGGBB or r,g,b")
    add_common(sp)

    sp = sub.add_parser("clear", help="Turn all pixels off (solid black)")
    add_common(sp)

    sp = sub.add_parser("brightness", help="Set brightness 0-100")
    sp.add_argument("value", type=int)
    add_common(sp)

    sp = sub.add_parser("on", help="Turn the display on")
    add_common(sp)
    sp = sub.add_parser("off", help="Turn the display off")
    add_common(sp)

    sp = sub.add_parser("flip", help="Rotate the display 180 degrees: on/off")
    sp.add_argument("value", type=_parse_onoff, choices=["on", "off"])
    add_common(sp)

    sp = sub.add_parser("clock", help="Show the clock face")
    sp.add_argument("--style", default="0", help="style name or 0-7")
    sp.add_argument("--no-date", dest="show_date", action="store_false", default=True)
    sp.add_argument("--12h", dest="hour24", action="store_false", default=True)
    sp.add_argument("--color", help="#RRGGBB")
    add_common(sp)

    sp = sub.add_parser("time", help="Sync the display clock to the daemon host time")
    sp.add_argument("--iso", help="optional ISO datetime instead of now")
    add_common(sp)

    sp = sub.add_parser("countdown", help="Start / control the countdown")
    sp.add_argument("minutes", nargs="?", type=int, default=0)
    sp.add_argument("seconds", nargs="?", type=int, default=0)
    sp.add_argument("--action", default="start", choices=["start", "stop", "pause", "resume", "restart"])
    add_common(sp)

    sp = sub.add_parser("stopwatch", help="Control the chronograph")
    sp.add_argument("action", nargs="?", default="start", choices=["start", "pause", "resume", "reset"])
    add_common(sp)

    sp = sub.add_parser("score", help="Show the two-player scoreboard")
    sp.add_argument("a", type=int)
    sp.add_argument("b", type=int)
    add_common(sp)

    sp = sub.add_parser("effect", help="Show a built-in effect")
    sp.add_argument("style", nargs="?", default="0", help="style name or 0-6")
    sp.add_argument("--colors", nargs="+", default=["#ff0000", "#00ff00", "#0000ff", "#ffff00"], help="one or more colors")
    add_common(sp)

    sp = sub.add_parser("image", help="Show an image or GIF (PNG/JPG/GIF)")
    sp.add_argument("path", help="local file to upload to the bridge")
    sp.add_argument("--slot", type=int, help="store in persistent Device Assets slot 0-11 instead of showing live")
    sp.add_argument("--display-time", type=int, default=5, help="dwell seconds for slot/carousel")
    sp.add_argument("--resize", default="fit", choices=["fit", "fill", "stretch"])
    sp.add_argument("--palletize", action=argparse.BooleanOptionalAction, default=None)
    sp.add_argument("--colors", type=int, default=256)
    sp.add_argument("--bg", default="#000000")
    add_common(sp)

    sp = sub.add_parser("frame", help="Push a raw 32x32 RGB frame (3072 bytes) as PNG")
    sp.add_argument("path", help="local file containing 3072 raw RGB bytes")
    add_common(sp)

    sp = sub.add_parser("mcp", help="Run the MCP stdio server")
    add_common(sp)

    args = p.parse_args(argv)
    if getattr(args, "url", None):
        import os
        os.environ["PIXELBRIDGE_URL"] = args.url

    def _hold(payload: dict[str, Any]) -> dict[str, Any]:
        h = int(getattr(args, "hold", 0) or 0)
        if h > 0:
            payload["hold_seconds"] = h
        return payload

    cmd = args.cmd
    if cmd == "serve":
        from .daemon import serve
        serve(host=args.host, port=args.port, mac=args.mac)
        return 0
    if cmd == "mcp":
        from .mcp_server import main as mcp_main
        mcp_main()
        return 0
    if cmd == "status":
        return _run(call, "GET", "/status")
    if cmd == "text":
        payload: dict[str, Any] = {
            "text": " ".join(args.text), "mode": args.mode, "speed": args.speed,
            "font_size": args.font_size, "color_mode": args.color_mode,
        }
        if args.color:
            payload["color"] = args.color
        if args.bg_color:
            payload["bg_color"] = args.bg_color
        return _run(call, "POST", "/text", _hold(payload), timeout=60)
    if cmd == "color":
        return _run(call, "POST", "/color", _hold({"color": args.color}))
    if cmd == "clear":
        return _run(call, "POST", "/clear", _hold({}))
    if cmd == "brightness":
        return _run(call, "POST", "/brightness", {"value": args.value})
    if cmd == "on":
        return _run(call, "POST", "/power", {"on": True})
    if cmd == "off":
        return _run(call, "POST", "/power", {"on": False})
    if cmd == "flip":
        return _run(call, "POST", "/flip", {"flip": args.value == "on"})
    if cmd == "clock":
        payload = {"style": args.style, "show_date": args.show_date, "hour24": args.hour24}
        if args.color:
            payload["color"] = args.color
        return _run(call, "POST", "/clock", _hold(payload))
    if cmd == "time":
        payload = {"iso": args.iso} if args.iso else {}
        return _run(call, "POST", "/time", payload)
    if cmd == "countdown":
        return _run(call, "POST", "/countdown", _hold({"action": args.action, "minutes": args.minutes, "seconds": args.seconds}))
    if cmd == "stopwatch":
        return _run(call, "POST", "/chronograph", _hold({"action": args.action}))
    if cmd == "score":
        return _run(call, "POST", "/score", _hold({"a": args.a, "b": args.b}))
    if cmd == "effect":
        return _run(call, "POST", "/effect", _hold({"style": args.style, "colors": args.colors}))
    if cmd == "image":
        try:
            with open(args.path, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            print(f"ERROR: cannot read {args.path}: {exc}", file=sys.stderr)
            return 1
        payload = {
            "data": base64.b64encode(data).decode(),
            "filename": args.path.rsplit("/", 1)[-1],
            "resize_mode": args.resize,
            "colors": args.colors,
            "background_color": args.bg,
            "display_time": args.display_time,
        }
        if args.slot is not None:
            payload["slot"] = args.slot
        if args.palletize is not None:
            payload["palletize"] = args.palletize
        return _run(call, "POST", "/image", _hold(payload), timeout=300)
    if cmd == "frame":
        try:
            with open(args.path, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            print(f"ERROR: cannot read {args.path}: {exc}", file=sys.stderr)
            return 1
        if len(data) != 32 * 32 * 3:
            print(f"ERROR: frame must be exactly 3072 bytes (32x32x3), got {len(data)}", file=sys.stderr)
            return 1
        return _run(call, "POST", "/frame", _hold({"data": base64.b64encode(data).decode(), "filename": args.path.rsplit("/", 1)[-1]}), timeout=120)
    p.error(f"unknown command: {cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())

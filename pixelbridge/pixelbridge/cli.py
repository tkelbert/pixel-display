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

    sp = sub.add_parser("notify", help="Queue a notification (priority 1-10, optional icon)")
    sp.add_argument("text", nargs="+")
    sp.add_argument("--duration", type=float, default=10.0)
    sp.add_argument("--priority", type=int, default=5)
    sp.add_argument("--color", help="#RRGGBB")
    sp.add_argument("--icon", help="bell, mail, check, alert, heart, chat, info")
    add_common(sp)

    sp = sub.add_parser("alarm", help="Set or disable a native alarm on the display")
    sp.add_argument("--slot", type=int, default=0)
    sp.add_argument("--hour", type=int, required=True)
    sp.add_argument("--minute", type=int, required=True)
    sp.add_argument("--weekdays", help="e.g. mon-fri or 0,2,4 (omit for one-shot)")
    sp.add_argument("--ring-duration", type=int, default=10)
    sp.add_argument("--buzzer", action=argparse.BooleanOptionalAction, default=True)
    sp.add_argument("--sync-time", action=argparse.BooleanOptionalAction, default=True)
    sp.add_argument("--image", help="PNG/GIF shown while the alarm rings")
    sp.add_argument("--disable", action="store_true")
    add_common(sp)

    sp = sub.add_parser("eco", help="Configure the display's night dimming (eco mode)")
    sp.add_argument("--start", default="23:00", help="HH:MM quiet start (default 23:00)")
    sp.add_argument("--end", default="07:00", help="HH:MM quiet end (default 07:00)")
    sp.add_argument("--brightness", type=int, default=10, help="eco brightness 0-255 (default 10)")
    sp.add_argument("--disable", action="store_true")
    add_common(sp)

    sp = sub.add_parser("music", help="Native mic music-sync scenes / rhythm")
    sp.add_argument("action", nargs="?", default="scene", choices=["scene", "rhythm", "stop"])
    sp.add_argument("--type", type=int, default=1, help="scene 1-255 (default 1)")
    sp.add_argument("--sensitivity", type=int, default=50, help="mic sensitivity 0-100")
    sp.add_argument("--value", type=int, default=1, help="rhythm loudness 0-255")
    add_common(sp)

    sp = sub.add_parser("graffiti", help="Draw individual pixels (x,y,#rrggbb ...) with graffiti mode")
    sp.add_argument("pixels", nargs="+", help="pixels as x,y,#rrggbb")
    sp.add_argument("--clear", action="store_true", help="clear the screen first")
    add_common(sp)

    sp = sub.add_parser("slots", help="List or clear the 12 persistent device asset slots")
    sp.add_argument("--clear", nargs="+", type=int, metavar="SLOT", help="clear these slots (0-11)")
    add_common(sp)

    sp = sub.add_parser("hold", help="Hold the display away from pet/NOC for N seconds, or clear the hold")
    sp.add_argument("seconds", nargs="?", type=int, default=60)
    sp.add_argument("--clear", action="store_true")
    add_common(sp)

    sp = sub.add_parser("snake", help="Play Snake on the display (new/step/state/stop)")
    sp.add_argument("action", nargs="?", default="state", choices=["new", "step", "state", "stop"])
    sp.add_argument("--dir", dest="direction", help="up/down/left/right (for step)")
    sp.add_argument("--seed", type=int)
    add_common(sp)

    sp = sub.add_parser("screensaver", help="Run a generative screensaver/art animation (starfield, matrix, fire, plasma, aurora, dvd, fireworks, ripples, random, cycle)")
    sp.add_argument("mode", nargs="?", default="random", help="mode name, random, cycle, list, status or stop")
    sp.add_argument("--fps", type=int, default=8, help="animation frame rate 1-15 (default 8)")
    sp.add_argument("--cycle-seconds", type=float, default=None, help="rotate modes every N seconds (cycle mode default 20)")
    sp.add_argument("--seed", type=int, default=None)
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
    if cmd == "notify":
        payload: dict[str, Any] = {"text": " ".join(args.text), "duration": args.duration,
                                   "priority": args.priority}
        if args.color:
            payload["color"] = args.color
        if args.icon:
            payload["icon"] = args.icon
        return _run(call, "POST", "/notify", payload, timeout=30)
    if cmd == "alarm":
        payload = {"slot": args.slot, "hour": args.hour, "minute": args.minute,
                   "ring_duration": args.ring_duration, "buzzer": args.buzzer,
                   "sync_time": args.sync_time, "disable": args.disable}
        if args.weekdays:
            payload["weekdays"] = args.weekdays
        if args.image:
            try:
                with open(args.image, "rb") as fh:
                    payload["data"] = base64.b64encode(fh.read()).decode()
            except OSError as exc:
                print(f"ERROR: cannot read {args.image}: {exc}", file=sys.stderr)
                return 1
            payload["filename"] = args.image.rsplit("/", 1)[-1]
        return _run(call, "POST", "/alarm", payload, timeout=300)
    if cmd == "eco":
        def _hm(s: str) -> tuple[int, int]:
            h, _, m = str(s).partition(":")
            return int(h), int(m or 0)
        sh, sm = _hm(args.start)
        eh, em = _hm(args.end)
        return _run(call, "POST", "/eco", {
            "enabled": not args.disable, "start_hour": sh, "start_minute": sm,
            "end_hour": eh, "end_minute": em, "eco_brightness": args.brightness,
        })
    if cmd == "music":
        payload = {"action": args.action, "type": args.type, "sensitivity": args.sensitivity,
                   "value": args.value}
        return _run(call, "POST", "/music", payload, timeout=30)
    if cmd == "graffiti":
        pixels = []
        for spec in args.pixels:
            parts = spec.split(",", 2)
            if len(parts) != 3:
                print(f"ERROR: pixel must be x,y,#rrggbb: {spec!r}", file=sys.stderr)
                return 2
            pixels.append({"x": int(parts[0]), "y": int(parts[1]), "color": parts[2]})
        return _run(call, "POST", "/graffiti", {"pixels": pixels, "clear": args.clear}, timeout=60)
    if cmd == "slots":
        if args.clear:
            return _run(call, "POST", "/slots/clear", {"slots": args.clear}, timeout=120)
        return _run(call, "GET", "/slots")
    if cmd == "hold":
        if args.clear:
            return _run(call, "POST", "/hold", {"clear": True})
        return _run(call, "POST", "/hold", {"seconds": args.seconds})
    if cmd == "snake":
        if args.action == "new":
            payload = {} if args.seed is None else {"seed": args.seed}
            return _run(call, "POST", "/game/snake/new", payload, timeout=60)
        if args.action == "step":
            return _run(call, "POST", "/game/snake/step", {"dir": args.direction}, timeout=60)
        if args.action == "stop":
            return _run(call, "POST", "/game/snake/stop", {}, timeout=30)
        return _run(call, "GET", "/game/snake")
    if cmd == "screensaver":
        action = str(args.mode).strip().lower()
        if action == "stop":
            return _run(call, "POST", "/screensaver/stop", {}, timeout=30)
        if action in ("status", "list"):
            return _run(call, "GET", "/screensaver")
        payload: dict[str, Any] = {"mode": action, "fps": args.fps}
        if args.cycle_seconds is not None:
            payload["cycle_seconds"] = args.cycle_seconds
        if args.seed is not None:
            payload["seed"] = args.seed
        return _run(call, "POST", "/screensaver/start", payload, timeout=30)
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


def notify_main(argv: list[str] | None = None) -> int:
    """Standalone `pixelnotify` command (same as `pixelbridge notify`)."""
    p = argparse.ArgumentParser(prog="pixelnotify", description="Queue a notification on the 32x32 pixel display")
    p.add_argument("text", nargs="+")
    p.add_argument("--duration", type=float, default=10.0, help="seconds (default 10)")
    p.add_argument("--priority", type=int, default=5, help="1-10 (default 5; 10 preempts lower)")
    p.add_argument("--color", default=None, help="#RRGGBB (default cyan)")
    p.add_argument("--icon", default=None, help="bell, mail, check, alert, heart, chat, info")
    p.add_argument("--url", default=None)
    args = p.parse_args(argv)
    if args.url:
        import os
        os.environ["PIXELBRIDGE_URL"] = args.url
    payload: dict[str, Any] = {"text": " ".join(args.text), "duration": args.duration,
                               "priority": args.priority}
    if args.color:
        payload["color"] = args.color
    if args.icon:
        payload["icon"] = args.icon
    try:
        res = call("POST", "/notify", payload, timeout=30)
    except BridgeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    q = res.get("queue_len", 0)
    print(f"queued: {res.get('queued')!r} (priority {res.get('priority')}, {res.get('duration')}s, {q} waiting)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

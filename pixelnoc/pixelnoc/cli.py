"""Desk NOC command line interface."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

CONTROL_URL = os.environ.get("PIXELNOC_URL", "http://127.0.0.1:8792").rstrip("/")


class NocError(RuntimeError):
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
            raise NocError(parsed.get("error", body)) from None
        except json.JSONDecodeError:
            raise NocError(body or str(exc)) from None
    except urllib.error.URLError as exc:
        raise NocError(f"cannot reach pixelnoc daemon at {CONTROL_URL}: {exc.reason}") from None
    parsed = json.loads(body)
    if not parsed.get("ok"):
        raise NocError(parsed.get("error", "request failed"))
    return parsed


def _print_status(s: dict[str, Any]) -> None:
    st = s.get("stats") or {}
    wx = s.get("weather") or {}
    print(f"Desk NOC: {'PAUSED' if s.get('paused') else 'running'}"
          + (" [yielding to other display user]" if s.get("yielding") else ""))
    print(f"  dashboard: {s.get('displayed_state', 'n/a')}  pages: {s.get('page_seconds')}s  refresh: {s.get('refresh_seconds')}s"
          + (f"  last push: {s.get('last_push_age_s')}s ago" if s.get("last_push_age_s") is not None else "  not pushed yet"))
    if s.get("current_notification"):
        print(f"  notification: {s.get('current_notification')!r} ({s.get('notification_remaining_s')}s left)")
    if s.get("queue"):
        print(f"  queue: {s.get('queue')}")
    if st:
        print(f"  stats: CPU {st.get('cpu')}%  GPU {st.get('gpu')}%"
              + (f" ({st.get('gpu_temp')}°C)" if st.get("gpu_temp") is not None else "")
              + f"  RAM {st.get('ram')}%  disk {st.get('disk')}%  up {round((st.get('uptime') or 0) / 3600)}h")
    if wx:
        print(f"  weather: {wx.get('temp_f')}°F  {wx.get('cond')}  H{wx.get('hi')} L{wx.get('lo')}")
    if s.get("last_error"):
        print(f"  last error: {s.get('last_error')}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pixelnoc", description="Desk NOC dashboard for the 32x32 pixel display")
    p.add_argument("--url", help="control API URL (default $PIXELNOC_URL or http://127.0.0.1:8792)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--url", default=argparse.SUPPRESS, help="control API URL")

    sp = sub.add_parser("serve", help="Run the pixelnoc daemon")
    sp.add_argument("--host", default=os.environ.get("PIXELNOC_HOST", "127.0.0.1"))
    sp.add_argument("--port", type=int, default=int(os.environ.get("PIXELNOC_PORT", "8792")))

    sp = sub.add_parser("status", help="Show NOC status")
    sp.add_argument("--json", action="store_true")
    common(sp)

    sp = sub.add_parser("notify", help="Queue a scrolling notification message")
    sp.add_argument("text", nargs="+")
    sp.add_argument("--duration", type=float, default=10.0, help="seconds to show (default 10)")
    common(sp)

    sp = sub.add_parser("pause", help="Pause the NOC (lets Pixel Pet return)")
    common(sp)
    sp = sub.add_parser("resume", help="Resume the NOC dashboard")
    common(sp)
    sp = sub.add_parser("refresh", help="Force an immediate dashboard redraw")
    common(sp)
    sp = sub.add_parser("clear", help="Clear queued notifications")
    common(sp)

    sp = sub.add_parser("preview", help="Render a preview sheet of the NOC pages to a PNG")
    sp.add_argument("out", nargs="?", default="pixelnoc_preview.png")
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
        from .render import preview_sheet
        preview_sheet(args.out)
        print(f"wrote {args.out}")
        return 0
    try:
        if cmd == "status":
            s = call("GET", "/status")
            if args.json:
                print(json.dumps(s, indent=2))
            else:
                _print_status(s)
            return 0
        if cmd == "notify":
            s = call("POST", "/notify", {"text": " ".join(args.text), "duration": args.duration})
            print(f"queued: {s.get('queued')!r} ({s.get('duration')}s, {s.get('queue_len')} in queue)")
            return 0
        if cmd == "pause":
            call("POST", "/pause", {})
            print("Desk NOC paused — Pixel Pet will take over in ~25s")
            return 0
        if cmd == "resume":
            call("POST", "/resume", {})
            print("Desk NOC resumed")
            return 0
        if cmd == "refresh":
            call("POST", "/refresh", {})
            print("refresh requested")
            return 0
        if cmd == "clear":
            s = call("POST", "/clear", {})
            print(f"cleared {s.get('cleared')} queued notification(s)")
            return 0
    except NocError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    p.error(f"unknown command: {cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())

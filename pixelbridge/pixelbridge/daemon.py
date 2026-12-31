"""PixelBridge daemon: owns the BLE connection and exposes a local HTTP JSON API."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import datetime as _dt
import inspect
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Awaitable, Callable

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from idotmatrix import IDotMatrixClient, ScreenSize
from idotmatrix.modules.clock import ClockStyle
from idotmatrix.modules.effect import EffectStyle
from idotmatrix.modules.text import TextColorMode, TextMode
from idotmatrix.util.image_utils import ResizeMode

from . import preview
from .game import SnakeGame
from .util import DEFAULT_HOST, DEFAULT_MAC, DEFAULT_PORT, parse_color, resolve_enum

log = logging.getLogger("pixelbridge")
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATE_DIR = Path(os.environ.get("PIXELBRIDGE_STATE_DIR", str(Path(__file__).resolve().parent.parent / ".state")))
SLOTS_FILE = STATE_DIR / "slots.json"
PET_URL = os.environ.get("PIXELPET_URL", "http://127.0.0.1:8791").rstrip("/")
NOC_URL = os.environ.get("PIXELNOC_URL", "http://127.0.0.1:8792").rstrip("/")
NOTIFY_SPEED = int(os.environ.get("PIXELBRIDGE_NOTIFY_SPEED", "70"))
NOTIFY_DEFAULT_COLOR = os.environ.get("PIXELBRIDGE_NOTIFY_COLOR", "#00e0ff")
SELFIE_CMD = os.environ.get("PIXELBRIDGE_SELFIE_CMD", str(Path.home() / "pixelcam" / "pixelcam"))
SELFIE_HOLD = int(os.environ.get("PIXELBRIDGE_SELFIE_HOLD", "180"))
NOTIFY_HISTORY_MAX = 20

TEXT_MODE_ALIASES = {
    "fixed": "replace",
    "scroll": "marquee",
    "left": "marquee",
    "lefttoright": "marquee",
    "right": "reversedmarquee",
    "righttoleft": "reversedmarquee",
    "up": "verticalrisingmarquee",
    "down": "verticalloweringmarquee",
    "blink": "blinking",
    "fade": "fading",
}


class Bridge:
    """Single owner of the iDotMatrix BLE client."""

    def __init__(self, mac: str = DEFAULT_MAC):
        self.mac = mac
        self.client: IDotMatrixClient | None = None
        self.connected = False
        self.lock = asyncio.Lock()
        self.last_error: str | None = None
        self.info: dict[str, Any] | None = None
        self.brightness: int | None = None
        self.last_external_ts: float = 0.0
        self.external_hold_until: float = 0.0
        self.last_noc_ts: float = 0.0
        # notification hub
        self.notify_queue: list[dict[str, Any]] = []
        self.notify_current: dict[str, Any] | None = None
        self.notify_until: float = 0.0
        self.notify_seq: int = 0
        self.notify_event: asyncio.Event | None = None
        self.notify_history: list[dict[str, Any]] = []
        # slot uploads we know about (the BLE client's own memory is per-connection)
        self.slots: dict[int, dict[str, Any]] = self._load_slots()
        # snake game
        self.snake: SnakeGame | None = None
        self.snake_last_activity: float = 0.0

    # -- persistent slot metadata + thumbnails -----------------------------
    @staticmethod
    def _load_slots() -> dict[int, dict[str, Any]]:
        try:
            data = json.loads(SLOTS_FILE.read_text())
            if isinstance(data, dict):
                return {int(k): v for k, v in data.items() if isinstance(v, dict)}
        except Exception:
            pass
        return {}

    def save_slots(self) -> None:
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = SLOTS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({str(k): v for k, v in sorted(self.slots.items())}))
            os.replace(tmp, SLOTS_FILE)
        except Exception as exc:
            log.warning("could not save slots: %s", exc)

    def bump_external(self, hold_seconds: float = 0.0) -> None:
        now = time.time()
        self.last_external_ts = now
        if hold_seconds > 0:
            self.external_hold_until = max(self.external_hold_until, now + min(hold_seconds, 86400.0))

    @staticmethod
    def _clear_stale_bluez(mac: str) -> None:
        """BlueZ can keep a dead connection marked Connected: yes after a daemon restart;
        the display then stops advertising and a scan never finds it."""
        try:
            info = subprocess.run(["bluetoothctl", "info", mac], capture_output=True,
                                  text=True, timeout=3).stdout
            if "Connected: yes" in info:
                log.warning("clearing stale BlueZ connection for %s", mac)
                subprocess.run(["bluetoothctl", "disconnect", mac], capture_output=True,
                               text=True, timeout=5)
                time.sleep(0.8)
        except Exception as exc:
            log.debug("stale BlueZ check failed: %s", exc)

    async def _new_client(self) -> IDotMatrixClient:
        await asyncio.to_thread(self._clear_stale_bluez, self.mac)
        c = IDotMatrixClient(
            mac_address=self.mac,
            screen_size=ScreenSize.SIZE_32x32,
            install_signal_handlers=False,
        )
        try:
            c.set_auto_reconnect(True)
        except Exception:
            pass

        def _on_connected() -> None:
            self.connected = True

        def _on_disconnected() -> None:
            self.connected = False

        try:
            c.add_connection_listener(_on_connected, _on_disconnected)
        except Exception:
            pass
        await c.connect()
        self.client = c
        self.connected = True
        try:
            info = await c.common.get_device_info()
            if info is not None:
                self.info = {
                    "firmware_version": getattr(info, "firmware_version", None),
                    "screen_type": getattr(info, "screen_type", None),
                    "password_protected": getattr(info, "password_protected", None),
                    "switch_status": getattr(info, "switch_status", None),
                }
        except Exception as exc:  # device-info is best effort
            log.warning("device info query failed: %s", exc)
        return c

    async def ensure(self) -> IDotMatrixClient:
        if self.client is not None and self.connected:
            return self.client
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None
            self.connected = False
        return await self._new_client()

    async def run(self, operation: Callable[[IDotMatrixClient], Any]) -> Any:
        """Run an operation with one reconnect retry, serialized under the BLE lock."""
        async with self.lock:
            last_exc: Exception | None = None
            for attempt in (1, 2):
                try:
                    client = await self.ensure()
                    result = operation(client)
                    if inspect.isawaitable(result):
                        result = await result
                    self.last_error = None
                    return result
                except Exception as exc:
                    last_exc = exc
                    self.last_error = f"{type(exc).__name__}: {exc}"
                    self.connected = False
                    log.warning("BLE command failed (attempt %d): %s", attempt, exc)
                    try:
                        if self.client is not None:
                            await self.client.disconnect()
                    except Exception:
                        pass
                    self.client = None
                    if attempt == 1:
                        await asyncio.sleep(0.4)
            assert last_exc is not None
            raise last_exc

    async def ping(self) -> None:
        """Try to (re)connect; used by /status."""
        async with self.lock:
            try:
                await asyncio.wait_for(self.ensure(), timeout=20)
                self.last_error = None
            except Exception as exc:
                self.connected = False
                self.last_error = f"{type(exc).__name__}: {exc}"


bridge = Bridge()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _req_int(body: dict[str, Any], key: str, default: int | None = None,
             lo: int | None = None, hi: int | None = None, required: bool = False) -> int | None:
    if key not in body or body[key] is None:
        if required:
            raise ValueError(f"missing required field: {key}")
        return default
    try:
        val = int(body[key])
    except (TypeError, ValueError):
        raise ValueError(f"field {key} must be an integer") from None
    if isinstance(body[key], bool):
        raise ValueError(f"field {key} must be an integer")
    if lo is not None and val < lo:
        raise ValueError(f"field {key} must be >= {lo}")
    if hi is not None and val > hi:
        raise ValueError(f"field {key} must be <= {hi}")
    return val


def _req_bool(body: dict[str, Any], key: str, default: bool | None = None) -> bool | None:
    if key not in body or body[key] is None:
        return default
    val = body[key]
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        if val.strip().lower() in ("1", "true", "yes", "on"):
            return True
        if val.strip().lower() in ("0", "false", "no", "off"):
            return False
    raise ValueError(f"field {key} must be a boolean")


def _decode_bytes(body: dict[str, Any], *, path_key: str = "path",
                  data_key: str = "data") -> tuple[bytes, str]:
    """Return (bytes, filename) from a base64 'data'/'data_base64' field or a desktop 'path'."""
    data_b64 = body.get(data_key) or body.get("data_b64") or body.get("data_base64")
    if data_b64:
        try:
            raw = base64.b64decode(data_b64, validate=False)
        except Exception as exc:
            raise ValueError(f"invalid base64 in {data_key}: {exc}") from None
        name = str(body.get("filename") or "upload.bin")
        return raw, name
    path = body.get(path_key)
    if path:
        p = os.path.expanduser(str(path))
        if not os.path.isfile(p):
            raise ValueError(f"file not found on the bridge host: {p}")
        with open(p, "rb") as fh:
            return fh.read(), os.path.basename(p)
    raise ValueError(f"provide either '{path_key}' (path on the bridge host) or base64 '{data_key}'")


def _image_thumb_b64(raw: bytes) -> str | None:
    try:
        from PIL import Image as PILImage
        im = PILImage.open(io.BytesIO(raw))
        im.seek(0)
        im = im.convert("RGB").resize((32, 32), PILImage.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return None


def json_endpoint(fn: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]):
    async def handler(request: Request) -> JSONResponse:
        try:
            body: dict[str, Any] = {}
            if request.method not in ("GET", "HEAD"):
                raw = await request.body()
                if raw:
                    try:
                        body = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        return JSONResponse({"ok": False, "error": f"invalid JSON body: {exc}"}, status_code=400)
                    if not isinstance(body, dict):
                        return JSONResponse({"ok": False, "error": "JSON body must be an object"}, status_code=400)
                src = body.get("source")
                now_ts = time.time()
                if src == "pixelnoc":
                    bridge.last_noc_ts = now_ts
                elif src in ("pixelpet", "notify", "snake", "config"):
                    pass  # hub/game manage their own hold; settings changes don't pin the screen
                else:
                    bridge.last_external_ts = now_ts
                    try:
                        hold = float(body.get("hold_seconds") or 0)
                    except (TypeError, ValueError):
                        hold = 0.0
                    if hold > 0:
                        bridge.external_hold_until = max(bridge.external_hold_until, now_ts + min(hold, 86400.0))
            result = await fn(body)
            if request.method not in ("GET", "HEAD"):
                raw = body.get("data")
                raw_bytes = None
                if isinstance(raw, str):
                    try:
                        raw_bytes = base64.b64decode(raw)
                    except Exception:
                        raw_bytes = None
                preview.record(request.url.path, body, raw_bytes)
            out: dict[str, Any] = {"ok": True}
            if isinstance(result, dict):
                out.update(result)
            return JSONResponse(out)
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        except Exception as exc:
            log.exception("request failed")
            return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, status_code=500)

    handler.__name__ = getattr(fn, "__name__", "handler")
    return handler


# ---------------------------------------------------------------------------
# endpoint implementations
# ---------------------------------------------------------------------------

async def ep_status(body: dict[str, Any]) -> dict[str, Any]:
    if not bridge.connected:
        await bridge.ping()
    return {
        "connected": bridge.connected,
        "mac": bridge.mac,
        "info": bridge.info,
        "brightness": bridge.brightness,
        "last_error": bridge.last_error,
        "notify_queue": [i["text"] for i in bridge.notify_queue],
        "notify_current": bridge.notify_current["text"] if bridge.notify_current else None,
        "snake": bridge.snake.state() if bridge.snake else None,
    }


async def ep_text(body: dict[str, Any]) -> dict[str, Any]:
    text = body.get("text")
    if text is None or str(text) == "":
        raise ValueError("missing required field: text")
    text = str(text)
    font_size = _req_int(body, "font_size", 16)
    if font_size not in (16, 32):
        raise ValueError("font_size must be 16 or 32")
    mode = resolve_enum(TextMode, body.get("mode", "marquee"), TextMode.MARQUEE, TEXT_MODE_ALIASES)
    speed = _req_int(body, "speed", 95, lo=1, hi=255)
    color_mode = resolve_enum(TextColorMode, body.get("color_mode", "white"), TextColorMode.WHITE)
    color = parse_color(body.get("color"))
    bg = parse_color(body.get("bg_color") or body.get("bg"))
    await bridge.run(lambda c: c.text.show_text(
        text=text, font_size=font_size, text_mode=mode, speed=speed,
        text_color_mode=color_mode, text_color=color, text_bg_color=bg,
    ))
    return {"text": text, "mode": getattr(mode, "name", str(mode)), "speed": speed, "font_size": font_size}


async def ep_color(body: dict[str, Any]) -> dict[str, Any]:
    color = parse_color(body.get("color"))
    if color is None:
        raise ValueError("missing required field: color")
    await bridge.run(lambda c: c.color.show_color(color))
    return {"color": "%02x%02x%02x" % color}


async def ep_brightness(body: dict[str, Any]) -> dict[str, Any]:
    value = _req_int(body, "value", required=True, lo=0, hi=100)
    await bridge.run(lambda c: c.set_brightness(value))
    bridge.brightness = value
    return {"brightness": value}


async def ep_power(body: dict[str, Any]) -> dict[str, Any]:
    on = _req_bool(body, "on", required=True)
    await bridge.run(lambda c: c.turn_on() if on else c.turn_off())
    return {"on": on}


async def ep_flip(body: dict[str, Any]) -> dict[str, Any]:
    flip = _req_bool(body, "flip", required=True)
    await bridge.run(lambda c: c.common.set_screen_flipped(flip))
    return {"flip": flip}


async def ep_time(body: dict[str, Any]) -> dict[str, Any]:
    iso = body.get("iso")
    if iso:
        try:
            when = _dt.datetime.fromisoformat(str(iso))
        except ValueError as exc:
            raise ValueError(f"invalid iso datetime: {exc}") from None
    else:
        when = _dt.datetime.now()
    await bridge.run(lambda c: c.common.set_time(when))
    return {"time": when.isoformat(timespec="seconds")}


async def ep_clock(body: dict[str, Any]) -> dict[str, Any]:
    style = resolve_enum(ClockStyle, body.get("style", 0), ClockStyle.RGBSwipeOutline)
    show_date = _req_bool(body, "show_date", True)
    hour24 = _req_bool(body, "hour24", True)
    color = parse_color(body.get("color"))
    await bridge.run(lambda c: c.clock.show(style=style, show_date=show_date, hour24=hour24, color=color))
    return {"style": getattr(style, "name", str(style)), "show_date": show_date, "hour24": hour24}


async def ep_countdown(body: dict[str, Any]) -> dict[str, Any]:
    action = str(body.get("action", "start")).lower()
    minutes = _req_int(body, "minutes", 0, lo=0, hi=999)
    seconds = _req_int(body, "seconds", 0, lo=0, hi=59)

    def op(c: IDotMatrixClient) -> Any:
        if action == "start":
            return c.countdown.start(minutes, seconds)
        if action == "stop":
            return c.countdown.stop()
        if action == "pause":
            return c.countdown.pause()
        if action == "resume":
            return c.countdown.resume()
        if action == "restart":
            return c.countdown.restart()
        raise ValueError(f"invalid countdown action: {action}")

    await bridge.run(op)
    return {"action": action, "minutes": minutes, "seconds": seconds}


async def ep_chronograph(body: dict[str, Any]) -> dict[str, Any]:
    action = str(body.get("action", "start")).lower()

    def op(c: IDotMatrixClient) -> Any:
        chr_ = c.chronograph
        if action == "start":
            return chr_.start_from_zero()
        if action == "pause":
            return chr_.pause()
        if action == "resume":
            return chr_.resume()
        if action == "reset":
            return chr_.reset()
        raise ValueError(f"invalid chronograph action: {action}")

    await bridge.run(op)
    return {"action": action}


async def ep_score(body: dict[str, Any]) -> dict[str, Any]:
    a = _req_int(body, "a", required=True, lo=0, hi=65535)
    b = _req_int(body, "b", required=True, lo=0, hi=65535)
    await bridge.run(lambda c: c.scoreboard.show(a, b))
    return {"a": a, "b": b}


async def ep_effect(body: dict[str, Any]) -> dict[str, Any]:
    style = resolve_enum(EffectStyle, body.get("style", 0), EffectStyle.GRADIENT_HORIZONTAL_RAINBOW)
    raw_colors = body.get("colors")
    if not raw_colors:
        raise ValueError("missing required field: colors (list of colors)")
    if isinstance(raw_colors, str):
        raw_colors = [p for p in raw_colors.split(";") if p]
    colors = [parse_color(c) for c in raw_colors]
    if not all(c is not None for c in colors):
        raise ValueError("invalid colors list")
    await bridge.run(lambda c: c.effect.show(style, colors))
    return {"style": getattr(style, "name", str(style)), "colors": len(colors)}


async def ep_image(body: dict[str, Any]) -> dict[str, Any]:
    raw, filename = _decode_bytes(body)
    if not raw:
        raise ValueError("empty image data")
    resize_mode = resolve_enum(ResizeMode, body.get("resize_mode", "fit"), ResizeMode.FIT)
    bg = parse_color(body.get("background_color") or "#000000")
    slot = _req_int(body, "slot", None, lo=0, hi=11)
    display_time = _req_int(body, "display_time", 5, lo=0, hi=3600)
    colors = _req_int(body, "colors", 256, lo=2, hi=256)
    is_gif = raw[:6] in (b"GIF87a", b"GIF89a")
    if is_gif:
        palletize = _req_bool(body, "palletize", True)
    else:
        palletize = _req_bool(body, "palletize", False)
    suffix = ".gif" if is_gif else ".png"
    tmp_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".tmp"))
    os.makedirs(tmp_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="pixelbridge-", suffix=suffix, dir=tmp_dir)
    os.close(fd)
    try:
        with open(tmp, "wb") as fh:
            fh.write(raw)
        if is_gif:
            await bridge.run(lambda c: c.gif.upload_gif_file(
                tmp, resize_mode=resize_mode, palletize=palletize,
                background_color=bg, slot=slot, display_time=display_time, colors=colors,
            ))
        else:
            await bridge.run(lambda c: c.image.show_image_file(
                tmp, resize_mode=resize_mode, palletize=palletize,
                background_color=bg, png=True, slot=slot, display_time=display_time, colors=colors,
            ))
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if slot is not None:
        thumb = _image_thumb_b64(raw)
        entry = {
            "state": "filled", "filename": filename, "kind": "gif" if is_gif else "image",
            "source": body.get("source") or "manual", "ts": time.time(),
            "display_time": display_time,
        }
        if thumb:
            entry["thumb"] = thumb
        bridge.slots[slot] = entry
        bridge.save_slots()
    return {"kind": "gif" if is_gif else "image", "bytes": len(raw), "filename": filename,
            "slot": slot, "display_time": display_time}


async def ep_raw(body: dict[str, Any]) -> dict[str, Any]:
    raw, filename = _decode_bytes(body)
    if len(raw) != 32 * 32 * 3:
        raise ValueError(f"raw RGB frame must be exactly {32 * 32 * 3} bytes (32x32x3), got {len(raw)}")
    pixels = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
    use_png = _req_bool(body, "png", True)
    await bridge.run(lambda c: c.image.show_image_pixeldata(pixels, png=use_png))
    return {"pixels": 1024, "bytes": len(raw), "filename": filename, "png": use_png}


async def ep_clear(body: dict[str, Any]) -> dict[str, Any]:
    await bridge.run(lambda c: c.color.show_color((0, 0, 0)))
    return {"color": "000000"}


async def ep_healthz(body: dict[str, Any]) -> dict[str, Any]:
    return {"service": "pixelbridge"}


async def ep_meta(body: dict[str, Any]) -> dict[str, Any]:
    return {
        "last_external_ts": bridge.last_external_ts,
        "external_hold_until": bridge.external_hold_until,
        "last_noc_ts": bridge.last_noc_ts,
        "now": time.time(),
        "connected": bridge.connected,
        "notify_queue_len": len(bridge.notify_queue),
        "notify_current": bridge.notify_current["text"] if bridge.notify_current else None,
    }


# ---------------------------------------------------------------------------
# notification hub
# ---------------------------------------------------------------------------

def _notify_event() -> asyncio.Event:
    if bridge.notify_event is None:
        bridge.notify_event = asyncio.Event()
    return bridge.notify_event


async def _notify_worker() -> None:
    while True:
        try:
            now = time.time()
            cur = bridge.notify_current
            if cur is not None:
                remaining = bridge.notify_until - now
                if remaining > 0:
                    try:
                        await asyncio.wait_for(_notify_event().wait(), timeout=min(remaining, 0.5))
                    except asyncio.TimeoutError:
                        pass
                    _notify_event().clear()
                    continue
                bridge.notify_current = None
            if not bridge.notify_queue:
                _notify_event().clear()
                try:
                    await asyncio.wait_for(_notify_event().wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    pass
                continue
            idx = max(range(len(bridge.notify_queue)),
                      key=lambda i: (bridge.notify_queue[i]["priority"], -bridge.notify_queue[i]["seq"]))
            item = bridge.notify_queue.pop(idx)
            bridge.notify_current = item
            item["shown"] = time.time()
            for h in reversed(bridge.notify_history):
                if h.get("text") == item.get("text") and h.get("shown") is None:
                    h["shown"] = item["shown"]
                    break
            _notify_event().clear()
            dur = float(item["duration"])
            start = time.time()
            bridge.bump_external(dur)
            color = parse_color(item.get("color")) or parse_color(NOTIFY_DEFAULT_COLOR) or (0, 255, 136)
            text = str(item["text"])
            icon = item.get("icon")
            showed_icon = False
            if icon:
                try:
                    im = preview.icon_image(icon, color)
                    pixels = list(im.getdata())
                    await bridge.run(lambda c: c.image.show_image_pixeldata(pixels, png=True))
                    preview.set_image(im, "notify", "notify", text)
                    showed_icon = True
                except Exception as exc:
                    log.warning("notify icon failed: %s", exc)
                await asyncio.sleep(max(0.0, min(1.5, dur / 3.0)))
            if time.time() < start + dur:
                await bridge.run(lambda c: c.text.show_text(
                    text=text, font_size=16, text_mode=TextMode.MARQUEE, speed=NOTIFY_SPEED,
                    text_color_mode=TextColorMode.WHITE, text_color=color, text_bg_color=None))
                preview.set_image(preview.render_text_preview(text, color), "notify", "notify", text)
            bridge.notify_until = start + dur
            if not showed_icon:
                bridge.external_hold_until = max(bridge.external_hold_until, bridge.notify_until)
            else:
                bridge.external_hold_until = max(bridge.external_hold_until, bridge.notify_until)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("notify worker failed")
            await asyncio.sleep(0.5)


async def ep_notify(body: dict[str, Any]) -> dict[str, Any]:
    text = str(body.get("text") or "").strip()
    if not text:
        raise ValueError("missing required field: text")
    try:
        duration = float(body.get("duration", 10))
    except (TypeError, ValueError):
        raise ValueError("duration must be a number") from None
    duration = max(1.0, min(900.0, duration))
    priority = _req_int(body, "priority", 5, lo=1, hi=10)
    color = body.get("color") or NOTIFY_DEFAULT_COLOR
    if parse_color(color) is None:
        raise ValueError("invalid color")
    icon = body.get("icon")
    if icon is not None and not str(icon).strip():
        icon = None
    now = time.time()
    items = ([bridge.notify_current] if bridge.notify_current else []) + bridge.notify_queue
    for it in items:
        if it and it.get("text") == text and now - float(it.get("enqueued", 0)) < 3.0:
            return {"queued": text, "deduped": True, "duration": duration, "priority": priority,
                    "queue_len": len(bridge.notify_queue)}
    bridge.notify_seq += 1
    item = {"text": text, "duration": duration, "priority": priority, "color": color,
            "icon": icon, "enqueued": now, "seq": bridge.notify_seq, "shown": None}
    bridge.notify_queue.append(item)
    bridge.notify_history.append({
        "text": text, "priority": priority, "duration": duration, "icon": icon,
        "queued": now, "shown": None,
    })
    del bridge.notify_history[:-NOTIFY_HISTORY_MAX]
    if bridge.notify_current is not None and priority > int(bridge.notify_current.get("priority", 5)):
        bridge.notify_until = now  # preempt lower-priority message
    _notify_event().set()
    return {"queued": text, "duration": duration, "priority": priority,
            "queue_len": len(bridge.notify_queue),
            "queue": [i["text"] for i in bridge.notify_queue]}


async def ep_notify_clear(body: dict[str, Any]) -> dict[str, Any]:
    n = len(bridge.notify_queue)
    bridge.notify_queue.clear()
    if bridge.notify_current is not None and _req_bool(body, "current", True):
        bridge.notify_until = time.time()
        n += 1
    return {"cleared": n}


async def ep_hold(body: dict[str, Any]) -> dict[str, Any]:
    """Hold the display away from pet/NOC for N seconds (or clear the hold)."""
    if _req_bool(body, "clear", False):
        bridge.external_hold_until = 0.0
        return {"cleared": True, "hold_until": 0.0}
    seconds = _req_int(body, "seconds", 60, lo=1, hi=86400)
    now = time.time()
    bridge.external_hold_until = max(bridge.external_hold_until, now + seconds)
    if (body.get("source") or "") != "pixelnoc":
        bridge.last_external_ts = now
    return {"seconds": seconds, "hold_until": bridge.external_hold_until, "now": now}


# ---------------------------------------------------------------------------
# alarm / eco / music sync / graffiti / device slots
# ---------------------------------------------------------------------------

def _parse_weekdays(value: Any) -> list[int] | None:
    if value is None or value == "" or value == []:
        return None
    names = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    out: list[int] = []
    if isinstance(value, (list, tuple)):
        for x in value:
            out.append(int(x))
    else:
        for part in str(value).split(","):
            part = part.strip().lower()
            if not part:
                continue
            if "-" in part:
                a_s, b_s = part.split("-", 1)
                a = names[a_s] if a_s in names else int(a_s)
                b = names[b_s] if b_s in names else int(b_s)
                if a <= b:
                    out.extend(range(a, b + 1))
                else:
                    out.extend(range(a, 7))
                    out.extend(range(0, b + 1))
            elif part in names:
                out.append(names[part])
            elif part.isdigit():
                out.append(int(part))
            else:
                raise ValueError(f"invalid weekday: {part!r}")
    for d in out:
        if not 0 <= d <= 6:
            raise ValueError("weekdays must be 0..6 (0 = Monday)")
    return out or None


async def ep_alarm(body: dict[str, Any]) -> dict[str, Any]:
    slot = _req_int(body, "slot", 0, lo=0, hi=9)
    hour = _req_int(body, "hour", required=True, lo=0, hi=23)
    minute = _req_int(body, "minute", required=True, lo=0, hi=59)
    ring_duration = _req_int(body, "ring_duration", 10, lo=1, hi=65535)
    buzzer = _req_bool(body, "buzzer", True)
    disable = _req_bool(body, "disable", False)
    weekdays = _parse_weekdays(body.get("weekdays"))
    if disable:
        await bridge.run(lambda c: c.alarm.disable_alarm(
            slot=slot, hour=hour, minute=minute, weekdays=weekdays,
            ring_duration=ring_duration, buzzer=buzzer))
        return {"slot": slot, "hour": hour, "minute": minute, "weekdays": weekdays, "disabled": True}
    sync_time = _req_bool(body, "sync_time", True)
    tmp_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".tmp"))
    os.makedirs(tmp_dir, exist_ok=True)
    if body.get("data") or body.get("path"):
        raw, name = _decode_bytes(body)
        suffix = ".gif" if raw[:6] in (b"GIF87a", b"GIF89a") else ".png"
        fd, tmp = tempfile.mkstemp(prefix="alarm-", suffix=suffix, dir=tmp_dir)
        os.close(fd)
        with open(tmp, "wb") as fh:
            fh.write(raw)
    else:
        im = preview.icon_image("bell")
        fd, tmp = tempfile.mkstemp(prefix="alarm-", suffix=".png", dir=tmp_dir)
        os.close(fd)
        im.save(tmp, format="PNG")
        name = "bell.png"
    try:
        await bridge.run(lambda c: c.alarm.set_alarm(
            slot=slot, hour=hour, minute=minute, file_path=tmp, weekdays=weekdays,
            ring_duration=ring_duration, buzzer=buzzer, sync_time=sync_time))
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
    return {"slot": slot, "hour": hour, "minute": minute, "weekdays": weekdays,
            "ring_duration": ring_duration, "buzzer": buzzer, "image": name, "disabled": False}


async def ep_eco(body: dict[str, Any]) -> dict[str, Any]:
    enabled = _req_bool(body, "enabled", True)
    start_hour = _req_int(body, "start_hour", 23, lo=0, hi=23)
    start_minute = _req_int(body, "start_minute", 0, lo=0, hi=59)
    end_hour = _req_int(body, "end_hour", 7, lo=0, hi=23)
    end_minute = _req_int(body, "end_minute", 0, lo=0, hi=59)
    eco_brightness = _req_int(body, "eco_brightness", 10, lo=0, hi=255)
    await bridge.run(lambda c: c.eco.set_mode(
        enabled=enabled, start_hour=start_hour, start_minute=start_minute,
        end_hour=end_hour, end_minute=end_minute, eco_brightness=eco_brightness))
    return {"enabled": enabled, "start": f"{start_hour:02d}:{start_minute:02d}",
            "end": f"{end_hour:02d}:{end_minute:02d}", "eco_brightness": eco_brightness}


async def ep_music(body: dict[str, Any]) -> dict[str, Any]:
    action = str(body.get("action", "scene")).strip().lower()
    if action in ("scene", "mic", "microphone"):
        typ = _req_int(body, "type", 1, lo=1, hi=255)
        sensitivity = _req_int(body, "sensitivity", 50, lo=0, hi=100)
        await bridge.run(lambda c: c.music_sync.set_mic_type(typ, sensitivity))
        return {"action": "scene", "type": typ, "sensitivity": sensitivity}
    if action in ("rhythm", "frame", "image"):
        value = _req_int(body, "value", 1, lo=0, hi=255)
        await bridge.run(lambda c: c.music_sync.send_image_rythm(value))
        return {"action": "rhythm", "value": value}
    if action in ("stop", "off"):
        await bridge.run(lambda c: c.music_sync.stop_rythm())
        return {"action": "stop"}
    raise ValueError("action must be scene, rhythm or stop")


async def ep_graffiti(body: dict[str, Any]) -> dict[str, Any]:
    raw_pixels = body.get("pixels")
    if not isinstance(raw_pixels, list) or not raw_pixels:
        raise ValueError("missing required field: pixels (list of {x,y,color} or [x,y,color])")
    groups: dict[str, list[tuple[int, int]]] = {}
    for p in raw_pixels:
        if isinstance(p, dict):
            x, y, c = p.get("x"), p.get("y"), p.get("color")
        elif isinstance(p, (list, tuple)) and len(p) >= 3:
            x, y, c = p[0], p[1], p[2]
        else:
            raise ValueError("each pixel must be {x,y,color} or [x,y,color]")
        try:
            xi, yi = int(x), int(y)
        except (TypeError, ValueError):
            raise ValueError(f"invalid pixel coordinates: {x!r},{y!r}") from None
        if not (0 <= xi < 32 and 0 <= yi < 32):
            raise ValueError(f"pixel outside 32x32: {xi},{yi}")
        if parse_color(c) is None:
            raise ValueError(f"invalid color: {c!r}")
        groups.setdefault(str(c), []).append((xi, yi))
    clear_first = _req_bool(body, "clear", False)

    async def op(c: IDotMatrixClient) -> None:
        if clear_first:
            await c.color.show_color((0, 0, 0))
        for col, xys in groups.items():
            await c.graffiti.set_pixels(col, xys)

    await bridge.run(op)
    return {"pixels": len(raw_pixels), "colors": len(groups), "clear": clear_first}


async def ep_slots(body: dict[str, Any]) -> dict[str, Any]:
    known: dict[int, str] = {}
    try:
        if bridge.connected and bridge.client is not None:
            contents = getattr(bridge.client, "_slot_contents", {}) or {}
            for k, v in contents.items():
                known[int(k)] = "empty" if v is None else "filled"
    except Exception:
        pass
    slots: dict[str, Any] = {}
    for s in range(12):
        info: dict[str, Any] = {"slot": s, "known": s in known, "state": known.get(s, "unknown")}
        if s in bridge.slots:
            info.update(bridge.slots[s])
            info["known"] = True
        slots[str(s)] = info
    return {"slots": slots}


async def ep_slots_clear(body: dict[str, Any]) -> dict[str, Any]:
    raw = body.get("slots")
    if raw is None:
        slots = list(range(12))
    elif isinstance(raw, (int, str)):
        slots = [int(x) for x in str(raw).split(",") if x.strip() != ""]
    elif isinstance(raw, (list, tuple)):
        slots = [int(x) for x in raw]
    else:
        raise ValueError("slots must be a list of 0..11 or 'all'")
    for s in slots:
        if not 0 <= s <= 11:
            raise ValueError("slot must be 0..11")
    if not slots:
        return {"cleared": []}
    await bridge.run(lambda c: c.materials.clear(slots))
    for s in slots:
        bridge.slots.pop(s, None)
    bridge.save_slots()
    return {"cleared": slots}


# ---------------------------------------------------------------------------
# snake game
# ---------------------------------------------------------------------------

async def _snake_push(hold: float) -> dict[str, Any]:
    g = bridge.snake
    assert g is not None
    im = g.render()
    pixels = list(im.getdata())
    await bridge.run(lambda c: c.image.show_image_pixeldata(pixels, png=True))
    preview.set_image(im, "snake", "game", f"snake score {g.score}")
    bridge.bump_external(hold)
    bridge.snake_last_activity = time.time()
    return g.state()


async def ep_snake_new(body: dict[str, Any]) -> dict[str, Any]:
    seed = body.get("seed")
    seed = None if seed is None else int(seed)
    bridge.snake = SnakeGame(seed=seed)
    state = await _snake_push(60.0)
    bridge.last_external_ts = time.time()
    return {"game": state, "game_over": False}


async def ep_snake_step(body: dict[str, Any]) -> dict[str, Any]:
    if bridge.snake is None:
        raise ValueError("no snake game; POST /game/snake/new first")
    direction = body.get("dir") if body.get("dir") is not None else body.get("direction")
    state = bridge.snake.step(None if direction is None else str(direction))
    await _snake_push(30.0 if state.get("alive") else 10.0)
    return {"game": state, "game_over": bool(state.get("game_over", not state.get("alive", False)))}


async def ep_snake_state(body: dict[str, Any]) -> dict[str, Any]:
    return {"game": bridge.snake.state() if bridge.snake else None}


async def ep_snake_stop(body: dict[str, Any]) -> dict[str, Any]:
    bridge.snake = None
    return {"stopped": True}


# ---------------------------------------------------------------------------
# remote control aggregation
# ---------------------------------------------------------------------------

def _local_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 1.5) -> dict[str, Any]:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            out = json.loads(resp.read().decode())
            if isinstance(out, dict):
                return out
            return {"ok": True, "result": out}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


async def ep_remote_status(body: dict[str, Any]) -> dict[str, Any]:
    pet = await asyncio.to_thread(_local_json, PET_URL + "/status")
    noc = await asyncio.to_thread(_local_json, NOC_URL + "/status")
    now = time.time()
    return {
        "connected": bridge.connected,
        "mac": bridge.mac,
        "info": bridge.info,
        "brightness": bridge.brightness,
        "last_error": bridge.last_error,
        "meta": {
            "last_external_ts": bridge.last_external_ts,
            "external_hold_until": bridge.external_hold_until,
            "last_noc_ts": bridge.last_noc_ts,
            "now": now,
        },
        "notify": {
            "current": bridge.notify_current["text"] if bridge.notify_current else None,
            "remaining_s": round(max(0.0, bridge.notify_until - now), 1) if bridge.notify_current else 0,
            "queue": [i["text"] for i in bridge.notify_queue],
            "history": list(reversed(bridge.notify_history)),
        },
        "preview": preview.state(),
        "slots": {str(k): v for k, v in sorted(bridge.slots.items())},
        "snake": bridge.snake.state() if bridge.snake else None,
        "pet_ok": bool(pet.get("ok")),
        "pet": pet.get("pet") if pet.get("ok") else None,
        "pet_state": pet.get("displayed_state") if pet.get("ok") else None,
        "pet_chase": pet.get("chase") if pet.get("ok") else None,
        "noc_ok": bool(noc.get("ok")),
        "noc": noc if noc.get("ok") else {"ok": False, "error": noc.get("error")},
    }


async def ep_remote_pet(body: dict[str, Any]) -> dict[str, Any]:
    action = str(body.get("action", "")).strip().lower()
    if action == "chase":
        payload: dict[str, Any] = {}
        if body.get("seconds") is not None:
            payload["seconds"] = body["seconds"]
        return await asyncio.to_thread(_local_json, PET_URL + "/chase", payload, 8.0)
    if action in ("chase-stop", "chase_stop"):
        return await asyncio.to_thread(_local_json, PET_URL + "/chase/stop", {}, 8.0)
    if action not in ("pet", "feed", "play", "sleep", "wake"):
        raise ValueError("action must be pet, feed, play, sleep, wake, chase or chase-stop")
    return await asyncio.to_thread(_local_json, PET_URL + "/" + action, {}, 8.0)


async def ep_remote_noc(body: dict[str, Any]) -> dict[str, Any]:
    action = str(body.get("action", "")).strip().lower()
    if action == "automation":
        payload = {k: body[k] for k in ("auto_brightness", "music") if k in body}
        return await asyncio.to_thread(_local_json, NOC_URL + "/automation", payload, 8.0)
    if action not in ("pause", "resume", "refresh", "clear"):
        raise ValueError("action must be pause, resume, refresh, clear or automation")
    return await asyncio.to_thread(_local_json, NOC_URL + "/" + action, {}, 8.0)


async def ep_selfie(body: dict[str, Any]) -> dict[str, Any]:
    """Take a face-centred camera frame, pixelize it with pixelcam, push it and save a copy."""
    from PIL import Image as PILImage
    tmp_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".tmp"))
    os.makedirs(tmp_root, exist_ok=True)
    tmp_dir = tempfile.mkdtemp(prefix="selfie-", dir=tmp_root)
    try:
        cmd = [SELFIE_CMD, "--once", "--face", "--no-push", "--preview-dir", tmp_dir]
        res = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, timeout=30)
        png_path = os.path.join(tmp_dir, "last.png")
        if res.returncode != 0 or not os.path.isfile(png_path):
            lines = ((res.stderr or "") + "\n" + (res.stdout or "")).strip().splitlines()
            raise ValueError("camera capture failed: " + (lines[-1] if lines else f"rc={res.returncode}"))
        with open(png_path, "rb") as fh:
            raw = fh.read()
        photos = Path.home() / "Pictures" / "pixelcam"
        photos.mkdir(parents=True, exist_ok=True)
        ts = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        saved = photos / f"selfie_{ts}.png"
        saved.write_bytes(raw)
        hold = _req_int(body, "hold", SELFIE_HOLD, lo=1, hi=3600)
        await bridge.run(lambda c: c.image.show_image_file(
            str(saved), resize_mode=ResizeMode.FIT, palletize=False,
            background_color=(0, 0, 0), png=True, slot=None, display_time=5, colors=256))
        now = time.time()
        bridge.last_external_ts = now
        bridge.external_hold_until = max(bridge.external_hold_until, now + hold)
        preview.set_image(PILImage.open(io.BytesIO(raw)), "selfie", "image", saved.name)
        return {"file": str(saved), "filename": saved.name, "hold_seconds": hold}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


async def root_redirect(request: Request) -> Response:
    return RedirectResponse("/remote", status_code=307)


async def remote_page(request: Request) -> Response:
    path = STATIC_DIR / "remote.html"
    if not path.is_file():
        return HTMLResponse("<h1>remote UI not installed</h1>", status_code=404)
    return FileResponse(str(path), media_type="text/html")


async def preview_png(request: Request) -> Response:
    return Response(preview.get_png(256), media_type="image/png",
                    headers={"Cache-Control": "no-store"})


async def manifest_file(request: Request) -> Response:
    path = STATIC_DIR / "manifest.webmanifest"
    if not path.is_file():
        return Response(status_code=404)
    return Response(path.read_bytes(), media_type="application/manifest+json")


async def sw_file(request: Request) -> Response:
    path = STATIC_DIR / "sw.js"
    if not path.is_file():
        return Response(status_code=404)
    return Response(path.read_bytes(), media_type="application/javascript",
                    headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


ENDPOINTS: dict[str, tuple[Callable[[dict[str, Any]], Awaitable[dict[str, Any]]], str]] = {
    "/status": (ep_status, "GET"),
    "/healthz": (ep_healthz, "GET"),
    "/meta": (ep_meta, "GET"),
    "/text": (ep_text, "POST"),
    "/color": (ep_color, "POST"),
    "/brightness": (ep_brightness, "POST"),
    "/power": (ep_power, "POST"),
    "/flip": (ep_flip, "POST"),
    "/time": (ep_time, "POST"),
    "/clock": (ep_clock, "POST"),
    "/countdown": (ep_countdown, "POST"),
    "/chronograph": (ep_chronograph, "POST"),
    "/score": (ep_score, "POST"),
    "/effect": (ep_effect, "POST"),
    "/image": (ep_image, "POST"),
    "/frame": (ep_raw, "POST"),
    "/raw": (ep_raw, "POST"),
    "/clear": (ep_clear, "POST"),
    "/notify": (ep_notify, "POST"),
    "/notify/clear": (ep_notify_clear, "POST"),
    "/hold": (ep_hold, "POST"),
    "/alarm": (ep_alarm, "POST"),
    "/eco": (ep_eco, "POST"),
    "/music": (ep_music, "POST"),
    "/graffiti": (ep_graffiti, "POST"),
    "/slots": (ep_slots, "GET"),
    "/slots/clear": (ep_slots_clear, "POST"),
    "/game/snake": (ep_snake_state, "GET"),
    "/game/snake/new": (ep_snake_new, "POST"),
    "/game/snake/step": (ep_snake_step, "POST"),
    "/game/snake/stop": (ep_snake_stop, "POST"),
    "/remote/status": (ep_remote_status, "GET"),
    "/remote/pet": (ep_remote_pet, "POST"),
    "/remote/noc": (ep_remote_noc, "POST"),
    "/remote/selfie": (ep_selfie, "POST"),
}


@contextlib.asynccontextmanager
async def lifespan(app: Starlette):
    bridge.notify_event = asyncio.Event()
    hub_task = asyncio.create_task(_notify_worker())
    try:
        yield
    finally:
        hub_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await hub_task


def create_app() -> Starlette:
    routes: list[Any] = []
    for path, (fn, method) in ENDPOINTS.items():
        routes.append(Route(path, json_endpoint(fn), methods=[method]))
    routes.append(Route("/", root_redirect, methods=["GET"]))
    routes.append(Route("/remote", remote_page, methods=["GET"]))
    routes.append(Route("/preview.png", preview_png, methods=["GET"]))
    routes.append(Route("/manifest.webmanifest", manifest_file, methods=["GET"]))
    routes.append(Route("/sw.js", sw_file, methods=["GET"]))
    if STATIC_DIR.is_dir():
        routes.append(Mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static"))
    return Starlette(routes=routes, lifespan=lifespan)


def serve(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, mac: str | None = None) -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if mac:
        bridge.mac = mac
    tmp_dir = os.path.join(os.path.dirname(__file__), "..", ".tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    log.info("pixelbridge daemon listening on http://%s:%d (display %s)", host, port, bridge.mac)

    async def _amain() -> None:
        config = uvicorn.Config(create_app(), host=host, port=port, log_level="warning")
        server = uvicorn.Server(config)
        try:
            await server.serve()
        finally:
            try:
                if bridge.client is not None:
                    await bridge.client.disconnect()
            except Exception:
                pass

    asyncio.run(_amain())

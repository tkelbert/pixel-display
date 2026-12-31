"""PixelBridge daemon: owns the BLE connection and exposes a local HTTP JSON API."""

from __future__ import annotations

import asyncio
import base64
import datetime as _dt
import inspect
import json
import logging
import os
import tempfile
import time
from typing import Any, Awaitable, Callable

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from idotmatrix import IDotMatrixClient, ScreenSize
from idotmatrix.modules.clock import ClockStyle
from idotmatrix.modules.effect import EffectStyle
from idotmatrix.modules.text import TextColorMode, TextMode
from idotmatrix.util.image_utils import ResizeMode

from .util import DEFAULT_HOST, DEFAULT_MAC, DEFAULT_PORT, parse_color, resolve_enum

log = logging.getLogger("pixelbridge")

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

    async def _new_client(self) -> IDotMatrixClient:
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
                elif src != "pixelpet":
                    bridge.last_external_ts = now_ts
                    try:
                        hold = float(body.get("hold_seconds") or 0)
                    except (TypeError, ValueError):
                        hold = 0.0
                    if hold > 0:
                        bridge.external_hold_until = max(bridge.external_hold_until, now_ts + min(hold, 86400.0))
            result = await fn(body)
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
    }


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
}


def create_app() -> Starlette:
    routes = []
    for path, (fn, method) in ENDPOINTS.items():
        routes.append(Route(path, json_endpoint(fn), methods=[method]))
    return Starlette(routes=routes)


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

"""PixelBridge MCP stdio server (mcp 2.x MCPServer)."""

from __future__ import annotations

import json
import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from .client import call
from .util import BridgeError

mcp = MCPServer(
    name="pixelbridge",
    instructions=(
        "Control the 32x32 iDotMatrix LED pixel display attached via Bluetooth to the desktop. "
        "The display is driven through the pixelbridge HTTP daemon on 127.0.0.1:8787. "
        "Use display_text / show_color / show_image / show_raw_frame to draw, "
        "set_brightness and set_power for basic control, show_clock, start_countdown, show_score, show_effect for widgets."
    ),
)


def _call(method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 60.0) -> dict[str, Any]:
    try:
        return call(method, path, payload, timeout=timeout)
    except BridgeError as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def pixelbridge_status() -> dict[str, Any]:
    """Get pixelbridge daemon and display connection status (connected, firmware, brightness, errors)."""
    return _call("GET", "/status")


@mcp.tool()
def display_text(
    text: str,
    mode: str = "marquee",
    speed: int = 95,
    font_size: int = 16,
    color: str | None = None,
    bg_color: str | None = None,
    color_mode: str = "white",
) -> dict[str, Any]:
    """Show text on the pixel display. mode: replace/fixed, marquee (scroll), reversed_marquee, vertical_rising_marquee, vertical_lowering_marquee, blinking, fading, tetris, filling; or int 0-8. font_size: 16 or 32. color/bg_color: #RRGGBB. color_mode: white, rgb, rainbow_1..4."""
    payload: dict[str, Any] = {"text": text, "mode": mode, "speed": speed, "font_size": font_size, "color_mode": color_mode}
    if color:
        payload["color"] = color
    if bg_color:
        payload["bg_color"] = bg_color
    return _call("POST", "/text", payload)


@mcp.tool()
def show_color(color: str) -> dict[str, Any]:
    """Fill the whole display with a solid color (#RRGGBB or r,g,b)."""
    return _call("POST", "/color", {"color": color})


@mcp.tool()
def clear_display() -> dict[str, Any]:
    """Turn all pixels off (solid black)."""
    return _call("POST", "/clear", {})


@mcp.tool()
def set_brightness(value: int) -> dict[str, Any]:
    """Set display brightness, 0-100."""
    return _call("POST", "/brightness", {"value": value})


@mcp.tool()
def set_power(on: bool) -> dict[str, Any]:
    """Turn the display on (true) or off (false)."""
    return _call("POST", "/power", {"on": on})


@mcp.tool()
def rotate_display(flip: bool = True) -> dict[str, Any]:
    """Flip/rotate the display 180 degrees."""
    return _call("POST", "/flip", {"flip": flip})


@mcp.tool()
def show_clock(style: str = "0", show_date: bool = True, hour24: bool = True, color: str | None = None) -> dict[str, Any]:
    """Show the clock. style: name or 0-7 (RGBSwipeOutline, ChristmasTree, Checkers, Color, Hourglass, AlarmClock, Outlines, RGBCorners)."""
    payload: dict[str, Any] = {"style": style, "show_date": show_date, "hour24": hour24}
    if color:
        payload["color"] = color
    return _call("POST", "/clock", payload)


@mcp.tool()
def start_countdown(minutes: int, seconds: int = 0, action: str = "start") -> dict[str, Any]:
    """Start (or stop/pause/resume/restart) the countdown timer."""
    return _call("POST", "/countdown", {"action": action, "minutes": minutes, "seconds": seconds})


@mcp.tool()
def show_score(a: int, b: int) -> dict[str, Any]:
    """Show the two-player scoreboard."""
    return _call("POST", "/score", {"a": a, "b": b})


@mcp.tool()
def show_effect(style: str = "0", colors: list[str] | None = None) -> dict[str, Any]:
    """Show a built-in effect. style: name or 0-6; colors: list of #RRGGBB."""
    payload: dict[str, Any] = {"style": style, "colors": colors or ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]}
    return _call("POST", "/effect", payload)


@mcp.tool()
def show_image(
    path: str | None = None,
    data_base64: str | None = None,
    filename: str = "upload.png",
    slot: int | None = None,
    display_time: int = 5,
    resize: str = "fit",
    palletize: bool | None = None,
    colors: int = 256,
    background_color: str = "#000000",
) -> dict[str, Any]:
    """Show an image or animated GIF on the pixel display (32x32). Provide either a path ON the desktop/bridge host or the file bytes as base64. slot (0-11) stores it in the persistent Device Assets carousel instead of showing live."""
    payload: dict[str, Any] = {
        "filename": filename, "display_time": display_time, "resize_mode": resize,
        "colors": colors, "background_color": background_color,
    }
    if path and data_base64:
        raise ValueError("provide only one of path or data_base64")
    if path:
        payload["path"] = path
    elif data_base64:
        payload["data"] = data_base64
    else:
        raise ValueError("one of path or data_base64 is required")
    if slot is not None:
        payload["slot"] = slot
    if palletize is not None:
        payload["palletize"] = palletize
    return _call("POST", "/image", payload, timeout=300)


@mcp.tool()
def show_raw_frame(data_base64: str) -> dict[str, Any]:
    """Push a 32x32 RGB raw frame (exactly 3072 bytes, row-major RGB, base64-encoded)."""
    return _call("POST", "/frame", {"data": data_base64}, timeout=120)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

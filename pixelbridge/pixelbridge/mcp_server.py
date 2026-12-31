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
        "Use display_text / show_color / show_image / show_raw_frame / draw_graffiti to draw, "
        "set_brightness and set_power for basic control, show_clock, start_countdown, show_score, show_effect for widgets. "
        "notify queues priority notifications (icons: bell, mail, check, alert, heart, chat, info); "
        "set_alarm / set_eco / music_sync expose native device modes; list_slots / clear_slots manage the 12 persistent slots; "
        "snake_new / snake_step / snake_state / snake_stop play Snake on the display; "
        "list_screensavers / start_screensaver / stop_screensaver run generative pixel-art screensavers."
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


@mcp.tool()
def notify(text: str, duration: float = 10.0, priority: int = 5,
           color: str | None = None, icon: str | None = None) -> dict[str, Any]:
    """Queue a notification on the display. duration seconds (1-900), priority 1-10 (10 preempts lower; alerts), color #RRGGBB, icon: bell/mail/check/alert/heart/chat/info."""
    payload: dict[str, Any] = {"text": text, "duration": duration, "priority": priority}
    if color:
        payload["color"] = color
    if icon:
        payload["icon"] = icon
    return _call("POST", "/notify", payload)


@mcp.tool()
def set_alarm(hour: int, minute: int, slot: int = 0, weekdays: str | None = None,
              ring_duration: int = 10, buzzer: bool = True, disable: bool = False) -> dict[str, Any]:
    """Set or disable a native alarm on the display. weekdays e.g. 'mon-fri' or '0,2,4' (omit for one-shot). ring_duration seconds. Only slot 0 is known to ring."""
    payload: dict[str, Any] = {"hour": hour, "minute": minute, "slot": slot,
                               "ring_duration": ring_duration, "buzzer": buzzer, "disable": disable}
    if weekdays:
        payload["weekdays"] = weekdays
    return _call("POST", "/alarm", payload, timeout=300)


@mcp.tool()
def set_eco(enabled: bool = True, start: str = "23:00", end: str = "07:00",
            brightness: int = 10) -> dict[str, Any]:
    """Configure the display's built-in night dimming (eco mode). times HH:MM, brightness 0-255."""
    def _hm(s: str) -> tuple[int, int]:
        h, _, m = str(s).partition(":")
        return int(h), int(m or 0)
    sh, sm = _hm(start)
    eh, em = _hm(end)
    return _call("POST", "/eco", {"enabled": enabled, "start_hour": sh, "start_minute": sm,
                                  "end_hour": eh, "end_minute": em, "eco_brightness": brightness})


@mcp.tool()
def music_sync(action: str = "scene", scene_type: int = 1, sensitivity: int = 50,
               value: int = 1) -> dict[str, Any]:
    """Native mic music sync. action: scene (scene_type 1-255, sensitivity 0-100) or stop. (rhythm sends one animation frame value 0-255.)"""
    return _call("POST", "/music", {"action": action, "type": scene_type,
                                    "sensitivity": sensitivity, "value": value}, timeout=30)


@mcp.tool()
def draw_graffiti(pixels: list[list[Any]], clear: bool = False) -> dict[str, Any]:
    """Draw individual pixels with graffiti mode. pixels: [[x, y, '#rrggbb'], ...] within 32x32. clear=True clears the display first."""
    return _call("POST", "/graffiti", {"pixels": pixels, "clear": clear}, timeout=60)


@mcp.tool()
def list_slots() -> dict[str, Any]:
    """List the 12 persistent device asset slots and what is known to be stored in them."""
    return _call("GET", "/slots")


@mcp.tool()
def clear_slots(slots: list[int] | None = None) -> dict[str, Any]:
    """Clear persistent device asset slots (0-11); omit slots to clear all 12."""
    payload: dict[str, Any] = {} if slots is None else {"slots": slots}
    return _call("POST", "/slots/clear", payload, timeout=120)


@mcp.tool()
def snake_new(seed: int | None = None) -> dict[str, Any]:
    """Start a new Snake game on the display (16x16 grid drawn in 2x2 blocks). returns game state."""
    payload: dict[str, Any] = {} if seed is None else {"seed": seed}
    return _call("POST", "/game/snake/new", payload, timeout=60)


@mcp.tool()
def snake_step(direction: str | None = None) -> dict[str, Any]:
    """Advance Snake one tick. direction: up/down/left/right (or omit to keep going). returns state with score, head, food, alive and game_over. Plan the route to food without hitting walls or yourself."""
    return _call("POST", "/game/snake/step", {"dir": direction}, timeout=60)


@mcp.tool()
def snake_state() -> dict[str, Any]:
    """Get the current Snake game state (or null if no game)."""
    return _call("GET", "/game/snake")


@mcp.tool()
def snake_stop() -> dict[str, Any]:
    """End the current Snake game and let the pet/NOC take the display back."""
    return _call("POST", "/game/snake/stop", {})


@mcp.tool()
def list_screensavers() -> dict[str, Any]:
    """List available generative screensaver/art modes and current screensaver state."""
    return _call("GET", "/screensaver")


@mcp.tool()
def start_screensaver(mode: str = "random", fps: int = 8, cycle_seconds: float | None = None,
                      seed: int | None = None) -> dict[str, Any]:
    """Start a generative pixel-art screensaver. mode: starfield, matrix, fire, plasma, aurora, dvd, fireworks, ripples, random, or cycle. fps 1-15. cycle_seconds rotates modes while running."""
    payload: dict[str, Any] = {"mode": mode, "fps": fps}
    if cycle_seconds is not None:
        payload["cycle_seconds"] = cycle_seconds
    if seed is not None:
        payload["seed"] = seed
    return _call("POST", "/screensaver/start", payload, timeout=30)


@mcp.tool()
def stop_screensaver() -> dict[str, Any]:
    """Stop the running screensaver and let the pet/NOC take the display back."""
    return _call("POST", "/screensaver/stop", {})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

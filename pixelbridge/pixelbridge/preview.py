"""Last-frame preview and simple 32x32 renderers for the pixelbridge remote UI."""

from __future__ import annotations

import base64
import io
import threading
import time
from typing import Any

from PIL import Image, ImageDraw

W = H = 32
BG = (4, 6, 14)
WHITE = (232, 244, 255)
CYAN = (0, 220, 255)
GREEN = (0, 255, 136)
YELLOW = (255, 210, 63)
RED = (255, 80, 90)
PURPLE = (140, 105, 255)
PINK = (255, 107, 157)

F3: dict[str, list[str]] = {
    "0": ["###", "#.#", "#.#", "#.#", "###"], "1": [".#.", "##.", ".#.", ".#.", "###"],
    "2": ["###", "..#", "###", "#..", "###"], "3": ["###", "..#", ".##", "..#", "###"],
    "4": ["#.#", "#.#", "###", "..#", "..#"], "5": ["###", "#..", "###", "..#", "###"],
    "6": ["###", "#..", "###", "#.#", "###"], "7": ["###", "..#", "..#", "..#", "..#"],
    "8": ["###", "#.#", "###", "#.#", "###"], "9": ["###", "#.#", "###", "..#", "###"],
    "A": [".#.", "#.#", "###", "#.#", "#.#"], "B": ["##.", "#.#", "##.", "#.#", "##."],
    "C": [".##", "#..", "#..", "#..", ".##"], "D": ["##.", "#.#", "#.#", "#.#", "##."],
    "E": ["###", "#..", "##.", "#..", "###"], "F": ["###", "#..", "##.", "#..", "#.."],
    "G": [".##", "#..", "#.#", "#.#", ".##"], "H": ["#.#", "#.#", "###", "#.#", "#.#"],
    "I": ["###", ".#.", ".#.", ".#.", "###"], "J": ["..#", "..#", "..#", "#.#", ".#."],
    "K": ["#.#", "#.#", "##.", "#.#", "#.#"], "L": ["#..", "#..", "#..", "#..", "###"],
    "M": ["#.#", "###", "###", "#.#", "#.#"], "N": ["#.#", "##.", "###", ".##", "#.#"],
    "O": ["###", "#.#", "#.#", "#.#", "###"], "P": ["##.", "#.#", "##.", "#..", "#.."],
    "Q": ["###", "#.#", "#.#", "###", "..#"], "R": ["##.", "#.#", "##.", "#.#", "#.#"],
    "S": [".##", "#..", ".#.", "..#", "##."], "T": ["###", ".#.", ".#.", ".#.", ".#."],
    "U": ["#.#", "#.#", "#.#", "#.#", "###"], "V": ["#.#", "#.#", "#.#", "#.#", ".#."],
    "W": ["#.#", "#.#", "###", "###", "#.#"], "X": ["#.#", "#.#", ".#.", "#.#", "#.#"],
    "Y": ["#.#", "#.#", ".#.", ".#.", ".#."], "Z": ["###", "..#", ".#.", "#..", "###"],
    " ": ["...", "...", "...", "...", "..."], ":": ["...", ".#.", "...", ".#.", "..."],
    ".": ["...", "...", "...", "...", ".#."], "-": ["...", "...", "###", "...", "..."],
    "!": [".#.", ".#.", ".#.", "...", ".#."], "?": ["###", "..#", ".##", "...", ".#."],
}

F5: dict[str, list[str]] = {
    "0": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": [".###.", "#...#", "....#", "..##.", "....#", "#...#", ".###."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": [".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."],
    ":": [".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
}

_lock = threading.Lock()
_image: Image.Image | None = None
_meta: dict[str, Any] = {"ts": 0.0, "source": None, "kind": "idle", "label": "No frame yet"}


def _draw_text(im: Image.Image, x: int, y: int, text: str, color: tuple[int, int, int],
               font: dict[str, list[str]] = F3) -> int:
    px = im.load()
    cur = x
    for ch in text:
        glyph = font.get(ch.upper(), font.get("?"))
        if glyph is None:
            cur += 4
            continue
        for gy, row in enumerate(glyph):
            for gx, c in enumerate(row):
                if c == "#":
                    xx, yy = cur + gx, y + gy
                    if 0 <= xx < W and 0 <= yy < H:
                        px[xx, yy] = color
        cur += len(glyph[0]) + 1
    return cur - x


def _canvas(color: tuple[int, int, int] = BG) -> Image.Image:
    return Image.new("RGB", (W, H), color)


def _wrap_text(text: str, max_chars: int) -> list[str]:
    words = text.upper().split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = w if not cur else cur + " " + w
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w[:max_chars]
        if len(lines) >= 3:
            break
    if cur and len(lines) < 3:
        lines.append(cur)
    return lines[:3]


def render_text_preview(text: str, color: tuple[int, int, int] = WHITE) -> Image.Image:
    im = _canvas()
    lines = _wrap_text(text, 8)
    y = max(2, 6 * len(lines) // 2) if len(lines) < 3 else 4
    if len(lines) == 1:
        y = 11
    elif len(lines) == 2:
        y = 7
    for line in lines:
        w = len(line) * 4 - 1
        _draw_text(im, max(1, (W - w) // 2), y, line, color)
        y += 7
    return im


def render_clock_preview() -> Image.Image:
    import datetime as dt
    im = _canvas()
    now = dt.datetime.now()
    hh, mm = now.strftime("%H"), now.strftime("%M")
    _draw_text(im, 1, 5, hh, WHITE, F5)
    _draw_text(im, 13, 5, ":", CYAN, F5)
    _draw_text(im, 19, 5, mm, WHITE, F5)
    _draw_text(im, 16 - len(now.strftime("%m/%d")) * 2, 15, now.strftime("%m/%d"), (170, 190, 220))
    return im


def icon_image(name: str, color: tuple[int, int, int] = WHITE, bg: tuple[int, int, int] = BG) -> Image.Image:
    """Simple 32x32 pixel icons for notifications."""
    im = _canvas(bg)
    d = ImageDraw.Draw(im)
    name = (name or "").strip().lower()
    if name in ("alert", "warn", "warning", "bang", "!"):
        d.polygon([(16, 3), (30, 27), (2, 27)], outline=YELLOW, fill=None)
        d.line([(16, 11), (16, 19)], fill=YELLOW, width=3)
        d.rectangle([14, 22, 18, 25], fill=YELLOW)
    elif name in ("check", "ok", "done", "success"):
        d.ellipse([3, 3, 28, 28], outline=GREEN, width=3)
        d.line([(9, 16), (14, 22), (24, 10)], fill=GREEN, width=4)
    elif name in ("mail", "email", "envelope"):
        d.rectangle([3, 8, 28, 24], outline=CYAN, width=2)
        d.line([(4, 9), (16, 18), (28, 9)], fill=CYAN, width=2)
    elif name in ("bell", "ring", "alarm"):
        d.chord([6, 4, 26, 24], 180, 360, fill=YELLOW)
        d.rectangle([8, 14, 24, 23], fill=YELLOW)
        d.ellipse([13, 24, 19, 29], fill=YELLOW)
        d.rectangle([14, 2, 18, 4], fill=YELLOW)
    elif name in ("heart", "love", "pet"):
        d.ellipse([4, 8, 16, 20], fill=PINK)
        d.ellipse([16, 8, 28, 20], fill=PINK)
        d.polygon([(4, 16), (28, 16), (16, 29)], fill=PINK)
    elif name in ("chat", "message", "sms"):
        d.rounded_rectangle([4, 6, 28, 22], radius=4, outline=WHITE, width=2)
        d.polygon([(9, 21), (14, 21), (8, 27)], fill=WHITE)
    else:
        d.ellipse([4, 4, 28, 28], outline=color, width=3)
        d.rectangle([14, 10, 18, 19], fill=color)
        d.rectangle([14, 22, 18, 25], fill=color)
    return im


def set_image(im: Image.Image, source: str | None = None, kind: str = "image",
              label: str = "") -> None:
    global _image
    rgb = im.convert("RGB")
    if rgb.size != (W, H):
        rgb = rgb.resize((W, H), Image.Resampling.LANCZOS)
    with _lock:
        _image = rgb.copy()
        _meta.update({"ts": time.time(), "source": source, "kind": kind, "label": label})


def set_pixels(pixels: list[tuple[int, int, int]], source: str | None = None,
               label: str = "raw frame") -> None:
    im = Image.new("RGB", (W, H))
    im.putdata(pixels[: W * H])
    set_image(im, source, "frame", label)


def get_image() -> Image.Image | None:
    with _lock:
        return None if _image is None else _image.copy()


def state() -> dict[str, Any]:
    with _lock:
        return dict(_meta)


def get_png(size: int = 256) -> bytes:
    with _lock:
        im = _image.copy() if _image is not None else None
    if im is None:
        im = _canvas((10, 12, 20))
        _draw_text(im, 7, 13, "NO SIG", (95, 110, 140))
    if im.size != (size, size):
        im = im.resize((size, size), Image.Resampling.NEAREST)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def record(path: str, body: dict[str, Any], raw: bytes | None = None) -> None:
    """Update the preview after a successful pixelbridge command."""
    source = body.get("source") or "manual"
    try:
        if path == "/image":
            if raw is None and body.get("data"):
                raw = base64.b64decode(body["data"])
            if raw is None and body.get("path"):
                with open(str(body["path"]), "rb") as fh:
                    raw = fh.read()
            if raw:
                im = Image.open(io.BytesIO(raw))
                im.seek(0)
                if body.get("slot") is not None:
                    label = f"{body.get('filename') or 'image'} → slot {body.get('slot')}"
                    # slot upload cycles later; don't pretend it is live, keep old preview
                    return
                set_image(im, source, "image", str(body.get("filename") or "image"))
        elif path == "/frame" or path == "/raw":
            if raw is None and body.get("data"):
                raw = base64.b64decode(body["data"])
            if raw and len(raw) == W * H * 3:
                pix = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
                set_pixels(pix, source, str(body.get("filename") or "frame"))
        elif path == "/color":
            c = body.get("color") or "#000000"
            from .util import parse_color
            col = parse_color(c) or (0, 0, 0)
            set_image(_canvas(col), source, "color", str(c))
        elif path == "/clear":
            set_image(_canvas((0, 0, 0)), source, "clear", "cleared")
        elif path == "/text":
            from .util import parse_color
            col = parse_color(body.get("color")) or WHITE
            set_image(render_text_preview(str(body.get("text") or ""), col), source, "text",
                      str(body.get("text") or ""))
        elif path == "/clock":
            set_image(render_clock_preview(), source, "clock", "clock")
        elif path == "/power":
            if not body.get("on", True):
                set_image(_canvas((0, 0, 0)), source, "power", "display off")
        elif path == "/effect":
            colors = body.get("colors") or ["#ff0000", "#00ff00", "#0000ff"]
            from .util import parse_color
            cols = [parse_color(c) or (0, 0, 0) for c in colors]
            im = _canvas()
            d = ImageDraw.Draw(im)
            bands = max(1, len(cols))
            for i in range(W):
                col = cols[min(bands - 1, i * bands // W)]
                d.line([(i, 0), (i, H - 1)], fill=col)
            set_image(im, source, "effect", f"effect {body.get('style')}")
        elif path == "/notify":
            pass  # hub records when it actually shows the notification
        elif path == "/graffiti":
            im = _canvas((0, 0, 0)) if body.get("clear") else (get_image() or _canvas())
            px = im.load()
            pixels = body.get("pixels") or []
            from .util import parse_color
            for p in pixels:
                if isinstance(p, dict):
                    x, y, c = p.get("x"), p.get("y"), p.get("color")
                else:
                    x, y, c = p[0], p[1], p[2]
                col = parse_color(c)
                if col is not None and col is not False and 0 <= int(x) < W and 0 <= int(y) < H:
                    px[int(x), int(y)] = col
            set_image(im, source, "graffiti", "pixel draw")
    except Exception:
        pass

"""32x32 pixel-art rendering for the Desk NOC pages."""

from __future__ import annotations

import datetime as dt
import io
from typing import Any

from PIL import Image, ImageDraw

from .fonts import F3, F5

W = H = 32
BG = (4, 6, 14)
WHITE = (232, 244, 255)
SOFT = (170, 190, 220)
DIM = (95, 110, 140)
CYAN = (0, 220, 255)
GREEN = (0, 255, 136)
YELLOW = (255, 210, 63)
RED = (255, 80, 90)
PURPLE = (140, 105, 255)
PINK = (255, 107, 157)
ORANGE = (255, 159, 67)
CLOUD = (214, 226, 255)
CLOUD_SH = (150, 168, 205)
BOLT = (255, 225, 80)
MOON = (255, 244, 190)


def canvas() -> Image.Image:
    return Image.new("RGB", (W, H), BG)


def text_width(text: str, font: dict[str, list[str]] = F3) -> int:
    total = 0
    for i, ch in enumerate(text):
        glyph = font.get(ch, font.get("?"))
        if glyph is None:
            continue
        total += len(glyph[0])
        if i < len(text) - 1:
            total += 1
    return total


def draw_text(im: Image.Image, x: int, y: int, text: str, color: tuple[int, int, int] = WHITE,
              font: dict[str, list[str]] = F3, anchor: str = "left") -> int:
    """Draw pixel text; returns total width."""
    w = text_width(text, font)
    if anchor == "center":
        x = x - w // 2
    elif anchor == "right":
        x = x - w
    px = im.load()
    cur = x
    for ch in text:
        glyph = font.get(ch, font.get("?"))
        if glyph is None:
            cur += 3 + 1
            continue
        for gy, row in enumerate(glyph):
            for gx, c in enumerate(row):
                if c == "#":
                    xx, yy = cur + gx, y + gy
                    if 0 <= xx < W and 0 <= yy < H:
                        px[xx, yy] = color
        cur += len(glyph[0]) + 1
    return w


def draw_bar(im: Image.Image, x: int, y: int, w: int, h: int, frac: float,
             color: tuple[int, int, int]) -> None:
    frac = max(0.0, min(1.0, frac))
    d = ImageDraw.Draw(im)
    d.rectangle([x, y, x + w - 1, y + h - 1], fill=(20, 26, 44))
    inner = w - 2
    fill = int(round(frac * inner))
    if fill > 0:
        d.rectangle([x + 1, y + 1, x + fill, y + h - 2], fill=color)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

def render_clock(now: dt.datetime, colon_on: bool = True) -> Image.Image:
    im = canvas()
    hh = now.strftime("%H")
    mm = now.strftime("%M")
    # 2+1+5(colon)+1+2 => 11 + 1 + 5 + 1 + 11 = 29
    x0 = 1
    y0 = 5
    w1 = draw_text(im, x0, y0, hh, WHITE, F5)
    cx = x0 + w1 + 1
    if colon_on:
        # draw only the colon dots (F5 colon masked to its dots in cyan)
        draw_text(im, cx, y0, ":", CYAN, F5)
    x2 = cx + 5 + 1
    draw_text(im, x2, y0, mm, WHITE, F5)
    date_s = now.strftime("%m/%d")
    draw_text(im, 16, 16, date_s, SOFT, F3, "center")
    day_s = now.strftime("%a").upper()
    draw_text(im, 16, 24, day_s, PURPLE, F3, "center")
    return im


def render_system(stats: dict[str, Any]) -> Image.Image:
    im = canvas()
    rows = [
        ("CPU", stats.get("cpu"), CYAN),
        ("GPU", stats.get("gpu"), PURPLE),
        ("RAM", stats.get("ram"), YELLOW),
    ]
    y = 1
    for label, val, color in rows:
        draw_text(im, 1, y, label, color, F3)
        if val is None:
            vtxt = "N/A"
        else:
            vtxt = f"{int(round(val))}%"
        draw_text(im, 31, y, vtxt, WHITE, F3, "right")
        frac = 0.0 if val is None else float(val) / 100.0
        draw_bar(im, 1, y + 6, 30, 3, frac, color)
        y += 10
    return im


# ---- weather icons (drawn in the top area) --------------------------------

def _icon_sun(d: ImageDraw.ImageDraw, cx: int = 16, cy: int = 7, r: int = 3) -> None:
    for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]:
        for k in range(r + 1, r + 4):
            d.point((cx + dx * k, cy + dy * k), fill=YELLOW)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=YELLOW)
    d.ellipse([cx - 1, cy - 1, cx + 1, cy + 1], fill=(255, 238, 150))


def _icon_moon(d: ImageDraw.ImageDraw, cx: int = 16, cy: int = 7) -> None:
    d.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=MOON)
    d.ellipse([cx - 1, cy - 5, cx + 6, cy + 3], fill=BG)
    for x, y in [(6, 3), (25, 3), (8, 10), (23, 10)]:
        d.point((x, y), fill=WHITE)


def _icon_cloud(d: ImageDraw.ImageDraw, oy: int = 0) -> None:
    d.ellipse([6, 6 + oy, 15, 13 + oy], fill=CLOUD)
    d.ellipse([10, 3 + oy, 21, 11 + oy], fill=CLOUD)
    d.ellipse([16, 5 + oy, 25, 13 + oy], fill=CLOUD)
    d.rectangle([8, 9 + oy, 23, 13 + oy], fill=CLOUD)
    d.line([(9, 13 + oy), (23, 13 + oy)], fill=CLOUD_SH)


def _icon_cloud_small(d: ImageDraw.ImageDraw, oy: int = 0) -> None:
    d.ellipse([8, 4 + oy, 15, 10 + oy], fill=CLOUD)
    d.ellipse([12, 2 + oy, 20, 9 + oy], fill=CLOUD)
    d.ellipse([16, 3 + oy, 23, 9 + oy], fill=CLOUD)
    d.rectangle([10, 6 + oy, 22, 9 + oy], fill=CLOUD)
    d.line([(11, 9 + oy), (21, 9 + oy)], fill=CLOUD_SH)


def render_weather(wx: dict[str, Any] | None, night: bool = False) -> Image.Image:
    im = canvas()
    d = ImageDraw.Draw(im)
    cond = (wx or {}).get("cond", "") or ""
    low = cond.lower()
    if any(k in low for k in ("thunder", "storm", "lightning")):
        kind = "storm"
    elif any(k in low for k in ("snow", "sleet", "ice", "blizzard", "freezing")):
        kind = "snow"
    elif any(k in low for k in ("rain", "drizzle", "shower", "precip", "patchy")):
        kind = "rain"
    elif any(k in low for k in ("fog", "mist", "haze")):
        kind = "fog"
    elif "partly" in low:
        kind = "partly"
    elif any(k in low for k in ("cloud", "overcast")):
        kind = "cloud"
    elif any(k in low for k in ("sun", "clear")):
        kind = "moon" if night else "sun"
    elif wx is None:
        kind = "none"
    else:
        kind = "cloud"

    if kind in ("sun", "partly"):
        if kind == "partly":
            _icon_sun(d, 21, 6, 2)
            d.ellipse([3, 3, 10, 9], fill=CLOUD)
            d.ellipse([14, 4, 24, 12], fill=CLOUD)
            d.rectangle([5, 8, 22, 12], fill=CLOUD)
            d.line([(7, 12), (21, 12)], fill=CLOUD_SH)
        else:
            _icon_sun(d)
    elif kind == "moon":
        _icon_moon(d)
    elif kind == "cloud":
        _icon_cloud(d, 1)
    elif kind == "rain":
        _icon_cloud_small(d, 0)
        for x, y in [(10, 10), (16, 10), (22, 10), (13, 12), (19, 12)]:
            d.line([(x, y), (x - 1, y + 2)], fill=CYAN)
    elif kind == "snow":
        _icon_cloud_small(d, 0)
        for cx, cy in [(10, 11), (16, 12), (22, 11)]:
            d.line([(cx - 1, cy), (cx + 1, cy)], fill=WHITE)
            d.line([(cx, cy - 1), (cx, cy + 1)], fill=WHITE)
    elif kind == "fog":
        for i, (x0, x1) in enumerate([(6, 25), (4, 27), (8, 24), (5, 26)]):
            d.line([(x0, 3 + i * 3), (x1, 3 + i * 3)], fill=CLOUD_SH)
            d.point((x1, 4 + i * 3), fill=DIM)
    elif kind == "storm":
        _icon_cloud_small(d, 0)
        d.line([(17, 10), (14, 13)], fill=BOLT, width=2)
        d.line([(14, 13), (17, 13)], fill=BOLT, width=2)
        d.line([(16, 13), (13, 16)], fill=BOLT, width=2)
    else:
        draw_text(im, 16, 6, "NO", DIM, F3, "center")
        draw_text(im, 16, 13, "WX", DIM, F3, "center")

    # temperature
    temp = (wx or {}).get("temp_f")
    if temp is not None:
        ts = f"{int(round(temp))}"
        digits_w = len(ts) * 5 + (len(ts) - 1)
        total = digits_w + 1 + 3
        tx = (W - total) // 2
        draw_text(im, tx, 17, ts, YELLOW, F5)
        draw_text(im, tx + digits_w + 1, 17, "°", YELLOW, F3)
    else:
        draw_text(im, 16, 19, "--", DIM, F3, "center")
    # hi / lo
    hi, lo = (wx or {}).get("hi"), (wx or {}).get("lo")
    if hi is not None and lo is not None:
        hs = f"H{int(round(hi))}"
        ls = f"L{int(round(lo))}"
        w_h = text_width(hs)
        w_l = text_width(ls)
        gap = 3
        start = (W - (w_h + gap + w_l)) // 2
        draw_text(im, start, 26, hs, ORANGE, F3)
        draw_text(im, start + w_h + gap, 26, ls, CYAN, F3)
    return im


def _fmt_uptime(seconds: float) -> str:
    s = int(seconds)
    days, rem = divmod(s, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return f"{days}D{hours:02d}H"
    if hours > 0:
        return f"{hours}H{mins:02d}M"
    return f"{mins}M"


def render_host(stats: dict[str, Any]) -> Image.Image:
    im = canvas()
    draw_text(im, 16, 2, "UPTIME", DIM, F3, "center")
    up = _fmt_uptime(stats.get("uptime") or 0)
    if len(up) > 7:
        up = up[:7]
    draw_text(im, 16, 10, up, GREEN, F3, "center")
    disk = stats.get("disk")
    if disk is not None:
        draw_text(im, 1, 18, "DISK", DIM, F3)
        draw_text(im, 31, 18, f"{int(round(disk))}%", WHITE, F3, "right")
        draw_bar(im, 2, 25, 28, 4, float(disk) / 100.0, PINK)
    return im


# ---------------------------------------------------------------------------
# Dashboard GIF
# ---------------------------------------------------------------------------

def build_dashboard_gif(now: dt.datetime, stats: dict[str, Any],
                        weather: dict[str, Any] | None, page_seconds: float = 8.0) -> bytes:
    """All NOC pages as one looping GIF: clock (animated colon), system, weather, host."""
    frames: list[tuple[Image.Image, int]] = []
    n_clock = max(2, int(round(page_seconds)))
    for i in range(n_clock):
        frames.append((render_clock(now, colon_on=(i % 2 == 0)), 1000))
    rest_ms = int(round(page_seconds * 1000))
    frames.append((render_system(stats), rest_ms))
    night = now.hour < 6 or now.hour >= 19
    frames.append((render_weather(weather, night=night), rest_ms))
    frames.append((render_host(stats), rest_ms))

    gif_frames = [im.quantize(colors=64, method=Image.Quantize.MEDIANCUT) for im, _ in frames]
    durations = [d for _, d in frames]
    buf = io.BytesIO()
    gif_frames[0].save(
        buf, format="GIF", save_all=True, append_images=gif_frames[1:],
        duration=durations, loop=0, optimize=False, disposal=2,
    )
    return buf.getvalue()


def preview_sheet(path: str, now: dt.datetime | None = None) -> None:
    """Render a contact sheet of the pages for visual inspection."""
    now = now or dt.datetime.now()
    stats = {"cpu": 27, "gpu": 64, "ram": 46, "disk": 60, "uptime": 2 * 86400 + 19 * 3600}
    wx = {"temp_f": 56, "hi": 61, "lo": 44, "cond": "Partly cloudy"}
    pages = [
        render_clock(now, True),
        render_clock(now, False),
        render_system(stats),
        render_weather(wx),
        render_host(stats),
    ]
    cell = 32 * 5
    sheet = Image.new("RGB", (cell * len(pages), cell), (10, 10, 14))
    for i, im in enumerate(pages):
        sheet.paste(im.resize((cell, cell), Image.NEAREST), (i * cell, 0))
    sheet.save(path)


if __name__ == "__main__":
    import sys
    preview_sheet(sys.argv[1] if len(sys.argv) > 1 else "pixelnoc_preview.png")

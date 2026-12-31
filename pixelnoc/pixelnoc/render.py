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


def render_weather(wx: dict[str, Any] | None, night: bool = False, phase: int = 0) -> Image.Image:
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
            oy = phase % 2
            d.ellipse([3, 3 + oy, 10, 9 + oy], fill=CLOUD)
            d.ellipse([14, 4 + oy, 24, 12 + oy], fill=CLOUD)
            d.rectangle([5, 8 + oy, 22, 12 + oy], fill=CLOUD)
            d.line([(7, 12 + oy), (21, 12 + oy)], fill=CLOUD_SH)
        else:
            _icon_sun(d)
            if phase % 2:
                for px, py in [(14, 1), (18, 1), (14, 13), (18, 13), (9, 7), (23, 7)]:
                    d.point((px, py), fill=(255, 250, 210))
    elif kind == "moon":
        _icon_moon(d)
        twinkle = [(6, 3), (25, 3), (8, 10), (23, 10), (20, 2), (12, 11)]
        for i, (px, py) in enumerate(twinkle):
            if (i + phase) % 2 == 0:
                d.point((px, py), fill=WHITE)
    elif kind == "cloud":
        _icon_cloud(d, 1 + (phase % 2))
    elif kind == "rain":
        _icon_cloud_small(d, 0)
        drops = [(10, 10), (16, 10), (22, 10), (13, 11), (19, 11), (7, 11), (25, 11)]
        for i, (x, y0) in enumerate(drops):
            yy = 9 + ((phase + i) % 4)
            d.line([(x, yy), (x - 1, min(15, yy + 2))], fill=CYAN)
    elif kind == "snow":
        _icon_cloud_small(d, 0)
        for i, (cx0, cy0) in enumerate([(9, 10), (16, 11), (23, 10), (12, 12), (20, 12)]):
            cx = cx0 + (1 if (phase + i) % 4 == 0 else (-1 if (phase + i) % 4 == 2 else 0))
            cy = 10 + ((phase + i) % 4)
            d.line([(cx - 1, cy), (cx + 1, cy)], fill=WHITE)
            d.line([(cx, cy - 1), (cx, cy + 1)], fill=WHITE)
    elif kind == "fog":
        dx = (phase % 3) - 1
        for i, (x0, x1) in enumerate([(6, 25), (4, 27), (8, 24), (5, 26)]):
            a = max(2, min(29, x0 + (dx if i % 2 == 0 else -dx)))
            b = max(3, min(30, x1 + (dx if i % 2 == 0 else -dx)))
            d.line([(a, 3 + i * 3), (b, 3 + i * 3)], fill=CLOUD_SH)
            d.point((b, 4 + i * 3), fill=DIM)
    elif kind == "storm":
        _icon_cloud_small(d, 0)
        if phase % 2 == 0:
            d.line([(17, 10), (14, 13)], fill=BOLT, width=2)
            d.line([(14, 13), (17, 13)], fill=BOLT, width=2)
            d.line([(16, 13), (13, 16)], fill=BOLT, width=2)
        else:
            for px, py in [(11, 2), (20, 3), (14, 11), (22, 11)]:
                d.point((px, py), fill=WHITE)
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


def render_llm(llm: dict[str, Any] | None) -> Image.Image:
    im = canvas()
    draw_text(im, 16, 1, "LLM", DIM, F3, "center")
    if not llm or not llm.get("ok"):
        draw_text(im, 16, 10, "OFFLINE", RED, F3, "center")
        draw_text(im, 16, 20, "NO LINK", DIM, F3, "center")
        return im
    model = llm.get("model")
    if model:
        import re
        short = re.split(r"[-_/.:]", str(model).strip())[0].upper()[:8] or "MODEL"
        draw_text(im, 16, 11, short, GREEN, F3, "center")
        draw_text(im, 16, 22, "BUSY", CYAN, F3, "center")
    else:
        draw_text(im, 16, 11, "IDLE", SOFT, F3, "center")
        mc = llm.get("models")
        if mc:
            draw_text(im, 16, 22, f"{mc} MODELS"[:8], DIM, F3, "center")
    return im


def render_email(em: dict[str, Any] | None) -> Image.Image:
    im = canvas()
    draw_text(im, 16, 1, "MAIL", DIM, F3, "center")
    if not em or not em.get("configured"):
        draw_text(im, 16, 10, "NOT SET", DIM, F3, "center")
        return im
    if not em.get("ok"):
        draw_text(im, 16, 10, "OFFLINE", RED, F3, "center")
        return im
    unread = int(em.get("unread") or 0)
    txt = str(min(unread, 99))
    if unread > 0:
        w = len(txt) * 6 - 1
        draw_text(im, (W - w) // 2, 7, txt, YELLOW, F5)
    else:
        draw_text(im, 16, 10, "ZERO", GREEN, F3, "center")
    draw_text(im, 16, 19, "UNREAD", SOFT, F3, "center")
    frm = str(em.get("from") or "").strip()[:8]
    if frm:
        draw_text(im, 16, 26, frm, DIM, F3, "center")
    return im


def _wrap_chunks(text: str, width: int = 8, lines: int = 2) -> list[str]:
    text = " ".join(str(text).split()).upper()
    if not text:
        return []
    out: list[str] = []
    cur = ""
    for word in text.split():
        word = word[:width]
        cand = word if not cur else cur + " " + word
        if len(cand) <= width:
            cur = cand
        else:
            if cur:
                out.append(cur)
            cur = word
        if len(out) >= lines:
            return out[:lines]
    if cur and len(out) < lines:
        out.append(cur)
    return out[:lines]


def render_calendar(cal: dict[str, Any] | None) -> Image.Image:
    import time as _time
    im = canvas()
    draw_text(im, 16, 1, "NEXT", DIM, F3, "center")
    if not cal or not cal.get("configured"):
        draw_text(im, 16, 10, "NO CAL", DIM, F3, "center")
        return im
    if not cal.get("ok"):
        draw_text(im, 16, 10, "ERROR", RED, F3, "center")
        return im
    ev = cal.get("event")
    if not ev:
        draw_text(im, 16, 9, "NO", DIM, F3, "center")
        draw_text(im, 16, 16, "EVENTS", DIM, F3, "center")
        return im
    if ev.get("ongoing"):
        draw_text(im, 16, 9, "NOW", GREEN, F3, "center")
    else:
        mins = max(0, int((float(ev.get("start_ts", _time.time())) - _time.time()) // 60))
        if mins < 60:
            delta = f"IN {mins}M"
        elif mins < 24 * 60:
            delta = f"IN {mins // 60}H"
        else:
            delta = f"IN {mins // (24 * 60)}D"
        draw_text(im, 16, 9, delta, YELLOW, F3, "center")
    lines = _wrap_chunks(str(ev.get("summary") or ""), 8, 2)
    y = 18 if len(lines) <= 1 else 16
    for line in lines:
        draw_text(im, 16, y, line, WHITE, F3, "center")
        y += 8
    return im


def render_sensors(sens: dict[str, Any] | None) -> Image.Image:
    im = canvas()
    draw_text(im, 16, 1, "ROOM", DIM, F3, "center")
    if not sens or not sens.get("ok"):
        draw_text(im, 16, 9, "NO CAM", RED, F3, "center")
        draw_text(im, 16, 18, "OFFLINE", DIM, F3, "center")
        return im
    level = str(sens.get("level") or "?")
    lcol = {"dark": PURPLE, "dim": YELLOW, "bright": CYAN}.get(level, DIM)
    draw_text(im, 16, 8, level.upper()[:6], lcol, F3, "center")
    luma = float(sens.get("luma") or 0.0)
    draw_bar(im, 2, 16, 28, 3, min(1.0, luma / 120.0), lcol)
    presence = str(sens.get("presence") or "quiet")
    if presence == "motion":
        draw_text(im, 16, 23, "MOTION", GREEN, F3, "center")
    elif presence == "recent":
        draw_text(im, 16, 23, "SEEN", SOFT, F3, "center")
    else:
        draw_text(im, 16, 23, "QUIET", DIM, F3, "center")
    return im


def _fmt_tokens_compact(count: Any) -> str:
    try:
        n = int(count or 0)
    except (TypeError, ValueError):
        n = 0
    if n >= 1_000_000:
        if n >= 10_000_000:
            return f"{round(n / 1_000_000)}M"
        return f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        if n >= 100_000:
            return f"{round(n / 1000)}K"
        return f"{n / 1000:.1f}K"
    return str(n)


def _fmt_money_compact(value: Any) -> str:
    try:
        v = float(value or 0.0)
    except (TypeError, ValueError):
        v = 0.0
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if v >= 100_000:
        return f"{round(v / 1000)}K"
    if v >= 1000:
        return f"{v / 1000:.1f}K"
    if v >= 100:
        return f"{round(v):d}"
    if v >= 10:
        return f"{v:.1f}"
    return f"{v:.2f}"


USAGE_COLORS: dict[str, tuple[int, int, int]] = {
    "opencode": (236, 72, 153),
    "claude": (245, 158, 11),
    "antigravity": (56, 189, 248),
    "openai": (16, 163, 127),
    "deepseek": (129, 140, 248),
}

USAGE_ORDER = ("opencode", "claude", "antigravity", "openai", "deepseek")
USAGE_CODES: dict[str, str] = {
    "opencode": "OC",
    "claude": "CL",
    "antigravity": "GM",
    "openai": "OA",
    "deepseek": "DS",
}


def render_subs_overview(ai_usage: dict[str, Any]) -> Image.Image:
    """All 5 subscriptions/plans on one 32x32 glanceable screen."""
    im = canvas()
    providers = ai_usage.get("providers") if isinstance(ai_usage.get("providers"), dict) else {}
    y = 1
    for pid in USAGE_ORDER:
        p = providers.get(pid) if isinstance(providers.get(pid), dict) else {}
        color = USAGE_COLORS.get(pid, CYAN)
        code = str(p.get("code") or USAGE_CODES.get(pid, pid[:2].upper()))[:2]
        draw_text(im, 1, y, code, color, F3)

        bal = p.get("balance") if isinstance(p.get("balance"), dict) else None
        if pid == "deepseek" and bal and bal.get("total") is not None:
            bval = float(bal["total"])
            frac = max(0.0, min(1.0, bval / 30.0))
            bcol = GREEN if bval >= 5.0 else (YELLOW if bval >= 1.0 else RED)
            draw_bar(im, 9, y + 1, 10, 3, frac, bcol)
            vtxt = f"{int(round(bval))}"
            draw_text(im, 31, y, vtxt, bcol, F3, "right")
        else:
            try:
                ratio = float(p.get("used_ratio")) if p.get("used_ratio") is not None else 0.0
            except (TypeError, ValueError):
                ratio = 0.0
            ratio = max(0.0, min(1.0, ratio))
            limited = bool(p.get("limited"))
            bcol = RED if (limited or ratio >= 0.9) else (YELLOW if ratio >= 0.75 else color)
            draw_bar(im, 9, y + 1, 10, 3, ratio, bcol)
            pct = int(round(ratio * 100))
            vtxt = "LIM" if limited else ("99+" if pct >= 100 else f"{pct}%")
            vcol = RED if (limited or pct >= 90) else WHITE
            draw_text(im, 31, y, vtxt, vcol, F3, "right")
        y += 6
    return im


def render_ai_usage(provider: dict[str, Any]) -> Image.Image:
    """One AI plan page: live 5h/7d/30d quotas when available, else 5h/7d tokens + bar."""
    im = canvas()
    pid = str(provider.get("id") or "")
    color = USAGE_COLORS.get(pid, CYAN)
    short = str(provider.get("short") or pid.upper() or "AI")[:8]
    draw_text(im, 16, 1, short, color, F3, "center")
    w5 = provider.get("window_5h") if isinstance(provider.get("window_5h"), dict) else {}
    wk = provider.get("window_7d") if isinstance(provider.get("window_7d"), dict) else {}
    try:
        ratio = float(provider.get("used_ratio"))
    except (TypeError, ValueError):
        ratio = 0.0
    ratio = max(0.0, min(1.0, ratio))
    limited = bool(provider.get("limited"))
    bar_color = RED if (limited or ratio >= 0.9) else color

    o5 = provider.get("official_5h_used_pct")
    o7 = provider.get("official_7d_used_pct")
    o30 = provider.get("official_30d_used_pct")
    fresh = bool(provider.get("official_fresh"))

    if fresh and isinstance(o5, (int, float)):
        draw_text(im, 1, 8, "5H", DIM, F3)
        draw_text(im, 31, 8, f"{int(round(o5))}%", RED if limited else WHITE, F3, "right")
        draw_bar(im, 1, 15, 30, 4, ratio, bar_color)
        draw_text(im, 1, 21, "7D", DIM, F3)
        r7 = f"{int(round(o7))}%" if isinstance(o7, (int, float)) else _fmt_tokens_compact(wk.get("tokens"))
        draw_text(im, 31, 21, r7, SOFT, F3, "right")
        if isinstance(o30, (int, float)):
            label = f"30D {int(round(o30))}%"
        elif w5.get("tokens"):
            label = "5H " + _fmt_tokens_compact(w5.get("tokens"))
        else:
            label = str(provider.get("plan_type") or "LIVE").upper()[:8]
        draw_text(im, 16, 27, label[:10], SOFT, F3, "center")
        return im

    draw_text(im, 1, 8, "5H", DIM, F3)
    draw_text(im, 31, 8, _fmt_tokens_compact(w5.get("tokens")), WHITE, F3, "right")
    draw_bar(im, 1, 15, 30, 4, ratio, bar_color)
    draw_text(im, 1, 21, "7D", DIM, F3)
    draw_text(im, 31, 21, _fmt_tokens_compact(wk.get("tokens")), SOFT, F3, "right")
    bal = provider.get("balance") if isinstance(provider.get("balance"), dict) else None
    if bal and bal.get("total") is not None:
        label = "BAL " + _fmt_money_compact(bal.get("total"))
        lcolor = GREEN if float(bal.get("total") or 0) >= 5 else YELLOW
    else:
        label = "VAL " + _fmt_money_compact(wk.get("cost_usd"))
        lcolor = SOFT
    if text_width(label) > 32:
        label = label[:10]
    draw_text(im, 16, 27, label, lcolor, F3, "center")
    return im


# ---------------------------------------------------------------------------
# Dashboard GIF
# ---------------------------------------------------------------------------

def build_dashboard_gif(now: dt.datetime, stats: dict[str, Any],
                        weather: dict[str, Any] | None, page_seconds: float = 8.0,
                        llm: dict[str, Any] | None = None,
                        email: dict[str, Any] | None = None,
                        calendar: dict[str, Any] | None = None,
                        sensors: dict[str, Any] | None = None,
                        ai_usage: dict[str, Any] | None = None) -> bytes:
    """All NOC pages as one looping GIF: clock, system, weather, host, LLM, mail, calendar, room, AI usage."""
    frames: list[tuple[Image.Image, int]] = []
    n_clock = max(2, int(round(page_seconds)))
    for i in range(n_clock):
        frames.append((render_clock(now, colon_on=(i % 2 == 0)), 1000))
    rest_ms = int(round(page_seconds * 1000))
    frames.append((render_system(stats), rest_ms))
    night = now.hour < 6 or now.hour >= 19
    n_weather = 4
    w_dur = max(150, rest_ms // n_weather)
    for i in range(n_weather):
        frames.append((render_weather(weather, night=night, phase=i), w_dur))
    frames.append((render_host(stats), rest_ms))
    frames.append((render_llm(llm), rest_ms))
    frames.append((render_email(email), rest_ms))
    frames.append((render_calendar(calendar), rest_ms))
    frames.append((render_sensors(sensors), rest_ms))
    if isinstance(ai_usage, dict) and ai_usage.get("ok"):
        providers = ai_usage.get("providers") if isinstance(ai_usage.get("providers"), dict) else {}
        frames.append((render_subs_overview(ai_usage), rest_ms))
        for pid in USAGE_ORDER:
            p = providers.get(pid)
            if isinstance(p, dict):
                frames.append((render_ai_usage(p), rest_ms))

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
    llm = {"ok": True, "model": "qwen4-moe", "models": 14}
    em = {"ok": True, "configured": True, "unread": 3, "from": "GitHub", "subject": "PR review"}
    cal = {"ok": True, "configured": True,
           "event": {"summary": "Standup meeting", "start_ts": now.timestamp() + 1500, "ongoing": False}}
    sens = {"ok": True, "luma": 48.0, "level": "dim", "presence": "motion"}
    usage = {
        "claude": {"id": "claude", "short": "CLAUDE", "used_ratio": 0.35,
                   "window_5h": {"tokens": 4200}, "window_7d": {"tokens": 978975, "cost_usd": 0.64}},
        "antigravity": {"id": "antigravity", "short": "ANTIG", "used_ratio": 0.72,
                        "window_5h": {"tokens": 120000}, "window_7d": {"tokens": 2100000, "cost_usd": 5.10}},
        "openai": {"id": "openai", "short": "OPENAI", "used_ratio": 0.37,
                   "window_5h": {"tokens": 230000}, "window_7d": {"tokens": 1800000, "cost_usd": 4.20}},
        "deepseek": {"id": "deepseek", "short": "DEEPSEEK", "used_ratio": 0.12,
                     "window_5h": {"tokens": 8000}, "window_7d": {"tokens": 45000, "cost_usd": 0.21},
                     "balance": {"total": 24.71}},
    }
    pages = [
        render_clock(now, True),
        render_clock(now, False),
        render_system(stats),
        render_weather(wx),
        render_host(stats),
        render_llm(llm),
        render_email(em),
        render_calendar(cal),
        render_sensors(sens),
        render_ai_usage(usage["claude"]),
        render_ai_usage(usage["antigravity"]),
        render_ai_usage(usage["openai"]),
        render_ai_usage(usage["deepseek"]),
    ]
    cell = 32 * 5
    sheet = Image.new("RGB", (cell * len(pages), cell), (10, 10, 14))
    for i, im in enumerate(pages):
        sheet.paste(im.resize((cell, cell), Image.NEAREST), (i * cell, 0))
    sheet.save(path)


if __name__ == "__main__":
    import sys
    preview_sheet(sys.argv[1] if len(sys.argv) > 1 else "pixelnoc_preview.png")

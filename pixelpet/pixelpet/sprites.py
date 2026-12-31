"""Pixel Pet (Mochi the cat) sprite frames -> 32x32 RGB + animated GIF bytes."""

from __future__ import annotations

import io
from PIL import Image, ImageDraw

W = H = 16
SCALE = 2  # final display is 32x32
BG = (4, 4, 12)
O = (255, 159, 67)      # orange fur
D = (201, 106, 28)      # darker orange
Wc = (255, 246, 230)    # cream belly
K = (24, 20, 40)        # dark (eyes / outline)
P = (255, 107, 157)     # pink
Wt = (255, 255, 255)
CY = (0, 220, 255)
RD = (255, 60, 90)
GR = (90, 200, 120)
BL = (80, 140, 255)
YOFF = 1  # one pixel of headroom for bounce animations


def _base_cat(eyes="open", mouth="dot", dy=0, tail=0):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)

    def R(x0, y0, x1, y1, c):
        d.rectangle([x0, y0 + dy + YOFF, x1, y1 + dy + YOFF], fill=c)

    # tail (behind body)
    R(12, 11 - tail, 14, 13, O)
    R(13, 12 - tail, 14, 13, Wc)

    # body
    d.rounded_rectangle([3, 8 + dy + YOFF, 12, 14 + dy + YOFF], radius=2, fill=O)
    # belly
    R(5, 10, 10, 13, Wc)
    # feet
    R(3, 13, 5, 14, O)
    R(10, 13, 12, 14, O)

    # ears
    d.polygon([(2, 5 + dy + YOFF), (4, 0 + dy + YOFF), (6, 4 + dy + YOFF)], fill=O)
    d.polygon([(13, 5 + dy + YOFF), (11, 0 + dy + YOFF), (9, 4 + dy + YOFF)], fill=O)
    d.polygon([(3, 3 + dy + YOFF), (4, 1 + dy + YOFF), (5, 3 + dy + YOFF)], fill=P)
    d.polygon([(12, 3 + dy + YOFF), (11, 1 + dy + YOFF), (10, 3 + dy + YOFF)], fill=P)
    # head
    d.rounded_rectangle([2, 3 + dy + YOFF, 13, 9 + dy + YOFF], radius=2, fill=O)
    # forehead stripes
    R(6, 3, 6, 4, D)
    R(9, 3, 9, 4, D)
    # cheeks
    R(3, 7, 4, 7, P)
    R(11, 7, 12, 7, P)
    # eyes
    if eyes == "open":
        R(4, 5, 5, 6, K)
        R(4, 5, 4, 5, Wt)
        R(10, 5, 11, 6, K)
        R(10, 5, 10, 5, Wt)
    elif eyes == "blink":
        R(4, 6, 5, 6, K)
        R(10, 6, 11, 6, K)
    elif eyes == "happy":
        R(4, 6, 5, 6, K)
        R(10, 6, 11, 6, K)
        R(4, 5, 4, 5, K)
        R(11, 5, 11, 5, K)
    elif eyes == "sleep":
        R(4, 6, 5, 6, K)
        R(10, 6, 11, 6, K)
    elif eyes == "focus":
        R(4, 5, 5, 6, K)
        R(10, 5, 11, 6, K)
        R(4, 5, 4, 5, Wt)
        R(10, 5, 10, 5, Wt)
    # nose + mouth
    R(7, 7, 8, 7, K)
    if mouth == "dot":
        R(7, 8, 8, 8, D)
    elif mouth == "open":
        R(7, 8, 8, 9, RD)
        R(7, 8, 8, 8, K)
    elif mouth == "smile":
        d.point([(x, 7 + dy + YOFF) for x in (6, 9)], fill=K)
        d.point([(x, 8 + dy + YOFF) for x in (6, 7, 8, 9)], fill=K)
    return im


def _pixel_z(im, x, y, size=3, color=CY):
    d = ImageDraw.Draw(im)
    if size == 3:
        d.line([(x, y), (x + 2, y)], fill=color)
        d.point([(x + 1, y + 1)], fill=color)
        d.line([(x, y + 2), (x + 2, y + 2)], fill=color)
    elif size == 4:
        d.line([(x, y), (x + 3, y)], fill=color)
        d.point([(x + 2, y + 1), (x + 1, y + 2)], fill=color)
        d.line([(x, y + 3), (x + 3, y + 3)], fill=color)


def _heart(im, x, y, color=RD):
    d = ImageDraw.Draw(im)
    d.point([(x + 1, y), (x, y + 1), (x + 1, y + 1), (x + 2, y + 1), (x + 1, y + 2)], fill=color)


def _scale(im: Image.Image) -> Image.Image:
    return im.resize((W * SCALE, H * SCALE), Image.NEAREST)


def frames_idle():
    return [
        _base_cat("open", "dot", dy=0, tail=0),
        _base_cat("open", "dot", dy=1, tail=1),
        _base_cat("blink", "dot", dy=0, tail=0),
        _base_cat("open", "smile", dy=0, tail=1),
    ]


def frames_sleep():
    out = []
    for i in range(4):
        im = _base_cat("sleep", "dot", dy=1, tail=0)
        if i >= 1:
            _pixel_z(im, 12, 3 - (i - 1), 3, BL)
        if i >= 2:
            _pixel_z(im, 9, 0, 4, CY)
        out.append(im)
    return out


def frames_happy():
    out = []
    for i, dy in enumerate([0, -1, 0, -1]):
        im = _base_cat("happy", "smile", dy=dy, tail=1)
        if i % 2 == 0:
            _heart(im, 14, 3, RD)
            _heart(im, 0, 4, P)
        else:
            _heart(im, 14, 1, P)
            _heart(im, 0, 1, RD)
        out.append(im)
    return out


def frames_eat():
    out = []
    for i in range(4):
        im = _base_cat("happy" if i % 2 else "open", "open" if i % 2 == 0 else "dot", dy=0, tail=1)
        d = ImageDraw.Draw(im)
        d.rectangle([5, 14, 10, 15], fill=(40, 160, 220))
        d.rectangle([4, 14, 11, 14], fill=CY)
        for kx, ky in [(6, 13), (8, 13), (7, 14)]:
            if (kx + ky + i) % 2 == 0:
                d.point((kx, ky), fill=(190, 120, 60))
        out.append(im)
    return out


def frames_work():
    out = []
    for i in range(4):
        im = _base_cat("focus", "dot", dy=0, tail=1)
        d = ImageDraw.Draw(im)
        d.rectangle([4, 12, 11, 15], fill=(30, 34, 48))
        d.rectangle([5, 12, 10, 13], fill=(20, 80, 140))
        cols = [CY, GR, Wt]
        for j in range(3):
            if (i + j) % 2 == 0:
                d.point((6 + j, 12), fill=cols[j])
        d.line([(5, 15), (10, 15)], fill=(90, 96, 115))
        out.append(im)
    return out


STATE_FRAMES = {
    "idle": frames_idle,
    "sleep": frames_sleep,
    "happy": frames_happy,
    "eat": frames_eat,
    "work": frames_work,
}

STATE_DURATION_MS = {"idle": 550, "sleep": 700, "happy": 180, "eat": 300, "work": 220}

_gif_cache: dict[str, bytes] = {}


def render_gif(state: str) -> bytes:
    """Build an animated 32x32 looping GIF for a pet state."""
    if state in _gif_cache:
        return _gif_cache[state]
    frames = [_scale(f) for f in STATE_FRAMES[state]()]
    gif_frames = [f.quantize(colors=64, method=Image.Quantize.MEDIANCUT) for f in frames]
    buf = io.BytesIO()
    gif_frames[0].save(
        buf, format="GIF", save_all=True, append_images=gif_frames[1:],
        duration=STATE_DURATION_MS[state], loop=0, optimize=False, disposal=2,
    )
    data = buf.getvalue()
    _gif_cache[state] = data
    return data


def preview_sheet(path: str) -> None:
    cell = 32 * 3
    sheet = Image.new("RGB", (cell * 4, cell * len(STATE_FRAMES)), (10, 10, 14))
    for r, (name, fn) in enumerate(STATE_FRAMES.items()):
        for c, im in enumerate(fn()):
            big = im.resize((im.width * SCALE, im.height * SCALE), Image.NEAREST)
            big = big.resize((cell, cell), Image.NEAREST)
            sheet.paste(big, (c * cell, r * cell))
    sheet.save(path)

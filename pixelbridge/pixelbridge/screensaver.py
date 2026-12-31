"""Generative 32x32 screensaver / pixel-art modes for pixelbridge."""

from __future__ import annotations

import colorsys
import io
import math
import random
from typing import Any

from PIL import Image, ImageDraw

from idotmatrix.modules.gif import GifModule

W = H = 32


def _hsv(h: float, s: float = 1.0, v: float = 1.0) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return int(r * 255), int(g * 255), int(b * 255)


def _mix(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def _add(px: Any, x: int, y: int, color: tuple[int, int, int], amount: float = 1.0) -> None:
    if not (0 <= x < W and 0 <= y < H):
        return
    amount = max(0.0, min(1.0, amount))
    r, g, b = px[x, y]
    px[x, y] = (
        min(255, int(r + color[0] * amount)),
        min(255, int(g + color[1] * amount)),
        min(255, int(b + color[2] * amount)),
    )


class BaseMode:
    name = "base"
    label = "Base"
    description = ""

    def __init__(self, seed: int | None = None):
        self.rng = random.Random(seed)
        self.t = 0.0

    def step(self, dt: float) -> Image.Image:
        dt = max(0.0, min(0.25, float(dt)))
        self.t += dt
        return self.render(dt)

    def render(self, dt: float) -> Image.Image:
        raise NotImplementedError


class Starfield(BaseMode):
    name = "starfield"
    label = "Starfield Warp"
    description = "3D stars flying toward you with warp trails."

    def __init__(self, seed: int | None = None):
        super().__init__(seed)
        self.stars: list[list[float]] = []
        for _ in range(95):
            angle = self.rng.uniform(0.0, math.tau)
            radius = math.sqrt(self.rng.random()) * 0.95
            self.stars.append([math.cos(angle) * radius, math.sin(angle) * radius, self.rng.uniform(0.08, 1.0)])

    def render(self, dt: float) -> Image.Image:
        im = Image.new("RGB", (W, H), (2, 3, 10))
        d = ImageDraw.Draw(im)
        scale = 10.0
        for s in self.stars:
            prev_z = s[2]
            s[2] -= dt * (0.55 + (1.0 - s[2]) * 0.85)
            if s[2] <= 0.045:
                angle = self.rng.uniform(0.0, math.tau)
                radius = math.sqrt(self.rng.random()) * 0.95
                s[0], s[1], s[2] = math.cos(angle) * radius, math.sin(angle) * radius, 1.0
                continue
            z = s[2]
            px = int(round(16 + s[0] / z * scale))
            py = int(round(16 + s[1] / z * scale))
            ppx = int(round(16 + s[0] / max(prev_z, 0.045) * scale))
            ppy = int(round(16 + s[1] / max(prev_z, 0.045) * scale))
            if not (0 <= px < W and 0 <= py < H):
                continue
            bright = max(0.15, min(1.0, 1.25 - z))
            col = _mix((70, 100, 255), (255, 255, 255), bright)
            d.point((px, py), fill=col)
            if 0 <= ppx < W and 0 <= ppy < H and (ppx, ppy) != (px, py):
                d.line([(ppx, ppy), (px, py)], fill=_mix((20, 30, 90), col, 0.55))
        return im


class MatrixRain(BaseMode):
    name = "matrix"
    label = "Matrix Rain"
    description = "Green digital rain with bright heads and fading trails."

    def __init__(self, seed: int | None = None):
        super().__init__(seed)
        self.cols: list[dict[str, float]] = []
        for i in range(16):
            self.cols.append(self._new_col(y=self.rng.uniform(-12, 32)))

    def _new_col(self, y: float | None = None) -> dict[str, float]:
        return {
            "y": self.rng.uniform(-12, 10) if y is None else y,
            "speed": self.rng.uniform(4.0, 11.0),
            "length": self.rng.uniform(4.0, 12.0),
            "gap": self.rng.uniform(2.0, 12.0),
        }

    def render(self, dt: float) -> Image.Image:
        im = Image.new("RGB", (W, H), (0, 3, 0))
        d = ImageDraw.Draw(im)
        for i, c in enumerate(self.cols):
            c["y"] += c["speed"] * dt
            if c["y"] > 32.0 + c["length"] + c["gap"]:
                self.cols[i] = self._new_col()
                c = self.cols[i]
            head = int(c["y"])
            length = int(c["length"])
            x = i * 2
            for k in range(length):
                y = head - k
                if not (0 <= y < H):
                    continue
                if k == 0:
                    col = (205, 255, 225)
                else:
                    frac = 1.0 - k / max(1, length)
                    col = (0, int(35 + 205 * frac * frac), int(25 + 105 * frac * frac))
                d.point((x, y), fill=col)
                d.point((x + 1, y), fill=col if k > 0 else (150, 255, 190))
        return im


_FIRE_PALETTE: list[tuple[int, int, int]] = []
_FIRE_STOPS = [
    (0.0, (0, 0, 0)),
    (0.18, (50, 0, 0)),
    (0.36, (135, 12, 0)),
    (0.56, (235, 65, 0)),
    (0.76, (255, 165, 25)),
    (0.90, (255, 230, 90)),
    (1.0, (255, 255, 220)),
]
for _i in range(128):
    _t = _i / 127.0
    for _j in range(len(_FIRE_STOPS) - 1):
        _a, _ca = _FIRE_STOPS[_j]
        _b, _cb = _FIRE_STOPS[_j + 1]
        if _a <= _t <= _b:
            _FIRE_PALETTE.append(_mix(_ca, _cb, (_t - _a) / max(1e-9, _b - _a)))
            break


class Fire(BaseMode):
    name = "fire"
    label = "Pixel Fire"
    description = "Classic demoscene fire simulation."

    def __init__(self, seed: int | None = None):
        super().__init__(seed)
        self.heat = [[0.0] * W for _ in range(H)]
        for y in range(H):
            for x in range(W):
                if y > 24:
                    self.heat[y][x] = max(0.0, 1.0 - (H - y) / 9.0) * self.rng.random()

    def render(self, dt: float) -> Image.Image:
        heat = self.heat
        for y in range(H - 1):
            row = heat[y]
            below = heat[y + 1]
            below2 = heat[y + 2] if y + 2 < H else below
            for x in range(W):
                val = (below[(x - 1) % W] + below[x] * 2.0 + below[(x + 1) % W] + below2[x]) / 5.0
                row[x] = max(0.0, val - 0.035)
        bottom = heat[H - 1]
        for x in range(W):
            bottom[x] = min(1.0, 0.62 + self.rng.random() * 0.45)
        im = Image.new("RGB", (W, H))
        im.putdata([_FIRE_PALETTE[int(max(0.0, min(1.0, v)) * 127)] for row in heat for v in row])
        return im


class Plasma(BaseMode):
    name = "plasma"
    label = "Neon Plasma"
    description = "Flowing sine-wave plasma in vivid colors."

    def render(self, dt: float) -> Image.Image:
        im = Image.new("RGB", (W, H))
        px = im.load()
        t = self.t
        for y in range(H):
            fy = y + 0.5
            for x in range(W):
                fx = x + 0.5
                v = (
                    math.sin(fx / 4.2 + t * 1.1)
                    + math.sin(fy / 3.4 - t * 1.4)
                    + math.sin((fx + fy) / 5.0 + t * 0.8)
                    + math.sin(math.hypot(fx - 15.5, fy - 15.5) / 3.0 - t * 0.9)
                )
                hue = 0.52 + v * 0.11 + t * 0.025
                val = 0.58 + 0.42 * abs(math.sin(v * 0.9 + t * 0.7))
                px[x, y] = _hsv(hue, 0.86, val)
        return im


class Aurora(BaseMode):
    name = "aurora"
    label = "Aurora Borealis"
    description = "Shimmering northern-lights curtains over a starry sky."

    def __init__(self, seed: int | None = None):
        super().__init__(seed)
        self.stars = [
            (self.rng.randrange(W), self.rng.randrange(1, 17), self.rng.uniform(0, math.tau))
            for _ in range(28)
        ]

    def render(self, dt: float) -> Image.Image:
        im = Image.new("RGB", (W, H), (3, 5, 17))
        px = im.load()
        for sx, sy, phase in self.stars:
            if math.sin(self.t * 1.8 + phase) > 0.15:
                px[sx, sy] = (145, 165, 205)
        bands = [
            (0.38, (0, 255, 150)),
            (0.48, (0, 225, 255)),
            (0.74, (155, 85, 255)),
        ]
        for x in range(W):
            for bi, (hue, col) in enumerate(bands):
                y0 = 8.0 + 4.2 * math.sin(x * 0.21 + self.t * 0.8 + bi * 1.6) + 2.2 * math.sin(x * 0.11 - self.t * 0.55 + bi)
                height = 9.0 + 3.5 * math.sin(x * 0.17 + self.t * 0.6 + bi * 2.2)
                top = int(round(y0))
                for dy in range(max(1, int(height))):
                    y = top + dy
                    if not (0 <= y < H):
                        continue
                    amount = (1.0 - dy / max(1.0, height)) ** 1.6 * (0.62 + 0.20 * math.sin(x * 0.4 + self.t * 1.5 + bi))
                    c = _mix(col, (col[0] // 3, col[1] // 3, col[2] // 3), 0.35 * math.sin(x * 0.18 + self.t + bi) ** 2)
                    _add(px, x, y, c, amount)
        return im


class BouncingLogo(BaseMode):
    name = "dvd"
    label = "Bouncing Pixel"
    description = "Bouncing logo that changes color on every wall hit."

    def __init__(self, seed: int | None = None):
        super().__init__(seed)
        self.bw, self.bh = 15, 9
        self.x = self.rng.uniform(1, W - self.bw - 1)
        self.y = self.rng.uniform(1, H - self.bh - 1)
        self.vx = self.rng.choice([-1, 1]) * self.rng.uniform(13.0, 20.0)
        self.vy = self.rng.choice([-1, 1]) * self.rng.uniform(10.0, 17.0)
        self.hue = self.rng.random()
        self.flash = 0.0
        self.flash_pos: tuple[int, int] | None = None

    def render(self, dt: float) -> Image.Image:
        self.x += self.vx * dt
        self.y += self.vy * dt
        hit = False
        if self.x <= 0:
            self.x = 0.0
            self.vx = abs(self.vx)
            hit = True
            self.flash_pos = (0, int(self.y) + 4)
        elif self.x + self.bw >= W:
            self.x = float(W - self.bw)
            self.vx = -abs(self.vx)
            hit = True
            self.flash_pos = (W - 1, int(self.y) + 4)
        if self.y <= 0:
            self.y = 0.0
            self.vy = abs(self.vy)
            hit = True
            self.flash_pos = (int(self.x) + 7, 0)
        elif self.y + self.bh >= H:
            self.y = float(H - self.bh)
            self.vy = -abs(self.vy)
            hit = True
            self.flash_pos = (int(self.x) + 7, H - 1)
        if hit:
            self.hue = (self.hue + 0.17) % 1.0
            self.flash = 1.0
        self.flash = max(0.0, self.flash - dt * 4.5)
        im = Image.new("RGB", (W, H), (3, 4, 12))
        d = ImageDraw.Draw(im)
        # faint perspective floor lines
        for x in range(0, W, 4):
            d.line([(x, 26), (16, 22)], fill=(10, 14, 30))
        x0, y0 = int(round(self.x)), int(round(self.y))
        border = _hsv(self.hue, 0.75, 0.6 + 0.25 * self.flash)
        fill = (9, 11, 26)
        d.rectangle([x0, y0, x0 + self.bw - 1, y0 + self.bh - 1], fill=fill, outline=border)
        d.rectangle([x0 + 2, y0 + 2, x0 + self.bw - 3, y0 + self.bh - 3], outline=_hsv(self.hue + 0.08, 0.6, 0.35))
        col = _hsv(self.hue, 0.75, 0.96)
        from .preview import F3
        tx, ty = x0 + 2, y0 + 2
        for ch in "PIX":
            glyph = F3.get(ch, F3["?"])
            for gy, row in enumerate(glyph):
                for gx, cell in enumerate(row):
                    if cell == "#":
                        d.point((tx + gx, ty + gy), fill=col)
            tx += len(glyph[0]) + 1
        if self.flash > 0 and self.flash_pos:
            fx, fy = self.flash_pos
            for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                xx, yy = fx + dx, fy + dy
                if 0 <= xx < W and 0 <= yy < H:
                    im.putpixel((xx, yy), _hsv(self.hue, 0.25, 0.7 + 0.3 * self.flash))
        return im


class Fireworks(BaseMode):
    name = "fireworks"
    label = "Pixel Fireworks"
    description = "Colorful rockets launching and bursting into fireworks."

    def __init__(self, seed: int | None = None):
        super().__init__(seed)
        self.buf = [[[0.0, 0.0, 0.0] for _ in range(W)] for _ in range(H)]
        self.rockets: list[dict[str, Any]] = []
        self.particles: list[dict[str, Any]] = []
        self.next_launch = 0.0

    def _explode(self, rocket: dict[str, Any]) -> None:
        hue = self.rng.random()
        count = self.rng.randint(38, 62)
        for i in range(count):
            angle = self.rng.uniform(0.0, math.tau)
            speed = self.rng.uniform(5.0, 19.0) * (0.55 + 0.45 * self.rng.random())
            h = hue + self.rng.uniform(-0.10, 0.10)
            self.particles.append({
                "x": rocket["x"], "y": rocket["y"],
                "vx": math.cos(angle) * speed, "vy": math.sin(angle) * speed,
                "life": self.rng.uniform(0.9, 1.7), "max_life": 1.7,
                "color": _hsv(h, 0.75, 1.0),
            })

    def render(self, dt: float) -> Image.Image:
        for row in self.buf:
            for c in row:
                c[0] *= 0.80
                c[1] *= 0.80
                c[2] *= 0.80
        self.next_launch -= dt
        if self.next_launch <= 0 or not self.rockets:
            self.next_launch = self.rng.uniform(0.65, 1.25)
            self.rockets.append({
                "x": self.rng.uniform(5, W - 5),
                "y": float(H - 1),
                "vy": -self.rng.uniform(26.0, 38.0),
                "target": self.rng.uniform(7.0, 18.0),
                "color": _hsv(self.rng.uniform(0.05, 0.18), 0.45, 1.0),
            })
        alive_rockets: list[dict[str, Any]] = []
        for r in self.rockets:
            r["y"] += r["vy"] * dt
            if r["y"] <= r["target"]:
                self._explode(r)
                continue
            rx, ry = int(round(r["x"])), int(round(r["y"]))
            if 0 <= rx < W and 0 <= ry < H:
                c = self.buf[ry][rx]
                c[0] = min(255.0, c[0] + r["color"][0])
                c[1] = min(255.0, c[1] + r["color"][1])
                c[2] = min(255.0, c[2] + r["color"][2])
            alive_rockets.append(r)
        self.rockets = alive_rockets
        alive_parts: list[dict[str, Any]] = []
        for p in self.particles:
            p["life"] -= dt
            if p["life"] <= 0:
                continue
            p["vy"] += 18.0 * dt
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            px, py = int(round(p["x"])), int(round(p["y"]))
            if 0 <= px < W and 0 <= py < H:
                fade = min(1.0, p["life"] / 0.55)
                col = p["color"]
                c = self.buf[py][px]
                c[0] = min(255.0, c[0] + col[0] * fade)
                c[1] = min(255.0, c[1] + col[1] * fade)
                c[2] = min(255.0, c[2] + col[2] * fade)
            alive_parts.append(p)
        self.particles = alive_parts
        im = Image.new("RGB", (W, H))
        im.putdata([
            (min(255, int(r)), min(255, int(g)), min(255, int(b)))
            for row in self.buf for r, g, b in row
        ])
        return im


class Ripples(BaseMode):
    name = "ripples"
    label = "Neon Ripples"
    description = "Concentric neon ripples spreading from random raindrops."

    def __init__(self, seed: int | None = None):
        super().__init__(seed)
        self.drops: list[dict[str, float]] = []
        self.next_drop = 0.0
        self.palette = [_hsv(0.52 + 0.28 * i / 63.0, 0.82, 0.35 + 0.65 * i / 63.0) for i in range(64)]

    def render(self, dt: float) -> Image.Image:
        self.next_drop -= dt
        if self.next_drop <= 0.0:
            self.next_drop = self.rng.uniform(0.35, 0.8)
            self.drops.append({
                "x": self.rng.uniform(3, W - 4),
                "y": self.rng.uniform(3, H - 4),
                "age": 0.0,
            })
        for drop in self.drops:
            drop["age"] += dt
        self.drops = [d for d in self.drops if d["age"] < 4.2][-6:]
        im = Image.new("RGB", (W, H), (2, 3, 10))
        px = im.load()
        for y in range(H):
            for x in range(W):
                s = 0.0
                for drop in self.drops:
                    dx = x - drop["x"]
                    dy = y - drop["y"]
                    dist = math.hypot(dx, dy)
                    reach = max(0.0, 1.0 - dist / 19.0)
                    if reach <= 0.0:
                        continue
                    s += math.sin(dist * 1.35 - drop["age"] * 9.5) * math.exp(-drop["age"] * 0.75) * reach
                if s > 0.05:
                    idx = max(0, min(63, int(s * 55)))
                    px[x, y] = self.palette[idx]
        return im


MODE_CLASSES: dict[str, type[BaseMode]] = {
    cls.name: cls
    for cls in (Starfield, MatrixRain, Fire, Plasma, Aurora, BouncingLogo, Fireworks, Ripples)
}


def mode_names() -> list[str]:
    return list(MODE_CLASSES)


def modes_info() -> list[dict[str, str]]:
    return [
        {"name": name, "label": cls.label, "description": cls.description}
        for name, cls in MODE_CLASSES.items()
    ]


def make_mode(name: str, seed: int | None = None) -> BaseMode:
    key = str(name or "").strip().lower()
    if key == "random":
        key = random.choice(mode_names())
    cls = MODE_CLASSES.get(key)
    if cls is None:
        raise ValueError("unknown screensaver mode: " + str(name) + " (choose from " + ", ".join(["random", *mode_names()]) + ")")
    return cls(seed=seed)


def random_mode_name(rng: random.Random | None = None) -> str:
    r = rng or random
    return r.choice(mode_names())


def build_gif_data(mode_name: str, fps: float = 8.0, seconds: float = 4.0,
                   seed: int | None = None, colors: int = 64) -> tuple[bytes, int]:
    """Render one complete animation loop as a 32x32 GIF for native device playback."""
    fps = max(1.0, min(15.0, float(fps)))
    seconds = max(1.0, min(15.0, float(seconds)))
    count = max(4, int(round(fps * seconds)))
    duration_ms = max(20, min(655350, int(round(1000.0 / fps))))
    mode = make_mode(mode_name, seed=seed)
    frames: list[Image.Image] = []
    for _ in range(count):
        frames.append(mode.step(1.0 / fps).convert("RGB"))
    # Use the idotmatrix encoder: it pads every frame's color table to the same size
    # and drops repeated tables, which the display firmware requires.
    data = GifModule._save_gif(frames, [duration_ms] * count, max(8, min(256, int(colors))))
    return data, count

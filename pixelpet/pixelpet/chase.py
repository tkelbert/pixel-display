"""Mouse-chasing Mochi: 32x32 frames of the cat running after a little cyan fish."""

from __future__ import annotations

from PIL import Image, ImageDraw

W = H = 32
BG = (4, 4, 12)
O = (255, 159, 67)
D = (201, 106, 28)
K = (24, 20, 40)
P = (255, 107, 157)
Wt = (255, 246, 230)
CY = (0, 220, 255)
FISH = (0, 150, 210)
GR = (90, 200, 120)

CAT = [
    "O.......O",
    "OO.....OO",
    "ODDOOODDO",
    "OOKOOOKOO",
    "OOOOOOOOO",
    ".OPPKPPO.",
    "..OOOOO..",
    ".OO...OO.",
]
PALETTE = {"O": O, "D": D, "K": K, "P": P, "W": Wt, "C": CY, "G": GR}


def render_frame(cx: float, cy: float, tx: float, ty: float, tick: int = 0,
                 caught: bool = False) -> Image.Image:
    """Render one 32x32 chase frame. cx/cy cat center, tx/ty fish target."""
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    # faint star field so motion reads on the small matrix
    for i, (sx, sy) in enumerate([(3, 2), (28, 5), (6, 28), (26, 27), (15, 1), (1, 16), (30, 18)]):
        if (i + tick // 2) % 3 == 0:
            d.point((sx, sy), fill=(34, 42, 62))
    # fish target (wiggles its tail)
    fx, fy = int(round(tx)), int(round(ty))
    fx = max(3, min(W - 4, fx))
    fy = max(3, min(H - 4, fy))
    tail_up = tick % 2 == 0
    d.rectangle([fx - 1, fy - 1, fx + 1, fy], fill=CY)
    d.point((fx - 1, fy - 1), fill=FISH)
    d.point((fx + 1, fy - 1), fill=FISH)
    d.point((fx, fy - 1), fill=K)  # eye
    d.point((fx + 2, fy - 1 if tail_up else fy), fill=FISH)
    d.point((fx + 2, fy if tail_up else fy - 1), fill=FISH)
    # cat sprite (9x8) centered on cx, cy
    x0 = int(round(cx)) - 4
    y0 = int(round(cy)) - 4
    px = im.load()
    for ry, row in enumerate(CAT):
        for rx, ch in enumerate(row):
            col = PALETTE.get(ch)
            if col is None:
                continue
            x, y = x0 + rx, y0 + ry
            if 0 <= x < W and 0 <= y < H:
                px[x, y] = col
    # happy eyes + heart when close to the fish
    if caught:
        hx, hy = max(2, min(W - 4, x0 + 3)), max(2, min(H - 4, y0 - 2))
        for dx, dy in [(0, 0), (1, -1), (2, 0), (0, -1), (2, -1), (1, 0), (1, 1)]:
            x, y = hx + dx, hy + dy
            if 0 <= x < W and 0 <= y < H:
                px[x, y] = P
        # blush on both cheeks
        for bx in (x0 + 1, x0 + 7):
            if 0 <= bx < W and 0 <= y0 + 4 < H:
                px[bx, y0 + 4] = P
    return im

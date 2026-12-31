"""32x32 Snake: a 16x16 grid drawn in 2x2 blocks, stepped over HTTP/MCP."""

from __future__ import annotations

import random
import time
from typing import Any

from PIL import Image, ImageDraw

GRID = 16
BLOCK = 2
DIRS: dict[str, tuple[int, int]] = {
    "up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0),
    "u": (0, -1), "d": (0, 1), "l": (-1, 0), "r": (1, 0),
}


class SnakeGame:
    def __init__(self, seed: int | None = None):
        self.rng = random.Random(seed)
        self.snake: list[tuple[int, int]] = [(8, 8), (7, 8), (6, 8)]
        self.dir: tuple[int, int] = (1, 0)
        self.food: tuple[int, int] = self._place_food()
        self.alive = True
        self.score = 0
        self.steps = 0
        self.started = time.time()
        self.last_step = 0.0

    def _place_food(self) -> tuple[int, int]:
        free = [(x, y) for y in range(GRID) for x in range(GRID) if (x, y) not in self.snake]
        return self.rng.choice(free) if free else (0, 0)

    def state(self) -> dict[str, Any]:
        return {
            "alive": self.alive,
            "score": self.score,
            "length": len(self.snake),
            "head": list(self.snake[0]),
            "food": list(self.food),
            "dir": [self.dir[0], self.dir[1]],
            "snake": [list(p) for p in self.snake],
            "grid": [GRID, GRID],
            "steps": self.steps,
            "started": self.started,
            "last_step": self.last_step,
        }

    def step(self, direction: str | None = None) -> dict[str, Any]:
        self.last_step = time.time()
        if not self.alive:
            return {**self.state(), "game_over": True}
        if direction is not None:
            key = str(direction).strip().lower()
            if key not in DIRS:
                raise ValueError(f"invalid direction: {direction!r} (up/down/left/right)")
            nd = DIRS[key]
            if (nd[0] + self.dir[0], nd[1] + self.dir[1]) != (0, 0):
                self.dir = nd
        hx, hy = self.snake[0]
        nx, ny = hx + self.dir[0], hy + self.dir[1]
        if not (0 <= nx < GRID and 0 <= ny < GRID):
            self.alive = False
            return {**self.state(), "game_over": True}
        eating = (nx, ny) == self.food
        body = self.snake if eating else self.snake[:-1]
        if (nx, ny) in body:
            self.alive = False
            return {**self.state(), "game_over": True}
        self.snake.insert(0, (nx, ny))
        if eating:
            self.score += 1
            self.food = self._place_food()
        else:
            self.snake.pop()
        self.steps += 1
        return {**self.state(), "game_over": not self.alive}

    def render(self) -> Image.Image:
        im = Image.new("RGB", (GRID * BLOCK, GRID * BLOCK), (4, 6, 14))
        d = ImageDraw.Draw(im)
        # faint checker so the grid reads on the LED matrix
        for y in range(GRID):
            for x in range(GRID):
                if (x + y) % 2 == 0:
                    d.rectangle([x * BLOCK, y * BLOCK, x * BLOCK + 1, y * BLOCK + 1], fill=(7, 10, 20))
        fx, fy = self.food
        d.rectangle([fx * BLOCK, fy * BLOCK, fx * BLOCK + 1, fy * BLOCK + 1], fill=(255, 80, 90))
        for i, (x, y) in enumerate(self.snake):
            if i == 0:
                col = (0, 255, 136) if self.alive else (255, 80, 90)
            elif i % 2 == 0:
                col = (0, 200, 110)
            else:
                col = (0, 160, 90)
            d.rectangle([x * BLOCK, y * BLOCK, x * BLOCK + 1, y * BLOCK + 1], fill=col)
        if not self.alive:
            d.line([(4, 4), (27, 27)], fill=(255, 80, 90))
            d.line([(27, 4), (4, 27)], fill=(255, 80, 90))
        return im

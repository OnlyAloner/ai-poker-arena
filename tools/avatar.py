"""Пиксельная аватарка бота: туз пик поверх червового короля и фишка на сукне.

Рисуется попиксельно на холсте 32×32 и увеличивается без сглаживания.
Telegram обрезает аватарку кругом — всё важное держим внутри радиуса 13.

    ~/tg-claude-bridge/.venv/bin/python tools/avatar.py   # → assets/bot-avatar.png
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image

N = 32
SCALE = 20

BG = (11, 21, 17)
FELT = (31, 122, 77)
FELT_HI = (44, 146, 94)
FELT_LO = (18, 88, 54)
RAIL = (74, 50, 32)
RAIL_HI = (112, 78, 48)
INK = (27, 31, 35)
PAPER = (244, 241, 234)
PAPER_SH = (214, 208, 196)
RED = (212, 42, 42)
RED_DK = (150, 26, 30)
GOLD = (244, 197, 66)
GOLD_DK = (190, 140, 30)
WHITE = (250, 250, 250)

px: list[list[tuple[int, int, int]]] = [[BG] * N for _ in range(N)]


def put(x: int, y: int, c) -> None:
    if 0 <= x < N and 0 <= y < N:
        px[y][x] = c


def glyph(x0: int, y0: int, rows: list[str], c) -> None:
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch == "#":
                put(x0 + dx, y0 + dy, c)


def card(x0: int, y0: int, w: int, h: int) -> None:
    """Карта с тёмной обводкой, скруглёнными углами и тенью по правому краю."""
    for y in range(y0, y0 + h):
        for x in range(x0, x0 + w):
            corner = (x in (x0, x0 + w - 1)) and (y in (y0, y0 + h - 1))
            if corner:
                continue
            edge = x in (x0, x0 + w - 1) or y in (y0, y0 + h - 1)
            put(x, y, INK if edge else PAPER)
    for y in range(y0 + 2, y0 + h - 1):
        put(x0 + w - 2, y, PAPER_SH)
    for x in range(x0 + 2, x0 + w - 1):
        put(x, y0 + h - 2, PAPER_SH)


# --- сукно в деревянном борту ---------------------------------------------
cx = cy = (N - 1) / 2
for y in range(N):
    for x in range(N):
        d = math.hypot(x - cx, y - cy)
        if d <= 13.6:
            # свет сверху-слева, как на столе на сайте
            light = math.hypot(x - cx + 4, y - cy + 5)
            put(x, y, FELT_HI if light < 6 else FELT if d < 11.5 else FELT_LO)
        elif d <= 15.6:
            put(x, y, RAIL_HI if (y < cy and d <= 14.6) else RAIL)

# --- червовый король сзади ------------------------------------------------
card(6, 5, 12, 17)
glyph(8, 7, ["#..#", "#.#.", "##..", "#.#.", "#..#"], RED)
glyph(8, 13, [".#.#.", "#####", ".###.", "..#.."], RED)

# --- туз пик спереди -----------------------------------------------------
card(13, 9, 12, 17)
glyph(15, 11, [".#.", "#.#", "###", "#.#", "#.#"], INK)
glyph(16, 16, [
    "...#...",
    "..###..",
    ".#####.",
    "#######",
    "#######",
    "##.#.##",
    "...#...",
    "..###..",
], INK)

# --- фишка ---------------------------------------------------------------
# Нарисована руками: круг такого размера формулой выходит «цветочком».
CHIP = {"K": INK, "R": RED, "D": RED_DK, "W": WHITE, "G": GOLD}
for dy, row in enumerate([
    "..KKKKKK..",
    ".KRRWWRRK.",
    "KRRRWWRRRK",
    "KRRDDDDRRK",
    "KWWDGGDWWK",
    "KWWDGGDWWK",
    "KRRDDDDRRK",
    "KRRRWWRRRK",
    ".KRRWWRRK.",
    "..KKKKKK..",
]):
    for dx, ch in enumerate(row):
        if ch in CHIP:
            put(4 + dx, 18 + dy, CHIP[ch])

img = Image.new("RGB", (N, N))
img.putdata([c for row in px for c in row])
out = Path(__file__).resolve().parent.parent / "assets" / "bot-avatar.png"
out.parent.mkdir(exist_ok=True)
img.resize((N * SCALE, N * SCALE), Image.NEAREST).save(out)
print(out)

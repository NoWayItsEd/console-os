#!/usr/bin/python3
"""Draws covers and wide artwork for the made-up games in the website's pictures.

Real games' artwork belongs to their makers, so the pictures use these instead.
Usage: make-sample-art.py <folder>   (writes 0.cover.png, 0.hero.png, 0.logo.png, ...)
"""
import math
import os
import random
import sys

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
BOLD = os.path.join(HERE, "../system_files/usr/share/refluxos/home/fonts/Inter-SemiBold.otf")

# title, scene, sky top, sky bottom, light, ground (far), ground (near)
GAMES = [
    ("Ember Peaks", "hills", (46, 16, 66), (255, 126, 70), (255, 224, 150), (150, 54, 84), (26, 10, 34)),
    ("Neon Drift", "city", (14, 8, 48), (226, 44, 158), (255, 120, 210), (62, 26, 120), (10, 6, 30)),
    ("Deep Tide", "sea", (4, 30, 66), (20, 150, 180), (190, 255, 244), (8, 84, 124), (2, 20, 44)),
    ("Starfall", "planet", (6, 6, 26), (44, 34, 110), (255, 190, 120), (90, 60, 170), (8, 8, 28)),
    ("Pinewood", "forest", (16, 60, 66), (190, 224, 160), (255, 250, 210), (52, 120, 96), (8, 32, 32)),
    ("Dune Runner", "dunes", (120, 52, 44), (255, 196, 110), (255, 244, 204), (206, 116, 62), (70, 28, 26)),
    ("Frostline", "hills", (18, 40, 92), (160, 210, 244), (255, 255, 255), (96, 140, 196), (18, 34, 72)),
]


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def ridge(rng, w, base, height, rough):
    """Points of a hill line: a few waves on top of each other."""
    waves = [(rng.uniform(0.6, 1.6) * (k + 1), rng.uniform(0, 7), 1.0 / (k + 1) ** rough) for k in range(7)]
    total = sum(a for _, _, a in waves)
    return [(x, base - height * sum(a * math.sin(f * x / w * 6.283 + p) for f, p, a in waves) / total)
            for x in range(0, w + 9, 8)]


def scene(size, game, seed):
    title, kind, top, bottom, light, far, near = game
    w, h = size
    rng = random.Random(seed)
    s = pygame.Surface(size)
    for y in range(h):
        pygame.draw.line(s, mix(top, bottom, min(1, y / (h * 0.72)) ** 1.4), (0, y), (w, y))
    unit = h / 100.0
    lx, ly = int(w * 0.68), int(h * (0.30 if kind == "planet" else 0.44))
    if kind in ("planet", "city"):
        for _ in range(260):
            x, y = rng.randrange(w), rng.randrange(int(h * 0.7))
            pygame.draw.circle(s, mix(top, (255, 255, 255), rng.uniform(0.2, 0.9)), (x, y), max(1, int(rng.uniform(.1, .32) * unit)))
    glow = pygame.Surface(size)
    for i in range(160):
        pygame.draw.circle(glow, mix((0, 0, 0), light, 0.35 * (i / 160) ** 2), (lx, ly), int(60 * unit * (1 - i / 160)))
    s.blit(glow, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
    if kind == "planet":
        r = int(23 * unit)
        for i in range(r, 0, -2):
            pygame.draw.circle(s, mix(light, far, i / r), (lx - int((r - i) * .35), ly - int((r - i) * .35)), i)
        ring = pygame.Rect(0, 0, int(80 * unit), int(15 * unit))
        ring.center = (lx, ly)
        pygame.draw.arc(s, light, ring, math.pi * 0.93, math.pi * 2.07, max(2, int(1.1 * unit)))
    elif kind != "forest":
        pygame.draw.circle(s, light, (lx, ly), int(10 * unit))
    if kind == "city":
        for i in range(7):       # stripes across the sun
            pygame.draw.rect(s, mix(top, bottom, .6), (lx - 12 * unit, ly + (i * 1.9 - 1) * unit, 24 * unit, (.25 + i * .14) * unit))
    layers = 5
    for n in range(layers):
        t = n / (layers - 1)
        color = mix(far, near, t)
        base = h * (0.60 + 0.34 * t)
        if kind == "city":
            x = -5 * unit
            while x < w:
                bw = rng.uniform(5, 12) * unit
                tall = rng.uniform(8, 34) * unit * (1.15 - 0.5 * t)
                pygame.draw.rect(s, color, (x, base - tall, bw + 1, h))
                if n > 1:
                    for wy in range(int(base - tall + 2 * unit), int(h), max(3, int(2.6 * unit))):
                        for wx in range(int(x + unit), int(x + bw - unit), max(3, int(1.9 * unit))):
                            if rng.random() < .3:
                                pygame.draw.rect(s, mix(color, light, .65), (wx, wy, max(1, unit * .7), max(1, unit)))
                x += bw + rng.uniform(0, 2) * unit
            continue
        rough = {"hills": 0.9, "dunes": 1.7, "sea": 1.5, "forest": 1.3, "planet": 1.0}[kind]
        height = {"hills": 26, "dunes": 11, "sea": 5, "forest": 9, "planet": 14}[kind] * unit * (1.2 - .5 * t)
        points = ridge(rng, w, base, height, rough)
        pygame.draw.polygon(s, color, points + [(w, h), (0, h)])
        if kind == "sea":
            for _ in range(26):
                x, y = rng.randrange(w), base + rng.uniform(3, 26) * unit
                pygame.draw.line(s, mix(color, light, .35), (x, y), (x + rng.uniform(3, 12) * unit, y), max(1, int(.3 * unit)))
        if kind == "forest":
            for x, y in points[::2]:
                if rng.random() < .75:
                    tall, half = rng.uniform(9, 17) * unit * (.6 + .8 * t), unit * (1.6 + 2.2 * t)
                    for k in range(3):
                        pygame.draw.polygon(s, color, [(x, y - tall + k * tall * .25), (x - half * (.5 + k * .3), y - tall * (.55 - k * .25)),
                                                       (x + half * (.5 + k * .3), y - tall * (.55 - k * .25))])
    return s


def lettering(title, width):
    font = pygame.font.Font(BOLD, 200)
    lines = [font.render(word.upper(), True, (255, 255, 255)) for word in title.split()]
    w = max(line.get_width() for line in lines)
    s = pygame.Surface((w, 190 * len(lines) + 20), pygame.SRCALPHA)
    for i, line in enumerate(lines):
        s.blit(line, (0, i * 190 - 20))
    return pygame.transform.smoothscale(s, (width, int(s.get_height() * width / w)))


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    pygame.init()
    for i, game in enumerate(GAMES):
        big = scene((3840, 2160), game, 40 + i)
        pygame.image.save(pygame.transform.smoothscale(big, (1920, 1080)), "%s/%d.hero.png" % (out, i))
        cover = pygame.transform.smoothscale(scene((1200, 1800), game, 40 + i), (600, 900))
        name = lettering(game[0], 440)
        cover.blit(name, (80, 90))
        pygame.image.save(cover, "%s/%d.cover.png" % (out, i))
        pygame.image.save(lettering(game[0], 620), "%s/%d.logo.png" % (out, i))


if __name__ == "__main__":
    main()

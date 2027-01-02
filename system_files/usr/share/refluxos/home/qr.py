"""Draws QR codes for RefluxOS Home, with the segno library kept in vendor/."""
import os
import sys

import pygame

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import segno  # noqa: E402


def surface(text, size):
    """A square picture of about `size` pixels: black on white, with a quiet border."""
    matrix = segno.make(text, error="m", micro=False).matrix
    count = len(matrix)
    border = 3
    cell = max(2, size // (count + border * 2))
    side = cell * (count + border * 2)
    picture = pygame.Surface((side, side))
    picture.fill((255, 255, 255))
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                picture.fill((0, 0, 0), ((x + border) * cell, (y + border) * cell, cell, cell))
    return picture

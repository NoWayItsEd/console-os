"""Drawing helpers for RefluxOS Home: icons, button hints, soft glows, artwork
backdrops and rounded shapes. Everything that is slow to make is kept."""
import colorsys
import os
import re

import pygame

HERE = os.path.dirname(os.path.abspath(__file__))
WHITE = (245, 242, 250)
SOFT = (204, 198, 220)        # readable text that is not in focus
MUTED = (160, 152, 180)
RED = ((214, 48, 72), (240, 92, 96))
# The colours printed on an Xbox controller's buttons.
BUTTON_COLOURS = {"A": (96, 190, 72), "B": (222, 66, 62), "X": (52, 126, 220), "Y": (226, 168, 32),
                  "M": (88, 84, 108)}

_kept = {}


def keep(key, make):
    """make() the first time, the same picture afterwards."""
    if key not in _kept:
        if len(_kept) > 240:
            _kept.clear()
        _kept[key] = make()
    return _kept[key]


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def rounded_mask(size, radius):
    """A white rounded shape with smooth edges."""
    def make():
        w, h = size
        big = pygame.Surface((w * 3, h * 3), pygame.SRCALPHA)
        big.fill((255, 255, 255, 0))
        pygame.draw.rect(big, (255, 255, 255, 255), big.get_rect(), border_radius=radius * 3)
        return pygame.transform.smoothscale(big, size)
    size = (int(size[0]), int(size[1]))
    return keep(("mask", size, radius), make)


def round_corners(surface, radius):
    out = surface.convert_alpha()
    out.blit(rounded_mask(out.get_size(), radius), (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return out


def gradient(size, left, right, vertical=False):
    w, h = size
    strip = pygame.Surface((2, 1) if not vertical else (1, 2))
    strip.set_at((0, 0), left)
    strip.set_at((1, 0) if not vertical else (0, 1), right)
    return pygame.transform.smoothscale(strip, (w, h))


def bar(size, a, b, radius):
    """A rounded shape filled with the two accent colours."""
    size = (int(size[0]), int(size[1]))
    return keep(("bar", size, a, b, radius), lambda: round_corners(gradient(size, a, b), radius))


def glass(size, colour, alpha, radius):
    """A rounded see-through shape."""
    size = (int(size[0]), int(size[1]))

    def make():
        s = rounded_mask(size, radius).copy()
        s.fill(tuple(colour) + (alpha,), special_flags=pygame.BLEND_RGBA_MULT)
        return s
    return keep(("glass", size, colour, alpha, radius), make)


def ring(size, a, b, radius, width=5):
    """A hollow rounded frame in the accent colours."""
    size = (int(size[0]), int(size[1]))

    def make():
        out = round_corners(gradient(size, a, b), radius)
        inner = (size[0] - width * 2, size[1] - width * 2)
        hole = rounded_mask(inner, max(1, radius - width)).copy()
        hole.fill((0, 0, 0, 255), special_flags=pygame.BLEND_RGBA_MULT)      # takes away alpha only
        out.blit(hole, (width, width), special_flags=pygame.BLEND_RGBA_SUB)
        return out
    return keep(("ring", size, a, b, radius, width), make)


def glow(size, colour, spread=60, strength=120):
    """Soft light around a shape of this size. Draw it `spread` up and left of it."""
    size = (int(size[0]), int(size[1]))

    def make():
        # Worked out from the distance to the shape, at an eighth of the size.
        w, h = size[0] + spread * 2, size[1] + spread * 2
        small = pygame.Surface((w // 8 + 1, h // 8 + 1), pygame.SRCALPHA)
        sw, sh = small.get_size()
        half_w, half_h, corner = size[0] / 2 - 24, size[1] / 2 - 24, 24
        for y in range(sh):
            dy = max(0.0, abs((y + .5) / sh * h - h / 2) - half_h)
            for x in range(sw):
                dx = max(0.0, abs((x + .5) / sw * w - w / 2) - half_w)
                away = max(0.0, (dx * dx + dy * dy) ** .5 - corner) / spread
                small.set_at((x, y), tuple(colour) + (int(strength * max(0.0, 1 - away) ** 2),))
        return pygame.transform.smoothscale(small, (w, h))
    return keep(("glow", size, colour, spread, strength), make)


def radial(surface, centre, radius, colour, strength):
    """Adds a round patch of light, smooth at any size."""
    light = pygame.Surface((radius * 2, radius * 2))
    steps = 160
    for i in range(steps):
        level = strength * (i / steps) ** 2
        pygame.draw.circle(light, tuple(int(c * level) for c in colour), (radius, radius),
                           int(radius * (1 - i / steps)))
    surface.blit(light, (centre[0] - radius, centre[1] - radius), special_flags=pygame.BLEND_RGB_ADD)


def icon(name, size, colour=WHITE):
    """A white line icon from icons/, in any size and colour. None when missing."""
    def make():
        try:
            image = pygame.image.load(os.path.join(HERE, "icons", name + ".png")).convert_alpha()
        except (pygame.error, OSError):
            return None
        image = pygame.transform.smoothscale(image, (size, size))
        image.fill(tuple(colour) + (255,), special_flags=pygame.BLEND_RGBA_MULT)
        return image
    return keep(("icon", name, size, colour), make)


def fit(text, font, width):
    """The text, cut with an ellipsis when it is wider than `width`."""
    if font.size(text)[0] <= width:
        return text
    while text and font.size(text + "…")[0] > width:
        text = text[:-1]
    return text.rstrip() + "…"


def hint_size(text, font):
    return hint(None, text, font, 0, 0)


def hint(canvas, text, font, x, middle, right=False, colour=SOFT):
    """Button help such as "A  Play        X  Details", with the letters drawn as
    the controller's coloured buttons ("M" is the Menu button). Returns its width."""
    parts = []
    for part in re.split(r" {4,}", text.strip()):
        match = re.match(r"([ABXYM])  (.*)$", part)
        parts.append((match.group(1), match.group(2)) if match else (None, part))
    r, gap = 17, 34
    width = sum((r * 2 + 12 if key else 0) + font.size(label)[0] for key, label in parts) \
        + gap * (len(parts) - 1)
    if canvas is None:
        return width
    if right:
        x -= width
    for key, label in parts:
        if key:
            c = BUTTON_COLOURS[key]
            canvas.blit(glass((r * 2, r * 2), c, 255, r), (x, middle - r))
            if key == "M":          # the Menu button has three lines on it
                for line in (-6, 0, 6):
                    pygame.draw.rect(canvas, (255, 255, 255), (x + r - 8, middle + line - 1, 16, 3),
                                     border_radius=1)
                x += r * 2 + 12
                word = font.render(label, True, colour)
                canvas.blit(word, (x, middle - word.get_height() // 2))
                x += word.get_width() + gap
                continue
            letter = keep(("letter", key), lambda: pygame.font.Font(
                os.path.join(HERE, "fonts", "Inter-SemiBold.otf"), 22).render(key, True, (255, 255, 255))
                if os.path.isfile(os.path.join(HERE, "fonts", "Inter-SemiBold.otf"))
                else font.render(key, True, (255, 255, 255)))
            canvas.blit(letter, (x + r - letter.get_width() // 2, middle - letter.get_height() // 2))
            x += r * 2 + 12
        word = font.render(label, True, colour)
        canvas.blit(word, (x, middle - word.get_height() // 2))
        x += word.get_width() + gap
    return width


def accent_of(image):
    """Two button colours taken from a game's artwork, dark enough for white text.
    None when the picture is almost grey."""
    small = pygame.transform.smoothscale(image, (32, 18))
    bins = {}
    for y in range(18):
        for x in range(32):
            r, g, b = [v / 255.0 for v in small.get_at((x, y))[:3]]
            hue, sat, val = colorsys.rgb_to_hsv(r, g, b)
            weight = sat * val
            slot = bins.setdefault(int(hue * 12) % 12, [0.0, 0.0])
            slot[0] += weight
            slot[1] += weight * hue
    total, hues = max(bins.values())
    if total < 12:
        return None
    hue = hues / total
    out = []
    for shift in (0.0, 0.07):
        val = 0.92
        while True:
            rgb = colorsys.hsv_to_rgb((hue + shift) % 1.0, 0.74, val)
            linear = [v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
            light = .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2]
            if 1.05 / (light + .05) >= 3.2 or val < .3:
                break
            val -= 0.03
        out.append(tuple(int(v * 255) for v in rgb))
    return tuple(out)


def cover(image, size):
    """Scaled and cropped to fill `size`."""
    w, h = size
    scale = max(w / image.get_width(), h / image.get_height())
    big = pygame.transform.smoothscale(
        image, (max(w, int(image.get_width() * scale + .5)), max(h, int(image.get_height() * scale + .5))))
    return big.subsurface(((big.get_width() - w) // 2, (big.get_height() - h) // 2, w, h))


def backdrop(image, size, bg):
    """A game's wide artwork along the top of the screen, melting into the
    background colour at the left and bottom so text and tiles stay readable."""
    w, h = size
    out = pygame.Surface(size)
    out.fill(bg)
    high = int(h * 0.82)
    out.blit(cover(image, (w, high)), (0, 0))

    def side():
        strip = pygame.Surface((64, 1), pygame.SRCALPHA)
        for x in range(64):
            strip.set_at((x, 0), tuple(bg) + (int(225 * max(0.0, 1 - x / 42.0) ** 1.1),))
        return pygame.transform.smoothscale(strip, (w, high))

    def below():
        strip = pygame.Surface((1, 64), pygame.SRCALPHA)
        for y in range(64):
            t = y / 63.0
            level = max(0.30 * (1 - t / 0.2), 0, min(1.0, max(0.0, (t - 0.25) / 0.70)) ** 0.85)
            strip.set_at((0, y), tuple(bg) + (int(255 * level),))
        return pygame.transform.smoothscale(strip, (w, high))
    out.blit(side(), (0, 0))
    out.blit(below(), (0, 0))
    out.fill(bg, (0, high - 2, w, h - high + 2))
    return out

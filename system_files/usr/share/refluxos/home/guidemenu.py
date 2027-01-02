#!/usr/bin/python3
"""The RefluxOS menu shown by the Xbox button, drawn on top of everything.

Gets its input from the guide-button service on stdin (u, d, a, b) because it
never has keyboard focus. Prints the chosen item's number, or -1.
"""
import os
import selectors
import sys
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import splash  # noqa: E402  (for mark_as_overlay)

import re  # noqa: E402
import subprocess  # noqa: E402

import theme  # noqa: E402
import ui  # noqa: E402

_colours = theme.current()
BG, CARD, PURPLE, PINK = _colours["bg"], _colours["card"], _colours["a"], _colours["b"]
WHITE = (245, 242, 250)
MUTED = (160, 152, 180)
IDLE_SECONDS = 20
ICONS = {"Resume": "play", "Close": "check", "Volume": "volume", "Keyboard": "keyboard", "Back to Home": "home",
         "Steam menu": "external", "Sleep": "sleep", "Quit game": "close"}


def volume(change=None):
    """The sound volume in percent, after an optional change such as "5%+"."""
    try:
        if change:
            subprocess.run(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", change],
                           capture_output=True, timeout=3)
        out = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                             capture_output=True, text=True, timeout=3).stdout
        match = re.search(r"([0-9.]+)", out)
        return int(round(float(match.group(1)) * 100)) if match else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def main():
    shot = os.environ.get("REFLUXOS_HOME_SCREENSHOT")
    pygame.display.init()
    pygame.font.init()
    items = sys.argv[1:]
    if not items and not shot:
        # Started ahead of time so the menu appears at once: everything slow is
        # loaded, and the window opens when the item list arrives on stdin.
        line = sys.stdin.buffer.readline().decode("utf-8", "ignore").strip()
        if not line:
            return
        items = line.split("|")
    items = items or ["Resume"]
    if shot:
        screen = pygame.display.set_mode((1920, 1080))
    else:
        screen = pygame.display.set_mode((0, 0), pygame.NOFRAME)
        pygame.mouse.set_visible(False)
        try:
            if not splash.mark_as_overlay(pygame.display.get_wm_info()["window"]):
                print(-1)
                return
        except Exception:
            print(-1)
            return
    w, h = screen.get_size()
    u = h / 1080.0
    bold = os.path.join(HERE, "fonts", "Inter-SemiBold.otf")
    f_title = pygame.font.Font(bold, int(44 * u))
    f_item = pygame.font.Font(bold, int(36 * u))
    f_hint = pygame.font.Font(os.path.join(HERE, "fonts", "Inter-Regular.otf"), int(24 * u))
    logo = None
    try:
        logo = pygame.image.load("/usr/share/pixmaps/refluxos-logo.png").convert_alpha()
        logo = pygame.transform.smoothscale(logo, (int(64 * u), int(64 * u)))
    except (pygame.error, FileNotFoundError):
        pass

    selector = selectors.DefaultSelector()
    if not shot:
        os.set_blocking(sys.stdin.fileno(), False)
        selector.register(sys.stdin.fileno(), selectors.EVENT_READ)
    focus, choice, last_input = 0, None, time.time()
    # An item called "Volume" is changed in place with left and right.
    level = volume() if "Volume" in items else None
    if shot and "Volume" in items:
        level = 60
    clock = pygame.time.Clock()
    dirty = True
    while choice is None:
        pygame.event.pump()
        if not shot:
            for _ in selector.select(timeout=0):
                try:
                    data = os.read(sys.stdin.fileno(), 256)
                except BlockingIOError:
                    data = b"x"
                if not data:          # the service went away
                    choice = -1
                for char in data.decode("ascii", "ignore"):
                    last_input = time.time()
                    dirty = True
                    if char == "u":
                        focus = (focus - 1) % len(items)
                    elif char == "d":
                        focus = (focus + 1) % len(items)
                    elif char in "lr" and items[focus] == "Volume":
                        level = volume("5%+" if char == "r" else "5%-")
                    elif char == "a" and items[focus] == "Volume":
                        pass
                    elif char == "a":
                        choice = focus
                    elif char == "b":
                        choice = -1
            if time.time() - last_input > IDLE_SECONDS:
                choice = -1
        if dirty:
            screen.fill(BG)
            pw, row = int(680 * u), int(84 * u)
            ph = int(150 * u) + row * len(items) + int(70 * u)
            panel = pygame.Rect((w - pw) // 2, (h - ph) // 2, pw, ph)
            pygame.draw.rect(screen, ui.lerp(BG, CARD, 0.75), panel, border_radius=int(32 * u))
            x = panel.x + int(40 * u)
            y = panel.y + int(40 * u)
            if logo:
                screen.blit(logo, (x, y))
                x += int(84 * u)
            name = f_title.render("Reflux", True, WHITE)
            screen.blit(name, (x, y + int(6 * u)))
            screen.blit(f_title.render("OS", True, PINK), (x + name.get_width(), y + int(6 * u)))
            y = panel.y + int(140 * u)
            for i, label in enumerate(items):
                rect = pygame.Rect(panel.x + int(28 * u), y + i * row, pw - int(56 * u), row - int(12 * u))
                if i == focus:
                    screen.blit(ui.bar(rect.size, PURPLE, PINK, int(20 * u)), rect)
                colour = WHITE if i == focus else ui.SOFT
                size = int(36 * u)
                image = ui.icon(ICONS.get(label, "gauge"), size, colour)
                if image:
                    screen.blit(image, (rect.x + int(26 * u), rect.centery - size // 2))
                text = f_item.render(label, True, colour)
                screen.blit(text, (rect.x + int(86 * u), rect.centery - text.get_height() // 2))
                if label == "Volume" and level is not None:
                    value = f_item.render("◀  %d%%  ▶" % level if i == focus else "%d%%" % level,
                                          True, colour)
                    screen.blit(value, (rect.right - int(24 * u) - value.get_width(),
                                        rect.centery - value.get_height() // 2))
            hint = "A  Select        B  Close        Hold Xbox button: Steam"
            ui.hint(screen, hint, f_hint, panel.centerx - ui.hint_size(hint, f_hint) // 2,
                    panel.bottom - int(40 * u))
            pygame.display.flip()
            dirty = False
        if shot:
            pygame.image.save(screen, shot)
            return
        clock.tick(60)
    pygame.quit()
    print(choice)


if __name__ == "__main__":
    main()

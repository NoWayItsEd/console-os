#!/usr/bin/python3
"""Plays the sleep animation as an overlay and then stays black until the PC sleeps.

The frames come from a sheet made from sleep.webm when the image is put
together (see branding/make-sleep-sheet.sh). The window closes by itself a few
seconds later by the wall clock, which is at once after waking up.
"""
import os
import subprocess
import sys
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import clip  # noqa: E402
import splash  # noqa: E402

SHEET = "/usr/share/refluxos/animations/sleep-sheet.jpg"
COLS, ROWS, SIZE, SECONDS = 6, 5, 450, 1.0


def main():
    pygame.display.init()
    screen = pygame.display.set_mode((0, 0), pygame.NOFRAME)
    pygame.mouse.set_visible(False)
    if not splash.mark_as_overlay(pygame.display.get_wm_info()["window"]):
        return
    w, h = screen.get_size()
    frames = []
    try:
        sheet = pygame.image.load(SHEET).convert()
        side = int(h * 0.55)
        for i in range(COLS * ROWS):
            frame = sheet.subsurface(((i % COLS) * SIZE, (i // COLS) * SIZE, SIZE, SIZE))
            frames.append(pygame.transform.smoothscale(frame, (side, side)))
    except (pygame.error, FileNotFoundError, ValueError):
        pass
    start = time.time()
    clock = pygame.time.Clock()
    asleep = False
    # The full-length animation when ffmpeg can play it, else the short one.
    full = clip.Clip()
    if not full.works:
        full = None
    over = False
    while True:
        passed = time.time() - start
        if asleep and time.time() - asleep > 5:
            break               # the clock jumped: the PC slept and is awake again
        finished = (over or passed > 9) if full else passed > SECONDS + 0.1
        if not asleep and finished:
            # The animation is over: leave the note for sleep-now and sleep.
            asleep = time.time()
            if full:
                full.close()
            try:
                open(os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp",
                                  "refluxos-sleep-done"), "w").close()
            except OSError:
                pass
            subprocess.Popen(["systemctl", "suspend"])
        pygame.event.pump()
        screen.fill((0, 0, 0))
        picture = full.frame() if full and not over else None
        if full:
            if picture is None:
                over = True
            elif (w, h) == picture.get_size():
                screen.blit(picture, (0, 0))
            else:
                pygame.transform.scale(picture, (w, h), screen)
        index = int((time.time() - start) / SECONDS * len(frames)) if frames else 0
        if not full and frames and index < len(frames):
            frame = frames[index]
            screen.blit(frame, ((w - frame.get_width()) // 2, (h - frame.get_height()) // 2))
        pygame.display.flip()
        clock.tick(60)
    pygame.quit()


if __name__ == "__main__":
    main()

"""Plays a video file frame by frame inside a pygame window, through ffmpeg.

Used for the full-length sleep animation: the window that plays it decides
when the PC goes to sleep, so the clip can run to its end at normal speed."""
import shutil
import subprocess
import time

import pygame

SLEEP_CLIP = "/usr/share/refluxos/animations/sleep-full.webm"
W, H, FPS = 1920, 1080, 30


class Clip:
    def __init__(self, path=SLEEP_CLIP):
        self.proc = None
        self.shown = -1           # number of the frame in `picture`
        self.picture = None
        self.over = False
        self.started = time.time()
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.over = True
            return
        try:
            self.proc = subprocess.Popen(
                [ffmpeg, "-loglevel", "quiet", "-i", path, "-an", "-r", str(FPS),
                 "-vf", "scale=%d:%d" % (W, H), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        except OSError:
            self.over = True

    @property
    def works(self):
        """False when no picture can come (no ffmpeg, or the file cannot be read)."""
        return self.proc is not None and not (self.over and self.picture is None)

    def _read(self):
        size = W * H * 3
        parts = []
        while size:
            part = self.proc.stdout.read(size)
            if not part:
                return None
            parts.append(part)
            size -= len(part)
        return b"".join(parts)

    def frame(self):
        """The picture for this moment, or None once the clip has ended."""
        if self.proc is None:
            return None
        wanted = int((time.time() - self.started) * FPS)
        while not self.over and self.shown < wanted:
            data = self._read()
            if data is None:
                self.over = True
                break
            self.shown += 1
            if self.shown >= wanted:            # frames we are late for are skipped
                self.picture = pygame.image.frombuffer(data, (W, H), "RGB")
        if self.over:
            self.close()
            return None
        return self.picture

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        if self.proc is not None:
            try:
                self.proc.stdout.close()
            except OSError:
                pass

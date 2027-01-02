#!/usr/bin/python3
"""Per-game picture settings: a frame rate limit and sharpening, kept in
home.json under "picture" and handed to gamescope through properties of its
root window (GAMESCOPE_FPS_LIMIT, GAMESCOPE_SCALING_FILTER, GAMESCOPE_FSR_SHARPNESS).

    picture.py apply <appid>        set what is remembered for this game
    picture.py next fps <appid>     switch to the next choice, apply, print its label
    picture.py next sharp <appid>
    picture.py label fps <appid>    print the current label
"""
import json
import os
import subprocess
import sys

CONFIG = os.path.expanduser("~/.config/refluxos/home.json")
FPS = [0, 30, 40, 60, 120]
SHARP = ["off", "soft", "sharp"]
# (gamescope scaling filter, FSR sharpness): 0 is plain scaling, 3 is FSR; sharpness 0 is strongest.
SHARP_VALUES = {"off": (0, 2), "soft": (3, 8), "sharp": (3, 2)}


def _load():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            config = json.load(f)
        return config if isinstance(config, dict) else {}
    except (OSError, ValueError):
        return {}


def settings(appid):
    table = _load().get("picture")
    entry = table.get(str(appid)) if isinstance(table, dict) else None
    entry = entry if isinstance(entry, dict) else {}
    fps = entry.get("fps") if entry.get("fps") in FPS else 0
    sharp = entry.get("sharp") if entry.get("sharp") in SHARP else "off"
    return fps, sharp


def label(kind, appid):
    fps, sharp = settings(appid)
    if kind == "fps":
        return "Frame limit: %s" % ("%d" % fps if fps else "Off")
    return "Sharpening: %s" % {"off": "Off", "soft": "Soft", "sharp": "Strong"}[sharp]


def save(appid, fps, sharp):
    config = _load()
    table = config.get("picture") if isinstance(config.get("picture"), dict) else {}
    if fps or sharp != "off":
        table[str(appid)] = {"fps": fps, "sharp": sharp}
    else:
        table.pop(str(appid), None)
    if table:
        config["picture"] = table
    else:
        config.pop("picture", None)
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG + ".tmp", "w", encoding="utf-8") as f:
        json.dump(config, f, indent=1)
    os.replace(CONFIG + ".tmp", CONFIG)


def commands(appid):
    """The xprop calls for this game's settings."""
    fps, sharp = settings(appid)
    scaling, sharpness = SHARP_VALUES[sharp]
    return [["xprop", "-root", "-f", name, "32c", "-set", name, str(value)]
            for name, value in (("GAMESCOPE_FPS_LIMIT", fps), ("GAMESCOPE_SCALING_FILTER", scaling),
                                ("GAMESCOPE_FSR_SHARPNESS", sharpness))]


def apply(appid):
    for command in commands(appid):
        try:
            subprocess.call(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            return False
    return True


def next_choice(kind, appid):
    fps, sharp = settings(appid)
    if kind == "fps":
        fps = FPS[(FPS.index(fps) + 1) % len(FPS)]
    else:
        sharp = SHARP[(SHARP.index(sharp) + 1) % len(SHARP)]
    save(appid, fps, sharp)
    apply(appid)
    return label(kind, appid)


def main():
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "apply":
        apply(args[1])
    elif len(args) == 3 and args[0] in ("next", "label") and args[1] in ("fps", "sharp"):
        print(next_choice(args[1], args[2]) if args[0] == "next" else label(args[1], args[2]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()

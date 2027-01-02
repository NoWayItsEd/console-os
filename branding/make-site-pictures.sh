#!/bin/bash
# Draws the website's pictures (docs/img) from the real Home code with sample
# games, so the site can be refreshed after every round of features.
# Run from the repository root:  bash branding/make-site-pictures.sh
set -euo pipefail
home_dir="system_files/usr/share/refluxos/home"
tmp="$(mktemp -d)"
export SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy REFLUXOS_HOME_FAKE=1 HOME="$tmp" XDG_RUNTIME_DIR="$tmp"
# Made-up games with our own artwork: real covers belong to their makers.
python3 -B branding/make-sample-art.py "$tmp/art" >/dev/null 2>&1
export REFLUXOS_HOME_ART="$tmp/art"
shot() {   # name panel theme layout [row column]
    REFLUXOS_HOME_ROW="${5:-0}" REFLUXOS_HOME_COL="${6:-0}" REFLUXOS_HOME_PANEL="$2" REFLUXOS_HOME_THEME="$3" REFLUXOS_HOME_LAYOUT="$4" \
        REFLUXOS_HOME_SCREENSHOT="$tmp/$1.png" python3 -B "$home_dir/home.py" >/dev/null 2>&1
    python3 -B -c "
import pygame, sys
pygame.init(); pygame.display.set_mode((10, 10))
image = pygame.image.load(sys.argv[1]).convert()
pygame.image.save(pygame.transform.smoothscale(image, (1280, 720)), sys.argv[2])" "$tmp/$1.png" "docs/img/$1.jpg" 2>/dev/null
}
shot home "" Reflux games
shot game game Reflux games
shot icons "" Reflux games 2 3
shot settings settings Reflux games
shot ocean "" Ocean watch
shot friends friends Reflux games
shot look look Ember games
shot library library Reflux games
shot phone phone Reflux games
shot storage storage Reflux games
shot media media Reflux games
shot store store Reflux games
shot stats stats Reflux games
rm -rf "$tmp"

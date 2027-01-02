#!/usr/bin/python3
"""RefluxOS Home: the console home screen shown in front of Steam."""
import json
import math
import glob
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.parse

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"

import pygame  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import clip  # noqa: E402
import extras  # noqa: E402
import focus  # noqa: E402
import limits  # noqa: E402
import more  # noqa: E402
import padinput  # noqa: E402
import panels  # noqa: E402
import profiles  # noqa: E402
import steamctl  # noqa: E402
import steamdata  # noqa: E402
import theme  # noqa: E402
import ui  # noqa: E402
from ui import gradient, lerp, round_corners  # noqa: E402

try:
    from pygame._sdl2 import controller as sdl_controller
except Exception:  # pragma: no cover
    sdl_controller = None

W, H = 1920, 1080
BG = (16, 14, 26)
PURPLE = (150, 84, 255)
PINK = (238, 86, 196)
WHITE = (245, 242, 250)
MUTED = (160, 152, 180)
CARD = (34, 30, 52)
SOFT = ui.SOFT
MARGIN = 90
GAP = 20
DOCK_Y, DOCK = 956, 72          # the row of round icons at the bottom
SHEET = 880                     # width of the panels that slide in at the right

def apply_theme():
    """Take the colours chosen in Settings > Look."""
    global BG, PURPLE, PINK, CARD
    colours = theme.current()
    BG, PURPLE, PINK, CARD = colours["bg"], colours["a"], colours["b"], colours["card"]


RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
PID_FILE = os.path.join(RUNTIME, "refluxos-home.pid")
STAY_FLAG = os.path.join(RUNTIME, "refluxos-stay-in-steam")
LAUNCH_FLAG = os.path.join(RUNTIME, "refluxos-launching")
APP_FLAG = os.path.join(RUNTIME, "refluxos-home.app")   # exists while a streaming app is open
REQUEST_FILE = os.path.join(RUNTIME, "refluxos-app.request")   # streaming app to open
INPUT_FIFO = os.path.join(RUNTIME, "refluxos-home.input")       # controller input from the filter
GUIDE_FLAG = os.path.expanduser("~/.config/refluxos/guide-button-off")   # on unless this exists
KICK_FILE = os.path.join(RUNTIME, "refluxos-home.kick")    # asks the session to show Home now
TOAST_FILE = os.path.join(RUNTIME, "refluxos-toast")   # a note for Home to show
LEGACY_FLAG = os.path.join(RUNTIME, "refluxos-home.legacy")   # session asked for the old full-screen Home
APPIMAGE = "/usr/share/refluxos/apps/StreamingServiceLauncher.AppImage"

SERVICES = [
    {"name": "YouTube", "logo": "youtube", "color": [255, 48, 64], "app": "youtube", "mode": "keys"},
    {"name": "Netflix", "logo": "netflix", "color": [229, 9, 20], "app": "netflix", "mode": "pointer"},
    {"name": "Prime Video", "logo": "amazon", "color": [26, 152, 255], "app": "amazonPrimeVideo", "mode": "pointer"},
    {"name": "Disney+", "logo": "disneyplus", "color": [30, 200, 210], "app": "disneyPlus", "mode": "pointer"},
    {"name": "Crave", "logo": "crave", "color": [0, 170, 240], "url": "https://www.crave.ca/", "mode": "pointer"},
    {"name": "Twitch", "logo": "twitch", "color": [145, 70, 255], "url": "https://www.twitch.tv/", "mode": "pointer"},
    {"name": "Spotify", "logo": "spotify", "color": [30, 215, 96], "app": "spotify", "mode": "pointer"},
]


def load_services(everything=False):
    """The streaming tiles. ~/.config/refluxos/home.json can replace the list
    ("services") and holds the names of the ones switched off ("hidden")."""
    config = panels.load_config()
    services = config.get("services")
    if isinstance(services, list) and services:
        services = [s for s in services if isinstance(s, dict) and s.get("name")]
    else:
        services = SERVICES
    hidden = config.get("hidden")
    if everything or not isinstance(hidden, list):
        return services
    return [s for s in services if s["name"] not in hidden] or services[:1]


def load_logo(name, builtin, size):
    """A tile picture: the user's own from ~/.config/refluxos/logos, or a built-in icon."""
    paths = [os.path.expanduser("~/.config/refluxos/logos/%s.png" % name)]
    if builtin:
        paths.append(os.path.join(HERE, "logos", builtin + ".png"))
    for path in paths:
        if os.path.isfile(path):
            try:
                image = pygame.image.load(path).convert_alpha()
                w, h = image.get_size()
                scale = min(size[0] / w, size[1] / h)
                return pygame.transform.smoothscale(image, (max(1, int(w * scale)), max(1, int(h * scale))))
            except pygame.error:
                pass
    return None


# The picture in front of each kind of row in the panels.
ROW_ICONS = {
    "volume": "volume", "output": "tv", "wifi": "wifi", "bluetooth": "bluetooth", "sounds": "music",
    "apps": "apps", "look": "palette", "limits": "hourglass", "shots": "camera", "pins": "lock",
    "pin": "lock", "steam": "sliders", "net": "wifi", "dev": "gamepad", "new": "bluetooth",
    "scan": "search", "power": "power", "app": "tv", "theme": "palette", "layout": "layout",
    "background": "image", "default": "image", "picture": "image", "achievement": "trophy",
    "friend": "profile", "friendslist": "external", "game": "downloads", "limit": "hourglass",
    "extra": "clock", "suspend": "sleep", "reboot": "restart", "poweroff": "power",
    "system": "gauge", "storage": "disk", "controllers": "gamepad", "idle": "clock",
    "phone": "external", "backup": "update", "disk": "disk", "sized": "gamepad",
    "rumble": "gamepad", "deadzone": "gamepad", "test": "gamepad", "saver": "clock",
    "autosleep": "sleep", "save": "downloads", "restore": "restart", "newcode": "lock",
    "folder": "apps", "video": "play", "song": "music",
    "stats": "trophy", "allowed": "lock", "news": "check", "stream": "tv", "search": "search",
    "sort": "sliders", "view": "apps", "collection": "apps", "newcollection": "apps",
    "hide": "close", "calendar": "calendar", "lock": "lock", "night": "update", "store": "store",
    "retro": "gamepad", "check": "check", "wait": "clock",
}


class Tile:
    def __init__(self, kind, name, size, **data):
        self.kind, self.name, self.size, self.data = kind, name, size, data
        self.surface = None


class Home:
    def __init__(self, screen):
        self.screen = screen
        self.canvas = pygame.Surface((W, H))
        font_dir = os.path.join(HERE, "fonts")
        regular = os.path.join(font_dir, "Inter-Regular.otf")
        bold = os.path.join(font_dir, "Inter-SemiBold.otf")
        if not os.path.isfile(regular):
            regular = bold = pygame.font.match_font("inter,notosans,cantarell,dejavusans")
        self.f_small = pygame.font.Font(regular, 24)
        self.f_label = pygame.font.Font(bold, 28)
        self.f_tile = pygame.font.Font(bold, 34)
        self.f_title = pygame.font.Font(bold, 40)
        self.f_big = pygame.font.Font(bold, 56)
        self.f_hero = pygame.font.Font(bold, 76)
        apply_theme()
        self.background = self.make_background()
        self.pages = {}         # artwork, logo, colours and facts per game or app
        self.page_wanted = None
        self.page_event = threading.Event()
        self.shown = (None, None)      # the backdrop on screen and the one before it
        self.shown_at = 0
        self.logo = None
        try:
            logo = pygame.image.load("/usr/share/pixmaps/refluxos-logo.png").convert_alpha()
            self.logo = pygame.transform.smoothscale(logo, (60, 60))
        except (pygame.error, FileNotFoundError):
            pass
        self.controllers = {}
        self.rows = []
        self.row = 0
        self.row_before = 0
        self.crossing = False    # one backdrop is fading into the next
        self.page_new = False
        self.cols = [0, 0, 0]
        self.scroll = [0.0, 0.0, 0.0]
        self.focus_anim = 1.0
        self.dialog = None      # (title, action)
        self.panel = None       # an open Update or Settings panel
        self.panel_tick = 0
        self.status = None      # (read at, network and battery state)
        self.viewer_cache = (None, None)   # the screenshot on screen
        self.launch = None      # the game being started: its big artwork fills the screen
        self.toast = None       # (text, until): a short note in the corner
        self.toast_checked = 0
        self.fading = False
        self.panel_seen = None
        self.panel_opened = 0   # when the open panel appeared, for its fade-in
        self.sounds = {}
        self.load_sounds()
        self.focus_watch = None
        self.message = None     # (text, until)
        self.quit_at = None
        self.last_axis_move = 0
        self.overlay = False     # drawn on top of Steam, input comes through INPUT_FIFO
        self.fifo = None
        self.last_input = time.time()
        self.saver = False        # the screensaver is showing
        self.input_noted = 0
        self.idle = more.idle_settings()
        self.idle_read = 0
        self.leave_app = False   # set by SIGUSR1 (Back to Home in the Xbox-button menu)
        signal.signal(signal.SIGUSR1, lambda *_: setattr(self, "leave_app", True))
        self.sleep_asked = False  # set by SIGUSR2 (Sleep in the Xbox-button menu)
        self.sleeping = None      # when the sleep animation started
        self.sleep_frames = None
        signal.signal(signal.SIGUSR2, lambda *_: setattr(self, "sleep_asked", True))
        self.not_installed = []   # owned games that can be downloaded, found in the background
        self.refresh_soon = None  # when to read the game list again (after an install or uninstall)
        self.build_rows()
        self.art_ready = []
        threading.Thread(target=self.load_pages, daemon=True).start()
        threading.Thread(target=self.find_not_installed, daemon=True).start()
        threading.Thread(target=self.fetch_missing_art, daemon=True).start()

    # ---- content ---------------------------------------------------------

    def build_rows(self):
        layout = theme.layout()
        cover = {"gamesonly": (300, 450), "watch": (170, 255)}.get(layout, (200, 300))
        if os.environ.get("REFLUXOS_HOME_FAKE"):
            # Made-up games, with artwork from branding/make-sample-art.py.
            samples = os.environ.get("REFLUXOS_HOME_ART")
            found = [{"appid": str(i), "name": n,
                      "art": "%s/%d.cover.png" % (samples, i) if samples else None} for i, n in enumerate(
                ["Ember Peaks", "Neon Drift", "Deep Tide", "Starfall",
                 "Pinewood", "Dune Runner", "Frostline"])]
        else:
            found = steamdata.installed_games()
            try:
                # Non-Steam games sit between the others, by when they were last played.
                found = sorted(found + steamdata.shortcut_games(),
                               key=lambda g: (-g.get("last", 0), g["name"].lower()))
            except Exception:
                pass
        pinned = self.pinned = panels.favourites()
        found.sort(key=lambda g: g["appid"] not in pinned)      # favourites first, order kept
        self.every_game = found                 # also the hidden and the not allowed ones
        found = extras.visible(found)
        self.all_games = found
        self.cover = cover
        games = []
        # The game played last comes first, as a big "Continue playing" tile.
        recent = max(found, key=lambda g: g.get("last", 0), default=None)
        if os.environ.get("REFLUXOS_HOME_FAKE") and found:
            recent = found[0]
        elif recent and not recent.get("last"):
            recent = None
        if recent:
            tile = self.game_tile(recent)
            tile.size = (int(cover[1] * 16 / 9), cover[1])
            tile.data["wide"] = True
            samples = os.environ.get("REFLUXOS_HOME_ART")
            tile.data["art"] = "%s/%s.hero.png" % (samples, recent["appid"]) if samples \
                else steamdata.find_big_art(recent["appid"], "hero")
            games.append(tile)
        games += [self.game_tile(g) for g in found if g is not recent][:14]
        games.append(Tile("library", "All games", cover))
        # Steam's own library stays one step away (Settings > More settings, or
        # "Open in Steam" on a game's page), so Steam's screens show as little as possible.
        if panels.load_config().get("steam_tile") is True:
            games.append(Tile("steam", "Steam Library", cover))
        wide = (300, 169) if layout == "watch" else (231, 130)
        watch = [Tile("service", s["name"], wide, service=s) for s in load_services()]
        small = (DOCK, DOCK)
        system = [Tile("panel", "Store", small, icon="store", panel="store",
                       about="Find new games"),
                  Tile("panel", "Downloads", small, icon="downloads", panel="downloads",
                       about="Games being downloaded or updated"),
                  Tile("panel", "Friends", small, icon="friends", panel="friends",
                       about="See who is online"),
                  Tile("panel", "My media", small, icon="play", panel="media",
                       about="Your own videos and music, also from a USB stick"),
                  Tile("panel", "Settings", small, icon="settings", panel="settings",
                       about="Sound, Wi-Fi, controllers, colours and more"),
                  Tile("panel", "Update", small, icon="update", panel="update",
                       about="Get the newest RefluxOS"),
                  Tile("panel", "Power", small, icon="power", panel="power",
                       about="Sleep, restart or shut down")]
        if extras.restricted():
            system = system[1:]                 # no store for a profile with picked games
        if len(profiles.accounts()) > 1 or os.environ.get("REFLUXOS_HOME_FAKE"):
            system.insert(5, Tile("panel", "Switch profile", small, icon="profile", panel="profile",
                                  about="Let someone else play"))
        if layout == "watch":
            self.rows = [("Watch", 430, watch), ("Games", 646, games), ("System", DOCK_Y, system)]
        elif layout == "gamesonly":
            self.rows = [("Games", 446, games), ("System", DOCK_Y, system)]
        else:
            self.rows = [("Games", 430, games), ("Watch", 778, watch), ("System", DOCK_Y, system)]
        for _, _, tiles in self.rows:
            for tile in tiles:
                tile.surface = self.render_tile(tile)

    def game_tile(self, g):
        return Tile("game", g["name"], self.cover, appid=g["appid"], art=g["art"],
                    gameid=g.get("gameid"), shortcut=bool(g.get("shortcut")),
                    last=g.get("last", 0), missing=bool(g.get("missing")))

    def find_not_installed(self):
        if os.environ.get("REFLUXOS_HOME_FAKE"):
            self.not_installed = [{"appid": str(900 + i), "name": n, "art": None, "missing": True}
                                  for i, n in enumerate(["Lantern Bay", "Orbit Golf", "Clockwork Kid"])]
            return
        time.sleep(3)          # let Home appear first
        everything = panels.load_config().get("all_downloads") is True
        try:
            # Steam's own list is complete and already carries the ratings.
            games = steamctl.library() if steamctl.wanted() else None
            if games:
                self.not_installed = sorted(
                    [{"appid": g["appid"], "name": g["name"], "art": steamdata.find_art(g["appid"]),
                      "last": 0, "missing": True} for g in games
                     if not g["installed"] and (everything or g["rating"] in steamdata.COMPAT_GOOD)
                     and g["appid"] not in steamdata.NOT_GAMES],
                    key=lambda g: g["name"].lower())
                return
        except Exception:
            pass
        try:
            steamid = next((u["id"] for u in profiles.accounts() if u["current"]), None)
            owned = steamdata.owned_not_installed(steamid, panels.current_account())
            if panels.load_config().get("all_downloads") is True:
                self.not_installed = owned
            else:
                # Only games Steam rates Verified or Playable with a controller.
                steamdata.controller_friendly(
                    owned, progress=lambda games: setattr(self, "not_installed", games))
        except Exception:
            pass

    def service_names(self):
        return [s["name"] for s in load_services(everything=True)]

    def reload(self):
        """Apply changed settings: the background and which tiles are shown."""
        apply_theme()
        self.background = self.make_background()
        self.build_rows()
        self.row = min(self.row, len(self.rows) - 1)
        self.cols = [min(c, len(tiles) - 1) for c, (_, _, tiles) in zip(self.cols, self.rows)] \
            + [0] * (3 - len(self.rows))
        self.scroll = [0.0, 0.0, 0.0]

    def fetch_missing_art(self):
        """Download covers Steam has not cached yet; the main loop swaps them in."""
        for tile in [t for _, _, tiles in self.rows for t in tiles]:
            if tile.kind == "game" and not tile.data.get("art"):
                if tile.data.get("wide"):
                    path = steamdata.download_big_art(tile.data["appid"], "hero")
                else:
                    path = steamdata.download_art(tile.data["appid"])
                if path:
                    self.art_ready.append((tile, path))

    def apply_new_art(self):
        changed = False
        while self.art_ready:
            tile, path = self.art_ready.pop()
            tile.data["art"] = path
            tile.surface = self.render_tile(tile)
            changed = True
        return changed

    def make_background(self):
        bg = pygame.Surface((W, H))
        bg.fill(BG)
        self.own_picture = False
        picture = panels.load_config().get("background")
        if isinstance(picture, str) and os.path.exists(picture):
            # The owner's own picture, filling the screen and dimmed so tiles stay readable.
            try:
                image = pygame.image.load(picture).convert()
                scale = max(W / image.get_width(), H / image.get_height())
                image = pygame.transform.smoothscale(
                    image, (int(image.get_width() * scale) + 1, int(image.get_height() * scale) + 1))
                bg.blit(image, ((W - image.get_width()) // 2, (H - image.get_height()) // 2))
                shade = pygame.Surface((W, H), pygame.SRCALPHA)
                shade.fill((10, 8, 20, 150))
                bg.blit(shade, (0, 0))
                self.own_picture = True
                return bg
            except (pygame.error, OSError):
                bg.fill(BG)
        ui.radial(bg, (250, -80), 1100, PURPLE, 0.26)
        ui.radial(bg, (1750, 1150), 950, PINK, 0.20)
        return bg

    def wrap(self, text, font, width):
        lines, line = [], ""
        for word in text.split():
            trial = (line + " " + word).strip()
            if font.size(trial)[0] <= width or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        if line:
            lines.append(line)
        return lines[:4]

    def render_tile(self, tile):
        surf = self.render_tile_picture(tile)
        if tile.kind == "game" and tile.data.get("missing"):
            # Owned but not on this PC: dimmed, with a label.
            w, h = tile.size
            shade = pygame.Surface((w, h), pygame.SRCALPHA)
            shade.fill((8, 6, 16, 120))
            surf.blit(shade, (0, 0))
            label = self.f_small.render(tile.data.get("strip") or "Not installed", True, WHITE)
            strip = pygame.Surface((w, 44), pygame.SRCALPHA)
            strip.fill((8, 6, 16, 215))
            surf.blit(strip, (0, h - 44))
            surf.blit(label, ((w - label.get_width()) // 2, h - 37))
            surf = round_corners(surf, 18)
        elif tile.kind == "game" and tile.data["appid"] in self.pinned:
            heart = ui.icon("heartfull", 24)
            surf.blit(ui.glass((44, 44), (8, 6, 16), 190, 22), (tile.size[0] - 54, 10))
            if heart:
                surf.blit(heart, (tile.size[0] - 44, 21))
        return surf

    def render_tile_picture(self, tile):
        w, h = tile.size
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        if tile.kind == "game" and tile.data.get("wide"):
            surf.blit(gradient((w, h), lerp(CARD, PURPLE, 0.45), CARD), (0, 0))
            if tile.data.get("art"):
                try:
                    surf.blit(ui.cover(pygame.image.load(tile.data["art"]).convert(), (w, h)), (0, 0))
                except (pygame.error, OSError):
                    pass
            deep = int(h * 0.55)
            shade = pygame.Surface((w, deep), pygame.SRCALPHA)
            for i in range(deep):
                shade.fill((8, 6, 16, int(235 * i / deep)), (0, i, w, 1))
            surf.blit(shade, (0, h - deep))
            surf.blit(self.f_small.render("CONTINUE PLAYING", True, lerp(PINK, WHITE, 0.45)), (26, h - 100))
            surf.blit(self.f_tile.render(ui.fit(tile.name, self.f_tile, w - 52), True, WHITE), (26, h - 68))
            return round_corners(surf, 18)
        if tile.kind == "library":
            surf.blit(gradient((w, h), lerp(CARD, PINK, 0.35), CARD, vertical=True), (0, 0))
            picture = ui.icon("apps", 84)
            if picture:
                surf.blit(picture, ((w - 84) // 2, h // 2 - 70))
            text = self.f_label.render("All games", True, WHITE)
            surf.blit(text, ((w - text.get_width()) // 2, h // 2 + 34))
            return round_corners(surf, 18)
        if tile.kind == "game" and tile.data.get("art"):
            try:
                art = pygame.image.load(tile.data["art"]).convert()
                aw, ah = art.get_size()
                scale = max(w / aw, h / ah)
                art = pygame.transform.smoothscale(art, (int(aw * scale) + 1, int(ah * scale) + 1))
                surf.blit(art, ((w - art.get_width()) // 2, (h - art.get_height()) // 2))
                return round_corners(surf, 18)
            except pygame.error:
                pass
        if tile.kind == "steam":
            surf.blit(gradient((w, h), PURPLE, PINK, vertical=True), (0, 0))
            big = load_logo("Steam Library", "steam", (140, 140))
            if big:
                surf.blit(big, ((w - big.get_width()) // 2, (h - big.get_height()) // 2))
            else:
                for i, line in enumerate(("Steam", "Library")):
                    text = self.f_tile.render(line, True, WHITE)
                    surf.blit(text, ((w - text.get_width()) // 2, 125 + i * 42))
        elif tile.kind == "game":
            surf.blit(gradient((w, h), lerp(CARD, PURPLE, 0.28), CARD, vertical=True), (0, 0))
            lines = self.wrap(tile.name, self.f_label, w - 36)
            y = (h - len(lines) * 36) // 2
            for i, line in enumerate(lines):
                text = self.f_label.render(line, True, WHITE)
                surf.blit(text, ((w - text.get_width()) // 2, y + i * 36))
        elif tile.kind == "service":
            color = tuple(tile.data["service"].get("color", PINK))[:3]
            surf.blit(gradient((w, h), lerp(CARD, color, 0.72), lerp(CARD, color, 0.30), vertical=True), (0, 0))
            logo = load_logo(tile.name, tile.data["service"].get("logo"), (w * 0.62, h * 0.52))
            if logo:
                surf.blit(logo, ((w - logo.get_width()) // 2, (h - logo.get_height()) // 2))
            else:
                text = self.f_label.render(ui.fit(tile.name, self.f_label, w - 24), True, WHITE)
                surf.blit(text, ((w - text.get_width()) // 2, (h - text.get_height()) // 2))
        return round_corners(surf, 18)

    # ---- drawing ---------------------------------------------------------

    def draw_saver(self):
        """A dim logo and the time, drifting slowly so nothing burns into the TV."""
        c = self.canvas
        c.fill((0, 0, 0))
        now = time.time()
        clock = self.f_big.render(time.strftime("%H:%M"), True, (150, 140, 170))
        logo = ui.keep("saverlogo", self.saver_logo)
        width = max(clock.get_width(), logo.get_width() if logo else 0)
        height = clock.get_height() + (logo.get_height() + 30 if logo else 0)
        # Two slow sine waves with unrelated periods wander over the whole screen.
        x = (W - width - 160) * (0.5 + 0.5 * math.sin(now / 37.0)) + 80
        y = (H - height - 160) * (0.5 + 0.5 * math.sin(now / 23.0 + 1.3)) + 80
        if logo:
            c.blit(logo, (int(x + (width - logo.get_width()) / 2), int(y)))
            y += logo.get_height() + 30
        c.blit(clock, (int(x + (width - clock.get_width()) / 2), int(y)))

    def saver_logo(self):
        try:
            logo = pygame.image.load("/usr/share/pixmaps/refluxos-logo.png").convert_alpha()
        except (pygame.error, OSError):
            return None
        scale = 150.0 / logo.get_height()
        logo = pygame.transform.smoothscale(logo, (int(logo.get_width() * scale), 150))
        logo.set_alpha(150)
        return logo

    def wake(self, now):
        """Note that someone pressed something. True when that only ended the screensaver."""
        self.last_input = now
        if now - self.input_noted > 20:
            # Tells the automatic update that someone is here (it then leaves the PC alone).
            self.input_noted = now
            try:
                with open("/run/refluxos/last-input", "w"):
                    pass
            except OSError:
                pass
        if self.saver:
            self.saver = False
            return True
        return False

    def idle_tick(self, now):
        """Start the screensaver or sleep when nobody touched anything. True to redraw."""
        if self.sleeping or self.launch:
            self.last_input = now
            self.saver = False
            return False
        if now - self.idle_read > 20:
            self.idle_read = now
            self.idle = more.idle_settings()
        saver, sleep = self.idle
        quiet = now - self.last_input
        if sleep and quiet > sleep * 60:
            self.saver = False
            self.last_input = now
            self.start_sleep()
            return True
        if saver and quiet > saver * 60:
            self.saver = True
        return self.saver

    def take_typed(self):
        """Text typed on a phone goes into the keyboard that is open. True to redraw."""
        try:
            with open(more.TYPED_FILE, encoding="utf-8") as f:
                text = f.read(300)
            os.remove(more.TYPED_FILE)
        except (OSError, ValueError):
            return False
        if not getattr(self.panel, "keyboard", False):
            return False
        text = "".join(ch for ch in text if ch.isprintable())
        if self.panel.digits:
            text = "".join(ch for ch in text if ch.isdigit())
        self.panel.text += text
        return bool(text)

    def draw(self):
        c = self.canvas
        if self.sleeping or self.launch or self.saver:
            if self.sleeping:
                self.draw_sleep()
            elif self.saver:
                self.draw_saver()
            else:
                self.draw_launch()
            if self.screen.get_size() == (W, H):
                self.screen.blit(c, (0, 0))
            else:
                pygame.transform.smoothscale(c, self.screen.get_size(), self.screen)
            pygame.display.flip()
            return
        self.draw_backdrop()
        if not (self.panel and getattr(self.panel, "game_page", False)):
            self.draw_home()

        if self.panel:
            age = time.time() - self.panel_opened
            if age < 0.18:
                # A new panel fades in and rises a little.
                below = c.copy()
                self.draw_panel()
                sheet = not any(getattr(self.panel, kind, False) for kind in
                                ("profile_picker", "viewer", "game_page", "library", "keyboard"))
                above = c.copy()
                c.blit(below, (0, 0))
                above.set_alpha(int(255 * age / 0.18))
                away = int((1 - age / 0.18) ** 2 * 90)
                if sheet:          # slides in from the right edge
                    c.blit(above, (W - SHEET + away, 0), (W - SHEET, 0, SHEET, H))
                else:
                    c.blit(above, (0, 0))
                self.fading = True
            else:
                self.draw_panel()
                self.fading = False
        elif self.dialog:
            self.draw_overlay(self.dialog[0], "A  Yes        B  No")
        elif self.message:
            self.draw_overlay(self.message[0], "")
        if self.toast:
            self.draw_toast()

        if self.screen.get_size() == (W, H):
            self.screen.blit(c, (0, 0))
        else:
            pygame.transform.smoothscale(c, self.screen.get_size(), self.screen)
        pygame.display.flip()

    def read_status(self):
        """Network and controller battery, read again at most every 20 seconds."""
        now = time.time()
        if self.status and now - self.status[0] < 20:
            return self.status[1]
        if os.environ.get("REFLUXOS_HOME_FAKE"):
            status = {"net": ("wifi", 72), "batteries": [85, 20]}
        else:
            status = {"net": None, "batteries": []}
            # Any real network card that is up counts. Wi-Fi strength comes from
            # the kernel's old list when the driver fills it, else full bars.
            quality = {}
            try:
                with open("/proc/net/wireless") as f:
                    for line in f.read().splitlines()[2:]:
                        parts = line.split()
                        quality[parts[0].rstrip(":")] = int(min(100, float(parts[2].rstrip(".")) / 70 * 100))
            except (OSError, ValueError, IndexError):
                pass
            for card in sorted(glob.glob("/sys/class/net/*")):
                name = os.path.basename(card)
                if name == "lo" or not os.path.exists(card + "/device"):
                    continue
                try:
                    with open(card + "/operstate") as f:
                        state = f.read().strip()
                    with open(card + "/carrier") as f:
                        carrier = f.read().strip() == "1"
                except OSError:
                    continue
                if state != "up" and not (state == "unknown" and carrier):
                    continue
                if os.path.exists(card + "/wireless") or os.path.exists(card + "/phy80211"):
                    status["net"] = ("wifi", quality.get(name, 100))
                else:
                    status["net"] = ("wired", 100)
                    break
            levels = {"critical": 5, "low": 20, "normal": 60, "high": 85, "full": 100}
            for supply in sorted(glob.glob("/sys/class/power_supply/*")):
                try:
                    with open(supply + "/scope") as f:
                        if f.read().strip() != "Device":
                            continue
                    try:
                        with open(supply + "/capacity") as f:
                            status["batteries"].append(int(f.read().strip()))
                    except (OSError, ValueError):
                        with open(supply + "/capacity_level") as f:
                            level = levels.get(f.read().strip().lower())
                        if level:
                            status["batteries"].append(level)
                except OSError:
                    continue
        self.status = (now, status)
        return status

    def draw_status(self, right, middle):
        """Small network and controller battery signs, drawn leftwards from `right`."""
        c = self.canvas
        status = self.read_status()
        x = right
        for level in reversed(status["batteries"][:4]):
            # A battery outline with a fill, and a little controller dot before it.
            body = pygame.Rect(x - 46, middle - 11, 42, 22)
            pygame.draw.rect(c, MUTED, body, width=2, border_radius=5)
            pygame.draw.rect(c, MUTED, (body.right, middle - 5, 4, 10), border_radius=2)
            fill = max(4, int((body.w - 8) * level / 100))
            color = (240, 90, 90) if level <= 20 else WHITE
            pygame.draw.rect(c, color, (body.x + 4, body.y + 4, fill, body.h - 8), border_radius=2)
            pad = pygame.Rect(body.x - 40, middle - 9, 30, 18)
            pygame.draw.rect(c, MUTED, pad, border_radius=8)
            x = pad.x - 28
        net = status["net"]
        if net and net[0] == "wifi":
            bars = 1 + (net[1] > 30) + (net[1] > 55) + (net[1] > 75)
            for i in range(4):
                height = 7 + i * 6
                pygame.draw.rect(c, WHITE if i < bars else (70, 64, 96),
                                 (x - 34 + i * 9, middle + 12 - height, 6, height), border_radius=2)
        elif net:
            pygame.draw.rect(c, WHITE, (x - 30, middle - 10, 24, 16), width=2, border_radius=3)
            pygame.draw.rect(c, WHITE, (x - 22, middle + 6, 8, 6))
        else:
            text = self.f_small.render("No internet", True, (240, 90, 90))
            c.blit(text, (x - text.get_width(), middle - text.get_height() // 2))

    def draw_tile(self, tile, x, y, focused):
        c = self.canvas
        w, h = tile.size
        if not focused:
            c.blit(tile.surface, (x, y))
            return
        grow = 1 + min(0.06, 16 / w) * self.focus_anim      # wide tiles stay off their neighbours
        nw, nh = int(w * grow), int(h * grow)
        nx, ny = int(x - (nw - w) / 2), int(y - (nh - h) / 2)
        c.blit(ui.glow((w, h), lerp(PURPLE, PINK, 0.4)), (x - 60, y - 60))
        c.blit(pygame.transform.smoothscale(tile.surface, (nw, nh)), (nx, ny))
        edge = 10       # the frame floats a little outside the picture
        c.blit(ui.ring((nw + edge * 2, nh + edge * 2), PURPLE, PINK, 28), (nx - edge, ny - edge))

    # ---- artwork behind the screen ---------------------------------------

    def focused_tile(self):
        return self.rows[self.row][2][self.cols[self.row]]

    def page_key(self, tile):
        """What the artwork of this tile is kept under, or None when it has none."""
        if tile.kind == "game":
            return ("game", tile.data["appid"], BG)
        if tile.kind == "service":
            return ("service", tile.name, BG)
        return None

    def page(self, tile):
        """Artwork, logo, colours and facts of a tile. None until they are loaded;
        asking for them starts the loading."""
        key = self.page_key(tile)
        if key is None:
            return None
        page = self.pages.get(key)
        if page is None and (self.page_wanted is None or self.page_wanted[0] != key):
            self.page_wanted = (key, tile)
            self.page_event.set()
        return page

    def load_pages(self):
        """Loads the artwork of the tile in focus, away from the drawing."""
        while True:
            self.page_event.wait()
            self.page_event.clear()
            time.sleep(0.12)            # skip the tiles that are only passed by
            wanted = self.page_wanted
            if wanted is None or wanted[0] in self.pages:
                continue
            try:
                page = self.make_page(*wanted)
            except Exception as err:
                print("refluxos-home: no artwork page (%s)" % err, flush=True)
                page = {"backdrop": None, "logo": None, "small_logo": None, "accent": None, "facts": []}
            self.store_page(wanted[0], page)

    def store_page(self, key, page):
        pages = dict(self.pages)
        pages[key] = page
        # Each picture takes 8 MB, so only the last few stay.
        for old in list(pages)[:-4]:
            del pages[old]
        self.pages = pages
        self.page_new = True

    def make_page(self, key, tile):
        page = {"backdrop": None, "logo": None, "small_logo": None, "accent": None, "facts": []}
        bg = key[2]
        if tile.kind == "service":
            color = tuple(tile.data["service"].get("color", PINK))[:3]
            picture = pygame.Surface((W, H))
            picture.fill(bg)
            ui.radial(picture, (1450, 60), 1150, color, 0.50)
            page["backdrop"] = picture
            return page
        appid = tile.data["appid"]
        samples = os.environ.get("REFLUXOS_HOME_ART")
        if os.environ.get("REFLUXOS_HOME_FAKE"):
            page["facts"] = ["Last played yesterday", "12.5 hours played"]
        elif not tile.data.get("missing"):
            if tile.data.get("shortcut"):
                stats = {"minutes": -1, "last": tile.data.get("last", 0)}
            else:
                stats = steamdata.game_stats(appid)
            page["facts"] = [text for text in (panels.last_played(stats["last"]),
                                               panels.time_played(stats["minutes"])) if text]
        for kind in ("hero", "logo"):
            if os.environ.get("REFLUXOS_HOME_FAKE"):
                path = "%s/%s.%s.png" % (samples, appid, kind) if samples else None
            else:
                path = steamdata.find_big_art(appid, kind) or steamdata.download_big_art(appid, kind)
            if not path:
                continue
            try:
                image = pygame.image.load(path)
            except (pygame.error, OSError):
                continue
            if kind == "hero":
                image = image.convert(24)
                page["accent"] = ui.accent_of(image)
                page["backdrop"] = ui.backdrop(image, (W, H), bg).convert()
            else:
                image = image.convert_alpha()
                for name, width, height in (("logo", 620, 230), ("small_logo", 440, 150)):
                    scale = min(width / image.get_width(), height / image.get_height())
                    page[name] = pygame.transform.smoothscale(
                        image, (max(1, int(image.get_width() * scale)), max(1, int(image.get_height() * scale))))
        return page

    def draw_backdrop(self):
        """The artwork of the tile in focus; a new one fades in over the last."""
        game_page = self.panel is not None and getattr(self.panel, "game_page", False)
        tile = self.panel.tile if game_page else self.focused_tile()
        picture = self.background
        if self.own_picture and not game_page:
            pass                        # the owner's own background stays
        elif self.page_key(tile) is not None:
            page = self.page(tile)
            if page is None:
                picture = self.shown[0] or self.background     # keep the last one while loading
            else:
                picture = page["backdrop"] or self.background
        elif tile.kind not in ("library", "steam"):
            picture = self.shown[0] or self.background         # the icons keep what was there
        now = time.time()
        if picture is not self.shown[0]:
            self.shown = (picture, self.shown[0])
            self.shown_at = now if self.shown[1] else 0
        age = now - self.shown_at
        before = self.shown[1]
        if before is not None and age < 0.3:
            self.canvas.blit(before, (0, 0))
            picture.set_alpha(int(255 * age / 0.3))
            self.canvas.blit(picture, (0, 0))
            picture.set_alpha(None)
            self.crossing = True
        else:
            self.canvas.blit(picture, (0, 0))
            self.shown = (picture, None)
            self.crossing = False

    def draw_home(self):
        c = self.canvas
        x = MARGIN
        if self.logo:
            c.blit(self.logo, (x, 40))
            x += 76
        name = self.f_title.render("Reflux", True, WHITE)
        c.blit(name, (x, 46))
        c.blit(self.f_title.render("OS", True, PINK), (x + name.get_width(), 46))
        clock = self.f_title.render(time.strftime("%-I:%M %p"), True, WHITE)
        c.blit(clock, (W - MARGIN - clock.get_width(), 46))
        self.draw_status(W - MARGIN - clock.get_width() - 40, 46 + clock.get_height() // 2)

        self.draw_about(self.focused_tile())
        for r, (label, y, tiles) in enumerate(self.rows):
            if label == "System":
                self.draw_dock(tiles, y, r == self.row)
                continue
            active = r == self.row
            tx = MARGIN - self.scroll[r]
            late = None
            for i, tile in enumerate(tiles):
                w, h = tile.size
                if tx + w > -50 and tx < W + 50:
                    if active and i == self.cols[r]:
                        late = (tile, tx, y)        # on top of its neighbours
                    else:
                        self.draw_tile(tile, tx, y, False)
                tx += w + GAP
            if late:
                self.draw_tile(late[0], late[1], late[2], True)
        help_text = {"game": "A  Play        X  Details", "service": "A  Watch"}.get(
            self.focused_tile().kind, "A  Open")
        if self.focused_tile().kind == "game" and self.focused_tile().data.get("missing"):
            help_text = "X  Details"
        if self.row != len(self.rows) - 1:
            help_text += "        M  Menu"
        ui.hint(c, help_text, self.f_small, W - MARGIN, DOCK_Y + DOCK // 2, right=True)

    def draw_about(self, tile):
        """Name and facts of the tile in focus, above the rows."""
        c = self.canvas
        bottom = 388
        facts, logo = [], None
        if tile.kind == "game":
            page = self.pages.get(self.page_key(tile))
            if page:
                facts, logo = page["facts"], page["small_logo"]
        elif tile.kind == "service":
            facts = ["Hold View + Menu to come back to RefluxOS"]
        elif tile.kind == "library":
            facts = ["%d installed" % len(self.all_games)]
            if self.not_installed:
                facts.append("%d more to download" % len(self.not_installed))
        elif tile.data.get("about"):
            facts = [tile.data["about"]]
        line = self.f_label.render("   ·   ".join(facts) or " ", True, SOFT)
        c.blit(line, (MARGIN, bottom - line.get_height()))
        y = bottom - line.get_height() - 18
        if logo:
            y -= logo.get_height()
            c.blit(logo, (MARGIN, y))
        else:
            name = self.f_hero.render(ui.fit(tile.name, self.f_hero, 1300), True, WHITE)
            y -= name.get_height()
            c.blit(name, (MARGIN - 3, y))

    def draw_pill(self, rect, picture, label, focused, a=None, b=None, radius=None, reveal=1.0):
        """A button with an icon. In focus it is filled and shows its label."""
        c = self.canvas
        radius = rect.h // 2 if radius is None else radius
        a, b = a or PURPLE, b or PINK
        if focused:
            c.blit(ui.glow(rect.size, lerp(a, b, 0.5), 48, 130), (rect.x - 48, rect.y - 48))
            c.blit(ui.bar(rect.size, a, b, radius), rect)
        else:
            c.blit(ui.glass(rect.size, lerp(CARD, WHITE, 0.10), 205, radius), rect)
        size = int(rect.h * 0.46)
        image = ui.icon(picture, size, WHITE if focused else SOFT)
        x = rect.x + (rect.h - size) // 2
        if image:
            c.blit(image, (x, rect.centery - size // 2))
        if label and rect.w > rect.h + 30:
            font = self.f_tile if rect.h > 90 else self.f_label
            text = font.render(label, True, WHITE if focused else SOFT)
            clip = c.get_clip()
            c.set_clip(rect.inflate(-20, 0).clip(clip))
            c.blit(text, (x + size + int(rect.h * 0.22), rect.centery - text.get_height() // 2))
            c.set_clip(clip)

    def pill_width(self, high, label, reveal=1.0):
        font = self.f_tile if high > 90 else self.f_label
        size = int(high * 0.46)
        full = (high - size) // 2 + size + int(high * 0.22) + font.size(label)[0] + int(high * 0.42)
        return int(high + (max(high, full) - high) * reveal)

    def draw_dock(self, tiles, y, active):
        x = MARGIN
        for i, tile in enumerate(tiles):
            focused = active and i == self.cols[len(self.rows) - 1]
            wide = self.pill_width(DOCK, tile.name, self.focus_anim) if focused else DOCK
            self.draw_pill(pygame.Rect(x, y, wide, DOCK), tile.data["icon"],
                           tile.name if focused else "", focused)
            x += wide + 18

    def draw_keyboard(self):
        panel = self.panel
        rows = panel.key_rows()
        box = pygame.Rect(0, 0, 1240, 330 + 92 * len(rows))
        box.center = (W // 2, H // 2)
        pygame.draw.rect(self.canvas, lerp(BG, CARD, 0.7), box, border_radius=32)
        self.canvas.blit(self.f_label.render(panel.title, True, SOFT), (box.x + 56, box.y + 36))
        field = pygame.Rect(box.x + 56, box.y + 96, box.w - 112, 84)
        pygame.draw.rect(self.canvas, lerp(BG, (0, 0, 0), 0.35), field, border_radius=18)
        shown = panel.shown() + "|"
        text = self.f_tile.render(shown, True, WHITE)
        self.canvas.blit(text, (field.x + 24, field.centery - text.get_height() // 2))
        y = field.bottom + 36
        for r, keys in enumerate(rows):
            last = r == len(rows) - 1
            if panel.digits:
                widths = [180] * len(keys)
            else:
                widths = [150, 150, 380, 180, 180] if last else [100] * len(keys)
            x = box.centerx - (sum(widths) + 12 * (len(keys) - 1)) // 2
            for c, key in enumerate(keys):
                cell = pygame.Rect(x, y + r * 92, widths[c], 78)
                if r == panel.row and c == panel.col:
                    self.canvas.blit(ui.bar(cell.size, PURPLE, PINK, 16), cell)
                else:
                    pygame.draw.rect(self.canvas, lerp(CARD, WHITE, 0.08), cell, border_radius=16)
                label = (self.f_label if len(key) > 1 else self.f_tile).render(key, True, WHITE)
                self.canvas.blit(label, (cell.centerx - label.get_width() // 2,
                                         cell.centery - label.get_height() // 2))
                x += widths[c] + 12
        ui.hint(self.canvas, panel.hint, self.f_small, box.x + 56, box.bottom - 46)

    def draw_profiles(self):
        """Who's playing? One round picture and name per Steam account."""
        panel = self.panel
        self.canvas.blit(self.background, (0, 0))
        title = self.f_big.render(panel.title, True, WHITE)
        self.canvas.blit(title, (W // 2 - title.get_width() // 2, 190))
        users = panel.users[:6]
        size, gap = 220, 70
        x = W // 2 - (len(users) * size + (len(users) - 1) * gap) // 2
        y = 400
        for i, user in enumerate(users):
            focused = i == panel.focus
            if focused:
                ring = round_corners(gradient((size + 20, size + 20), PURPLE, PINK), (size + 20) // 2)
                self.canvas.blit(ring, (x - 10, y - 10))
            face = None
            if user["avatar"]:
                try:
                    face = pygame.transform.smoothscale(
                        pygame.image.load(user["avatar"]).convert_alpha(), (size, size))
                except (pygame.error, OSError):
                    face = None
            if face is None:
                face = gradient((size, size), lerp(BG, PURPLE, 0.55), lerp(BG, PINK, 0.55))
                letter = self.f_big.render(user["name"][:1].upper(), True, WHITE)
                face.blit(letter, (size // 2 - letter.get_width() // 2,
                                   size // 2 - letter.get_height() // 2))
            self.canvas.blit(round_corners(face, size // 2), (x, y))
            name = self.f_tile.render(user["name"][:14], True, WHITE if focused else MUTED)
            self.canvas.blit(name, (x + size // 2 - name.get_width() // 2, y + size + 36))
            if profiles.has_pin(user["id"]):
                lock = self.f_small.render("PIN", True, MUTED)
                self.canvas.blit(lock, (x + size // 2 - lock.get_width() // 2, y + size + 88))
            x += size + gap
        if panel.note:
            note = self.f_label.render(panel.note, True, (240, 90, 90))
            self.canvas.blit(note, (W // 2 - note.get_width() // 2, 310))
        ui.hint(self.canvas, panel.hint, self.f_small,
                (W - ui.hint_size(panel.hint, self.f_small)) // 2, H - 104)

    def draw_viewer(self):
        """A full-screen picture from the screenshots gallery."""
        panel = self.panel
        self.canvas.fill((0, 0, 0))
        path = panel.current()
        if path != self.viewer_cache[0]:
            image = None
            try:
                image = pygame.image.load(path).convert()
                scale = min(W / image.get_width(), H / image.get_height())
                image = pygame.transform.smoothscale(
                    image, (int(image.get_width() * scale), int(image.get_height() * scale)))
            except (pygame.error, OSError, TypeError):
                image = None
            self.viewer_cache = (path, image)
        image = self.viewer_cache[1]
        if image:
            self.canvas.blit(image, ((W - image.get_width()) // 2, (H - image.get_height()) // 2))
        else:
            text = self.f_title.render("No screenshots yet", True, MUTED)
            self.canvas.blit(text, (W // 2 - text.get_width() // 2, H // 2 - 30))
        label = self.f_small.render(panel.hint, True, WHITE)
        bar = pygame.Surface((label.get_width() + 48, 52), pygame.SRCALPHA)
        bar.fill((0, 0, 0, 170))
        self.canvas.blit(bar, (W // 2 - bar.get_width() // 2, H - 84))
        self.canvas.blit(label, (W // 2 - label.get_width() // 2, H - 84 + 12))

    def draw_panel(self):
        if getattr(self.panel, "profile_picker", False):
            self.draw_profiles()
            return
        if getattr(self.panel, "viewer", False):
            self.draw_viewer()
            return
        if getattr(self.panel, "game_page", False):
            self.draw_game_page()
            return
        if getattr(self.panel, "library", False):
            self.draw_library()
            return
        c = self.canvas
        keyboard = getattr(self.panel, "keyboard", False)
        c.blit(ui.glass((W, H), (8, 6, 16), 225 if keyboard else 150, 0), (0, 0))
        if keyboard:
            self.draw_keyboard()
            return
        # Everything else is a sheet along the right side, with Home still in view.
        lines, hint = self.panel.lines()
        left = W - SHEET
        pygame.draw.rect(c, lerp(BG, CARD, 0.55), (left, 0, SHEET, H))
        c.blit(ui.keep(("edge", PURPLE, PINK), lambda: gradient((4, H), PURPLE, PINK, vertical=True)), (left, 0))
        x = left + 64
        title = self.panel.title
        font = self.f_big if self.f_big.size(title)[0] <= SHEET - 128 else self.f_tile
        text = font.render(ui.fit(title, font, SHEET - 128), True, WHITE)
        c.blit(text, (x, 98 - text.get_height() // 2))
        y = 176
        ty = y + 14
        step = min(86, (H - y - 100) // max(1, len(lines)))      # long lists get tighter rows
        for i, line in enumerate(lines):
            if isinstance(line, tuple):          # a settings row: (kind, name, value)
                row = pygame.Rect(left + 40, y + i * step, SHEET - 80, step - 10)
                focused = i == self.panel.focus
                if focused:
                    c.blit(ui.bar(row.size, PURPLE, PINK, 20), row)
                nx = row.x + 28
                kind = "lock" if line[2] == "Locked" else ROW_ICONS.get(line[0])
                image = ui.icon(kind, 34, WHITE if focused else MUTED) if kind else None
                if image:
                    c.blit(image, (nx, row.centery - 17))
                    nx += 58
                value = self.f_small.render(ui.fit(line[2], self.f_small, 400), True, WHITE if focused else SOFT)
                room = row.right - 28 - nx - (value.get_width() + 24 if line[2] else 0)
                name = self.f_label.render(ui.fit(line[1].strip(), self.f_label, room), True,
                                           WHITE if focused else SOFT)
                c.blit(name, (nx, row.centery - name.get_height() // 2))
                c.blit(value, (row.right - 28 - value.get_width(), row.centery - value.get_height() // 2))
            else:
                for part in self.wrap(line, self.f_tile if i == 0 else self.f_label, SHEET - 128):
                    text = (self.f_tile if i == 0 else self.f_label).render(part, True, WHITE if i == 0 else SOFT)
                    c.blit(text, (x, ty))
                    ty += 46
                ty += 26
        below = y + len(lines) * step + 18
        note = getattr(self.panel, "note", None)
        if note:
            for part in self.wrap(note, self.f_small, SHEET - 128):
                c.blit(self.f_small.render(part, True, SOFT), (x, below))
                below += 34
            below += 16
        picture = getattr(self.panel, "picture", None)
        if picture:
            room = H - 90 - below
            if picture.get_height() > room > 120:
                picture = pygame.transform.scale(picture, (room, room))
            if picture.get_height() <= room:
                c.blit(picture, (x, below))
        ui.hint(c, hint, self.f_small, x, H - 54)

    def draw_overlay(self, title, sub):
        c = self.canvas
        c.blit(ui.glass((W, H), (8, 6, 16), 200, 0), (0, 0))
        box = pygame.Rect(0, 0, 820, 300)
        box.center = (W // 2, H // 2)
        pygame.draw.rect(c, lerp(BG, CARD, 0.8), box, border_radius=32)
        text = self.f_big.render(ui.fit(title, self.f_big, box.w - 80), True, WHITE)
        c.blit(text, (box.centerx - text.get_width() // 2, box.y + (76 if sub else 115)))
        if sub:
            ui.hint(c, sub, self.f_label, box.centerx - ui.hint_size(sub, self.f_label) // 2, box.y + 214)

    # ---- input -----------------------------------------------------------

    def open_controllers(self):
        if sdl_controller is None:
            return
        for i in range(pygame.joystick.get_count()):
            if i not in self.controllers and sdl_controller.is_controller(i):
                try:
                    self.controllers[i] = sdl_controller.Controller(i)
                except pygame.error:
                    pass

    def open_fifo(self):
        try:
            if not os.path.exists(INPUT_FIFO):
                os.mkfifo(INPUT_FIFO, 0o600)
            self.fifo = os.open(INPUT_FIFO, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as err:
            print("refluxos-home: no input pipe (%s)" % err, flush=True)

    def read_fifo(self):
        if self.fifo is None:
            return ""
        try:
            return os.read(self.fifo, 256).decode("ascii", "ignore")
        except (BlockingIOError, OSError):
            return ""

    def move(self, dx, dy):
        if self.launch or self.sleeping:
            return
        self.sound("move")
        if self.panel:
            self.panel.move(dx, dy)
            self.focus_anim = 0.0
            return
        if self.dialog:
            return
        if dy:
            self.row = max(0, min(len(self.rows) - 1, self.row + dy))
        if dx:
            tiles = self.rows[self.row][2]
            self.cols[self.row] = max(0, min(len(tiles) - 1, self.cols[self.row] + dx))
        self.focus_anim = 0.0

    def to_dock(self):
        """The Menu button jumps to the icons at the bottom, and back again."""
        if self.panel or self.dialog or self.launch or self.sleeping:
            return
        last = len(self.rows) - 1
        if self.row == last:
            self.row = self.row_before
        else:
            self.row_before, self.row = self.row, last
        self.sound("move")
        self.focus_anim = 0.0

    def update_scroll(self):
        moving = False
        for r, (_, _, tiles) in enumerate(self.rows):
            left = sum(t.size[0] + GAP for t in tiles[:self.cols[r]])
            width = tiles[self.cols[r]].size[0]
            target = self.scroll[r]
            if left - target < 0:
                target = left
            elif left + width - target > W - 180:
                target = left + width - (W - 180)
            if abs(target - self.scroll[r]) > 0.5:
                self.scroll[r] += (target - self.scroll[r]) * 0.25
                moving = True
            else:
                self.scroll[r] = target
        if self.focus_anim < 1.0:
            self.focus_anim = min(1.0, self.focus_anim + 0.12)
            moving = True
        return moving

    def open_steam(self, url):
        """Leave Home for one of Steam's own screens."""
        self.panel = None
        open(STAY_FLAG, "w").close()
        subprocess.Popen(["steam", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.quit_at = time.time() + (0.1 if self.overlay else 1.5)

    def select(self):
        if self.launch or self.sleeping:
            return
        self.sound("select")
        if self.panel:
            result = self.panel.select()
            if result is False:
                self.panel = None
            elif result is not True and result is not None:
                self.panel = result      # a panel that opens another one
            return
        if self.dialog:
            action = self.dialog[1]
            self.dialog = None
            subprocess.Popen(["systemctl", action])
            return
        tile = self.rows[self.row][2][self.cols[self.row]]
        if tile.kind == "steam":
            # Point Steam at the library first. Otherwise the old full-screen
            # Home would leave Steam on its own page for this entry.
            self.open_steam("steam://open/games")
        elif tile.kind == "game":
            self.play(tile)
        elif tile.kind == "library":
            self.panel = panels.LibraryPanel(self)
        elif tile.kind == "steamlink":
            self.open_steam(tile.data["url"])
        elif tile.kind == "service" and self.overlay:
            # An overlay cannot hold a streaming window, so ask Steam to start
            # the RefluxOS TV entry, which opens the app named in the request.
            with open(REQUEST_FILE, "w") as f:
                json.dump(tile.data["service"], f)
            open(LAUNCH_FLAG, "w").close()
            subprocess.Popen(["steam", "steam://rungameid/%d" % steamdata.HOME_GAMEID],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.message = ("Opening " + tile.name, time.time() + 30)
            self.quit_at = time.time() + 4
        elif tile.kind == "service":
            self.run_service(tile.data["service"])
        elif tile.kind == "panel":
            if tile.data["panel"] == "update":
                self.panel = panels.UpdatePanel()
            elif tile.data["panel"] == "downloads":
                self.panel = panels.DownloadsPanel(self)
            elif tile.data["panel"] == "friends":
                self.panel = panels.FriendsPanel(self)
            elif tile.data["panel"] == "store":
                import store
                self.panel = store.StorePanel(self)
            elif tile.data["panel"] == "media":
                self.panel = more.MediaPanel(self)
            elif tile.data["panel"] == "power":
                self.panel = panels.PowerPanel(self)
            elif tile.data["panel"] == "profile":
                self.panel = panels.ProfilePanel(self)
            else:
                self.panel = panels.SettingsPanel(self)

    def power(self, action, name):
        """Sleep at once; ask before a restart or shutdown."""
        self.panel = None
        if action == "suspend":
            self.start_sleep()
        else:
            self.dialog = (name + "?", action)

    def play(self, tile):
        if tile.data.get("missing"):
            return
        try:
            left = limits.remaining(limits.player())
        except Exception:
            left = None
        if left is not None and left <= 0:
            self.toast = ("No play time left today", time.time() + 6)
            self.sound("back")
            return
        open(LAUNCH_FLAG, "w").close()
        self.ask_steam_to_run(tile.data.get("gameid") or tile.data["appid"])
        self.start_launch_screen(tile)

    def ask_steam_to_run(self, appid):
        subprocess.Popen(["steam", "steam://rungameid/" + appid],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def launch_failed(self):
        """The game never started: back to Home with a note, instead of a screen
        that keeps saying it is loading."""
        launch, self.launch = self.launch, None
        try:
            os.remove(LAUNCH_FLAG)
        except OSError:
            pass
        name = launch["name"][:24]
        text = name + " did not start. Steam may be asking something."
        try:
            if any(d["appid"] == launch["appid"] for d in steamdata.downloads()):
                text = name + " is updating first. See Downloads."
        except Exception:
            pass
        self.toast = (text[:60], time.time() + 8)
        self.sound("back")

    def details(self):
        """X or Y on a game tile opens the game's page."""
        if self.panel and hasattr(self.panel, "extra") and not (self.launch or self.sleeping):
            self.sound("open")
            result = self.panel.extra()      # X inside a panel, for example Search
            if result is not None and result is not True:
                self.panel = result
            return
        if self.panel or self.dialog or self.launch or self.sleeping:
            return
        tile = self.rows[self.row][2][self.cols[self.row]]
        if tile.kind == "game":
            self.sound("open")
            self.panel = panels.GamePanel(self, tile)
            self.panel_opened = time.time()

    # ---- sounds and pop-ups ------------------------------------------------

    def load_sounds(self):
        self.sounds = {}
        if panels.load_config().get("sounds") is False:
            return
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=48000, size=-16, channels=2, buffer=512)
            folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")
            for name in ("move", "select", "back", "open"):
                self.sounds[name] = pygame.mixer.Sound(os.path.join(folder, name + ".wav"))
        except (pygame.error, OSError):
            self.sounds = {}

    def sound(self, name):
        clip = self.sounds.get(name)
        if clip is not None:
            try:
                clip.play()
            except pygame.error:
                pass

    def check_toast(self, now):
        """Short notes from the session (a download finished, a battery is low)."""
        if now - self.toast_checked < 0.5:
            return False
        self.toast_checked = now
        changed = False
        try:
            with open(TOAST_FILE, encoding="utf-8") as f:
                text = f.read().strip()
            os.remove(TOAST_FILE)
            if text:
                self.toast = (text[:60], now + 5)
                self.sound("open")
                changed = True
        except OSError:
            pass
        if self.toast and now > self.toast[1]:
            self.toast = None
            changed = True
        return changed

    def draw_toast(self):
        text = self.f_label.render(self.toast[0], True, WHITE)
        card = pygame.Rect(0, 0, text.get_width() + 72, 84)
        card.topright = (W - 60, 130)
        pygame.draw.rect(self.canvas, lerp(CARD, WHITE, 0.06), card, border_radius=24)
        self.canvas.blit(round_corners(gradient((8, 52), PURPLE, PINK, vertical=True), 4),
                         (card.x + 18, card.y + 16))
        self.canvas.blit(text, (card.x + 44, card.centery - text.get_height() // 2))

    def draw_game_page(self):
        panel = self.panel
        c = self.canvas
        page = self.page(panel.tile) or {"logo": None, "accent": None}
        a, b = page["accent"] or (PURPLE, PINK)
        x = 110
        buttons = panel.buttons
        focus = min(panel.focus, len(buttons) - 1)
        high, y = 104, 690
        # Title or logo, standing on top of the facts.
        facts = panel.facts()
        base = y - 62
        if facts:
            base -= 78
            cx = x
            for picture, fact in facts:
                text = self.f_small.render(fact, True, WHITE)
                chip = pygame.Rect(cx, base + 8, text.get_width() + 82, 56)
                c.blit(ui.glass(chip.size, lerp(BG, WHITE, 0.14), 190, 28), chip)
                image = ui.icon(picture, 26, lerp(b, WHITE, 0.55))
                if image:
                    c.blit(image, (chip.x + 22, chip.centery - 13))
                c.blit(text, (chip.x + 60, chip.centery - text.get_height() // 2))
                cx = chip.right + 16
        if page["logo"]:
            c.blit(page["logo"], (x, base - 30 - page["logo"].get_height()))
        else:
            lines = self.wrap(panel.title, self.f_hero, 1100)[:2]
            for i, line in enumerate(lines):
                c.blit(self.f_hero.render(line, True, WHITE), (x - 3, base - 34 - 88 * (len(lines) - i)))
        # One big button, then icons that open up to show their name.
        bx = x
        for i, (action, label) in enumerate(buttons):
            focused = i == focus
            first = i == 0
            reveal = self.focus_anim if focused and not first else 1.0
            wide = self.pill_width(high, label, reveal) if focused or first else high
            if first:
                wide = max(wide, 340)
            warn = action == "uninstall" and focused and panel.sure
            colours = ui.RED if warn else (a, b)
            self.draw_pill(pygame.Rect(bx, y, wide, high), panel.ICONS.get(action, "play")
                           if not (action == "favourite" and panel.pinned) else "heartfull",
                           label if focused or first else "", focused, colours[0], colours[1], radius=30)
            bx += wide + 20
        if panel.achievements:
            done, count = sum(1 for g in panel.achievements if g["done"]), len(panel.achievements)
            top = y + high + 44
            image = ui.icon("trophy", 30, lerp(b, WHITE, 0.55))
            if image:
                c.blit(image, (x, top))
            c.blit(self.f_label.render("%d of %d achievements" % (done, count), True, WHITE), (x + 48, top - 3))
            track = pygame.Rect(x, top + 50, 620, 12)
            c.blit(ui.glass(track.size, lerp(CARD, WHITE, 0.18), 220, 6), track)
            if done:
                c.blit(ui.bar((max(12, int(track.w * done / count)), 12), a, b, 6), track)
        ui.hint(c, panel.hint, self.f_small, W - MARGIN, DOCK_Y + DOCK // 2, right=True)

    def draw_library(self):
        panel = self.panel
        c = self.canvas
        c.blit(self.background, (0, 0))
        tiles = panel.games()
        c.blit(self.f_big.render(panel.title, True, WHITE), (MARGIN, 44))
        count = self.f_label.render("%d game%s" % (len(tiles), "" if len(tiles) == 1 else "s"), True, MUTED)
        c.blit(count, (W - MARGIN - count.get_width(), 66))
        if not tiles:
            text = self.f_tile.render("No games here. Press X for search and other lists.", True, MUTED)
            c.blit(text, ((W - text.get_width()) // 2, H // 2 - 20))
        cols = panel.COLS
        w, h = 220, 330
        top = max(0, min(panel.index // cols - 1, (len(tiles) - 1) // cols - 1))
        focused = None
        for i, tile in enumerate(tiles):
            row = i // cols - top
            if row < 0 or row > 2:
                continue
            if tile.surface is None or tile.size != (w, h):
                tile.size = (w, h)
                tile.surface = self.render_tile(tile)
            x, y = MARGIN + (i % cols) * (w + 32), 150 + row * (h + 44)
            if i == panel.index:
                focused = (tile, x, y)
            else:
                c.blit(tile.surface, (x, y))
        if focused:
            self.draw_tile(focused[0], focused[1], focused[2], True)
        foot = H - 104
        pygame.draw.rect(c, lerp(BG, CARD, 0.55), (0, foot, W, H - foot))
        help_width = ui.hint(c, panel.hint, self.f_small, W - MARGIN, foot + 52, right=True)
        if focused:
            name = self.f_tile.render(ui.fit(focused[0].name, self.f_tile, W - 2 * MARGIN - help_width - 60),
                                      True, WHITE)
            c.blit(name, (MARGIN, foot + 52 - name.get_height() // 2))

    def start_sleep(self):
        """Play the sleep animation in this window, then put the PC to sleep."""
        if self.sleeping:
            return
        if self.sleep_frames is None:
            self.sleep_frames = []
            try:
                sheet = pygame.image.load("/usr/share/refluxos/animations/sleep-sheet.jpg").convert()
                for i in range(30):
                    frame = sheet.subsurface(((i % 6) * 450, (i // 6) * 450, 450, 450))
                    self.sleep_frames.append(pygame.transform.smoothscale(frame, (594, 594)))
            except (pygame.error, OSError, ValueError):
                pass
        self.panel = None
        self.dialog = None
        # The full-length animation when ffmpeg can play it, else the short one.
        full = clip.Clip()
        self.sleeping = {"since": time.time(), "asleep": False, "clip": full if full.works else None,
                         "over": False}

    def draw_sleep(self):
        c = self.canvas
        c.fill((0, 0, 0))
        passed = time.time() - self.sleeping["since"]
        full = self.sleeping["clip"]
        if full is not None:
            picture = None if self.sleeping["over"] else full.frame()
            if picture is None:
                self.sleeping["over"] = True
            else:
                c.blit(picture, (0, 0))
            return
        frames = self.sleep_frames or []
        index = int(passed * len(frames))
        if index < len(frames):
            c.blit(frames[index], ((W - 594) // 2, (H - 594) // 2))

    def sleep_tick(self, now):
        """Sleeps once the animation is over; back to Home after waking up."""
        passed = now - self.sleeping["since"]
        if self.sleeping["clip"] is not None:
            finished = self.sleeping["over"] or passed > 9       # 9 s: in case the clip hangs
        else:
            finished = passed > 1.1
        if not self.sleeping["asleep"] and finished:
            self.sleeping["asleep"] = now
            if self.sleeping["clip"] is not None:
                self.sleeping["clip"].close()
            try:
                open(os.path.join(RUNTIME, "refluxos-sleep-done"), "w").close()
            except OSError:
                pass
            subprocess.Popen(["systemctl", "suspend"])
        # The clock jumps ahead while the PC sleeps, so this is just after waking.
        if self.sleeping["asleep"] and now - self.sleeping["asleep"] > 5:
            self.sleeping = None

    def start_launch_screen(self, tile):
        """Fill the screen with the game's own artwork until the game is in front."""
        appid = tile.data["appid"]
        self.launch = {"appid": appid, "name": tile.name, "since": time.time(), "seen": None,
                       "hero": None, "logo": None, "loaded": {},
                       "run": tile.data.get("gameid") or appid}
        if self.overlay:
            if self.focus_watch is None:
                self.focus_watch = focus.FocusWatcher()
        else:
            self.quit_at = time.time() + 5     # the old full-screen Home has to make room

        def fetch():
            for kind in ("hero", "logo"):
                path = steamdata.find_big_art(appid, kind) or steamdata.download_big_art(appid, kind)
                if self.launch and self.launch["appid"] == appid:
                    self.launch[kind] = path
        threading.Thread(target=fetch, daemon=True).start()

    def launch_finished(self, now):
        """True when the launch screen should go away."""
        launch = self.launch
        waited = now - launch["since"]
        if not self.overlay:
            return False                      # quit_at ends it
        watch = self.focus_watch
        if watch and watch.works:
            if watch.game_in_front():
                launch["seen"] = launch["seen"] or now
                launch["started"] = True
            else:
                launch["seen"] = None
            if launch["seen"] and now - launch["seen"] > 1.5 and waited > 3:
                return True
            # Steam sometimes drops the request. Check that the game really is
            # starting; ask once more, then give up and say so.
            if not launch.get("started") and now - launch.get("checked", 0) > 1:
                launch["checked"] = now
                launch["started"] = focus.game_running(launch["appid"])
            if not launch.get("started"):
                if waited > 8 and not launch.get("retried"):
                    launch["retried"] = True
                    self.ask_steam_to_run(launch.get("run") or launch["appid"])
                elif waited > 25:
                    self.launch_failed()
                    return False
            return waited > 120
        # Without gamescope's focus information, go by the clock.
        return waited > 12

    def draw_launch(self):
        launch = self.launch
        c = self.canvas
        c.blit(self.background, (0, 0))
        for kind in ("hero", "logo"):
            path = launch[kind]
            if path and kind not in launch["loaded"]:
                try:
                    image = pygame.image.load(path)
                    if kind == "hero":
                        image = image.convert()
                        scale = max(W / image.get_width(), H / image.get_height())
                    else:
                        image = image.convert_alpha()
                        scale = min(760 / image.get_width(), 340 / image.get_height())
                    launch["loaded"][kind] = pygame.transform.smoothscale(
                        image, (max(1, int(image.get_width() * scale)),
                                max(1, int(image.get_height() * scale))))
                except (pygame.error, OSError):
                    launch["loaded"][kind] = None
        hero = launch["loaded"].get("hero")
        if hero:
            c.blit(hero, ((W - hero.get_width()) // 2, (H - hero.get_height()) // 2))
            shade = pygame.Surface((W, H), pygame.SRCALPHA)
            shade.fill((8, 6, 16, 90))
            c.blit(shade, (0, 0))
        logo = launch["loaded"].get("logo")
        if logo:
            c.blit(logo, ((W - logo.get_width()) // 2, H // 2 - logo.get_height() // 2 - 40))
        elif not hero or "logo" in launch["loaded"] or time.time() - launch["since"] > 1.5:
            name = self.f_big.render(launch["name"][:40], True, WHITE)
            c.blit(name, ((W - name.get_width()) // 2, H // 2 - name.get_height() // 2 - 40))
        now = time.time()
        for i in range(3):
            phase = (now * 1.6 - i * 0.25) % 1.0
            glow = 0.35 + 0.65 * max(0.0, 1 - abs(phase - 0.5) * 2)
            color = tuple(int(WHITE[k] * glow) for k in range(3))
            pygame.draw.circle(c, color, (W // 2 + (i - 1) * 36, H - 150), 9)

    def back(self):
        if self.sleeping:
            return
        self.sound("back")
        if self.launch:
            # A way out if the game never shows up.
            self.quit_at = time.time()
            return
        # A panel inside Settings goes back to where it came from.
        self.panel = self.panel.back() if hasattr(self.panel, "back") else None
        self.dialog = None

    # ---- streaming apps --------------------------------------------------

    def play_media(self, name, path):
        """Play one of the user's own files, full screen."""
        service = {"name": name, "media": path, "mode": "keys"}
        if not more.player_command(path):
            # No player program: the streaming apps' browser can play most files.
            service = {"name": name, "url": "file://" + urllib.parse.quote(path), "mode": "keys"}
        if self.overlay:
            # An overlay cannot hold another window, so Steam starts the player.
            with open(REQUEST_FILE, "w") as f:
                json.dump(service, f)
            open(LAUNCH_FLAG, "w").close()
            subprocess.Popen(["steam", "steam://rungameid/%d" % steamdata.HOME_GAMEID],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.message = ("Opening " + name, time.time() + 30)
            self.quit_at = time.time() + 4
        else:
            self.run_service(service)

    def run_service(self, service):
        media = service.get("media")
        if not media and not os.path.isfile(APPIMAGE):
            self.message = ("Streaming app is missing", time.time() + 4)
            return
        env = dict(os.environ)
        args = [APPIMAGE, "--no-sandbox"]
        if media:
            args = more.player_command(media) or ["false"]
        elif service.get("url"):
            env["APP_URL"] = service["url"]
            if service.get("user_agent"):
                env["USER_AGENT"] = service["user_agent"]
        else:
            args.insert(1, "--appname=" + service.get("app", ""))
        self.message = ("Opening " + service["name"], time.time() + 60)
        self.draw()
        try:
            child = subprocess.Popen(args, env=env, start_new_session=True,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self.message = ("Could not open " + service["name"], time.time() + 4)
            return
        pad = padinput.VirtualInput()
        self.leave_app = False
        with open(APP_FLAG, "w") as f:
            f.write(service["name"])
        try:
            self.streaming_loop(child, pad, service.get("mode", "pointer"))
        finally:
            try:
                os.remove(APP_FLAG)
            except OSError:
                pass
            pad.close()
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                    child.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except OSError:
                        pass
            self.message = None
            pygame.event.clear()

    def streaming_loop(self, child, pad, mode):
        B = pygame
        clock = pygame.time.Clock()
        held = {}
        combo_since = None
        repeat_at = 0
        wheel_at = 0
        direction = (0, 0)
        while child.poll() is None and not self.leave_app:
            clock.tick(60)
            now = time.time()
            for event in pygame.event.get():
                if event.type == B.CONTROLLERDEVICEADDED:
                    self.open_controllers()
                elif event.type == B.CONTROLLERBUTTONDOWN:
                    held[event.button] = now
                    b = event.button
                    if b == B.CONTROLLER_BUTTON_RIGHTSTICK:
                        mode = "keys" if mode == "pointer" else "pointer"
                    elif b == B.CONTROLLER_BUTTON_A:
                        if mode == "pointer":
                            pad.key(padinput.BTN_LEFT, True)
                        else:
                            pad.tap(padinput.KEY_ENTER)
                    elif b == B.CONTROLLER_BUTTON_B:
                        if mode == "pointer":
                            pad.tap(padinput.KEY_LEFTALT, padinput.KEY_LEFT)
                        else:
                            pad.tap(padinput.KEY_ESC)
                    elif b == B.CONTROLLER_BUTTON_X:
                        pad.tap(padinput.KEY_SPACE)
                    elif b == B.CONTROLLER_BUTTON_Y:
                        pad.tap(padinput.KEY_F)
                elif event.type == B.CONTROLLERBUTTONUP:
                    since = held.pop(event.button, now)
                    b = event.button
                    if b == B.CONTROLLER_BUTTON_A and mode == "pointer":
                        pad.key(padinput.BTN_LEFT, False)
                    elif now - since < 0.4 and combo_since is None:
                        if b == B.CONTROLLER_BUTTON_START:
                            pad.tap(padinput.KEY_ENTER)
                        elif b == B.CONTROLLER_BUTTON_BACK:
                            pad.tap(padinput.KEY_ESC)
            # Hold View + Menu for one second to return to Home.
            if B.CONTROLLER_BUTTON_START in held and B.CONTROLLER_BUTTON_BACK in held:
                combo_since = combo_since or now
                if now - combo_since > 1.0:
                    return
            elif not held:
                combo_since = None

            lx = ly = ry = 0.0
            dx = dy = 0
            for pad_dev in self.controllers.values():
                try:
                    lx += pad_dev.get_axis(B.CONTROLLER_AXIS_LEFTX) / 32767.0
                    ly += pad_dev.get_axis(B.CONTROLLER_AXIS_LEFTY) / 32767.0
                    ry += pad_dev.get_axis(B.CONTROLLER_AXIS_RIGHTY) / 32767.0
                    dx += pad_dev.get_button(B.CONTROLLER_BUTTON_DPAD_RIGHT) - \
                        pad_dev.get_button(B.CONTROLLER_BUTTON_DPAD_LEFT)
                    dy += pad_dev.get_button(B.CONTROLLER_BUTTON_DPAD_DOWN) - \
                        pad_dev.get_button(B.CONTROLLER_BUTTON_DPAD_UP)
                except pygame.error:
                    pass
            if mode == "pointer":
                mag = math.hypot(lx, ly)
                if mag > 0.18:
                    speed = 22 * min(1.0, (mag - 0.18) / 0.82) ** 2 + 1
                    pad.move(int(round(lx / mag * speed)), int(round(ly / mag * speed)))
                if abs(ry) > 0.3 and now > wheel_at:
                    pad.wheel(-1 if ry > 0 else 1)
                    wheel_at = now + 0.07
            else:
                if abs(lx) > 0.6:
                    dx = 1 if lx > 0 else -1
                if abs(ly) > 0.6:
                    dy = 1 if ly > 0 else -1
            new_direction = (max(-1, min(1, dx)), max(-1, min(1, dy)))
            if new_direction != direction:
                direction = new_direction
                repeat_at = 0
                first = True
            else:
                first = False
            if direction != (0, 0) and now >= repeat_at:
                if direction[0]:
                    pad.tap(padinput.KEY_RIGHT if direction[0] > 0 else padinput.KEY_LEFT)
                if direction[1]:
                    pad.tap(padinput.KEY_DOWN if direction[1] > 0 else padinput.KEY_UP)
                repeat_at = now + (0.4 if first else 0.12)

    # ---- main loop -------------------------------------------------------

    def run(self):
        B = pygame
        clock = pygame.time.Clock()
        self.open_controllers()
        dirty = True
        minute = None
        while True:
            now = time.time()
            for event in pygame.event.get():
                dirty = True
                if event.type == B.QUIT:
                    return
                elif event.type in (B.CONTROLLERDEVICEADDED, B.JOYDEVICEADDED):
                    self.open_controllers()
                elif event.type == B.CONTROLLERDEVICEREMOVED:
                    self.controllers = {}
                    self.open_controllers()
                elif event.type in (B.CONTROLLERBUTTONDOWN, B.KEYDOWN) and self.wake(now):
                    pass
                elif event.type == B.CONTROLLERBUTTONDOWN and not self.overlay:
                    b = event.button
                    if b == B.CONTROLLER_BUTTON_DPAD_LEFT:
                        self.move(-1, 0)
                    elif b == B.CONTROLLER_BUTTON_DPAD_RIGHT:
                        self.move(1, 0)
                    elif b == B.CONTROLLER_BUTTON_DPAD_UP:
                        self.move(0, -1)
                    elif b == B.CONTROLLER_BUTTON_DPAD_DOWN:
                        self.move(0, 1)
                    elif b == B.CONTROLLER_BUTTON_A:
                        self.select()
                    elif b == B.CONTROLLER_BUTTON_B:
                        self.back()
                    elif b in (B.CONTROLLER_BUTTON_X, B.CONTROLLER_BUTTON_Y):
                        self.details()
                    elif b == B.CONTROLLER_BUTTON_START:
                        self.to_dock()
                elif event.type == B.KEYDOWN:
                    if event.key == B.K_LEFT:
                        self.move(-1, 0)
                    elif event.key == B.K_RIGHT:
                        self.move(1, 0)
                    elif event.key == B.K_UP:
                        self.move(0, -1)
                    elif event.key == B.K_DOWN:
                        self.move(0, 1)
                    elif event.key in (B.K_RETURN, B.K_KP_ENTER, B.K_SPACE):
                        self.select()
                    elif event.key in (B.K_ESCAPE, B.K_BACKSPACE):
                        self.back()
            for char in self.read_fifo():
                dirty = True
                if char in "udlrabxym" and self.wake(now):
                    continue
                if char in "udlr":
                    self.move({"l": -1, "r": 1}.get(char, 0), {"u": -1, "d": 1}.get(char, 0))
                elif char == "a":
                    self.select()
                elif char == "b":
                    self.back()
                elif char in "xy":
                    self.details()
                elif char == "m":
                    self.to_dock()
            # Left stick moves too, with a repeat delay.
            if not self.overlay and now - self.last_axis_move > 0.22:
                for pad_dev in self.controllers.values():
                    try:
                        lx = pad_dev.get_axis(B.CONTROLLER_AXIS_LEFTX) / 32767.0
                        ly = pad_dev.get_axis(B.CONTROLLER_AXIS_LEFTY) / 32767.0
                    except pygame.error:
                        continue
                    if abs(lx) > 0.6 or abs(ly) > 0.6:
                        if abs(lx) > abs(ly):
                            self.move(1 if lx > 0 else -1, 0)
                        else:
                            self.move(0, 1 if ly > 0 else -1)
                        self.last_axis_move = now
                        self.last_input = now
                        dirty = True
                        break
            if self.message and now > self.message[1]:
                self.message = None
                dirty = True
            if self.quit_at and now >= self.quit_at:
                return
            if self.idle_tick(now) or self.take_typed():
                dirty = True
            if self.panel is not self.panel_seen:
                if self.panel is not None and self.panel_seen is None:
                    self.panel_opened = now
                self.panel_seen = self.panel
                dirty = True
            if self.page_new:
                self.page_new = False
                dirty = True
            if self.fading or self.crossing or self.check_toast(now):
                dirty = True
            if self.sleep_asked:
                self.sleep_asked = False
                self.start_sleep()
            if self.sleeping:
                self.sleep_tick(now)
                dirty = True
            if self.refresh_soon and now > self.refresh_soon:
                self.refresh_soon = None
                self.reload()
                threading.Thread(target=self.find_not_installed, daemon=True).start()
                dirty = True
            if self.launch:
                if self.launch_finished(now):
                    return
                dirty = True          # the dots keep moving, or the screen just closed
            if time.strftime("%M") != minute:
                minute = time.strftime("%M")
                dirty = True
            if self.update_scroll():
                dirty = True
            if self.apply_new_art():
                dirty = True
            if self.panel and self.panel.animated and int(now * 2) != int(self.panel_tick * 2):
                self.panel_tick = now
                dirty = True
            if dirty:
                self.draw()
                dirty = False
                clock.tick(60)
            else:
                clock.tick(20)


def read_request():
    try:
        with open(REQUEST_FILE, encoding="utf-8") as f:
            service = json.load(f)
        os.remove(REQUEST_FILE)
        return service if isinstance(service, dict) and service.get("name") else None
    except (OSError, ValueError):
        return None


def overlay_mode_expected():
    """True when the overlay Home is in charge, so this entry should not draw one."""
    try:
        if time.time() - os.path.getmtime(LEGACY_FLAG) < 60:
            return False     # the session just asked for the old full-screen Home
    except OSError:
        pass
    return not os.path.exists(GUIDE_FLAG)


def main():
    shot = os.environ.get("REFLUXOS_HOME_SCREENSHOT")
    overlay = "--overlay" in sys.argv
    request = None
    if not overlay and not shot:
        # Started by Steam as the RefluxOS TV entry.
        request = read_request()
        if request is None and overlay_mode_expected():
            # Picked from Steam's library: hand over to the overlay Home.
            try:
                os.remove(STAY_FLAG)
            except OSError:
                pass
            return
    pygame.display.init()
    pygame.font.init()
    pygame.joystick.init()
    if sdl_controller is not None:
        sdl_controller.init()
    if shot:
        screen = pygame.display.set_mode((W, H))
    elif overlay:
        import splash
        screen = pygame.display.set_mode((0, 0), pygame.NOFRAME)
        pygame.mouse.set_visible(False)
        if not splash.mark_as_overlay(pygame.display.get_wm_info()["window"]):
            return
    else:
        screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
    pygame.display.set_caption("RefluxOS Home")
    home = Home(screen)
    if shot:
        home.row = int(os.environ.get("REFLUXOS_HOME_ROW", "0"))
        home.cols[home.row] = int(os.environ.get("REFLUXOS_HOME_COL", "1"))
        if os.environ.get("REFLUXOS_HOME_PANEL") == "settings":
            home.panel = panels.SettingsPanel(home)
            home.panel.volume, home.panel.outputs, home.panel.current = 60, [("a", "TV (HDMI)")], "a"
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "wifi":
            home.panel = panels.WifiPanel(home)
            home.panel.loaded_at = time.time() + 99
            home.panel.say("")
            home.panel.networks = [("Maison-5G", 88, True, True), ("Bell204", 61, True, False),
                                   ("Cafe", 40, False, False)]
            home.panel.index = 2
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "keyboard":
            home.panel = panels.KeyboardPanel(home, "Password for Bell204", None, print)
            home.panel.text = "hunter2"
        elif os.environ.get("REFLUXOS_HOME_PANEL") in ("profile", "pin"):
            home.panel = panels.ProfilePanel(home, mandatory=True)
            home.panel.users = [
                {"id": "1", "account": "a", "name": "Ed", "current": True, "avatar": None},
                {"id": "2", "account": "b", "name": "Dad", "current": False, "avatar": None}]
            if os.environ.get("REFLUXOS_HOME_PANEL") == "pin":
                home.panel = panels.KeyboardPanel(home, "PIN for Dad", None, print, digits=True)
                home.panel.text = "12"
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "welcome":
            home.panel = panels.WelcomePanel(home)
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "apps":
            home.panel = panels.AppsPanel(home)
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "launch":
            home.launch = {"appid": "0", "name": "Ember Peaks", "since": time.time() - 5,
                           "seen": None, "hero": os.environ.get("REFLUXOS_HOME_HERO"),
                           "logo": None, "loaded": {}}
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "game":
            home.panel = panels.GamePanel(home, home.rows[0][2][1])
            home.panel.achievements = [{"name": "a", "desc": "", "done": i < 12} for i in range(40)]
            home.panel.stats = {"minutes": 1234, "last": time.time() - 86400 * 3, "size": 23.4e9}
            home.panel.focus = int(os.environ.get("REFLUXOS_HOME_FOCUS", "0"))
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "downloads":
            home.panel = panels.DownloadsPanel(home)
            home.panel.loaded_at = time.time() + 99
            home.panel.items = [{"name": "Dune Runner", "percent": 42, "waiting": False},
                                {"name": "Starfall", "percent": 0, "waiting": True}]
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "library":
            home.panel = panels.LibraryPanel(home)
            home.panel.index = 9
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "friends":
            home.panel = panels.FriendsPanel(home)
            home.panel.fake = True
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "look":
            home.panel = panels.LookPanel(home)
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "limits":
            home.panel = panels.LimitsPanel(home)
            home.panel.fake = True
        elif os.environ.get("REFLUXOS_HOME_PANEL") in ("system", "storage", "controllers", "idle",
                                                         "phone", "backup", "media", "retro"):
            kind = os.environ["REFLUXOS_HOME_PANEL"]
            home.panel = {"system": more.SystemPanel, "storage": more.StoragePanel,
                          "controllers": more.ControllersPanel, "idle": more.IdlePanel,
                          "phone": more.PhonePanel, "backup": more.BackupPanel,
                          "media": more.MediaPanel, "retro": more.RetroPanel}[kind](home)
            home.panel.fake = True
            home.panel.index = int(os.environ.get("REFLUXOS_HOME_INDEX", "0"))
        elif os.environ.get("REFLUXOS_HOME_PANEL") in ("stats", "allowed", "news", "stream", "libraryoptions", "gamemore"):
            kind = os.environ["REFLUXOS_HOME_PANEL"]
            if kind == "news":
                extras.NEWS_FILE = os.path.join(HERE, "..", "whats-new.json")
                home.panel = extras.news_panel(home)
            elif kind == "stream":
                home.panel = extras.stream_panel(home)
            elif kind == "libraryoptions":
                home.panel = extras.LibraryOptionsPanel(home, panels.LibraryPanel(home))
            elif kind == "gamemore":
                home.panel = extras.GameMorePanel(home, panels.GamePanel(home, home.rows[0][2][1]))
            else:
                home.panel = {"stats": extras.StatsPanel, "allowed": extras.AllowedPanel}[kind](home)
                home.panel.fake = True
        elif os.environ.get("REFLUXOS_HOME_PANEL") in ("store", "storegame"):
            import store
            store.StorePanel.fake = True
            home.panel = store.StorePanel(home)
            if os.environ["REFLUXOS_HOME_PANEL"] == "storegame":
                home.panel = store.StoreGamePanel(home, home.panel.games()[0], home.panel)
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "saver":
            home.saver = True
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "power":
            home.panel = panels.PowerPanel(home)
        elif os.environ.get("REFLUXOS_HOME_PANEL") == "update":
            home.panel = panels.UpdatePanel()
        if os.environ.get("REFLUXOS_HOME_DIALOG"):
            home.dialog = ("Shut down?", "poweroff")
        for _ in range(60):
            home.update_scroll()
        for tile in (home.focused_tile(), getattr(home.panel, "tile", None)):
            if tile is not None and home.page_key(tile):
                home.store_page(home.page_key(tile), home.make_page(home.page_key(tile), tile))
        home.draw()
        pygame.image.save(home.canvas, shot)
        return
    flags = (APP_FLAG,) if request else (STAY_FLAG, LAUNCH_FLAG, APP_FLAG)
    for flag in flags:
        try:
            os.remove(flag)
        except OSError:
            pass
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))

    def stop(*_):
        raise SystemExit(0)       # so the tidying up below still runs
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    try:
        if request:
            home.open_controllers()
            home.run_service(request)
        else:
            if overlay:
                home.overlay = True
                home.open_fifo()
            if profiles.pending():
                # Steam is running, so the switch asked for before did not happen.
                profiles.clear_pending()
                home.message = ("Could not switch profile", time.time() + 6)
            elif panels.profile_needed():
                home.panel = panels.ProfilePanel(home, mandatory=True)
            elif panels.welcome_needed():
                extras.mark_news_seen()
                home.panel = panels.WelcomePanel(home)
            elif extras.news_unseen():
                home.panel = extras.news_panel(home)
            home.run()
    finally:
        try:
            with open(PID_FILE) as f:
                mine = f.read().strip() == str(os.getpid())
            if mine:
                os.remove(PID_FILE)
        except OSError:
            pass
        if request:
            # A streaming app just closed: nothing may keep Home from coming
            # back, and the session should bring it back at once.
            for flag in (LAUNCH_FLAG, STAY_FLAG):
                try:
                    os.remove(flag)
                except OSError:
                    pass
            try:
                open(KICK_FILE, "w").close()
            except OSError:
                pass
        pygame.quit()


if __name__ == "__main__":
    main()

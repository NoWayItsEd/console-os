"""Read Steam's library and write the RefluxOS Home shortcut into Steam."""
import glob
import os
import re
import struct
import zlib

STEAM_ROOT = os.path.expanduser("~/.local/share/Steam")
HOME_EXE = '"/usr/bin/refluxos-home"'
# What Steam (and friends) see while this entry runs. In overlay mode it only
# runs while a streaming app is open, so it is named for that.
HOME_NAME = "RefluxOS TV"
# The id was first made from the entry's original name and must not change.
HOME_APPID = (zlib.crc32((HOME_EXE + "RefluxOS Home").encode()) | 0x80000000) & 0xFFFFFFFF
HOME_GAMEID = (HOME_APPID << 32) | 0x02000000

# Things Steam installs that are not games.
NOT_GAMES = {"228980", "1070560", "1391110", "1628350", "1493710", "2180100",
             "961940", "1826330", "2805730", "3658110"}
NOT_GAME_NAMES = ("proton", "steam linux runtime", "steamworks common")


def text_vdf_value(text, key):
    m = re.search(r'"%s"\s+"([^"]*)"' % re.escape(key), text, re.I)
    return m.group(1) if m else ""


def library_folders():
    folders = [STEAM_ROOT]
    try:
        with open(os.path.join(STEAM_ROOT, "steamapps", "libraryfolders.vdf"),
                  encoding="utf-8", errors="replace") as f:
            for path in re.findall(r'"path"\s+"([^"]*)"', f.read()):
                path = path.replace("\\\\", "/")
                if os.path.realpath(path) not in [os.path.realpath(p) for p in folders]:
                    folders.append(path)
    except OSError:
        pass
    return folders


ART_CACHE = os.path.expanduser("~/.cache/refluxos/art")
SHOTS_DIR = os.path.expanduser("~/Pictures/Screenshots")      # pictures from the Xbox-button menu
ART_URLS = ("https://shared.steamstatic.com/store_item_assets/steam/apps/%s/library_600x900.jpg",
            "https://cdn.cloudflare.steamstatic.com/steam/apps/%s/library_600x900.jpg",
            "https://shared.steamstatic.com/store_item_assets/steam/apps/%s/header.jpg")


def find_art(appid):
    """A cover for the game from Steam's own cache, or one downloaded earlier."""
    cache = os.path.join(STEAM_ROOT, "appcache", "librarycache")
    candidates = [os.path.join(ART_CACHE, appid + ".jpg"),
                  os.path.join(cache, "%s_library_600x900.jpg" % appid)]
    files = sorted(glob.glob(os.path.join(cache, appid, "**", "*"), recursive=True))
    files = [f for f in files if f.lower().endswith((".jpg", ".jpeg", ".png"))]
    for wanted in ("library_600x900", "library_capsule", "capsule", "header"):
        candidates += [f for f in files if wanted in os.path.basename(f).lower()]
    for path in candidates:
        if os.path.isfile(path) and os.path.getsize(path) > 2000:
            return path
    return None


HERO_URLS = ("https://shared.steamstatic.com/store_item_assets/steam/apps/%s/library_hero.jpg",
             "https://cdn.cloudflare.steamstatic.com/steam/apps/%s/library_hero.jpg")
LOGO_URLS = ("https://shared.steamstatic.com/store_item_assets/steam/apps/%s/logo.png",
             "https://cdn.cloudflare.steamstatic.com/steam/apps/%s/logo.png")


def find_big_art(appid, kind):
    """Steam's wide background picture ("hero") or title logo ("logo") of a game."""
    cache = os.path.join(STEAM_ROOT, "appcache", "librarycache")
    ending = ".png" if kind == "logo" else ".jpg"
    candidates = [os.path.join(ART_CACHE, "%s_%s%s" % (appid, kind, ending)),
                  os.path.join(cache, "%s_%s%s" % (appid, "logo" if kind == "logo" else "library_hero", ending))]
    files = sorted(glob.glob(os.path.join(cache, appid, "**", "*"), recursive=True))
    for path in files:
        name = os.path.basename(path).lower()
        if kind == "hero" and name == "library_hero.jpg":
            candidates.append(path)
        elif kind == "logo" and name == "logo.png":
            candidates.append(path)
    # Pictures the owner set in Steam, and the only ones non-Steam games have.
    candidates = grid_art(appid, "_" + kind) + candidates
    for path in candidates:
        if os.path.isfile(path) and os.path.getsize(path) > 2000:
            return path
    return None


def is_shortcut(appid):
    """Non-Steam games have ids in the upper half of the 32-bit range."""
    try:
        return int(appid) >= 0x80000000
    except (TypeError, ValueError):
        return False


def grid_art(appid, ending):
    """Custom pictures from Steam's grid folders: ending "p" (cover), "_hero", "_logo"."""
    found = []
    for user_dir in steam_user_dirs():
        for ext in (".png", ".jpg", ".jpeg"):
            found.append(os.path.join(user_dir, "config", "grid", "%s%s%s" % (appid, ending, ext)))
    return [path for path in found if os.path.isfile(path)]


def download_big_art(appid, kind):
    import urllib.request
    if is_shortcut(appid):
        return None
    ending = ".png" if kind == "logo" else ".jpg"
    target = os.path.join(ART_CACHE, "%s_%s%s" % (appid, kind, ending))
    for url in (LOGO_URLS if kind == "logo" else HERO_URLS):
        try:
            with urllib.request.urlopen(url % appid, timeout=6) as response:
                data = response.read()
            if len(data) > 2000:
                os.makedirs(ART_CACHE, exist_ok=True)
                with open(target + ".tmp", "wb") as f:
                    f.write(data)
                os.replace(target + ".tmp", target)
                return target
        except Exception:
            continue
    return None


def download_art(appid):
    """Fetch a cover from Steam's servers when the local cache has none."""
    import urllib.request
    if is_shortcut(appid):
        return None
    target = os.path.join(ART_CACHE, appid + ".jpg")
    for url in ART_URLS:
        try:
            with urllib.request.urlopen(url % appid, timeout=8) as response:
                data = response.read()
            if len(data) > 2000:
                os.makedirs(ART_CACHE, exist_ok=True)
                with open(target + ".tmp", "wb") as f:
                    f.write(data)
                os.replace(target + ".tmp", target)
                return target
        except Exception:
            continue
    return None


def installed_games():
    """Installed Steam games, most recently played first."""
    games = {}
    for folder in library_folders():
        for manifest in glob.glob(os.path.join(folder, "steamapps", "appmanifest_*.acf")):
            try:
                with open(manifest, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            appid = text_vdf_value(text, "appid")
            name = text_vdf_value(text, "name")
            if not appid or not name or appid in NOT_GAMES:
                continue
            if name.lower().startswith(NOT_GAME_NAMES):
                continue
            try:
                last = int(text_vdf_value(text, "LastPlayed") or 0)
            except ValueError:
                last = 0
            games[appid] = {"appid": appid, "name": name, "last": last,
                            "art": find_art(appid)}
    return sorted(games.values(), key=lambda g: (-g["last"], g["name"].lower()))


# ---- binary shortcuts.vdf -------------------------------------------------

def _read_cstr(data, pos):
    end = data.index(b"\x00", pos)
    return data[pos:end].decode("utf-8", "replace"), end + 1


def _parse_map(data, pos):
    out = []
    while True:
        kind = data[pos]
        pos += 1
        if kind == 0x08:
            return out, pos
        key, pos = _read_cstr(data, pos)
        if kind == 0x00:
            value, pos = _parse_map(data, pos)
        elif kind == 0x01:
            value, pos = _read_cstr(data, pos)
        elif kind == 0x02:
            value = struct.unpack_from("<i", data, pos)[0]
            pos += 4
        elif kind in (0x03, 0x04, 0x06):        # float, pointer, colour
            value = struct.unpack_from("<I", data, pos)[0]
            pos += 4
        elif kind in (0x07, 0x0A):              # 64-bit numbers
            value = struct.unpack_from("<Q", data, pos)[0]
            pos += 8
        else:
            raise ValueError("unknown type %r in shortcuts.vdf" % kind)
        out.append((key, value))


def _dump_map(items):
    out = b""
    for key, value in items:
        k = key.encode() + b"\x00"
        if isinstance(value, list):
            out += b"\x00" + k + _dump_map(value)
        elif isinstance(value, str):
            out += b"\x01" + k + value.encode() + b"\x00"
        else:
            out += b"\x02" + k + struct.pack("<i", value)
    return out + b"\x08"


def _signed(n):
    return n - (1 << 32) if n >= (1 << 31) else n


def home_entry():
    return [
        ("appid", _signed(HOME_APPID)),
        ("AppName", HOME_NAME),
        ("Exe", HOME_EXE),
        ("StartDir", '"/usr/share/refluxos/home/"'),
        ("icon", "/usr/share/pixmaps/refluxos-logo.png"),
        ("ShortcutPath", ""),
        ("LaunchOptions", ""),
        ("IsHidden", 0),
        ("AllowDesktopConfig", 1),
        ("AllowOverlay", 1),
        ("OpenVR", 0),
        ("Devkit", 0),
        ("DevkitGameID", ""),
        ("DevkitOverrideAppID", 0),
        ("LastPlayTime", 0),
        ("FlatpakAppID", ""),
        ("tags", []),
    ]


def steam_user_dirs():
    dirs = []
    for path in glob.glob(os.path.join(STEAM_ROOT, "userdata", "*")):
        name = os.path.basename(path)
        if name.isdigit() and name != "0" and os.path.isdir(path):
            dirs.append(path)
    return dirs


def shortcut_games(user_dirs=None):
    """Non-Steam games added to Steam (Epic and GOG through Heroic or Lutris,
    emulators, anything else): [{appid, gameid, name, last, art, shortcut}]."""
    games = {}
    for user_dir in (user_dirs if user_dirs is not None else steam_user_dirs()):
        try:
            with open(os.path.join(user_dir, "config", "shortcuts.vdf"), "rb") as f:
                root, _ = _parse_map(f.read(), 0)
        except (OSError, ValueError, IndexError, struct.error):
            continue
        for key, value in root:
            if key.lower() != "shortcuts" or not isinstance(value, list):
                continue
            for _, entry in value:
                if not isinstance(entry, list):
                    continue
                fields = {k.lower(): v for k, v in entry}
                name = str(fields.get("appname") or "").strip()
                exe = str(fields.get("exe") or "")
                if not name or exe.strip('"') == HOME_EXE.strip('"') or fields.get("ishidden"):
                    continue
                appid = fields.get("appid")
                if isinstance(appid, int) and appid:
                    appid &= 0xFFFFFFFF
                else:
                    appid = (zlib.crc32((exe + name).encode()) | 0x80000000) & 0xFFFFFFFF
                last = fields.get("lastplaytime")
                last = last & 0xFFFFFFFF if isinstance(last, int) else 0
                art = grid_art(appid, "p") or grid_art(appid, "")
                games[appid] = {"appid": str(appid), "gameid": str((appid << 32) | 0x02000000),
                                "name": name, "last": last, "art": art[0] if art else None,
                                "shortcut": True}
    return list(games.values())


RETRO_APP = "net.retrodeck.retrodeck"
RETRO_NAME = "Retro games"
RETRO_EXE = '"/usr/bin/flatpak"'
RETRO_FLAG = os.path.expanduser("~/.config/refluxos/retro")      # made by Home when it is set up


def retro_installed():
    return any(os.path.isdir(os.path.join(base, "app", RETRO_APP)) for base in
               (os.path.expanduser("~/.local/share/flatpak"), "/var/lib/flatpak"))


def retro_entry():
    """The Steam entry that starts the emulators, so they show as a tile on Home
    and get the controller, the Xbox-button menu and Quit like any game."""
    entry = [(key, value) for key, value in home_entry()]
    appid = (zlib.crc32((RETRO_EXE + RETRO_NAME).encode()) | 0x80000000) & 0xFFFFFFFF
    changes = {"appid": _signed(appid), "AppName": RETRO_NAME, "Exe": RETRO_EXE,
               "StartDir": '"/usr/bin/"', "LaunchOptions": "run " + RETRO_APP}
    return [(key, changes.get(key, value)) for key, value in entry]


def shortcut_present(user_dir):
    try:
        with open(os.path.join(user_dir, "config", "shortcuts.vdf"), "rb") as f:
            return HOME_EXE.encode() in f.read()
    except OSError:
        return False


def add_home_shortcut(user_dir):
    """Add the RefluxOS entry to one Steam user's shortcuts, or fix its name.

    True if the file changed.
    """
    config = os.path.join(user_dir, "config")
    path = os.path.join(config, "shortcuts.vdf")
    shortcuts = []
    found = changed = False
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        with open(path, "rb") as f:
            data = f.read()
        root, _ = _parse_map(data, 0)
        for key, value in root:
            if key.lower() == "shortcuts" and isinstance(value, list):
                shortcuts = [v for _, v in value]
    for entry in shortcuts:
        fields = {k.lower(): i for i, (k, _) in enumerate(entry)}
        if "exe" in fields and str(entry[fields["exe"]][1]).strip('"') == HOME_EXE.strip('"'):
            found = True
            if "appname" in fields and entry[fields["appname"]][1] != HOME_NAME:
                entry[fields["appname"]] = (entry[fields["appname"]][0], HOME_NAME)
                changed = True
    if not found:
        shortcuts.append(home_entry())
        changed = True
    if os.path.exists(RETRO_FLAG) and retro_installed():
        names = [str(value) for entry in shortcuts for key, value in entry if key.lower() == "appname"]
        if RETRO_NAME not in names:
            shortcuts.append(retro_entry())
            changed = True
    if not changed:
        return False
    body = _dump_map([("shortcuts", [(str(i), s) for i, s in enumerate(shortcuts)])])
    os.makedirs(config, exist_ok=True)
    tmp = path + ".refluxos-tmp"
    with open(tmp, "wb") as f:
        f.write(body)
    os.replace(tmp, path)
    return True


def install_grid_art(user_dir):
    import shutil
    grid = os.path.join(user_dir, "config", "grid")
    os.makedirs(grid, exist_ok=True)
    art = "/usr/share/refluxos/home/art"
    for src, dst in (("portrait.png", "%dp.png"), ("landscape.png", "%d.png"),
                     ("hero.png", "%d_hero.png"), ("logo.png", "%d_logo.png")):
        s = os.path.join(art, src)
        d = os.path.join(grid, dst % HOME_APPID)
        if os.path.isfile(s) and not os.path.isfile(d):
            shutil.copyfile(s, d)


if __name__ == "__main__":
    # Run before Steam starts (see refluxos-home-shortcut.service).
    for user_dir in steam_user_dirs():
        try:
            changed = add_home_shortcut(user_dir)
            install_grid_art(user_dir)
            print("%s: %s" % (user_dir, "added" if changed else "already there"))
        except Exception as err:  # never block the boot over this
            print("%s: failed: %s" % (user_dir, err))


# ---- game details and downloads ----------------------------------------------

def _manifests():
    for folder in library_folders():
        for manifest in glob.glob(os.path.join(folder, "steamapps", "appmanifest_*.acf")):
            try:
                with open(manifest, encoding="utf-8", errors="replace") as f:
                    yield f.read()
            except OSError:
                continue


def _number(text, key):
    try:
        return int(text_vdf_value(text, key) or 0)
    except ValueError:
        return 0


def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _app_entry(text, appid):
    """The game's settings block in localconfig.vdf: {"Playtime": ..., "LastPlayed": ...}.

    The block holds other blocks (cloud, autocloud), so the file is read properly
    instead of with a pattern."""
    import profiles
    best = None

    def walk(node):
        nonlocal best
        for key, value in node.items():
            if not isinstance(value, dict):
                continue
            if key.lower() == "apps" and isinstance(value.get(appid), dict):
                entry = value[appid]
                if any(k.lower() in ("playtime", "lastplayed") for k in entry):
                    if best is None or _int(entry.get("Playtime")) > _int(best.get("Playtime")):
                        best = entry
            walk(value)
    try:
        walk(profiles.parse_vdf(text))
    except RecursionError:
        pass
    return best


def game_sizes():
    """Installed Steam games with the room they take, biggest first."""
    games = []
    for text in _manifests():
        size = _number(text, "SizeOnDisk")
        appid = text_vdf_value(text, "appid")
        name = text_vdf_value(text, "name")
        if appid and name and size > 50e6 and not name.startswith(("Proton", "Steam Linux Runtime", "Steamworks")):
            games.append({"appid": appid, "name": name, "size": size})
    return sorted(games, key=lambda g: -g["size"])


def screenshot_files():
    """Pictures taken in games, newest first: Steam's own and the Xbox-button ones."""
    root = os.path.join(STEAM_ROOT, "userdata")
    shots = []
    for ending in ("*.jpg", "*.png"):
        shots += glob.glob(os.path.join(root, "*", "760", "remote", "*", "screenshots", ending))
        shots += glob.glob(os.path.join(SHOTS_DIR, ending))

    def when(path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0
    return sorted(shots, key=when, reverse=True)


def game_stats(appid):
    """Play time (minutes), last played (unix time) and size on disk (bytes)."""
    stats = {"minutes": 0, "last": 0, "size": 0}
    for text in _manifests():
        if text_vdf_value(text, "appid") == appid:
            stats["last"] = _number(text, "LastPlayed")
            stats["size"] = _number(text, "SizeOnDisk")
            break
    # Play time is kept per Steam account: the signed-in one first, then the
    # others by how recently Steam wrote them.
    configs = glob.glob(os.path.join(STEAM_ROOT, "userdata", "*", "config", "localconfig.vdf"))
    configs.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    try:
        import profiles
        for account in profiles.accounts():
            if account["current"]:
                folder = str(int(account["id"]) - 76561197960265728)
                configs.sort(key=lambda p: p.split(os.sep)[-3] != folder)
    except Exception:
        profiles = None
    for config in configs:
        try:
            with open(config, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        entry = _app_entry(text, appid)
        if entry is None:
            continue
        stats["minutes"] = _int(entry.get("Playtime") or entry.get("playtime"))
        stats["last"] = max(stats["last"], _int(entry.get("LastPlayed")))
        break
    return stats


def downloads():
    """Games being downloaded or updated: [{appid, name, percent, done}]."""
    found = []
    for text in _manifests():
        appid = text_vdf_value(text, "appid")
        name = text_vdf_value(text, "name")
        if not appid or not name or appid in NOT_GAMES or name.lower().startswith(NOT_GAME_NAMES):
            continue
        flags = _number(text, "StateFlags")
        total = _number(text, "BytesToDownload")
        got = _number(text, "BytesDownloaded")
        staged_total = _number(text, "BytesToStage")
        if flags == 4 and (total == 0 or got >= total):
            continue
        percent = int(got * 100 / total) if total else 0
        found.append({"appid": appid, "name": name, "percent": min(percent, 100),
                      "waiting": total == 0 and staged_total == 0})
    return sorted(found, key=lambda d: d["name"].lower())


# ---- achievements and friends ---------------------------------------------------

def _lower(items):
    """A parsed binary map as a dict with lower-case keys."""
    return {str(k).lower(): v for k, v in items} if isinstance(items, list) else {}


def _text(value):
    """Steam stores a text either plainly or once per language."""
    if isinstance(value, str):
        return value
    table = _lower(value)
    for key in ("english", "token"):
        if isinstance(table.get(key), str):
            return table[key]
    for item in table.values():
        if isinstance(item, str):
            return item
    return ""


def achievements(appid, account=None):
    """The game's achievements from Steam's own files: [{name, desc, done}],
    unlocked ones first. None when Steam has no such files for the game."""
    stats_dir = os.path.join(STEAM_ROOT, "appcache", "stats")
    try:
        with open(os.path.join(stats_dir, "UserGameStatsSchema_%s.bin" % appid), "rb") as f:
            schema, _ = _parse_map(f.read(), 0)
    except (OSError, ValueError, IndexError, struct.error):
        return None
    mine = sorted(glob.glob(os.path.join(stats_dir, "UserGameStats_*_%s.bin" % appid)),
                  key=os.path.getmtime, reverse=True)
    if account:
        mine.sort(key=lambda path: ("_%s_" % account) not in os.path.basename(path))
    cache = {}
    for path in mine[:1]:
        try:
            with open(path, "rb") as f:
                root, _ = _parse_map(f.read(), 0)
            cache = _lower(_lower(root).get("cache"))
        except (OSError, ValueError, IndexError, struct.error):
            cache = {}
    found = []
    try:
        game = schema[0][1] if schema and isinstance(schema[0][1], list) else schema
        for stat_id, stat in _lower(_lower(game).get("stats")).items():
            stat = _lower(stat)
            bits = stat.get("bits")
            if not isinstance(bits, list):
                continue
            state = _lower(cache.get(stat_id))
            data = state.get("data")
            data = data & 0xFFFFFFFF if isinstance(data, int) else 0
            times = _lower(state.get("achievementtimes") or state.get("achievement_times"))
            for key, bit in bits:
                bit = _lower(bit)
                number = bit.get("bit")
                if not isinstance(number, int):
                    try:
                        number = int(key)
                    except ValueError:
                        continue
                display = _lower(bit.get("display"))
                name = _text(display.get("name")) or str(bit.get("name") or "")
                if not name:
                    continue
                done = bool(data >> number & 1) or bool(times.get(str(number)))
                found.append({"name": name, "desc": _text(display.get("desc")), "done": done})
    except Exception:
        return None
    if not found:
        return None
    return sorted(found, key=lambda a: not a["done"])


def friends(account):
    """Friends Steam remembers for this account (its folder name under userdata):
    [{id, name}] with 64-bit ids. Names only; who is online comes from friend_status."""
    path = os.path.join(STEAM_ROOT, "userdata", str(account), "config", "localconfig.vdf")
    try:
        import profiles
        with open(path, encoding="utf-8", errors="replace") as f:
            data = profiles.parse_vdf(f.read())
    except Exception:
        return []
    found = {}

    def walk(node):
        for key, value in node.items():
            if not isinstance(value, dict):
                continue
            if key.lower() == "friends":
                for friend, entry in value.items():
                    if friend.isdigit() and friend != str(account) and isinstance(entry, dict):
                        name = entry.get("name") or entry.get("Name")
                        # Groups are in the same list, with ids of another kind.
                        if isinstance(name, str) and name and int(friend) < (1 << 32) \
                                and "avatar" in {k.lower() for k in entry}:
                            found[friend] = {"id": str(int(friend) + 76561197960265728),
                                             "name": name.replace('\\"', '"')}
            else:
                walk(value)
    try:
        walk(data)
    except RecursionError:
        pass
    return sorted(found.values(), key=lambda f: f["name"].lower())


def friend_status(steamid):
    """(rank, text) from the friend's public Steam page: 0 playing, 1 online,
    2 offline, 3 unknown (private profile or no answer)."""
    import html
    import urllib.request
    try:
        request = urllib.request.Request(
            "https://steamcommunity.com/profiles/%s/?xml=1" % steamid,
            headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=6) as response:
            page = response.read(200000).decode("utf-8", "replace")
    except Exception:
        return 3, ""

    def field(name):
        m = re.search(r"<%s>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</%s>" % (name, name), page, re.S)
        return m.group(1).strip() if m else ""
    state = field("onlineState")
    message = html.unescape(re.sub(r"<[^>]+>", " ", field("stateMessage")))
    message = re.sub(r"\s+", " ", message).strip()
    if state == "in-game":
        game = re.sub(r"^In-Game\s*", "", message).strip()
        return 0, ("Playing " + game)[:34] if game else "In a game"
    if state == "online":
        return 1, "Online"
    if state == "offline":
        return 2, "Offline"
    return 3, ""


# ---- games that are owned but not installed --------------------------------------

NAMES_CACHE = os.path.expanduser("~/.cache/refluxos/names.json")


def _owned_from_profile(steamid):
    """Every owned game with its name, from the public games page of the profile.
    Empty when the profile's game list is private."""
    import html
    import urllib.request
    try:
        request = urllib.request.Request(
            "https://steamcommunity.com/profiles/%s/games?tab=all&xml=1" % steamid,
            headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=10) as response:
            page = response.read(8000000).decode("utf-8", "replace")
    except Exception:
        return {}
    found = {}
    for block in re.findall(r"<game>(.*?)</game>", page, re.S):
        appid = re.search(r"<appID>(\d+)</appID>", block)
        name = re.search(r"<name>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</name>", block, re.S)
        if appid and name and name.group(1).strip():
            found[appid.group(1)] = html.unescape(name.group(1).strip())
    return found


def _known_app_ids(account):
    """Ids of apps Steam keeps library data for on this PC."""
    ids = set()
    cache = os.path.join(STEAM_ROOT, "appcache", "librarycache")
    try:
        ids.update(name for name in os.listdir(cache) if name.isdigit())
        ids.update(name.split("_")[0] for name in os.listdir(cache) if name.split("_")[0].isdigit())
    except OSError:
        pass
    try:
        import profiles
        path = os.path.join(STEAM_ROOT, "userdata", str(account), "config", "localconfig.vdf")
        with open(path, encoding="utf-8", errors="replace") as f:
            data = profiles.parse_vdf(f.read())

        def walk(node):
            for key, value in node.items():
                if isinstance(value, dict):
                    if key.lower() == "apps":
                        ids.update(k for k, v in value.items() if k.isdigit() and isinstance(v, dict))
                    walk(value)
        walk(data)
    except Exception:
        pass
    return ids


def _store_name(appid):
    """(name, is a game) from the Steam store, or None when it did not answer."""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(
                "https://store.steampowered.com/api/appdetails?appids=%s&filters=basic" % appid,
                timeout=8) as response:
            entry = json.load(response).get(str(appid)) or {}
    except Exception:
        return None
    data = entry.get("data") if entry.get("success") else None
    if not isinstance(data, dict):
        return "", False
    return str(data.get("name") or ""), data.get("type") == "game"


def owned_not_installed(steamid, account, lookups=40):
    """Games of this account that are not on this PC: [{appid, name, art, missing}].

    The full list comes from the profile's public games page. When that is
    private, it falls back to the games Steam has library data for here and
    asks the store for their names, a few at a time, remembering the answers."""
    import json
    installed = {g["appid"] for g in installed_games()} | NOT_GAMES
    names = _owned_from_profile(steamid) if steamid else {}
    if not names and account:
        try:
            with open(NAMES_CACHE, encoding="utf-8") as f:
                cache = json.load(f)
        except (OSError, ValueError):
            cache = {}
        changed = False
        for appid in sorted(_known_app_ids(account) - installed, key=int):
            if appid not in cache and lookups > 0:
                lookups -= 1
                answer = _store_name(appid)
                if answer is None:
                    break                  # no network, or asked too often: try next time
                cache[appid] = {"name": answer[0], "game": answer[1]}
                changed = True
            entry = cache.get(appid)
            if entry and entry.get("game") and entry.get("name"):
                names[appid] = entry["name"]
        if changed:
            try:
                os.makedirs(os.path.dirname(NAMES_CACHE), exist_ok=True)
                with open(NAMES_CACHE, "w", encoding="utf-8") as f:
                    json.dump(cache, f)
            except OSError:
                pass
    found = []
    for appid, name in names.items():
        if appid in installed or name.lower().startswith(NOT_GAME_NAMES):
            continue
        found.append({"appid": appid, "name": name, "art": find_art(appid), "last": 0,
                      "missing": True})
    return sorted(found, key=lambda g: g["name"].lower())


# ---- controller rating ("Verified", "Playable") ----------------------------------

COMPAT_CACHE = os.path.expanduser("~/.cache/refluxos/compat.json")
COMPAT_GOOD = (2, 3)          # Steam's rating: 3 Verified, 2 Playable, 1 Unsupported, 0 Unknown


def compat_rating(appid):
    """Steam's controller and handheld rating of a game, or None when Steam did not answer."""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(
                "https://store.steampowered.com/saleaction/ajaxgetdeckappcompatibilityreport"
                "?nAppID=%s" % appid, timeout=8) as response:
            data = json.load(response)
    except Exception:
        return None
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, dict):
        return 0
    try:
        return int(results.get("resolved_category") or 0)
    except (TypeError, ValueError):
        return 0


def controller_friendly(games, progress=None, sort=True):
    """The games Steam rates Verified or Playable. Ratings are looked up once and
    remembered; `progress` is called with the list so far as answers arrive."""
    import json
    import time
    try:
        with open(COMPAT_CACHE, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    good = [g for g in games if cache.get(g["appid"]) in COMPAT_GOOD]
    if progress:
        progress(list(good))
    asked = 0
    for game in games:
        if game["appid"] in cache:
            continue
        rating = compat_rating(game["appid"])
        if rating is None:
            break                       # no network, or asked too often: carry on next time
        cache[game["appid"]] = rating
        asked += 1
        if rating in COMPAT_GOOD:
            good.append(game)
            if sort:
                good.sort(key=lambda g: g["name"].lower())
            else:                               # keep the order the games came in
                good.sort(key=games.index)
            if progress:
                progress(list(good))
        if asked % 20 == 0:
            _save_json(COMPAT_CACHE, cache)
        time.sleep(0.25)
    if asked:
        _save_json(COMPAT_CACHE, cache)
    return good


def _save_json(path, data):
    import json
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass

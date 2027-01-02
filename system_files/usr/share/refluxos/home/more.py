"""More panels for RefluxOS Home: storage, controllers, idle time, backup,
the phone remote and the player for your own videos and music."""
import glob
import json
import os
import shutil
import socket
import subprocess
import tarfile
import time

import panels
import steamdata
from panels import ListPanel, background, load_config, save_config

CONFIG_DIR = os.path.expanduser("~/.config/refluxos")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
TYPED_FILE = os.path.join(RUNTIME, "refluxos-typed")     # text typed on a phone


def usb_sticks():
    """Folders of plugged-in USB sticks and drives."""
    found = []
    for base in ("/run/media/%s" % os.environ.get("USER", ""), "/run/media", "/media"):
        for path in sorted(glob.glob(base + "/*")):
            if os.path.isdir(path) and os.path.ismount(path) and path not in found:
                found.append(path)
    return found


def size_text(size):
    if size >= 1e9:
        return "%.1f GB" % (size / 1e9)
    return "%d MB" % (size / 1e6)


def cycle(values, current, step):
    index = values.index(current) if current in values else 0
    return values[(index + step) % len(values)]


# ---- the "System" list in Settings ------------------------------------------------

NIGHT = [None, "02:00", "04:00", "06:00", "10:00", "14:00"]


def night_text(value):
    return "At %d:00, also from sleep" % int(value[:2]) if value in NIGHT and value else "Off"


def set_night(value):
    """Keep the choice and ask the system (as root) to set its alarm clock."""
    save_config(night_update=value)
    try:
        with open("/run/refluxos/night-request", "w") as f:
            f.write(value or "off")
    except OSError:
        pass


class SystemPanel(ListPanel):
    name = "System"
    hint = "A  Open        B  Back"

    def move(self, dx, dy):
        super().move(dx, dy)
        if dx and self.all_rows()[self.index][0] == "night":
            set_night(cycle(NIGHT, load_config().get("night_update"), 1 if dx > 0 else -1))

    def all_rows(self):
        return [("night", "Automatic updates", "◀  %s  ▶" % night_text(load_config().get("night_update"))),
                ("storage", "Storage", "See what takes the space"),
                ("controllers", "Controllers", "Rumble, sticks, pairing"),
                ("idle", "Screensaver and sleep", "When nobody is playing"),
                ("phone", "Phone remote", "On" if load_config().get("phone_remote") else "Off"),
                ("backup", "Backup and restore", "Your Home settings"),
                ("retro", "Retro games", retro_state()[1]),
                ("stream", "Play on another screen", "Phone, tablet or laptop"),
                ("news", "What's new", "In this version")]

    def select(self):
        kind = self.all_rows()[self.index][0]
        if kind == "night":
            set_night(cycle(NIGHT, load_config().get("night_update"), 1))
            return True
        if kind == "retro":
            return RetroPanel(self.home)
        if kind in ("stream", "news"):
            import extras
            return (extras.stream_panel if kind == "stream" else extras.news_panel)(self.home, self)
        return {"storage": StoragePanel, "controllers": ControllersPanel, "idle": IdlePanel,
                "phone": PhonePanel, "backup": BackupPanel}[kind](self.home)


class SubPanel(ListPanel):
    """A panel opened from the System list: B leads back there."""

    def back(self):
        panel = SystemPanel(self.home)
        kinds = [row[0] for row in panel.all_rows()]
        panel.index = kinds.index(self.kind) if self.kind in kinds else 0
        return panel


# ---- retro games ------------------------------------------------------------------

RETRO_LOG = os.path.join(RUNTIME, "refluxos-retro.log")
_retro_job = {"proc": None}


def retro_state():
    """(state, short text): none, installing, restart (tile comes at the next start) or ready."""
    job = _retro_job["proc"]
    if job is not None and job.poll() is None:
        return "installing", "Downloading"
    if not steamdata.retro_installed():
        failed = job is not None and job.returncode
        return "none", "Did not work, try again" if failed else "Not set up"
    names = [g["name"] for g in steamdata.shortcut_games()]
    if steamdata.RETRO_NAME in names:
        return "ready", "On Home"
    return "restart", "Restart to finish"


def retro_install():
    """Download the emulator collection (RetroDECK, from Flathub) in the background."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    open(steamdata.RETRO_FLAG, "w").close()
    script = ("flatpak remote-add --user --if-not-exists flathub "
              "https://dl.flathub.org/repo/flathub.flatpakrepo && "
              "flatpak install --user -y --noninteractive flathub " + steamdata.RETRO_APP)
    try:
        with open(RETRO_LOG, "w") as log:
            _retro_job["proc"] = subprocess.Popen(["/usr/bin/bash", "-c", script], stdout=log,
                                                  stderr=subprocess.STDOUT, start_new_session=True)
    except OSError:
        _retro_job["proc"] = None


class RetroPanel(SubPanel):
    name = "Retro games"
    kind = "retro"
    hint = "A  Choose        B  Back"
    fake = False

    def state(self):
        return ("none", "Not set up") if self.fake else retro_state()

    def all_rows(self):
        state, text = self.state()
        if state == "none":
            return [("save", "Set up retro games", "About 2 GB to download")]
        if state == "installing":
            return [("wait", "Downloading the emulators", "This takes a while")]
        if state == "restart":
            return [("reboot", "Restart to finish", "")]
        return [("check", "Ready", "Open Retro games on Home")]

    @property
    def note(self):
        state = self.state()[0]
        if state in ("none", "installing"):
            return ("This adds RetroDECK, a collection of emulators for older consoles, as a tile "
                    "called Retro games. It brings no games: you add files of games you own.")
        return ("Put the files of games you own in the folder retrodeck/roms, one folder per "
                "console, from the desktop or from another computer. They show up with artwork "
                "inside Retro games.")

    def select(self):
        state = self.state()[0]
        if state == "none" and not self.fake:
            retro_install()
        elif state == "restart":
            self.home.power("reboot", "Restart")
        return True


# ---- storage ----------------------------------------------------------------------

class StoragePanel(SubPanel):
    name = "Storage"
    kind = "storage"
    hint = "A  Open the game        B  Back"
    fake = False

    def __init__(self, home):
        super().__init__(home)
        self.drives = None
        self.games = []

        def work():
            drives = []
            seen = set()
            for folder in steamdata.library_folders():
                try:
                    device = os.stat(folder).st_dev
                    usage = shutil.disk_usage(folder)
                except OSError:
                    continue
                if device in seen:
                    continue
                seen.add(device)
                label = "This PC" if not drives else os.path.basename(folder.rstrip("/")) or folder
                drives.append((label[:24], usage.free, usage.total))
            self.games = steamdata.game_sizes()
            self.drives = drives
        background(work)

    def all_rows(self):
        if self.fake:
            return [("disk", "This PC", "212.4 GB free of 512.0 GB"),
                    ("sized", "Neon Drift", "96.3 GB", "1"), ("sized", "Ember Peaks", "61.0 GB", "0"),
                    ("sized", "Deep Tide", "24.8 GB", "2"), ("sized", "Starfall", "9.1 GB", "3")]
        if self.drives is None:
            return [("wait", "Measuring", "")]
        rows = [("disk", label, "%s free of %s" % (size_text(free), size_text(total)))
                for label, free, total in self.drives]
        rows += [("sized", g["name"][:34], size_text(g["size"]), g["appid"]) for g in self.games]
        return rows

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if row[0] != "sized":
            return True
        for game in self.home.all_games:
            if str(game["appid"]) == str(row[3]):
                return panels.GamePanel(self.home, self.home.game_tile(game), parent=self)
        return True


# ---- controllers ------------------------------------------------------------------

RUMBLE = [100, 66, 33, 0]
RUMBLE_NAMES = {100: "Full", 66: "Medium", 33: "Light", 0: "Off"}
DEADZONE = [0, 8, 15, 25]
DEADZONE_NAMES = {0: "None", 8: "Small", 15: "Medium", 25: "Large"}


def connected_controllers():
    """[(name, battery text)] of the real controllers."""
    found = []
    for path in sorted(glob.glob("/sys/class/input/js*/device/name")):
        try:
            with open(path) as f:
                name = f.read().strip()
        except OSError:
            continue
        if "RefluxOS" in name or not name:
            continue                    # the copies this system makes for Steam
        battery = "Connected"
        for supply in glob.glob(os.path.dirname(path) + "/device/power_supply/*/capacity"):
            try:
                with open(supply) as f:
                    battery = "Battery %s%%" % f.read().strip()
            except OSError:
                pass
        found.append((name[:30], battery))
    return found


class ControllersPanel(SubPanel):
    name = "Controllers"
    kind = "controllers"
    hint = "A  Change        B  Back"
    fake = False

    def all_rows(self):
        config = load_config()
        pads = [("Xbox Wireless Controller", "Battery 85%")] if self.fake else connected_controllers()
        rows = [("dev", name, battery) for name, battery in pads] or [("dev", "No controller found", "")]
        rows += [("rumble", "Rumble strength", "◀  %s  ▶" % RUMBLE_NAMES.get(config.get("rumble", 100), "Full")),
                 ("deadzone", "Stick dead zone", "◀  %s  ▶" % DEADZONE_NAMES.get(config.get("deadzone", 0), "None")),
                 ("test", "Test rumble", ""),
                 ("new", "Pair another controller", "Bluetooth")]
        return rows

    def change(self, kind, step):
        config = load_config()
        if kind == "rumble":
            save_config(rumble=cycle(RUMBLE, config.get("rumble", 100), step))
        elif kind == "deadzone":
            save_config(deadzone=cycle(DEADZONE, config.get("deadzone", 0), step))

    def move(self, dx, dy):
        super().move(dx, dy)
        if dx:
            rows, _ = self.window()
            self.change(rows[self.index][0], 1 if dx > 0 else -1)

    def select(self):
        rows, _ = self.window()
        kind = rows[self.index][0]
        if kind == "new":
            return panels.BluetoothPanel(self.home)
        if kind == "test":
            worked = False
            for pad in getattr(self.home, "controllers", {}).values():
                try:
                    worked = bool(pad.rumble(0.8, 0.8, 500)) or worked
                except Exception:
                    pass
            self.say("Rumbling" if worked else "This controller has no rumble here", 4)
        else:
            self.change(kind, 1)
        return True


# ---- screensaver and auto sleep ---------------------------------------------------

SAVER = [0, 2, 5, 10, 15, 30]
SLEEP = [0, 15, 30, 60, 120]


def minutes_text(minutes):
    if not minutes:
        return "Off"
    if minutes < 60:
        return "After %d minutes" % minutes
    return "After %d hour%s" % (minutes // 60, "" if minutes == 60 else "s")


def idle_settings():
    """(screensaver minutes, sleep minutes); 0 is off."""
    config = load_config()
    saver, sleep = config.get("screensaver_minutes", 10), config.get("sleep_minutes", 0)
    return (saver if isinstance(saver, int) else 10), (sleep if isinstance(sleep, int) else 0)


class IdlePanel(SubPanel):
    name = "Screensaver and sleep"
    kind = "idle"
    hint = "A  Change        B  Back        Counts only while Home is on screen"

    def all_rows(self):
        saver, sleep = idle_settings()
        return [("saver", "Screensaver", "◀  %s  ▶" % minutes_text(saver)),
                ("autosleep", "Go to sleep", "◀  %s  ▶" % minutes_text(sleep))]

    def change(self, kind, step):
        saver, sleep = idle_settings()
        if kind == "saver":
            save_config(screensaver_minutes=cycle(SAVER, saver, step))
        else:
            save_config(sleep_minutes=cycle(SLEEP, sleep, step))

    def move(self, dx, dy):
        super().move(dx, dy)
        if dx:
            rows, _ = self.window()
            self.change(rows[self.index][0], 1 if dx > 0 else -1)

    def select(self):
        rows, _ = self.window()
        self.change(rows[self.index][0], 1)
        return True


# ---- backup and restore -----------------------------------------------------------

BACKUP_NAME = "refluxos-settings.tar.gz"
SKIP = {"next-account", "phone-token"}         # belong to this PC only


def save_backup(folder):
    path = os.path.join(folder, BACKUP_NAME)
    with tarfile.open(path + ".tmp", "w:gz") as archive:
        for name in sorted(os.listdir(CONFIG_DIR)):
            if name not in SKIP:
                archive.add(os.path.join(CONFIG_DIR, name), arcname=name)
    os.replace(path + ".tmp", path)
    return path


def restore_backup(path):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with tarfile.open(path, "r:gz") as archive:
        members = [m for m in archive.getmembers()
                   if (m.isfile() or m.isdir()) and not m.name.startswith(("/", ".."))
                   and ".." not in m.name.split("/") and m.name.split("/")[0] not in SKIP]
        try:
            archive.extractall(CONFIG_DIR, members=members, filter="data")
        except TypeError:                       # older Python without the filter
            archive.extractall(CONFIG_DIR, members=members)
    return len([m for m in members if m.isfile()])


class BackupPanel(SubPanel):
    name = "Backup and restore"
    kind = "backup"
    hint = "A  Choose        B  Back        Plug in a USB stick first"
    fake = False

    def all_rows(self):
        sticks = ["/run/media/player/USB"] if self.fake else usb_sticks()
        if not sticks:
            return [("none", "No USB stick found", "Plug one in")]
        rows = []
        for stick in sticks:
            name = os.path.basename(stick)[:18]
            rows.append(("save", "Save settings to " + name, "", stick))
            if self.fake or os.path.isfile(os.path.join(stick, BACKUP_NAME)):
                rows.append(("restore", "Restore settings from " + name, "", stick))
        return rows

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        try:
            if row[0] == "save":
                save_backup(row[3])
                self.say("Saved", 6)
            elif row[0] == "restore":
                count = restore_backup(os.path.join(row[3], BACKUP_NAME))
                self.home.reload()
                self.home.load_sounds()
                self.say("Restored %d files" % count, 6)
        except (OSError, tarfile.TarError):
            self.say("That did not work", 6)
        return True


# ---- phone remote -----------------------------------------------------------------

PHONE_PORT = 8484
TOKEN_FILE = os.path.join(CONFIG_DIR, "phone-token")


def phone_token():
    try:
        with open(TOKEN_FILE) as f:
            token = f.read().strip()
        if len(token) >= 12:
            return token
    except OSError:
        pass
    token = "".join("%02x" % b for b in os.urandom(8))
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(TOKEN_FILE, "w") as f:
        f.write(token)
    os.chmod(TOKEN_FILE, 0o600)
    return token


def lan_address():
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("10.255.255.255", 1))
        address = probe.getsockname()[0]
        probe.close()
        return None if address.startswith("127.") else address
    except OSError:
        return None


def phone_address():
    address = lan_address()
    return "http://%s:%d/%s/" % (address, PHONE_PORT, phone_token()) if address else None


class PhonePanel(SubPanel):
    name = "Phone remote"
    kind = "phone"
    hint = "A  Change        B  Back"
    fake = False

    def __init__(self, home):
        super().__init__(home)
        self.code = None            # (address, picture)

    def on(self):
        return self.fake or load_config().get("phone_remote") is True

    def all_rows(self):
        rows = [("phone", "Phone remote", "On" if self.on() else "Off")]
        if self.on():
            rows.append(("newcode", "Make a new code", "Old phones stop working"))
        return rows

    @property
    def picture(self):
        """The QR code to scan, drawn once per address."""
        if not self.on():
            return None
        address = "http://192.168.1.50:8484/3f9a1c0b7d2e4a68/" if self.fake else phone_address()
        if not address:
            return None
        if self.code is None or self.code[0] != address:
            try:
                import qr
                self.code = (address, qr.surface(address, 360))
            except Exception:
                self.code = (address, None)
        return self.code[1]

    @property
    def note(self):
        if not self.on():
            return "Turn it on to use a phone as a remote and to see your screenshots on it."
        if self.picture is None and not self.fake and not lan_address():
            return "Connect this PC to your network first."
        return "Scan this with a phone on the same Wi-Fi. Anyone with the code can control this PC."

    def select(self):
        rows, _ = self.window()
        kind = rows[self.index][0]
        if kind == "phone":
            turn_on = not self.on()
            save_config(phone_remote=turn_on)
            if turn_on:
                phone_token()
                try:        # asks the system to let phones reach the page
                    open("/run/refluxos/phone-port-request", "w").close()
                except OSError:
                    pass
        elif kind == "newcode":
            try:
                os.remove(TOKEN_FILE)
            except OSError:
                pass
            self.code = None
            self.say("New code made", 5)
        return True


# ---- your own videos and music ----------------------------------------------------

VIDEO = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".mpg", ".mpeg", ".ts")
MUSIC = (".mp3", ".flac", ".ogg", ".opus", ".m4a", ".wav", ".aac")


def media_roots():
    roots = [(name, os.path.expanduser("~/" + name)) for name in ("Videos", "Music")]
    roots += [(os.path.basename(stick) or "USB stick", stick) for stick in usb_sticks()]
    return [(name, path) for name, path in roots if os.path.isdir(path)]


def media_entries(folder):
    """Folders first, then playable files, by name. Hidden entries are left out."""
    folders, files = [], []
    try:
        names = sorted(os.listdir(folder), key=str.lower)
    except OSError:
        return []
    for name in names:
        if name.startswith("."):
            continue
        path = os.path.join(folder, name)
        if os.path.isdir(path):
            folders.append(("folder", name, "", path))
        elif name.lower().endswith(VIDEO):
            files.append(("video", os.path.splitext(name)[0], "Video", path))
        elif name.lower().endswith(MUSIC):
            files.append(("song", os.path.splitext(name)[0], "Music", path))
    return folders + files


def player_command(path):
    """The program that plays a file, best first, or None when there is none."""
    if shutil.which("mpv"):
        return ["mpv", "--fullscreen", "--no-terminal", "--force-window=yes",
                "--input-conf=/usr/share/refluxos/home/mpv-input.conf",
                "--osd-duration=2500", "--", path]
    if shutil.which("ffplay"):
        return ["ffplay", "-fs", "-autoexit", "-loglevel", "quiet", path]
    return None


class MediaPanel(ListPanel):
    hint = "A  Open or play        B  Back"
    fake = False

    def __init__(self, home, folder=None, parent=None):
        super().__init__(home)
        self.folder = folder
        self.parent = parent
        self.name = (os.path.basename(folder) or folder)[:28] if folder else "My media"
        self.entries = None

    def all_rows(self):
        if self.fake:
            return [("folder", "Holiday 2026", ""), ("video", "Birthday", "Video"),
                    ("video", "First goal", "Video"), ("song", "Road trip mix", "Music")]
        if self.entries is None:
            if self.folder:
                self.entries = media_entries(self.folder)
            else:
                self.entries = [("folder", name, "", path) for name, path in media_roots()]
        if not self.entries:
            empty = "Nothing to play here" if self.folder else "Plug in a USB stick with videos or music"
            return [("none", empty, "")]
        return self.entries

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if row[0] == "folder":
            return MediaPanel(self.home, row[3], parent=self)
        if row[0] in ("video", "song"):
            self.home.play_media(row[1], row[3])
        return True

    def back(self):
        return self.parent

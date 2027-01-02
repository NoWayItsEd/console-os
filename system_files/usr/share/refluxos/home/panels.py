"""The Update and Settings panels of RefluxOS Home."""
import glob
import json
import os
import re
import subprocess
import threading
import time

import limits
import profiles
import steamctl
import steamdata
import theme

CONFIG = os.path.expanduser("~/.config/refluxos/home.json")
WELCOME_DONE = os.path.expanduser("~/.config/refluxos/welcome-done")
UPDATE_REQUEST = "/run/refluxos/update-request"
UPDATE_STATUS = "/run/refluxos/update-status"


def run(args, timeout=4):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def load_config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            config = json.load(f)
        return config if isinstance(config, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(**changes):
    config = load_config()
    for key, value in changes.items():
        if value is None:
            config.pop(key, None)
        else:
            config[key] = value
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=1)


def call(args, timeout=30):
    """Run a command and say whether it worked."""
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def background(work):
    threading.Thread(target=work, daemon=True).start()


# ---- update ----------------------------------------------------------------

class UpdatePanel:
    title = "Update"

    def __init__(self):
        self.started = time.time()
        self.asked = False
        try:
            os.remove(UPDATE_STATUS)
        except OSError:
            pass
        try:
            open(UPDATE_REQUEST, "w").close()
            self.asked = True
        except OSError:
            pass

    def status(self):
        if not self.asked:
            return "failed"
        try:
            with open(UPDATE_STATUS) as f:
                return f.read().strip() or "checking"
        except OSError:
            # No answer at all after a while means the update service is missing.
            return "checking" if time.time() - self.started < 20 else "failed"

    def lines(self):
        status = self.status()
        waited = int(time.time() - self.started)
        clock = "%d:%02d" % (waited // 60, waited % 60)
        if status == "checking":
            return ["Checking and downloading…  " + clock,
                    "A big update can take a while.",
                    "You can press B and keep playing."], "B  Hide"
        if status == "ready":
            return ["The update is downloaded.", "Restart to finish installing it."], \
                "A  Restart now        B  Later"
        if status == "uptodate":
            return ["RefluxOS is up to date."], "B  Close"
        return ["The update did not work.", "Check the internet connection and try again."], \
            "B  Close"

    def select(self):
        if self.status() == "ready":
            subprocess.Popen(["systemctl", "reboot"])
        return True      # keep the panel open

    def move(self, dx, dy):
        pass

    animated = True


# ---- settings --------------------------------------------------------------

def get_volume():
    match = re.search(r"([0-9.]+)", run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]))
    return int(round(float(match.group(1)) * 100)) if match else None


def list_outputs():
    """[(name, label)] of sound outputs, and the current one's name."""
    outputs = []
    name = None
    for line in run(["pactl", "list", "sinks"]).splitlines():
        line = line.strip()
        if line.startswith("Name:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Description:") and name:
            outputs.append((name, line.split(":", 1)[1].strip()))
            name = None
    return outputs, run(["pactl", "get-default-sink"]).strip()


class SettingsPanel:
    title = "Settings"
    animated = True

    def __init__(self, home):
        self.home = home
        self.focus = 0
        self.refresh()

    def refresh(self):
        self.volume = get_volume()
        self.outputs, self.current = list_outputs()
        self.wifi = self.bluetooth = "Open"

        def work():
            ssid = wifi_current()
            self.wifi = ssid[:30] if ssid else ("Not connected" if wifi_enabled() else "Off")
            self.bluetooth = "On" if bluetooth_powered() else "Off"
        background(work)

    def rows(self):
        rows = []
        if self.volume is not None:
            rows.append(("volume", "Volume", "◀  %d%%  ▶" % self.volume))
        if self.outputs:
            label = dict(self.outputs).get(self.current, "Default")
            rows.append(("output", "Sound output", label[:34]))
        rows.append(("wifi", "Wi-Fi", self.wifi))
        rows.append(("bluetooth", "Bluetooth", self.bluetooth))
        rows.append(("sounds", "Menu sounds", "Off" if load_config().get("sounds") is False else "On"))
        rows.append(("apps", "Streaming apps", "Choose"))
        rows.append(("look", "Look", theme.current()["name"]))
        rows.append(("limits", "Play time limits", "Open"))
        rows.append(("allowed", "Allowed games", "For kids and guests"))
        rows.append(("stats", "Play stats", "This week"))
        rows.append(("shots", "Screenshots", "View"))
        if len(profiles.accounts()) > 0:
            rows.append(("pins", "Profile PINs", "Open"))
        rows.append(("system", "System", "Storage, controllers, phone"))
        rows.append(("steam", "More settings", "Open Steam settings"))
        return rows

    def lines(self):
        return self.rows(), "A  Change        B  Back"

    def move(self, dx, dy):
        rows = self.rows()
        if dy:
            self.focus = max(0, min(len(rows) - 1, self.focus + dy))
        if dx and rows[self.focus][0] == "volume":
            run(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@",
                 "5%+" if dx > 0 else "5%-"])
            self.volume = get_volume()
        elif dx and rows[self.focus][0] == "output":
            self.next_output(dx)

    def next_output(self, step=1):
        if not self.outputs:
            return
        names = [name for name, _ in self.outputs]
        index = names.index(self.current) if self.current in names else 0
        self.current = names[(index + step) % len(names)]
        run(["pactl", "set-default-sink", self.current])
        self.volume = get_volume()

    def select(self):
        kind = self.rows()[self.focus][0]
        if kind == "output":
            self.next_output()
        elif kind == "wifi":
            return WifiPanel(self.home)
        elif kind == "bluetooth":
            return BluetoothPanel(self.home)
        elif kind == "pins":
            return PinPanel(self.home)
        elif kind == "sounds":
            save_config(sounds=load_config().get("sounds") is False)
            self.home.load_sounds()
        elif kind == "apps":
            return AppsPanel(self.home)
        elif kind == "look":
            return LookPanel(self.home)
        elif kind == "limits":
            if profiles.has_pin(limits.PIN_ID):
                def check(pin):
                    if profiles.check_pin(limits.PIN_ID, pin):
                        return LimitsPanel(self.home)
                    self.home.toast = ("Wrong PIN", time.time() + 5)
                return KeyboardPanel(self.home, "PIN for play time limits", self, check,
                                     digits=True)
            return LimitsPanel(self.home)
        elif kind == "shots":
            return ScreenshotsPanel(self.home)
        elif kind == "stats":
            import extras
            return extras.StatsPanel(self.home)
        elif kind == "allowed":
            import extras
            if profiles.has_pin(limits.PIN_ID):
                def check_allowed(pin):
                    if profiles.check_pin(limits.PIN_ID, pin):
                        return extras.AllowedPanel(self.home)
                    self.home.toast = ("Wrong PIN", time.time() + 5)
                return KeyboardPanel(self.home, "PIN for play time limits", self, check_allowed,
                                     digits=True)
            return extras.AllowedPanel(self.home)
        elif kind == "system":
            import more
            return more.SystemPanel(self.home)
        elif kind == "steam":
            self.home.open_steam("steam://open/settings")
            return False
        return True


# ---- lists that can be longer than the screen ---------------------------------

class ListPanel:
    """A panel of rows with a window of at most VISIBLE rows on screen."""
    VISIBLE = 9
    animated = True
    name = ""
    hint = "A  Choose        B  Back"

    def __init__(self, home):
        self.home = home
        self.index = 0
        self.status = ""
        self.status_until = 0

    @property
    def title(self):
        if self.status and (not self.status_until or time.time() < self.status_until):
            return "%s  ·  %s" % (self.name, self.status)
        return self.name

    def say(self, text, seconds=0):
        self.status = text
        self.status_until = time.time() + seconds if seconds else 0

    def all_rows(self):
        return []

    def window(self):
        rows = self.all_rows()
        self.index = max(0, min(len(rows) - 1, self.index))
        top = max(0, min(self.index - self.VISIBLE // 2, len(rows) - self.VISIBLE))
        return rows, top

    @property
    def focus(self):
        rows, top = self.window()
        return self.index - top

    def lines(self):
        rows, top = self.window()
        return rows[top:top + self.VISIBLE], self.hint

    def move(self, dx, dy):
        if dy:
            self.index += dy
            self.window()

    def back(self):
        return SettingsPanel(self.home)


# ---- power ------------------------------------------------------------------

class PowerPanel(ListPanel):
    name = "Power"

    def all_rows(self):
        return [("suspend", "Sleep", ""), ("reboot", "Restart", ""), ("poweroff", "Shut down", "")]

    def select(self):
        row = self.all_rows()[self.index]
        self.home.power(row[0], row[1])
        return None

    def back(self):
        return None


# ---- Wi-Fi ------------------------------------------------------------------

def wifi_enabled():
    return run(["nmcli", "radio", "wifi"]).strip() == "enabled"


def wifi_networks(rescan="auto"):
    """[(ssid, signal, secured, in_use)], strongest first, one entry per name."""
    out = run(["nmcli", "-t", "-f", "IN-USE,SIGNAL,SECURITY,SSID", "dev", "wifi", "list",
               "--rescan", rescan], timeout=15)
    best = {}
    for line in out.splitlines():
        parts = re.split(r"(?<!\\):", line, maxsplit=3)
        if len(parts) < 4 or not parts[3]:
            continue
        ssid = parts[3].replace("\\:", ":").replace("\\\\", "\\")
        try:
            signal = int(parts[1])
        except ValueError:
            signal = 0
        secured = parts[2] not in ("", "--")
        in_use = parts[0] == "*"
        old = best.get(ssid)
        if old is None or in_use or (signal > old[1] and not old[3]):
            best[ssid] = (ssid, signal, secured, in_use or bool(old and old[3]))
    return sorted(best.values(), key=lambda n: (not n[3], -n[1]))


def wifi_current():
    for ssid, _, _, in_use in wifi_networks("no"):
        if in_use:
            return ssid
    return ""


def wifi_known():
    return set(run(["nmcli", "-t", "-f", "NAME", "con", "show"]).splitlines())


class WifiPanel(ListPanel):
    name = "Wi-Fi"

    def __init__(self, home):
        super().__init__(home)
        self.enabled = True
        self.networks = []
        self.known = set()
        self.failed = set()      # saved networks whose password was refused
        self.loading = False
        self.loaded_at = 0
        self.busy = False
        self.say("Searching…")
        self.reload()

    def reload(self):
        if self.loading:
            return
        self.loading = True

        def work():
            try:
                self.enabled = wifi_enabled()
                self.networks = wifi_networks() if self.enabled else []
                self.known = wifi_known()
                if self.status == "Searching…":
                    self.say("")
            finally:
                self.loaded_at = time.time()
                self.loading = False
        background(work)

    def all_rows(self):
        if not self.busy and time.time() - self.loaded_at > 8:
            self.reload()
        rows = [("power", "Wi-Fi", "On" if self.enabled else "Off")]
        for ssid, signal, secured, in_use in self.networks:
            if in_use:
                value = "Connected"
            else:
                value = "%d%%%s" % (signal, "   Password" if secured and ssid not in self.known
                                    else "")
            rows.append(("net", ssid[:34], value, ssid, secured))
        if self.enabled and not self.networks and not self.loading:
            rows.append(("none", "No networks found", ""))
        return rows

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if self.busy:
            return True
        if row[0] == "power":
            turn = "off" if self.enabled else "on"
            self.enabled = not self.enabled
            self.networks = []

            def work():
                call(["nmcli", "radio", "wifi", turn])
                time.sleep(2 if turn == "on" else 0)
                self.reload()
            background(work)
        elif row[0] == "net":
            ssid, secured = row[3], row[4]
            if row[2] == "Connected":
                return True
            if secured and (ssid not in self.known or ssid in self.failed):
                return KeyboardPanel(self.home, "Password for " + ssid[:24], self,
                                     lambda text: self.connect(ssid, text))
            self.connect(ssid, None)
        return True

    def connect(self, ssid, password):
        self.busy = True
        self.say("Connecting…")

        def work():
            try:
                if password is None and ssid in self.known:
                    ok = call(["nmcli", "-w", "25", "con", "up", "id", ssid], 35)
                else:
                    if ssid in self.known:
                        call(["nmcli", "con", "delete", "id", ssid])
                    args = ["nmcli", "-w", "25", "dev", "wifi", "connect", ssid]
                    if password:
                        args += ["password", password]
                    ok = call(args, 35)
                    if not ok:
                        # Without the right to save for every user, save for this one.
                        call(["nmcli", "con", "delete", "id", ssid])
                        ok = call(args + ["private", "yes"], 35)
                if ok:
                    self.failed.discard(ssid)
                    self.say("Connected", 6)
                else:
                    self.failed.add(ssid)
                    self.say("Could not connect", 8)
            finally:
                self.busy = False
                self.reload()
        background(work)


# ---- Bluetooth --------------------------------------------------------------

def bluetooth_powered():
    return "Powered: yes" in run(["bluetoothctl", "show"])


def bluetooth_devices(kind=None):
    """[(address, name)] of the devices BlueZ knows, or of one kind of them."""
    args = ["bluetoothctl", "devices"] + ([kind] if kind else [])
    found = []
    for line in run(args).splitlines():
        parts = line.split(" ", 2)
        if len(parts) == 3 and parts[0] == "Device":
            found.append((parts[1], parts[2].strip()))
    return found


class BluetoothPanel(ListPanel):
    name = "Bluetooth"

    def __init__(self, home):
        super().__init__(home)
        self.powered = True
        self.paired = []
        self.connected = set()
        self.found = []
        self.scan = None
        self.scan_until = 0
        self.loading = False
        self.loaded_at = 0
        self.busy = False
        self.reload()

    def reload(self):
        if self.loading:
            return
        self.loading = True

        def work():
            try:
                self.powered = bluetooth_powered()
                self.paired = bluetooth_devices("Paired")
                self.connected = {address for address, _ in bluetooth_devices("Connected")}
                if self.scanning():
                    paired = {address for address, _ in self.paired}
                    # A device with no name shows its address with dashes: skip those.
                    self.found = [(a, n) for a, n in bluetooth_devices()
                                  if a not in paired and n.replace("-", ":") != a]
            finally:
                self.loaded_at = time.time()
                self.loading = False
        background(work)

    def scanning(self):
        if self.scan and (self.scan.poll() is not None or time.time() > self.scan_until):
            self.stop_scan()
        return self.scan is not None

    def stop_scan(self):
        if self.scan:
            try:
                self.scan.terminate()
            except OSError:
                pass
            self.scan = None
            if self.status.startswith("Searching"):
                self.say("")

    def all_rows(self):
        if not self.busy and time.time() - self.loaded_at > (2 if self.scan else 5):
            self.reload()
        rows = [("power", "Bluetooth", "On" if self.powered else "Off")]
        if not self.powered:
            return rows
        for address, name in self.paired:
            rows.append(("dev", name[:34],
                         "Connected" if address in self.connected else "Not connected", address))
        for address, name in self.found if self.scan else []:
            rows.append(("new", name[:34], "Pair", address))
        rows.append(("scan", "Pair a new device", "Searching…" if self.scan else "Search"))
        return rows

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if self.busy:
            return True
        if row[0] == "power":
            turn = "off" if self.powered else "on"
            self.powered = not self.powered
            self.stop_scan()

            def work():
                if turn == "on":
                    call(["rfkill", "unblock", "bluetooth"])
                call(["bluetoothctl", "power", turn])
                self.reload()
            background(work)
        elif row[0] == "scan" and not self.scan:
            try:
                self.scan = subprocess.Popen(["bluetoothctl", "--timeout", "60", "scan", "on"],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                self.scan_until = time.time() + 60
                self.found = []
                self.say("Searching. Put the device in pairing mode")
            except OSError:
                self.say("Bluetooth is not available", 8)
        elif row[0] == "dev":
            address = row[3]
            verb = "disconnect" if address in self.connected else "connect"
            self.work(verb.capitalize() + "ing…", [["bluetoothctl", verb, address]])
        elif row[0] == "new":
            address = row[3]
            self.work("Pairing…", [["bluetoothctl", "pair", address],
                                   ["bluetoothctl", "trust", address],
                                   ["bluetoothctl", "connect", address]])
        return True

    def work(self, text, commands):
        self.busy = True
        self.say(text)

        def work():
            try:
                ok = True
                for command in commands:
                    # Trusting a device is a bonus: only pairing and connecting decide.
                    ok = (call(command, 40) or command[1] == "trust") and ok
                    if not ok:
                        break
                self.say("Done" if ok else "That did not work", 8)
            finally:
                self.busy = False
                self.reload()
        background(work)

    def back(self):
        self.stop_scan()
        return SettingsPanel(self.home)


# ---- on-screen keyboard -----------------------------------------------------

KEY_PAGES = {
    "abc": ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"],
    "ABC": ["1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"],
    "#+=": ["!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?", "`~"],
}
SPECIAL = ["Shift", "#+=", "Space", "Delete", "Done"]


class KeyboardPanel:
    """Types a line of text with the controller, then hands it to `done`."""
    animated = False
    keyboard = True
    hint = "A  Type        B  Delete, or cancel when empty"

    def __init__(self, home, title, parent, done, digits=False):
        self.home = home
        self.title = title
        self.parent = parent
        self.done = done
        self.digits = digits      # a PIN pad: numbers only, shown as dots
        self.text = ""
        self.page = "abc"
        self.row = 0 if digits else 1
        self.col = 0

    def shown(self):
        return "●" * len(self.text) if self.digits else self.text[-46:]

    def key_rows(self):
        if self.digits:
            return [list("123"), list("456"), list("789"), ["Delete", "0", "Done"]]
        special = list(SPECIAL)
        special[1] = "abc" if self.page == "#+=" else "#+="
        return [list(row) for row in KEY_PAGES[self.page]] + [special]

    def move(self, dx, dy):
        rows = self.key_rows()
        if dy:
            old = len(rows[self.row])
            self.row = (self.row + dy) % len(rows)
            # Keep roughly the same place across rows of different lengths.
            self.col = int(round(self.col * (len(rows[self.row]) - 1) / max(old - 1, 1)))
        if dx:
            self.col = (self.col + dx) % len(rows[self.row])
        self.col = max(0, min(len(rows[self.row]) - 1, self.col))

    def select(self):
        rows = self.key_rows()
        key = rows[self.row][min(self.col, len(rows[self.row]) - 1)]
        if self.digits and key.isdigit():
            if len(self.text) < 8:
                self.text += key
        elif self.row < len(rows) - 1:
            self.text += key
            if self.page == "ABC":
                self.page = "abc"
        elif key == "Shift":
            self.page = "ABC" if self.page == "abc" else "abc"
        elif key in ("#+=", "abc"):
            self.page = key
            self.col = 1
        elif key == "Space":
            self.text += " "
        elif key == "Delete":
            self.text = self.text[:-1]
        elif key == "Done":
            result = self.done(self.text) if self.text else None
            return self.parent if result is None else result
        return True

    def back(self):
        if self.text:
            self.text = self.text[:-1]
            return self
        return self.parent


# ---- profiles ---------------------------------------------------------------

def profile_needed():
    """Ask who is playing: more than one Steam account, and nobody picked yet."""
    return len(profiles.accounts()) > 1 and not os.path.exists(profiles.chosen_flag())


class ProfilePanel:
    """Who's playing? Picks the Steam account to use."""
    animated = False
    profile_picker = True
    title = "Who's playing?"

    def __init__(self, home, mandatory=False):
        self.home = home
        self.mandatory = mandatory
        self.users = profiles.accounts()
        self.focus = 0
        for i, user in enumerate(self.users):
            if user["current"]:
                self.focus = i
        self.note = ""

    @property
    def hint(self):
        return "A  Choose" if self.mandatory else "A  Choose        B  Back"

    def move(self, dx, dy):
        if dx and self.users:
            self.focus = max(0, min(len(self.users) - 1, self.focus + dx))

    def back(self):
        return self if self.mandatory else None

    def select(self):
        if not self.users:
            return False
        user = self.users[self.focus]
        if profiles.has_pin(user["id"]):
            def check(pin):
                if profiles.check_pin(user["id"], pin):
                    return self.enter(user)
                self.note = "Wrong PIN"
                return self
            return KeyboardPanel(self.home, "PIN for " + user["name"][:24], self, check,
                                 digits=True)
        return self.enter(user)

    def enter(self, user):
        try:
            open(profiles.chosen_flag(), "w").close()
        except OSError:
            pass
        if user["current"]:
            return False
        profiles.request_switch(user["account"])
        self.home.message = ("Switching to " + user["name"][:20], time.time() + 60)
        # Steam closes, the session starts again and signs in as the new profile.
        subprocess.Popen(["steam", "-shutdown"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return False


class PinPanel(ListPanel):
    name = "Profile PINs"
    hint = "A  Set or remove a PIN        B  Back"

    def all_rows(self):
        return [("pin", user["name"][:30], "PIN set" if profiles.has_pin(user["id"]) else "No PIN",
                 user) for user in profiles.accounts()] or [("none", "No Steam account yet", "")]

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if row[0] != "pin":
            return True
        user = row[3]
        if profiles.has_pin(user["id"]):
            def remove(pin):
                if profiles.check_pin(user["id"], pin):
                    profiles.set_pin(user["id"], "")
                    self.say("PIN removed", 6)
                else:
                    self.say("Wrong PIN", 6)
            return KeyboardPanel(self.home, "Current PIN for " + user["name"][:20], self, remove,
                                 digits=True)

        def save(pin):
            profiles.set_pin(user["id"], pin)
            self.say("PIN set", 6)
        return KeyboardPanel(self.home, "New PIN for " + user["name"][:20], self, save,
                             digits=True)


# ---- which streaming tiles to show ---------------------------------------------

class AppsPanel(ListPanel):
    name = "Streaming apps"
    hint = "A  Show or hide        B  Done"

    def __init__(self, home, then=None):
        super().__init__(home)
        self.then = then          # where B leads; Settings when None
        self.names = home.service_names()
        hidden = load_config().get("hidden")
        self.hidden = set(hidden) if isinstance(hidden, list) else set()

    def all_rows(self):
        return [("app", name, "Hidden" if name in self.hidden else "Shown") for name in self.names]

    def select(self):
        rows, _ = self.window()
        name = rows[self.index][1]
        self.hidden.symmetric_difference_update({name})
        save_config(hidden=sorted(self.hidden))
        self.home.reload()
        return True

    def back(self):
        return None if self.then == "home" else SettingsPanel(self.home)


# ---- background picture -------------------------------------------------------

def find_pictures():
    """Pictures the owner could use as a background: their Pictures folder,
    ~/.config/refluxos/backgrounds, and the top of any USB stick."""
    folders = [os.path.expanduser("~/Pictures"), os.path.expanduser("~/.config/refluxos/backgrounds")]
    folders += glob.glob("/run/media/*/*") + glob.glob("/run/media/*/*/Pictures")
    found = []
    for folder in folders:
        for pattern in ("*.png", "*.jpg", "*.jpeg", "*.PNG", "*.JPG", "*.webp"):
            found += glob.glob(os.path.join(folder, pattern))
    return sorted(set(found))[:200]


class BackgroundPanel(ListPanel):
    name = "Background"
    hint = "A  Use        B  Back        Pictures come from the Pictures folder or a USB stick"

    def __init__(self, home):
        super().__init__(home)
        self.pictures = find_pictures()

    def all_rows(self):
        current = load_config().get("background")
        rows = [("default", "RefluxOS", "" if current else "In use")]
        for path in self.pictures:
            rows.append(("picture", os.path.basename(path)[:40],
                         "In use" if path == current else "", path))
        return rows

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        path = row[3] if row[0] == "picture" else None
        if path and "/run/media/" in path:
            # Keep a copy, so it still works when the USB stick is gone.
            keep = os.path.expanduser("~/.config/refluxos/backgrounds")
            os.makedirs(keep, exist_ok=True)
            copy = os.path.join(keep, os.path.basename(path))
            try:
                with open(path, "rb") as src, open(copy, "wb") as dst:
                    dst.write(src.read())
                path = copy
            except OSError:
                self.say("Could not copy the picture", 6)
                return True
        save_config(background=path)
        self.home.reload()
        return True

    def back(self):
        return LookPanel(self.home)


# ---- look: colours, layout, background -----------------------------------------

class LookPanel(ListPanel):
    name = "Look"
    hint = "A  Change        B  Back"

    def all_rows(self):
        layout = dict(theme.LAYOUTS)[theme.layout()]
        picture = load_config().get("background")
        return [("theme", "Colours", "◀  %s  ▶" % theme.current()["name"]),
                ("layout", "Layout", "◀  %s  ▶" % layout),
                ("background", "Background picture",
                 os.path.basename(picture)[:28] if isinstance(picture, str) else "None")]

    def change(self, kind, step):
        if kind == "theme":
            names = theme.names()
            save_config(theme=names[(names.index(theme.current()["name"]) + step) % len(names)])
        elif kind == "layout":
            keys = [key for key, _ in theme.LAYOUTS]
            save_config(layout=keys[(keys.index(theme.layout()) + step) % len(keys)])
        else:
            return
        self.home.reload()

    def move(self, dx, dy):
        super().move(dx, dy)
        if dx:
            rows, _ = self.window()
            self.change(rows[self.index][0], 1 if dx > 0 else -1)

    def select(self):
        rows, _ = self.window()
        if rows[self.index][0] == "background":
            return BackgroundPanel(self.home)
        self.change(rows[self.index][0], 1)
        return True


# ---- play time limits ----------------------------------------------------------

class LimitsPanel(ListPanel):
    name = "Play time limits"
    hint = "A  Change        B  Back        Counts the time a game is on screen"
    fake = False

    def all_rows(self):
        people = [("1", "Ed"), ("2", "Dad")] if self.fake else limits.players()
        rows = []
        for who, name in people:
            minutes = 90 if self.fake and who == "1" else limits.limit(who)
            rows.append(("limit", name[:24], "◀  %s  ▶" % limits.describe(minutes), who))
            if minutes:
                left = 25 * 60 if self.fake else limits.remaining(who)
                rows.append(("extra", "   30 more minutes today", limits.describe_left(left), who))
        rows.append(("pin", "PIN for this screen",
                     "Set, press A to remove" if profiles.has_pin(limits.PIN_ID) else "None, press A to set"))
        return rows

    def change(self, who, step):
        choices = limits.CHOICES
        now = limits.limit(who)
        index = choices.index(now) if now in choices else 0
        limits.set_limit(who, choices[(index + step) % len(choices)])

    def move(self, dx, dy):
        super().move(dx, dy)
        if dx:
            rows, _ = self.window()
            if rows[self.index][0] == "limit":
                self.change(rows[self.index][3], 1 if dx > 0 else -1)

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if row[0] == "limit":
            self.change(row[3], 1)
        elif row[0] == "extra":
            limits.add_extra(row[3], 30)
            self.say("30 minutes added", 5)
        elif row[0] == "pin":
            if profiles.has_pin(limits.PIN_ID):
                profiles.set_pin(limits.PIN_ID, "")
                self.say("PIN removed", 5)
                return True

            def save(pin):
                profiles.set_pin(limits.PIN_ID, pin)
                self.say("PIN set", 5)
            return KeyboardPanel(self.home, "New PIN for play time limits", self, save, digits=True)
        return True


# ---- screenshots --------------------------------------------------------------

class ScreenshotsPanel:
    """Pictures taken in games, newest first, one per screen."""
    animated = False
    viewer = True
    title = "Screenshots"

    def __init__(self, home):
        self.home = home
        self.shots = steamdata.screenshot_files()
        self.index = 0

    def current(self):
        return self.shots[self.index] if self.shots else None

    @property
    def hint(self):
        if not self.shots:
            return "B  Back"
        return "%d of %d        ◀ ▶  Next        B  Back" % (self.index + 1, len(self.shots))

    def move(self, dx, dy):
        if self.shots and dx:
            self.index = (self.index + dx) % len(self.shots)

    def select(self):
        return True

    def back(self):
        return SettingsPanel(self.home)


# ---- first start --------------------------------------------------------------

def welcome_needed():
    return not os.path.exists(WELCOME_DONE)


class WelcomePanel:
    """Shown once, the first time Home starts."""
    animated = False
    title = "Welcome to RefluxOS"

    def __init__(self, home):
        self.home = home
        self.step = 0

    def lines(self):
        if self.step == 0:
            return ["Your games, streaming apps and settings are here.",
                    "Tap the Xbox button for the RefluxOS menu.",
                    "Hold it for Steam's own menu."], "A  Next"
        return ["Two more things before you play:",
                "Choose which streaming apps to show.",
                "Wi-Fi and updates are in the row of icons at the bottom."], \
            "A  Choose streaming apps        B  Skip"

    def move(self, dx, dy):
        pass

    def finish(self):
        try:
            os.makedirs(os.path.dirname(WELCOME_DONE), exist_ok=True)
            open(WELCOME_DONE, "w").close()
        except OSError:
            pass

    def select(self):
        if self.step == 0:
            self.step = 1
            return True
        self.finish()
        return AppsPanel(self.home, then="home")

    def back(self):
        if self.step == 0:
            return self
        self.finish()
        return None


# ---- game page ----------------------------------------------------------------

def time_played(minutes):
    if minutes < 0:
        return ""
    if minutes <= 0:
        return "Not played yet"
    if minutes < 60:
        return "%d minutes played" % minutes
    hours = minutes / 60.0
    return ("%.1f hours played" % hours) if hours < 100 else ("%d hours played" % hours)


def last_played(when):
    if when <= 0:
        return ""
    days = int((time.time() - when) // 86400)
    if days <= 0:
        return "Last played today"
    if days == 1:
        return "Last played yesterday"
    if days < 60:
        return "Last played %d days ago" % days
    return "Last played " + time.strftime("%B %Y", time.localtime(when))


def disk_size(size):
    if size <= 0:
        return ""
    return "%.1f GB on disk" % (size / 1e9) if size >= 1e9 else "%d MB on disk" % (size / 1e6)


def current_account():
    """The folder name under Steam's userdata of whoever is signed in, or None."""
    for user in profiles.accounts():
        if user["current"]:
            return str(int(user["id"]) - 76561197960265728)
    return None


def favourites():
    value = load_config().get("favorites")
    return [str(v) for v in value] if isinstance(value, list) else []


class GamePanel:
    """One game: its artwork, how much it was played, and what to do with it."""
    animated = True
    game_page = True
    ICONS = {"play": "play", "install": "downloads", "favourite": "heart", "achievements": "trophy",
             "steam": "external", "uninstall": "trash", "more": "apps"}

    def __init__(self, home, tile, parent=None):
        self.home = home
        self.tile = tile
        self.parent = parent
        self.appid = tile.data["appid"]
        self.title = tile.name
        self.focus = 0
        self.shortcut = bool(tile.data.get("shortcut"))
        self.missing = bool(tile.data.get("missing"))      # owned, not on this PC
        self.sure = False          # Uninstall was pressed once and waits for a second press
        self.busy = ""             # what is being done for this game right now
        self.stats = None
        self.achievements = None
        self.pinned = self.appid in favourites()
        self.hint = "A  Choose        B  Back"

        def work():
            if os.environ.get("REFLUXOS_HOME_FAKE"):
                return
            if self.shortcut or self.missing:
                # Steam keeps no page, play time or uninstaller for these.
                self.stats = {"minutes": -1, "last": tile.data.get("last", 0), "size": 0}
            else:
                self.stats = steamdata.game_stats(self.appid)
                try:
                    self.achievements = steamdata.achievements(self.appid, current_account())
                except Exception:
                    self.achievements = None
        background(work)

    @property
    def buttons(self):
        import extras
        locked = extras.restricted()        # a profile with picked games changes nothing
        if self.missing:
            return [("install", self.busy or "Install")] + ([] if locked else [("steam", "Open in Steam")])
        buttons = [("play", "Play"),
                   ("favourite", "Remove favourite" if self.pinned else "Add to favourites")]
        if self.achievements:
            buttons.append(("achievements", "Achievements"))
        buttons.append(("more", "More"))
        if not self.shortcut and not locked:
            buttons.append(("uninstall", self.busy or ("Press A again to uninstall" if self.sure
                                                       else "Uninstall")))
        return buttons

    def facts(self):
        """Short facts, each with the name of its icon."""
        if self.missing:
            return [("downloads", "Not installed")]
        if self.stats is None:
            return []
        facts = [("clock", time_played(self.stats["minutes"])), ("calendar", last_played(self.stats["last"])),
                 ("disk", disk_size(self.stats["size"]))]
        return [fact for fact in facts if fact[1]]

    def move(self, dx, dy):
        # The buttons sit side by side, so left and right choose between them.
        self.sure = False
        if dx:
            self.focus = max(0, min(len(self.buttons) - 1, self.focus + dx))

    def through_channel(self, doing, command, done, fallback):
        """Give Steam the command directly. If that does not work, show Steam's
        own screen for it, as before."""
        self.busy = doing
        home, panel = self.home, self

        def work():
            worked = False
            try:
                worked = command(self.appid)
            except Exception:
                pass
            panel.busy = ""
            if worked:
                home.toast = (done[:60], time.time() + 6)
                home.refresh_soon = time.time() + 6
            elif home.panel is panel:
                home.open_steam(fallback + self.appid)
        background(work)

    def select(self):
        self.focus = min(self.focus, len(self.buttons) - 1)
        action = self.buttons[self.focus][0]
        if self.busy:
            return True
        if action == "play":
            self.home.panel = None
            self.home.play(self.tile)
            return None
        if action == "favourite":
            pinned = favourites()
            if self.appid in pinned:
                pinned.remove(self.appid)
            else:
                pinned.append(self.appid)
            save_config(favorites=pinned)
            self.pinned = self.appid in pinned
            self.home.reload()
            return True
        if action == "achievements":
            return AchievementsPanel(self.home, self)
        if action == "more":
            import extras
            return extras.GameMorePanel(self.home, self)
        if action == "install":
            # Straight to the default drive. Without the channel, Steam shows its
            # own "where to install" question.
            self.through_channel("Starting the download", steamctl.install,
                                 "Downloading " + self.title[:36], "steam://install/")
            return True
        if action == "uninstall":
            if not self.sure:
                self.sure = True
                return True
            self.sure = False
            self.through_channel("Uninstalling", steamctl.uninstall,
                                 self.title[:36] + " was uninstalled", "steam://uninstall/")
            return True
        if action == "steam":
            self.home.open_steam("steam://nav/games/details/" + self.appid)
        else:
            # Steam asks for confirmation itself before it removes anything.
            self.home.open_steam("steam://uninstall/" + self.appid)
        return False

    def back(self):
        return self.parent


class AchievementsPanel(ListPanel):
    hint = "B  Back"

    def __init__(self, home, game):
        super().__init__(home)
        self.game = game
        self.name = "Achievements"

    def all_rows(self):
        return [("achievement", a["name"][:38], "Unlocked" if a["done"] else "Locked")
                for a in self.game.achievements or []]

    def select(self):
        return True

    def back(self):
        return self.game


# ---- all games, with search ---------------------------------------------------

class LibraryPanel:
    """Every installed game as a grid of covers. X opens the search keyboard."""
    animated = False
    library = True
    COLS = 7

    def __init__(self, home):
        self.home = home
        self.query = ""
        self.view = "all"         # all, favourites, hidden, or "c:<collection>"
        self.index = 0
        self.tiles = None

    @property
    def title(self):
        if self.query:
            return 'Games matching "%s"' % self.query[:24]
        if self.view.startswith("c:"):
            return self.view[2:]
        return {"favourites": "Favourites", "hidden": "Hidden games"}.get(self.view, "All games")

    @property
    def hint(self):
        if self.query or self.view != "all":
            return "A  Open        X  Search, sort, collections        B  Show all games"
        return "A  Open        X  Search, sort, collections        B  Back"

    def shown(self):
        """The games of the list that is showing, in the chosen order."""
        import extras
        if self.view == "hidden":
            hidden = extras.hidden_games()
            games = [g for g in self.home.every_game if str(g["appid"]) in hidden]
        else:
            # Installed games first, then the owned ones that can be downloaded.
            games = extras.sorted_games(self.home.all_games)
            if not extras.restricted():
                games += extras.visible(self.home.not_installed)
            if self.view == "favourites":
                wanted = favourites()
                games = [g for g in games if str(g["appid"]) in wanted]
            elif self.view.startswith("c:"):
                wanted = extras.collections().get(self.view[2:], [])
                games = [g for g in games if str(g["appid"]) in wanted]
        return games

    def games(self):
        if self.tiles is None:
            words = self.query.lower().split()
            games = self.shown()
            self.tiles = [self.home.game_tile(g) for g in games
                          if all(word in g["name"].lower() for word in words)]
            self.seen_missing = len(self.home.not_installed)
            self.fetch_art()
        elif getattr(self, "seen_missing", 0) != len(self.home.not_installed):
            # More downloadable games arrived: add them without moving the focus.
            focused = self.tiles[self.index].data["appid"] if self.index < len(self.tiles) else None
            self.tiles = None
            tiles = self.games()
            for i, tile in enumerate(tiles):
                if tile.data["appid"] == focused:
                    self.index = i
            return tiles
        return self.tiles

    def fetch_art(self):
        """Covers for tiles that have none yet, a few at a time."""
        tiles = [t for t in self.tiles if not t.data.get("art") and not t.data.get("shortcut")][:80]

        def work():
            for tile in tiles:
                if self.tiles is None or tile not in self.tiles:
                    return
                path = steamdata.download_art(tile.data["appid"])
                if path:
                    tile.data["art"] = path
                    tile.surface = None       # drawn again with its cover
        if tiles:
            background(work)

    def move(self, dx, dy):
        count = len(self.games())
        if not count:
            return
        target = self.index + dx + dy * self.COLS
        if dy > 0 and target >= count and self.index // self.COLS < (count - 1) // self.COLS:
            target = count - 1          # down from above a short last row
        if 0 <= target < count:
            self.index = target

    def select(self):
        tiles = self.games()
        if not tiles:
            return True
        return GamePanel(self.home, tiles[self.index], parent=self)

    def search(self):
        def search(text):
            self.query, self.index, self.tiles = text.strip(), 0, None
        return KeyboardPanel(self.home, "Search your games", self, search)

    def extra(self):
        import extras
        return extras.LibraryOptionsPanel(self.home, self)

    def back(self):
        if self.query or self.view != "all":
            self.query, self.view, self.index, self.tiles = "", "all", 0, None
            return self
        return None


# ---- friends ------------------------------------------------------------------

class FriendsPanel(ListPanel):
    name = "Friends"
    hint = "A  Open chat in Steam        B  Back"
    fake = False

    def __init__(self, home):
        super().__init__(home)
        self.people = None          # [{id, name, rank, text}]

        def work():
            import concurrent.futures
            try:
                direct = steamctl.friends() if steamctl.wanted() else None
            except Exception:
                direct = None
            if direct:
                self.people = direct       # Steam's own list, with live status
                return
            account = current_account()
            people = steamdata.friends(account)[:60] if account else []
            for person in people:
                person["rank"], person["text"] = 3, ""
            self.people = people

            def look(person):
                person["rank"], person["text"] = steamdata.friend_status(person["id"])
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                    list(pool.map(look, people))
            except RuntimeError:
                pass            # Home is closing
        background(work)

    def all_rows(self):
        rows = [("friendslist", "Open Steam's friends list", "")]
        if self.fake:
            return rows + [("friend", "Sam", "Playing Neon Drift", "1"), ("friend", "Alex", "Online", "2"),
                           ("friend", "Jo", "Offline", "3"), ("friend", "Max", "", "4")]
        if self.people is None:
            return rows + [("wait", "Looking for your friends", "")]
        if not self.people:
            return rows + [("none", "No friends found for this account yet", "")]
        for person in sorted(self.people, key=lambda f: (f["rank"], f["name"].lower())):
            rows.append(("friend", person["name"][:30], person["text"], person["id"]))
        return rows

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if row[0] == "friendslist":
            self.home.open_steam("steam://open/friends")
            return False
        if row[0] == "friend":
            self.home.open_steam("steam://friends/message/" + row[3])
            return False
        return True

    def back(self):
        return None


# ---- downloads ----------------------------------------------------------------

class DownloadsPanel(ListPanel):
    name = "Downloads"
    hint = "A  Open Steam's downloads        B  Back"

    def __init__(self, home):
        super().__init__(home)
        self.items = []
        self.loaded_at = 0
        self.loading = False

    def reload(self):
        if self.loading:
            return
        self.loading = True

        def work():
            try:
                self.items = steamdata.downloads()
            finally:
                self.loaded_at = time.time()
                self.loading = False
        background(work)

    def all_rows(self):
        if time.time() - self.loaded_at > 2:
            self.reload()
        rows = [("game", item["name"][:34], "Waiting" if item["waiting"] else "%d%%" % item["percent"])
                for item in self.items]
        return rows or [("none", "Nothing is downloading", "")]

    def select(self):
        self.home.open_steam("steam://open/downloads")
        return False

    def back(self):
        return None

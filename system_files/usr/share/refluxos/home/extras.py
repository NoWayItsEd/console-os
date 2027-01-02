"""Collections, hidden games, sorting, kid profiles, play stats and the
"What's new" screen of RefluxOS Home."""
import json
import os
import time

import limits
import panels
import profiles
from panels import KeyboardPanel, ListPanel, load_config, save_config

NEWS_FILE = "/usr/share/refluxos/whats-new.json"
SORTS = [("recent", "Last played"), ("name", "Name"), ("played", "Most played")]


# ---- what the current player may see ----------------------------------------------

def _ids(value):
    return [str(v) for v in value] if isinstance(value, list) else []


def hidden_games():
    return _ids(load_config().get("hidden_games"))


def collections():
    """{name: [appid]} in the order they were made."""
    value = load_config().get("collections")
    if not isinstance(value, dict):
        return {}
    return {str(name): _ids(ids) for name, ids in value.items()}


def allowed(who=None):
    """The games a profile may see, or None when it may see everything."""
    table = load_config().get("allowed")
    who = who or limits.player()
    if isinstance(table, dict) and isinstance(table.get(who), list):
        return _ids(table[who])
    return None


def restricted():
    return allowed() is not None


def visible(games, with_hidden=False):
    """The games for the current player: allowed ones, without the hidden ones."""
    only = allowed()
    hidden = [] if with_hidden else hidden_games()
    return [g for g in games if str(g["appid"]) not in hidden
            and (only is None or str(g["appid"]) in only)]


def sort_name():
    value = load_config().get("library_sort")
    return value if value in dict(SORTS) else "recent"


def sorted_games(games, how=None):
    how = how or sort_name()
    if how == "name":
        return sorted(games, key=lambda g: g["name"].lower())
    if how == "played":
        totals, _ = limits.stats(limits.player(), 60)
        return sorted(games, key=lambda g: (-totals.get(str(g["appid"]), 0), g["name"].lower()))
    return list(games)          # Home already keeps them by last played


# ---- X in the library: search, sort and what to show --------------------------------

class LibraryOptionsPanel(ListPanel):
    name = "Library"
    hint = "A  Choose        B  Back"

    def __init__(self, home, grid):
        super().__init__(home)
        self.grid = grid

    def all_rows(self):
        rows = [("search", "Search", ""),
                ("sort", "Sort by", "◀  %s  ▶" % dict(SORTS)[sort_name()]),
                ("view", "All games", "Showing" if self.grid.view == "all" else "", "all"),
                ("view", "Favourites", "Showing" if self.grid.view == "favourites" else "", "favourites")]
        for name in collections():
            rows.append(("view", name[:30], "Showing" if self.grid.view == "c:" + name else "", "c:" + name))
        if hidden_games() and not restricted():
            rows.append(("view", "Hidden games", "Showing" if self.grid.view == "hidden" else "", "hidden"))
        return rows

    def next_sort(self, step):
        names = [key for key, _ in SORTS]
        save_config(library_sort=names[(names.index(sort_name()) + step) % len(names)])
        self.grid.tiles = None

    def move(self, dx, dy):
        super().move(dx, dy)
        rows, _ = self.window()
        if dx and rows[self.index][0] == "sort":
            self.next_sort(1 if dx > 0 else -1)

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if row[0] == "search":
            return self.grid.search()
        if row[0] == "sort":
            self.next_sort(1)
            return True
        self.grid.view, self.grid.index, self.grid.tiles = row[3], 0, None
        self.grid.query = ""
        return self.grid

    def back(self):
        return self.grid


# ---- "More" on a game's page ----------------------------------------------------------

class GameMorePanel(ListPanel):
    hint = "A  Change        B  Back"

    def __init__(self, home, game):
        super().__init__(home)
        self.game = game
        self.name = game.title[:26]

    def all_rows(self):
        appid = self.game.appid
        rows = [("collection", name[:30], "In it" if appid in ids else "", name)
                for name, ids in collections().items()]
        rows.append(("newcollection", "New collection", ""))
        if not restricted():
            rows.append(("hide", "Show on Home again" if appid in hidden_games() else "Hide this game", ""))
            if not self.game.shortcut:
                rows.append(("friendslist", "Open in Steam", ""))
        return rows

    def toggle(self, name):
        table = collections()
        ids = table.setdefault(name, [])
        if self.game.appid in ids:
            ids.remove(self.game.appid)
            if not ids:
                del table[name]              # an empty collection goes away
        else:
            ids.append(self.game.appid)
        save_config(collections=table or None)

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if row[0] == "collection":
            self.toggle(row[3])
        elif row[0] == "newcollection":
            def make(text):
                name = text.strip()[:30]
                if name and name not in collections():
                    self.toggle(name)
            return KeyboardPanel(self.home, "Name of the collection", self, make)
        elif row[0] == "hide":
            hidden = hidden_games()
            if self.game.appid in hidden:
                hidden.remove(self.game.appid)
            else:
                hidden.append(self.game.appid)
            save_config(hidden_games=hidden or None)
            self.home.reload()
        elif row[0] == "friendslist":
            self.home.open_steam("steam://nav/games/details/" + self.game.appid)
            return False
        return True

    def back(self):
        return self.game


# ---- kid and guest profiles: only the games you allow -------------------------------

class AllowedPanel(ListPanel):
    """Pick a profile, then the games it may see."""
    name = "Allowed games"
    hint = "A  Choose        B  Back"
    fake = False

    def people(self):
        return [("1", "Alex"), ("2", "Sam")] if self.fake else limits.players()

    def all_rows(self):
        rows = []
        for who, name in self.people():
            only = ["1", "2"] if self.fake and who == "2" else allowed(who)
            text = "Every game" if only is None else "%d game%s" % (len(only), "" if len(only) == 1 else "s")
            rows.append(("friend", name[:24], text, who))
        return rows

    def select(self):
        rows, _ = self.window()
        return AllowedGamesPanel(self.home, rows[self.index][3], rows[self.index][1], self)


class AllowedGamesPanel(ListPanel):
    hint = "A  Change        B  Back"

    def __init__(self, home, who, name, parent):
        super().__init__(home)
        self.who, self.parent = who, parent
        self.name = name[:20]

    def all_rows(self):
        only = allowed(self.who)
        rows = [("lock", "Only the games picked below", "On" if only is not None else "Off")]
        if only is not None:
            rows += [("sized", g["name"][:34], "Allowed" if str(g["appid"]) in only else "", str(g["appid"]))
                     for g in sorted(self.home.every_game, key=lambda g: g["name"].lower())]
        return rows

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        table = load_config().get("allowed")
        table = dict(table) if isinstance(table, dict) else {}
        if row[0] == "lock":
            if self.who in table:
                del table[self.who]
            else:
                table[self.who] = []
        else:
            ids = _ids(table.get(self.who))
            if row[3] in ids:
                ids.remove(row[3])
            else:
                ids.append(row[3])
            table[self.who] = ids
        save_config(allowed=table or None)
        self.home.reload()
        return True

    def back(self):
        return self.parent


# ---- play stats ---------------------------------------------------------------------

def hours_text(seconds):
    minutes = int(seconds // 60)
    if minutes < 60:
        return "%d min" % minutes
    return "%d h %02d min" % (minutes // 60, minutes % 60)


class StatsPanel(ListPanel):
    """This week for one profile; left and right change the profile."""
    hint = "◀ ▶  Profile        B  Back"
    fake = False

    def __init__(self, home):
        super().__init__(home)
        self.people = limits.players()
        now = limits.player()
        ids = [who for who, _ in self.people]
        self.person = ids.index(now) if now in ids else 0

    @property
    def name(self):
        if self.fake:
            return "This week"
        return "This week  ·  %s" % self.people[self.person][1][:16] if len(self.people) > 1 else "This week"

    def all_rows(self):
        if self.fake:
            games = {"1": 5 * 3600 + 1200, "0": 3 * 3600, "2": 2400}
            daily = [("", s) for s in (3600, 0, 5400, 1800, 7200, 9000, 4800)]
            names = {"1": "Neon Drift", "0": "Ember Peaks", "2": "Deep Tide"}
        else:
            games, daily = limits.stats(self.people[self.person][0])
            names = {str(g["appid"]): g["name"] for g in self.home.every_game}
        total = sum(seconds for _, seconds in daily)
        if not total:
            return [("extra", "Nothing played this week yet", "")]
        days = len([1 for _, seconds in daily if seconds >= 60])
        best = max(daily, key=lambda d: d[1])
        rows = [("extra", "Time played", hours_text(total)),
                ("calendar", "Days played", "%d of 7" % days),
                ("achievement", "Longest day", hours_text(best[1]))]
        for appid, seconds in sorted(games.items(), key=lambda item: -item[1])[:6]:
            if seconds >= 60:
                rows.append(("sized", names.get(appid, "Game %s" % appid)[:30], hours_text(seconds)))
        return rows

    def move(self, dx, dy):
        super().move(dx, dy)
        if dx and len(self.people) > 1:
            self.person = (self.person + dx) % len(self.people)

    def select(self):
        return True


# ---- what's new, and playing on another screen ----------------------------------------

def news():
    """[{"date": ..., "items": [...]}], newest first."""
    try:
        with open(NEWS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return [entry for entry in data if isinstance(entry, dict) and entry.get("items")]
    except (OSError, ValueError, TypeError):
        return []


def news_unseen():
    """True when this version brought something the user has not been shown."""
    entries = news()
    if not entries:
        return False
    return load_config().get("seen_news") != entries[0].get("date")


def mark_news_seen():
    """On a fresh install nothing is "new" to someone who just arrived."""
    entries = news()
    if entries:
        save_config(seen_news=entries[0].get("date"))


class TextPanel:
    """A sheet of plain text."""
    animated = False
    focus = -1
    hint = "A or B  Close"

    def __init__(self, home, title, lines, parent=None):
        self.home, self.title, self.text, self.parent = home, title, lines, parent

    def lines(self):
        return self.text, self.hint

    def move(self, dx, dy):
        pass

    def select(self):
        return self.parent if self.parent is not None else False

    def back(self):
        return self.parent


def news_panel(home, parent=None):
    entries = news()
    if entries:
        save_config(seen_news=entries[0].get("date"))
    lines = [entries[0].get("title", "New in this update")] if entries else ["Nothing new yet"]
    for entry in entries[:1]:
        lines += ["·  " + str(item) for item in entry["items"][:6]]
    return TextPanel(home, "What's new", lines, parent)


def stream_panel(home, parent=None):
    return TextPanel(home, "Play on another screen", [
        "Your games can play on a phone, tablet or laptop in the house.",
        "1.  Install the free Steam Link app on that device.",
        "2.  Open it while this PC is on. It finds this PC by itself.",
        "3.  Type the code it shows here when Steam asks for it.",
        "The game runs on this PC and the picture goes to the other screen, so this TV is busy while you play there.",
    ], parent)

"""The store inside RefluxOS Home: what is on sale, popular and new on Steam,
a search and the wishlist, limited to games Steam rates Verified or Playable
with a controller. Buying itself happens on Steam's own page."""
import html
import json
import re
import time
import urllib.parse
import urllib.request

import panels
import steamdata
from panels import KeyboardPanel, LibraryPanel, ListPanel, background

STORE = "https://store.steampowered.com/api/"
LISTS = [("specials", "On sale"), ("top_sellers", "Popular now"), ("new_releases", "New"),
         ("free", "Free to play"), ("wishlist", "Your wishlist")]
# Steam's full search, 100 games a list (the front page only names about ten each).
SEARCH = "https://store.steampowered.com/search/results/?json=1&category1=998&count=100&start=0&l=english"
SEARCHES = {"specials": "&specials=1", "top_sellers": "&filter=topsellers",
            "new_releases": "&sort_by=Released_DESC&filter=popularnew", "free": "&maxprice=free&filter=topsellers"}
SIGNS = {"USD": "$", "CAD": "$", "AUD": "$", "EUR": "€", "GBP": "£"}


def fetch(url, timeout=10):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def price_text(cents, currency="", discount=0):
    """"$12.99", "-50%  $9.99" or "Free"."""
    try:
        cents = int(cents)
    except (TypeError, ValueError):
        return ""
    if cents <= 0:
        return "Free"
    amount = "%d.%02d" % (cents // 100, cents % 100)
    sign = SIGNS.get(str(currency).upper())
    text = sign + amount if sign else ("%s %s" % (amount, currency)).strip()
    return "-%d%%  %s" % (discount, text) if discount else text


def _game(appid, name, price):
    return {"appid": str(appid), "name": str(name), "art": None, "missing": True, "strip": price or " "}


def parse_featured(data):
    """{list name: [game]} from Steam's "featuredcategories" answer."""
    found = {}
    for key, _ in LISTS:
        block = data.get(key) if isinstance(data, dict) else None
        games, seen = [], set()
        for item in (block.get("items") if isinstance(block, dict) else None) or []:
            if not isinstance(item, dict) or item.get("type", 0) != 0 or not item.get("id"):
                continue                # bundles and packages have no page of their own
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            games.append(_game(item["id"], item.get("name", ""),
                               price_text(item.get("final_price"), item.get("currency", ""),
                                          item.get("discount_percent") or 0)))
        found[key] = games
    return found


def parse_search(data):
    games = []
    for item in (data.get("items") if isinstance(data, dict) else None) or []:
        if not isinstance(item, dict) or item.get("type") != "app" or not item.get("id"):
            continue
        price = item.get("price") if isinstance(item.get("price"), dict) else {}
        initial, final = price.get("initial") or 0, price.get("final")
        discount = int(round(100 - 100.0 * final / initial)) if initial and final and final < initial else 0
        games.append(_game(item["id"], item.get("name", ""),
                           price_text(final, price.get("currency", ""), discount) if price else ""))
    return games


def parse_details(data, appid):
    """(name, price text, short description) from Steam's "appdetails" answer, or None."""
    entry = data.get(str(appid)) if isinstance(data, dict) else None
    if not isinstance(entry, dict) or not entry.get("success") or not isinstance(entry.get("data"), dict):
        return None
    info = entry["data"]
    price = info.get("price_overview") if isinstance(info.get("price_overview"), dict) else None
    if info.get("is_free"):
        text = "Free"
    elif price:
        text = price_text(price.get("final"), price.get("currency", ""), price.get("discount_percent") or 0)
    else:
        text = ""
    about = html.unescape(re.sub(r"<[^>]+>", " ", str(info.get("short_description") or "")))
    return str(info.get("name") or ""), text, " ".join(about.split())[:330]


def parse_big_search(data):
    """Games from Steam's search page answer: names, with the number inside the picture's address."""
    games, seen = [], set()
    for item in (data.get("items") if isinstance(data, dict) else None) or []:
        if not isinstance(item, dict):
            continue
        found = re.search(r"/apps/(\d+)/", str(item.get("logo") or ""))
        if found and item.get("name") and found.group(1) not in seen:
            seen.add(found.group(1))
            games.append(_game(found.group(1), item["name"], ""))
    return games


def big_list(view):
    return parse_big_search(fetch(SEARCH + SEARCHES[view]))


def parse_prices(data):
    """{appid: price text} from an "appdetails" answer that was asked for prices only."""
    prices = {}
    for appid, entry in (data.items() if isinstance(data, dict) else []):
        info = entry.get("data") if isinstance(entry, dict) and entry.get("success") else None
        price = info.get("price_overview") if isinstance(info, dict) else None
        if isinstance(price, dict):
            prices[str(appid)] = price_text(price.get("final"), price.get("currency", ""),
                                            price.get("discount_percent") or 0)
    return prices


def prices_for(appids):
    """Prices of many games, fifty a question."""
    prices = {}
    for start in range(0, len(appids), 50):
        ids = ",".join(appids[start:start + 50])
        try:
            prices.update(parse_prices(fetch(STORE + "appdetails?filters=price_overview&appids=" + ids)))
        except Exception:
            break
    return prices


def rated_for_controller(games, progress, still_wanted):
    """Keep the games Steam rates Verified or Playable, asking several at a time.
    Ratings are remembered, so a list fills at once the second time."""
    from concurrent.futures import ThreadPoolExecutor
    try:
        with open(steamdata.COMPAT_CACHE, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    unknown = [g for g in games if g["appid"] not in cache]

    def good():
        return [g for g in games if cache.get(g["appid"]) in steamdata.COMPAT_GOOD]
    progress(good())
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for count, (game, rating) in enumerate(zip(unknown, pool.map(
                    lambda g: steamdata.compat_rating(g["appid"]), unknown)), 1):
                if rating is not None:
                    cache[game["appid"]] = rating
                if not still_wanted():
                    break
                if rating in steamdata.COMPAT_GOOD or count % 10 == 0:
                    progress(good())
    except RuntimeError:
        pass
    if unknown:
        steamdata._save_json(steamdata.COMPAT_CACHE, cache)
    return good()


def featured():
    return parse_featured(fetch(STORE + "featuredcategories?l=english"))


def search(term):
    return parse_search(fetch(STORE + "storesearch/?l=english&term=" + urllib.parse.quote(term)))


def details(appid):
    return parse_details(fetch(STORE + "appdetails?l=english&appids=%s" % appid), appid)


def wishlist(steamid, limit=40):
    """The signed-in player's wishlist (it has to be public on Steam)."""
    data = fetch("https://api.steampowered.com/IWishlistService/GetWishlist/v1/?steamid=%s" % steamid)
    items = (data.get("response") or {}).get("items") if isinstance(data, dict) else None
    items = sorted([i for i in items or [] if isinstance(i, dict) and i.get("appid")],
                   key=lambda i: i.get("priority") or 9999)
    games = []
    for item in items[:limit]:
        try:
            info = details(item["appid"])
        except Exception:
            info = None
        if info and info[0]:
            games.append(_game(item["appid"], info[0], info[1]))
        time.sleep(0.3)
    return games


# ---- the screens --------------------------------------------------------------------

class StorePanel(LibraryPanel):
    """A grid like "All games", filled from the store."""
    fake = False

    def __init__(self, home, view="specials"):
        super().__init__(home)
        self.view = view
        self.items = []
        self.state = "Loading"
        self.lists = None           # Steam's front-page picks, the fallback, asked once
        self.cache = {}             # view: games already found this visit
        self.load()

    @property
    def title(self):
        name = 'Store: "%s"' % self.query[:20] if self.query else "Store  ·  " + dict(LISTS)[self.view]
        return "%s  ·  %s" % (name, self.state) if self.state else name

    @property
    def hint(self):
        return "A  Open        X  Search and other lists        B  Back"

    def load(self):
        """Fetch the list that is showing, then keep the controller-friendly games."""
        self.items, self.tiles, self.index, self.state = [], None, 0, "Loading"
        view, query = self.view, self.query
        if self.fake:
            import os
            names = ["Starfall", "Pinewood", "Dune Runner", "Frostline", "Deep Tide", "Neon Drift"]
            prices = ["-50%  $9.99", "$24.99", "Free", "-20%  $15.99", "$12.99", "-75%  $4.99"]
            ids = [3, 4, 5, 6, 2, 1]
            art = os.environ.get("REFLUXOS_HOME_ART")
            self.items = [_game(i, n, p) for i, n, p in zip(ids, names, prices)]
            for item in self.items:
                item["art"] = "%s/%s.cover.png" % (art, item["appid"]) if art else None
            self.state = ""
            return

        def wanted():
            return (self.view, self.query) == (view, query) and self.home.panel is not None

        def show(games):
            if (self.view, self.query) == (view, query):
                # Keep the focus on the same game while the list grows.
                focused = self.items[self.index]["appid"] if self.index < len(self.items) else None
                self.items, self.tiles = games, None
                for i, game in enumerate(games):
                    if game["appid"] == focused:
                        self.index = i

        if not query and view in self.cache:
            self.items, self.state = self.cache[view], ""
            return

        def work():
            try:
                if query:
                    games = search(query)
                elif view == "wishlist":
                    who = [u["id"] for u in panels.profiles.accounts() if u["current"]]
                    games = wishlist(who[0]) if who else []
                else:
                    try:
                        games = big_list(view)
                    except Exception:
                        games = []
                    if not games and view != "free":
                        if self.lists is None:
                            self.lists = featured()
                        games = self.lists.get(view, [])
            except Exception:
                if (self.view, self.query) == (view, query):
                    self.state = "Could not reach the store"
                return
            owned = {str(g["appid"]) for g in self.home.every_game}
            games = [g for g in games if g["appid"] not in owned]
            if panels.load_config().get("all_downloads") is not True:
                games = rated_for_controller(games, show, wanted)
            missing = [g["appid"] for g in games if not g["strip"].strip()]
            if missing and view != "free":
                prices = prices_for(missing)
                games = [dict(g, strip=prices.get(g["appid"], g["strip"])) for g in games]
            elif view == "free":
                games = [dict(g, strip="Free") for g in games]
            show(games)
            if (self.view, self.query) == (view, query):
                self.state = "" if games else "Nothing here for a controller right now"
                if games and not query:
                    self.cache[view] = games
        background(work)

    def shown(self):
        return list(self.items)

    def games(self):
        if self.tiles is None:
            self.tiles = []
            for game in self.items:
                tile = self.home.game_tile(game)
                tile.data["strip"] = game["strip"]
                if not tile.data.get("art"):
                    try:                    # a cover fetched before is used at once
                        tile.data["art"] = steamdata.find_art(game["appid"])
                    except Exception:
                        pass
                self.tiles.append(tile)
            self.fetch_art()
        return self.tiles

    def select(self):
        tiles = self.games()
        if not tiles:
            return True
        return StoreGamePanel(self.home, tiles[self.index], self)

    def search(self):
        def go(text):
            self.query = text.strip()
            self.load()
        return KeyboardPanel(self.home, "Search the store", self, go)

    def extra(self):
        return StoreOptionsPanel(self.home, self)

    def back(self):
        if self.query:
            self.query = ""
            self.load()
            return self
        return None


class StoreOptionsPanel(ListPanel):
    name = "Store"
    hint = "A  Choose        B  Back"

    def __init__(self, home, grid):
        super().__init__(home)
        self.grid = grid

    def all_rows(self):
        rows = [("search", "Search the store", "")]
        rows += [("view", name, "Showing" if self.grid.view == key and not self.grid.query else "", key)
                 for key, name in LISTS]
        rows.append(("friendslist", "Open Steam's full store", ""))
        return rows

    def select(self):
        rows, _ = self.window()
        row = rows[self.index]
        if row[0] == "search":
            return self.grid.search()
        if row[0] == "friendslist":
            self.home.open_steam("steam://store")
            return False
        self.grid.view, self.grid.query = row[3], ""
        self.grid.load()
        return self.grid

    def back(self):
        return self.grid


class StoreGamePanel(ListPanel):
    """One game from the store: price, what it is, and the way to Steam's page to buy it."""
    hint = "A  Choose        B  Back"

    def __init__(self, home, tile, parent):
        super().__init__(home)
        self.tile, self.parent = tile, parent
        self.name = tile.name[:26]
        self.price = tile.data.get("strip", "").strip()
        self.note = ""
        appid = tile.data["appid"]

        def work():
            try:
                info = details(appid)
            except Exception:
                info = None
            if info:
                self.price = info[1] or self.price
                self.note = info[2]
        if not getattr(parent, "fake", False):
            background(work)
        else:
            self.note = "A quiet fishing town, a boat of your own and a sea full of things that glow at night."

    def all_rows(self):
        return [("store", "Buy on Steam", self.price),
                ("dev", "Works with a controller", "Rated by Steam")]

    def select(self):
        rows, _ = self.window()
        if rows[self.index][0] == "store":
            self.home.open_steam("steam://store/" + self.tile.data["appid"])
            return False
        return True

    def back(self):
        return self.parent

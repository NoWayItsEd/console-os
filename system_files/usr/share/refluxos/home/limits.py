"""Daily play time limits, one per profile. Set in Settings > Play time limits.

The session counts the time a game is on screen; Home refuses to start a game
when the day's time is used up."""
import json
import os
import time

import profiles

CONFIG = os.path.expanduser("~/.config/refluxos/home.json")
STATE = os.path.expanduser("~/.local/state/refluxos/played.json")
CHOICES = [None, 30, 60, 90, 120, 180, 240]      # minutes a day
PIN_ID = "limits"                                # the PIN that guards the settings


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def players():
    """[(id, name)]: the Steam accounts here, or one entry for everyone."""
    found = [(user["id"], user["name"]) for user in profiles.accounts()]
    return found or [("everyone", "Everyone")]


def player():
    """The id of whoever is playing now."""
    users = profiles.accounts()
    for user in users:
        if user["current"]:
            return user["id"]
    return users[0]["id"] if users else "everyone"


def limit(who):
    """Minutes a day, or None for no limit."""
    value = _load(CONFIG).get("limits", {})
    value = value.get(who) if isinstance(value, dict) else None
    return value if isinstance(value, int) and value > 0 else None


def set_limit(who, minutes):
    config = _load(CONFIG)
    table = config.get("limits") if isinstance(config.get("limits"), dict) else {}
    if minutes:
        table[who] = int(minutes)
    else:
        table.pop(who, None)
    config["limits"] = table
    _save(CONFIG, config)


def _today():
    state = _load(STATE)
    day = time.strftime("%Y-%m-%d")
    if state.get("day") != day:
        state = {"day": day, "seconds": {}, "extra": {}}
    state.setdefault("seconds", {})
    state.setdefault("extra", {})
    return state


def played(who):
    return int(_today()["seconds"].get(who, 0))


def add_played(who, seconds):
    state = _today()
    state["seconds"][who] = state["seconds"].get(who, 0) + seconds
    _save(STATE, state)


def add_extra(who, minutes):
    """More time for today only."""
    state = _today()
    state["extra"][who] = state["extra"].get(who, 0) + minutes
    _save(STATE, state)


def remaining(who):
    """Seconds left today, or None when there is no limit."""
    minutes = limit(who)
    if minutes is None:
        return None
    state = _today()
    return (minutes + state["extra"].get(who, 0)) * 60 - int(state["seconds"].get(who, 0))


def describe(minutes):
    if not minutes:
        return "No limit"
    if minutes < 60:
        return "%d minutes a day" % minutes
    hours = minutes / 60.0
    return ("%g hours a day" % hours) if hours != 1 else "1 hour a day"


def describe_left(seconds):
    if seconds <= 0:
        return "no time left today"
    minutes = (seconds + 59) // 60
    if minutes < 60:
        return "%d min left today" % minutes
    return "%d h %02d min left today" % (minutes // 60, minutes % 60)


# ---- play stats: who played what, per day -------------------------------------

STATS = os.path.expanduser("~/.local/state/refluxos/stats.json")


def add_stat(who, appid, seconds):
    """Remember `seconds` of play of one game today. Days older than 60 are dropped."""
    data = _load(STATS)
    days = data.setdefault(who, {})
    today = time.strftime("%Y-%m-%d")
    day = days.setdefault(today, {})
    day[str(appid)] = day.get(str(appid), 0) + seconds
    oldest = time.strftime("%Y-%m-%d", time.localtime(time.time() - 60 * 86400))
    for name in [d for d in days if d < oldest]:
        del days[name]
    _save(STATS, data)


def stats(who, days=7):
    """(seconds per game, seconds per day) over the last `days` days, today included."""
    data = _load(STATS).get(who, {})
    games, daily = {}, []
    for back in range(days - 1, -1, -1):
        name = time.strftime("%Y-%m-%d", time.localtime(time.time() - back * 86400))
        day = data.get(name, {}) if isinstance(data.get(name, {}), dict) else {}
        daily.append((name, sum(day.values())))
        for appid, seconds in day.items():
            games[appid] = games.get(appid, 0) + seconds
    return games, daily

"""NSE cash market clock. All times are naive India time (UTC+5:30, no daylight saving)."""

import datetime
import json
import os

import upstox

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
OPEN = datetime.time(9, 15)
CLOSE = datetime.time(15, 30)


def now():
    return datetime.datetime.now(IST).replace(tzinfo=None, microsecond=0)


def clock_label(t):
    """datetime or time -> '10:15 AM'."""
    return "%d:%02d %s" % (t.hour % 12 or 12, t.minute, "AM" if t.hour < 12 else "PM")


def day_label(d):
    return "%s %s" % (d.strftime("%a"), d.isoformat())


def load_holidays(cache_dir="trader/cache"):
    """The year's NSE holidays from Upstox, cached once a month."""
    path = os.path.join(cache_dir, "holidays-%s.json" % now().strftime("%Y-%m"))
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    out = upstox.holidays()
    os.makedirs(cache_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    return out


def trading_day(d, holidays):
    """(is_trading_day, reason)."""
    if d.weekday() >= 5:
        return False, "weekend"
    name = holidays.get(d.isoformat())
    if name:
        return False, "NSE holiday: " + name
    return True, ""

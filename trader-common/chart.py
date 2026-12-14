"""5-minute and 1-minute NSE bars for one symbol, from Upstox or a saved file.

A bar is {"t": unix seconds of its start, "o", "h", "l", "c", "v"}. A saved
(offline) file is {"symbol": "X", "candles": [[iso_time, o, h, l, c, v, oi]]},
the candle rows exactly as Upstox sends them, .json or .json.gz.
"""

import datetime
import gzip
import json
import os

import upstox

EPOCH = datetime.datetime(1970, 1, 1)
IST_OFFSET = datetime.timedelta(hours=5, minutes=30)
CACHE = "trader/cache"
MAX_DAYS = 30  # Upstox gives at most a month of 1 to 15 minute candles a request


class ChartError(Exception):
    pass


def to_ist(utc):
    return utc.replace(tzinfo=None) + IST_OFFSET


def ist_to_utc(local):
    return local - IST_OFFSET


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0, tzinfo=None)


def _bars(series):
    out = []
    for t, o, h, l, c, v in zip(series["t"], series["o"], series["h"], series["l"], series["c"], series["v"]):
        if c is None:
            continue
        out.append({"t": int((ist_to_utc(t) - EPOCH).total_seconds()), "o": float(o), "h": float(h),
                    "l": float(l), "c": float(c), "v": int(v or 0)})
    return out


def read_offline(path, sym):
    if os.path.isdir(path):
        for name in (sym + ".json", sym + ".json.gz"):
            if os.path.exists(os.path.join(path, name)):
                path = os.path.join(path, name)
                break
        else:
            raise ChartError("no offline file for %s in %s" % (sym, path))
    if not os.path.exists(path):
        raise ChartError("no offline file %s" % path)
    opener = gzip.open if path.endswith(".gz") else open
    try:
        with opener(path, "rt", encoding="utf-8") as fh:
            doc = json.load(fh)
        held = str(doc.get("symbol") or sym).upper()
        bars = _bars(upstox.series(doc["candles"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ChartError("could not read %s: %s" % (path, e))
    if held != sym:
        raise ChartError("the chart file holds %s, not %s" % (held, sym))
    return bars


def info(sym):
    """{"key", "name", "tick"} for an NSE share."""
    try:
        known = upstox.instruments(CACHE)
    except upstox.UpstoxError as e:
        raise ChartError(str(e))
    if sym not in known:
        raise ChartError("%s is not an NSE share symbol" % sym)
    return known[sym]


def bars(sym, interval="5m", day=None, days_back=0, offline=None):
    """Bars for `day` (default today, India) and the `days_back` calendar days before it, oldest first."""
    sym = sym.upper()
    if offline:
        return read_offline(offline, sym)
    today = to_ist(utc_now()).date()
    day = day or today
    minutes = int(interval.rstrip("m"))
    key = info(sym)["key"]
    out = {}
    try:
        start = day - datetime.timedelta(days=days_back)
        end = min(day, today - datetime.timedelta(days=1))
        while start <= end:
            stop = min(end, start + datetime.timedelta(days=MAX_DAYS - 1))
            for b in _bars(upstox.history(key, "minutes", minutes, start, stop)):
                out[b["t"]] = b
            start = stop + datetime.timedelta(days=1)
        if day >= today:
            for b in _bars(upstox.intraday(key, minutes)):
                out[b["t"]] = b
    except upstox.UpstoxError as e:
        raise ChartError(str(e))
    return [out[t] for t in sorted(out)]

#!/usr/bin/env python3
"""Chart Scanner for trader-scanner: NSE cash stocks, Upstox data. Standard library only.

    python3 scan.py universe                  # most traded NSE shares -> trader/universe.txt
    python3 scan.py daily                     # daily setups -> trader/watchlist.json
    python3 scan.py daily --symbols RELIANCE,TCS,INFY
    python3 scan.py orb                       # after 9:35 AM IST: opening-range breakouts so far
    python3 scan.py orb --at 10:15 --or-minutes 15
    python3 scan.py orb --now "2026-12-11 10:15"   # replay a past session

universe  NSE's instrument list (company shares only, no ETFs), one bulk quote per
          500 symbols, then the --size (500) with the highest turnover today.
          Run it during or after a session, when there is volume to rank.
daily     Setups from daily closes: breakout_20d, bull_flag, reclaim_ma20,
          oversold, oversold_bounce. One candle request per symbol, cached.
orb       Opening range (9:15 on, 15 minutes by default) from 5-minute candles.
          A hit is the first completed bar to CLOSE above the range high. One
          request per symbol, the --max-symbols (200) most traded.

A scan is a list of charts that match a rule, not a list of stocks to buy.
Exit code 0 when the scan found something, 1 when it did not or could not run.
"""

import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trader-common"))
import nse
import upstox

BAR_MIN = 5
MIN_DAILY_BARS = 30
HISTORY_DAYS = 120
DEFAULT_UNIVERSE = "trader/universe.txt"
CACHE = "trader/cache"
NOTE = "A scan is a list of charts that match a rule, not a list of stocks to buy."

SETUPS = [
    ("breakout_20d", "20-day closing-high breakout"),
    ("bull_flag", "bull flag"),
    ("reclaim_ma20", "reclaimed the 20-day average"),
    ("oversold", "oversold (RSI under 30)"),
    ("oversold_bounce", "oversold bounce"),
]
LABEL = dict(SETUPS)


class ScanError(Exception):
    pass


# ---------------------------------------------------------------- setups

def rsi(closes, n=14):
    """Wilder's RSI on closes (the same math as the reel's refs/scan.py)."""
    if len(closes) < n + 1:
        return None
    g = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    lo = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    ag, al = sum(g[:n]) / n, sum(lo[:n]) / n
    for i in range(n, len(g)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + lo[i]) / n
    return 100 - 100 / (1 + ag / al) if al else 100.0


def find_setups(closes):
    """closes (oldest first, >= 30) -> (setup keys, numbers)."""
    c = closes
    last = c[-1]
    hi20 = max(c[-21:-1])
    ma20 = sum(c[-20:]) / 20.0
    ma20_prev = sum(c[-21:-1]) / 20.0
    run = c[-6] / c[-16] - 1
    rng5 = (max(c[-5:]) - min(c[-5:])) / last
    r = rsi(c)
    r_prev = rsi(c[:-1])
    tags = []
    if last > hi20:
        tags.append("breakout_20d")
    if run > 0.10 and rng5 < 0.05:
        tags.append("bull_flag")
    if c[-2] < ma20_prev and last > ma20:
        tags.append("reclaim_ma20")
    if r is not None and r < 30:
        tags.append("oversold")
    if r_prev is not None and r_prev < 30 and last > c[-2]:
        tags.append("oversold_bounce")
    return tags, {"rsi": r, "rsi_prev": r_prev, "high20": hi20, "ma20": ma20,
                  "run_pct": run * 100, "range5_pct": rng5 * 100}


def complete_days(series, now):
    """[(date, close, volume)] of finished daily bars: today counts only after 15:30."""
    out = []
    for t, c, v in zip(series["t"], series["c"], series["v"]):
        d = t.date()
        if d > now.date() or (d == now.date() and now.time() < nse.CLOSE):
            continue
        out.append((d, float(c), v or 0))
    return out


def scan_daily(data, symbols, now, min_price, min_volume):
    """Pure. data = {SYM: series}. Returns (hits, counts, last_date)."""
    hits, last_date = [], None
    counts = {"requested": len(symbols), "fetched": 0, "illiquid": 0, "short": 0, "scanned": 0}
    for sym in symbols:
        if not data.get(sym):
            continue
        counts["fetched"] += 1
        bars = complete_days(data[sym], now)
        if len(bars) < MIN_DAILY_BARS:
            counts["short"] += 1
            continue
        d_last, price, vol = bars[-1]
        if price < min_price or vol < min_volume:
            counts["illiquid"] += 1
            continue
        counts["scanned"] += 1
        last_date = max(last_date or d_last, d_last)
        tags, nums = find_setups([c for _, c, _ in bars])
        if tags:
            hits.append({"symbol": sym, "setups": tags, "price": round(price, 2),
                         "close_date": d_last.isoformat(), "rsi": round(nums["rsi"], 1), "volume": int(vol)})
    hits.sort(key=lambda h: (-(h["price"] * h["volume"]), h["symbol"]))  # most rupees traded first
    counts["hits"] = len(hits)
    return hits, counts, last_date


# ---------------------------------------------------------------- opening-range breakout

def slot(day, k):
    return datetime.datetime.combine(day, nse.OPEN) + datetime.timedelta(minutes=BAR_MIN * k)


def session_bars(series, day, cutoff):
    """5-minute bars of `day` that are complete at `cutoff`."""
    out = []
    for t, h, l, c in zip(series["t"], series["h"], series["l"], series["c"]):
        if t.date() != day or t.time() < nse.OPEN or t.time() >= nse.CLOSE:
            continue
        if t + datetime.timedelta(minutes=BAR_MIN) > cutoff:
            continue
        out.append({"start": t, "h": float(h), "l": float(l), "c": float(c)})
    return out


def usable(bars, day, cutoff, n_range):
    """Every slot from 9:15 to the cutoff is there, and at least the range."""
    end = min(cutoff, datetime.datetime.combine(day, nse.CLOSE))
    want = int((end - slot(day, 0)).total_seconds() // (BAR_MIN * 60))
    if want < n_range or len(bars) != want:
        return False
    return all(b["start"] == slot(day, k) for k, b in enumerate(bars))


def orb_hit(bars, n_range):
    """The first completed bar to CLOSE above the range high."""
    rng = bars[:n_range]
    oh, ol = max(b["h"] for b in rng), min(b["l"] for b in rng)
    for b in bars[n_range:]:
        if b["c"] > oh:
            closes_at = b["start"] + datetime.timedelta(minutes=BAR_MIN)
            return {"price": round(b["c"], 2), "at": nse.clock_label(closes_at),
                    "bar_start": b["start"].strftime("%H:%M"), "or_high": round(oh, 2), "or_low": round(ol, 2),
                    "pct_over": round((b["c"] / oh - 1) * 100, 2)}
    return None


def orb_window(now, day, at, or_minutes, until, holidays):
    """-> cutoff, or raise ScanError with the plain message."""
    if or_minutes < BAR_MIN or or_minutes % BAR_MIN or or_minutes > 120:
        raise ScanError("--or-minutes wants a multiple of 5 from 5 to 120 (15 is the classic)")
    ok, why = nse.trading_day(day, holidays)
    if not ok:
        raise ScanError("No session on %s (%s): the market is closed." % (nse.day_label(day), why))
    range_end = slot(day, or_minutes // BAR_MIN)
    first_close = range_end + datetime.timedelta(minutes=BAR_MIN)
    close_dt = datetime.datetime.combine(day, nse.CLOSE)
    cutoff = datetime.datetime.combine(day, at) if at else now.replace(second=0)
    if cutoff > now:
        raise ScanError("%s is later than now (%s IST)." % (nse.clock_label(cutoff), nse.clock_label(now)))
    if cutoff > close_dt:
        raise ScanError("The market closed at 3:30 PM IST on %s. Replay the session with --at 10:15."
                        % nse.day_label(day))
    if cutoff < first_close:
        raise ScanError("It is %s IST: the %d-minute opening range runs 9:15 to %s. Run orb again after %s."
                        % (nse.clock_label(cutoff), or_minutes, nse.clock_label(range_end),
                           nse.clock_label(first_close)))
    if cutoff.time() > until:
        raise ScanError("It is %s IST, after your last time for new entries (%s): an opening-range breakout "
                        "found now is expired." % (nse.clock_label(cutoff), until.strftime("%H:%M")))
    return cutoff


def scan_orb(data, symbols, day, cutoff, or_minutes, min_price=0.0):
    n_range = or_minutes // BAR_MIN
    counts = {"requested": len(symbols), "fetched": 0, "unusable": 0, "illiquid": 0, "scanned": 0}
    hits = []
    for sym in symbols:
        if not data.get(sym):
            continue
        counts["fetched"] += 1
        bars = session_bars(data[sym], day, cutoff)
        if not usable(bars, day, cutoff, n_range):
            counts["unusable"] += 1
            continue
        if bars[-1]["c"] < min_price:
            counts["illiquid"] += 1
            continue
        counts["scanned"] += 1
        h = orb_hit(bars, n_range)
        if h:
            h["last"] = round(bars[-1]["c"], 2)
            h["over_now"] = round((bars[-1]["c"] / h["or_high"] - 1) * 100, 2)
            hits.append(dict({"symbol": sym, "setups": ["orb"]}, **h))
    hits.sort(key=lambda x: (x["bar_start"], x["symbol"]))
    counts["hits"] = len(hits)
    return hits, counts


def still_above(hits):
    """Hits whose latest closed bar is still above the range high, the least stretched first."""
    return sorted((h for h in hits if h["over_now"] > 0), key=lambda h: (h["over_now"], h["symbol"]))


# ---------------------------------------------------------------- files and arguments

def parse_now(text):
    if not text:
        return nse.now()
    try:
        return datetime.datetime.strptime(text.strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        raise ScanError('--now wants a time like "2026-12-11 10:15" (India time)')


def parse_hhmm(text, flag="--at"):
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", text or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ScanError("%s wants an India time like 10:15" % flag)
    return datetime.time(int(m.group(1)), int(m.group(2)))


def symbols_from_file(path):
    if not os.path.exists(path):
        raise ScanError("no file at %s" % path)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if text.lstrip().startswith(("{", "[")):
        try:
            doc = json.loads(text)
        except ValueError as e:
            raise ScanError("%s is not valid JSON: %s" % (path, e))
        items = doc.get("hits", []) if isinstance(doc, dict) else doc
        return [str(x.get("symbol") if isinstance(x, dict) else x).upper() for x in items if x]
    return [ln.split("|")[0].strip().upper() for ln in text.splitlines()
            if ln.strip() and not ln.startswith("#")]


def read_symbols(a):
    if a.symbols:
        syms = [s for s in re.split(r"[,\s]+", a.symbols.upper()) if s]
    elif a.watchlist:
        syms = symbols_from_file(a.watchlist)
    else:
        path = a.universe or DEFAULT_UNIVERSE
        if not os.path.exists(path):
            raise ScanError("no %s yet: run `scan.py universe` first, or pass --symbols" % path)
        syms = symbols_from_file(path)
    syms = list(dict.fromkeys(syms))
    if a.limit:
        syms = syms[:a.limit]
    if not syms:
        raise ScanError("no symbols to scan")
    return syms


def read_config(path):
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except ValueError as e:
        raise ScanError("%s is not valid JSON: %s" % (path, e))
    return cfg if isinstance(cfg, dict) else {}


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def money(x):
    return "Rs {:,.2f}".format(x)


def fetch_all(symbols, fetch):
    """fetch(key) for every symbol -> (data, failed). Stops early if the token is bad."""
    known = upstox.instruments(CACHE)
    data, failed = {}, {}
    for n, sym in enumerate(symbols, 1):
        if sym not in known:
            failed[sym] = "not an NSE share symbol"
            continue
        try:
            data[sym] = fetch(known[sym]["key"])
        except upstox.UpstoxError as e:
            if "token" in str(e):
                raise
            failed[sym] = str(e)
        if n % 100 == 0:
            print("  %d of %d charts" % (n, len(symbols)), file=sys.stderr)
    return data, failed


def daily_history(key, now):
    """Daily candles, cached per symbol for the day (once before the close, once after)."""
    stamp = now.date().isoformat() + ("-close" if now.time() >= nse.CLOSE else "")
    path = os.path.join(CACHE, "daily", stamp, key.split("|")[-1] + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            s = json.load(fh)
        s["t"] = [datetime.datetime.fromisoformat(t) for t in s["t"]]
        return s
    s = upstox.history(key, "days", 1, now.date() - datetime.timedelta(days=HISTORY_DAYS), now.date())
    write_text(path, json.dumps(dict(s, t=[t.isoformat() for t in s["t"]])))
    return s


# ---------------------------------------------------------------- commands

def cmd_universe(a):
    known = upstox.instruments(CACHE)
    quotes = upstox.quotes([v["key"] for v in known.values()])
    ranked = []
    for sym, info in known.items():
        q = quotes.get(info["key"])
        if not q:
            continue
        price, vol = q.get("last_price") or 0, q.get("volume") or 0
        if price >= a.min_price and vol > 0:
            ranked.append((price * vol, sym, info["name"]))
    if not ranked:
        raise ScanError("no volume in any quote: run universe during or after a market session")
    ranked.sort(reverse=True)
    kept = ranked[:a.size]
    if not a.no_write:
        write_text(a.out, "".join("%s|%s\n" % (s, n) for _, s, n in kept))
    print("%s NSE shares listed, %s traded at Rs %g or more; kept the %s with the highest turnover."
          % ("{:,}".format(len(known)), "{:,}".format(len(ranked)), a.min_price, "{:,}".format(len(kept))))
    if not a.no_write:
        print("Wrote %s (one SYMBOL|Name a line, most traded first)." % a.out)
    return 0


def emit(a, doc, counts, lines, hits):
    if not a.no_write:
        write_text(a.out, json.dumps(doc, indent=2) + "\n")
    if a.json:
        print(json.dumps(dict(doc, counts=counts), indent=2))
    else:
        print("\n".join(lines))
        if not a.no_write:
            print("Wrote %s (mode %s, %d hit%s)." % (a.out, doc["mode"], len(hits), "" if len(hits) == 1 else "s"))
        print(NOTE)
    return 0 if hits else 1


def cmd_daily(a):
    now = parse_now(a.now)
    symbols = read_symbols(a)
    data, failed = fetch_all(symbols, lambda key: daily_history(key, now))
    hits, counts, last = scan_daily(data, symbols, now, a.min_price, a.min_volume)
    doc = {"created_by": "trader-scanner", "created_at": now.strftime("%Y-%m-%dT%H:%M:%S+05:30"), "mode": "daily",
           "as_of": "%s close" % last.isoformat() if last else None, "universe": len(symbols),
           "scanned": counts["scanned"], "failed": len(failed), "source": "upstox",
           "filters": {"min_price": a.min_price, "min_volume": a.min_volume}, "note": NOTE, "hits": hits}
    lines = ["Daily scan, closes through %s (Upstox)." % (last.isoformat() if last else "nothing"),
             "Fetched %d of %d charts; %d under the price/volume floor, %d too short, %d scanned."
             % (counts["fetched"], len(symbols), counts["illiquid"], counts["short"], counts["scanned"]),
             "%d charts matched a setup%s" % (len(hits), ", most traded first:" if hits else ".")]
    lines += ["  %-12s %14s  RSI %5.1f  %s" % (h["symbol"], money(h["price"]), h["rsi"],
                                               ", ".join(LABEL[t] for t in h["setups"])) for h in hits[:a.show]]
    return emit(a, doc, counts, lines, hits)


def cmd_orb(a):
    now = parse_now(a.now)
    real = nse.now()
    day = now.date()
    at = parse_hhmm(a.at) if a.at else None
    cfg = read_config(a.config)
    until = parse_hhmm(a.until or cfg.get("no_entries_after") or "14:45", "--until")
    cutoff = orb_window(now, day, at, a.or_minutes, until, nse.load_holidays(CACHE))
    symbols = read_symbols(a)
    if a.max_symbols:
        symbols = symbols[:a.max_symbols]
    if day == real.date():
        fetch = lambda key: upstox.intraday(key, BAR_MIN)
    else:
        fetch = lambda key: upstox.history(key, "minutes", BAR_MIN, day, day)
    data, failed = fetch_all(symbols, fetch)
    hits, counts = scan_orb(data, symbols, day, cutoff, a.or_minutes, a.min_price)
    if a.holding:
        hits = still_above(hits)
    doc = {"created_by": "trader-scanner", "created_at": real.strftime("%Y-%m-%dT%H:%M:%S+05:30"), "mode": "orb",
           "as_of": "%s %s IST" % (day.isoformat(), cutoff.strftime("%H:%M")), "universe": len(symbols),
           "scanned": counts["scanned"], "failed": len(failed), "source": "upstox", "or_minutes": a.or_minutes,
           "interval": "%dm" % BAR_MIN, "filters": {"min_price": a.min_price}, "note": NOTE, "hits": hits}
    lines = ["Opening-range breakout scan, %s %s IST: %d-minute range from 9:15, 5-minute bars, Upstox."
             % (nse.day_label(day), nse.clock_label(cutoff), a.or_minutes),
             "Fetched %d of %d charts; %d usable." % (counts["fetched"], len(symbols), counts["scanned"]),
             "%d charts closed above their opening-range high%s" % (len(hits), ":" if hits else ".")]
    if a.holding:
        lines[-1] = "%d charts broke out and are still above their range, nearest to it first%s" % (
            len(hits), ":" if hits else ".")
    lines += ["  %8s  %-12s broke out %14s  now %14s  range %.2f to %.2f  %+.2f%% over now" % (
        h["at"], h["symbol"], money(h["price"]), money(h["last"]), h["or_low"], h["or_high"], h["over_now"])
        for h in hits[:a.show]]
    return emit(a, doc, counts, lines, hits)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Chart Scanner (trader-scanner): NSE daily setups and opening-range breakouts.")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("universe", help="most traded NSE shares -> trader/universe.txt")
    p.add_argument("--out", default=DEFAULT_UNIVERSE)
    p.add_argument("--size", type=int, default=500)
    p.add_argument("--min-price", type=float, default=20.0)
    p.add_argument("--no-write", action="store_true")

    def common(p, min_price):
        g = p.add_mutually_exclusive_group()
        g.add_argument("--symbols", help="comma-separated NSE symbols instead of the universe")
        g.add_argument("--watchlist", metavar="FILE", help="a watchlist.json or a text file of symbols")
        p.add_argument("--universe", help="symbol list (default %s)" % DEFAULT_UNIVERSE)
        p.add_argument("--limit", type=int, help="scan only the first N symbols")
        p.add_argument("--min-price", type=float, default=min_price)
        p.add_argument("--now", help='India time "YYYY-MM-DD HH:MM" (default: the clock)')
        p.add_argument("--out", default="trader/watchlist.json")
        p.add_argument("--no-write", action="store_true")
        p.add_argument("--show", type=int, default=50, help="hits to print (all are written)")
        p.add_argument("--json", action="store_true")

    p = sub.add_parser("daily", help="setups from daily closes")
    common(p, 20.0)
    p.add_argument("--min-volume", type=int, default=100000)
    p = sub.add_parser("orb", help="opening-range breakouts so far")
    common(p, 20.0)
    p.add_argument("--or-minutes", type=int, default=15)
    p.add_argument("--max-symbols", type=int, default=200, help="most traded first (200; 0 = all)")
    p.add_argument("--holding", action="store_true", help="only breakouts still above the range on the latest bar")
    p.add_argument("--at", help="cut the clock at this India time, HH:MM")
    p.add_argument("--until", help="no new entries after HH:MM (default: config no_entries_after, 14:45)")
    p.add_argument("--config", default="trader/config.json")

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 1
    try:
        return {"universe": cmd_universe, "daily": cmd_daily, "orb": cmd_orb}[a.cmd](a)
    except (ScanError, upstox.UpstoxError) as e:
        print("scan.py: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("scan.py: stopped", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Intraday Nifty options and futures backtest. Read-only, sends nothing.

Twelve candidates, fixed before the run. One lot, at most one trade a day.
They are judged on the DESIGN sessions (net after charges and slippage
positive in both halves, 40+ trades). Only those that pass are then run, once,
on the older HOLDOUT sessions. Option buying only: selling and futures need
margin far above Rs 20,000.

    python3 fno.py          # from the daily folder; downloads are cached
"""

import datetime
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trader-common"))
sys.path.insert(0, HERE)
import backtest
import journal
import upstox

HOLDOUT = (datetime.date(2024, 10, 1), datetime.date(2025, 9, 30))
DESIGN = (datetime.date(2025, 10, 1), datetime.date(2026, 12, 8))
CACHE = "trader/cache/fno"
CAPITAL = 20000.0
FUT_CAPITAL = 200000.0  # about the margin one Nifty futures lot needs
FLAT = datetime.time(15, 10)
LAST_ENTRY = datetime.time(11, 30)
OPT_SLIP, FUT_SLIP = 0.25, 0.01  # percent, each side
FUT_STOP = 0.4  # percent of the entry
NEW_STT = datetime.date(2026, 4, 1)

# name: instrument, signal, option stop %, option target %
CANDIDATES = (
    ("option: 15-min breakout, hold", "opt", "orb15", 30, None),
    ("option: 15-min breakout, target +60%", "opt", "orb15", 30, 60),
    ("option: 30-min breakout, hold", "opt", "orb30", 30, None),
    ("option: follow the 10:15 trend", "opt", "trend", 30, None),
    ("option: fade the 10:15 trend", "opt", "fade", 30, None),
    ("option: gap 0.5% and breakout", "opt", "gap", 30, None),
    ("option: expiry-day breakout", "opt", "expiry", 30, None),
    ("future: 15-min breakout", "fut", "orb15", None, None),
    ("future: 30-min breakout", "fut", "orb30", None, None),
    ("future: follow the 10:15 trend", "fut", "trend", None, None),
    ("future: fade the 10:15 trend", "fut", "fade", None, None),
    ("future: gap 0.5% and breakout", "fut", "gap", None, None),
)


def breakout(spot, n):
    """(bar index, side) of the first close outside the first n bars, by 11:30."""
    t = spot["t"]
    if len(t) <= n or t[0].time() != datetime.time(9, 15):
        return None
    high, low = max(spot["h"][:n]), min(spot["l"][:n])
    for i in range(n, len(t)):
        if t[i].time() >= LAST_ENTRY:
            return None
        if spot["c"][i] > high:
            return i, 1
        if spot["c"][i] < low:
            return i, -1
    return None


def signal(name, spot, prev_close, is_expiry):
    """(bar index, side) to enter at that bar's close, or None."""
    if name in ("orb15", "orb30"):
        return breakout(spot, 3 if name == "orb15" else 6)
    if name == "expiry":
        return breakout(spot, 3) if is_expiry else None
    if name == "gap":
        hit = breakout(spot, 3)
        if not hit or not prev_close:
            return None
        gap = 100.0 * (spot["o"][0] / prev_close - 1)
        return hit if gap * hit[1] >= 0.5 else None
    for i, t in enumerate(spot["t"]):
        if t.time() == datetime.time(10, 10):  # this bar closes at 10:15
            move = 100.0 * (spot["c"][i] / spot["o"][0] - 1)
            if abs(move) < 0.3:
                return None
            side = 1 if move > 0 else -1
            return i, side if name == "trend" else -side
    return None


def walk(series, at, side, stop, target):
    """Entry at the close of the bar stamped `at`, out at stop, target or 15:10.
    -> (entry, exit price, how) or None. A bar that gaps past the stop fills at its open."""
    if at not in series["t"]:
        return None
    i = series["t"].index(at)
    entry = series["c"][i]
    low_stop = entry - side * entry * stop / 100.0
    goal = entry + side * entry * target / 100.0 if target else None
    price, how = entry, "15:10"
    for j in range(i + 1, len(series["t"])):
        if series["t"][j].time() >= FLAT:
            break
        o, h, l, c = (series[k][j] for k in "ohlc")
        price = c
        if (l <= low_stop if side > 0 else h >= low_stop):
            return entry, min(low_stop, o) if side > 0 else max(low_stop, o), "stop"
        if goal and (h >= goal if side > 0 else l <= goal):
            return entry, goal, "target"
    return entry, price, how


def option_charges(day, qty, buy, sell):
    brokerage = 60.0
    fees = (0.0003503 + 0.000001) * qty * (buy + sell)
    stt = (0.0015 if day >= NEW_STT else 0.001) * qty * sell
    return brokerage + fees + 0.18 * (brokerage + fees) + stt + 0.00003 * qty * buy


def future_charges(day, qty, buy, sell):
    brokerage = sum(min(30.0, 0.0005 * qty * p) for p in (buy, sell))
    fees = (0.0000173 + 0.000001) * qty * (buy + sell)
    stt = (0.0005 if day >= NEW_STT else 0.0002) * qty * sell
    return brokerage + fees + 0.18 * (brokerage + fees) + stt + 0.00002 * qty * buy


def net_of(kind, day, qty, side, entry, price):
    """(net after charges, net after charges and slippage) for one trade."""
    buy, sell = (entry, price) if side > 0 else (price, entry)
    charges = (option_charges if kind == "opt" else future_charges)(day, qty, buy, sell)
    net = qty * (sell - buy) - charges
    pct = OPT_SLIP if kind == "opt" else FUT_SLIP
    return round(net, 2), round(net - qty * (buy + sell) * pct / 100.0, 2)


def stats(trades):
    """trades: [(day, net, net_slip)] in date order."""
    slip = [t[2] for t in trades]
    total = peak = drop = 0.0
    for x in slip:
        total += x
        peak = max(peak, total)
        drop = max(drop, peak - total)
    return {"trades": len(trades), "wins": sum(x > 0 for x in slip), "net": sum(t[1] for t in trades),
            "slip_net": sum(slip), "drop": drop}


def halves(trades, days):
    middle = days[len(days) // 2]
    return (sum(t[2] for t in trades if t[0] < middle), sum(t[2] for t in trades if t[0] >= middle))


def cached(name, make):
    path = os.path.join(CACHE, name + ".json")
    saved = journal.read(path)
    if saved is None:
        saved = make()
        journal.write(path, saved)
    return saved


class Market:
    """Expired Nifty contracts and their 5-minute candles."""

    def __init__(self):
        self.key = urllib.parse.quote(backtest.NIFTY, safe="")
        query = {"instrument_key": backtest.NIFTY}
        self.expiries = sorted(datetime.date.fromisoformat(d) for d in
                               upstox.get("/v2/expired-instruments/expiries", query))
        months = {}
        for d in self.expiries:
            months[(d.year, d.month)] = d
        self.monthly = sorted(months.values())

    def contracts(self, kind, expiry):
        def make():
            rows = upstox.get("/v2/expired-instruments/%s/contract" % kind,
                              {"instrument_key": backtest.NIFTY, "expiry_date": expiry.isoformat()}) or []
            return [{k: r.get(k) for k in ("instrument_key", "strike_price", "instrument_type", "lot_size")}
                    for r in rows]
        return cached("%s-contracts-%s" % (kind, expiry), make)

    def candles(self, key, expiry, back):
        def make():
            path = "/v2/expired-instruments/historical-candle/%s/5minute/%s/%s" % (
                urllib.parse.quote(key, safe=""), expiry, expiry - datetime.timedelta(back))
            return (upstox.get(path) or {}).get("candles") or []
        rows = cached("candles-" + "".join(c if c.isalnum() else "_" for c in key), make)
        return backtest.by_day(upstox.series(rows))


def trade(market, candidate, day, spot, prev_close):
    """(day, net, net_slip), None for no trade, or "costly" when a lot is above the capital."""
    _, kind, name, stop, target = candidate
    weekly = next((e for e in market.expiries if e >= day), None)
    hit = signal(name, spot, prev_close, weekly == day)
    if not hit or not weekly:
        return None
    i, side = hit
    at = spot["t"][i]
    if kind == "opt":
        wanted = "CE" if side > 0 else "PE"
        rows = [r for r in market.contracts("option", weekly) if r["instrument_type"] == wanted]
        if not rows:
            return None
        row = min(rows, key=lambda r: abs(r["strike_price"] - spot["c"][i]))
        series = market.candles(row["instrument_key"], weekly, 7).get(day)
        got = series and walk(series, at, 1, stop, target)
        if not got:
            return None
        if got[0] * row["lot_size"] > CAPITAL:
            return "costly"
        way = 1
    else:
        month = next((e for e in market.monthly if e >= day), None)
        rows = market.contracts("future", month) if month else []
        if not rows:
            return None
        row = rows[0]
        series = market.candles(row["instrument_key"], month, 45).get(day)
        got = series and walk(series, at, side, FUT_STOP, None)
        if not got:
            return None
        way = side
    return (day,) + net_of(kind, day, row["lot_size"], way, got[0], got[1])


def run(market, candidate, spot_days, period):
    days = [d for d in sorted(spot_days) if period[0] <= d <= period[1]]
    ordered = sorted(spot_days)
    trades, costly = [], 0
    for d in days:
        n = ordered.index(d)
        prev = spot_days[ordered[n - 1]]["c"][-1] if n else None
        t = trade(market, candidate, d, spot_days[d], prev)
        if t == "costly":
            costly += 1
        elif t:
            trades.append(t)
    s = stats(trades)
    s["older"], s["newer"] = halves(trades, days) if days else (0, 0)
    s["costly"] = costly
    return s


def passes(s):
    return s["trades"] >= 40 and min(s["older"], s["newer"]) > 0


def table(rows):
    lines = ["| candidate | trades | winners | net Rs | with slippage | % of capital | worst drop Rs "
             "| older half | newer half | lot too costly | verdict |", "|" + " - |" * 11]
    lines += ["| %s | %d | %d | %.0f | %.0f | %.1f | %.0f | %.0f | %.0f | %d | %s |" % (
        name, s["trades"], s["wins"], s["net"], s["slip_net"],
        100.0 * s["slip_net"] / (CAPITAL if name.startswith("option") else FUT_CAPITAL),
        s["drop"], s["older"], s["newer"], s["costly"], verdict) for name, s, verdict in rows]
    return lines


def main():
    market = Market()
    start, end = HOLDOUT[0] - datetime.timedelta(10), DESIGN[1]
    spot = backtest.by_day(backtest.fetch("NIFTY", backtest.NIFTY, "minutes", 5, start, end))
    print("Nifty sessions: %d, expiries: %d" % (len(spot), len(market.expiries)), flush=True)
    design, passed = [], []
    for c in CANDIDATES:
        s = run(market, c, spot, DESIGN)
        ok = passes(s)
        design.append((c[0], s, "pass" if ok else "fail"))
        if ok:
            passed.append(c)
        print("design: %s -> %.0f (%d trades)" % (c[0], s["slip_net"], s["trades"]), flush=True)
    held = []
    for c in passed:
        s = run(market, c, spot, HOLDOUT)
        held.append((c[0], s, "WINNER" if s["slip_net"] > 0 else "fail"))
    lines = ["# Nifty options and futures, intraday, one lot", "",
             "Option capital Rs %.0f, futures capital Rs %.0f." % (CAPITAL, FUT_CAPITAL), "",
             "## Design %s to %s" % DESIGN, ""] + table(design)
    lines += ["", "## Holdout %s to %s, passers only" % HOLDOUT, ""]
    lines += table(held) if held else ["Nothing passed the design sessions."]
    lines += ["", "Estimates from 5-minute bars; charges are a formula; twelve tries make a lucky pass possible."]
    journal.write("journal/fno/report.md", "\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except (upstox.UpstoxError, ValueError) as e:
        sys.exit(str(e))

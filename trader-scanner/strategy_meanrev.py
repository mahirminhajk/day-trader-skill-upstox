#!/usr/bin/env python3
"""Backtest of an intraday mean-reversion entry (v4). Research only, places nothing.

    python3 strategy_meanrev.py

A bar closes 1.5% or more under the day's running VWAP, then a later bar closes
above the previous bar's high: buy at that close (9:45 to 13:00). Stop at the
day's lowest low so far, target the VWAP at entry, out at 15:10. The candle
dates are fixed so the saved candles of the 90-session backtest are reused.
Writes journal/strategy-meanrev-90d/.
"""

import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trader-common"))
sys.path.insert(0, HERE)
import backtest
import journal
import scan
import upstox

DAILY = (datetime.date(2026, 6, 7), datetime.date(2026, 12, 13))
MINUTES = (datetime.date(2026, 8, 4), datetime.date(2026, 12, 11))
SESSIONS, RECENT = 90, 30
DEEP_PCT = 1.5
FIRST, LAST = datetime.time(9, 45), datetime.time(13, 0)  # entry times, both included
MIN_STOP, MAX_STOP = 0.3, 2.0  # % of entry
PER_DAY = 3
OUT = os.path.join(journal.ROOT, "strategy-meanrev-90d")


def entry(series, day):
    """The share's first tradable signal of the day, or None. Reads nothing after the entry bar."""
    step = datetime.timedelta(minutes=scan.BAR_MIN)
    value = volume = 0.0
    low = prev_high = None
    armed = False
    for t, h, l, c, v in zip(series["t"], series["h"], series["l"], series["c"], series["v"]):
        at = t + step
        if t.date() != day:
            continue
        if at.time() > LAST:
            break
        value += (h + l + c) / 3.0 * v
        volume += v
        low = l if low is None else min(low, l)
        vwap = value / volume if volume else None
        # armed comes from an EARLIER bar: the deep bar cannot also be the turn
        if armed and vwap and at.time() >= FIRST and c > prev_high:
            price, stop, target = round(c, 2), round(low, 2), round(vwap, 2)
            risk = price - stop
            if MIN_STOP <= 100.0 * risk / price <= MAX_STOP and target - price >= risk:
                return {"entry": price, "stop": stop, "target": target, "at": at.strftime("%H:%M")}
        if vwap and c <= vwap * (1 - DEEP_PCT / 100.0):
            armed = True
        prev_high = h
    return None


def trade_day(data, day, cfg, nifty=None, market=False):
    """The day's first PER_DAY entries the budget can buy. `data` is in pool order, which breaks ties."""
    found = []
    for sym, series in data.items():
        row = entry(series, day)
        if not row:
            continue
        if market and not (nifty and (backtest.change(nifty, row["at"]) or 0) > 0):
            continue
        row["symbol"], row["qty"] = sym, journal.quantity(row, cfg)
        if row["qty"]:
            found.append(row)
    picks = []
    for r in sorted(found, key=lambda r: r["at"])[:PER_DAY]:
        r.update(journal.outcome(r, journal.later(data[r["symbol"]], day, r["at"])))
        cost = backtest.estimate_charges(r["symbol"], r["qty"], r["entry"], r["exit_price"])
        r["net"] = round(r["qty"] * (r["exit_price"] - r["entry"]) - cost, 2)
        r["net_slip"] = round(r["net"] - backtest.slipped(r, r["qty"]), 2)
        picks.append(r)
    return picks


def report(res):
    lines = ["# Mean reversion (v4): %s to %s" % (res["from"], res["to"]), "",
             "Budget Rs %.0f, first 3 entries a day. Net is after estimated charges; the last column also takes "
             "%.2f%% slippage on market fills. Older and newer are the two halves of each window."
             % (res["budget"], backtest.SLIP), "",
             "| variant | sessions | trades | winners | targets | stops | up days | down days | older half | "
             "newer half | net Rs | biggest fall | net with slippage |", "|" + " - |" * 13]
    for name, windows in res["stats"].items():
        for days, s in windows.items():
            lines.append("| %s | %s | %d | %d | %d | %d | %d | %d | %.0f | %.0f | %.0f | %.0f | %.0f |" % (
                name, days, s["trades"], s["wins"], s["targets"], s["stops"], s["good_days"], s["bad_days"],
                s["older"], s["newer"], s["net"], s["drawdown"], s["slip_net"]))
    lines += ["", "## Day by day (net Rs)", "", "| date | v4 | v4+market | v4 picks |", "| - | - | - | - |"]
    for d in res["days"]:
        a, b = d["picks"]["v4"], d["picks"]["v4+market"]
        lines.append("| %s | %.2f | %.2f | %s |" % (d["date"], sum(p["net"] for p in a), sum(p["net"] for p in b),
                                                   ", ".join(p["symbol"] for p in a) or "no trade"))
    lines += ["", "Estimates from 5-minute bars, not real fills: filled at the signal bar's close, stop counted "
              "first when one bar touches both, a gap past the stop still filled at the stop. The list of shares "
              "is today's.", ""]
    return "\n".join(lines)


def main():
    try:
        cfg = journal.account.resolve(journal.read("trader/config.json", {}), 20000)[0]
        symbols = scan.symbols_from_file(scan.DEFAULT_UNIVERSE)
        known = upstox.instruments(scan.CACHE)
        daily, failed = {}, []
        for sym in symbols:
            try:
                daily[sym] = backtest.by_day(backtest.fetch(sym, known[sym]["key"], "days", 1, *DAILY))
            except (KeyError, upstox.UpstoxError) as e:
                if "token" in str(e):
                    raise
                failed.append(sym)
        backtest.check_complete(len(failed), len(symbols))
        calendar = sorted({d for days in daily.values() for d in days})[-SESSIONS:]
        pools = {d: backtest.most_traded(daily, d) for d in calendar}
        minute = {}
        for sym in sorted({s for pool in pools.values() for s in pool}):
            try:
                minute[sym] = backtest.by_day(
                    backtest.fetch(sym, known[sym]["key"], "minutes", scan.BAR_MIN, *MINUTES))
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed.append(sym)
        backtest.check_complete(len(failed), len(symbols))
        nifty = backtest.by_day(backtest.fetch("NIFTY", backtest.NIFTY, "minutes", scan.BAR_MIN, *MINUTES))
        res = {"from": calendar[0].isoformat(), "to": calendar[-1].isoformat(), "sessions": len(calendar),
               "budget": float(cfg.get("budget") or 0), "failed": failed, "days": [], "stats": {}}
        for day in calendar:
            data = {s: minute[s][day] for s in pools[day] if day in minute.get(s, {})}
            res["days"].append({"date": day.isoformat(), "pool": len(data), "nifty": day in nifty, "picks": {
                "v4": trade_day(data, day, cfg),
                "v4+market": trade_day(data, day, cfg, nifty.get(day), True)}})
        for name in ("v4", "v4+market"):
            days = [(d["date"], d["picks"][name]) for d in res["days"]]
            res["stats"][name] = {str(len(days)): backtest.stats(days),
                                  str(RECENT): backtest.stats(days[-RECENT:])}
        journal.write(os.path.join(OUT, "backtest.json"), res)
        text = report(res)
        journal.write(os.path.join(OUT, "report.md"), text)
        print(text)
        print("Pool shares per day: %d to %d. Days without Nifty: %d. Failed downloads: %s" % (
            min(d["pool"] for d in res["days"]), max(d["pool"] for d in res["days"]),
            sum(not d["nifty"] for d in res["days"]), ", ".join(failed) or "none"))
    except (OSError, ValueError, KeyError, upstox.UpstoxError) as e:
        print("strategy_meanrev.py: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

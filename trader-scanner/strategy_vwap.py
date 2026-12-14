#!/usr/bin/env python3
"""v6, VWAP reclaim: backtest only, read-only. Sends and changes no order.

    cd <trading folder> && UPSTOX_ENV_FILE=... python3 strategy_vwap.py

Long only, on completed 5-minute bars. At least 3 bars in a row close below the
day's running VWAP, then one closes above it, with more volume than the day's
average bar and above the day's open. Entry at that close (9:45 to 13:00),
stop at the lowest low of the last 6 bars, target 2R, flat at 15:10. Stop
distance 0.3% to 2%. First 3 a day; "+market" wants the Nifty above its open.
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

BELOW = 3
STOP_BARS = 6
TARGET_R = 2.0
MIN_STOP_PCT, MAX_STOP_PCT = 0.3, 2.0
FIRST, LAST = datetime.time(9, 45), datetime.time(13, 0)
DAILY = (datetime.date(2026, 6, 7), datetime.date(2026, 12, 13))  # the cached ranges
MINUTES = (datetime.date(2026, 8, 4), datetime.date(2026, 12, 11))
SESSIONS = 90
NAMES = ("v6", "v6+market")
OUT = "strategy-vwap-90d"


def entry_signal(sym, series):
    """The share's first qualifying reclaim of one day, or None. Each bar sees only itself and earlier ones."""
    if not series["t"] or series["t"][0].time() != datetime.time(9, 15):
        return None  # without the first bar neither the day's open nor the VWAP is right
    step = datetime.timedelta(minutes=scan.BAR_MIN)
    value = volume = 0.0
    below = 0  # bars in a row that closed under VWAP, before the current one
    for i, t in enumerate(series["t"]):
        high, low, close, v = (series[k][i] for k in ("h", "l", "c", "v"))
        value += (high + low + close) / 3.0 * v
        volume += v
        if not volume:
            continue
        vwap, run = value / volume, below
        below = below + 1 if close < vwap else 0
        at = (t + step).time()
        if at > LAST:
            break
        average = volume / (i + 1)
        if at < FIRST or run < BELOW or close <= vwap or v <= average or close <= series["o"][0]:
            continue
        stop = min(series["l"][max(0, i + 1 - STOP_BARS):i + 1])
        if not MIN_STOP_PCT <= 100.0 * (close - stop) / close <= MAX_STOP_PCT:
            continue
        return {"symbol": sym, "at": at.strftime("%H:%M"), "entry": round(close, 2), "stop": round(stop, 2),
                "target": round(close + TARGET_R * (close - stop), 2), "volume_x": v / average}
    return None


def signals(data):
    """Every share's signal of the day, earliest first, more volume first on ties."""
    found = [entry_signal(sym, series) for sym, series in data.items()]
    return sorted([r for r in found if r], key=lambda r: (r["at"], -r["volume_x"], r["symbol"]))


def trade_day(data, day, cfg, rows, nifty=None, market=False):
    """The first 3 rows that can be bought, with their outcomes."""
    picks = []
    for row in rows:
        if len(picks) == 3:
            break
        if market:
            index = backtest.change(nifty, row["at"]) if nifty else None
            if index is None or index <= 0:
                continue
        qty = journal.quantity(row, cfg)
        if not qty:
            continue  # one share is already over the loss or cash limit
        r = dict(row, qty=qty, **journal.outcome(row, journal.later(data[row["symbol"]], day, row["at"])))
        r["net"] = round(qty * (r["exit_price"] - r["entry"])
                         - backtest.estimate_charges(r["symbol"], qty, r["entry"], r["exit_price"]), 2)
        r["net_slip"] = round(r["net"] - backtest.slipped(r, qty), 2)
        picks.append(r)
    return picks


def report(res):
    lines = ["# v6 VWAP reclaim: %d sessions, %s to %s" % (res["sessions"], res["from"], res["to"]), "",
             "Budget Rs %.0f, up to 3 shares a day. Net is after charges (estimated by formula); the last column "
             "also takes %.2f%% slippage on market fills." % (res["budget"], backtest.SLIP), ""]
    for title, key in (("All %d sessions" % res["sessions"], "all"), ("Last 30 sessions", "last30")):
        lines += ["## %s" % title, "",
                  "| version | trades | winners | targets | stops | up days | down days | older half | newer half "
                  "| net Rs | biggest fall | net with slippage |", "|" + " - |" * 12]
        for name, s in res[key].items():
            lines.append("| %s | %d | %d | %d | %d | %d | %d | %.0f | %.0f | %.0f | %.0f | %.0f |" % (
                name, s["trades"], s["wins"], s["targets"], s["stops"], s["good_days"], s["bad_days"], s["older"],
                s["newer"], s["net"], s["drawdown"], s["slip_net"]))
        lines.append("")
    lines += ["## Day by day (net Rs)", "", "| date | v6 | v6+market | v6 picks |", "| - | - | - | - |"]
    for d in res["days"]:
        a, b = (d["picks"][n] for n in NAMES)
        lines.append("| %s | %.2f | %.2f | %s |" % (
            d["date"], sum(p["net"] for p in a), sum(p["net"] for p in b),
            ", ".join("%s %s" % (p["symbol"], p["at"]) for p in a) or "no trade"))
    lines += ["", "Estimates from 5-minute bars, not real fills: filled at the signal bar's close, the stop counted "
              "first when one bar touches both, a gap through the stop filled at the stop. One trade a share a day. "
              "The share list is today's (survivor bias).", ""]
    return "\n".join(lines)


def main():
    try:
        cfg = journal.account.resolve(journal.read("trader/config.json", {}), 20000)[0]
        symbols = scan.symbols_from_file(scan.DEFAULT_UNIVERSE)
        known = upstox.instruments(scan.CACHE)

        def load(sym, unit, interval, span):
            return backtest.by_day(backtest.fetch(sym, known[sym]["key"], unit, interval, *span))

        daily, failed = {}, []
        for sym in symbols:
            try:
                daily[sym] = load(sym, "days", 1, DAILY)
            except KeyError:
                failed.append(sym)
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed.append(sym)
        backtest.check_complete(len(failed), len(symbols))
        calendar = sorted({d for days in daily.values() for d in days})[-SESSIONS:]
        if calendar[0] < MINUTES[0] or calendar[-1] > MINUTES[1]:
            raise ValueError("sessions %s to %s are outside the 5-minute range" % (calendar[0], calendar[-1]))
        pools = {d: backtest.most_traded(daily, d) for d in calendar}
        minute = {}
        for sym in sorted({s for pool in pools.values() for s in pool}):
            try:
                minute[sym] = load(sym, "minutes", scan.BAR_MIN, MINUTES)
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed.append(sym)
        backtest.check_complete(len(failed), len(symbols))
        nifty = backtest.by_day(backtest.fetch("NIFTY", backtest.NIFTY, "minutes", scan.BAR_MIN, *MINUTES))
        days = []
        for day in calendar:
            data = {s: minute[s][day] for s in pools[day] if day in minute.get(s, {})}
            rows = signals(data)
            days.append({"date": day.isoformat(), "signals": len(rows), "shares": len(data),
                         "nifty": day in nifty,
                         "picks": {name: trade_day(data, day, cfg, rows, nifty.get(day), name != "v6")
                                   for name in NAMES}})
        res = {"from": calendar[0].isoformat(), "to": calendar[-1].isoformat(), "sessions": len(calendar),
               "budget": float(cfg.get("budget") or 0), "failed": failed, "days": days}
        for key, part in (("all", days), ("last30", days[-30:])):
            res[key] = {n: backtest.stats([(d["date"], d["picks"][n]) for d in part]) for n in NAMES}
        folder = os.path.join(journal.ROOT, OUT)
        journal.write(os.path.join(folder, "backtest.json"), res)
        text = report(res)
        journal.write(os.path.join(folder, "report.md"), text)
        print(text.split("## Day by day")[0])
        print("Shares per day %d to %d, days without Nifty %d, failed downloads %s" % (
            min(d["shares"] for d in days), max(d["shares"] for d in days),
            sum(1 for d in days if not d["nifty"]), failed or "none"))
        print("Saved %s" % os.path.join(folder, "report.md"))
    except (OSError, ValueError, KeyError, upstox.UpstoxError) as e:
        print("strategy_vwap.py: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

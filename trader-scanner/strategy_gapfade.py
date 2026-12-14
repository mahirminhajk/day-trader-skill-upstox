#!/usr/bin/env python3
"""v5: intraday gap fade, long only. Read-only, places no order.

    python3 strategy_gapfade.py        # from the folder that holds trader/

A share that opens 2% or more under the previous close, then closes above the high of its
first 15 minutes, is bought at that close. Stop: the day's low so far. Target: the previous
close. Writes journal/strategy-gapfade-90d/ (report.md, results.json).
"""

import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import backtest
import journal
import scan
import upstox

GAP_PCT = 2.0
MIN_STOP_PCT, MAX_STOP_PCT = 0.3, 2.0
AFTER, UNTIL = datetime.time(9, 30), datetime.time(13, 0)  # entry time = when the bar closes
SESSIONS = 90
DAILY = (datetime.date(2026, 6, 7), datetime.date(2026, 12, 13))  # the dates of the cached candles
MINUTE = (datetime.date(2026, 8, 4), datetime.date(2026, 12, 11))
OUT = os.path.join(journal.ROOT, "strategy-gapfade-90d")


def signal(series, day, prev_close):
    """The trade this share gave on `day`, or None. Uses only bars closed by the entry time.

    Only the first close above the opening range counts: if it fails a filter, there is no trade."""
    opening = [scan.slot(day, k) for k in range(3)]
    if series["t"][:3] != opening:
        return None  # no full opening range
    gap = 100.0 * (series["o"][0] / prev_close - 1)
    if gap > -GAP_PCT:
        return None
    high = max(series["h"][:3])
    step = datetime.timedelta(minutes=scan.BAR_MIN)
    for i in range(3, len(series["t"])):
        at = series["t"][i] + step
        if at.time() > UNTIL:
            break
        if at.time() <= AFTER or series["c"][i] <= high:
            continue
        entry, stop = round(series["c"][i], 2), round(min(series["l"][:i + 1]), 2)
        target = round(prev_close, 2)
        stop_pct = 100.0 * (entry - stop) / entry
        if not MIN_STOP_PCT <= stop_pct <= MAX_STOP_PCT or target - entry < entry - stop:
            return None
        return {"entry": entry, "stop": stop, "target": target, "at": at.strftime("%H:%M"),
                "gap_pct": round(gap, 2)}
    return None


def trade_day(data, prev, day, cfg, nifty=None, market=False):
    """The day's first 3 trades: earliest entry, then the larger gap. data = {symbol: day's bars}."""
    rows = []
    for sym, series in data.items():
        row = signal(series, day, prev[sym])
        if not row:
            continue
        if market:
            index = backtest.change(nifty, row["at"]) if nifty else None
            if index is None or index <= 0:
                continue
        rows.append(dict(row, symbol=sym))
    picks = []
    for row in sorted(rows, key=lambda r: (r["at"], r["gap_pct"], r["symbol"]))[:3]:
        r = dict(row, **journal.outcome(row, journal.later(data[row["symbol"]], day, row["at"])))
        r["qty"] = journal.quantity(row, cfg)
        r["net"] = r["net_slip"] = 0.0
        if r["qty"]:
            r["net"] = round(r["qty"] * (r["exit_price"] - r["entry"])
                             - backtest.estimate_charges(r["symbol"], r["qty"], r["entry"], r["exit_price"]), 2)
            r["net_slip"] = round(r["net"] - backtest.slipped(r, r["qty"]), 2)
        picks.append(r)
    return picks


def previous_close(days, day):
    past = [d for d in days if d < day]
    return days[max(past)]["c"][-1] if past else None


def report(res):
    lines = ["# Gap fade (v5): %s to %s" % (res["from"], res["to"]), "",
             "Budget Rs %.0f, up to 3 shares a day. Net is after charges (estimated by formula); the last column "
             "also takes %.2f%% slippage on market fills. Older and newer half and biggest fall are on net "
             "before slippage." % (res["budget"], backtest.SLIP), ""]
    for title, key in (("All %d sessions" % res["sessions"], "all"), ("Last 30 sessions", "last30")):
        lines += ["## %s" % title, "", "| variant | trades | winners | targets | stops | older half | newer half | "
                  "net Rs | biggest fall | net with slippage |", "|" + " - |" * 10]
        for name, s in res[key].items():
            lines.append("| %s | %d | %d | %d | %d | %.0f | %.0f | %.0f | %.0f | %.0f |" % (
                name, s["trades"], s["wins"], s["targets"], s["stops"], s["older"], s["newer"], s["net"],
                s["drawdown"], s["slip_net"]))
        lines.append("")
    lines += ["## Days with a trade (net Rs)", "", "| date | v5 | picks | v5+market | picks |", "| - | - | - | - | - |"]
    for d in res["days"]:
        a, b = d["picks"]["v5"], d["picks"]["v5+market"]
        if a or b:
            lines.append("| %s | %.2f | %s | %.2f | %s |" % (
                d["date"], sum(p["net"] for p in a), ", ".join(p["symbol"] for p in a) or "-",
                sum(p["net"] for p in b), ", ".join(p["symbol"] for p in b) or "-"))
    lines += ["", "Estimates, not real fills: filled at the bar's close, a stop fills at its price even if the "
              "bar gapped past it, and the stop counts first when one bar touches both. The share list is "
              "today's.", ""]
    return "\n".join(lines)


def main():
    try:
        cfg = journal.account.resolve(journal.read("trader/config.json", {}), 20000)[0]
        symbols = scan.symbols_from_file(scan.DEFAULT_UNIVERSE)
        known = upstox.instruments(scan.CACHE)
        daily, failed = {}, 0
        for sym in symbols:
            try:
                daily[sym] = backtest.by_day(backtest.fetch(sym, known[sym]["key"], "days", 1, *DAILY))
            except KeyError:
                failed += 1
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed += 1
        backtest.check_complete(failed, len(symbols))
        calendar = sorted({d for days in daily.values() for d in days})[-SESSIONS:]
        pools = {d: backtest.most_traded(daily, d) for d in calendar}
        minute = {}
        for sym in sorted({s for pool in pools.values() for s in pool}):
            try:
                minute[sym] = backtest.by_day(backtest.fetch(sym, known[sym]["key"], "minutes", scan.BAR_MIN, *MINUTE))
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed += 1
        backtest.check_complete(failed, len(symbols))
        nifty = backtest.by_day(backtest.fetch("NIFTY", backtest.NIFTY, "minutes", scan.BAR_MIN, *MINUTE))
        res = {"from": calendar[0].isoformat(), "to": calendar[-1].isoformat(), "sessions": len(calendar),
               "budget": float(cfg.get("budget") or 0), "failed": failed, "days": []}
        for day in calendar:
            data = {s: minute[s][day] for s in pools[day] if day in minute.get(s, {})}
            prev = {s: previous_close(daily[s], day) for s in data}
            res["days"].append({"date": day.isoformat(), "shares": len(data), "picks": {
                "v5": trade_day(data, prev, day, cfg),
                "v5+market": trade_day(data, prev, day, cfg, nifty.get(day), market=True)}})
        for key, days in (("all", res["days"]), ("last30", res["days"][-30:])):
            res[key] = {v: backtest.stats([(d["date"], d["picks"][v]) for d in days]) for v in ("v5", "v5+market")}
        journal.write(os.path.join(OUT, "results.json"), res)
        text = report(res)
        journal.write(os.path.join(OUT, "report.md"), text)
        print(text)
        if failed:
            print("%d download(s) failed: those shares are missing from the test." % failed)
        print("Saved %s" % os.path.join(OUT, "report.md"))
    except (OSError, ValueError, KeyError, upstox.UpstoxError) as e:
        print("strategy_gapfade.py: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

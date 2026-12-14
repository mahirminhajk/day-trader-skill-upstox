#!/usr/bin/env python3
"""What the morning routine would have done over past sessions. Read-only.

    python3 backtest.py                    # last 30 sessions, top 3 at each time
    python3 backtest.py --days 10 --budget 20000

Each day scans the 200 shares with the highest turnover over the 20 sessions
BEFORE that day, takes the top 3 by the current rules at 9:45, 10:15 and 11:00,
and reads the exits from 5-minute bars. Same assumptions as journal.py: filled
at the snapshot price, stop counted first when one bar touches both.
Writes journal/backtest-DATE/ (report.md, backtest.json). Candles are cached.
"""

import argparse
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trader-common"))
sys.path.insert(0, HERE)
import charges
import journal
import nse
import scan
import upstox

CACHE = "trader/cache/backtest"
FIELDS = ("o", "h", "l", "c", "v")
CHUNK = 28  # days of 5-minute candles Upstox gives in one call


def fetch(sym, key, unit, interval, start, end):
    """Candles from start to end, saved so a second run does not ask again."""
    path = os.path.join(CACHE, "%s-%s%d-%s-%s.json" % (sym, unit, interval, start, end))
    saved = journal.read(path)
    if saved is None:
        saved = {k: [] for k in ("t",) + FIELDS}
        left = start
        while left <= end:
            right = min(end, left + datetime.timedelta(CHUNK - 1)) if unit == "minutes" else end
            s = upstox.history(key, unit, interval, left, right)
            saved["t"] += [t.isoformat() for t in s.get("t", [])]
            for k in FIELDS:
                saved[k] += s.get(k, [])
            left = right + datetime.timedelta(1)
        journal.write(path, saved)
    order = sorted(range(len(saved["t"])), key=lambda i: saved["t"][i])
    out = {k: [saved[k][i] for i in order] for k in FIELDS}
    out["t"] = [datetime.datetime.fromisoformat(saved["t"][i][:19]) for i in order]
    return out


def by_day(series):
    """{date: series holding only that day}"""
    out = {}
    for i, t in enumerate(series["t"]):
        day = out.setdefault(t.date(), {k: [] for k in ("t",) + FIELDS})
        for k in day:
            day[k].append(series[k][i])
    return out


def most_traded(daily, day, top=200, window=20, min_price=20.0):
    """The shares with the highest turnover over the sessions before `day`."""
    scores = []
    for sym, days in daily.items():
        past = [days[d] for d in sorted(days) if d < day][-window:]
        if past and past[-1]["c"][-1] >= min_price:
            scores.append((-sum(s["c"][-1] * s["v"][-1] for s in past) / len(past), sym))
    return [sym for _, sym in sorted(scores)[:top]]


def trade_day(data, day, cfg, hhmm, cost=charges.round_trip):
    good, rows = journal.snapshot(data, day, hhmm, cfg.get("max_loss_per_trade_inr"))
    picks = []
    for row in good[:3]:
        r = dict(row, **journal.outcome(row, journal.later(data[row["symbol"]], day, hhmm)))
        r["qty"] = journal.quantity(row, cfg)
        r["net"] = 0.0
        if r["qty"]:
            r["net"] = round(r["qty"] * (r["exit_price"] - r["entry"])
                             - cost(r["symbol"], r["qty"], r["entry"], r["exit_price"]), 2)
        picks.append(r)
    return picks, good, rows


def stats(days):
    """days = [(date, picks)] -> totals."""
    picks = [p for _, ps in days for p in ps]
    total, peak, drop = 0.0, 0.0, 0.0
    daily = [sum(p["net"] for p in ps) for _, ps in days]
    for d in daily:
        total += d
        peak = max(peak, total)
        drop = max(drop, peak - total)
    return {"trades": len(picks), "wins": sum(1 for p in picks if p["net"] > 0),
            "targets": sum(1 for p in picks if p["exit"] == "target"),
            "stops": sum(1 for p in picks if p["exit"] == "stop"),
            "gross_r": round(sum(p["r"] for p in picks), 2), "net": round(total, 2),
            "good_days": sum(1 for d in daily if d > 0), "bad_days": sum(1 for d in daily if d < 0),
            "worst_day": round(min(daily or [0]), 2), "drawdown": round(drop, 2)}


def report(res):
    lines = ["# Backtest: %d sessions, %s to %s" % (res["sessions"], res["from"], res["to"]), "",
             "Budget Rs %.0f, top 3 a day. Net is after charges." % res["budget"], "",
             "| time | trades | winners | targets | stops | up days | down days | net Rs | worst day | biggest fall |",
             "| - | - | - | - | - | - | - | - | - | - |"]
    for hhmm, s in sorted(res["times"].items()):
        lines.append("| %s | %d | %d | %d | %d | %d | %d | %.2f | %.2f | %.2f |" % (
            hhmm, s["trades"], s["wins"], s["targets"], s["stops"], s["good_days"], s["bad_days"], s["net"],
            s["worst_day"], s["drawdown"]))
    lines += ["", "Rule comparison: total R over all three times, BEFORE charges.", "",
              "| rules | total R |", "| - | - |"]
    lines += ["| %s | %+.2f |" % kv for kv in sorted(res["rules"].items(), key=lambda kv: -kv[1])]
    lines += ["", "Why shares that rose 2%+ after 10:15 were not picked:", ""]
    lines += ["- %s: %d" % kv for kv in sorted(res["missed_why"].items(), key=lambda kv: -kv[1])]
    lines += ["", "## Day by day (net Rs)", "", "| date | " + " | ".join(sorted(res["times"])) + " | top 3 at 10:15 |",
              "|" + " - |" * (len(res["times"]) + 2)]
    for d in res["days"]:
        lines.append("| %s | %s | %s |" % (d["date"], " | ".join(
            "%.2f" % sum(p["net"] for p in d["picks"][t]) for t in sorted(res["times"])),
            ", ".join(p["symbol"] for p in d["picks"].get("10:15", [])) or "none"))
    lines += ["", "Estimates, not real fills: no slippage, no missed limit entries. The pool of 500 shares is taken "
              "from today's list. Picking the best rule from this same data will look better than it trades.", ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backtest the top 3 over past sessions (trader-scanner).")
    ap.add_argument("--days", type=int, default=30, help="sessions to test")
    ap.add_argument("--budget", type=float, help="instead of the budget in trader/config.json")
    a = ap.parse_args(argv)
    try:
        if not 1 <= a.days <= 120:
            raise ValueError("--days wants 1 to 120")
        cfg = journal.account.resolve(journal.read("trader/config.json", {}), a.budget)[0]
        if not os.path.exists(scan.DEFAULT_UNIVERSE) and scan.main(["universe"]):
            raise ValueError("could not build the share list")
        symbols = scan.symbols_from_file(scan.DEFAULT_UNIVERSE)
        known = upstox.instruments(scan.CACHE)
        end = nse.now().date() - datetime.timedelta(1)
        first = end - datetime.timedelta(int(a.days * 1.6) + 45)
        daily, failed = {}, 0
        print("Daily candles for %d shares..." % len(symbols), flush=True)
        for sym in symbols:
            try:
                daily[sym] = by_day(fetch(sym, known[sym]["key"], "days", 1, first, end))
            except KeyError:
                failed += 1
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed += 1
        if not daily:
            raise ValueError("no candles from Upstox")
        calendar = sorted({d for days in daily.values() for d in days})[-a.days:]
        pools = {d: most_traded(daily, d) for d in calendar}
        wanted = sorted({s for pool in pools.values() for s in pool})
        print("5-minute candles for %d shares..." % len(wanted), flush=True)
        minute = {}
        for n, sym in enumerate(wanted, 1):
            try:
                minute[sym] = by_day(fetch(sym, known[sym]["key"], "minutes", scan.BAR_MIN, calendar[0], calendar[-1]))
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed += 1
            if n % 50 == 0:
                print("  %d of %d" % (n, len(wanted)), flush=True)
        costs = {}

        def cost(sym, qty, entry, exit_price):
            key = (sym, qty, entry, exit_price)
            if key not in costs:
                costs[key] = charges.round_trip(*key)
            return costs[key]

        res = {"from": calendar[0].isoformat(), "to": calendar[-1].isoformat(), "sessions": len(calendar),
               "budget": float(cfg.get("budget") or 0), "rules": {}, "missed_why": {}, "days": [], "failed": failed}
        for day in calendar:
            data = {s: minute[s][day] for s in pools[day] if day in minute.get(s, {})}
            entry = {"date": day.isoformat(), "picks": {}}
            for hhmm in journal.TIMES:
                picks, good, rows = trade_day(data, day, cfg, hhmm, cost)
                entry["picks"][hhmm] = picks
                for c in journal.compare(data, day, hhmm, cfg.get("max_loss_per_trade_inr")):
                    res["rules"][c["rules"]] = round(res["rules"].get(c["rules"], 0.0) + c["total_r"], 2)
                if hhmm == journal.MAIN_TIME:
                    for m in journal.missed(data, day, hhmm, good, rows, show=1000):
                        for why in m["why"].split(", "):
                            res["missed_why"][why] = res["missed_why"].get(why, 0) + 1
            res["days"].append(entry)
        res["times"] = {t: stats([(d["date"], d["picks"][t]) for d in res["days"]]) for t in journal.TIMES}
        folder = os.path.join(journal.ROOT, "backtest-%s" % nse.now().date().isoformat())
        journal.write(os.path.join(folder, "backtest.json"), res)
        text = report(res)
        journal.write(os.path.join(folder, "report.md"), text)
        print(text)
        if failed:
            print("%d download(s) failed: those shares are missing from the test." % failed)
        print("Saved %s" % os.path.join(folder, "report.md"))
    except (OSError, ValueError, KeyError, upstox.UpstoxError) as e:
        print("backtest.py: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

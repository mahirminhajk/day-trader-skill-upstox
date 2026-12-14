#!/usr/bin/env python3
"""Order the breakout list by fixed rules. Standard library only; data from Upstox.

    python3 scan.py orb            # first: today's list
    python3 rank.py                # then: the ones that pass every rule, best first
    python3 rank.py --top 10 --max-over 1.5

A share passes when, on its latest 5-minute bar, it is
  still above its opening range, by no more than --max-over percent,
  above the day's average traded price (VWAP),
  0.3% to 2% above the range midpoint (the stop),
  and one share risks no more than your max loss per trade.
Passing shares are ordered by volume: the last 30 minutes against the day's
average bar. It ranks what matches the rules. It does not know what will rise,
and these rules have not been shown to make money.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trader-common"))
import account
import chart as ch
import nse
import scan
import upstox

MIN_STOP_PCT, MAX_STOP_PCT = 0.3, 2.0
RECENT = 6  # 5-minute bars = 30 minutes


def judge(hit, s, max_over, max_loss):
    """(passes, row) for one hit and its candle series."""
    last, total = s["c"][-1], sum(s["v"])
    vwap = sum((h + l + c) / 3.0 * v for h, l, c, v in zip(s["h"], s["l"], s["c"], s["v"])) / total if total else None
    stop = (hit["or_high"] + hit["or_low"]) / 2.0
    over = 100.0 * (last / hit["or_high"] - 1)
    stop_pct = 100.0 * (last - stop) / last
    recent = s["v"][-RECENT:]
    volume = (sum(recent) / len(recent)) / (total / len(s["v"])) if total else 0.0
    ok = bool(0 < over <= max_over and vwap and last > vwap and MIN_STOP_PCT <= stop_pct <= MAX_STOP_PCT
              and (not max_loss or last - stop <= max_loss))
    return ok, {"symbol": hit["symbol"], "last": round(last, 2), "over_pct": round(over, 2),
                "stop": round(stop, 2), "stop_pct": round(stop_pct, 2), "volume_x": round(volume, 2)}


def completed(series, now):
    """The series cut to today's bars that have closed by `now`, volume included."""
    n = len(scan.session_bars(series, now.date(), now))
    return {k: series[k][:n] for k in ("h", "l", "c", "v")} if n else None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Order the breakout list by fixed rules (trader-scanner).")
    ap.add_argument("--watchlist", default="trader/watchlist.json")
    ap.add_argument("--config", default="trader/config.json")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--max-over", type=float, default=1.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--now", help="replay: use only bars closed by this time, e.g. \"2026-12-14 10:15\"")
    a = ap.parse_args(argv)
    try:
        with open(a.watchlist, encoding="utf-8") as fh:
            doc = json.load(fh)
        now = scan.parse_now(a.now)
        today = now.date().isoformat()
        if doc.get("mode") != "orb" or not str(doc.get("as_of", "")).startswith(today):
            raise ValueError("%s is not today's breakout list: run scan.py orb first" % a.watchlist)
        cfg = {}
        if os.path.exists(a.config):
            with open(a.config, encoding="utf-8") as fh:
                cfg = account.resolve(json.load(fh))[0]
        known = upstox.instruments(ch.CACHE)
        rows, failed = [], 0
        for hit in doc.get("hits", []):
            try:
                s = upstox.intraday(known[hit["symbol"]]["key"], 5)
                s = completed(s, now)
                if not s:
                    raise upstox.UpstoxError("no bars")
            except (KeyError, upstox.UpstoxError):
                failed += 1
                continue
            ok, row = judge(hit, s, a.max_over, cfg.get("max_loss_per_trade_inr"))
            if ok:
                rows.append(row)
    except (OSError, ValueError, upstox.UpstoxError) as e:
        print("rank.py: %s" % e, file=sys.stderr)
        return 1
    rows.sort(key=lambda r: -r["volume_x"])
    if a.json:
        print(json.dumps({"rows": rows[:a.top], "passed": len(rows), "failed": failed}, indent=2))
        return 0 if rows else 1
    print("%d of %d shares pass every rule, busiest first (%s IST):" % (len(rows), len(doc.get("hits", [])),
                                                                      nse.now().strftime("%H:%M")))
    for n, r in enumerate(rows[:a.top], 1):
        print("%d. %-12s Rs %10.2f  %+.2f%% over range  stop %10.2f (%.2f%% below)  volume %.2fx" % (
            n, r["symbol"], r["last"], r["over_pct"], r["stop"], r["stop_pct"], r["volume_x"]))
    if failed:
        print("%d share(s) could not be read." % failed)
    if not rows:
        print("Nothing passes. Not trading is a result.")
    print("A ranking by fixed rules, not advice or a forecast.")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())

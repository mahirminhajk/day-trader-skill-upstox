#!/usr/bin/env python3
"""Which shares, ranked at 10:00, keep going or reverse by 15:10? Read-only, sends nothing.

Not a rule test: it measures each ranking so rules can be written from it. On
the DESIGN sessions only (the holdout in research.py is not read), the pool is
ranked by one measure at a time and the move from the 10:00 price to 15:10 is
averaged for the top and bottom tenth and the top and bottom 3.

    python3 selection.py        # from the daily folder; uses research.py's candles
"""

import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trader-common"))
sys.path.insert(0, HERE)
import backtest
import journal
import research
import scan
import upstox

BARS = 9  # 9:15 to 10:00
TENTH, FEW = 10, 3
HURDLE = 0.27  # % of a Rs 11,000 trade: charges about Rs 20, slippage about Rs 10

FEATURES = (
    ("move since yesterday's close", "day_move"),
    ("opening gap", "gap"),
    ("move since the open", "from_open"),
    ("volume vs 10-day average", "rvol"),
    ("range so far vs usual day", "range"),
    ("distance above VWAP", "vwap"),
    ("place in the range so far", "place"),
    ("yesterday's return", "prev1"),
    ("5-day return", "prev5"),
)


def features(days, past, day):
    """(measures at 10:00, % move from there to 15:10), or None.

    days = {date: 5-minute series}, past = daily series of the sessions before `day`, oldest first."""
    s = days.get(day)
    if not s or len(s["t"]) <= BARS or len(past) < 15:
        return None
    if s["t"][0].time() != datetime.time(9, 15) or s["t"][BARS - 1].time() != datetime.time(9, 55):
        return None
    later = [c for t, c in zip(s["t"][BARS:], s["c"][BARS:]) if t.time() < journal.FLAT]
    rvol = research.relative_volume(days, day, datetime.time(9, 55))
    if not later or rvol is None:
        return None
    o, price = s["o"][0], s["c"][BARS - 1]
    high, low = max(s["h"][:BARS]), min(s["l"][:BARS])
    volume = sum(s["v"][:BARS])
    closes = [d["c"][-1] for d in past]
    usual = sum(100.0 * (d["h"][-1] - d["l"][-1]) / d["c"][-1] for d in past[-14:]) / 14
    if high == low or not volume or not usual:
        return None
    vwap = sum((h + l + c) / 3.0 * v for h, l, c, v in
               zip(s["h"][:BARS], s["l"][:BARS], s["c"][:BARS], s["v"][:BARS])) / volume
    row = {"day_move": 100.0 * (price / closes[-1] - 1), "gap": 100.0 * (o / closes[-1] - 1),
           "from_open": 100.0 * (price / o - 1), "rvol": rvol, "range": 100.0 * (high - low) / price / usual,
           "vwap": 100.0 * (price / vwap - 1), "place": (price - low) / (high - low),
           "prev1": 100.0 * (closes[-1] / closes[-2] - 1), "prev5": 100.0 * (closes[-1] / closes[-6] - 1)}
    return row, 100.0 * (later[-1] / price - 1)


def mean(values):
    return sum(values) / len(values) if values else 0.0


def tstat(values):
    n = len(values)
    if n < 2:
        return 0.0
    m = mean(values)
    var = sum((v - m) ** 2 for v in values) / (n - 1)
    return m / (var / n) ** 0.5 if var else 0.0


def day_buckets(rows, key):
    """[(measures, forward)] for one day -> forward move of each end of the ranking."""
    ranked = [f for _, f in sorted(((r[key], f) for r, f in rows), key=lambda x: x[0])]
    return {"top": mean(ranked[-TENTH:]), "bottom": mean(ranked[:TENTH]),
            "top3": mean(ranked[-FEW:]), "bottom3": mean(ranked[:FEW]), "all": mean(ranked)}


def summarise(days):
    """[day_buckets] in date order -> averages, the spread and its halves."""
    out = {k: mean([d[k] for d in days]) for k in ("top", "bottom", "top3", "bottom3", "all")}
    spread = [d["top"] - d["bottom"] for d in days]
    half = len(spread) // 2
    out.update(spread=mean(spread), older=mean(spread[:half]), newer=mean(spread[half:]), t=tstat(spread))
    for k in ("top", "bottom", "top3", "bottom3"):
        out[k + "_older"] = mean([d[k] for d in days[:half]])
        out[k + "_newer"] = mean([d[k] for d in days[half:]])
    return out


def trades_worth(s):
    """Ends of a ranking whose raw move beats the hurdle in both halves: (end, side, older, newer)."""
    out = []
    for end in ("top", "bottom", "top3", "bottom3"):
        older, newer = s[end + "_older"], s[end + "_newer"]
        for side, sign in (("buy", 1), ("short", -1)):
            if min(sign * older, sign * newer) > HURDLE:
                out.append((end, side, sign * older, sign * newer))
    return out


def table(results):
    lines = ["| ranked by | top 10 | bottom 10 | top 3 | bottom 3 | pool | top minus bottom | older half | "
             "newer half | t |", "|" + " - |" * 10]
    lines += ["| %s | %+.3f | %+.3f | %+.3f | %+.3f | %+.3f | %+.3f | %+.3f | %+.3f | %+.1f |" % (
        name, s["top"], s["bottom"], s["top3"], s["bottom3"], s["all"], s["spread"], s["older"], s["newer"], s["t"])
        for name, s in results]
    return lines


def load(first, last):
    """(calendar, pools, 5-minute, daily, Nifty) for the sessions first..last, from research.py's candles."""
    symbols = scan.symbols_from_file(scan.DEFAULT_UNIVERSE)
    known = upstox.instruments(scan.CACHE)
    daily, failed = {}, 0
    print("Daily candles...", flush=True)
    for sym in symbols:
        try:
            daily[sym] = backtest.by_day(backtest.fetch(sym, known[sym]["key"], "days", 1, research.DAILY_FROM, research.DESIGN[1]))
        except (KeyError, upstox.UpstoxError) as e:
            if "token" in str(e):
                raise
            failed += 1
    backtest.check_complete(failed, len(symbols))
    calendar = sorted({d for days in daily.values() for d in days if first <= d <= last})
    pools = {d: backtest.most_traded(daily, d, top=research.POOL) for d in calendar}
    wanted = sorted({s for p in pools.values() for s in p})
    print("5-minute candles for %d shares, %d sessions..." % (len(wanted), len(calendar)), flush=True)
    minute = {}
    for sym in wanted:
        try:
            # research.py's files start at the holdout; the days before DESIGN are only volume history
            saved = backtest.by_day(backtest.fetch(sym, known[sym]["key"], "minutes", 5, research.HOLDOUT[0], research.DESIGN[1]))
            minute[sym] = saved
        except upstox.UpstoxError as e:
            if "token" in str(e):
                raise
            failed += 1
    backtest.check_complete(failed, len(wanted))
    nifty = backtest.by_day(backtest.fetch("NIFTY", backtest.NIFTY, "minutes", 5, research.HOLDOUT[0], research.DESIGN[1]))

    return calendar, pools, minute, daily, nifty


def main():
    calendar, pools, minute, daily, nifty = load(*research.DESIGN)

    sessions = []  # (nifty up at 10:00, rows)
    for day in calendar:
        rows = []
        for sym in pools[day]:
            past = [daily[sym][d] for d in sorted(daily[sym]) if d < day]
            found = features(minute.get(sym, {}), past, day)
            if found:
                rows.append(found)
        if len(rows) >= 3 * TENTH:
            index = backtest.change(nifty[day], "10:00") if day in nifty else None
            sessions.append((None if index is None else index > 0, rows))

    lines = ["# Stock selection at 10:00: %d sessions, %s to %s" % (len(sessions), calendar[0], calendar[-1]), "",
             "Pool: top %d by earlier turnover. Figures are the average %% move from the 10:00 price to 15:10, "
             "BEFORE costs. A trade needs about %.2f%% to pay for itself." % (research.POOL, HURDLE), ""]
    worth = []
    for title, keep in (("All sessions", (True, False, None)), ("Nifty above its open at 10:00", (True,)),
                        ("Nifty below its open at 10:00", (False,))):
        picked = [rows for up, rows in sessions if up in keep]
        results = [(name, summarise([day_buckets(rows, key) for rows in picked])) for name, key in FEATURES]
        lines += ["## %s (%d)" % (title, len(picked)), ""] + table(results) + [""]
        worth += [(title, name) + w for name, s in results for w in trades_worth(s)]
    lines += ["## Ends that beat %.2f%% in both halves" % HURDLE, ""]
    lines += ["- %s, %s: %s the %s, %.3f%% then %.3f%%" % (t, n, side, e, a, b) for t, n, e, side, a, b in worth] \
        or ["None."]
    lines += ["", "Caveats: the 500-share list is today's; about 100 looks were taken, so some large numbers are "
              "luck; entry at the exact 10:00 price; shorts assume the share can be shorted.", ""]
    text = "\n".join(lines)
    journal.write(os.path.join(journal.ROOT, "selection", "report.md"), text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

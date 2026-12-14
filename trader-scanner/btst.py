#!/usr/bin/env python3
"""Buy at 15:10, sell the next morning. Read-only, sends nothing.

Six variants, fixed before the run, on the most traded shares of each day, at
two sizes. Delivery charges as Upstox quoted them (Rs 30 brokerage a side, STT
on both sides, Rs 20 + GST to take a share out of the account). No stop works
overnight. A variant passes on the DESIGN sessions with 60+ trades and a profit
after charges and slippage in both halves; only passers are run, once, on the
HOLDOUT.

    python3 btst.py            # from the daily folder; uses research.py's candles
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
import selection

SLIP = 0.1  # % worse on each side
BUY_BAR = datetime.time(15, 5)  # its close is the 15:10 price
# capital, shares bought each day
SIZES = ((20000.0, 1), (200000.0, 4))
# name, ranked by, filter, minutes after 9:15 to sell, only when the Nifty is up on the day
CANDIDATES = (
    ("day's biggest gainers near the high, sell 9:15", "move", "high", 0, False),
    ("day's biggest gainers near the high, sell 9:45", "move", "high", 30, False),
    ("same, Nifty up, sell 9:15", "move", "high", 0, True),
    ("20-day high on 2x volume, sell 9:15", "rvol", "breakout", 0, False),
    ("day's biggest losers, sell 9:15", "fall", "down", 0, False),
    ("heaviest volume closing near the high, sell 9:15", "rvol", "high", 0, False),
)


def charges(buy, sell):
    """Delivery round trip in rupees for a buy worth `buy` and a sale worth `sell`."""
    turnover = buy + sell
    taxed = 30.0 * 2 + 0.000031 * turnover  # brokerage, exchange and SEBI
    return 1.18 * taxed + 0.001 * turnover + 0.00015 * buy + 23.6


def at_close(series, past, days, day):
    """The measures at 15:10, or None."""
    bars = [i for i, t in enumerate(series["t"]) if t.time() <= BUY_BAR]
    if len(past) < 20 or not bars or series["t"][bars[-1]].time() != BUY_BAR:
        return None
    end = bars[-1] + 1
    price = series["c"][end - 1]
    high, low = max(series["h"][:end]), min(series["l"][:end])
    rvol = research.relative_volume(days, day, BUY_BAR)
    if high == low or rvol is None:
        return None
    move = 100.0 * (price / past[-1]["c"][-1] - 1)
    return {"price": price, "move": move, "fall": -move, "rvol": rvol, "place": (price - low) / (high - low),
            "new_high": price > max(d["h"][-1] for d in past[-20:])}


def qualifies(row, rule):
    if rule == "high":
        return row["move"] > 0 and row["place"] >= 0.8
    if rule == "breakout":
        return row["new_high"] and row["rvol"] >= 2
    return row["move"] < 0


def sale(series, minutes):
    """The next morning's price: the open, or the close of the bar ending `minutes` after it."""
    if not series or series["t"][0].time() != datetime.time(9, 15):
        return None
    if not minutes:
        return series["o"][0]
    last = minutes // 5 - 1
    return series["c"][last] if len(series["c"]) > last else None


def measures(day, pool, minute, daily):
    """[(symbol, at_close row)] for the pool; worked out once a day, used by every variant."""
    out = []
    for sym in pool:
        days = minute.get(sym, {})
        if day in days:
            past = [daily[sym][d] for d in sorted(daily[sym]) if d < day]
            row = at_close(days[day], past, days, day)
            if row:
                out.append((sym, row))
    return out


def picks(candidate, after, rows, minute):
    """[(symbol, buy, sell)] best ranked first."""
    _, key, rule, minutes, _ = candidate
    found = []
    for sym, row in rows:
        if not qualifies(row, rule):
            continue
        sell = sale(minute[sym].get(after), minutes)
        # a jump over 20% overnight is an unadjusted split or bonus, not a price move
        if sell and abs(sell / row["price"] - 1) <= 0.2:
            found.append((-row[key], sym, row["price"], sell))
    return [f[1:] for f in sorted(found)]


def trade(sym, buy, sell, money):
    qty = int(money // buy)
    if not qty:
        return None
    net = qty * (sell - buy) - charges(qty * buy, qty * sell)
    return {"symbol": sym, "exit": "morning", "r": 0.0, "gross": 100.0 * (sell / buy - 1), "net": round(net, 2),
            "net_slip": round(net - qty * (buy + sell) * SLIP / 100.0, 2)}


def nifty_up(nifty, day, before):
    """Is the Nifty at 15:10 above the last price of the session before?"""
    today = nifty.get(day)
    if not today:
        return False
    now = [c for t, c in zip(today["t"], today["c"]) if t.time() <= BUY_BAR]
    last = nifty.get(before)
    base = last["c"][-1] if last else today["o"][0]
    return bool(now) and now[-1] > base


def main():
    def run(wanted, period):
        calendar, pools, minute, daily, nifty = selection.load(*period)
        previous = {}
        for d in sorted({d for days in daily.values() for d in days}):
            previous[d] = previous.get("last")
            previous["last"] = d
        rows = {d: measures(d, pools[d], minute, daily) for d in calendar}
        out = []
        for candidate, capital, count in wanted:
            days = []
            for day, after in zip(calendar, calendar[1:]):
                if candidate[4] and not nifty_up(nifty, day, previous.get(day)):
                    days.append((day, []))
                    continue
                found = [trade(s, b, v, capital / count)
                         for s, b, v in picks(candidate, after, rows[day], minute)[:count]]
                days.append((day, [t for t in found if t]))
            s = research.score(days)
            done = [t for _, ts in days for t in ts]
            s["gross_pct"] = selection.mean([t["gross"] for t in done])
            out.append(((candidate, capital, count), s))
        return out

    def table(results, verdicts):
        lines = ["| variant | capital | trades | winners | average move | net Rs | with slippage | older half | "
                 "newer half | verdict |", "|" + " - |" * 10]
        lines += ["| %s | %.0f | %d | %d | %+.2f%% | %.0f | %.0f | %.0f | %.0f | %s |" % (
            c[0][0], c[1], s["trades"], s["wins"], s["gross_pct"], s["net"], s["slip_net"], s["slip_older"],
            s["slip_newer"], v) for (c, s), v in zip(results, verdicts)]
        return lines

    everything = [(c, capital, count) for capital, count in SIZES for c in CANDIDATES]
    design = run(everything, research.DESIGN)
    passed = [w for w, s in design if research.passes(s)]
    lines = ["# Buy at 15:10, sell next morning", "",
             "Top %d shares by earlier turnover. 'Average move' is per trade BEFORE costs. Slippage %.1f%% a side."
             % (research.POOL, SLIP), "", "## Design sessions (%s to %s)" % research.DESIGN, ""]
    lines += table(design, ["pass" if w in passed else "fail" for w, _ in design])
    lines += ["", "## Holdout sessions (%s to %s), only for those that passed" % research.HOLDOUT, ""]
    if passed:
        hold = run(passed, research.HOLDOUT)
        lines += table(hold, ["WINNER" if s["slip_net"] > 0 else "fail" for _, s in hold])
    else:
        lines.append("Nothing passed the design sessions, so the holdout was not touched.")
    lines += ["", "Caveats: estimates from 5-minute bars; the share list is today's; a bad night has no stop.", ""]
    text = "\n".join(lines)
    journal.write(os.path.join(journal.ROOT, "btst", "report.md"), text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

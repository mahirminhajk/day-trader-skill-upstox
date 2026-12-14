#!/usr/bin/env python3
"""A strict search for a rule that survives costs. Read-only, sends nothing.

Ten candidates, fixed before the run. They are judged on the DESIGN sessions
(net after charges and slippage, positive in both halves, 60+ trades). Only
those that pass are then run, once, on the older HOLDOUT sessions that were
never looked at. No pass on both means there is no winner.

    python3 research.py          # from the daily folder; downloads are cached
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

DAILY_FROM = datetime.date(2025, 6, 1)
HOLDOUT = (datetime.date(2025, 8, 1), datetime.date(2026, 2, 27))
DESIGN = (datetime.date(2026, 3, 2), datetime.date(2026, 12, 11))
POOL, RVOL_DAYS = 100, 10
MIN_STOP, MAX_STOP = 0.3, 3.0
LAST_ENTRY = datetime.time(11, 30)

# name: side (long, short, follow the Nifty), opening-range bars, relative volume, gap %, target in R, Nifty filter
CANDIDATES = (
    ("breakout, volume 2x, target 2R", "long", 3, 2.0, None, 2.0, False),
    ("breakout, volume 3x, hold to 15:10", "long", 3, 3.0, None, None, False),
    ("breakout, volume 2x, Nifty up, hold", "long", 3, 2.0, None, None, True),
    ("breakdown short, volume 2x, Nifty down, 2R", "short", 3, 2.0, None, 2.0, True),
    ("breakdown short, volume 2x, Nifty down, hold", "short", 3, 2.0, None, None, True),
    ("with the Nifty both ways, volume 2x, hold", "follow", 3, 2.0, None, None, True),
    ("gap up 2% and breakout, volume 2x, hold", "long", 3, 2.0, 2.0, None, False),
    ("gap down 2% and breakdown, volume 2x, hold", "short", 3, 2.0, -2.0, None, False),
    ("30-minute range breakout, volume 2x, hold", "long", 6, 2.0, None, None, False),
    ("30-minute range both ways with Nifty, hold", "follow", 6, 2.0, None, None, True),
)


def volume_to(series, clock):
    """Shares traded in the bars up to and including the one starting at `clock`."""
    return sum(v for t, v in zip(series["t"], series["v"]) if t.time() <= clock)


def relative_volume(days, day, clock):
    past = [volume_to(days[d], clock) for d in sorted(days) if d < day][-RVOL_DAYS:]
    if len(past) < RVOL_DAYS or not sum(past):
        return None
    return volume_to(days[day], clock) / (sum(past) / len(past))


def first_break(series, n, side):
    """(index, range high, range low) of the first close outside the opening range, by 11:30."""
    t = series["t"]
    if len(t) <= n or t[0].time() != datetime.time(9, 15):
        return None
    if t[n - 1] - t[0] != datetime.timedelta(minutes=scan.BAR_MIN * (n - 1)):
        return None
    high, low = max(series["h"][:n]), min(series["l"][:n])
    for i in range(n, len(t)):
        if t[i].time() >= LAST_ENTRY:
            break
        c = series["c"][i]
        if (c > high if side > 0 else c < low):
            return i, high, low
    return None


def result(series, i, side, stop, target_r, cfg):
    """One trade entered at the close of bar i, walked to stop, target or 15:10."""
    entry = series["c"][i]
    risk = side * (entry - stop)
    if not MIN_STOP <= 100.0 * risk / entry <= MAX_STOP:
        return None
    target = entry + side * target_r * risk if target_r else None
    how, price = "15:10 close", entry
    for t, h, l, c in zip(series["t"][i + 1:], series["h"][i + 1:], series["l"][i + 1:], series["c"][i + 1:]):
        if t.time() >= journal.FLAT:
            break
        price = c
        if (l <= stop if side > 0 else h >= stop):
            how, price = "stop", stop
            break
        if target and (h >= target if side > 0 else l <= target):
            how, price = "target", target
            break
    # quantity() sizes a long; mirror a short around the entry
    qty = journal.quantity({"entry": entry, "stop": entry - risk}, cfg)
    if not qty:
        return None
    buy, sell = (entry, price) if side > 0 else (price, entry)
    net = qty * (sell - buy) - backtest.estimate_charges("", qty, buy, sell)
    slip = qty * (entry + (0 if how == "target" else price)) * backtest.SLIP / 100.0
    return {"exit": how, "r": round(side * (price - entry) / risk, 2), "net": round(net, 2),
            "net_slip": round(net - slip, 2)}


def trades(candidate, day, pool, minute, daily, nifty, cfg):
    """Up to 3 trades for one day: earliest first, then the highest relative volume."""
    _, mode, n, want_rvol, gap, target_r, market = candidate
    found = []
    for sym in pool:
        days = minute.get(sym, {})
        series = days.get(day)
        if not series:
            continue
        for side in ((1, -1) if mode == "follow" else (1 if mode == "long" else -1,)):
            hit = first_break(series, n, side)
            if not hit:
                continue
            i, high, low = hit
            clock = series["t"][i].time()
            if market:
                index = backtest.change(nifty[day], (series["t"][i] + datetime.timedelta(minutes=scan.BAR_MIN))
                                        .strftime("%H:%M")) if day in nifty else None
                if index is None or index * side <= 0:
                    continue
            if gap is not None:
                before = [d for d in daily.get(sym, {}) if d < day]
                if not before:
                    continue
                move = 100.0 * (series["o"][0] / daily[sym][max(before)]["c"][-1] - 1)
                if (move < gap if gap > 0 else move > gap):
                    continue
            rvol = relative_volume(days, day, clock)
            if rvol is None or rvol < want_rvol:
                continue
            found.append((series["t"][i], -rvol, sym, i, side, (high + low) / 2.0))
    out = []
    for _, _, sym, i, side, stop in sorted(found):
        r = result(minute[sym][day], i, side, stop, target_r, cfg)
        if r:
            out.append(dict(r, symbol=sym))
        if len(out) == 3:
            break
    return out


def passes(s):
    half = s["slip_older"], s["slip_newer"]
    return s["trades"] >= 60 and s["slip_net"] > 0 and min(half) > 0


def score(days):
    """journal-style totals plus both halves after slippage."""
    s = backtest.stats(days)
    half = len(days) // 2
    for key, part in (("slip_older", days[:half]), ("slip_newer", days[half:])):
        s[key] = round(sum(p["net_slip"] for _, ps in part for p in ps), 2)
    return s


def table(rows):
    lines = ["| candidate | trades | winners | net Rs | with slippage | older half | newer half | verdict |",
             "|" + " - |" * 8]
    lines += ["| %s | %d | %d | %.0f | %.0f | %.0f | %.0f | %s |" % (
        name, s["trades"], s["wins"], s["net"], s["slip_net"], s["slip_older"], s["slip_newer"], verdict)
        for name, s, verdict in rows]
    return lines


def main():
    cfg = journal.account.resolve(journal.read("trader/config.json", {}), 20000)[0]
    symbols = scan.symbols_from_file(scan.DEFAULT_UNIVERSE)
    known = upstox.instruments(scan.CACHE)
    daily, failed = {}, 0
    print("Daily candles...", flush=True)
    for sym in symbols:
        try:
            daily[sym] = backtest.by_day(backtest.fetch(sym, known[sym]["key"], "days", 1, DAILY_FROM, DESIGN[1]))
        except (KeyError, upstox.UpstoxError) as e:
            if "token" in str(e):
                raise
            failed += 1
    backtest.check_complete(failed, len(symbols))
    calendar = sorted({d for days in daily.values() for d in days if HOLDOUT[0] <= d <= DESIGN[1]})
    pools = {d: backtest.most_traded(daily, d, top=POOL) for d in calendar}
    wanted = sorted({s for p in pools.values() for s in p})
    print("5-minute candles for %d shares, %d sessions..." % (len(wanted), len(calendar)), flush=True)
    minute = {}
    for n, sym in enumerate(wanted, 1):
        try:
            minute[sym] = backtest.by_day(backtest.fetch(sym, known[sym]["key"], "minutes", 5, HOLDOUT[0], DESIGN[1]))
        except upstox.UpstoxError as e:
            if "token" in str(e):
                raise
            failed += 1
        if n % 25 == 0:
            print("  %d of %d" % (n, len(wanted)), flush=True)
    backtest.check_complete(failed, len(wanted))
    nifty = backtest.by_day(backtest.fetch("NIFTY", backtest.NIFTY, "minutes", 5, HOLDOUT[0], DESIGN[1]))

    def run(candidate, period):
        return score([(d, trades(candidate, d, pools[d], minute, daily, nifty, cfg))
                      for d in calendar if period[0] <= d <= period[1]])

    design, passed = [], []
    for c in CANDIDATES:
        s = run(c, DESIGN)
        design.append((c[0], s, "pass" if passes(s) else "fail"))
        if passes(s):
            passed.append(c)
        print("design: %s -> %.0f" % (c[0], s["slip_net"]), flush=True)
    lines = ["# Search for a rule that survives costs", "",
             "Budget Rs 20000, up to 3 trades a day, top %d shares by earlier turnover." % POOL, "",
             "## Design sessions (%s to %s)" % DESIGN, ""] + table(design)
    lines += ["", "## Holdout sessions (%s to %s), only for those that passed" % HOLDOUT, ""]
    if passed:
        hold = []
        for c in passed:
            s = run(c, HOLDOUT)
            hold.append((c[0], s, "WINNER" if s["slip_net"] > 0 else "fail"))
        lines += table(hold)
    else:
        lines.append("Nothing passed the design sessions, so the holdout was not touched.")
    lines += ["", "Caveats: estimates from 5-minute bars; the pool of 500 shares is today's list; ten tries make "
              "a lucky pass possible even on two periods.", ""]
    text = "\n".join(lines)
    journal.write(os.path.join(journal.ROOT, "research", "report.md"), text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

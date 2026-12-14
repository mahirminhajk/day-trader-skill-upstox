#!/usr/bin/env python3
"""The last untried intraday ideas, in one run. Read-only, sends nothing.

Sixteen variants, fixed before the run: previous-day high and low, peer-group
leader, afternoon momentum, gap-up short, limit-order entry, regime switch,
votes and a long-short pair. Judged on the DESIGN sessions by research.py's
rule; only passers are run, once, on the HOLDOUT.

There is no sector list here, so a share's "sector" is the 8 pool shares whose
daily moves matched its own best over the 60 sessions before.

    python3 remaining.py       # from the daily folder; uses research.py's candles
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

TRADES, PEERS, CORR_DAYS = 3, 8, 60
TEN = selection.BARS - 1  # the bar that closes at 10:00
CLOCK = datetime.time


def at(series, hhmm):
    """Index of the bar starting at hhmm, or None."""
    for i, t in enumerate(series["t"]):
        if t.time() == hhmm:
            return i
    return None


def take(found, cfg, count=TRADES):
    """[(order, symbol, series, i, side, stop, target R)] -> the first `count` that fit the stop and size rules."""
    out = []
    for _, sym, s, i, side, stop, target in sorted(found, key=lambda f: (f[0], f[1])):
        r = research.result(s, i, side, stop, target, cfg)
        if r:
            out.append(dict(r, symbol=sym))
        if len(out) == count:
            break
    return out


# ---------------------------------------------------------------- previous day, gap, afternoon

def prev_high(c, cfg):
    """First close above yesterday's high by 11:30; stop at the day's low so far."""
    found = []
    for sym, s, past, _ in c["shares"]:
        high = past[-1]["h"][-1]
        if s["o"][0] > high:
            continue
        for i, t in enumerate(s["t"]):
            if t.time() >= research.LAST_ENTRY:
                break
            if s["c"][i] > high:
                found.append(((t,), sym, s, i, 1, min(s["l"][:i + 1]), None))
                break
    return take(found, cfg)


def failed_low(c, cfg):
    """Trades under yesterday's low, then first closes back over it by 11:30; target 2R."""
    found = []
    for sym, s, past, _ in c["shares"]:
        low, under = past[-1]["l"][-1], False
        for i, t in enumerate(s["t"]):
            if t.time() >= research.LAST_ENTRY:
                break
            under = under or s["l"][i] < low
            if under and s["c"][i] > low:
                found.append(((t,), sym, s, i, 1, min(s["l"][:i + 1]), 2.0))
                break
    return take(found, cfg)


def gap_short(c, cfg, gap):
    """Gapped up, then closes under the 9:15-9:30 range by 11:30: short, stop at the range high."""
    found = []
    for sym, s, past, _ in c["shares"]:
        if 100.0 * (s["o"][0] / past[-1]["c"][-1] - 1) < gap:
            continue
        hit = research.first_break(s, 3, -1)
        if hit:
            found.append(((s["t"][hit[0]],), sym, s, hit[0], -1, hit[1], None))
    return take(found, cfg)


def afternoon(c, cfg, clock):
    """The 3 biggest gainers since the open at `clock`; stop at the last hour's low."""
    found = []
    for sym, s, _, _ in c["shares"]:
        i = at(s, clock)
        if i is None or i < 12:
            continue
        move = s["c"][i] / s["o"][0] - 1
        if move > 0:
            found.append(((-move,), sym, s, i, 1, min(s["l"][i - 11:i + 1]), None))
    return take(found, cfg)


# ---------------------------------------------------------------- limit entry

def limit_trade(s, placed, price, stop, cfg, bars=12):
    """A buy limit at `price`, good for `bars` bars after bar `placed`. Filled only if the price trades
    below it. No slippage on the way in; the stop counts in the fill bar."""
    for j in range(placed + 1, min(placed + 1 + bars, len(s["t"]))):
        if s["t"][j].time() >= research.LAST_ENTRY:
            return None
        if s["l"][j] < price:
            made = {k: s[k][:j] + [s[k][j]] + s[k][j:] for k in ("t", "o", "h", "l", "c", "v")}
            made["c"][j] = price
            made["h"][j + 1] = min(made["h"][j + 1], price)
            r = research.result(made, j, 1, stop, None, cfg)
            if r:
                r["net_slip"] = round((r["net"] + r["net_slip"]) / 2.0, 2)  # only the exit slips
            return r
    return None


def limit_breakout(c, cfg):
    """Volume 2x breakout, bought back at the range high instead of at the close."""
    found = []
    for sym, s, _, _ in c["shares"]:
        hit = research.first_break(s, 3, 1)
        if not hit:
            continue
        i, high, low = hit
        rvol = research.relative_volume(c["minute"][sym], c["day"], s["t"][i].time())
        if rvol is None or rvol < 2:
            continue
        r = limit_trade(s, i, high, low, cfg)
        if r:
            found.append((s["t"][i], -rvol, sym, r))
    return [dict(f[3], symbol=f[2]) for f in sorted(found, key=lambda f: f[:3])[:TRADES]]


def limit_momentum(c, cfg):
    """The momentum pick at 10:00, bought with a limit at VWAP."""
    out = []
    for sym, s, _, row in sorted(c["at_ten"], key=lambda x: -x[3]["from_open"]):
        price = s["c"][TEN]
        vwap = price / (1 + row["vwap"] / 100.0)
        r = limit_trade(s, TEN, vwap, min(s["l"][:selection.BARS]), cfg) if row["from_open"] > 0 else None
        if r:
            out.append(dict(r, symbol=sym))
        if len(out) == TRADES:
            break
    return out


# ---------------------------------------------------------------- 10:00 rankings

def mid(s):
    return (max(s["h"][:selection.BARS]) + min(s["l"][:selection.BARS])) / 2.0


def at_ten(c, cfg, key, side, count=TRADES):
    """The `count` shares ranked highest by `key` in the trade's direction, stop mid-range."""
    found = [((-side * row[key],), sym, s, TEN, side, mid(s), None) for sym, s, _, row in c["at_ten"]
             if side * row[key] > 0]
    return take(found, cfg, count)


def regime(c, cfg, short_too):
    """Nifty up 0.3% by 10:00: buy leaders. Down 0.3%: short laggards (or stay out). Flat: buy what is
    furthest under VWAP."""
    move = c["nifty_move"]
    if move is None:
        return []
    if move >= 0.3:
        return at_ten(c, cfg, "from_open", 1)
    if move <= -0.3:
        return at_ten(c, cfg, "from_open", -1) if short_too else []
    found = [((row["vwap"],), sym, s, TEN, 1, min(s["l"][:selection.BARS]), None)
             for sym, s, _, row in c["at_ten"] if row["vwap"] < 0]
    return take(found, cfg)


def votes(row, rows):
    """How many of five signals a share has against the rest of the pool."""
    def top(key):
        return row[key] >= sorted(r[key] for r in rows)[-max(1, len(rows) // 10)]

    middle = sorted(r["prev1"] for r in rows)[len(rows) // 2]
    return sum((top("from_open"), top("vwap"), top("rvol"), top("place"), row["prev1"] < middle))


def vote(c, cfg, need):
    rows = [row for _, _, _, row in c["at_ten"]]
    found = [((-votes(row, rows), -row["from_open"]), sym, s, TEN, 1, mid(s), None)
             for sym, s, _, row in c["at_ten"] if votes(row, rows) >= need]
    return take(found, cfg)


def pair(c, cfg, key):
    """Buy the strongest by `key` and short the weakest."""
    return at_ten(c, cfg, key, 1, 1) + at_ten(c, cfg, key, -1, 1)


def correlation(a, b):
    days = [d for d in a if d in b]
    if len(days) < CORR_DAYS // 2:
        return 0.0
    x, y = [a[d] for d in days], [b[d] for d in days]
    mx, my = selection.mean(x), selection.mean(y)
    top = sum((u - mx) * (v - my) for u, v in zip(x, y))
    bottom = (sum((u - mx) ** 2 for u in x) * sum((v - my) ** 2 for v in y)) ** 0.5
    return top / bottom if bottom else 0.0


def peers(c, cfg):
    """Shares that lead the strongest peer groups at 10:00: up more than the group, group up too."""
    moves = {sym: row["from_open"] for sym, _, _, row in c["at_ten"]}
    daily = {}
    for sym, _, past, _ in c["at_ten"]:
        recent = past[-CORR_DAYS - 1:]
        daily[sym] = {i: b["c"][-1] / a["c"][-1] - 1
                      for i, (a, b) in enumerate(zip(recent, recent[1:]), CORR_DAYS + 1 - len(recent))}
    found = []
    for sym, s, _, row in c["at_ten"]:
        near = sorted((o for o in moves if o != sym), key=lambda o: -correlation(daily[sym], daily[o]))[:PEERS]
        group = selection.mean([moves[o] for o in near])
        if group > 0 and row["from_open"] > group:
            found.append(((-group, -row["from_open"]), sym, s, TEN, 1, mid(s), None))
    return take(found, cfg)


CANDIDATES = (
    ("4  break of yesterday's high, hold", prev_high, ()),
    ("4  failed break of yesterday's low, 2R", failed_low, ()),
    ("5  leader of the strongest peer group", peers, ()),
    ("6  afternoon leaders at 13:30", afternoon, (CLOCK(13, 25),)),
    ("6  afternoon leaders at 14:30", afternoon, (CLOCK(14, 25),)),
    ("7  short failed gap-up 2%", gap_short, (2.0,)),
    ("7  short failed gap-up 1%", gap_short, (1.0,)),
    ("8  breakout, limit at range high", limit_breakout, ()),
    ("8  momentum, limit at VWAP", limit_momentum, ()),
    ("9  regime switch, long only", regime, (False,)),
    ("9  regime switch, long and short", regime, (True,)),
    ("11 vote, 3 of 5 signals", vote, (3,)),
    ("11 vote, 4 of 5 signals", vote, (4,)),
    ("12 pair by move since the open", pair, ("from_open",)),
    ("12 pair by distance from VWAP", pair, ("vwap",)),
    ("12 pair by opening gap", pair, ("gap",)),
)


def contexts(period):
    """One dict a session with what every variant reads."""
    calendar, pools, minute, daily, nifty = selection.load(*period)
    for day in calendar:
        shares, ten = [], []
        for sym in pools[day]:
            s = minute.get(sym, {}).get(day)
            past = [daily[sym][d] for d in sorted(daily[sym]) if d < day]
            if not s or len(past) < 15 or s["t"][0].time() != CLOCK(9, 15):
                continue
            shares.append((sym, s, past, None))
            found = selection.features(minute[sym], past, day)
            if found:
                ten.append((sym, s, past, found[0]))
        move = backtest.change(nifty[day], "10:00") if day in nifty else None
        yield {"day": day, "shares": shares, "at_ten": ten if len(ten) >= 3 * selection.TENTH else [],
               "minute": minute, "nifty_move": move}


def run(candidates, period, cfg):
    days = [[] for _ in candidates]
    for c in contexts(period):
        for n, (_, rule, args) in enumerate(candidates):
            days[n].append((c["day"], rule(c, cfg, *args)))
    return [(c, research.score(d)) for c, d in zip(candidates, days)]


def main():
    cfg = journal.account.resolve(journal.read("trader/config.json", {}), 20000)[0]
    design = run(CANDIDATES, research.DESIGN, cfg)
    passed = [c for c, s in design if research.passes(s)]
    lines = ["# The last untried ideas", "",
             "Budget Rs 20000, up to 3 trades a day, top %d shares by earlier turnover." % research.POOL, "",
             "## Design sessions (%s to %s)" % research.DESIGN, ""]
    lines += research.table([(c[0], s, "pass" if c in passed else "fail") for c, s in design])
    lines += ["", "## Holdout sessions (%s to %s), only for those that passed" % research.HOLDOUT, ""]
    if passed:
        lines += research.table([(c[0], s, "WINNER" if s["slip_net"] > 0 else "fail")
                                 for c, s in run(passed, research.HOLDOUT, cfg)])
    else:
        lines.append("Nothing passed the design sessions, so the holdout was not touched.")
    lines += ["", "Caveats: estimates from 5-minute bars; a stop fills at its price; the share list is today's; "
              "shorts assume the share can be shorted; with this many tries a pass can be luck.", ""]
    text = "\n".join(lines)
    journal.write(os.path.join(journal.ROOT, "remaining", "report.md"), text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

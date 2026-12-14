#!/usr/bin/env python3
"""Buy the strongest shares at 10:00 and hold to 15:10. Read-only, sends nothing.

Written from selection.py's result. Four variants, fixed before the run, judged
on the DESIGN sessions by research.py's rule (60+ trades, positive after charges
and slippage in both halves). Only passers are run, once, on the HOLDOUT.

    python3 momentum.py        # from the daily folder; uses research.py's candles
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trader-common"))
sys.path.insert(0, HERE)
import backtest
import journal
import research
import selection

TRADES = 3
# name, ranked by, stop (middle or low of the 9:15-10:00 range), only when the Nifty is below its open
CANDIDATES = (
    ("top 3 since the open, stop mid-range", "from_open", "mid", False),
    ("top 3 since the open, stop range low", "from_open", "low", False),
    ("top 3 since the open, Nifty down, stop mid-range", "from_open", "mid", True),
    ("top 3 since yesterday, Nifty down, stop mid-range", "day_move", "mid", True),
)


def trades(candidate, day, pool, minute, daily, nifty, cfg):
    """Up to 3 trades, going down the ranking past shares whose stop or size does not fit."""
    _, key, where, down_only = candidate
    if down_only:
        index = backtest.change(nifty[day], "10:00") if day in nifty else None
        if index is None or index > 0:
            return []
    ranked = []
    for sym in pool:
        days = minute.get(sym, {})
        past = [daily[sym][d] for d in sorted(daily[sym]) if d < day]
        found = selection.features(days, past, day)
        if found and found[0][key] > 0:
            ranked.append((-found[0][key], sym))
    out = []
    for _, sym in sorted(ranked):
        s = minute[sym][day]
        high, low = max(s["h"][:selection.BARS]), min(s["l"][:selection.BARS])
        stop = low if where == "low" else (high + low) / 2.0
        r = research.result(s, selection.BARS - 1, 1, stop, None, cfg)
        if r:
            out.append(dict(r, symbol=sym))
        if len(out) == TRADES:
            break
    return out


def main():
    cfg = journal.account.resolve(journal.read("trader/config.json", {}), 20000)[0]

    def run(candidates, period):
        calendar, pools, minute, daily, nifty = selection.load(*period)
        out = []
        for c in candidates:
            days = [(d, trades(c, d, pools[d], minute, daily, nifty, cfg)) for d in calendar]
            s = research.score(days)
            s["stopped"] = sum(p["exit"] == "stop" for _, ps in days for p in ps)
            out.append((c, s))
        return out

    design = run(CANDIDATES, research.DESIGN)
    passed = [c for c, s in design if research.passes(s)]
    lines = ["# Momentum at 10:00, held to 15:10", "",
             "Budget Rs 20000, up to 3 trades a day, top %d shares by earlier turnover." % research.POOL, "",
             "## Design sessions (%s to %s)" % research.DESIGN, ""]
    lines += research.table([(c[0], s, "pass" if c in passed else "fail") for c, s in design])
    lines += [""] + ["- %s: %d of %d stopped out" % (c[0], s["stopped"], s["trades"]) for c, s in design]
    lines += ["", "## Holdout sessions (%s to %s), only for those that passed" % research.HOLDOUT, ""]
    if passed:
        lines += research.table([(c[0], s, "WINNER" if s["slip_net"] > 0 else "fail")
                                 for c, s in run(passed, research.HOLDOUT)])
    else:
        lines.append("Nothing passed the design sessions, so the holdout was not touched.")
    lines += ["", "Caveats: estimates from 5-minute bars; a stop fills at its price; the share list is today's; "
              "the idea came from these same design sessions, so only the holdout is a fair test.", ""]
    text = "\n".join(lines)
    journal.write(os.path.join(journal.ROOT, "momentum", "report.md"), text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

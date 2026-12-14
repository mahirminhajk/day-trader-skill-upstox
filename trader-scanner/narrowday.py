#!/usr/bin/env python3
"""Opening-range breakout only after a quiet day (NR7 or inside day). Read-only, sends nothing.

Five variants, fixed before the run. Entries, stops and exits are research.py's
(first close outside the 9:15-9:30 range by 11:30, stop mid-range, up to 3 a
day). Judged on the DESIGN sessions by research.py's rule; only passers are run,
once, on the HOLDOUT.

    python3 narrowday.py       # from the daily folder; uses research.py's candles
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trader-common"))
sys.path.insert(0, HERE)
import journal
import research
import selection


def nr7(past):
    """Yesterday's high-to-low was the smallest of the last 7 sessions."""
    ranges = [d["h"][-1] - d["l"][-1] for d in past[-7:]]
    return len(ranges) == 7 and ranges[-1] < min(ranges[:-1])


def inside(past):
    """Yesterday stayed within the high and low of the day before."""
    return len(past) > 1 and past[-1]["h"][-1] <= past[-2]["h"][-1] and past[-1]["l"][-1] >= past[-2]["l"][-1]


# (quiet-day test, then research.py's candidate: name, side, range bars, relative volume, gap, target R, Nifty filter)
CANDIDATES = (
    (nr7, ("NR7, long, hold", "long", 3, 0.0, None, None, False)),
    (nr7, ("NR7, long, target 2R", "long", 3, 0.0, None, 2.0, False)),
    (nr7, ("NR7, long, volume 2x, hold", "long", 3, 2.0, None, None, False)),
    (nr7, ("NR7, with the Nifty both ways, hold", "follow", 3, 0.0, None, None, True)),
    (inside, ("inside day, long, hold", "long", 3, 0.0, None, None, False)),
)


def trades(candidate, day, pool, minute, daily, nifty, cfg):
    quiet, rule = candidate
    kept = [s for s in pool if quiet([daily[s][d] for d in sorted(daily[s]) if d < day])]
    return research.trades(rule, day, kept, minute, daily, nifty, cfg)


def main():
    cfg = journal.account.resolve(journal.read("trader/config.json", {}), 20000)[0]

    def run(candidates, period):
        calendar, pools, minute, daily, nifty = selection.load(*period)
        return [(c, research.score([(d, trades(c, d, pools[d], minute, daily, nifty, cfg)) for d in calendar]))
                for c in candidates]

    design = run(CANDIDATES, research.DESIGN)
    passed = [c for c, s in design if research.passes(s)]
    lines = ["# Breakout after a quiet day", "",
             "Budget Rs 20000, up to 3 trades a day, top %d shares by earlier turnover." % research.POOL, "",
             "## Design sessions (%s to %s)" % research.DESIGN, ""]
    lines += research.table([(c[1][0], s, "pass" if c in passed else "fail") for c, s in design])
    lines += ["", "## Holdout sessions (%s to %s), only for those that passed" % research.HOLDOUT, ""]
    if passed:
        lines += research.table([(c[1][0], s, "WINNER" if s["slip_net"] > 0 else "fail")
                                 for c, s in run(passed, research.HOLDOUT)])
    else:
        lines.append("Nothing passed the design sessions, so the holdout was not touched.")
    lines += ["", "Caveats: estimates from 5-minute bars; a stop fills at its price; the share list is today's; "
              "shorts assume the share can be shorted.", ""]
    text = "\n".join(lines)
    journal.write(os.path.join(journal.ROOT, "narrowday", "report.md"), text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

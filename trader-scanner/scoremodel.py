#!/usr/bin/env python3
"""Rank shares at 10:00 by a model of all of selection.py's measures together. Read-only, sends nothing.

A ridge regression of each share's move to 15:10, over the pool average, on its
rank in the pool by each measure. Every day is scored by a model fitted only on
the days before it; the first WARMUP days of a period only train. Five variants,
fixed before the run, judged by research.py's rule; only passers are run, once,
on the HOLDOUT.

    python3 scoremodel.py      # from the daily folder; uses research.py's candles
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

WARMUP, RIDGE, TRADES = 60, 10.0, 3
# name, side, stop (middle of the 9:15-10:00 range, or its far end), least predicted edge in %, use the Nifty's direction
CANDIDATES = (
    ("buy the 3 best scores, stop range low", 1, "far", None, False),
    ("buy the 3 best scores, stop mid-range", 1, "mid", None, False),
    ("buy the best scores over 0.15%, stop range low", 1, "far", 0.15, False),
    ("buy the 3 best, model knows Nifty up or down, stop range low", 1, "far", None, True),
    ("short the 3 worst scores, stop range high", -1, "far", None, False),
)


def ranks(rows, nifty_sign):
    """[(measures, forward)] -> one vector a share: its place in the pool on each measure, -0.5 to 0.5.

    With nifty_sign (+1 or -1) each place is repeated times that sign."""
    out = [[] for _ in rows]
    for _, key in selection.FEATURES:
        order = sorted(range(len(rows)), key=lambda i: rows[i][0][key])
        for place, i in enumerate(order):
            out[i].append(place / (len(rows) - 1.0) - 0.5)
    return [x + [nifty_sign * v for v in x] for x in out] if nifty_sign else out


def solve(a, b):
    """x in a x = b, by Gaussian elimination (a is positive definite here)."""
    n = len(b)
    m = [list(row) + [value] for row, value in zip(a, b)]
    for i in range(n):
        for k in range(i + 1, n):
            f = m[k][i] / m[i][i]
            m[k] = [u - f * v for u, v in zip(m[k], m[i])]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (m[i][n] - sum(m[i][j] * x[j] for j in range(i + 1, n))) / m[i][i]
    return x


def walk_forward(sessions, with_nifty):
    """sessions = [(day, nifty sign, [(symbol, measures, forward)])] in date order ->
    ({day: [(predicted edge, symbol)]} for the days after WARMUP, last weights)."""
    size = len(selection.FEATURES) * (2 if with_nifty else 1)
    a = [[RIDGE if i == j else 0.0 for j in range(size)] for i in range(size)]
    b = [0.0] * size
    scores, weights = {}, None
    for n, (day, sign, rows) in enumerate(sessions):
        vectors = ranks([(r, f) for _, r, f in rows], sign if with_nifty else 0)
        if n >= WARMUP:
            weights = solve(a, b)  # before today is added
            scores[day] = [(sum(w * v for w, v in zip(weights, x)), row[0]) for x, row in zip(vectors, rows)]
        usual = selection.mean([f for _, _, f in rows])
        for x, (_, _, forward) in zip(vectors, rows):
            for i in range(size):
                b[i] += x[i] * (forward - usual)
                for j in range(size):
                    a[i][j] += x[i] * x[j]
    return scores, weights


def trades(candidate, day, scored, minute, cfg):
    _, side, where, least, _ = candidate
    out = []
    for score, sym in sorted(scored, key=lambda s: -side * s[0]):
        if least is not None and side * score < least:
            break
        s = minute[sym][day]
        high, low = max(s["h"][:selection.BARS]), min(s["l"][:selection.BARS])
        far = low if side > 0 else high
        stop = far if where == "far" else (high + low) / 2.0
        r = research.result(s, selection.BARS - 1, side, stop, None, cfg)
        if r:
            entry = s["c"][selection.BARS - 1]
            later = [c for t, c in zip(s["t"], s["c"]) if t.time() < journal.FLAT]
            out.append(dict(r, symbol=sym, gross=side * 100.0 * (later[-1] / entry - 1)))
        if len(out) == TRADES:
            break
    return out


def sessions_of(period):
    calendar, pools, minute, daily, nifty = selection.load(*period)
    sessions = []
    for day in calendar:
        index = backtest.change(nifty[day], "10:00") if day in nifty else None
        rows = []
        for sym in pools[day]:
            past = [daily[sym][d] for d in sorted(daily[sym]) if d < day]
            found = selection.features(minute.get(sym, {}), past, day)
            if found:
                rows.append((sym,) + found)
        if index is not None and len(rows) >= 3 * selection.TENTH:
            sessions.append((day, 1 if index > 0 else -1, rows))
    return sessions, minute


def run(candidates, period, cfg):
    sessions, minute = sessions_of(period)
    models = {flag: walk_forward(sessions, flag) for flag in {c[4] for c in candidates}}
    out = []
    for c in candidates:
        scores = models[c[4]][0]
        days = [(d, trades(c, d, scored, minute, cfg)) for d, scored in sorted(scores.items())]
        s = research.score(days)
        s["gross_pct"] = selection.mean([p["gross"] for _, ps in days for p in ps])
        s["sessions"], s["first"] = len(days), days[0][0]
        out.append((c, s))
    return out, models


def table(results, verdicts):
    lines = ["| variant | trades | winners | move before costs | net Rs | with slippage | older half | newer half | "
             "verdict |", "|" + " - |" * 9]
    lines += ["| %s | %d | %d | %+.2f%% | %.0f | %.0f | %.0f | %.0f | %s |" % (
        c[0], s["trades"], s["wins"], s["gross_pct"], s["net"], s["slip_net"], s["slip_older"], s["slip_newer"], v)
        for (c, s), v in zip(results, verdicts)]
    return lines


def main():
    cfg = journal.account.resolve(journal.read("trader/config.json", {}), 20000)[0]
    design, models = run(CANDIDATES, research.DESIGN, cfg)
    passed = [c for c, s in design if research.passes(s)]
    first = design[0][1]
    lines = ["# Score model at 10:00, held to 15:10", "",
             "Budget Rs 20000, up to %d trades a day. Trained only on earlier days; %d warm-up sessions." %
             (TRADES, WARMUP), "",
             "## Design sessions: %d scored, %s to %s" % (first["sessions"], first["first"], research.DESIGN[1]), ""]
    lines += table(design, ["pass" if c in passed else "fail" for c, _ in design])
    lines += ["", "Last weights (plain model): " + ", ".join(
        "%s %+.2f" % (name, w) for (name, _), w in zip(selection.FEATURES, models[False][1])), ""]
    lines += ["## Holdout sessions (%s to %s), only for those that passed" % research.HOLDOUT, ""]
    if passed:
        hold = run(passed, research.HOLDOUT, cfg)[0]
        lines += table(hold, ["WINNER" if s["slip_net"] > 0 else "fail" for _, s in hold])
    else:
        lines.append("Nothing passed the design sessions, so the holdout was not touched.")
    lines += ["", "Caveats: estimates from 5-minute bars; a stop fills at its price; the share list is today's; the "
              "measures were chosen after looking at the design sessions.", ""]
    text = "\n".join(lines)
    journal.write(os.path.join(journal.ROOT, "scoremodel", "report.md"), text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

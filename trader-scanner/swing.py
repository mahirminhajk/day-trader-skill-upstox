#!/usr/bin/env python3
"""Swing backtest on daily candles. Read-only, sends nothing.

Eight rules, fixed before the run, on the 200 most traded shares of each day.
A rule passes only if, after charges and slippage, it beats BOTH holding the
Nifty 50 AND holding that pool of shares equally, in each half of the DESIGN
years. Only passers are then run, once, on the older HOLDOUT years.

    python3 swing.py          # from the daily folder; downloads are cached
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

DATA_FROM = datetime.date(2018, 1, 1)
HOLDOUT = (datetime.date(2019, 1, 1), datetime.date(2022, 12, 31))
DESIGN = (datetime.date(2023, 1, 1), datetime.date(2026, 12, 11))
POOL = 200
SLIP = 0.001  # each side
# capital, positions: Rs 20,000 is the user's; the larger one shows the rules without the flat fees' weight
SIZES = ((20000.0, 2), (200000.0, 8))

# name: entry, stop %, target %, max days held, exit on close below, Nifty above its n-day average
RULES = (
    ("20-day breakout on volume", "breakout", 8, None, 60, "ma20", None),
    ("20-day breakout, Nifty up", "breakout", 8, None, 60, "ma20", 50),
    ("55-day breakout, Nifty up", "high55", 10, None, 250, "low20", 50),
    ("bull flag", "bull_flag", 7, 15, 20, None, None),
    ("reclaimed 20-day average", "reclaim_ma20", 7, None, 60, "ma20", None),
    ("oversold bounce", "oversold_bounce", 7, 10, 10, None, None),
    ("monthly momentum", "momentum", None, None, None, None, None),
    ("monthly momentum, Nifty up", "momentum", None, None, None, None, 100),
)


def prepare(candles):
    """{date: (o, h, l, c, v)} plus the numbers each day's close gives."""
    good = [i for i in range(len(candles["t"])) if min(candles[k][i] or 0 for k in "ohlc") > 0]  # drop empty bars
    candles = {k: [candles[k][i] for i in good] for k in candles}
    days = [t.date() for t in candles["t"]]
    c, h, l, v = candles["c"], candles["h"], candles["l"], candles["v"]
    out = {}
    for i, d in enumerate(days):
        row = {"o": candles["o"][i], "h": h[i], "l": l[i], "c": c[i], "v": v[i], "tags": set()}
        if i >= 126:
            ma20 = sum(c[i - 19:i + 1]) / 20.0
            avg_vol = sum(v[i - 20:i]) / 20.0
            row["ma20"] = ma20
            row["low20"] = min(l[i - 20:i])
            row["turnover"] = sum(x * y for x, y in zip(c[i - 19:i + 1], v[i - 19:i + 1])) / 20.0
            row["rvol"] = v[i] / avg_vol if avg_vol else 0.0
            row["momentum"] = c[i - 21] / c[i - 126] - 1  # six months, leaving out the last one
            row["tags"] = set(scan.find_setups(c[i - 59:i + 1])[0]) - {"breakout_20d"}
            if c[i] > max(c[i - 20:i]) and row["rvol"] >= 1.5:
                row["tags"].add("breakout")
            if c[i] > max(c[i - 55:i]):
                row["tags"].add("high55")
        out[d] = row
    return out


def pools(data, calendar):
    """{date: the POOL most traded shares by the 20 sessions up to that close}"""
    out = {}
    for d in calendar:
        scored = [(-rows[d]["turnover"], sym) for sym, rows in data.items()
                  if d in rows and "turnover" in rows[d] and rows[d]["c"] >= 20]
        out[d] = [sym for _, sym in sorted(scored)[:POOL]]
    return out


def charges(buy_value=None, sell_value=None):
    """One delivery order at Upstox: Rs 30 brokerage, taxes, and the DP fee on a sell."""
    value = buy_value if buy_value is not None else sell_value
    fees = 0.0000317 * value
    total = 30.0 + fees + 0.18 * (30.0 + fees) + 0.001 * value
    return total + (0.00015 * value if buy_value is not None else 23.6)


def uptrend(index, calendar, i, n):
    if n is None:
        return True
    past = [index[d] for d in calendar[max(0, i - n + 1):i + 1]]
    return len(past) == n and past[-1] > sum(past) / n


def simulate(rule, data, pool, index, calendar, start, end, capital, slots):
    """-> [(date, equity)], number of trades, number that made money."""
    _, entry, stop, target, hold, leave, market = rule
    cash, held, curve, results = capital, {}, [], []
    sells, buys = set(), []

    def sell(sym, price):
        nonlocal cash
        pos = held.pop(sym)
        value = pos["qty"] * price * (1 - SLIP)
        cash += value - charges(sell_value=value)
        results.append(value - charges(sell_value=value) - pos["cost"])

    first = next(i for i, d in enumerate(calendar) if d >= start)
    for i in range(first, len(calendar)):
        d = calendar[i]
        if d > end:
            break
        # orders decided at yesterday's close fill at today's open
        for sym in list(sells):
            if sym in held and d in data[sym]:
                sell(sym, data[sym][d]["o"])
                sells.discard(sym)
        equity = cash + sum(p["qty"] * p["last"] for p in held.values())
        for sym in buys:
            row = data[sym].get(d)
            if len(held) >= slots or sym in held or not row:
                continue
            price = row["o"] * (1 + SLIP)
            qty = int(min(equity / slots, cash - 100) / price)
            if qty < 1:
                continue
            cost = qty * price + charges(buy_value=qty * price)
            cash -= cost
            held[sym] = {"qty": qty, "price": price, "cost": cost, "days": 0, "last": price}
        buys = []
        for sym in list(held):
            row, pos = data[sym].get(d), held[sym]
            if not row:
                continue
            pos["days"] += 1
            pos["last"] = row["c"]
            if stop and row["l"] <= pos["price"] * (1 - stop / 100.0):
                sell(sym, min(row["o"], pos["price"] * (1 - stop / 100.0)))
            elif target and row["h"] >= pos["price"] * (1 + target / 100.0):
                sell(sym, max(row["o"], pos["price"] * (1 + target / 100.0)))
            elif (hold and pos["days"] >= hold) or (leave and leave in row and row["c"] < row[leave]):
                sells.add(sym)
        up = uptrend(index, calendar, i, market)
        if entry == "momentum":
            following = calendar[i + 1] if i + 1 < len(calendar) else None
            if following and following.month != d.month:
                ranked = sorted((s for s in pool[d] if up), key=lambda s: -data[s][d]["momentum"])[:slots]
                sells |= set(held) - set(ranked)
                buys = [s for s in ranked if s not in held]
        elif up:
            found = [s for s in pool[d] if entry in data[s][d]["tags"] and s not in held]
            buys = sorted(found, key=lambda s: -data[s][d]["rvol"])[:slots]
        curve.append((d, cash + sum(p["qty"] * p["last"] for p in held.values())))
    return curve, len(results) , sum(r > 0 for r in results)


def index_curve(index, days):
    return [(d, index[d]) for d in days]


def basket_curve(data, pool, days):
    """Every share of yesterday's pool held equally, no charges."""
    value, out = 1.0, [(days[0], 1.0)]
    for before, d in zip(days, days[1:]):
        moves = [data[s][d]["c"] / data[s][before]["c"] - 1 for s in pool[before] if d in data[s]]
        value *= 1 + (sum(moves) / len(moves) if moves else 0)
        out.append((d, value))
    return out


def measure(curve):
    """Return in percent for the whole and each half, and the worst fall from a peak."""
    values = [v for _, v in curve]
    middle = len(values) // 2
    peak, drop = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        drop = max(drop, 1 - v / peak)
    return {"total": 100 * (values[-1] / values[0] - 1), "older": 100 * (values[middle] / values[0] - 1),
            "newer": 100 * (values[-1] / values[middle] - 1), "drop": 100 * drop}


def beats(m, hurdles, keys):
    return all(m[k] > h[k] for h in hurdles for k in keys)


def line(name, m, extra=""):
    return "| %s | %.1f%% | %.1f%% | %.1f%% | %.1f%% | %s |" % (
        name, m["total"], m["older"], m["newer"], m["drop"], extra)


def report(data, pool, index, calendar, period, rules, keys):
    days = [d for d in calendar if period[0] <= d <= period[1]]
    hurdles = [measure(index_curve(index, days)), measure(basket_curve(data, pool, days))]
    lines = ["| rule | return | older half | newer half | worst fall | trades, winners, verdict |", "|" + " - |" * 6,
             line("HOLD the Nifty 50", hurdles[0]), line("HOLD the pool equally", hurdles[1])]
    passed = []
    for capital, slots in SIZES:
        for rule in rules:
            curve, n, wins = simulate(rule, data, pool, index, calendar, period[0], period[1], capital, slots)
            m = measure(curve)
            ok = beats(m, hurdles, keys)
            if ok:
                passed.append((capital, rule))
            text = "%d, %d, %s" % (n, wins, "PASS" if ok else "fail")
            lines.append(line("%s (Rs %.0f)" % (rule[0], capital), m, text))
            print(lines[-1], flush=True)
    return lines, passed


def main():
    symbols = scan.symbols_from_file(scan.DEFAULT_UNIVERSE)
    known = upstox.instruments(scan.CACHE)
    data, failed = {}, 0
    print("Daily candles for %d shares..." % len(symbols), flush=True)
    for n, sym in enumerate(symbols, 1):
        try:
            data[sym] = prepare(backtest.fetch("swing-" + sym, known[sym]["key"], "days", 1, DATA_FROM, DESIGN[1]))
        except (KeyError, upstox.UpstoxError) as e:
            if "token" in str(e):
                raise
            failed += 1
        if n % 100 == 0:
            print("  %d of %d" % (n, len(symbols)), flush=True)
    backtest.check_complete(failed, len(symbols))
    nifty = backtest.fetch("swing-NIFTY", backtest.NIFTY, "days", 1, DATA_FROM, DESIGN[1])
    index = {t.date(): c for t, c in zip(nifty["t"], nifty["c"])}
    calendar = sorted(index)
    jumps = sum(1 for rows in data.values() for a, b in zip(sorted(rows), sorted(rows)[1:])
                if abs(rows[b]["o"] / rows[a]["c"] - 1) > 0.35)
    print("Overnight jumps over 35%%: %d" % jumps, flush=True)
    pool = pools(data, calendar)

    design, passed = report(data, pool, index, calendar, DESIGN, RULES, ("older", "newer"))
    lines = ["# Swing rules, daily candles", "", "## Design %s to %s" % DESIGN, ""] + design
    lines += ["", "## Holdout %s to %s, passers only" % HOLDOUT, ""]
    if not passed:
        lines.append("Nothing passed the design years.")
    for capital, rule in passed:
        days = [d for d in calendar if HOLDOUT[0] <= d <= HOLDOUT[1]]
        hurdles = [measure(index_curve(index, days)), measure(basket_curve(data, pool, days))]
        slots = dict(SIZES)[capital]
        curve, n, wins = simulate(rule, data, pool, index, calendar, HOLDOUT[0], HOLDOUT[1], capital, slots)
        m = measure(curve)
        lines += ["| rule | return | older half | newer half | worst fall | trades, winners, verdict |", "|" + " - |" * 6,
                  line("HOLD the Nifty 50", hurdles[0]), line("HOLD the pool equally", hurdles[1]),
                  line("%s (Rs %.0f)" % (rule[0], capital), m,
                       "%d, %d, %s" % (n, wins, "WINNER" if beats(m, hurdles, ("total",)) else "fail")), ""]
    lines += ["", "Caveats: the list of shares is today's, so companies that fell away are missing; dividends are "
              "left out; %d overnight jumps over 35%% may be unadjusted corporate actions." % jumps]
    journal.write("journal/swing/report.md", "\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except (upstox.UpstoxError, ValueError) as e:
        sys.exit(str(e))

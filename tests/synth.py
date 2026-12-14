"""Synthetic NSE candle files for the offline tests: Upstox's row shape."""

import datetime
import json
import os
import random

DAY = datetime.date(2026, 12, 11)  # a Friday


def rows(day, bars):
    """bars = [(o, h, l, c, v)] from 9:15 on `day`."""
    start = datetime.datetime.combine(day, datetime.time(9, 15))
    return [["%s+05:30" % (start + datetime.timedelta(minutes=5 * k)).isoformat()] + list(b) + [0]
            for k, b in enumerate(bars)]


def write(folder, sym, candles):
    path = os.path.join(folder, sym + ".json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"symbol": sym, "candles": candles[::-1]}, fh)  # newest first, as Upstox sends them
    return path


# range 99 to 102; the fourth bar only wicks above it, the fifth closes above
BREAKOUT = [(100, 101, 99, 100, 1000), (100, 102, 100, 101, 1000), (101, 101.5, 100, 101, 1000),
            (101, 103, 101, 101.9, 1000), (102, 104, 101.8, 103, 3000), (103, 103.5, 102.5, 103.2, 1000)]


def history(days=30, seed=7):
    """`days` full 75-bar sessions before DAY, then the breakout bars on DAY."""
    rng = random.Random(seed)
    out, d, past = [], DAY, []
    while len(past) < days:
        d -= datetime.timedelta(days=1)
        if d.weekday() < 5:
            past.append(d)
    for d in reversed(past):
        price, bars = 100.0, []
        for _ in range(75):
            close = round(price * (1 + rng.uniform(-0.004, 0.0045)), 2)
            bars.append((price, round(max(price, close) * 1.001, 2), round(min(price, close) * 0.999, 2), close, 1000))
            price = close
        out += rows(d, bars)
    return out + rows(DAY, BREAKOUT)

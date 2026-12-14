#!/usr/bin/env python3
"""Intraday margin and leverage for NSE shares, from Upstox. Read-only.

    python3 margin.py BSE MANKIND            # how much of your money one share blocks
    python3 margin.py BSE --qty 10
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trader-common"))
import chart as ch
import charges
import upstox


def leverage(price, qty, margin):
    return round(price * qty / margin, 2) if margin else None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Intraday margin for NSE shares (trader-budget).")
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--qty", type=int, default=1)
    a = ap.parse_args(argv)
    if a.qty < 1:
        ap.error("--qty must be at least 1")
    symbols = [s.upper() for s in a.symbols]
    try:
        needed = charges.margins([(s, a.qty) for s in symbols])
        known = upstox.instruments(ch.CACHE)
        got = upstox.quotes([known[s]["key"] for s in symbols])
        print("%-12s %12s %6s %14s %14s %9s" % ("symbol", "price", "qty", "value", "your money", "leverage"))
        for s, m in zip(symbols, needed):
            price = float((got.get(known[s]["key"]) or {}).get("last_price") or 0)
            print("%-12s %12.2f %6d %14.2f %14.2f %8sx" % (s, price, a.qty, price * a.qty, m,
                                                         leverage(price, a.qty, m) if price else "?"))
    except upstox.UpstoxError as e:
        print("margin.py: %s" % e, file=sys.stderr)
        return 1
    print("\nMargin changes daily by share. It does not reduce the loss: a fall costs the same on the full value.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

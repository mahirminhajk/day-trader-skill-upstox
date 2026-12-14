#!/usr/bin/env python3
"""FII / DII flow tracker for trader-fiidii. Standard library only; data from Upstox.

Cash market buying and selling by foreign (FII) and domestic (DII)
institutions, in Rs crore, and the FII long / short position in index futures.

    python3 flows.py                  # last 10 sessions
    python3 flows.py --days 30
    python3 flows.py --monthly
    python3 flows.py --json

Published after the close, for the whole market (not one share). Upstox has it
from 1 April 2026, 30 sessions a request. --offline DIR reads fii.json and
dii.json (the raw "data" of /v2/market/fii and /v2/market/dii).
"""

import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trader-common"))
import nse
import upstox

CASH = "NSE_EQ|CASH"
FUTURES = "NSE_FO|INDEX_FUTURES"


def fetch(monthly, offline=None):
    if offline:
        out = []
        for name in ("fii", "dii"):
            with open(os.path.join(offline, name + ".json"), encoding="utf-8") as fh:
                out.append(json.load(fh))
        return out
    interval = "1M" if monthly else "1D"
    return (upstox.get("/v2/market/fii", {"data_type": CASH + "," + FUTURES, "interval": interval}) or {},
            upstox.get("/v2/market/dii", {"data_type": CASH, "interval": interval}) or {})


def by_date(rows):
    return {datetime.datetime.fromtimestamp(r["time_stamp"] / 1000, nse.IST).date().isoformat(): r for r in rows or []}


def net(row):
    return round(row["buy_amount"] - row["sell_amount"], 2) if row else None


def table(fii, dii, days):
    """Rows newest first: {"date", "fii_net", "dii_net", "fii_long_pct"}."""
    f, d, fut = by_date(fii.get(CASH)), by_date(dii.get(CASH)), by_date(fii.get(FUTURES))
    out = []
    for date in sorted(set(f) | set(d), reverse=True)[:days]:
        x = fut.get(date) or {}
        total = x.get("total_long_contracts", 0) + x.get("total_short_contracts", 0)
        out.append({"date": date, "fii_net": net(f.get(date)), "dii_net": net(d.get(date)),
                    "fii_long_pct": round(100.0 * x["total_long_contracts"] / total, 1) if total else None})
    return out


def totals(rows, spans=(5, 10, 20)):
    return {n: {k: round(sum(r[k] or 0 for r in rows[:n]), 2) for k in ("fii_net", "dii_net")}
            for n in spans if len(rows) >= n}


def _c(x):
    return "-" if x is None else "{:+,.0f}".format(x)


def main(argv=None):
    ap = argparse.ArgumentParser(description="FII and DII flows (trader-fiidii).")
    ap.add_argument("--days", type=int, default=10, help="rows to show (30 at most)")
    ap.add_argument("--monthly", action="store_true")
    ap.add_argument("--offline", metavar="DIR")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        fii, dii = fetch(a.monthly, a.offline)
    except (upstox.UpstoxError, OSError, ValueError) as e:
        print("flows.py: %s" % e, file=sys.stderr)
        return 1
    every = table(fii, dii, 30)
    rows = every[:max(a.days, 0)]
    if not rows:
        print("flows.py: Upstox sent no flow data", file=sys.stderr)
        return 1
    sums = {} if a.monthly else totals(every)
    if a.json:
        print(json.dumps({"rows": rows, "totals": sums}, indent=2))
        return 0
    print("%-12s %12s %12s %16s" % ("month" if a.monthly else "session", "FII net", "DII net", "FII index long"))
    for r in rows:
        print("%-12s %12s %12s %16s" % (r["date"][:7] if a.monthly else r["date"], _c(r["fii_net"]), _c(r["dii_net"]),
                                        "-" if r["fii_long_pct"] is None else "%.1f%%" % r["fii_long_pct"]))
    for n, t in sums.items():
        print("last %-2d      %12s %12s" % (n, _c(t["fii_net"]), _c(t["dii_net"])))
    print("\nRs crore, cash market; futures long share of FII index positions. Past flows do not predict prices.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

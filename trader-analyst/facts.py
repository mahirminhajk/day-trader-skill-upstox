#!/usr/bin/env python3
"""Results reader for trader-analyst. Standard library only; data from Upstox.

Quarterly and yearly revenue, operating profit and net profit (Rs crore), the
margins, key ratios against the sector, and the shareholding pattern.

    python3 facts.py INFY
    python3 facts.py INFY TCS --standalone
    python3 facts.py INFY --json
    python3 facts.py INFY TCS --metrics trader/metrics.json

Upstox returns four periods, so quarters are compared with the quarter before
(not the same quarter a year earlier); years are compared year on year.
--offline DIR reads <SYMBOL>.json holding the raw "data" of each endpoint.
Numbers only: this tool never says whether a share is a buy.
"""

import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trader-common"))
import chart as ch
import upstox


class FactsError(Exception):
    pass


def fetch(sym, standalone, offline=None):
    if offline:
        path = os.path.join(offline, "%s.json" % sym)
        if not os.path.exists(path):
            raise FactsError("no offline file %s" % path)
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    known = upstox.instruments(ch.CACHE)
    if sym not in known:
        raise FactsError("%s is not an NSE share symbol" % sym)
    base = "/v2/fundamentals/%s/" % known[sym]["key"].split("|")[1]
    kind = "standalone" if standalone else "consolidated"
    return {
        "quarterly": upstox.get(base + "income-statement", {"type": kind, "time_period": "quarterly"}),
        "yearly": upstox.get(base + "income-statement", {"type": kind, "time_period": "yearly"}),
        "ratios": upstox.get(base + "key-ratios"),
        "holdings": upstox.get(base + "share-holdings"),
    }


def pct(part, whole):
    return round(100.0 * part / whole, 1) if part is not None and whole else None


def growth(new, old):
    return round(100.0 * (new - old) / abs(old), 1) if new is not None and old else None


def periods(statement):
    """Upstox income statement -> [{"period", revenue, operating_profit, net_profit, margins, growth}], newest first."""
    rows = {}
    for group in (statement or {}).get("income_statement") or []:
        for h in group.get("history") or []:
            rows.setdefault(h["period"], {"period": h["period"]})[group["category"]] = h.get("value")
    out = sorted(rows.values(), key=lambda r: datetime.datetime.strptime(r["period"], "%b %Y"), reverse=True)
    for i, r in enumerate(out):
        r["operating_margin"] = pct(r.get("operating_profit"), r.get("revenue"))
        r["net_margin"] = pct(r.get("net_profit"), r.get("revenue"))
        before = out[i + 1] if i + 1 < len(out) else {}
        r["revenue_growth"] = growth(r.get("revenue"), before.get("revenue"))
        r["net_profit_growth"] = growth(r.get("net_profit"), before.get("net_profit"))
    return out


def report(sym, data):
    return {
        "symbol": sym,
        "quarters": periods(data.get("quarterly")),
        "years": periods(data.get("yearly")),
        "ratios": {r["name"]: (r.get("company_value"), r.get("sector_value")) for r in data.get("ratios") or []},
        "holdings": {h["category"]: h.get("history") or [] for h in data.get("holdings") or []},
    }


def _v(x, suffix=""):
    return "-" if x is None else "%s%s" % ("{:,.0f}".format(x) if not suffix else "%+.1f" % x, suffix)


def table(title, rows):
    lines = ["", "%-10s %12s %8s %12s %8s %8s %8s" % (title, "revenue", "growth", "net profit", "growth", "op mgn", "net mgn")]
    for r in rows:
        lines.append("%-10s %12s %8s %12s %8s %7s%% %7s%%" % (
            r["period"], _v(r.get("revenue")), _v(r["revenue_growth"], "%"), _v(r.get("net_profit")),
            _v(r["net_profit_growth"], "%"), r["operating_margin"], r["net_margin"]))
    return lines


def render(rep):
    lines = ["%s (Rs crore)" % rep["symbol"]]
    lines += table("quarter", rep["quarters"]) + table("year", rep["years"])
    if rep["ratios"]:
        lines.append("")
        lines.append("Ratios (company / sector): " + ", ".join(
            "%s %s / %s" % (k, v[0], v[1]) for k, v in rep["ratios"].items()))
    if rep["holdings"]:
        lines.append("")
        for name, hist in rep["holdings"].items():
            lines.append("%-17s %s" % (name, "  ".join("%s %.2f%%" % (h["period"], h["value"]) for h in hist[:4])))
    return "\n".join(lines)


def metrics_row(rep):
    q = rep["quarters"][0] if rep["quarters"] else {}
    y = rep["years"][0] if rep["years"] else {}
    return {"ticker": rep["symbol"], "period_end": q.get("period"), "revenue_year": y.get("revenue"),
            "net_profit_year": y.get("net_profit"), "revenue_growth_yoy": y.get("revenue_growth"),
            "net_profit_growth_yoy": y.get("net_profit_growth"), "operating_margin": y.get("operating_margin"),
            "net_margin": y.get("net_margin"), "pe": rep["ratios"].get("P/E", (None,))[0], "source": "Upstox"}


def write_metrics(path, reps, today):
    doc = {"companies": []}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    rows = {r["ticker"]: r for r in doc.get("companies", [])}
    rows.update({r["symbol"]: metrics_row(r) for r in reps})
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"as_of": today, "companies": [rows[k] for k in sorted(rows)]}, fh, indent=2)


def main(argv=None):
    ap = argparse.ArgumentParser(description="A company's reported numbers (trader-analyst).")
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--standalone", action="store_true", help="standalone instead of consolidated")
    ap.add_argument("--metrics", metavar="FILE", help="merge one row per share into a JSON file")
    ap.add_argument("--offline", metavar="DIR")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    reps, failed = [], 0
    for sym in (s.upper() for s in a.symbols):
        try:
            rep = report(sym, fetch(sym, a.standalone, a.offline))
            if not rep["years"] and not rep["quarters"]:
                raise FactsError("Upstox has no results for %s" % sym)
            reps.append(rep)
        except (FactsError, upstox.UpstoxError, ValueError, KeyError) as e:
            print("facts.py: %s: %s" % (sym, e), file=sys.stderr)
            failed += 1
    if a.metrics and reps:
        write_metrics(a.metrics, reps, datetime.date.today().isoformat())
    if a.json:
        print(json.dumps(reps, indent=2))
    elif reps:
        print("\n\n".join(render(r) for r in reps))
        print("\nNumbers as reported, not advice.")
    return 1 if failed or not reps else 0


if __name__ == "__main__":
    sys.exit(main())

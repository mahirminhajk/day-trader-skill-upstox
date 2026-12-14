#!/usr/bin/env python3
"""Daily journal: record the picks, then measure what happened. Read-only, sends nothing.

    python3 journal.py record              # snapshots whose time has passed (9:45, 10:15, 11:00)
    python3 journal.py review              # after 3:30 PM: outcomes, missed winners, rule comparison
    python3 journal.py week                # the last 7 days together
    (record and review take --date YYYY-MM-DD)

Files go to journal/YYYY-MM-DD/ (picks.json, results.json, report.md) and
journal/week-DATE.md. Outcomes are estimates: the entry is assumed filled at
the snapshot price, exits are read from 5-minute bars, and when one bar touches
both stop and target the stop is counted.
"""

import argparse
import datetime
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trader-common"))
sys.path.insert(0, HERE)
import account
import chart as ch
import charges
import nse
import rank
import scan
import upstox

TIMES = ("09:45", "10:15", "11:00")
MAIN_TIME = "10:15"
FLAT = datetime.time(15, 10)
ROOT = "journal"
BASE = {"max_over": 1.0, "stop": "mid", "target_r": 2.0, "order": "volume"}
VARIANTS = (("as now", {}), ("stretch up to 0.5%", {"max_over": 0.5}), ("stretch up to 2%", {"max_over": 2.0}),
            ("target 1R", {"target_r": 1.0}), ("target 3R", {"target_r": 3.0}),
            ("stop at range low", {"stop": "low"}), ("nearest to range first", {"order": "nearest"}))


def features(hit, s, max_loss, rules=BASE):
    """One breakout measured at its latest closed bar; "fails" lists the rules it misses."""
    last, total = s["c"][-1], sum(s["v"])
    vwap = sum((h + l + c) / 3.0 * v for h, l, c, v in zip(s["h"], s["l"], s["c"], s["v"])) / total if total else None
    stop = hit["or_low"] if rules["stop"] == "low" else (hit["or_high"] + hit["or_low"]) / 2.0
    over = 100.0 * (last / hit["or_high"] - 1)
    stop_pct = 100.0 * (last - stop) / last
    recent = s["v"][-rank.RECENT:]
    top = rank.MAX_STOP_PCT if rules["stop"] == "mid" else 2 * rank.MAX_STOP_PCT
    fails = []
    if over <= 0:
        fails.append("fell back into the range")
    elif over > rules["max_over"]:
        fails.append("too far above the range")
    if not vwap or last <= vwap:
        fails.append("below the day's average price")
    if not rank.MIN_STOP_PCT <= stop_pct <= top:
        fails.append("stop distance out of bounds")
    if max_loss and last - stop > max_loss:
        fails.append("one share risks more than the limit")
    return {"symbol": hit["symbol"], "entry": round(last, 2), "stop": round(stop, 2),
            "target": round(last + rules["target_r"] * (last - stop), 2), "over_pct": round(over, 2),
            "volume_x": round((sum(recent) / len(recent)) / (total / len(s["v"])), 2) if total else 0.0,
            "broke_out_at": hit.get("at"), "fails": fails}


def snapshot(data, day, hhmm, max_loss, rules=BASE):
    """-> (passing rows best first, every breakout) as of hhmm."""
    cutoff = datetime.datetime.combine(day, datetime.datetime.strptime(hhmm, "%H:%M").time())
    hits, _ = scan.scan_orb(data, list(data), day, cutoff, 15)
    rows = [features(h, rank.completed(data[h["symbol"]], cutoff), max_loss, rules) for h in hits]
    good = [r for r in rows if not r["fails"]]
    key = (lambda r: r["over_pct"]) if rules["order"] == "nearest" else (lambda r: -r["volume_x"])
    return sorted(good, key=key), rows


def later(series, day, hhmm):
    """[(high, low, close)] of the bars from hhmm up to the 15:10 flat time."""
    start = datetime.datetime.strptime(hhmm, "%H:%M").time()
    return [(h, l, c) for t, h, l, c in zip(series["t"], series["h"], series["l"], series["c"])
            if t.date() == day and start <= t.time() < FLAT]


def outcome(row, bars):
    """What a bracket entered at row["entry"] would have done."""
    risk = row["entry"] - row["stop"]
    how, price = "15:10 close", bars[-1][2] if bars else row["entry"]
    for h, l, _ in bars:
        if l <= row["stop"]:
            how, price = "stop", row["stop"]
            break
        if h >= row["target"]:
            how, price = "target", row["target"]
            break
    return {"exit": how, "exit_price": round(price, 2), "r": round((price - row["entry"]) / risk, 2),
            "pct": round(100.0 * (price / row["entry"] - 1), 2)}


def quantity(row, cfg):
    """Close to what morning.py would buy: the loss limit, or a third of the cash."""
    budget = float(cfg.get("budget") or 0)
    share = min(float(cfg.get("max_position_pct") or 100), (100.0 - float(cfg.get("cash_buffer_pct", 10) or 0)) / 3)
    lev = float(cfg.get("max_leverage") or 1) if cfg.get("allow_margin") else 1.0
    by_loss = float(cfg.get("max_loss_per_trade_inr") or 0) / (row["entry"] - row["stop"])
    return max(0, int(math.floor(min(by_loss, budget * share / 100.0 * lev / row["entry"]))))


def compare(data, day, hhmm, max_loss):
    """Each rule variant's top 3 and what they would have made, in R."""
    out = []
    for name, change in VARIANTS:
        good, _ = snapshot(data, day, hhmm, max_loss, dict(BASE, **change))
        results = [outcome(r, later(data[r["symbol"]], day, hhmm)) for r in good[:3]]
        out.append({"rules": name, "trades": len(results), "total_r": round(sum(x["r"] for x in results), 2)})
    return out


def missed(data, day, hhmm, good, rows, min_gain=2.0, show=15):
    """Shares that rose after the snapshot and were not in the top 10, and why."""
    top = {r["symbol"] for r in good[:10]}
    by_symbol = {r["symbol"]: r for r in rows}
    cutoff = datetime.datetime.combine(day, datetime.datetime.strptime(hhmm, "%H:%M").time())
    out = []
    for sym, series in data.items():
        if sym in top:
            continue
        before, after = rank.completed(series, cutoff), later(series, day, hhmm)
        if not before or not after:
            continue
        gain = 100.0 * (max(h for h, _, _ in after) / before["c"][-1] - 1)
        if gain < min_gain:
            continue
        r = by_symbol.get(sym)
        why = "no breakout yet at %s" % hhmm if not r else ", ".join(r["fails"]) or "ranked below the top 10"
        out.append({"symbol": sym, "rose_pct": round(gain, 2), "why": why})
    return sorted(out, key=lambda x: -x["rose_pct"])[:show]


def read(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        if isinstance(doc, str):
            fh.write(doc)
        else:
            json.dump(doc, fh, indent=2)
            fh.write("\n")


def market_data(day):
    """5-minute candles of the 200 most traded shares for `day`."""
    path = scan.DEFAULT_UNIVERSE
    if not os.path.exists(path) or datetime.date.fromtimestamp(os.path.getmtime(path)) < day - datetime.timedelta(7):
        if scan.main(["universe"]):
            raise ValueError("could not build the share list")
    symbols = scan.symbols_from_file(path)[:200]
    if day == nse.now().date():
        fetch = lambda key: upstox.intraday(key, scan.BAR_MIN)
    else:
        fetch = lambda key: upstox.history(key, "minutes", scan.BAR_MIN, day, day)
    data = scan.fetch_all(symbols, fetch)[0]
    data = {k: v for k, v in data.items() if v.get("t")}
    if not data:
        raise ValueError("no candles for %s: was the market open?" % day)
    return data


def config():
    return account.resolve(read("trader/config.json", {}))[0]


def record(data, day, now, cfg):
    path = os.path.join(ROOT, day.isoformat(), "picks.json")
    doc = read(path) or {"date": day.isoformat(), "snapshots": {}}
    max_loss = cfg.get("max_loss_per_trade_inr")
    for hhmm in TIMES:
        due = datetime.datetime.combine(day, datetime.datetime.strptime(hhmm, "%H:%M").time())
        if now < due or hhmm in doc["snapshots"]:
            continue
        good, rows = snapshot(data, day, hhmm, max_loss)
        doc["snapshots"][hhmm] = {"recorded_at": now.strftime("%H:%M"), "breakouts": len(rows),
                                  "passed": len(good), "top10": good[:10],
                                  "top3": [r["symbol"] for r in good[:3]]}
    write(path, doc)
    return doc


def report(doc, res):
    lines = ["# %s" % doc["date"], ""]
    for hhmm, snap in sorted(res["snapshots"].items()):
        lines += ["## Picks at %s (%d breakouts, %d passed)" % (hhmm, snap["breakouts"], snap["passed"]), "",
                  "| # | share | entry | stop | target | exit | R | net Rs |", "| - | - | - | - | - | - | - | - |"]
        lines += ["| %d%s | %s | %.2f | %.2f | %.2f | %s | %+.2f | %s |" % (
            n, " *" if n <= 3 else "", r["symbol"], r["entry"], r["stop"], r["target"], r["exit"], r["r"],
            "%.2f" % r["net"] if r.get("net") is not None else "-") for n, r in enumerate(snap["picks"], 1)]
        lines += ["", "Top 3 total: %+.2f R, Rs %.2f after charges." % (snap["top3_r"], snap["top3_net"]), "",
                  "| rules (top 3) | trades | total R |", "| - | - | - |"]
        lines += ["| %s | %d | %+.2f |" % (c["rules"], c["trades"], c["total_r"]) for c in snap["compare"]]
        lines.append("")
    lines += ["## Missed winners (after %s)" % res["missed_from"], ""]
    lines += ["- %s rose %.2f%%: %s" % (m["symbol"], m["rose_pct"], m["why"]) for m in res["missed"]] or ["- none"]
    lines += ["", "* = top 3. Estimates from 5-minute bars, not real fills.", "", "## News and market mood", "",
              "## Orders actually placed", "", "## What to try next", ""]
    return "\n".join(lines)


def review(data, day, now, cfg):
    if day == now.date() and now.time() < nse.CLOSE:
        raise ValueError("the session is still open: review after 3:30 PM IST")
    doc = record(data, day, datetime.datetime.combine(day, nse.CLOSE), cfg)
    max_loss = cfg.get("max_loss_per_trade_inr")
    res = {"date": doc["date"], "snapshots": {}}
    for hhmm, snap in doc["snapshots"].items():
        picks = []
        for row in snap["top10"]:
            r = dict(row, **outcome(row, later(data[row["symbol"]], day, hhmm)))
            r["qty"] = quantity(row, cfg)
            r["net"] = None
            if r["qty"]:
                try:
                    cost = charges.round_trip(r["symbol"], r["qty"], r["entry"], r["exit_price"])
                    r["net"] = round(r["qty"] * (r["exit_price"] - r["entry"]) - cost, 2)
                except upstox.UpstoxError:
                    pass
            picks.append(r)
        res["snapshots"][hhmm] = {"breakouts": snap["breakouts"], "passed": snap["passed"], "picks": picks,
                                  "top3_r": round(sum(r["r"] for r in picks[:3]), 2),
                                  "top3_net": round(sum(r["net"] or 0 for r in picks[:3]), 2),
                                  "compare": compare(data, day, hhmm, max_loss)}
    main_time = MAIN_TIME if MAIN_TIME in doc["snapshots"] else sorted(doc["snapshots"])[0]
    good, rows = snapshot(data, day, main_time, max_loss)
    res["missed_from"], res["missed"] = main_time, missed(data, day, main_time, good, rows)
    folder = os.path.join(ROOT, doc["date"])
    write(os.path.join(folder, "results.json"), res)
    md = os.path.join(folder, "report.md")
    if os.path.exists(md):  # keep the notes already written there
        md = os.path.join(folder, "report-new.md")
    write(md, report(doc, res))
    return md


def week(results):
    """Totals over several results.json documents."""
    times, rules, why = {}, {}, {}
    for res in results:
        for hhmm, s in res["snapshots"].items():
            t = times.setdefault(hhmm, {"days": 0, "r": 0.0, "net": 0.0, "wins": 0, "trades": 0})
            t["days"] += 1
            t["r"] += s["top3_r"]
            t["net"] += s["top3_net"]
            t["trades"] += len(s["picks"][:3])
            t["wins"] += sum(1 for p in s["picks"][:3] if p["r"] > 0)
            for c in s["compare"]:
                rules[c["rules"]] = rules.get(c["rules"], 0.0) + c["total_r"]
        for m in res["missed"]:
            for reason in m["why"].split(", "):
                why[reason] = why.get(reason, 0) + 1
    lines = ["# Week: %d day(s)" % len(results), "", "| time | days | top 3 trades | winners | total R | net Rs |",
             "| - | - | - | - | - | - |"]
    lines += ["| %s | %d | %d | %d | %+.2f | %.2f |" % (k, t["days"], t["trades"], t["wins"], t["r"], t["net"])
              for k, t in sorted(times.items())]
    lines += ["", "| rules | total R (all times) |", "| - | - |"]
    lines += ["| %s | %+.2f |" % kv for kv in sorted(rules.items(), key=lambda kv: -kv[1])]
    lines += ["", "Why winners were missed:", ""]
    lines += ["- %s: %d" % kv for kv in sorted(why.items(), key=lambda kv: -kv[1])]
    lines += ["", "A few days are too few to change a rule on: collect at least 20 trading days.", ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record the daily picks and review them (trader-scanner).")
    ap.add_argument("cmd", choices=["record", "review", "week"])
    ap.add_argument("--date", help="YYYY-MM-DD (default today)")
    a = ap.parse_args(argv)
    try:
        now = nse.now()
        day = datetime.datetime.strptime(a.date, "%Y-%m-%d").date() if a.date else now.date()
        if a.cmd == "week":
            paths = sorted(glob.glob(os.path.join(ROOT, "*", "results.json")))
            docs = [read(p) for p in paths]
            docs = [d for d in docs if 0 <= (day - datetime.date.fromisoformat(d["date"])).days < 7]
            if not docs:
                raise ValueError("no reviewed days in the last 7: run review first")
            out = os.path.join(ROOT, "week-%s.md" % day.isoformat())
            text = week(docs)
            write(out, text)
            print(text)
        else:
            cfg = config()
            data = market_data(day)
            if a.cmd == "record":
                clock = now if day == now.date() else datetime.datetime.combine(day, nse.CLOSE)
                doc = record(data, day, clock, cfg)
                if not doc["snapshots"]:
                    print("Nothing due yet: the first snapshot is %s IST." % TIMES[0])
                for hhmm, s in sorted(doc["snapshots"].items()):
                    print("%s: %d passed; top 3: %s; top 10: %s" % (
                        hhmm, s["passed"], ", ".join(s["top3"]) or "none",
                        ", ".join(r["symbol"] for r in s["top10"]) or "none"))
                print("Saved %s" % os.path.join(ROOT, day.isoformat(), "picks.json"))
            else:
                path = review(data, day, now, cfg)
                with open(path, encoding="utf-8") as fh:
                    print(fh.read())
                print("Saved %s" % path)
    except (OSError, ValueError, KeyError, upstox.UpstoxError) as e:
        print("journal.py: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

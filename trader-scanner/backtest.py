#!/usr/bin/env python3
"""What the morning routine would have done over past sessions. Read-only.

    python3 backtest.py                    # last 30 sessions, top 3 at each time
    python3 backtest.py --days 10 --budget 20000

Each day scans the 200 shares with the highest turnover over the 20 sessions
BEFORE that day, takes the top 3 by the current rules at 9:45, 10:15 and 11:00,
and reads the exits from 5-minute bars. Same assumptions as journal.py: filled
at the snapshot price, stop counted first when one bar touches both.
Every version in versions.py runs on the same candles. Writes
journal/backtest-DATE-Nd/ (report.md, backtest.json). Candles are cached.
"""

import argparse
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trader-common"))
sys.path.insert(0, HERE)
import journal
import nse
import scan
import upstox
from versions import VERSIONS

CACHE = "trader/cache/backtest"
FIELDS = ("o", "h", "l", "c", "v")
CHUNK = 28  # days of 5-minute candles Upstox gives in one call
NIFTY = "NSE_INDEX|Nifty 50"
SLIP = 0.05  # % worse than the chart price on a market fill


def fetch(sym, key, unit, interval, start, end):
    """Candles from start to end, saved so a second run does not ask again."""
    path = os.path.join(CACHE, "%s-%s%d-%s-%s.json" % (sym, unit, interval, start, end))
    saved = journal.read(path)
    if saved is None:
        saved = {k: [] for k in ("t",) + FIELDS}
        left = start
        while left <= end:
            right = min(end, left + datetime.timedelta(CHUNK - 1)) if unit == "minutes" else end
            s = upstox.history(key, unit, interval, left, right)
            saved["t"] += [t.isoformat() for t in s.get("t", [])]
            for k in FIELDS:
                saved[k] += s.get(k, [])
            left = right + datetime.timedelta(1)
        journal.write(path, saved)
    order = sorted(range(len(saved["t"])), key=lambda i: saved["t"][i])
    out = {k: [saved[k][i] for i in order] for k in FIELDS}
    out["t"] = [datetime.datetime.fromisoformat(saved["t"][i][:19]) for i in order]
    return out


def by_day(series):
    """{date: series holding only that day}"""
    out = {}
    for i, t in enumerate(series["t"]):
        day = out.setdefault(t.date(), {k: [] for k in ("t",) + FIELDS})
        for k in day:
            day[k].append(series[k][i])
    return out


def check_complete(failed, total):
    """A test with many shares missing gives a wrong answer, so stop instead."""
    if failed > total * 0.02:
        raise ValueError("%d of %d downloads failed (network or request limit): run it again, "
                         "saved candles are not fetched twice" % (failed, total))


def most_traded(daily, day, top=200, window=20, min_price=20.0):
    """The shares with the highest turnover over the sessions before `day`."""
    scores = []
    for sym, days in daily.items():
        past = [days[d] for d in sorted(days) if d < day][-window:]
        if past and past[-1]["c"][-1] >= min_price:
            scores.append((-sum(s["c"][-1] * s["v"][-1] for s in past) / len(past), sym))
    return [sym for _, sym in sorted(scores)[:top]]


def estimate_charges(sym, qty, entry, exit_price):
    """Intraday buy and sell charges by formula, so a long test needs no request per trade.
    Within Rs 0.30 of Upstox on trades of about Rs 11,000; not checked on much bigger ones."""
    buy, sell = qty * entry, qty * exit_price
    brokerage = min(20.0, 0.0005 * buy) + min(20.0, 0.0005 * sell)
    fees = 0.0000307 * (buy + sell)  # exchange and SEBI
    return round(brokerage + fees + 0.18 * (brokerage + fees) + 0.00025 * sell + 0.00003 * buy + 2.6, 2)


def change(series, hhmm):
    """% move from the day's open to the last bar closed by hhmm, or None."""
    cut = datetime.datetime.strptime(hhmm, "%H:%M")
    last = (cut - datetime.timedelta(minutes=scan.BAR_MIN)).time()  # the latest bar start that has closed
    closes = [c for t, c in zip(series["t"], series["c"]) if t.time() <= last]
    return 100.0 * (closes[-1] / series["o"][0] - 1) if closes else None


def allowed(good, data, nifty, hhmm, version):
    """The passing shares this version's filters keep."""
    if not (version["market"] or version["strength"]):
        return good
    index = change(nifty, hhmm) if nifty else None
    if index is None or (version["market"] and index <= 0):
        return []
    if version["strength"]:
        return [r for r in good if (change(data[r["symbol"]], hhmm) or 0) > index]
    return good


def slipped(r, qty):
    """Rupees lost to slippage: the entry, and any exit that is not the target's limit order."""
    exit_side = 0 if r["exit"] == "target" else r["exit_price"]
    return qty * (r["entry"] + exit_side) * SLIP / 100.0


def retests(data, day, max_loss, version):
    """Rows for breakouts that came back to the range high and closed above it again, earliest first.

    Each uses only bars closed by its own entry time. A close under the stop cancels the share;
    so does failing v1's rules (day's average price, stop distance, risk) on the retest bar."""
    cfg = version["retest"]
    until = datetime.datetime.combine(day, datetime.datetime.strptime(cfg["until"], "%H:%M").time())
    step = datetime.timedelta(minutes=scan.BAR_MIN)
    found = []
    for sym, series in data.items():
        bars = scan.session_bars(series, day, until)
        if len(bars) < 4 or [b["start"] for b in bars[:3]] != [scan.slot(day, k) for k in range(3)]:
            continue  # no full opening range
        hit = scan.orb_hit(bars, 3)
        if not hit:
            continue
        hit["symbol"] = sym
        level, stop = hit["or_high"], (hit["or_high"] + hit["or_low"]) / 2.0
        broke = False
        for t, low, close in zip(series["t"], series["l"], series["c"]):
            if t + step > until:
                break
            if not broke:
                broke = t.strftime("%H:%M") == hit["bar_start"]
                continue
            if close < stop:
                break
            if low <= level * (1 + cfg["touch_pct"] / 100.0) and close > level:
                at = t + step
                row = journal.features(hit, journal.rank.completed(series, at), max_loss, version["rules"])
                if not row["fails"]:
                    found.append(dict(row, at=at.strftime("%H:%M")))
                    break
    return sorted(found, key=lambda r: (r["at"], -r["volume_x"]))


def trade_day(data, day, cfg, hhmm, cost=estimate_charges, version=VERSIONS[0], nifty=None):
    max_loss = cfg.get("max_loss_per_trade_inr")
    if "retest" in version:
        good = rows = retests(data, day, max_loss, version)
        # the market filter is judged at each share's own entry time
        keep = [r for r in good if allowed([r], data, nifty, r["at"], version)]
    else:
        good, rows = journal.snapshot(data, day, hhmm, max_loss, version["rules"])
        keep = [dict(r, at=hhmm) for r in allowed(good, data, nifty, hhmm, version)]
    picks = []
    for row in keep[:3]:
        r = dict(row, **journal.outcome(row, journal.later(data[row["symbol"]], day, row["at"])))
        r["qty"] = journal.quantity(row, cfg)
        r["net"] = r["net_slip"] = 0.0
        if r["qty"]:
            r["net"] = round(r["qty"] * (r["exit_price"] - r["entry"])
                             - cost(r["symbol"], r["qty"], r["entry"], r["exit_price"]), 2)
            r["net_slip"] = round(r["net"] - slipped(r, r["qty"]), 2)
        picks.append(r)
    return picks, good, rows


def stats(days):
    """days = [(date, picks)] -> totals."""
    picks = [p for _, ps in days for p in ps]
    total, peak, drop = 0.0, 0.0, 0.0
    daily = [sum(p["net"] for p in ps) for _, ps in days]
    for d in daily:
        total += d
        peak = max(peak, total)
        drop = max(drop, peak - total)
    half = len(days) // 2
    return {"slip_net": round(sum(p.get("net_slip", p["net"]) for p in picks), 2),
            "older": round(sum(daily[:half]), 2), "newer": round(sum(daily[half:]), 2),
            "trades": len(picks), "wins": sum(1 for p in picks if p["net"] > 0),
            "targets": sum(1 for p in picks if p["exit"] == "target"),
            "stops": sum(1 for p in picks if p["exit"] == "stop"),
            "gross_r": round(sum(p["r"] for p in picks), 2), "net": round(total, 2),
            "good_days": sum(1 for d in daily if d > 0), "bad_days": sum(1 for d in daily if d < 0),
            "worst_day": round(min(daily or [0]), 2), "drawdown": round(drop, 2)}


def report(res):
    lines = ["# Backtest: %d sessions, %s to %s" % (res["sessions"], res["from"], res["to"]), "",
             "Budget Rs %.0f, up to 3 shares a day. Net is after charges; the last column also takes %.2f%% "
             "slippage on market fills. Charges are estimated by formula." % (res["budget"], SLIP), "",
             "| version and time | trades | winners | up days | down days | older half | newer half | net Rs | "
             "biggest fall | net with slippage |", "|" + " - |" * 10]
    for name, s in res["times"].items():
        lines.append("| %s | %d | %d | %d | %d | %.0f | %.0f | %.0f | %.0f | %.0f |" % (
            name, s["trades"], s["wins"], s["good_days"], s["bad_days"], s["older"], s["newer"], s["net"],
            s["drawdown"], s["slip_net"]))
    lines += ["", "v1 is the current routine. v1+market trades only when the Nifty is above its open; v1+strength "
              "only shares up more than the Nifty since the open; v2 does both.",
              "v3 waits, until 13:00, for a breakout to come back to the range high and close above it; it takes "
              "the first 3 of the day.", "",
              "v1 rule comparison: total R over its three times, BEFORE charges.", "",
              "| rules | total R |", "| - | - |"]
    lines += ["| %s | %+.2f |" % kv for kv in sorted(res["rules"].items(), key=lambda kv: -kv[1])]
    lines += ["", "Why shares that rose 2%+ after 10:15 were not picked by v1:", ""]
    lines += ["- %s: %d" % kv for kv in sorted(res["missed_why"].items(), key=lambda kv: -kv[1])]
    lines += ["", "## Day by day (net Rs)", "", "| date | v1 10:15 | v3 | v3 picks |", "| - | - | - | - |"]
    for d in res["days"]:
        v1, v3 = d["picks"]["v1 10:15"], d["picks"]["v3 retest"]
        lines.append("| %s | %.2f | %.2f | %s |" % (d["date"], sum(p["net"] for p in v1),
                                                    sum(p["net"] for p in v3),
                                                    ", ".join(p["symbol"] for p in v3) or "no trade"))
    lines += ["", "Estimates, not real fills. The pool of 500 shares is taken from today's list. A version that "
              "wins here still has to win on sessions it was not designed on.", ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backtest the top 3 over past sessions (trader-scanner).")
    ap.add_argument("--days", type=int, default=30, help="sessions to test")
    ap.add_argument("--budget", type=float, help="instead of the budget in trader/config.json")
    a = ap.parse_args(argv)
    try:
        if not 1 <= a.days <= 120:
            raise ValueError("--days wants 1 to 120")
        cfg = journal.account.resolve(journal.read("trader/config.json", {}), a.budget)[0]
        if not os.path.exists(scan.DEFAULT_UNIVERSE) and scan.main(["universe"]):
            raise ValueError("could not build the share list")
        symbols = scan.symbols_from_file(scan.DEFAULT_UNIVERSE)
        known = upstox.instruments(scan.CACHE)
        end = nse.now().date() - datetime.timedelta(1)
        first = end - datetime.timedelta(int(a.days * 1.6) + 45)
        daily, failed = {}, 0
        print("Daily candles for %d shares..." % len(symbols), flush=True)
        for sym in symbols:
            try:
                daily[sym] = by_day(fetch(sym, known[sym]["key"], "days", 1, first, end))
            except KeyError:
                failed += 1
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed += 1
        check_complete(failed, len(symbols))
        calendar = sorted({d for days in daily.values() for d in days})[-a.days:]
        pools = {d: most_traded(daily, d) for d in calendar}
        wanted = sorted({s for pool in pools.values() for s in pool})
        print("5-minute candles for %d shares..." % len(wanted), flush=True)
        minute = {}
        for n, sym in enumerate(wanted, 1):
            try:
                minute[sym] = by_day(fetch(sym, known[sym]["key"], "minutes", scan.BAR_MIN, calendar[0], calendar[-1]))
            except upstox.UpstoxError as e:
                if "token" in str(e):
                    raise
                failed += 1
            if n % 50 == 0:
                print("  %d of %d" % (n, len(wanted)), flush=True)
        check_complete(failed, len(symbols))
        nifty = by_day(fetch("NIFTY", NIFTY, "minutes", scan.BAR_MIN, calendar[0], calendar[-1]))
        res = {"from": calendar[0].isoformat(), "to": calendar[-1].isoformat(), "sessions": len(calendar),
               "budget": float(cfg.get("budget") or 0), "rules": {}, "missed_why": {}, "days": [], "failed": failed}
        for day in calendar:
            data = {s: minute[s][day] for s in pools[day] if day in minute.get(s, {})}
            entry = {"date": day.isoformat(), "picks": {}}
            for version in VERSIONS:
                for hhmm in version["times"]:
                    picks, good, rows = trade_day(data, day, cfg, hhmm, version=version, nifty=nifty.get(day))
                    entry["picks"]["%s %s" % (version["name"], hhmm)] = picks
                    if version["name"] != "v1":
                        continue
                    for c in journal.compare(data, day, hhmm, cfg.get("max_loss_per_trade_inr")):
                        res["rules"][c["rules"]] = round(res["rules"].get(c["rules"], 0.0) + c["total_r"], 2)
                    if hhmm == journal.MAIN_TIME:
                        for m in journal.missed(data, day, hhmm, good, rows, show=1000):
                            for why in m["why"].split(", "):
                                res["missed_why"][why] = res["missed_why"].get(why, 0) + 1
            res["days"].append(entry)
        res["times"] = {t: stats([(d["date"], d["picks"][t]) for d in res["days"]]) for t in res["days"][0]["picks"]}
        folder = os.path.join(journal.ROOT, "backtest-%s-%dd" % (nse.now().date().isoformat(), a.days))
        journal.write(os.path.join(folder, "backtest.json"), res)
        text = report(res)
        journal.write(os.path.join(folder, "report.md"), text)
        print(text)
        if failed:
            print("%d download(s) failed: those shares are missing from the test." % failed)
        print("Saved %s" % os.path.join(folder, "report.md"))
    except (OSError, ValueError, KeyError, upstox.UpstoxError) as e:
        print("backtest.py: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

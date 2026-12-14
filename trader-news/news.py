#!/usr/bin/env python3
"""News monitor for trader-news. Standard library only; data from Upstox.

Prints only what is new since the last check for the shares you watch or hold,
newest first, with today's move and any dividend, bonus, split or rights issue
close by.

    python3 news.py                                  # watchlist + plan + portfolio
    python3 news.py --tickers INFY TCS
    python3 news.py --tickers INFY --all --hours 72  # seen or not
    python3 news.py --no-actions --no-moves          # headlines only

Sources: /v2/news, /v2/fundamentals/<ISIN>/corporate-actions and the full
quote. State: trader/state/news.json (30 days). --offline DIR reads news.json
({SYMBOL: [items]}), actions-<SYMBOL>.json and quote-<SYMBOL>.json.
Headlines are leads, not facts.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trader-common"))
import chart as ch
import nse
import upstox

KEEP_DAYS = 30
MOVE_PCT = 3.0
ACTION_DAYS = 7
TAGS = {
    "results": r"result|earnings|profit|revenue|q[1-4]\b|guidance",
    "analyst": r"upgrade|downgrade|target price|brokerage|rating",
    "regulatory": r"sebi|rbi|penalty|probe|raid|ban\b|court|tax notice",
    "deal": r"acqui|merger|stake|order win|contract|deal\b",
    "capital": r"dividend|bonus|split|buyback|rights issue|qip|block deal|bulk deal",
    "people": r"ceo|cfo|resign|appoint",
    "risk": r"fraud|default|pledge|halt|fire\b|recall",
}


class NewsError(Exception):
    pass


def read_json(path, default=None):
    if not path or not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except ValueError as e:
        raise NewsError("%s is not valid JSON: %s" % (path, e))


def my_symbols(folder="trader"):
    out = []
    for h in (read_json(os.path.join(folder, "watchlist.json"), {}) or {}).get("hits", []):
        out.append(h.get("symbol"))
    out.append((read_json(os.path.join(folder, "plan.json"), {}) or {}).get("symbol"))
    for p in (read_json(os.path.join(folder, "portfolio.json"), {}) or {}).get("positions", []):
        out.append(p.get("ticker") or p.get("symbol"))
    return list(dict.fromkeys(str(s).upper() for s in out if s))


def tags(item):
    text = ("%s %s" % (item.get("heading", ""), item.get("summary", ""))).lower()
    return [name for name, pattern in TAGS.items() if re.search(pattern, text)]


def merge(by_symbol, seen, now_ms, hours=None, show_all=False):
    """{SYM: [news]} -> items newest first, one per link, with the symbols each touches."""
    items = {}
    for sym, rows in by_symbol.items():
        for r in rows:
            key = hashlib.sha1((r.get("article_link") or r.get("heading", "")).encode("utf-8")).hexdigest()[:16]
            item = items.setdefault(key, {"id": key, "symbols": [], "heading": r.get("heading", ""),
                                          "summary": r.get("summary", ""), "link": r.get("article_link", ""),
                                          "time": r.get("published_time") or 0, "tags": tags(r)})
            item["symbols"].append(sym)
    out = sorted(items.values(), key=lambda i: -i["time"])
    if hours:
        out = [i for i in out if now_ms - i["time"] <= hours * 3600000]
    return out if show_all else [i for i in out if i["id"] not in seen]


def near_actions(rows, today, days=ACTION_DAYS):
    """Corporate actions with an ex date from today to `days` ahead."""
    out = []
    for r in rows or []:
        try:
            d = datetime.datetime.strptime(r.get("expiry_date") or "", "%d %b %Y").date()
        except ValueError:
            continue
        if 0 <= (d - today).days <= days:
            out.append({"name": r.get("name"), "date": d.isoformat(), "amount": r.get("amount"), "ratio": r.get("ratio")})
    return out


def move(quote):
    price, change = (quote or {}).get("last_price"), (quote or {}).get("net_change")
    if price is None or change is None or price == change:
        return None
    return {"price": price, "pct": round(100.0 * change / (price - change), 2)}


def fetch(symbols, offline, want_actions, want_moves):
    """(news, actions, quotes, errors), each keyed by symbol."""
    news, actions, quotes, errors = {}, {}, {}, []
    if offline:
        data = read_json(os.path.join(offline, "news.json"), {})
        for s in symbols:
            news[s] = data.get(s, [])
            actions[s] = read_json(os.path.join(offline, "actions-%s.json" % s), [])
            quotes[s] = read_json(os.path.join(offline, "quote-%s.json" % s))
        return news, actions, quotes, errors
    known = upstox.instruments(ch.CACHE)
    keys = {}
    for s in symbols:
        if s in known:
            keys[s] = known[s]["key"]
        else:
            errors.append("%s is not an NSE share symbol" % s)
    syms = list(keys)
    for i in range(0, len(syms), 30):  # Upstox takes 30 keys a request
        batch = syms[i:i + 30]
        data = upstox.get("/v2/news", {"category": "instrument_keys",
                                       "instrument_keys": ",".join(keys[s] for s in batch)}) or {}
        for s in batch:
            news[s] = data.get(keys[s], [])
    if want_moves and keys:
        got = upstox.quotes(list(keys.values()))
        quotes = {s: got.get(k) for s, k in keys.items()}
    for s, key in keys.items():
        if want_actions:
            try:
                actions[s] = upstox.get("/v2/fundamentals/%s/corporate-actions" % key.split("|")[1]) or []
            except upstox.UpstoxError as e:
                errors.append("%s corporate actions: %s" % (s, e))
    return news, actions, quotes, errors


def main(argv=None):
    ap = argparse.ArgumentParser(description="New headlines for your shares (trader-news).")
    ap.add_argument("--tickers", nargs="+")
    ap.add_argument("--hours", type=float)
    ap.add_argument("--all", action="store_true", help="include items already shown")
    ap.add_argument("--no-actions", action="store_true")
    ap.add_argument("--no-moves", action="store_true")
    ap.add_argument("--move-pct", type=float, default=MOVE_PCT)
    ap.add_argument("--state", default="trader/state/news.json")
    ap.add_argument("--dry-run", action="store_true", help="do not remember what was shown")
    ap.add_argument("--offline", metavar="DIR")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        symbols = [s.upper() for s in a.tickers] if a.tickers else my_symbols()
        if not symbols:
            raise NewsError("no symbols: pass --tickers INFY, or run trader-scanner first")
        state = read_json(a.state, {}) or {}
        now = nse.now()
        now_ms = int(now.replace(tzinfo=nse.IST).timestamp() * 1000)
        seen = {k: v for k, v in state.get("seen", {}).items() if now_ms - v < KEEP_DAYS * 86400000}
        news, actions, quotes, errors = fetch(symbols, a.offline, not a.no_actions, not a.no_moves)
        items = merge(news, seen, now_ms, a.hours, a.all)
        upcoming = {s: near_actions(rows, now.date()) for s, rows in actions.items()}
        upcoming = {s: r for s, r in upcoming.items() if r}
        moves = {s: m for s, m in ((s, move(q)) for s, q in quotes.items()) if m}
        if not a.dry_run:
            seen.update({i["id"]: now_ms for i in items})
            os.makedirs(os.path.dirname(a.state) or ".", exist_ok=True)
            with open(a.state, "w", encoding="utf-8") as fh:
                json.dump({"seen": seen}, fh)
        if a.json:
            print(json.dumps({"items": items, "actions": upcoming, "moves": moves, "errors": errors}, indent=2))
        else:
            for s, m in moves.items():
                print("%s Rs %.2f %+.2f%% today%s" % (s, m["price"], m["pct"],
                                                     "  MOVING" if abs(m["pct"]) >= a.move_pct else ""))
            for s, rows in upcoming.items():
                for r in rows:
                    print("! %s %s ex date %s%s" % (s, r["name"], r["date"],
                                                    " (Rs %s)" % r["amount"] if r["amount"] else
                                                    " (%s)" % r["ratio"] if r["ratio"] else ""))
            for i in items:
                when = datetime.datetime.fromtimestamp(i["time"] / 1000, nse.IST).strftime("%d %b %H:%M")
                print("\n%s  %s  [%s]\n  %s\n  %s" % (when, ", ".join(i["symbols"]), ", ".join(i["tags"]) or "other",
                                                     i["heading"], i["link"]))
            if not items:
                print("Nothing new.")
            for e in errors:
                print("error: " + e)
            print("\nHeadlines are leads, not facts. Not financial advice.")
        return 0 if items else 1
    except (NewsError, upstox.UpstoxError) as e:
        print("news.py: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

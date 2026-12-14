#!/usr/bin/env python3
"""One command: scan, rank, plan, size, risk-check and send several GTT orders.

Real money. You run it in your own terminal and confirm once.

    python3 morning.py --dry-run        # everything except sending
    python3 morning.py                  # shows the orders, you type the word, it sends
    python3 morning.py --count 2
    python3 morning.py --saved          # send the orders the last dry run listed, no new scan

The number of orders is capped by --count and max_trades_per_day; trader-risk
also applies the daily loss limit and your cash across all of them together.
"""

import argparse
import contextlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for folder in ("trader-common", "trader-scanner", "trader-exit", "trader-budget", "trader-risk"):
    sys.path.insert(0, os.path.join(HERE, "..", folder))
sys.path.insert(0, HERE)
import check
import exit as exit_plan
import gtt
import nse
import rank
import scan
import size
import ticket
import upstox

WORK = "trader/state/morning"


class MorningError(Exception):
    pass


def quiet(fn, argv):
    """Run another skill's main; -> (exit code, its output)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = fn(argv)
    return code, out.getvalue().strip()


def candidates(a, when):
    """Ranked rows, each with its opening range."""
    watch = os.path.join(WORK, "watchlist.json")
    code, text = quiet(scan.main, ["orb", "--out", watch, "--show", "0"] + when)
    if not os.path.exists(watch) or (code and "hits" not in text):
        raise MorningError(text.splitlines()[-1] if text else "the scan failed")
    code, text = quiet(rank.main, ["--watchlist", watch, "--config", a.config, "--json", "--top", "20"] + when)
    try:
        rows = json.loads(text)["rows"]
    except (ValueError, KeyError):
        raise MorningError(text or "the ranking failed")
    with open(watch, encoding="utf-8") as fh:
        hits = {h["symbol"]: h for h in json.load(fh)["hits"]}
    return [dict(hits[r["symbol"]], **r) for r in rows]


def sizing_config(cfg, count):
    """Share the cash between the orders, so the later ones are not starved."""
    out = dict(cfg)
    spare = 100.0 - float(cfg.get("cash_buffer_pct", 10) or 0)
    out["max_position_pct"] = min(float(cfg.get("max_position_pct") or 100), round(spare / count, 2))
    return out


def build_orders(a, rows, cfg, count, when):
    """Up to `count` sized orders, best ranked first."""
    conf = os.path.join(WORK, "config.json")
    ticket.write_json(conf, sizing_config(cfg, count))
    orders, skipped = [], []
    for r in rows:
        if len(orders) == count:
            break
        sym = r["symbol"]
        plan, one = os.path.join(WORK, sym + ".plan.json"), os.path.join(WORK, sym + ".order.json")
        for path in (plan, one):
            if os.path.exists(path):
                os.remove(path)
        code, text = quiet(exit_plan.main, ["plan", "--symbol", sym, "--entry", str(r["last"]), "--setup", "orb",
                                            "--or-high", str(r["or_high"]), "--or-low", str(r["or_low"]),
                                            "--config", conf, "--write", plan] + when)
        if code == 0:
            code, text = quiet(size.main, ["--plan", plan, "--config", conf, "--limit", "--write", one] + when)
        if code or not os.path.exists(one):
            skipped.append("%s: %s" % (sym, (text.splitlines() or ["no order"])[-1]))
            continue
        with open(one, encoding="utf-8") as fh:
            orders += json.load(fh)["orders"][:1]
    return orders, skipped


def passed(a, orders, state, today, when):
    """-> [(order, risk result, GTT body)] for the orders that pass together."""
    path, risk_path = os.path.join(WORK, "orders.json"), os.path.join(WORK, "risk.json")
    ticket.write_json(path, {"orders": orders})
    if os.path.exists(risk_path):
        os.remove(risk_path)
    _, text = quiet(check.main, ["--orders", path, "--config", a.config, "--state", a.state, "--out", risk_path,
                                 "--prices", os.path.join(WORK, "no-prices.json")] + when)
    risk = ticket.read_json(risk_path, "risk check", required=False)
    if not risk:
        raise MorningError(text or "the risk check failed")
    good, bad = [], []
    for order in orders:
        ready, label, rv = ticket.status_of(dict(order, _paper=False), risk, state, today)
        if ready and str(order.get("side")) == "buy" and ticket.is_bracket(order):
            good.append((order, rv, ticket.calls(order, False)[0]["input"]))
        else:
            bad.append("%s: %s" % (order.get("symbol"), label))
    return good, bad


def saved_orders(today):
    """The orders the last run listed today, never a replay."""
    doc = ticket.read_json(os.path.join(WORK, "saved.json"), "saved orders", required=False)
    if not doc:
        raise MorningError("nothing is saved: run with --dry-run first")
    if doc.get("date") != today or doc.get("replay"):
        raise MorningError("the saved orders are %s: run --dry-run again"
                           % ("from a replay" if doc.get("replay") else "from %s" % doc.get("date")))
    return doc["orders"]


def in_range(order, body):
    """False, with the reason printed, when the live price has left the stop-to-target range."""
    r, price = legs(body), gtt.live_price(str(order["symbol"]).upper())
    if r["STOPLOSS"] < price < r["TARGET"]:
        return True
    print("Skipped %s: Rs %.2f is outside its stop and target now." % (order["symbol"], price))
    return False


def legs(body):
    return {r["strategy"]: r["trigger_price"] for r in body["rules"]}


def send_all(a, ready):
    now, today = ticket._clock(a)
    for order, rv, body in ready:
        symbol, rules = str(order["symbol"]).upper(), legs(body)
        price = gtt.live_price(symbol)
        if not rules["STOPLOSS"] < price < rules["TARGET"]:
            print("%s skipped: Rs %.2f is outside its stop and target now." % (symbol, price))
            continue
        data = gtt.send(body)  # an unclear answer raises: stop, send nothing more
        state = ticket.load_state(a.state)
        state.setdefault("orders", []).append({
            "at": ticket.ist_iso(now), "date": today, "status": "placed", "symbol": symbol, "side": "buy",
            "qty": str(body["quantity"]), "kind": "entry", "max_loss": rv.get("max_loss"),
            "fingerprint": ticket.fingerprint(order), "plain": ticket.plain(order),
            "broker_order_id": ",".join(data.get("gtt_order_ids", [])), "paper": False})
        ticket.write_json(a.state, state)
        print("%s sent: %s" % (symbol, ", ".join(data.get("gtt_order_ids", []))))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scan, rank, size and send several GTT orders with one confirmation.")
    ap.add_argument("--count", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--saved", action="store_true", help="use the orders the last run listed, without scanning")
    ap.add_argument("--config", default="trader/config.json")
    ap.add_argument("--state", default="trader/state/broker.json")
    ap.add_argument("--now", help="dry run only: replay today, e.g. \"2026-12-14 10:15\"")
    a = ap.parse_args(argv)
    a.today = None
    try:
        if a.count < 1:
            raise MorningError("--count must be at least 1")
        if a.now and not a.dry_run:
            raise MorningError("--now works with --dry-run only")
        cfg = ticket.read_json(a.config, "config", required=False) or {}
        if not a.dry_run:
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                raise MorningError("run this yourself in a terminal: it will not take a confirmation from anything else")
            if cfg.get("paper", True):
                raise MorningError("\"paper\" is true in %s. Set it to false yourself to place real orders." % a.config)
        os.makedirs(WORK, exist_ok=True)
        when = ["--now", a.now] if a.now else []
        today = (a.now or nse.now().date().isoformat())[:10]
        state = ticket.load_state(a.state)
        done = [r for r in state.get("orders", []) if r.get("status") == "placed" and str(r.get("date")) == today]
        have = {r.get("symbol") for r in done}
        count = min(a.count, int(cfg.get("max_trades_per_day") or a.count) - len(done))
        if count < 1:
            raise MorningError("today's %d trades are already placed" % len(done))
        saved = os.path.join(WORK, "saved.json")
        if a.saved:
            orders, skipped = [o for o in saved_orders(today) if o.get("symbol") not in have][:count], []
        else:
            if os.path.exists(saved):
                os.remove(saved)  # a failed run must not leave older orders to send
            print("Scanning and ranking...")
            rows = [r for r in candidates(a, when) if r["symbol"] not in have]
            orders, skipped = build_orders(a, rows, cfg, count, when)
        ready, blocked = passed(a, orders, state, today, when) if orders else ([], [])
        for line in skipped + blocked:
            print("Skipped %s" % line)
        if a.saved:
            ready = [x for x in ready if in_range(x[0], x[2])]
        elif ready:
            ticket.write_json(saved, {"date": today, "replay": bool(a.now), "orders": [o for o, _, _ in ready]})
        if not ready:
            print("No order passes. Nothing was sent: not trading is a result.")
            return 1
        print("\n%d GTT order(s), %s:" % (len(ready), "DRY RUN" if a.dry_run else "REAL MONEY"))
        for order, rv, body in ready:
            r = legs(body)
            print("  BUY %3d %-12s entry %10.2f  target %10.2f  stop %10.2f  value %10.2f  planned loss %s" % (
                body["quantity"], order["symbol"], r["ENTRY"], r["TARGET"], r["STOPLOSS"],
                body["quantity"] * r["ENTRY"], rv.get("max_loss")))
        print("Total value Rs %.2f, total planned loss Rs %.2f (more if prices jump). All are intraday: close by 15:10."
              % (sum(b["quantity"] * legs(b)["ENTRY"] for _, _, b in ready),
                 sum(float(rv.get("max_loss") or 0) for _, rv, _ in ready)))
        if a.dry_run:
            print("Dry run: nothing was sent. To send exactly these: morning.py --saved")
            return 0
        want = "BUY %d ORDERS" % len(ready)
        if input("Type %s to send them, anything else to stop: " % want).strip() != want:
            print("Stopped. Nothing was sent.")
            return 1
        send_all(a, ready)
        print("Check every order in the Upstox app now.")
        return 0
    except (MorningError, gtt.GttError, ticket.TicketError, upstox.UpstoxError, OSError, ValueError, KeyError) as e:
        print("morning.py: %s" % e, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Check the Upstox app for anything already sent.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

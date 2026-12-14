#!/usr/bin/env python3
"""Place one live GTT order (entry, target, stop-loss) yourself. Real money.

Run it in your own terminal. It refuses to run without one, so an assistant or a
scheduled task cannot confirm an order for you.

    python3 gtt.py --index 1 --dry-run    # check and show, send nothing
    python3 gtt.py --index 1              # asks you to type the order, then sends

It needs "paper": false in trader/config.json, a fresh PASS from trader-risk
(it runs the check again itself) and a live price between the stop and the
target. Upstox needs a static IP registered for live orders.
"""

import argparse
import contextlib
import io
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
for folder in ("trader-common", "trader-risk"):
    sys.path.insert(0, os.path.join(HERE, "..", folder))
sys.path.insert(0, HERE)
import chart as ch
import check
import ticket
import upstox

URL = upstox.API + "/v3/order/gtt/place"


class GttError(Exception):
    pass


def send(body):
    headers = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": upstox.UA,
               "Authorization": "Bearer " + upstox.token()}
    req = urllib.request.Request(URL, json.dumps(body).encode("utf-8"), headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))["data"]
    except urllib.error.HTTPError as e:
        raise GttError("Upstox refused it (HTTP %d): %s" % (e.code, e.read().decode("utf-8", "replace")[:400]))
    except (OSError, ValueError, KeyError) as e:
        # the order may or may not have reached Upstox
        raise GttError("no clear answer (%s). CHECK THE UPSTOX APP before trying again." % e)


def live_price(symbol):
    key = ticket.instrument_key(symbol)
    price = (upstox.quotes([key]).get(key) or {}).get("last_price")
    if not price:
        raise GttError("no live price for %s" % symbol)
    return float(price)


def run_check(a):
    argv = ["--orders", a.orders, "--config", a.config, "--state", a.state, "--out", a.risk]
    with contextlib.redirect_stdout(io.StringIO()):
        check.main(argv)


def prepare(a):
    """-> (order, risk result, body) or raise GttError."""
    run_check(a)
    with open(a.orders, encoding="utf-8") as fh:
        orders = json.load(fh)["orders"]
    if not 1 <= a.index <= len(orders):
        raise GttError("there is no order %d" % a.index)
    order = orders[a.index - 1]
    risk = ticket.read_json(a.risk, "risk check", required=False)
    now, today = ticket._clock(a)
    ready, label, rv = ticket.status_of(dict(order, _paper=False), risk, ticket.load_state(a.state), today)
    if not ready:
        raise GttError(label)
    if str(order.get("side")) != "buy" or not ticket.is_bracket(order):
        raise GttError("only a buy with a stop-loss and a target")
    if order.get("take_profit_limit_price") is None:
        raise GttError("the order has no target")
    body = ticket.calls(order, False)[0]["input"]
    return order, rv, body


def main(argv=None):
    ap = argparse.ArgumentParser(description="Place one live GTT order yourself.")
    ap.add_argument("--index", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--orders", default="trader/orders.json")
    ap.add_argument("--config", default="trader/config.json")
    ap.add_argument("--risk", default="trader/state/risk.json")
    ap.add_argument("--state", default="trader/state/broker.json")
    ap.add_argument("--now", help=argparse.SUPPRESS)
    ap.add_argument("--today", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        cfg = ticket.read_json(a.config, "config", required=False) or {}
        if not a.dry_run:
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                raise GttError("run this yourself in a terminal: it will not take a confirmation from anything else")
            if cfg.get("paper", True):
                raise GttError("\"paper\" is true in %s. Set it to false yourself to place real orders." % a.config)
        order, rv, body = prepare(a)
        symbol, qty = str(order["symbol"]).upper(), body["quantity"]
        rules = {r["strategy"]: r["trigger_price"] for r in body["rules"]}
        price = live_price(symbol)
        if not rules["STOPLOSS"] < price < rules["TARGET"]:
            raise GttError("%s is Rs %.2f now, outside the stop %.2f to target %.2f. Make a new plan."
                           % (symbol, price, rules["STOPLOSS"], rules["TARGET"]))
        print("LIVE GTT order, REAL MONEY")
        print("  BUY %d %s, intraday. Price now Rs %.2f" % (qty, symbol, price))
        print("  entry Rs %.2f (limit)   target Rs %.2f   stop-loss Rs %.2f"
              % (rules["ENTRY"], rules["TARGET"], rules["STOPLOSS"]))
        print("  value about Rs %.2f, planned loss at the stop Rs %s (it can be more if the price jumps)"
              % (qty * rules["ENTRY"], rv.get("max_loss")))
        if a.dry_run:
            print("Dry run, nothing sent:")
            print(json.dumps(body, indent=2))
            return 0
        want = "BUY %d %s" % (qty, symbol)
        if input("Type %s to send it, anything else to stop: " % want).strip() != want:
            print("Stopped. Nothing was sent.")
            return 1
        data = send(body)
        now, today = ticket._clock(a)
        state = ticket.load_state(a.state)
        state.setdefault("orders", []).append({
            "at": ticket.ist_iso(now), "date": today, "status": "placed", "symbol": symbol, "side": "buy",
            "qty": str(qty), "kind": "entry", "max_loss": rv.get("max_loss"), "fingerprint": ticket.fingerprint(order),
            "plain": ticket.plain(order), "broker_order_id": ",".join(data.get("gtt_order_ids", [])), "paper": False})
        ticket.write_json(a.state, state)
        print("Sent: %s" % ", ".join(data.get("gtt_order_ids", [])))
        print("Check it in the Upstox app now. Close by 15:10; cancel the GTT first if you sell by hand.")
        return 0
    except (GttError, ticket.TicketError, upstox.UpstoxError, OSError, ValueError, KeyError) as e:
        print("gtt.py: %s" % e, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Nothing was sent.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

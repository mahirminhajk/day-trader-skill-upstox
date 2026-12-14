"""Intraday charges and circuit limits for an NSE share, from Upstox. Read-only."""

import upstox

CACHE = "trader/cache"
PRODUCT = "I"  # intraday


def _info(sym):
    known = upstox.instruments(CACHE)
    if sym not in known:
        raise upstox.UpstoxError("%s is not an NSE share symbol" % sym)
    return known[sym]


def leg(key, qty, side, price):
    """Total charges in rupees (brokerage, STT, GST and the rest) for one order."""
    data = upstox.get("/v2/charges/brokerage", {"instrument_token": key, "quantity": int(qty), "product": PRODUCT,
                                               "transaction_type": side, "price": "%.2f" % price})
    try:
        return float(data["charges"]["total"])
    except (TypeError, KeyError, ValueError):
        raise upstox.UpstoxError("Upstox sent no charges")


def round_trip(sym, qty, entry, exit_price):
    """Charges to buy `qty` at `entry` and sell them at `exit_price`."""
    key = _info(sym)["key"]
    return round(leg(key, qty, "BUY", entry) + leg(key, qty, "SELL", exit_price), 2)


def circuit(sym):
    """(lower, upper) price limits for today."""
    key = _info(sym)["key"]
    q = upstox.quotes([key]).get(key) or {}
    lo, hi = q.get("lower_circuit_limit"), q.get("upper_circuit_limit")
    if not lo or not hi:
        raise upstox.UpstoxError("Upstox sent no circuit limits for %s" % sym)
    return float(lo), float(hi)


def margins(wanted):
    """[(symbol, qty)] -> [rupees of your own money Upstox blocks for an intraday buy]."""
    body = [{"instrument_key": _info(s)["key"], "quantity": int(q), "transaction_type": "BUY", "product": PRODUCT}
            for s, q in wanted]
    data = upstox.margin_needed(body)
    try:
        out = [float(m["total_margin"]) for m in data["margins"]]
    except (TypeError, KeyError, ValueError):
        raise upstox.UpstoxError("Upstox sent no margin")
    if len(out) != len(body):
        raise upstox.UpstoxError("Upstox sent no margin")
    return out

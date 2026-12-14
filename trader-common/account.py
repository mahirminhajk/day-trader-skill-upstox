"""Budget from your Upstox balance, and loss limits as a percentage of it.

In trader/config.json:
    "budget": "upstox"               the cash available to trade, read each run
    "max_loss_per_trade_pct": 1      replaces max_loss_per_trade_inr
    "max_daily_loss_pct": 3          replaces max_daily_loss_inr
"""

import upstox

FROM_BALANCE = "upstox"
PCT = (("max_loss_per_trade_pct", "max_loss_per_trade_inr"), ("max_daily_loss_pct", "max_daily_loss_inr"))


def balance():
    """Cash available to trade, in rupees."""
    data = upstox.get("/v3/user/get-funds-and-margin")
    try:
        cash = float(data["available_to_trade"]["cash_available_to_trade"]["total"])
    except (TypeError, KeyError, ValueError):
        raise upstox.UpstoxError("Upstox sent no cash balance")
    if cash <= 0:
        raise upstox.UpstoxError("your Upstox cash available to trade is Rs 0")
    return cash


def resolve(cfg, budget=None):
    """-> (a copy of cfg with a numeric budget and rupee limits, live).

    budget  an override (--budget). live is True when the budget came from Upstox,
    so a cash figure in trader/portfolio.json should be ignored."""
    out = dict(cfg or {})
    live = budget is None and str(out.get("budget") or "").strip().lower() == FROM_BALANCE
    if budget is not None:
        out["budget"] = budget
    elif live:
        out["budget"] = balance()
    for pct_key, inr_key in PCT:
        if out.get(pct_key) in (None, ""):
            continue
        try:
            pct, total = float(out[pct_key]), float(out.get("budget") or 0)
        except (TypeError, ValueError):
            raise ValueError("%s and budget must be numbers" % pct_key)
        if not 0 < pct <= 100 or total <= 0:
            raise ValueError("%s must be above 0 and at most 100, with a budget to take it from" % pct_key)
        out[inr_key] = round(total * pct / 100.0, 2)
    return out, live

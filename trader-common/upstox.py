"""Shared Upstox market data client for the trader skills. Standard library only.

Read-only: nothing here can place, change or cancel an order. Orders go
through the upstox MCP server, which has its own confirmation guard.

Token, first one found: the MCP server's login file (~/.upstox-mcp/token.json),
UPSTOX_ACCESS_TOKEN, UPSTOX_ANALYTICS_TOKEN. The two variables are read from
the environment, then from the .env file named by UPSTOX_ENV_FILE.
"""

import datetime
import gzip
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.upstox.com"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
UA = "day-trader-skill-upstox/2.0"
QUOTE_MAX = 500
# Under Upstox's 50 a second, 500 a minute, 2000 per 30 minutes (leave room for the MCP server).
LIMITS = ((40, 1.0), (450, 60.0), (1800, 1800.0))
BACKOFF = 5.0
SLEEP = time.sleep
_hits = []


class UpstoxError(Exception):
    pass


# ---------------------------------------------------------------- auth

def _env_file():
    path = os.environ.get("UPSTOX_ENV_FILE")
    out = {}
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip().strip("\"'")
    return out


def token():
    path = os.environ.get("UPSTOX_TOKEN_FILE") or os.path.expanduser("~/.upstox-mcp/token.json")
    try:
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
        if saved.get("expires_at", 0) > time.time() * 1000:
            return saved["access_token"]
    except (OSError, ValueError, KeyError):
        pass
    env = _env_file()
    for name in ("UPSTOX_ACCESS_TOKEN", "UPSTOX_ANALYTICS_TOKEN"):
        value = os.environ.get(name) or env.get(name)
        if value:
            return value
    raise UpstoxError("no Upstox token: log in with the upstox_login tool, or set UPSTOX_ENV_FILE to the "
                      "upstox MCP server's .env file")


# ---------------------------------------------------------------- requests

def _throttle():
    while True:
        now = time.monotonic()
        _hits[:] = [t for t in _hits if now - t < LIMITS[-1][1]]
        wait = 0.0
        for count, window in LIMITS:
            inside = [t for t in _hits if now - t < window]
            if len(inside) >= count:
                wait = max(wait, window - (now - inside[0]) + 0.01)
        if not wait:
            _hits.append(now)
            return
        SLEEP(min(wait, 5.0))


def http_get(url, headers, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return r.read()


def get(path, params=None):
    """GET an Upstox API path and return its "data". One retry on a 429."""
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Accept": "application/json", "User-Agent": UA, "Authorization": "Bearer " + token()}
    for attempt in (0, 1):
        _throttle()
        try:
            doc = json.loads(http_get(url, headers).decode("utf-8", "replace"))
            return doc.get("data")
        except urllib.error.HTTPError as e:
            code = e.code
            try:
                errs = json.loads(e.read().decode("utf-8", "replace")).get("errors") or []
                why = "; ".join(str(x.get("message")) for x in errs)
            except ValueError:
                why = ""
            finally:
                e.close()
            if code == 429 and not attempt:
                SLEEP(BACKOFF)
                continue
            if code == 401:
                raise UpstoxError("Upstox rejected the token (it expires daily at 03:30 IST): log in again")
            raise UpstoxError("Upstox answered HTTP %d%s" % (code, ": " + why if why else ""))
        except ValueError:
            raise UpstoxError("Upstox returned something that is not JSON")
        except OSError as e:
            raise UpstoxError("could not reach Upstox: %s" % getattr(e, "reason", e))


def margin_needed(instruments):
    """Upstox's margin calculator: a POST that only calculates, nothing is ordered.
    instruments = [{"instrument_key", "quantity", "transaction_type", "product"}]."""
    headers = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": UA,
               "Authorization": "Bearer " + token()}
    req = urllib.request.Request(API + "/v2/charges/margin", json.dumps({"instruments": instruments}).encode("utf-8"),
                                 headers)
    _throttle()
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))["data"]
    except (OSError, ValueError, KeyError) as e:
        raise UpstoxError("could not get the margin from Upstox: %s" % e)


# ---------------------------------------------------------------- instruments

def parse_instruments(rows):
    """NSE instrument file -> {SYMBOL: {"key", "name"}} for company shares only (ISIN INE, so no ETFs)."""
    out = {}
    for r in rows:
        key = r.get("instrument_key") or ""
        if r.get("segment") == "NSE_EQ" and r.get("instrument_type") == "EQ" and key.startswith("NSE_EQ|INE"):
            out[r["trading_symbol"].upper()] = {"key": key, "name": r.get("name") or "",
                                                "tick": float(r.get("tick_size") or 5) / 100}  # paise -> rupees
    return out


def instruments(cache_dir="trader/cache"):
    """Downloads the NSE instrument file once a day. No token needed."""
    path = os.path.join(cache_dir, "nse-%s.json.gz" % datetime.date.today().isoformat())
    if not os.path.exists(path):
        try:
            raw = http_get(INSTRUMENTS_URL, {"User-Agent": UA}, timeout=60)
        except OSError as e:
            raise UpstoxError("could not download the NSE instrument list: %s" % e)
        os.makedirs(cache_dir, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(raw)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return parse_instruments(json.load(fh))


# ---------------------------------------------------------------- market data

def quotes(keys):
    """Full quotes, 500 keys a request -> {instrument_key: quote}."""
    out = {}
    for i in range(0, len(keys), QUOTE_MAX):
        data = get("/v2/market-quote/quotes", {"instrument_key": ",".join(keys[i:i + QUOTE_MAX])}) or {}
        for q in data.values():
            out[q.get("instrument_token")] = q
    return out


def series(candles):
    """Upstox candles (newest first) -> oldest-first lists; "t" is naive India time."""
    rows = sorted(candles or [], key=lambda c: c[0])
    return {"t": [datetime.datetime.strptime(c[0][:19], "%Y-%m-%dT%H:%M:%S") for c in rows],
            "o": [c[1] for c in rows], "h": [c[2] for c in rows], "l": [c[3] for c in rows],
            "c": [c[4] for c in rows], "v": [c[5] for c in rows]}


def history(key, unit, interval, start, end):
    path = "/v3/historical-candle/%s/%s/%d/%s/%s" % (
        urllib.parse.quote(key, safe=""), unit, interval, end.isoformat(), start.isoformat())
    return series((get(path) or {}).get("candles"))


def intraday(key, interval=5):
    """Today's minute candles."""
    path = "/v3/historical-candle/intraday/%s/minutes/%d" % (urllib.parse.quote(key, safe=""), interval)
    return series((get(path) or {}).get("candles"))


def holidays():
    """{"YYYY-MM-DD": name} of days NSE does not trade, this calendar year."""
    out = {}
    for h in get("/v2/market/holidays") or []:
        if h.get("holiday_type") == "TRADING_HOLIDAY" and "NSE" in (h.get("closed_exchanges") or []):
            out[h["date"]] = h.get("description") or "holiday"
    return out

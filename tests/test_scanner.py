import contextlib
import datetime
import io
import json
import os
import tempfile
import unittest

from _load import load

scan = load("trader-scanner", "scan")
upstox = scan.upstox
nse = scan.nse
DT = datetime.datetime
DAY = datetime.date(2026, 12, 11)


def daily(closes, volume=500000, end=DAY):
    days, d = [], end
    while len(days) < len(closes):
        if d.weekday() < 5:
            days.append(d)
        d -= datetime.timedelta(days=1)
    t = [DT.combine(x, datetime.time()) for x in reversed(days)]
    return {"t": t, "o": closes, "h": closes, "l": closes, "c": closes, "v": [volume] * len(closes)}


def five_min(bars):
    """[(high, low, close)] from 9:15 on DAY."""
    t = [DT(2026, 12, 11, 9, 15) + datetime.timedelta(minutes=5 * k) for k in range(len(bars))]
    return {"t": t, "h": [b[0] for b in bars], "l": [b[1] for b in bars], "c": [b[2] for b in bars],
            "o": [b[2] for b in bars], "v": [1000] * len(bars)}


RANGE = [(101, 99, 100), (102, 100, 101), (101.5, 100, 101)]


class Daily(unittest.TestCase):
    def test_breakout_and_floors(self):
        data = {"UP": daily([100.0] * 39 + [110.0]), "THIN": daily([100.0] * 39 + [110.0], volume=10),
                "NEW": daily([100.0] * 10)}
        hits, counts, last = scan.scan_daily(data, ["UP", "THIN", "NEW"], DT(2026, 12, 11, 16, 0), 20, 100000)
        self.assertEqual([h["symbol"] for h in hits], ["UP"])
        self.assertIn("breakout_20d", hits[0]["setups"])
        self.assertEqual((counts["illiquid"], counts["short"], last), (1, 1, DAY))

    def test_today_is_dropped_until_the_close(self):
        s = daily([100.0] * 40)
        self.assertEqual(len(scan.complete_days(s, DT(2026, 12, 11, 15, 29))), 39)
        self.assertEqual(len(scan.complete_days(s, DT(2026, 12, 11, 15, 30))), 40)


class Orb(unittest.TestCase):
    def test_first_close_above_the_range(self):
        data = {"HIT": five_min(RANGE + [(103, 101, 101.9), (104, 102, 103)]),
                "WICK": five_min(RANGE + [(105, 101, 102), (105, 101, 102)])}
        hits, counts = scan.scan_orb(data, ["HIT", "WICK"], DAY, DT(2026, 12, 11, 9, 40), 15)
        self.assertEqual([(h["symbol"], h["at"], h["or_high"]) for h in hits], [("HIT", "9:40 AM", 102)])
        self.assertEqual(counts["scanned"], 2)

    def test_still_above_drops_failed_breakouts_and_sorts_by_stretch(self):
        data = {"FAR": five_min(RANGE + [(106, 101, 105)]), "NEAR": five_min(RANGE + [(103, 101, 102.5)]),
                "FELL": five_min(RANGE + [(104, 101, 103), (103, 100, 101)])}
        data["FAR"] = five_min(RANGE + [(106, 101, 105), (106, 104, 105)])
        data["NEAR"] = five_min(RANGE + [(103, 101, 102.5), (103, 102, 102.5)])
        hits, _ = scan.scan_orb(data, ["FAR", "NEAR", "FELL"], DAY, DT(2026, 12, 11, 9, 40), 15)
        self.assertEqual([h["symbol"] for h in scan.still_above(hits)], ["NEAR", "FAR"])

    def test_a_missing_bar_is_unusable(self):
        s = five_min(RANGE + [(103, 101, 103), (104, 102, 103)])
        for k in s:
            del s[k][1]
        _, counts = scan.scan_orb({"GAP": s}, ["GAP"], DAY, DT(2026, 12, 11, 9, 40), 15)
        self.assertEqual(counts["unusable"], 1)

    def test_window_messages(self):
        now, until = DT(2026, 12, 11, 15, 0), datetime.time(14, 45)
        for at, holidays, text in ((datetime.time(9, 30), {}, "opening range"),
                                   (None, {}, "expired"),
                                   (datetime.time(10, 15), {"2026-12-11": "Test"}, "NSE holiday"),
                                   (datetime.time(15, 10), {}, "later than now")):
            clock = DT(2026, 12, 11, 15, 0) if at != datetime.time(15, 10) else DT(2026, 12, 11, 15, 5)
            with self.assertRaises(scan.ScanError) as cm:
                scan.orb_window(clock, DAY, at, 15, until, holidays)
            self.assertIn(text, str(cm.exception))
        self.assertEqual(scan.orb_window(now, DAY, datetime.time(10, 15), 15, until, {}), DT(2026, 12, 11, 10, 15))


class Upstox(unittest.TestCase):
    def test_instruments_keep_company_shares_only(self):
        row = {"segment": "NSE_EQ", "instrument_type": "EQ", "name": "X"}
        out = upstox.parse_instruments([
            dict(row, trading_symbol="ACME", instrument_key="NSE_EQ|INE000A01001"),
            dict(row, trading_symbol="NIFTYETF", instrument_key="NSE_EQ|INF000A01001")])
        self.assertEqual(list(out), ["ACME"])

    def test_candles_are_sorted_oldest_first(self):
        s = upstox.series([["2026-12-11T09:20:00+05:30", 2, 3, 1, 2, 5, 0],
                           ["2026-12-11T09:15:00+05:30", 1, 2, 1, 1, 4, 0]])
        self.assertEqual(s["t"][0], DT(2026, 12, 11, 9, 15))
        self.assertEqual(s["c"], [1, 2])


class Command(unittest.TestCase):
    def test_daily_writes_the_watchlist(self):
        saved = upstox.instruments, upstox.history, scan.CACHE
        with tempfile.TemporaryDirectory() as tmp:
            upstox.instruments = lambda cache: {"UP": {"key": "NSE_EQ|INE1", "name": "Up"}}
            upstox.history = lambda *a: daily([100.0] * 39 + [110.0])
            scan.CACHE = tmp
            out = os.path.join(tmp, "watchlist.json")
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = scan.main(["daily", "--symbols", "UP,NOPE", "--now", "2026-12-11 16:00", "--out", out])
            finally:
                upstox.instruments, upstox.history, scan.CACHE = saved
            with open(out) as fh:
                doc = json.load(fh)
        self.assertEqual((code, doc["hits"][0]["symbol"], doc["failed"], doc["source"]), (0, "UP", 1, "upstox"))


if __name__ == "__main__":
    unittest.main()

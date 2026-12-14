import datetime
import unittest

from _load import load

remaining = load("trader-scanner", "remaining")
CFG = {"budget": 20000, "max_loss_per_trade_inr": 200, "max_position_pct": 75}


def series(lows, closes):
    t = [datetime.datetime(2026, 12, 11, 9, 15) + datetime.timedelta(minutes=5 * k) for k in range(len(closes))]
    return {"t": t, "o": closes, "c": closes, "h": [c + 0.2 for c in closes], "l": lows, "v": [100] * len(closes)}


class Remaining(unittest.TestCase):
    def test_a_limit_fills_only_below_its_price(self):
        s = series([101, 100, 100, 100], [101, 101, 101, 103])
        self.assertIsNone(remaining.limit_trade(s, 0, 100.0, 99.0, CFG))
        s["l"][2] = 99.5
        r = remaining.limit_trade(s, 0, 100.0, 99.0, CFG)
        self.assertEqual(r["exit"], "15:10 close")
        self.assertGreater(r["r"], 2.9)

    def test_the_stop_counts_in_the_fill_bar(self):
        s = series([101, 98.5, 100, 100], [101, 101, 101, 103])
        self.assertEqual(remaining.limit_trade(s, 0, 100.0, 99.0, CFG)["exit"], "stop")

    def test_votes(self):
        low = {"from_open": 0, "vwap": 0, "rvol": 0, "place": 0, "prev1": 1}
        high = {"from_open": 1, "vwap": 1, "rvol": 1, "place": 1, "prev1": 0}
        rows = [low] * 18 + [high] * 2
        self.assertEqual(remaining.votes(high, rows), 5)
        self.assertEqual(remaining.votes(low, rows), 0)


if __name__ == "__main__":
    unittest.main()

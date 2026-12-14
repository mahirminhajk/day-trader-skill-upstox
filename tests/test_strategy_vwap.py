import datetime
import unittest

from _load import load

vwap = load("trader-scanner", "strategy_vwap")


def series(bars):
    """bars = [(open, high, low, close, volume)] from 9:15."""
    start = datetime.datetime(2026, 12, 11, 9, 15)
    s = {k: [b[i] for b in bars] for i, k in enumerate("ohlcv")}
    s["t"] = [start + datetime.timedelta(minutes=5 * k) for k in range(len(bars))]
    return s


# up first, three closes under VWAP, then back above it on volume
UP = (100, 101.2, 100, 101, 1000)
DOWN = (100.6, 100.7, 100.2, 100.3, 1000)
RECLAIM = (100.3, 101.1, 100.3, 101.0, 2000)
BARS = [UP, UP, UP, DOWN, DOWN, DOWN, RECLAIM]


class VwapReclaim(unittest.TestCase):
    def test_entry_at_the_reclaim_close(self):
        r = vwap.entry_signal("A", series(BARS))
        self.assertEqual((r["at"], r["entry"], r["stop"], r["target"]), ("09:50", 101.0, 100.0, 103.0))
        self.assertEqual(vwap.entry_signal("A", series(BARS + [(101, 200, 50, 150, 10**6)])), r)  # no look-ahead

    def test_rules_that_skip(self):
        def skipped(bars):
            self.assertIsNone(vwap.entry_signal("A", series(bars)))
        skipped([UP, UP, UP, UP, DOWN, DOWN, RECLAIM])  # only two closes below
        skipped(BARS[:-1] + [(100.3, 101.1, 100.3, 101.0, 900)])  # thin volume
        skipped([(101.5, 101.6, 100, 101, 1000)] + BARS[1:])  # under the day's open
        skipped(BARS[:-1] + [(100.3, 101.1, 98, 101.0, 2000)])  # stop too far
        late = series(BARS)
        late["t"] = [t + datetime.timedelta(minutes=1) for t in late["t"]]
        self.assertIsNone(vwap.entry_signal("A", late))  # no 9:15 bar

    def test_order_and_market_filter(self):
        loud = BARS[:-1] + [RECLAIM[:4] + (5000,)]
        data = {"A": series(BARS + [(101, 103.5, 101, 103, 1000)]), "B": series(loud + [(101, 101, 99, 99, 1)])}
        rows = vwap.signals(data)
        self.assertEqual([r["symbol"] for r in rows], ["B", "A"])
        day = datetime.date(2026, 12, 11)
        cfg = {"budget": 20000, "max_loss_per_trade_inr": 100}
        picks = vwap.trade_day(data, day, cfg, rows)
        self.assertEqual([p["exit"] for p in picks], ["stop", "target"])
        down = series([(100, 100, 99, 99, 0)] * 8)
        self.assertEqual(vwap.trade_day(data, day, cfg, rows, down, market=True), [])


if __name__ == "__main__":
    unittest.main()

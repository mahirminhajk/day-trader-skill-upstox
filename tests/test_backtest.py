import datetime
import unittest

from _load import load

backtest = load("trader-scanner", "backtest")

D1, D2, D3 = (datetime.date(2026, 12, n) for n in (9, 10, 11))


def day(price, volume):
    return {"c": [price], "v": [volume]}


class Backtest(unittest.TestCase):
    def test_pool_uses_only_earlier_sessions(self):
        daily = {"BIG": {D1: day(100, 1000), D3: day(100, 1)}, "SPIKE": {D1: day(100, 10), D3: day(100, 10**9)},
                 "PENNY": {D1: day(5, 10**9)}}
        self.assertEqual(backtest.most_traded(daily, D3, top=2), ["BIG", "SPIKE"])

    def test_days_are_split(self):
        s = {"t": [datetime.datetime(2026, 12, 10, 9, 15), datetime.datetime(2026, 12, 11, 9, 15)],
             "o": [1, 2], "h": [1, 2], "l": [1, 2], "c": [1, 2], "v": [1, 2]}
        self.assertEqual(backtest.by_day(s)[D3]["c"], [2])

    def test_totals(self):
        p = lambda net: {"net": net, "r": 1.0, "exit": "stop"}
        s = backtest.stats([("a", [p(100)]), ("b", [p(-300)]), ("c", [p(50)])])
        self.assertEqual((s["net"], s["drawdown"], s["worst_day"], s["good_days"]), (-150.0, 300.0, -300, 2))


if __name__ == "__main__":
    unittest.main()

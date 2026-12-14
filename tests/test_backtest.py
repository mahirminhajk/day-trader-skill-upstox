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

    def test_filters_and_slippage(self):
        def s(*closes):
            t = [datetime.datetime(2026, 12, 11, 9, 15) + datetime.timedelta(minutes=5 * k) for k in range(len(closes))]
            return {"t": t, "o": [100.0] * len(closes), "c": list(closes)}
        self.assertAlmostEqual(backtest.change(s(101, 102, 150), "09:25"), 2.0)  # the 9:25 bar is not closed
        data, good = {"A": s(103), "B": s(100.5)}, [{"symbol": "A"}, {"symbol": "B"}]
        v1, v2 = backtest.VERSIONS[0], [v for v in backtest.VERSIONS if v["name"] == "v2"][0]
        self.assertEqual(backtest.allowed(good, data, s(99), "09:20", v1), good)
        self.assertEqual(backtest.allowed(good, data, s(99), "09:20", v2), [])
        self.assertEqual(backtest.allowed(good, data, s(101), "09:20", v2), [{"symbol": "A"}])
        r = {"entry": 100.0, "exit_price": 102.0, "exit": "target"}
        self.assertAlmostEqual(backtest.slipped(r, 10), 0.5)

    def test_retest_waits_for_the_pullback_and_needs_it_to_hold(self):
        from synth import DAY, rows
        def series(bars):
            cols = [list(x) for x in zip(*rows(DAY, bars))]
            s = dict(zip(("t", "o", "h", "l", "c", "v"), cols[:6]))
            s["t"] = [datetime.datetime.fromisoformat(t[:19]) for t in s["t"]]
            return s
        rng = [(100, 101, 99, 100, 1000), (100, 102, 100, 101, 1000), (101, 101.5, 100, 101, 1000)]
        out = (101, 103, 101, 102.6, 1000)  # breaks out above 102
        back = (102.6, 102.7, 102.05, 102.5, 1000)  # touches 102 and holds
        data = {"HOLD": series(rng + [out, (102.6, 103, 102.4, 102.8, 1000), back]),
                "RUNS": series(rng + [out, (102.6, 104, 102.5, 103.5, 1000)]),
                "FAILS": series(rng + [out, (102, 102, 99, 100, 1000), back])}
        got = backtest.retests(data, DAY, 500, backtest.VERSIONS[-2])
        self.assertEqual([(r["symbol"], r["at"], r["entry"]) for r in got], [("HOLD", "09:45", 102.5)])

    def test_totals(self):
        p = lambda net: {"net": net, "r": 1.0, "exit": "stop"}
        s = backtest.stats([("a", [p(100)]), ("b", [p(-300)]), ("c", [p(50)])])
        self.assertEqual((s["net"], s["drawdown"], s["worst_day"], s["good_days"]), (-150.0, 300.0, -300, 2))


if __name__ == "__main__":
    unittest.main()

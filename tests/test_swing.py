import datetime
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "trader-common"))
sys.path.insert(0, os.path.join(ROOT, "trader-scanner"))
import swing

DAYS = [datetime.date(2026, 6, i) for i in range(1, 5)]
RULE = ("r", "x", 10, None, 60, None, None)


def row(o, h, l, c, tags=()):
    return {"o": o, "h": h, "l": l, "c": c, "rvol": 2.0, "tags": set(tags)}


class SwingTest(unittest.TestCase):
    def run_rows(self, rows):
        data = {"A": dict(zip(DAYS, rows))}
        pool = {d: ["A"] for d in DAYS}
        index = {d: 100.0 for d in DAYS}
        return swing.simulate(RULE, data, pool, index, DAYS, DAYS[0], DAYS[-1], 20000.0, 2)

    def test_buys_next_open_and_stops_at_the_gap(self):
        rows = [row(100, 101, 99, 100, ["x"]), row(100, 101, 99, 100), row(80, 82, 79, 81), row(81, 81, 81, 81)]
        curve, n, wins = self.run_rows(rows)
        self.assertEqual((n, wins), (1, 0))
        self.assertLess(curve[-1][1], 18100)

    def test_no_signal_no_trade(self):
        curve, n, _ = self.run_rows([row(100, 101, 99, 100)] * 4)
        self.assertEqual((n, curve[-1][1]), (0, 20000.0))

    def test_measure_halves_and_fall(self):
        m = swing.measure(list(zip(DAYS, [100, 120, 90, 135])))
        self.assertAlmostEqual(m["total"], 35.0)
        self.assertAlmostEqual(m["older"], -10.0)
        self.assertAlmostEqual(m["drop"], 25.0)

    def test_sell_costs_more_than_buy(self):
        self.assertGreater(swing.charges(sell_value=5000), swing.charges(buy_value=5000))
        self.assertAlmostEqual(swing.charges(buy_value=5000), 41.35, delta=0.1)


if __name__ == "__main__":
    unittest.main()

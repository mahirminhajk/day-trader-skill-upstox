import datetime
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "trader-common"))
sys.path.insert(0, os.path.join(ROOT, "trader-scanner"))
import fno

DAY = datetime.date(2026, 6, 1)


def bars(*rows):
    start = datetime.datetime(2026, 6, 1, 9, 15)
    out = {"t": [start + datetime.timedelta(minutes=5 * i) for i in range(len(rows))]}
    for n, k in enumerate("ohlc"):
        out[k] = [r[n] for r in rows]
    return out


class FnoTest(unittest.TestCase):
    def test_breakout_side(self):
        flat = (100, 101, 99, 100)
        self.assertEqual(fno.breakout(bars(flat, flat, flat, (100, 100, 97, 98)), 3), (3, -1))
        self.assertIsNone(fno.breakout(bars(flat, flat, flat, flat), 3))

    def test_walk_stop_gap_fills_at_open(self):
        s = bars((100, 100, 100, 100), (60, 65, 55, 62))
        self.assertEqual(fno.walk(s, s["t"][0], 1, 30, None), (100, 60, "stop"))

    def test_walk_short_target(self):
        s = bars((100, 100, 100, 100), (99, 99, 89, 95))
        self.assertEqual(fno.walk(s, s["t"][0], -1, 30, 10), (100, 90, "target"))

    def test_slippage_lowers_net(self):
        net, slipped = fno.net_of("opt", DAY, 65, 1, 100.0, 120.0)
        self.assertLess(slipped, net)
        self.assertLess(net, 65 * 20)

    def test_stats_worst_drop(self):
        s = fno.stats([(DAY, 0, 100.0), (DAY, 0, -300.0), (DAY, 0, 50.0)])
        self.assertEqual((s["drop"], s["slip_net"], s["wins"]), (300.0, -150.0, 2))


if __name__ == "__main__":
    unittest.main()

import datetime
import unittest

from _load import load

research = load("trader-scanner", "research")
CFG = {"budget": 20000, "max_loss_per_trade_inr": 200, "max_position_pct": 75}


def series(closes):
    t = [datetime.datetime(2026, 12, 11, 9, 15) + datetime.timedelta(minutes=5 * k) for k in range(len(closes))]
    return {"t": t, "c": closes, "o": closes, "h": [c + 0.2 for c in closes], "l": [c - 0.2 for c in closes],
            "v": [100] * len(closes)}


class Research(unittest.TestCase):
    def test_short_breakdown_and_its_profit(self):
        s = series([100, 101, 100, 98.8, 97, 96])
        i, high, low = research.first_break(s, 3, -1)
        self.assertEqual(i, 3)
        r = research.result(s, i, -1, (high + low) / 2.0, None, CFG)
        self.assertEqual(r["exit"], "15:10 close")
        self.assertGreater(r["r"], 0)
        self.assertGreater(r["net"], r["net_slip"])

    def test_a_pass_needs_both_halves(self):
        base = {"trades": 80, "slip_net": 500, "slip_older": 600, "slip_newer": -100}
        self.assertFalse(research.passes(base))
        self.assertTrue(research.passes(dict(base, slip_newer=100)))


if __name__ == "__main__":
    unittest.main()

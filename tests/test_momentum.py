import datetime
import unittest

from _load import load

momentum = load("trader-scanner", "momentum")
CFG = {"budget": 20000, "max_loss_per_trade_inr": 200, "max_position_pct": 75}


class Momentum(unittest.TestCase):
    def test_takes_the_strongest_first_and_only_on_a_down_nifty_when_asked(self):
        day = datetime.date(2026, 12, 11)

        def session(d, last):
            t = [datetime.datetime.combine(d, datetime.time(9, 15)) + datetime.timedelta(minutes=5 * k)
                 for k in range(72)]
            c = [100.0] * 8 + [last] * 64
            return {"t": t, "o": [100.0] * 72, "h": [x + 0.2 for x in c], "l": [x - 0.2 for x in c], "c": c,
                    "v": [100] * 72}

        earlier = [day - datetime.timedelta(k) for k in range(15, 0, -1)]
        minute = {s: {d: session(d, 100.0) for d in earlier} for s in "ABCDE"}
        for n, sym in enumerate("ABCDE"):
            minute[sym][day] = session(day, 100.0 + 0.5 * n)  # A is flat, E the strongest
        daily = {s: {d: {"c": [100.0], "h": [101.0], "l": [99.0]} for d in earlier} for s in "ABCDE"}
        nifty = {day: session(day, 101.0)}
        got = momentum.trades(momentum.CANDIDATES[0], day, list("ABCDE"), minute, daily, nifty, CFG)
        self.assertEqual([p["symbol"] for p in got], ["E", "D", "C"])
        down_only = momentum.CANDIDATES[2]
        self.assertEqual(momentum.trades(down_only, day, list("ABCDE"), minute, daily, nifty, CFG), [])


if __name__ == "__main__":
    unittest.main()

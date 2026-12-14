import datetime
import unittest

from _load import load

gapfade = load("trader-scanner", "strategy_gapfade")

DAY = datetime.date(2026, 12, 11)
RANGE = [(97, 98, 96.8, 97.5), (97.5, 98, 97, 97.5), (97.5, 97.9, 97.2, 97.6)]  # opens 3% under 100
BREAK = (97.6, 98.4, 97.5, 98.2)  # closes above 98 at 9:35


def series(bars):
    t = [datetime.datetime(2026, 12, 11, 9, 15) + datetime.timedelta(minutes=5 * k) for k in range(len(bars))]
    cols = [list(x) for x in zip(*bars)]
    return dict(zip("ohlc", cols), t=t, v=[1000] * len(bars))


class GapFade(unittest.TestCase):
    def test_enters_on_the_first_close_above_the_opening_range(self):
        later = [(98.2, 101, 95, 99)]  # must not change the entry
        self.assertEqual(gapfade.signal(series(RANGE + [BREAK] + later), DAY, 100.0),
                         {"entry": 98.2, "stop": 96.8, "target": 100.0, "at": "09:35", "gap_pct": -3.0})

    def test_skips(self):
        self.assertIsNone(gapfade.signal(series(RANGE + [BREAK]), DAY, 98.5))  # gap under 2%
        self.assertIsNone(gapfade.signal(series(RANGE + [(97.6, 98.4, 97.5, 98.0)]), DAY, 100.0))  # no close above
        self.assertIsNone(gapfade.signal(series(RANGE + [BREAK]), DAY, 99.2))  # reward under risk
        deep = (97.6, 98.4, 95.0, 98.2)  # stop over 2% away, and a later good bar does not count
        self.assertIsNone(gapfade.signal(series(RANGE + [deep, BREAK]), DAY, 105.0))
        flat = [(97.5, 97.9, 97.2, 97.6)] * 42  # the next bar closes at 13:05
        self.assertIsNone(gapfade.signal(series(RANGE + flat + [BREAK]), DAY, 100.0))
        self.assertIsNotNone(gapfade.signal(series(RANGE + flat[1:] + [BREAK]), DAY, 100.0))  # 13:00

    def test_first_three_larger_gap_first_and_market_filter(self):
        data = {s: series(RANGE + [BREAK]) for s in "ABCD"}
        prev = {"A": 100.0, "B": 101.0, "C": 102.0, "D": 103.0}
        cfg = {"budget": 20000, "max_loss_per_trade_inr": 200}
        picks = gapfade.trade_day(data, prev, DAY, cfg)
        self.assertEqual([p["symbol"] for p in picks], ["D", "C", "B"])
        down = series([(100, 100, 99, 99)] * 4)
        self.assertEqual(gapfade.trade_day(data, prev, DAY, cfg, down, market=True), [])


if __name__ == "__main__":
    unittest.main()

import datetime
import unittest

from _load import load

meanrev = load("trader-scanner", "strategy_meanrev")

DAY = datetime.date(2026, 12, 11)


def series(*bars):
    """bars = (high, low, close) from 9:15, equal volume."""
    start = datetime.datetime.combine(DAY, datetime.time(9, 15))
    h, l, c = (list(x) for x in zip(*bars))
    return {"t": [start + datetime.timedelta(minutes=5 * k) for k in range(len(bars))],
            "o": c, "h": h, "l": l, "c": c, "v": [1000] * len(bars)}


FLAT = [(100.2, 99.8, 100)] * 4  # 9:15 to 9:35, VWAP 100
DEEP = (100, 97.9, 98)  # closes more than 1.5% under VWAP


class Entry(unittest.TestCase):
    def test_turn_after_a_deep_close(self):
        bars = FLAT + [DEEP, (98.4, 98, 98.2), (98.7, 98.1, 98.5)]
        got = meanrev.entry(series(*bars), DAY)
        self.assertEqual((got["at"], got["entry"], got["stop"]), ("09:50", 98.5, 97.9))
        self.assertTrue(99.3 < got["target"] < 99.7)  # VWAP at the entry bar
        # nothing after the entry bar changes it
        self.assertEqual(meanrev.entry(series(*(bars + [(120, 50, 60)])), DAY), got)

    def test_no_entry(self):
        turn = [(98.4, 98, 98.2), (98.7, 98.1, 98.5)]
        self.assertIsNone(meanrev.entry(series(*(FLAT + [(100, 99, 99)] + turn)), DAY))  # never deep enough
        self.assertIsNone(meanrev.entry(series(*(FLAT + [DEEP, (98.4, 98, 98.2)])), DAY))  # no turn yet
        # stop more than 2% away, then less than 0.3% away
        self.assertIsNone(meanrev.entry(series(*(FLAT + [(100, 96, 98)] + turn)), DAY))
        self.assertIsNone(meanrev.entry(series(*(FLAT + [(98.2, 97.9, 98), (98.14, 98, 98.14), (98.15, 98, 98.15)])),
                                        DAY))
        # the VWAP is nearer than the stop
        self.assertIsNone(meanrev.entry(series(*(FLAT + [DEEP, (99.4, 98, 99.3)])), DAY))

    def test_only_between_0945_and_1300(self):
        early = [DEEP, (100.2, 98, 98.5)]  # would enter at 9:35 or before
        self.assertIsNone(meanrev.entry(series(*(FLAT[:2] + early)), DAY))
        late = FLAT + [(100.2, 99.8, 100)] * 40 + [DEEP, (98.4, 98, 98.2), (98.7, 98.1, 98.5)]
        self.assertIsNone(meanrev.entry(series(*late), DAY))


if __name__ == "__main__":
    unittest.main()

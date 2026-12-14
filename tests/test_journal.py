import datetime
import unittest

from _load import load
from synth import DAY, rows

journal = load("trader-scanner", "journal")

ROW = {"symbol": "AAA", "entry": 100.0, "stop": 99.0, "target": 102.0}


def series(bars):
    cols = [list(x) for x in zip(*rows(DAY, bars))]
    s = dict(zip(("t", "o", "h", "l", "c", "v"), cols[:6]))
    s["t"] = [datetime.datetime.fromisoformat(t[:19]) for t in s["t"]]
    return s


class Journal(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(journal.outcome(ROW, [(101, 99.5, 101), (102.5, 101, 102)])["exit"], "target")
        self.assertEqual(journal.outcome(ROW, [(103, 98, 100)])["exit"], "stop")  # both: the stop counts
        flat = journal.outcome(ROW, [(101, 99.5, 100.5)])
        self.assertEqual((flat["exit"], flat["r"]), ("15:10 close", 0.5))

    def test_snapshot_missed_and_compare(self):
        rng = [(100, 101, 99, 100, 1000), (100, 102, 100, 101, 1000), (101, 101.5, 100, 101, 1000)]
        data = {"HIT": series(rng + [(101, 103, 101, 102.5, 3000), (102.5, 108, 102, 107, 1000)]),
                "LATE": series(rng + [(101, 101.5, 100, 101, 1000), (101, 106, 101, 105, 1000)])}
        good, every = journal.snapshot(data, DAY, "09:35", 500)
        self.assertEqual([r["symbol"] for r in good], ["HIT"])
        self.assertEqual(journal.missed(data, DAY, "09:35", good, every)[0]["why"], "no breakout yet at 09:35")
        self.assertEqual(journal.compare(data, DAY, "09:35", 500)[0]["trades"], 1)

    def test_week_adds_up(self):
        day = {"snapshots": {"10:15": {"top3_r": 1.0, "top3_net": 50.0, "picks": [{"r": 2.0}, {"r": -1.0}],
                                       "compare": [{"rules": "as now", "total_r": 1.0}]}},
               "missed": [{"why": "too far above the range"}]}
        text = journal.week([day, day])
        self.assertIn("| 10:15 | 2 | 4 | 2 | +2.00 | 100.00 |", text)
        self.assertIn("too far above the range: 2", text)


if __name__ == "__main__":
    unittest.main()

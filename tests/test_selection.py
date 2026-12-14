import datetime
import unittest

from _load import load

selection = load("trader-scanner", "selection")


class Selection(unittest.TestCase):
    def test_ranking_ends(self):
        rows = [({"gap": k}, k / 100.0) for k in range(40)]
        b = selection.day_buckets(rows, "gap")
        self.assertAlmostEqual(b["top3"], 0.38)
        self.assertAlmostEqual(b["bottom"], 0.045)

    def test_an_end_must_beat_costs_in_both_halves(self):
        day = {"top": 0.5, "bottom": -0.5, "top3": 0.5, "bottom3": 0.1, "all": 0.0}
        worth = selection.trades_worth(selection.summarise([day, dict(day, top3=0.1)]))
        self.assertEqual([w[:2] for w in worth], [("top", "buy"), ("bottom", "short")])

    def test_forward_move_starts_at_ten_and_stops_at_flat(self):
        day = datetime.date(2026, 12, 11)

        def session(d, last):
            t = [datetime.datetime.combine(d, datetime.time(9, 15)) + datetime.timedelta(minutes=5 * k)
                 for k in range(73)]  # to 15:15
            c = [100.0] * 9 + [last] * 62 + [999.0] * 2
            return {"t": t, "o": c, "h": [x + 1 for x in c], "l": [x - 1 for x in c], "c": c, "v": [100] * 73}

        days = {day - datetime.timedelta(k): session(day - datetime.timedelta(k), 100.0) for k in range(1, 11)}
        days[day] = session(day, 102.0)
        past = [{"c": [100.0], "h": [101.0], "l": [99.0]}] * 15
        row, forward = selection.features(days, past, day)
        self.assertAlmostEqual(forward, 2.0)
        self.assertAlmostEqual(row["rvol"], 1.0)


if __name__ == "__main__":
    unittest.main()

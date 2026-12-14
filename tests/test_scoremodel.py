import unittest

from _load import load

model = load("trader-scanner", "scoremodel")
KEYS = [k for _, k in model.selection.FEATURES]


class ScoreModel(unittest.TestCase):
    def test_solves_equations(self):
        x = model.solve([[4.0, 1.0], [1.0, 3.0]], [1.0, 2.0])
        self.assertAlmostEqual(x[0], 1 / 11.0)
        self.assertAlmostEqual(x[1], 7 / 11.0)

    def test_learns_only_from_earlier_days(self):
        def session(day, sign):
            return day, 1, [(str(k), dict.fromkeys(KEYS, float(k)), sign * k / 10.0) for k in range(40)]

        days = [session(d, 1) for d in range(model.WARMUP)]
        # the pattern turns over on the first scored day: its score must not know that yet
        scores, _ = model.walk_forward(days + [session(model.WARMUP, -1)], False)
        self.assertEqual(list(scores), [model.WARMUP])
        self.assertEqual(max(scores[model.WARMUP])[1], "39")


if __name__ == "__main__":
    unittest.main()

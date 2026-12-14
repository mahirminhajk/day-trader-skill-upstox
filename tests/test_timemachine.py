import contextlib
import io
import json
import os
import tempfile
import unittest

import synth
from _load import load

tm = load("trader-timemachine", "timemachine")

PLAN = ["--symbol", "ACME", "--side", "buy", "--date", "2026-12-11", "--entry", "103", "--stop", "100.5",
        "--target", "105.5", "--entry-time", "9:40 AM"]


class TimeMachine(unittest.TestCase):
    def run_once(self, tmp, f):
        out = os.path.join(tmp, "tm.json")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            code = tm.main(["run"] + PLAN + ["--offline", f, "--now", "2026-12-11 09:50", "--replays", "500",
                                             "--write", out])
        self.assertEqual(code, 0, err.getvalue())
        with open(out) as fh:
            return json.load(fh)

    def test_75_bar_sessions_and_repeatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = synth.write(tmp, "ACME", synth.history())
            a, b = self.run_once(tmp, f), self.run_once(tmp, f)
        self.assertEqual(a["mc"], b["mc"])
        mc = a["mc"]
        self.assertEqual((mc["pool_sessions"], mc["bars_left"], mc["until"], a["source"]), (30, 70, "15:30", "offline"))
        self.assertAlmostEqual(mc["p_target"] + mc["p_stop"] + mc["p_neither"], 1.0, places=3)

    def test_stops_round_to_the_tick(self):
        self.assertEqual(tm.cents_away(100.53, True, 0.05), 100.5)
        self.assertEqual(tm.cents_away(100.53, False, 0.1), 100.6)


if __name__ == "__main__":
    unittest.main()

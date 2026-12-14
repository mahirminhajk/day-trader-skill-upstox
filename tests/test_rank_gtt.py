import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

rank = load("trader-scanner", "rank")
gtt = load("trader-broker", "gtt")

HIT = {"symbol": "AAA", "or_high": 100.0, "or_low": 98.0}


def series(last, vol=(100, 100, 100)):
    c = [99.0, 100.2, last]
    return {"c": c, "h": [x + 0.1 for x in c], "l": [x - 0.1 for x in c], "v": list(vol)}


class Rank(unittest.TestCase):
    def test_the_rules(self):
        self.assertTrue(rank.judge(HIT, series(100.5), 1.0, 200)[0])
        for last in (99.9, 102.0):  # fell back, too stretched
            self.assertFalse(rank.judge(HIT, series(last), 1.0, 200)[0])
        self.assertFalse(rank.judge(HIT, series(100.5), 1.0, 1)[0])  # one share risks too much


class Completed(unittest.TestCase):
    def test_cuts_to_closed_bars_and_keeps_volume(self):
        import datetime
        from synth import BREAKOUT, DAY, rows
        cols = list(zip(*rows(DAY, BREAKOUT)))
        series = dict(zip(("t", "o", "h", "l", "c", "v"), (list(x) for x in cols[:6])))
        series["t"] = [datetime.datetime.fromisoformat(t[:19]) for t in series["t"]]
        cut = rank.completed(series, datetime.datetime(DAY.year, DAY.month, DAY.day, 9, 30))
        self.assertEqual((len(cut["c"]), cut["v"]), (3, [1000, 1000, 1000]))


class Gtt(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.sent = []
        order = {"symbol": "AAA", "side": "buy", "qty": "2", "take_profit_limit_price": "104",
                 "stop_loss_stop_price": "99"}
        body = {"quantity": 2, "rules": [{"strategy": s, "trigger_price": p} for s, p in
                                         (("ENTRY", 101.0), ("TARGET", 104.0), ("STOPLOSS", 99.0))]}
        self.saved = (gtt.prepare, gtt.live_price, gtt.send, sys.stdin)
        gtt.prepare = lambda a: (order, {"max_loss": 4.0}, body)
        gtt.live_price = lambda s: 101.0
        gtt.send = lambda b: self.sent.append(b) or {"gtt_order_ids": ["GTT-1"]}
        self.addCleanup(self.restore)

    def restore(self):
        gtt.prepare, gtt.live_price, gtt.send, sys.stdin = self.saved

    def run_gtt(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        args = ["--config", os.path.join(self.d, "c.json"), "--state", os.path.join(self.d, "s.json")]
        with redirect_stdout(out), redirect_stderr(err):
            code = gtt.main(args + list(extra))
        return code, out.getvalue(), err.getvalue()

    def test_refuses_without_a_terminal(self):
        sys.stdin = io.StringIO("BUY 2 AAA\n")
        code, _, err = self.run_gtt()
        self.assertEqual((code, self.sent), (1, []))
        self.assertIn("terminal", err)

    def test_dry_run_sends_nothing(self):
        code, text, _ = self.run_gtt("--dry-run")
        self.assertEqual((code, self.sent), (0, []))
        self.assertIn("nothing sent", text)


if __name__ == "__main__":
    unittest.main()

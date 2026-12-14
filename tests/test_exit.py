import contextlib
import io
import json
import os
import tempfile
import unittest
from decimal import Decimal

import synth
from _load import load

ex = load("trader-exit", "exit")


class Compute(unittest.TestCase):
    def test_prices_land_on_the_tick(self):
        c = ex.compute(103, "or_mid", None, "r", Decimal(2), 102, 99, tick=Decimal("0.05"))
        self.assertEqual((c["stop"], c["target"]), (Decimal("100.50"), Decimal("108.00")))
        c = ex.compute(1200.4, "price", Decimal("1194.83"), "r", Decimal(1), tick=Decimal("0.1"))
        self.assertEqual((c["stop"], c["target"]), (Decimal("1194.80"), Decimal("1206.00")))

    def test_a_stop_above_the_entry_is_refused(self):
        with self.assertRaises(ex.PlanError):
            ex.compute(100, "price", Decimal(101), "r", Decimal(2))


class Command(unittest.TestCase):
    def test_plan_with_an_atr_stop_and_the_default_flat_by(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = synth.write(tmp, "ACME", synth.rows(synth.DAY, synth.BREAKOUT))
            out = os.path.join(tmp, "plan.json")
            with contextlib.redirect_stdout(io.StringIO()) as text:
                code = ex.main(["plan", "--symbol", "ACME", "--entry", "103", "--stop", "atr:1", "--date", "2026-12-11",
                                "--time", "9:40 AM", "--entry-bar", "4", "--offline", f, "--now", "2026-12-11 09:45",
                                "--config", "none", "--write", out])
            with open(out) as fh:
                plan = json.load(fh)
        self.assertEqual((code, plan["flat_by"], plan["tick"]), (0, "15:10", 0.05))
        self.assertLess(plan["stop"], 103)
        self.assertIn("Rs 103.00", text.getvalue())


if __name__ == "__main__":
    unittest.main()

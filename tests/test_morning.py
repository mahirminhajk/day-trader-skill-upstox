import io
import os
import shutil
import tempfile
import unittest
import sys
from contextlib import redirect_stdout, redirect_stderr

from _load import load

morning = load("trader-broker", "morning")


class Morning(unittest.TestCase):
    def test_cash_is_shared_between_orders(self):
        c = morning.sizing_config({"max_position_pct": 75, "cash_buffer_pct": 10}, 3)
        self.assertEqual(c["max_position_pct"], 30.0)
        self.assertEqual(morning.sizing_config({"max_position_pct": 20}, 1)["max_position_pct"], 20.0)

    def test_only_todays_live_orders_can_be_sent_from_the_file(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        saved, morning.WORK = morning.WORK, d
        self.addCleanup(setattr, morning, "WORK", saved)
        with self.assertRaisesRegex(morning.MorningError, "nothing is saved"):
            morning.saved_orders("2026-12-15")
        for doc, why in (({"date": "2026-12-14"}, "from 2026-12-14"), ({"date": "2026-12-15", "replay": True}, "replay")):
            morning.ticket.write_json(os.path.join(d, "saved.json"), dict(doc, orders=[1]))
            with self.assertRaisesRegex(morning.MorningError, why):
                morning.saved_orders("2026-12-15")
        morning.ticket.write_json(os.path.join(d, "saved.json"), {"date": "2026-12-15", "orders": [1]})
        self.assertEqual(morning.saved_orders("2026-12-15"), [1])

    def test_it_will_not_send_without_a_terminal(self):
        saved, sys.stdin = sys.stdin, io.StringIO("BUY 3 ORDERS\n")
        self.addCleanup(setattr, sys, "stdin", saved)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = morning.main(["--config", "nope.json"])
        self.assertEqual(code, 1)
        self.assertIn("terminal", err.getvalue())


if __name__ == "__main__":
    unittest.main()

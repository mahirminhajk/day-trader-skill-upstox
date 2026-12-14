import contextlib
import io
import json
import os
import tempfile
import unittest

import synth
from _load import load

entry = load("trader-entry", "entry")


def run(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = entry.main(argv)
    return code, out.getvalue()


class Entry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = synth.write(self.tmp.name, "ACME", synth.rows(synth.DAY, synth.BREAKOUT))
        self.out = os.path.join(self.tmp.name, "entry.json")

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, now, *extra):
        code, _ = run(["check", "ACME", "--offline", self.file, "--now", now, "--write", self.out,
                       "--config", "none"] + list(extra))
        with open(self.out) as fh:
            return code, json.load(fh)

    def test_first_close_above_the_range_not_a_wick(self):
        code, doc = self.check("2026-12-11 09:40")
        self.assertEqual((code, doc["status"], doc["time"], doc["price"], doc["level"]),
                         (0, "triggered", "9:40 AM", 103, 102))
        self.assertEqual(doc["source"], "upstox")

    def test_waiting_before_the_trigger_bar_closes(self):
        code, doc = self.check("2026-12-11 09:39")
        self.assertEqual((code, doc["status"]), (1, "waiting"))

    def test_expired_at_the_cutoff(self):
        _, doc = self.check("2026-12-11 15:00", "--setup", "level", "--level", "200")
        self.assertEqual(doc["status"], "expired")

    def test_weekend(self):
        _, doc = self.check("2026-12-12 10:00")
        self.assertEqual(doc["status"], "no-data")

    def test_wrong_symbol_in_the_file(self):
        code, text = run(["check", "OTHER", "--offline", self.file, "--now", "2026-12-11 10:00"])
        self.assertEqual(code, 1)
        self.assertIn("holds ACME", text)


if __name__ == "__main__":
    unittest.main()

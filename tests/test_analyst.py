import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, FIX

facts = load("trader-analyst", "facts")
DIR = os.path.join(FIX, "trader-analyst")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = facts.main(argv)
    return code, out.getvalue(), err.getvalue()


class Facts(unittest.TestCase):
    def test_margins_and_growth(self):
        rep = facts.report("INFY", facts.fetch("INFY", False, DIR))
        q = rep["quarters"][0]
        self.assertEqual((q["period"], q["operating_margin"], q["net_margin"], q["revenue_growth"]),
                         ("Sep 2026", 20.0, 10.0, 10.0))
        self.assertIsNone(rep["quarters"][-1]["revenue_growth"])
        self.assertEqual(rep["ratios"]["P/E"], ("15.88", "20.1"))

    def test_text_and_metrics_file(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "metrics.json")
        code, text, _ = run(["infy", "--offline", DIR, "--metrics", path])
        self.assertEqual(code, 0)
        self.assertIn("promoters", text)
        with open(path) as fh:
            row = json.load(fh)["companies"][0]
        self.assertEqual((row["ticker"], row["net_margin"], row["pe"]), ("INFY", 10.0, "15.88"))

    def test_unknown_share_fails_cleanly(self):
        code, _, err = run(["NOPE", "--offline", DIR])
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()

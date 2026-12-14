import io
import json
import os
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, FIX

flows = load("trader-fiidii", "flows")
DIR = os.path.join(FIX, "trader-fiidii")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = flows.main(argv)
    return code, out.getvalue(), err.getvalue()


class Flows(unittest.TestCase):
    def test_net_long_share_and_totals(self):
        code, text, _ = run(["--offline", DIR, "--json"])
        self.assertEqual(code, 0)
        doc = json.loads(text)
        first = doc["rows"][0]
        self.assertEqual((first["fii_net"], first["dii_net"], first["fii_long_pct"]), (10, -30, 25.0))
        self.assertEqual(doc["totals"]["5"], {"fii_net": 50, "dii_net": -150})
        self.assertNotIn("10", doc["totals"])

    def test_table_and_missing_files(self):
        code, text, _ = run(["--offline", DIR, "--days", "2"])
        self.assertIn("Rs crore", text)
        self.assertIn("last 5", text)
        code, _, err = run(["--offline", "/nonexistent"])
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()

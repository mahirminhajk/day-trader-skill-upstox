import io
import os
import shutil
import tempfile
import unittest
import datetime
from contextlib import redirect_stdout, redirect_stderr

from _load import load, FIX

news = load("trader-news", "news")
DIR = os.path.join(FIX, "trader-news")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = news.main(argv)
    return code, out.getvalue(), err.getvalue()


class News(unittest.TestCase):
    def test_one_item_per_link_newest_first(self):
        data = news.read_json(os.path.join(DIR, "news.json"))
        items = news.merge(data, {}, 1791200000000)
        self.assertEqual([i["symbols"] for i in items], [["INFY", "TCS"], ["INFY"]])
        self.assertIn("analyst", items[0]["tags"])
        self.assertIn("results", items[1]["tags"])
        self.assertEqual(len(news.merge(data, {}, 1791103600000, hours=2)), 1)

    def test_an_item_shows_once(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        args = ["--tickers", "INFY", "--offline", DIR, "--state", os.path.join(d, "s.json")]
        code, text, _ = run(args)
        self.assertEqual(code, 0)
        self.assertIn("+3.00% today  MOVING", text)
        code, text, _ = run(args)
        self.assertEqual(code, 1)
        self.assertIn("Nothing new", text)

    def test_only_close_corporate_actions(self):
        rows = [{"name": "Dividend", "expiry_date": "17 Dec 2026", "amount": 5},
                {"name": "Split", "expiry_date": "01 Feb 2027"}, {"name": "Bonus", "expiry_date": "01 Dec 2026"}]
        got = news.near_actions(rows, datetime.date(2026, 12, 14))
        self.assertEqual([(r["name"], r["date"]) for r in got], [("Dividend", "2026-12-17")])

    def test_no_move_without_numbers(self):
        self.assertIsNone(news.move(None))
        self.assertIsNone(news.move({"last_price": 10}))


if __name__ == "__main__":
    unittest.main()

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

alerts = load("trader-alerts", "alerts")

QDIR = os.path.join(FIX, "trader-alerts")
PLAN = {"symbol": "INFY", "stop": 1194.8, "target": 1211.6, "stop_label": "opening-range midpoint",
        "target_label": "2R (two times the risk)", "flat_by": "15:10", "date": "2026-10-19"}
HOLIDAY = {"2026-11-24": "Gurunanak Jayanti"}


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = alerts.main(argv)
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        saved = alerts.load_calendar
        alerts.load_calendar = lambda: alerts.HOLIDAYS.update(HOLIDAY)
        alerts.HOLIDAYS.update(HOLIDAY)
        self.addCleanup(setattr, alerts, "load_calendar", saved)
        self.addCleanup(alerts.HOLIDAYS.clear)

    def at(self, text, rules, state=None, quotes=None):
        now = alerts.parse_now(text)
        quotes = self.q if quotes is None else quotes
        return alerts.evaluate(rules, quotes, alerts.market_status(now), state or {}, now)


class Calendar(Base):
    def test_nse_session(self):
        status = lambda t: alerts.market_status(alerts.parse_now(t))
        self.assertTrue(status("2026-10-19 09:15")["open"])
        self.assertFalse(status("2026-10-19 09:14")["open"])
        after = status("2026-10-19 15:30")
        self.assertEqual((after["open"], after["next_open"]), (False, "2026-10-20 09:15"))
        self.assertEqual(status("2026-10-17 10:00")["reason"], "weekend")
        off = status("2026-11-24 10:00")
        self.assertEqual((off["open"], off["next_open"]), (False, "2026-11-25 09:15"))
        self.assertIn("Gurunanak", off["reason"])

    def test_clock_exit_codes(self):
        self.assertEqual(run(["clock", "--now", "2026-10-19 10:15"])[0], 0)
        code, text, _ = run(["clock", "--now", "2026-11-24 10:00"])
        self.assertEqual(code, 1)
        self.assertIn("NSE closed", text)


class Quotes(Base):
    def test_offline_quotes_and_errors(self):
        q, errors = alerts.get_quotes(["infy", "NOPE"], QDIR)
        self.assertEqual((q["INFY"]["price"], q["INFY"]["prev_close"]), (1203.5, 1191.0))
        self.assertEqual(len(errors), 1)

    def test_quote_write_merges(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        prices = os.path.join(d, "prices.json")
        for sym in ("INFY", "TCS"):
            self.assertEqual(run(["quote", sym, "--offline", QDIR, "--write", prices])[0], 0)
        with open(prices) as fh:
            doc = json.load(fh)
        self.assertEqual(doc["prices"], {"INFY": 1203.5, "TCS": 3400.0})
        self.assertEqual(doc["detail"]["INFY"]["time"], "2026-10-19T05:22:13Z")


class Rules(Base):
    def setUp(self):
        super().setUp()
        self.q, _ = alerts.get_quotes(["INFY", "TCS"], QDIR)

    def test_a_target_rings_once_and_a_stop_rearms(self):
        rules = [{"id": "t", "symbol": "INFY", "type": "above", "price": 1200}]
        rings, st = self.at("2026-10-19 10:00", rules)
        self.assertIn("INFY is Rs 1203.50: at or above your alert level Rs 1200", rings[0]["message"])
        self.assertEqual(self.at("2026-10-19 10:01", rules, st)[0], [])
        stop = [{"id": "s", "symbol": "TCS", "type": "stop", "price": 3410, "rearm": True}]
        rings, st = self.at("2026-10-19 10:00", stop)
        self.q["TCS"]["price"] = 3420.0
        _, st = self.at("2026-10-19 10:01", stop, st)
        self.assertNotIn("s", st["rung"])

    def test_pct_move_from_previous_close(self):
        rule = [{"id": "m", "symbol": "TCS", "type": "pct_move", "pct": 1, "direction": "down"}]
        rings, st = self.at("2026-10-19 10:00", rule)
        self.assertIn("-1.16%", rings[0]["message"])
        self.assertEqual(self.at("2026-10-19 11:00", rule, st)[0], [])

    def test_the_plan_gives_stop_target_and_flat_by(self):
        rules = alerts.rules_from_plan(PLAN)
        self.assertEqual([r["id"] for r in rules], ["infy-plan-stop", "infy-plan-target", "infy-flat-by"])
        self.assertEqual(self.at("2026-10-19 15:09", rules)[0], [])
        rings, st = self.at("2026-10-19 15:10", rules)
        self.assertIn("Flat by close: it is 15:10 India", rings[0]["message"])
        self.assertIn("flatten --symbol INFY", rings[0]["message"])
        self.assertEqual(self.at("2026-10-20 15:11", rules, st)[0], [])

    def test_no_time_alert_on_a_holiday_or_weekend(self):
        rule = [{"id": "f", "type": "time", "at": "15:10"}]
        self.assertEqual(self.at("2026-11-24 15:11", rule)[0], [])
        self.assertEqual(self.at("2026-10-17 15:11", rule)[0], [])

    def test_the_example_rules_are_valid(self):
        with open(os.path.join(ROOT, "trader-alerts", "alerts.example.json")) as fh:
            rules = json.load(fh)["rules"]
        for r in rules:
            alerts.validate(r)
        self.assertEqual(rules[1:4], alerts.rules_from_plan(PLAN))

    def test_bad_rules(self):
        for rule in ({"id": "x", "type": "moon"}, {"id": "x", "type": "above", "symbol": "INFY"},
                     {"id": "x", "type": "time", "at": "4pm"}):
            with self.assertRaises(alerts.AlertError):
                self.at("2026-10-19 10:00", [rule])
        with self.assertRaises(alerts.AlertError):
            alerts.rules_from_plan({"symbol": "INFY", "stop": 1})


class Cli(Base):
    def setUp(self):
        super().setUp()
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.rules = os.path.join(self.d, "alerts.json")
        self.state = os.path.join(self.d, "state.json")
        self.plan = os.path.join(self.d, "plan.json")
        with open(self.plan, "w") as fh:
            json.dump(PLAN, fh)

    def check(self, now):
        return run(["check", "--rules", self.rules, "--state", self.state, "--offline", QDIR, "--now", now,
                    "--prices-out", os.path.join(self.d, "prices.json")])

    def test_from_plan_check_list_reset(self):
        code, text, _ = run(["add", "--from-plan", "--plan", self.plan, "--rules", self.rules,
                             "--state", self.state, "--config", os.path.join(self.d, "none")])
        self.assertEqual(code, 0)
        self.assertEqual(self.check("2026-10-19 10:00")[0], 1)
        code, text, _ = self.check("2026-10-19 15:10")
        self.assertEqual(code, 0)
        self.assertIn("ALERT Flat by close", text)
        self.assertIn("rang", run(["list", "--rules", self.rules, "--state", self.state])[1])
        self.assertEqual(run(["reset", "infy-flat-by", "--state", self.state])[0], 0)
        self.assertEqual(run(["reset", "infy-flat-by", "--state", self.state])[0], 1)

    def test_check_without_rules(self):
        code, _, err = self.check("2026-10-19 10:00")
        self.assertEqual(code, 1)
        self.assertIn("no rules", err)


if __name__ == "__main__":
    unittest.main()

import csv
import dataclasses
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

from cfd import whitebox
from cfd.api import build_range
from cfd.assistant import build_facts
from cfd.config import load_cycle_rules
from cfd.contract import USER_DAY_COLUMNS, load_user_days
from cfd.server import MAX_LLM_RANGE_DAYS, State, make_handler, range_payload

ROOT = Path(__file__).resolve().parent.parent


def sample_csv() -> Path:
    """3 days. 'bad' is abnormal on 8 and 9 Dec (500 excess each); 'once' only on 10 Dec (100 excess)."""
    p = Path(tempfile.mkdtemp()) / "d.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(USER_DAY_COLUMNS)
        for d, bad, once in [("2026-12-08", 900, 400), ("2026-12-09", 900, 400), ("2026-12-10", 400, 500)]:
            w.writerow([d, "ok", "ALL", 1, 5, 400, 400, 1, 3])
            w.writerow([d, "bad", "ALL", 1, 5, bad, bad, 1, 3])
            w.writerow([d, "once", "ALL", 1, 5, once, once, 1, 3])
    return p


class BuildRangeTests(unittest.TestCase):
    def setUp(self):
        self.rules = load_cycle_rules(ROOT / "config" / "cycle_rules.csv")
        self.days = load_user_days(sample_csv())
        self.cases = whitebox.evaluate_all(self.days, self.rules)

    def cases_for(self, day):
        return [c for c in self.cases if c.grass_date == day]

    def rng(self, a, b):
        return build_range(a, b, self.days, self.cases_for, self.rules)

    def test_totals_count_users_once_and_sum_coins(self):
        p = self.rng(date(2026, 12, 8), date(2026, 12, 10))
        self.assertEqual(p["kpis"]["abnormal_users"], 2)        # bad + once, not 3 user-days
        self.assertEqual(p["kpis"]["abnormal_coins"], 500 + 500 + 100)
        self.assertEqual(p["kpis"]["active_earners"], 3)        # unique users who claimed
        self.assertEqual(len(p["rows"]), 3)                     # rows are user-days
        self.assertEqual(p["range"], {"start": "2026-12-08", "end": "2026-12-10", "days": 3})
        self.assertEqual(p["date"], "2026-12-10")

    def test_rows_carry_dates_and_replay_order_is_by_date(self):
        p = self.rng(date(2026, 12, 8), date(2026, 12, 10))
        rows = sorted(p["rows"], key=lambda r: r["seq"])
        self.assertEqual([(r["date"], r["user"]) for r in rows],
                         [("2026-12-08", "bad"), ("2026-12-09", "bad"), ("2026-12-10", "once")])
        self.assertEqual([r["seq"] for r in rows], [0, 1, 2])

    def test_single_day_range_matches_that_day(self):
        p = self.rng(date(2026, 12, 9), date(2026, 12, 9))
        self.assertEqual((p["kpis"]["abnormal_users"], p["kpis"]["abnormal_coins"]), (1, 500))

    def test_bounds_are_inclusive_and_empty_or_reversed_ranges_fail(self):
        self.assertEqual(self.rng(date(2026, 12, 9), date(2026, 12, 10))["kpis"]["abnormal_coins"], 600)
        with self.assertRaises(ValueError):
            self.rng(date(2026, 12, 10), date(2026, 12, 8))
        with self.assertRaises(ValueError):
            self.rng(date(2027, 1, 1), date(2027, 1, 5))

    def test_coin_scale_applies_to_the_sum(self):
        p = build_range(date(2026, 12, 8), date(2026, 12, 9), self.days, self.cases_for, self.rules, coin_scale=10)
        self.assertEqual(p["kpis"]["abnormal_coins"], 10000)

    def test_chat_facts_describe_a_period_and_find_the_row_by_date(self):
        p = self.rng(date(2026, 12, 8), date(2026, 12, 10))
        f = build_facts("row", "User bad", "bad", p, row_date="2026-12-09")
        self.assertEqual(f["selected_user"]["date"], "2026-12-09")
        self.assertIn("2026-12-08 to 2026-12-10", f["period"])
        self.assertNotIn("date", f)


class RangeEndpointTests(unittest.TestCase):
    def start(self):
        state = State(sample_csv(), ROOT / "config" / "cycle_rules.csv")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return state, f"http://127.0.0.1:{srv.server_address[1]}"

    def get(self, base, query):
        try:
            with urllib.request.urlopen(f"{base}/api/range?{query}") as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_range_endpoint_and_errors(self):
        _, base = self.start()
        code, body = self.get(base, "start=2026-12-08&end=2026-12-10")
        self.assertEqual((code, body["kpis"]["abnormal_users"], body["kpis"]["abnormal_coins"]), (200, 2, 1100))
        self.assertEqual(self.get(base, "start=nope&end=2026-12-10")[0], 400)
        self.assertEqual(self.get(base, "start=2026-12-10&end=2026-12-08")[0], 400)
        self.assertEqual(self.get(base, "start=2030-01-01&end=2030-01-02")[0], 400)

    def test_long_range_skips_the_ai_blackbox_and_says_so(self):
        state, _ = self.start()

        class Lazy:  # stands in for the LLM blackbox: it has detect_day, so it runs once per date
            calls = 0

            def detect_day(self, day, user_days):
                Lazy.calls += 1
                return []

        state.detector = Lazy()
        short = range_payload(state, date(2026, 12, 8), date(2026, 12, 10))  # 3 days: the blackbox runs
        self.assertEqual((Lazy.calls, short["blackbox_error"]), (3, None))
        Lazy.calls = 0
        first = state.user_days[0]
        base = date(2026, 12, 1)
        state.user_days = [dataclasses.replace(first, grass_date=base + timedelta(days=i))
                           for i in range(MAX_LLM_RANGE_DAYS + 1)]
        state.cases = []  # the cases belonged to the replaced days
        p = range_payload(state, base, base + timedelta(days=MAX_LLM_RANGE_DAYS))
        self.assertEqual(Lazy.calls, 0)  # no API calls for a long range
        self.assertIn(f"over {MAX_LLM_RANGE_DAYS} days", p["blackbox_error"])
        self.assertEqual(p["range"]["days"], MAX_LLM_RANGE_DAYS + 1)  # the totals still come back

if __name__ == "__main__":
    unittest.main()

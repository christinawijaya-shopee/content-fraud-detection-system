"""LLM blackbox tests. Every test uses a fake transport: nothing here can reach the real API,
even though a real key may exist in .env."""
import csv
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from cfd import server, whitebox
from cfd.api import build_day
from cfd.config import load_cycle_rules
from cfd.contract import USER_DAY_COLUMNS, UserDay
from cfd.llm_blackbox import BlackboxError, LLMBlackbox

ROOT = Path(__file__).resolve().parent.parent
RS = load_cycle_rules(ROOT / "config" / "cycle_rules.csv")
D = date(2026, 12, 8)


def ud(uid, cycle=1, stay=5.0, coins=400, wcount=1, day=D, scroll=0):
    return UserDay(day, uid, "ALL", cycle, stay, coins, coins, wcount, scroll)


def reply(flags):
    return {"choices": [{"message": {"content": json.dumps({"flags": flags})}}], "usage": {"total_tokens": 100}}


def flag(row, conf=0.9, text="coins are far above the day's typical"):
    return {"row": row, "confidence": conf,
            "reasons": [{"feature": "claim_vs_allowed", "value": "1.0", "typical": "0.4", "text": text}]}


class FakeTransport:
    def __init__(self, answer=None):
        self.payloads = []
        self.answer = answer or (lambda payload: reply([]))

    def __call__(self, payload):
        self.payloads.append(payload)
        return self.answer(payload)

    def rows_sent(self):
        out = []
        for p in self.payloads:
            out += json.loads(p["messages"][1]["content"])["rows"]
        return out


def bb(transport, **kw):
    kw.setdefault("cache_dir", None)
    return LLMBlackbox(RS, transport=transport, **kw)


class PreparationTests(unittest.TestCase):
    def test_only_clean_claimers_are_sent_and_no_user_id_leaves(self):
        days = [ud("secret_user_1"), ud("secret_user_2", coins=900),  # 900 > 400 allowed: whitebox flags it
                ud("secret_user_3", coins=0, stay=1.0, cycle=0, wcount=0)]  # no claim
        t = FakeTransport()
        bb(t).detect_day(D, days)
        rows = t.rows_sent()
        self.assertEqual(len(rows), 1)  # only the clean claimer
        blob = json.dumps(t.payloads)
        self.assertNotIn("secret_user", blob)
        self.assertEqual(rows[0]["row"], "r1")

    def test_history_counts_prior_rule_flags(self):
        yday = D - timedelta(days=1)
        days = [ud("a", day=yday, coins=900), ud("a", day=D - timedelta(days=2)), ud("a")]
        t = FakeTransport()
        bb(t).detect_day(D, days)
        row = t.rows_sent()[0]
        self.assertEqual((row["prior_flag_days_7d"], row["prior_claim_days_7d"]), (1, 2))

    def test_day_typical_is_included(self):
        t = FakeTransport()
        bb(t).detect_day(D, [ud("a"), ud("b")])
        typical = json.loads(t.payloads[0]["messages"][1]["content"])["day_typical"]
        self.assertEqual(typical["claimers"], 2)

    def test_scroll_only_sent_when_data_has_it(self):
        t = FakeTransport()
        bb(t).detect_day(D, [ud("a"), ud("b")])
        self.assertNotIn("scroll_depth", t.rows_sent()[0])
        t2 = FakeTransport()
        bb(t2).detect_day(D, [ud("a", scroll=3), ud("b")])
        self.assertIn("scroll_depth", t2.rows_sent()[0])

    def test_kb_and_cycle_table_are_in_the_system_prompt(self):
        t = FakeTransport()
        bb(t, kb_text="KB-MARKER-123").detect_day(D, [ud("a")])
        system = t.payloads[0]["messages"][0]["content"]
        self.assertIn("KB-MARKET-123".replace("MARKET", "MARKER"), system)
        self.assertIn("cycle 2: 20 cumulative minutes, 50,000 coins", system)


class ResultTests(unittest.TestCase):
    def test_valid_flag_becomes_a_blackbox_case_with_reasons(self):
        days = [ud("a"), ud("b"), ud("c")]
        t = FakeTransport(lambda p: reply([flag("r2")]))
        cases = bb(t).detect_day(D, days)
        self.assertEqual([c.user_id for c in cases], ["b"])
        c = cases[0]
        self.assertEqual(c.source, "blackbox")
        self.assertTrue(c.detail.startswith("confidence 0.9:"))
        self.assertEqual(json.loads(c.reasons)[0]["feature"], "claim_vs_allowed")
        self.assertEqual(c.abnormal_coins, round(c.coins_claimed * 0.9))  # estimate = claimed x confidence

    def test_low_confidence_unknown_row_and_malformed_are_dropped(self):
        def answer(p):
            return reply([flag("r1", conf=0.5), flag("r99"), {"row": "r2"}, {"row": "r3", "confidence": "x", "reasons": []},
                          {"row": "r1", "confidence": 0.95, "reasons": []}, flag("r3")])
        cases = bb(FakeTransport(answer)).detect_day(D, [ud("a"), ud("b"), ud("c")])
        self.assertEqual([c.user_id for c in cases], ["c"])

    def test_reason_text_is_cleaned_and_capped(self):
        t = FakeTransport(lambda p: reply([flag("r1", text="x" * 500 + "\n‮ evil")]))
        reasons = json.loads(bb(t).detect_day(D, [ud("a")])[0].reasons)
        self.assertLessEqual(len(reasons[0]["text"]), 240)
        self.assertNotIn("\n", reasons[0]["text"])

    def test_batches_map_rows_back_to_the_right_users(self):
        days = [ud(f"u{i}") for i in range(5)]
        t = FakeTransport(lambda p: reply([flag("r4"), flag("r5")]))
        cases = bb(t, batch_size=2).detect_day(D, days)
        self.assertEqual(len(t.payloads), 3)
        self.assertEqual(sorted(c.user_id for c in cases), ["u3", "u4"])

    def test_row_ids_from_another_batch_are_rejected(self):
        # the model answers r1 in the second batch, which was not sent there
        days = [ud(f"u{i}") for i in range(4)]
        def answer(p):
            rows = json.loads(p["messages"][1]["content"])["rows"]
            return reply([flag("r1")]) if rows[0]["row"] == "r3" else reply([])
        self.assertEqual(bb(FakeTransport(answer), batch_size=2).detect_day(D, days), [])


class FailureAndCacheTests(unittest.TestCase):
    def test_failures_raise_and_are_not_cached(self):
        d = Path(tempfile.mkdtemp())
        def boom(p):
            raise BlackboxError("down")
        with self.assertRaises(BlackboxError):
            LLMBlackbox(RS, transport=boom, cache_dir=d).detect_day(D, [ud("a")])
        self.assertEqual(list(d.iterdir()), [])

    def test_unusable_output_raises(self):
        t = FakeTransport(lambda p: {"choices": [{"message": {"content": "not json"}}]})
        with self.assertRaises(BlackboxError):
            bb(t).detect_day(D, [ud("a")])

    def test_second_run_is_served_from_cache_and_data_change_busts_it(self):
        d = Path(tempfile.mkdtemp())
        t = FakeTransport(lambda p: reply([flag("r1")]))
        box = LLMBlackbox(RS, transport=t, cache_dir=d)
        first = box.detect_day(D, [ud("a"), ud("b")])
        self.assertEqual(len(t.payloads), 1)
        again = box.detect_day(D, [ud("a"), ud("b")])
        self.assertEqual(len(t.payloads), 1)  # no new call
        self.assertEqual([c.user_id for c in first], [c.user_id for c in again])
        box.detect_day(D, [ud("a"), ud("b", coins=300)])
        self.assertEqual(len(t.payloads), 2)  # different data, new call

    def test_call_limit_stops_runaway_cost(self):
        t = FakeTransport()
        with self.assertRaises(BlackboxError):
            bb(t, batch_size=1, max_calls=2).detect_day(D, [ud(f"u{i}") for i in range(4)])

    def test_missing_api_key_is_a_clear_error(self):
        with mock.patch("cfd.llm_blackbox.seatalk.load_env", return_value={}):
            with self.assertRaises(BlackboxError):
                LLMBlackbox.from_env(RS)

    def test_error_messages_never_contain_a_key(self):
        from cfd.llm_blackbox import _scrub
        self.assertNotIn("sk-proj-abcdef123456", _scrub("bad key sk-proj-abcdef123456 provided"))


class DashboardIntegrationTests(unittest.TestCase):
    def make_state(self, transport):
        p = Path(tempfile.mkdtemp()) / "u.csv"
        with open(p, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(USER_DAY_COLUMNS)
            w.writerow(["2026-12-08", "ok", "ALL", 1, 5, 400, 400, 1, 3])
            w.writerow(["2026-12-08", "sus", "ALL", 1, 5, 400, 400, 1, 3])
        state = server.State(p, ROOT / "config" / "cycle_rules.csv", "none")  # never builds the real LLM client
        state.detector = bb(transport)
        return state

    def test_lazy_per_date_and_memoised(self):
        t = FakeTransport(lambda p: reply([flag("r2")]))
        state = self.make_state(t)
        cases, err = state.cases_for_day(D)
        self.assertIsNone(err)
        self.assertEqual([c.user_id for c in cases], ["sus"])
        state.cases_for_day(D)
        self.assertEqual(len(t.payloads), 1)

    def test_blackbox_failure_falls_back_to_rules_and_retries_next_time(self):
        calls = []
        def boom(p):
            calls.append(1)
            raise BlackboxError("down")
        state = self.make_state(boom)
        cases, err = state.cases_for_day(D)
        self.assertEqual((cases, err), ([], "down"))
        state.cases_for_day(D)
        self.assertEqual(len(calls), 2)  # not remembered as success

    def test_dashboard_row_shows_ml_badge_and_confidence(self):
        t = FakeTransport(lambda p: reply([flag("r2")]))
        state = self.make_state(t)
        cases, _ = state.cases_for_day(D)
        row = build_day(D, state.user_days, cases, state.ruleset)["rows"][0]
        self.assertEqual(row["rules"], ["ML"])
        self.assertIn("Model confidence 0.9", row["why"][0]["text"])
        self.assertIn("far above", row["why"][1]["text"])


if __name__ == "__main__":
    unittest.main()

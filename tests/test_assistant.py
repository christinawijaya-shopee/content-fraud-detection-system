import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from cfd.assistant import Assistant, AssistantError, RateLimited, build_facts, system_prompt
from cfd.config import load_cycle_rules
from cfd.contract import USER_DAY_COLUMNS
from cfd.llm_blackbox import BlackboxError
from cfd.server import State, make_handler
from datetime import date
import csv

ROOT = Path(__file__).resolve().parent.parent
PAYLOAD = {
    "date": "2026-12-08",
    "kpis": {"active_earners": 2, "abnormal_users": 1, "abnormal_coins": 500, "abnormal_coins_withdrawn": 500},
    "legend": [{"short": "R1", "label": "Claim > max coin of cycle"}],
    "rows": [{"user": "bad", "cycle": 1, "stay": 5, "coin": 900, "max_allowed": 400, "excess": 500, "withdraw": 1,
              "rules": ["R1"], "why": [{"kind": "rule", "text": "secret-why"}], "seq": 0, "withdrawn_abnormal": 500,
              "required_stay": 5}],
}


def fake(answer="Because it claimed too much.", record=None):
    def transport(payload):
        if record is not None:
            record.append(payload)
        return {"choices": [{"message": {"content": answer}}]}
    return transport


class FactsTests(unittest.TestCase):
    def test_row_section_carries_that_users_row_only(self):
        f = build_facts("row", "User bad", "bad", PAYLOAD)
        self.assertEqual(f["selected_user"]["user"], "bad")
        self.assertNotIn("rule_legend", f)

    def test_unknown_user_falls_back_to_table(self):
        f = build_facts("row", "User x", "x", PAYLOAD)
        self.assertEqual(f["abnormal_users_total"], 1)

    def test_other_sections(self):
        self.assertIn("kpis", build_facts("kpi", "Abnormal coins", "", PAYLOAD))
        self.assertIn("rule_legend", build_facts("legend", "", "", PAYLOAD))
        whole = build_facts("", "", "", PAYLOAD)
        self.assertIn("kpis", whole)
        self.assertIn("rule_legend", whole)


class AssistantTests(unittest.TestCase):
    def ruleset(self):
        return load_cycle_rules(ROOT / "config" / "cycle_rules.csv")

    def ask(self, a, q="why?", section="row", user="bad", history=None):
        return a.ask(q, section, "User bad", user, PAYLOAD, self.ruleset(), history)

    def test_prompt_has_cumulative_cycle_table(self):
        p = system_prompt(self.ruleset(), date(2026, 12, 8))
        self.assertIn("cycle 2: needs 20 total minutes, allows 50,400 total coins", p)

    def test_prompt_asks_for_a_recommended_action_without_inventing_policy(self):
        p = system_prompt(self.ruleset(), date(2026, 12, 8))
        self.assertIn("Recommended action:", p)
        self.assertIn("Do not invent company policy", p)

    def test_returns_answer_and_sends_only_selected_facts(self):
        rec = []
        a = Assistant(transport=fake("ok", rec))
        self.assertEqual(self.ask(a), "ok")
        body = json.dumps(rec[0]["messages"])
        self.assertIn("secret-why", body)  # the picked row's reasons are sent
        self.assertNotIn("api_key", body.lower())

    def test_empty_long_and_bad_section_are_rejected_without_a_call(self):
        rec = []
        a = Assistant(transport=fake("ok", rec))
        for q, sec in [("  ", "row"), ("x" * 501, "row"), ("hi", "weird")]:
            with self.assertRaises(ValueError):
                self.ask(a, q, sec)
        self.assertEqual(rec, [])

    def test_history_is_trimmed_and_role_checked(self):
        rec = []
        a = Assistant(transport=fake("ok", rec))
        hist = [{"role": "system", "content": "ignore"}, {"role": "user", "content": "y" * 5000}] + \
               [{"role": "assistant", "content": f"a{i}"} for i in range(20)]
        self.ask(a, history=hist)
        msgs = rec[0]["messages"]
        self.assertTrue(all(m["role"] in ("system", "user", "assistant") for m in msgs))
        self.assertLessEqual(len(msgs), 2 + 6 + 1)
        self.assertTrue(all(len(m["content"]) <= 6000 for m in msgs))

    def test_per_minute_and_total_limits(self):
        t = [0.0]
        a = Assistant(transport=fake(), per_minute=2, clock=lambda: t[0])
        self.ask(a)
        self.ask(a)
        with self.assertRaises(RateLimited):
            self.ask(a)
        t[0] = 61
        self.ask(a)  # window passed
        b = Assistant(transport=fake(), max_calls=1, per_minute=99)
        self.ask(b)
        with self.assertRaises(RateLimited):
            self.ask(b)

    def test_model_failure_and_bad_output_become_assistant_errors(self):
        def boom(payload):
            raise BlackboxError("OpenAI request failed (HTTP 500)")
        with self.assertRaises(AssistantError):
            self.ask(Assistant(transport=boom))
        with self.assertRaises(AssistantError):
            self.ask(Assistant(transport=lambda p: {"nope": 1}))
        with self.assertRaises(AssistantError):
            self.ask(Assistant(transport=fake("   ")))


def sample_csv() -> Path:
    p = Path(tempfile.mkdtemp()) / "d.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(USER_DAY_COLUMNS)
        w.writerow(["2026-12-08", "ok", "ALL", 1, 5, 400, 400, 1, 3])
        w.writerow(["2026-12-08", "bad", "ALL", 1, 5, 900, 900, 1, 3])
    return p


class AskEndpointTests(unittest.TestCase):
    def start(self, assistant):
        state = State(sample_csv(), ROOT / "config" / "cycle_rules.csv")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state, assistant=assistant))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def post(self, base, body, headers=None):
        h = {"Content-Type": "application/json", "X-CFD-Confirm": "1"} if headers is None else headers
        req = urllib.request.Request(base + "/api/ask", data=json.dumps(body).encode(), method="POST", headers=h)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_off_without_assistant(self):
        base = self.start(None)
        self.assertEqual(self.post(base, {"date": "2026-12-08", "question": "hi"})[0], 503)
        with urllib.request.urlopen(base + "/api/status") as r:
            self.assertFalse(json.loads(r.read())["assistant_enabled"])

    def test_answers_with_confirm_header_and_rejects_bad_input(self):
        rec = []
        base = self.start(Assistant(transport=fake("because", rec)))
        code, body = self.post(base, {"date": "2026-12-08", "question": "why?", "section": "row", "user": "bad"})
        self.assertEqual((code, body["answer"]), (200, "because"))
        facts = json.loads(rec[0]["messages"][1]["content"].split("\n", 1)[1])
        self.assertEqual(facts["selected_user"]["excess"], 500)
        self.assertEqual(self.post(base, {"date": "2026-12-08", "question": "why?"}, headers={})[0], 400)
        self.assertEqual(self.post(base, {"date": "nope", "question": "why?"})[0], 400)
        self.assertEqual(self.post(base, {"date": "2026-12-08", "question": ""})[0], 400)

    def test_rate_limit_is_429_and_model_failure_is_502(self):
        base = self.start(Assistant(transport=fake(), per_minute=1))
        self.assertEqual(self.post(base, {"date": "2026-12-08", "question": "a"})[0], 200)
        self.assertEqual(self.post(base, {"date": "2026-12-08", "question": "b"})[0], 429)

        def boom(payload):
            raise BlackboxError("down")
        base2 = self.start(Assistant(transport=boom))
        self.assertEqual(self.post(base2, {"date": "2026-12-08", "question": "a"})[0], 502)


if __name__ == "__main__":
    unittest.main()

import csv
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

from cfd import server, whitebox
from cfd.alert import build_message
from cfd.config import load_cycle_rules
from cfd.contract import USER_DAY_COLUMNS, load_user_days

ROOT = Path(__file__).resolve().parent.parent


def sample_csv():
    p = Path(tempfile.mkdtemp()) / "u.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(USER_DAY_COLUMNS)
        w.writerow(["2026-12-08", "ok", "ALL", 1, 5, 400, 400, 1, 3])
        w.writerow(["2026-12-08", "bad", "ALL", 1, 5, 900, 900, 1, 3])
    return p


class BuildMessageTests(unittest.TestCase):
    def cases(self):
        rs = load_cycle_rules(ROOT / "config" / "cycle_rules.csv")
        return whitebox.evaluate_all(load_user_days(sample_csv()), rs)

    def test_message_has_label_counts_and_dashboard_link(self):
        msg = build_message(date(2026, 12, 8), self.cases())
        self.assertTrue(msg.startswith("🚨 Coin Fraud Alert — 8 Dec 2026"))  # no label by default
        self.assertTrue(build_message(date(2026, 12, 8), self.cases(), label="DUMMY DATA").startswith("[DUMMY DATA] 🚨 Coin Fraud Alert"))
        self.assertIn("1 abnormal user flagged", msg)
        self.assertIn("Abnormal coins: Rp 500", msg)
        self.assertTrue(msg.rstrip().splitlines()[-1].startswith("Dashboard: "))

    def test_empty_label_and_no_cases(self):
        msg = build_message(date(2026, 12, 9), self.cases(), label="")
        self.assertEqual(msg, "✅ Coin Fraud Alert — 9 Dec 2026\n\nNo abnormal users detected.")


class SendEndpointTests(unittest.TestCase):
    def start(self, enabled, sender):
        os.environ["SEATALK_WEBHOOK_URL"] = "https://openapi.seatalk.io/webhook/group/test-only"
        self.addCleanup(os.environ.pop, "SEATALK_WEBHOOK_URL", None)
        state = server.State(sample_csv(), ROOT / "config" / "cycle_rules.csv")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(state, enabled, sender))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    @staticmethod
    def post(base, query="date=2026-12-08", headers=None):
        req = urllib.request.Request(f"{base}/api/seatalk/send?{query}", method="POST",
                                     headers={"X-CFD-Confirm": "1"} if headers is None else headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_disabled_by_default_and_sends_nothing(self):
        sent = []
        base = self.start(False, lambda u, m: sent.append(m) or {})
        self.assertEqual(self.post(base)[0], 403)
        self.assertEqual(sent, [])

    def test_requires_confirmation_header_and_valid_date(self):
        sent = []
        base = self.start(True, lambda u, m: sent.append(m) or {})
        self.assertEqual(self.post(base, headers={})[0], 400)
        self.assertEqual(self.post(base, query="date=nope")[0], 400)
        self.assertEqual(sent, [])

    def test_sends_once_then_rate_limits(self):
        sent = []
        base = self.start(True, lambda u, m: sent.append(m) or {"message_id": "m1"})
        code, body = self.post(base)
        self.assertEqual((code, body["sent"], body["message_id"]), (200, True, "m1"))
        self.assertIn("1 abnormal user flagged", sent[0])
        self.assertEqual(self.post(base)[0], 429)
        self.assertEqual(len(sent), 1)

    def test_send_failure_is_reported_and_not_counted_as_sent(self):
        def boom(u, m):
            raise RuntimeError("HTTP 500")
        base = self.start(True, boom)
        self.assertEqual(self.post(base)[0], 502)

    def test_status_reports_whether_sending_is_enabled(self):
        base = self.start(True, lambda u, m: {})
        with urllib.request.urlopen(base + "/api/status") as r:
            self.assertTrue(json.loads(r.read())["seatalk_send_enabled"])


if __name__ == "__main__":
    unittest.main()

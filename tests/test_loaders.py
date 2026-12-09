import csv
import tempfile
import unittest
from datetime import date
from pathlib import Path

from cfd import whitebox
from cfd.config import load_cycle_rules
from cfd.contract import DataError
from cfd.loaders import load_input, load_claims

ROOT = Path(__file__).resolve().parent.parent
CLAIMS_DIR = ROOT / "data" / "claims_v1"


def write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def make_dir(reward, stay, account):
    d = Path(tempfile.mkdtemp())
    write(d / "dummy_sd_reward_user_1d.csv",
          ["grass_date", "user_id", "drama_watch_reward_claimed_amt_1d", "finish_circle_cnt_drama_task_1d", "drama_withdraw_amt_1d"], reward)
    write(d / "dummy_sd_user_stay_1d.csv", ["grass_date", "user_id", "sd_entrypoint_l2", "wt_min_1d"], stay)
    write(d / "dummy_sd_account_record.csv",
          ["id", "user_id", "grass_date", "opt_type", "state", "amount", "drama_reward_withdraw_amount"], account)
    return d


class ClaimsLoaderTests(unittest.TestCase):
    def test_stay_summed_and_missing_stay_is_zero(self):
        d = make_dir(
            [["2026-12-08", "1", 50400, 2, 0], ["2026-12-08", "2", 400, 1, 0]],
            [["2026-12-08", "1", "entry_1", 8.0], ["2026-12-08", "1", "entry_2", 7.0], ["2026-12-08", "1", "entry_3", 5.0]],
            [],
        )
        days = {u.user_id: u for u in load_claims(d)}
        self.assertEqual(days["1"].watch_duration_min, 20.0)  # 8 + 7 + 5
        self.assertEqual(days["2"].watch_duration_min, 0.0)   # no stay row at all
        self.assertEqual(days["1"].grass_date, date(2026, 12, 8))

    def test_only_successful_drama_withdraws_are_counted(self):
        acct = [
            [1, "1", "2026-12-08", 3, 3, 400, 400],   # counts
            [2, "1", "2026-12-08", 3, 4, 400, 400],   # failed (state 4)
            [3, "1", "2026-12-08", 3, 3, 100, 0],     # no drama coins
            [4, "1", "2026-12-08", 6, 3, 400, 400],   # other opt_type
            [5, "1", "2026-12-09", 3, 3, 400, 400],   # other day
            [6, "2", "2026-12-08", 3, 3, 200, 200],
            [7, "2", "2026-12-08", 3, 3, 200, 200],   # two successful drama withdraws
        ]
        d = make_dir([["2026-12-08", "1", 400, 1, 400], ["2026-12-08", "2", 400, 1, 400]], [], acct)
        days = {u.user_id: u for u in load_claims(d)}
        self.assertEqual(days["1"].withdraw_count, 1)
        self.assertEqual(days["2"].withdraw_count, 2)

    def test_missing_file_and_missing_column_are_rejected(self):
        d = make_dir([["2026-12-08", "1", 0, 0, 0]], [], [])
        (d / "dummy_sd_account_record.csv").unlink()
        with self.assertRaises(DataError):
            load_claims(d)
        write(d / "dummy_sd_account_record.csv", ["id", "user_id"], [])
        with self.assertRaises(DataError):
            load_claims(d)

    def test_unknown_format_rejected(self):
        with self.assertRaises(DataError):
            load_input(".", "parquet")


@unittest.skipUnless((CLAIMS_DIR / "dummy_sd_expected_result.csv").is_file(), "claims dummy data not in data/claims_v1")
class ClaimsAnswerKeyTests(unittest.TestCase):
    def test_whitebox_matches_answer_key_on_every_row(self):
        rs = load_cycle_rules(ROOT / "config" / "cycle_rules.csv")
        with open(CLAIMS_DIR / "dummy_sd_expected_result.csv", newline="", encoding="utf-8") as fh:
            key = {(r["grass_date"], r["user_id"]): r for r in csv.DictReader(fh)}
        days = load_claims(CLAIMS_DIR)
        self.assertEqual(len(days), len(key))
        wrong = []
        for ud in days:
            e = key[(ud.grass_date.isoformat(), ud.user_id)]
            case = whitebox.evaluate(ud, rs)
            codes = set(case.rules_violated.split(";")) if case else set()
            got = (int("CLAIM_EXCEEDS_CYCLE" in codes), int("CLAIM_EXCEEDS_DURATION" in codes), int("WITHDRAW_COUNT_GT_1" in codes))
            want = (int(e["is_fraud_cycle_coin"]), int(e["is_fraud_duration"]), int(e["is_fraud_multi_withdraw"]))
            if got != want:
                wrong.append((ud.grass_date.isoformat(), ud.user_id, e["scenario"], want, got))
        self.assertEqual(wrong[:5], [])

    def test_our_extra_rules_never_flag_a_user_the_key_calls_normal(self):
        rs = load_cycle_rules(ROOT / "config" / "cycle_rules.csv")
        with open(CLAIMS_DIR / "dummy_sd_expected_result.csv", newline="", encoding="utf-8") as fh:
            key = {(r["grass_date"], r["user_id"]): r for r in csv.DictReader(fh)}
        for ud in load_claims(CLAIMS_DIR):
            case = whitebox.evaluate(ud, rs)
            if case is not None:
                self.assertEqual(key[(ud.grass_date.isoformat(), ud.user_id)]["is_fraud"], "1", (ud.user_id, case.rules_violated))


if __name__ == "__main__":
    unittest.main()

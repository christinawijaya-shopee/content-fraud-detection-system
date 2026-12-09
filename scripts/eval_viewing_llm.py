"""Test the LLM blackbox on the blackbox team's data for ONE date (calls the OpenAI API, costs tokens).

Two views, labels used only here for scoring:
  A "blind"  the real-viewing rule switched off, so the model sees every claimer and must find fraud
             from the KB and the real-viewing columns alone.
  B "after"  the real-viewing rule on (the real setup): the model only sees rows the rules passed, so it can only
             add flags; any fraud it finds is extra, any normal user it flags is a false positive.
  python scripts/eval_viewing_llm.py --date 2026-11-18 --sample-pct 2
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cfd import viewing  # noqa: E402
from cfd.config import load_cycle_rules  # noqa: E402
from cfd.llm_blackbox import LLMBlackbox  # noqa: E402
from cfd.loaders import VIEWING_FILES, load_viewing  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--dir", type=Path, default=Path("data/viewing_full"))
    p.add_argument("--rules", type=Path, default=Path("config/cycle_rules.csv"))
    p.add_argument("--date", default="2026-11-18")
    p.add_argument("--sample-pct", type=float, default=2)
    p.add_argument("--views", default="AB", help="A, B or AB")
    p.add_argument("--batch-size", type=int, default=40)
    p.add_argument("--effort", default="low", help="reasoning effort: low, medium, high")
    p.add_argument("--model", default="", help="override BLACKBOX_MODEL")
    a = p.parse_args()
    rules = load_cycle_rules(a.rules)
    uds = load_viewing(a.dir, rules, a.sample_pct)
    day = date.fromisoformat(a.date)
    persona, label = {}, {}
    with open(a.dir / VIEWING_FILES[0], newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if r["grass_date"] == a.date:
                persona[r["user_id"].strip()] = r["persona"]
                label[r["user_id"].strip()] = int(r["is_fraud_label"])
    real_eval = viewing.evaluate_viewing
    for view in a.views:
        viewing.evaluate_viewing = (lambda ud: ([], [])) if view == "A" else real_eval
        bb = LLMBlackbox.from_env(rules, batch_size=a.batch_size, reasoning_effort=a.effort)
        if a.model:
            bb.model = a.model
        examined, _, _ = bb._prepare(day, uds)
        cases = bb.detect_day(day, uds)
        flagged = {c.user_id for c in cases}
        tot, flg = defaultdict(int), defaultdict(int)
        for u in examined:
            tot[persona[u.user_id]] += 1
            flg[persona[u.user_id]] += u.user_id in flagged
        print(f"\nView {view}: examined {len(examined)}, flagged {len(cases)}, API calls {bb.calls}, tokens {bb.tokens}, model {bb.model}")
        for k in sorted(tot):
            print(f"  {k:26} flagged {flg[k]:5d} of {tot[k]:5d}")
        fr = sum(1 for u in examined if label[u.user_id])
        tp = sum(1 for u in examined if label[u.user_id] and u.user_id in flagged)
        print(f"  fraud caught {tp}/{fr}; false positives {len(flagged) - tp}")
    viewing.evaluate_viewing = real_eval


if __name__ == "__main__":
    main()

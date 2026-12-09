"""Check our flags against the blackbox team's is_fraud_label (evaluation only; labels never reach scoring).

  python scripts/eval_viewing.py --dir data/viewing_full [--sample-pct 10]
Prints per-persona flagged counts and overall precision/recall for the whitebox (incl. the real-viewing rule).
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cfd import whitebox  # noqa: E402
from cfd.config import load_cycle_rules  # noqa: E402
from cfd.loaders import VIEWING_FILES, _kept, load_viewing  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--dir", type=Path, default=Path("data/viewing_full"))
    p.add_argument("--rules", type=Path, default=Path("config/cycle_rules.csv"))
    p.add_argument("--sample-pct", type=float, default=100)
    a = p.parse_args()
    rules = load_cycle_rules(a.rules)
    uds = load_viewing(a.dir, rules, a.sample_pct)
    flagged = {(c.grass_date.isoformat(), c.user_id): c for c in whitebox.evaluate_all(uds, rules)}
    total, fraud, tp = Counter(), Counter(), Counter()
    by_rule = defaultdict(Counter)
    with open(a.dir / VIEWING_FILES[0], newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if not _kept(r["user_id"].strip(), a.sample_pct):
                continue
            key = (r["grass_date"], r["user_id"].strip())
            total[r["persona"]] += 1
            fraud[r["persona"]] += int(r["is_fraud_label"])
            c = flagged.get(key)
            if c:
                tp[r["persona"]] += 1
                for code in c.rules_violated.split(";"):
                    by_rule[r["persona"]][code] += 1
    print(f"{'persona':26}{'users':>9}{'fraud':>8}{'flagged':>9}")
    for k in sorted(total):
        print(f"{k:26}{total[k]:>9}{fraud[k]:>8}{tp[k]:>9}   {dict(by_rule[k])}")
    F, T = sum(fraud.values()), sum(total.values())
    flg = sum(tp.values()); tpf = sum(tp[k] for k in total if fraud[k])
    print(f"\nusers {T}, labelled fraud {F}, flagged {flg}, true positives {tpf}")
    print(f"precision {100*tpf/max(flg,1):.2f}%  recall {100*tpf/max(F,1):.2f}%")


if __name__ == "__main__":
    main()

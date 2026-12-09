"""Generate DUMMY user-day data (seeded) with injected fraud, for development only.

Replace with the real CSV when available. Usage:
    python scripts/make_dummy_data.py data/dummy_user_days.csv
"""
import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cfd.contract import USER_DAY_COLUMNS  # noqa: E402

# (cycle, cumulative minutes, cumulative coins) mirrors config/cycle_rules.csv (the whitebox team's table)
CYCLES = [(1, 5, 400), (2, 20, 50400), (3, 65, 125400), (4, 165, 225400)]


def normal_row(rng, day, uid):
    cycle = rng.choices([0, 1, 2, 3, 4], weights=[10, 40, 30, 15, 5])[0]
    lo = CYCLES[cycle - 1][1] if cycle else 0
    hi = CYCLES[cycle][1] - 1 if cycle < 4 else 240
    duration = round(rng.uniform(lo, hi), 1)
    cap = CYCLES[cycle - 1][2] if cycle else 0
    claimed = rng.randint(0, cap) if cap else 0
    withdraw = 1 if claimed and rng.random() < 0.5 else 0
    return [day, uid, "ALL", cycle, duration, claimed, claimed if withdraw else 0,
            withdraw, int(duration / 2) + rng.randint(0, 3)]


def fraud_row(rng, day, uid):
    kind = rng.choice(["overclaim", "short_watch", "multi_withdraw"])
    if kind == "overclaim":  # claims more than the cycle allows
        cycle = rng.randint(1, 3)
        duration = round(rng.uniform(CYCLES[cycle - 1][1], CYCLES[cycle][1] - 1), 1)
        claimed = CYCLES[cycle - 1][2] + rng.randint(1000, 100000)
        return [day, uid, "ALL", cycle, duration, claimed, claimed // 2, 1, int(duration / 2)]
    if kind == "short_watch":  # reached a high cycle with little watch time
        cycle = rng.randint(2, 4)
        duration = round(rng.uniform(0, CYCLES[cycle - 2][1] - 1), 1)
        claimed = CYCLES[cycle - 1][2]
        return [day, uid, "ALL", cycle, duration, claimed, claimed, 1, max(1, int(duration / 2))]
    cycle = rng.randint(1, 4)  # valid claim but several withdrawals
    duration = round(rng.uniform(CYCLES[cycle - 1][1], CYCLES[cycle - 1][1] + 60), 1)
    claimed = rng.randint(0, CYCLES[cycle - 1][2])
    return [day, uid, "ALL", cycle, duration, claimed, claimed, rng.randint(2, 4), int(duration / 2)]


def ml_row(rng, day, uid):
    cycle = rng.randint(2, 4)
    thr = CYCLES[cycle - 1][1]
    if rng.random() < 0.5:  # bot-like: long watch, almost no scrolling, claim within the caps
        duration = round(rng.uniform(thr, thr + 40), 1)
        claimed = rng.randint(1000, CYCLES[cycle - 1][2])
        return [day, uid, "ALL", cycle, duration, claimed, claimed, 1, rng.randint(1, 4)]
    duration = round(thr + rng.uniform(0, 0.4), 1)  # threshold hugger: exact cap right after the threshold
    claimed = CYCLES[cycle - 1][2]
    return [day, uid, "ALL", cycle, duration, claimed, claimed, 1, int(duration / 2) + 1]


def main(out):
    rng = random.Random(42)
    start = date(2026, 12, 7)
    rows = []
    for d in range(3):
        day = (start + timedelta(days=d)).isoformat()
        for i in range(500):
            rows.append(normal_row(rng, day, f"U{i:05d}"))
        # injected fraud (dummy ids start with F)
        rows.append([day, "F00001", "ALL", 5, 1.0, 0, 0, 0, 1])                # cycle 5 after 1 min
        rows.append([day, "F00002", "ALL", 2, 20.0, 90000, 90000, 1, 10])       # over-claim
        rows.append([day, "F00003", "ALL", 3, 70.0, 100000, 50000, 3, 35])      # multi-withdraw
        rows.append([day, "F00004", "ALL", 4, 2.0, 225400, 225400, 1, 1])       # high cycle, tiny watch
        for j in range(5, 31):  # more varied fraud so the dashboard replay has something to show
            rows.append(fraud_row(rng, day, f"F{j:05d}"))
        for j in range(1, 9):  # valid by the rules, but suspicious behaviour (for the dummy blackbox)
            rows.append(ml_row(rng, day, f"M{j:05d}"))
        rng.shuffle(rows)  # mix fraud among normal users, like a real arrival order
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(USER_DAY_COLUMNS)
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/dummy_user_days.csv")

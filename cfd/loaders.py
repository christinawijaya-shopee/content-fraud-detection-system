"""Input loaders. Each turns a data source into the shared `UserDay` list.

Formats:
  csv   one CSV with one row per user per day (see cfd/contract.py)
  all   everything at once: <root>/claims_v1 (v1), <root>/claims_v2 and <root>/viewing_full, merged
        into one data set (see load_all); one server run shows every date
  claims  the whitebox team's dummy tables in a directory (v1 names dummy_sd_*.csv, or v2 names dummy_sd_v2_*.csv), mimicking the real Short Drama tables:
          dummy_sd_reward_user_1d.csv   claimed coins, finished cycle, withdrawn amount
          dummy_sd_user_stay_1d.csv     stay minutes per user, day and entrypoint
          dummy_sd_account_record.csv   one row per account operation (withdraws)

The whitebox team format mapping:
  coins_claimed      drama_watch_reward_claimed_amt_1d
  max_cycle          finish_circle_cnt_drama_task_1d
  coins_withdrawn    drama_withdraw_amt_1d
  watch_duration_min wt_min_1d summed per user and day (a user has several entrypoint rows);
                     no stay row at all counts as 0
  withdraw_count     number of account records with opt_type = 3 AND state = 3 AND
                     drama_reward_withdraw_amount > 0 (successful drama withdraws).
                     A plain count of all rows is wrong: failed withdraws, withdraws without
                     drama coins and other opt_types would be counted too.
  scroll_depth       no source in these tables, so 0 (only the blackbox would use it)

One UserDay per row of the reward table, in file order.

  viewing  the blackbox team's dummy Hive tables exported to CSV, in one directory (about 1M rows):
             mkt_fraud_sd_dummy_reward_1d.csv   persona, is_fraud_label, cycles, minutes, coins
             mkt_fraud_sd_dummy_sd_user_1d.csv  real SD viewing minutes (wt_min_1d)

Viewing mapping (HACKATHON SCALING, demo only; the real cycle config replaces it later):
  watch_duration_min  drama_watch_duration_min_1d, unchanged (its cycles equal minutes, so
                      cycles and minutes are one signal here)
  max_cycle           cycles our rule table unlocks at that many minutes (0-4)
  coins_claimed       round(min(1, ratio) * our cumulative coins unlocked at that many minutes)
                      where ratio = raw coins / (33 * raw cycles); 33 = top of its normal 27-33
                      coins per cycle. Capped at our limit on purpose: its users differ by
                      coin rate only a little, so fraud is caught by the viewing rules the real-viewing rule
                      (the blackbox team's), not by our coin limits R1/R2, which stay quiet on this data
  sd_watch_min        wt_min_1d summed per user and day; no SD row = 0 (its COALESCE)
  raw_cycles/raw_coins  its values before scaling, used by the viewing rules (cfd/viewing.py)
  withdraw_count 1, coins_withdrawn 0, scroll_depth 0 (no source in these tables)
is_fraud_label and persona are never loaded: they are for scripts/eval_viewing.py only.
sample_pct keeps a deterministic share of users (same users on every day) for a lighter demo.
"""
from __future__ import annotations

import csv
import zlib
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from .contract import DataError, UserDay, load_user_days

FORMATS = ("csv", "claims", "viewing", "all")
ALL_PARTS = (("claims_v1", "claims"), ("claims_v2", "claims"), ("viewing_full", "viewing"))
VIEWING_SAMPLE_DIR = "viewing_sample"  # committed 1% sample, used when the full (git-ignored) export is absent
VIEWING_FILES = ("mkt_fraud_sd_dummy_reward_1d.csv", "mkt_fraud_sd_dummy_sd_user_1d.csv")
NORMAL_MAX_COINS_PER_CYCLE = 33
CLAIMS_FILES = (
    "dummy_sd_reward_user_1d.csv",
    "dummy_sd_user_stay_1d.csv",
    "dummy_sd_account_record.csv",
)
_REWARD_COLS = (
    "grass_date", "user_id", "drama_watch_reward_claimed_amt_1d",
    "finish_circle_cnt_drama_task_1d", "drama_withdraw_amt_1d",
)
_STAY_COLS = ("grass_date", "user_id", "wt_min_1d")
_ACCOUNT_COLS = ("user_id", "grass_date", "opt_type", "state", "drama_reward_withdraw_amount")


def _all_parts(root: Path):
    """The parts of the `all` format that exist; the full viewing export wins over its 1% sample."""
    for sub, fmt in ALL_PARTS:
        d = root / sub
        if sub == "viewing_full" and not d.is_dir():
            d = root / VIEWING_SAMPLE_DIR
        if d.is_dir():
            yield d, fmt


def source_paths(path: str | Path, fmt: str) -> list[Path]:
    """Files whose changes should trigger a reload."""
    path = Path(path)
    if fmt == "csv":
        return [path]
    if fmt == "claims":
        return [path / name for name in _claims_names(path)]
    if fmt == "viewing":
        return [path / name for name in VIEWING_FILES]
    if fmt == "all":
        return [p for d, f in _all_parts(path) for p in source_paths(d, f)]
    raise DataError(f"unknown input format {fmt!r}; expected one of {FORMATS}")


def load_input(path: str | Path, fmt: str = "csv", ruleset=None, sample_pct: float = 100) -> list[UserDay]:
    if fmt == "csv":
        return load_user_days(path)
    if fmt == "claims":
        return load_claims(path)
    if fmt == "viewing":
        if ruleset is None:
            raise DataError("viewing format needs the cycle rule set to scale cycles and coins")
        return load_viewing(path, ruleset, sample_pct)
    if fmt == "all":
        return load_all(path, ruleset, sample_pct)
    raise DataError(f"unknown input format {fmt!r}; expected one of {FORMATS}")


def _rows(path: Path, required: tuple[str, ...]):
    if not path.is_file():
        raise DataError(f"missing file: {path}")
    with open(path, newline="", encoding="utf-8-sig") as fh:  # -sig: Hive exports carry a BOM
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            raise DataError(f"{path.name}: missing columns {missing}")
        for row_no, row in enumerate(reader, start=2):
            yield row_no, row


def _claims_names(directory: Path) -> tuple[str, ...]:
    """v2 files are named dummy_sd_v2_*; v1 files dummy_sd_*."""
    if (directory / "dummy_sd_v2_reward_user_1d.csv").is_file():
        return tuple(n.replace("dummy_sd_", "dummy_sd_v2_", 1) for n in CLAIMS_FILES)
    return CLAIMS_FILES


def load_claims(directory: str | Path) -> list[UserDay]:
    directory = Path(directory)
    CLAIMS = _claims_names(directory)
    stay: dict[tuple[str, str], float] = defaultdict(float)
    for row_no, r in _rows(directory / CLAIMS[1], _STAY_COLS):
        try:
            stay[(r["grass_date"], r["user_id"].strip())] += float(r["wt_min_1d"])
        except ValueError as exc:
            raise DataError(f"{CLAIMS[1]} row {row_no}: {exc}") from exc

    withdraws: Counter = Counter()
    for row_no, r in _rows(directory / CLAIMS[2], _ACCOUNT_COLS):
        try:
            successful_drama = (
                int(r["opt_type"]) == 3 and int(r["state"]) == 3
                and float(r["drama_reward_withdraw_amount"] or 0) > 0
            )
        except ValueError as exc:
            raise DataError(f"{CLAIMS[2]} row {row_no}: {exc}") from exc
        if successful_drama:
            withdraws[(r["grass_date"], r["user_id"].strip())] += 1

    out: list[UserDay] = []
    for row_no, r in _rows(directory / CLAIMS[0], _REWARD_COLS):
        try:
            uid = r["user_id"].strip()
            key = (r["grass_date"], uid)
            ud = UserDay(
                grass_date=date.fromisoformat(r["grass_date"].strip()),
                user_id=uid,
                segment="ALL",
                max_cycle=int(float(r["finish_circle_cnt_drama_task_1d"])),
                watch_duration_min=stay.get(key, 0.0),
                coins_claimed=int(float(r["drama_watch_reward_claimed_amt_1d"])),
                coins_withdrawn=int(float(r["drama_withdraw_amt_1d"])),
                withdraw_count=withdraws.get(key, 0),
                scroll_depth=0,
            )
        except ValueError as exc:
            raise DataError(f"{CLAIMS[0]} row {row_no}: {exc}") from exc
        if not uid or min(ud.max_cycle, ud.coins_claimed, ud.coins_withdrawn) < 0:
            raise DataError(f"{CLAIMS[0]} row {row_no}: empty user_id or negative value")
        out.append(ud)
    return out


def _kept(user_id: str, sample_pct: float) -> bool:
    return sample_pct >= 100 or zlib.crc32(user_id.encode()) % 10000 < sample_pct * 100


def load_viewing(directory: str | Path, ruleset, sample_pct: float = 100) -> list[UserDay]:
    if not 0 < sample_pct <= 100:
        raise DataError("sample_pct must be in (0, 100]")
    directory = Path(directory)
    reward_cols = ("grass_date", "user_id", "finish_circle_cnt_drama_task_1d",
                   "drama_watch_duration_min_1d", "drama_watch_reward_claimed_amt_1d")
    sd: dict[tuple[str, str], float] = defaultdict(float)
    for row_no, r in _rows(directory / VIEWING_FILES[1], ("grass_date", "user_id", "wt_min_1d")):
        uid = r["user_id"].strip()
        if not _kept(uid, sample_pct):
            continue
        try:
            sd[(r["grass_date"], uid)] += float(r["wt_min_1d"] or 0)
        except ValueError as exc:
            raise DataError(f"{VIEWING_FILES[1]} row {row_no}: {exc}") from exc

    out: list[UserDay] = []
    for row_no, r in _rows(directory / VIEWING_FILES[0], reward_cols):
        uid = r["user_id"].strip()
        if not _kept(uid, sample_pct):
            continue
        try:
            day = date.fromisoformat(r["grass_date"].strip())
            raw_cycles = int(float(r["finish_circle_cnt_drama_task_1d"]))
            minutes = float(r["drama_watch_duration_min_1d"])
            raw_coins = int(float(r["drama_watch_reward_claimed_amt_1d"]))
        except ValueError as exc:
            raise DataError(f"{VIEWING_FILES[0]} row {row_no}: {exc}") from exc
        if not uid or min(raw_cycles, minutes, raw_coins) < 0:
            raise DataError(f"{VIEWING_FILES[0]} row {row_no}: empty user_id or negative value")
        unlocked = [x for x in ruleset.rules_for("ALL", day) if x.min_duration_min <= minutes]
        ratio = raw_coins / (NORMAL_MAX_COINS_PER_CYCLE * raw_cycles) if raw_cycles else 0.0
        out.append(UserDay(
            grass_date=day, user_id=uid, segment="ALL",
            max_cycle=len(unlocked),
            watch_duration_min=minutes,
            coins_claimed=round(min(1.0, ratio) * sum(x.max_coin for x in unlocked)),
            coins_withdrawn=0, withdraw_count=1, scroll_depth=0,
            sd_watch_min=sd.get((r["grass_date"], uid), 0.0),
            raw_cycles=raw_cycles, raw_coins=raw_coins,
        ))
    return out


def load_all(root: str | Path, ruleset, sample_pct: float = 100) -> list[UserDay]:
    """Merge every available part under `root` into one list, sorted by date.

    Parts: claims_v1 (v1), claims_v2, viewing_full (sample_pct applies to this one only: it has
    1M rows, the others a few thousand). A (date, user_id) pair must be unique across parts.
    """
    root = Path(root)
    out: list[UserDay] = []
    found = []
    for d, fmt in _all_parts(root):
        found.append(d.name)
        out += load_viewing(d, ruleset, sample_pct) if fmt == "viewing" else load_claims(d)
    if not found:
        raise DataError(f"no data parts found under {root}; expected one of {[s for s, _ in ALL_PARTS]}")
    seen: set[tuple] = set()
    for ud in out:
        key = (ud.grass_date, ud.user_id)
        if key in seen:
            raise DataError(f"user {ud.user_id} on {ud.grass_date} appears in more than one data part")
        seen.add(key)
    out.sort(key=lambda u: u.grass_date)  # stable: keeps each part's own row order within a day
    return out

"""Input loaders. Each turns a data source into the shared `UserDay` list.

Formats:
  csv   one CSV with one row per user per day (see cfd/contract.py)
  tisa  Tisa's dummy tables in a directory, mimicking the real Short Drama tables:
          dummy_sd_reward_user_1d.csv   claimed coins, finished cycle, withdrawn amount
          dummy_sd_user_stay_1d.csv     stay minutes per user, day and entrypoint
          dummy_sd_account_record.csv   one row per account operation (withdraws)

Tisa format mapping:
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
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from .contract import DataError, UserDay, load_user_days

FORMATS = ("csv", "tisa")
TISA_FILES = (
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


def source_paths(path: str | Path, fmt: str) -> list[Path]:
    """Files whose changes should trigger a reload."""
    path = Path(path)
    if fmt == "csv":
        return [path]
    if fmt == "tisa":
        return [path / name for name in TISA_FILES]
    raise DataError(f"unknown input format {fmt!r}; expected one of {FORMATS}")


def load_input(path: str | Path, fmt: str = "csv") -> list[UserDay]:
    if fmt == "csv":
        return load_user_days(path)
    if fmt == "tisa":
        return load_tisa(path)
    raise DataError(f"unknown input format {fmt!r}; expected one of {FORMATS}")


def _rows(path: Path, required: tuple[str, ...]):
    if not path.is_file():
        raise DataError(f"missing file: {path}")
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            raise DataError(f"{path.name}: missing columns {missing}")
        for row_no, row in enumerate(reader, start=2):
            yield row_no, row


def load_tisa(directory: str | Path) -> list[UserDay]:
    directory = Path(directory)
    stay: dict[tuple[str, str], float] = defaultdict(float)
    for row_no, r in _rows(directory / TISA_FILES[1], _STAY_COLS):
        try:
            stay[(r["grass_date"], r["user_id"].strip())] += float(r["wt_min_1d"])
        except ValueError as exc:
            raise DataError(f"{TISA_FILES[1]} row {row_no}: {exc}") from exc

    withdraws: Counter = Counter()
    for row_no, r in _rows(directory / TISA_FILES[2], _ACCOUNT_COLS):
        try:
            successful_drama = (
                int(r["opt_type"]) == 3 and int(r["state"]) == 3
                and float(r["drama_reward_withdraw_amount"] or 0) > 0
            )
        except ValueError as exc:
            raise DataError(f"{TISA_FILES[2]} row {row_no}: {exc}") from exc
        if successful_drama:
            withdraws[(r["grass_date"], r["user_id"].strip())] += 1

    out: list[UserDay] = []
    for row_no, r in _rows(directory / TISA_FILES[0], _REWARD_COLS):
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
            raise DataError(f"{TISA_FILES[0]} row {row_no}: {exc}") from exc
        if not uid or min(ud.max_cycle, ud.coins_claimed, ud.coins_withdrawn) < 0:
            raise DataError(f"{TISA_FILES[0]} row {row_no}: empty user_id or negative value")
        out.append(ud)
    return out

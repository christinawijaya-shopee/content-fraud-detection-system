"""Shared data contract between whitebox, blackbox, dashboard and Seatalk.

Input  : one row per user per day (`UserDay`), loaded from CSV.
Output : one row per abnormal user-day (`AbnormalCase`), written to CSV.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, fields
from datetime import date
from pathlib import Path

USER_DAY_COLUMNS = (
    "grass_date",
    "user_id",
    "segment",
    "max_cycle",
    "watch_duration_min",
    "coins_claimed",
    "coins_withdrawn",
    "withdraw_count",
    "scroll_depth",
)


@dataclass(frozen=True, slots=True)
class UserDay:
    grass_date: date
    user_id: str
    segment: str
    max_cycle: int  # highest cycle the user reached that day
    watch_duration_min: float
    coins_claimed: int
    coins_withdrawn: int
    withdraw_count: int
    scroll_depth: int
    # Optional real-viewing data (viewing format only); None = not provided
    sd_watch_min: float | None = None
    raw_cycles: int | None = None  # source cycles/coins before demo scaling
    raw_coins: int | None = None


@dataclass(frozen=True)
class AbnormalCase:
    grass_date: date
    user_id: str
    source: str  # "whitebox" | "blackbox"
    rules_violated: str  # ';'-joined codes (whitebox) or model name (blackbox)
    coins_claimed: int
    allowed_by_cycle: int | None
    allowed_by_duration: int | None
    abnormal_coins: int  # coins claimed beyond the lowest allowed amount
    detail: str
    reasons: str = ""  # blackbox only: JSON list of {feature, value, typical, text}


CASE_COLUMNS = tuple(f.name for f in fields(AbnormalCase))


class DataError(ValueError):
    pass


def load_user_days(path: str | Path) -> list[UserDay]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in USER_DAY_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise DataError(f"missing columns: {missing}")
        out: list[UserDay] = []
        for row_no, row in enumerate(reader, start=2):
            try:
                ud = UserDay(
                    grass_date=date.fromisoformat(row["grass_date"].strip()),
                    user_id=row["user_id"].strip(),
                    segment=(row["segment"] or "").strip() or "ALL",
                    max_cycle=int(row["max_cycle"]),
                    watch_duration_min=float(row["watch_duration_min"]),
                    coins_claimed=int(row["coins_claimed"]),
                    coins_withdrawn=int(row["coins_withdrawn"]),
                    withdraw_count=int(row["withdraw_count"]),
                    scroll_depth=int(row["scroll_depth"]),
                )
            except ValueError as exc:
                raise DataError(f"row {row_no}: {exc}") from exc
            if not ud.user_id:
                raise DataError(f"row {row_no}: empty user_id")
            if min(ud.max_cycle, ud.coins_claimed, ud.coins_withdrawn,
                   ud.withdraw_count, ud.scroll_depth) < 0 or ud.watch_duration_min < 0:
                raise DataError(f"row {row_no}: negative value")
            out.append(ud)
    return out


def write_cases(cases: list[AbnormalCase], path: str | Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CASE_COLUMNS)
        writer.writeheader()
        for c in cases:
            writer.writerow(asdict(c))

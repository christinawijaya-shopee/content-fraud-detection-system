"""Cycle rule configuration (data, not code).

Each row says: to reach `cycle_no` a user must watch at least `min_duration_min`
minutes, and that cycle unlocks up to `max_coin` coins. Rules are versioned by
`effective_from` / `effective_to` (inclusive) so past days can be replayed under
the rules that applied then. `segment` allows per-segment rules; `ALL` is the
fallback used when a segment has no rules of its own.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DEFAULT_SEGMENT = "ALL"
REQUIRED_COLUMNS = (
    "segment",
    "cycle_no",
    "min_duration_min",
    "max_coin",
    "effective_from",
    "effective_to",
)


class ConfigError(ValueError):
    """Raised when the rule table is invalid. Callers must not fall back silently."""


@dataclass(frozen=True)
class CycleRule:
    segment: str
    cycle_no: int
    min_duration_min: float
    max_coin: int
    effective_from: date
    effective_to: date | None  # inclusive; None = open-ended

    def active_on(self, day: date) -> bool:
        return self.effective_from <= day and (
            self.effective_to is None or day <= self.effective_to
        )


class CycleRuleSet:
    def __init__(self, rules: list[CycleRule]):
        self.rules = list(rules)
        self._validate()

    def rules_for(self, segment: str, day: date) -> list[CycleRule]:
        """Active rules for the segment on `day`, ordered by cycle_no.

        Falls back to the ALL segment if the segment has no active rules.
        Raises ConfigError if neither has any: we never invent rule values.
        """
        for seg in (segment, DEFAULT_SEGMENT):
            active = sorted(
                (r for r in self.rules if r.segment == seg and r.active_on(day)),
                key=lambda r: r.cycle_no,
            )
            if active:
                return active
        raise ConfigError(f"no cycle rules for segment {segment!r} on {day}")

    def _validate(self) -> None:
        if not self.rules:
            raise ConfigError("cycle rule table is empty")
        # Check each (segment, window) at every version boundary.
        by_segment: dict[str, list[CycleRule]] = {}
        for r in self.rules:
            by_segment.setdefault(r.segment, []).append(r)
        for seg, rs in by_segment.items():
            check_days = set()
            for r in rs:
                check_days.add(r.effective_from)
                if r.effective_to is not None:
                    check_days.add(r.effective_to + timedelta(days=1))
            for day in sorted(check_days):
                active = [r for r in rs if r.active_on(day)]
                if not active:
                    continue
                cycles = sorted(r.cycle_no for r in active)
                if cycles != list(range(1, len(cycles) + 1)):
                    raise ConfigError(
                        f"segment {seg!r} on {day}: cycles must be 1..n without "
                        f"gaps or overlaps, got {cycles}"
                    )
                ordered = sorted(active, key=lambda r: r.cycle_no)
                for prev, cur in zip(ordered, ordered[1:]):
                    if cur.min_duration_min <= prev.min_duration_min:
                        raise ConfigError(
                            f"segment {seg!r} on {day}: min_duration_min must "
                            f"strictly increase with cycle_no"
                        )


def _parse_date(value: str, field: str, row_no: int) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ConfigError(f"row {row_no}: bad {field} {value!r}") from exc


def load_cycle_rules(path: str | Path) -> CycleRuleSet:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ConfigError(f"missing columns: {missing}")
        rules: list[CycleRule] = []
        for row_no, row in enumerate(reader, start=2):
            try:
                cycle_no = int(row["cycle_no"])
                min_dur = float(row["min_duration_min"])
                max_coin = int(row["max_coin"])
            except ValueError as exc:
                raise ConfigError(f"row {row_no}: non-numeric value") from exc
            if cycle_no < 1 or min_dur < 0 or max_coin < 0:
                raise ConfigError(f"row {row_no}: values out of range")
            segment = row["segment"].strip()
            if not segment:
                raise ConfigError(f"row {row_no}: empty segment")
            eff_from = _parse_date(row["effective_from"], "effective_from", row_no)
            eff_to_raw = (row["effective_to"] or "").strip()
            eff_to = _parse_date(eff_to_raw, "effective_to", row_no) if eff_to_raw else None
            if eff_to is not None and eff_to < eff_from:
                raise ConfigError(f"row {row_no}: effective_to before effective_from")
            rules.append(CycleRule(segment, cycle_no, min_dur, max_coin, eff_from, eff_to))
    return CycleRuleSet(rules)

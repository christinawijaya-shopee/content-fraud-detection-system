"""Daily summary for the dashboard and the Seatalk message (dry-run only).

A user flagged by both whitebox and blackbox counts once. For coins we take the
larger abnormal_coins of the user-day's cases, so overlapping detections are
not double counted.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date

from .contract import AbnormalCase


@dataclass(frozen=True)
class DailySummary:
    grass_date: date
    abnormal_users: int
    abnormal_coins: int
    by_rule: dict[str, int]


def summarize(cases: list[AbnormalCase]) -> list[DailySummary]:
    per_user_day: dict[tuple[date, str], list[AbnormalCase]] = {}
    for c in cases:
        per_user_day.setdefault((c.grass_date, c.user_id), []).append(c)

    days: dict[date, dict] = {}
    for (day, _user), group in per_user_day.items():
        d = days.setdefault(day, {"users": 0, "coins": 0, "rules": Counter()})
        d["users"] += 1
        d["coins"] += max(c.abnormal_coins for c in group)
        for c in group:
            for code in c.rules_violated.split(";"):
                d["rules"][code] += 1
    return [
        DailySummary(day, d["users"], d["coins"], dict(d["rules"]))
        for day, d in sorted(days.items())
    ]


def format_seatalk(summary: DailySummary, top_cases: list[AbnormalCase], top_n: int = 5) -> str:
    lines = [
        f"[Coin fraud] {summary.grass_date}",
        f"Abnormal users: {summary.abnormal_users:,}",
        f"Abnormal coins: {summary.abnormal_coins:,}",
        "By rule: " + (", ".join(f"{k}={v}" for k, v in sorted(summary.by_rule.items())) or "-"),
    ]
    worst = sorted(
        (c for c in top_cases if c.grass_date == summary.grass_date),
        key=lambda c: c.abnormal_coins,
        reverse=True,
    )[:top_n]
    if worst:
        lines.append(f"Top {len(worst)} by abnormal coins:")
        lines += [f"- {c.user_id}: {c.abnormal_coins:,} ({c.rules_violated})" for c in worst]
    return "\n".join(lines)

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


# DEMO ONLY: coin amounts are multiplied by this for display (dashboard, Seatalk) so the dummy data
# shows a realistic-looking impact. Detection never sees it; the UI and the message say so.
DEFAULT_COIN_SCALE = 50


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


# Plain-language wording for the Seatalk message (rule code -> long sentence, short phrase)
_RULE_TEXT = {
    "CLAIM_EXCEEDS_CYCLE": ("Claimed more than their cycle allows", "over cycle limit"),
    "CLAIM_EXCEEDS_DURATION": ("Claimed more than their watch time allows", "over watch-time limit"),
    "WITHDRAW_COUNT_GT_1": ("Withdrew more than once in a day", "multiple withdrawals"),
    "CYCLE_EXCEEDS_DEFINED": ("Reached a cycle that does not exist", "unknown cycle"),
    "CYCLE_DURATION_MISMATCH": ("Reached a higher cycle than their watch time unlocks", "cycle too high for watch time"),
}
_BLACKBOX_TEXT = ("Flagged by the AI blackbox", "AI blackbox")


def _rule_text(case: AbnormalCase, code: str) -> tuple[str, str]:
    if case.source == "blackbox":
        return _BLACKBOX_TEXT
    return _RULE_TEXT.get(code, (code, code))


def _nice_date(day: date) -> str:
    return f"{day.day} {day.strftime('%b %Y')}"


def format_seatalk_clear(day: date) -> str:
    return f"✅ Coin Fraud Alert — {_nice_date(day)}\n\nNo abnormal users detected."


# Placeholder until the dashboard is deployed
DASHBOARD_URL = "https://coin-fraud-dashboard.example.com (placeholder, not deployed yet)"


def format_seatalk(summary: DailySummary, top_cases: list[AbnormalCase], dashboard_url: str | None = None) -> str:
    """Human-readable daily alert: totals, why users were flagged, dashboard link."""
    day_cases = [c for c in top_cases if c.grass_date == summary.grass_date]
    users: dict[str, dict] = {}
    for c in day_cases:
        u = users.setdefault(c.user_id, {"coins": 0, "short": [], "long": set()})
        u["coins"] = max(u["coins"], c.abnormal_coins)
        for code in c.rules_violated.split(";"):
            long_text, short_text = _rule_text(c, code)
            if short_text not in u["short"]:
                u["short"].append(short_text)
            u["long"].add(long_text)

    reasons: dict[str, int] = {}
    for u in users.values():
        for text in u["long"]:
            reasons[text] = reasons.get(text, 0) + 1

    n = summary.abnormal_users
    lines = [
        f"🚨 Coin Fraud Alert — {_nice_date(summary.grass_date)}",
        "",
        f"{n:,} abnormal {'user' if n == 1 else 'users'} flagged",
        f"Abnormal coins: Rp {summary.abnormal_coins:,}",
        "",
        "Why they were flagged (one user can match several):",
    ]
    lines += [f"• {text}: {count:,} {'user' if count == 1 else 'users'}"
              for text, count in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))]
    lines += ["", f"Dashboard: {dashboard_url or DASHBOARD_URL}"]
    return "\n".join(lines)

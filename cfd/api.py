"""Builds the per-day payload the dashboard shows (KPIs + abnormal user rows)."""
from __future__ import annotations

import json
import re
from datetime import date

from . import whitebox
from .config import CycleRuleSet
from .contract import AbnormalCase, UserDay
from .report import summarize

# Short code shown in the UI -> (internal rule code, label). Kept here so the
# legend the UI shows always matches what the backend emits.
RULE_LEGEND = [
    ("R1", "CLAIM_EXCEEDS_CYCLE", "Claim > max coin of cycle"),
    ("R2", "CLAIM_EXCEEDS_DURATION", "Claim > max coin of staytime"),
    ("R3", "WITHDRAW_COUNT_GT_1", "Withdraw > 1x / day"),
    ("R4", "CYCLE_EXCEEDS_DEFINED", "Cycle not defined in rules"),
    ("R5", "CYCLE_DURATION_MISMATCH", "Cycle higher than staytime unlocks"),
]
_CODE_TO_SHORT = {code: short for short, code, _ in RULE_LEGEND}
# The real-viewing check (cfd/viewing.py) is a separate rule in the logic but is shown as R2 in the UI
# for now: both compare the claim with how long the user really watched. The row's "Why flagged"
# text still names the real-viewing tests that matched.
_CODE_TO_SHORT["CLAIM_VS_REAL_VIEWING"] = "R2"
BLACKBOX_SHORT = "ML"
BLACKBOX_LABEL = "Flagged by blackbox model"


def _short_rules(case_group: list[AbnormalCase]) -> list[str]:
    out: list[str] = []
    for c in case_group:
        if c.source == "blackbox":
            out.append(BLACKBOX_SHORT)
            continue
        out += [_CODE_TO_SHORT.get(code, code) for code in c.rules_violated.split(";")]
    return list(dict.fromkeys(out))  # de-duplicate, keep order


def _why(group: list[AbnormalCase]) -> list[dict]:
    """Human-readable reasons for the dashboard's expandable row."""
    out: list[dict] = []
    for c in group:
        if c.source == "blackbox":
            try:
                items = json.loads(c.reasons or "[]")
            except ValueError:
                items = []
            m = re.match(r"confidence ([0-9.]+):", c.detail or "")
            if m:
                out.append({"kind": "ml", "text": f"Model confidence {m.group(1)} (an AI suggestion for an analyst to check, not proof)"})
            out += [{"kind": "ml", "text": i.get("text", "")} for i in items] or [
                {"kind": "ml", "text": c.detail}
            ]
        else:
            out += [{"kind": "rule", "text": t} for t in c.detail.split("; ") if t]
    return out


def available_dates(user_days: list[UserDay]) -> list[str]:
    return sorted({ud.grass_date.isoformat() for ud in user_days})


def build_day(
    day: date,
    user_days: list[UserDay],
    cases: list[AbnormalCase],
    ruleset: CycleRuleSet,
) -> dict:
    todays = {ud.user_id: ud for ud in user_days if ud.grass_date == day}
    arrival = {uid: i for i, uid in enumerate(todays)}  # input order, used for the dashboard replay
    groups: dict[str, list[AbnormalCase]] = {}
    for c in cases:
        if c.grass_date == day:
            groups.setdefault(c.user_id, []).append(c)

    rows = []
    withdrawn_abnormal = 0
    for uid, group in groups.items():
        ud = todays[uid]
        rules, by_cycle, by_duration, _ = whitebox.allowances(ud, ruleset)
        max_allowed = min(by_cycle, by_duration)
        excess = max(ud.coins_claimed - max_allowed, 0)
        # viewing rules (CLAIM_VS_REAL_VIEWING, shown as R2) report coins claimed without real viewing as abnormal too
        excess = max([excess] + [c.abnormal_coins for c in group if c.source == "whitebox"])
        # cycle 0 has no staytime requirement; undefined cycles show the highest defined one
        reached = min(ud.max_cycle, len(rules))
        required = rules[reached - 1].min_duration_min if reached >= 1 else 0
        # abnormal coins that were already withdrawn cannot exceed the excess itself
        withdrawn_row = min(ud.coins_withdrawn, excess)
        withdrawn_abnormal += withdrawn_row
        rows.append({
            "seq": arrival[uid],
            "withdrawn_abnormal": withdrawn_row,
            "user": uid,
            "stay": ud.watch_duration_min,
            "cycle": ud.max_cycle,
            "required_stay": required,
            "coin": ud.coins_claimed,
            "max_allowed": max_allowed,
            "excess": excess,
            "withdraw": ud.withdraw_count,
            "rules": _short_rules(group),
            "why": _why(group),
        })
    rows.sort(key=lambda r: (-r["excess"], -r["withdraw"], r["user"]))

    summary = next((s for s in summarize([c for g in groups.values() for c in g])), None)
    active = sum(1 for ud in todays.values() if ud.coins_claimed > 0)
    abnormal_users = summary.abnormal_users if summary else 0
    abnormal_coins = summary.abnormal_coins if summary else 0
    return {
        "date": day.isoformat(),
        "kpis": {
            "active_earners": active,
            "abnormal_users": abnormal_users,
            "abnormal_coins": abnormal_coins,
            "abnormal_coins_withdrawn": withdrawn_abnormal,
        },
        "rows": rows,
        "legend": [{"short": s, "label": l} for s, _, l in RULE_LEGEND]
        + [{"short": BLACKBOX_SHORT, "label": BLACKBOX_LABEL}],
    }

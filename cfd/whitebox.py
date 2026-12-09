"""Whitebox rules: deterministic validity checks on a user's daily coin claims.

Definitions (min_duration_min is inclusive: watching exactly 5 min qualifies
for cycle 1):
  allowed_by_cycle    = cumulative max_coin of cycles 1..max_cycle (cycles
                        beyond those defined add nothing)
  allowed_by_duration = cumulative max_coin of every cycle whose
                        min_duration_min <= watch_duration_min
  implied_cycle       = number of cycles unlocked by watch duration

Rules (a user-day is abnormal if any fires):
  CLAIM_EXCEEDS_CYCLE     coins_claimed > allowed_by_cycle
  CLAIM_EXCEEDS_DURATION  coins_claimed > allowed_by_duration
  WITHDRAW_COUNT_GT_1     withdraw_count > 1  (R3; can be switched off with CHECK_MULTI_WITHDRAW)
  CYCLE_EXCEEDS_DEFINED   max_cycle > number of defined cycles
  CYCLE_DURATION_MISMATCH max_cycle > implied_cycle (e.g. cycle 5 after 1 min)

abnormal_coins = max(0, coins_claimed - min(allowed_by_cycle, allowed_by_duration)).
Withdraw-only violations therefore report 0 abnormal coins.

The multi-withdraw rule is ON for the hackathon, which runs on the whitebox team's dummy data (decided
2026-12-09). The real withdraw source is not confirmed, so set CHECK_MULTI_WITHDRAW = False
if the rule must be switched off; the withdraw_count input is unaffected.
"""
from __future__ import annotations

from .config import CycleRuleSet
from . import viewing
from .contract import AbnormalCase, UserDay

SOURCE = "whitebox"
CHECK_MULTI_WITHDRAW = True  # R3; the real withdraw source is unconfirmed, the dummy data has it


def allowances(user_day: UserDay, ruleset: CycleRuleSet):
    """Return (rules, allowed_by_cycle, allowed_by_duration, implied_cycle)."""
    rules = ruleset.rules_for(user_day.segment, user_day.grass_date)
    allowed_by_cycle = sum(r.max_coin for r in rules if r.cycle_no <= user_day.max_cycle)
    unlocked = [r for r in rules if r.min_duration_min <= user_day.watch_duration_min]
    return rules, allowed_by_cycle, sum(r.max_coin for r in unlocked), len(unlocked)


def evaluate(user_day: UserDay, ruleset: CycleRuleSet) -> AbnormalCase | None:
    rules, allowed_by_cycle, allowed_by_duration, implied_cycle = allowances(user_day, ruleset)

    violated: list[str] = []
    notes: list[str] = []
    if user_day.coins_claimed > allowed_by_cycle:
        violated.append("CLAIM_EXCEEDS_CYCLE")
        notes.append(
            f"claimed {user_day.coins_claimed} > {allowed_by_cycle} allowed for cycle {user_day.max_cycle}"
        )
    if user_day.coins_claimed > allowed_by_duration:
        violated.append("CLAIM_EXCEEDS_DURATION")
        notes.append(
            f"claimed {user_day.coins_claimed} > {allowed_by_duration} allowed for "
            f"{user_day.watch_duration_min:g} min watched"
        )
    if CHECK_MULTI_WITHDRAW and user_day.withdraw_count > 1:
        violated.append("WITHDRAW_COUNT_GT_1")
        notes.append(f"{user_day.withdraw_count} withdrawals in one day")
    if user_day.max_cycle > len(rules):
        violated.append("CYCLE_EXCEEDS_DEFINED")
        notes.append(f"cycle {user_day.max_cycle} but only {len(rules)} cycles defined")
    if user_day.max_cycle > implied_cycle:
        violated.append("CYCLE_DURATION_MISMATCH")
        notes.append(
            f"reached cycle {user_day.max_cycle} but watch time only unlocks cycle {implied_cycle}"
        )

    v_codes, v_notes = viewing.evaluate_viewing(user_day)
    violated += v_codes
    notes += v_notes

    if not violated:
        return None
    excess = max(0, user_day.coins_claimed - min(allowed_by_cycle, allowed_by_duration))
    if v_codes:  # coins claimed without real viewing count as abnormal too
        excess = max(excess, int(user_day.coins_claimed * viewing.unwatched_share(user_day)))
    return AbnormalCase(
        grass_date=user_day.grass_date,
        user_id=user_day.user_id,
        source=SOURCE,
        rules_violated=";".join(violated),
        coins_claimed=user_day.coins_claimed,
        allowed_by_cycle=allowed_by_cycle,
        allowed_by_duration=allowed_by_duration,
        abnormal_coins=excess,
        detail="; ".join(notes),
    )


def evaluate_all(user_days: list[UserDay], ruleset: CycleRuleSet) -> list[AbnormalCase]:
    cases = (evaluate(ud, ruleset) for ud in user_days)
    return [c for c in cases if c is not None]

"""Blackbox detector interface (owner: the blackbox team).

The model learns fraud patterns the whitebox rules do not cover. Plug in any
implementation of `BlackboxDetector`; the pipeline only needs AbnormalCase rows
back, with source="blackbox" and rules_violated set to the model name/version.

Candidate features per user-day: coins_claimed, coins_withdrawn, max_cycle,
scroll_depth, watch_duration_min. Note scroll depth is only meaningful to the
model: the whiteboard says 1 scroll is at most ~2 minutes.
"""
from __future__ import annotations

import json
import statistics
from typing import Protocol

from . import whitebox
from .contract import AbnormalCase, UserDay


class BlackboxDetector(Protocol):
    def detect(self, user_days: list[UserDay]) -> list[AbnormalCase]: ...


class NullBlackbox:
    """Placeholder until the trained model is delivered: flags nothing."""

    def detect(self, user_days: list[UserDay]) -> list[AbnormalCase]:
        return []


class DummyBlackbox:
    """DEMO ONLY: hand-written heuristics standing in for the trained model.

    Flags two patterns the whitebox rules cannot see, and explains each one with
    the user's value next to what is typical that day:
      - bot-like: long watch time with almost no scrolling
      - threshold hugging: claims exactly a cycle's cap right after the minimum
        watch time for that cycle
    Replace with the real model; keep the same output shape (see `reasons`).
    """

    NAME = "dummy_blackbox_v0"

    def __init__(self, ruleset):
        self.ruleset = ruleset

    def detect(self, user_days: list[UserDay]) -> list[AbnormalCase]:
        by_day: dict = {}
        for ud in user_days:
            by_day.setdefault(ud.grass_date, []).append(ud)
        cases: list[AbnormalCase] = []
        for uds in by_day.values():
            rates = [u.scroll_depth / u.watch_duration_min for u in uds if u.watch_duration_min >= 5]
            typical = statistics.median(rates) if rates else 0.0
            for u in uds:
                reasons = []
                rate = u.scroll_depth / u.watch_duration_min if u.watch_duration_min else 0.0
                if u.watch_duration_min >= 20 and typical and rate < typical / 4:
                    reasons.append({
                        "feature": "scroll_depth_per_min", "value": round(rate, 3),
                        "typical": round(typical, 3),
                        "text": f"Only {u.scroll_depth} scrolls in {u.watch_duration_min:g} min of watching "
                                f"({rate:.2f}/min); typical users scroll {typical:.2f}/min",
                    })
                rules, _, by_duration, _ = whitebox.allowances(u, self.ruleset)
                for r in rules:
                    margin = u.watch_duration_min - r.min_duration_min
                    if 0 <= margin <= 0.5 and u.coins_claimed >= 50000 and u.coins_claimed == by_duration:
                        reasons.append({
                            "feature": "threshold_hugging", "value": round(margin, 2), "typical": None,
                            "text": f"Claimed exactly the cap ({u.coins_claimed:,} coins) only {margin:.1f} min "
                                    f"after the {r.min_duration_min:g}-min threshold for cycle {r.cycle_no}",
                        })
                        break
                if reasons:
                    cases.append(AbnormalCase(
                        grass_date=u.grass_date, user_id=u.user_id, source="blackbox",
                        rules_violated=self.NAME, coins_claimed=u.coins_claimed,
                        allowed_by_cycle=None, allowed_by_duration=None,
                        abnormal_coins=u.coins_claimed // 2,  # demo estimate: half of the claim
                        detail="; ".join(r["text"] for r in reasons),
                        reasons=json.dumps(reasons),
                    ))
        return cases


BLACKBOX_CHOICES = ("none", "dummy", "llm")


def make_detector(name: str, ruleset) -> BlackboxDetector:
    if name == "dummy":
        return DummyBlackbox(ruleset)
    if name == "llm":  # needs OPENAI_API_KEY; see cfd/llm_blackbox.py
        from .llm_blackbox import LLMBlackbox
        return LLMBlackbox.from_env(ruleset)
    return NullBlackbox()

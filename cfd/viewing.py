"""Viewing-vs-claim rules (owner: the blackbox team). Compare what a user CLAIMED with their REAL
Short Drama (SD) viewing that day (`mkt_fraud_sd_dummy_sd_user_1d.wt_min_1d`).

Thresholds are the blackbox team's candidate rules r1-r4, applied on the RAW values:
  claim_min   = drama_watch_duration_min_1d  (UserDay.watch_duration_min, unchanged)
  circles     = finish_circle_cnt_drama_task_1d before our 1-4 scaling (UserDay.raw_cycles)
  claim_amt   = drama_watch_reward_claimed_amt_1d before our coin scaling (UserDay.raw_coins)
  sd_min      = real SD minutes; a missing SD row counts as 0 (its query's COALESCE)

ONE rule, CLAIM_VS_REAL_VIEWING (shown as R2 in the UI), which fires when ANY of its four tests matches
(the detail text names the tests that matched):
  no real viewing       sd_min = 0
  claimed time          claim_min >= 10 and sd_min < 0.2 * claim_min
  many cycles           circles >= 20 and sd_min < 10
  many coins            claim_amt >= 1000 and sd_min < 5

Only runs when the input provides `sd_watch_min` (viewing format); other formats skip it.
Abnormal coins for the real-viewing rule = coins claimed x share of claimed minutes with no real
viewing = coins_claimed x max(0, 1 - sd_min / claim_min). No real viewing therefore reports all coins.
"""
from __future__ import annotations

from .contract import UserDay

MIN_CLAIM_MIN = 10      # V2: claimed minutes at least this
MAX_VIEWING_RATIO = 0.2         # V2: real viewing under this share of claimed minutes
MIN_CIRCLES = 20    # V3
MAX_SD_MIN_FOR_CIRCLES = 10
MIN_COINS = 1000    # V4
MAX_SD_MIN_FOR_COINS = 5


def evaluate_viewing(ud: UserDay) -> tuple[list[str], list[str]]:
    """Return (rule codes, notes); empty when the input has no SD data."""
    if ud.sd_watch_min is None:
        return [], []
    sd, claim = ud.sd_watch_min, ud.watch_duration_min
    circles = ud.raw_cycles if ud.raw_cycles is not None else ud.max_cycle
    amt = ud.raw_coins if ud.raw_coins is not None else ud.coins_claimed
    notes: list[str] = []
    if sd == 0:
        notes.append("no real SD viewing that day")
    if claim >= MIN_CLAIM_MIN and sd < MAX_VIEWING_RATIO * claim:
        notes.append(f"claimed {claim:g} min but really viewed {sd:g} min")
    if circles >= MIN_CIRCLES and sd < MAX_SD_MIN_FOR_CIRCLES:
        notes.append(f"{circles:g} cycles with only {sd:g} min real viewing")
    if amt >= MIN_COINS and sd < MAX_SD_MIN_FOR_COINS:
        notes.append(f"{amt:g} source coins with only {sd:g} min real viewing")
    return (["CLAIM_VS_REAL_VIEWING"] if notes else []), notes


def unwatched_share(ud: UserDay) -> float:
    if ud.sd_watch_min is None or ud.watch_duration_min <= 0:
        return 1.0 if ud.sd_watch_min == 0 else 0.0
    return max(0.0, 1.0 - ud.sd_watch_min / ud.watch_duration_min)

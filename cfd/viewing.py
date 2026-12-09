"""Viewing-vs-claim rules (owner: Kak Juli). Compare what a user CLAIMED with their REAL
Short Drama (SD) viewing that day (`mkt_fraud_sd_dummy_sd_user_1d.wt_min_1d`).

Thresholds are Kak Juli's candidate rules r1-r4, applied on her RAW values:
  claim_min   = drama_watch_duration_min_1d  (UserDay.watch_duration_min, unchanged)
  circles     = finish_circle_cnt_drama_task_1d before our 1-4 scaling (UserDay.raw_cycles)
  claim_amt   = drama_watch_reward_claimed_amt_1d before our coin scaling (UserDay.raw_coins)
  sd_min      = real SD minutes; a missing SD row counts as 0 (her query's COALESCE)

  V1 NO_REAL_VIEWING        sd_min = 0
  V2 CLAIM_TIME_VS_VIEWING  claim_min >= 10 and sd_min < 0.2 * claim_min
  V3 CYCLES_VS_VIEWING      circles >= 20 and sd_min < 10
  V4 COINS_VS_VIEWING       claim_amt >= 1000 and sd_min < 5

Only runs when the input provides `sd_watch_min` (kakjuli format); other formats skip it.
Abnormal coins for these rules = coins claimed x share of claimed minutes with no real
viewing = coins_claimed x max(0, 1 - sd_min / claim_min). V1 therefore reports all coins.
"""
from __future__ import annotations

from .contract import UserDay

V1_MIN_CLAIM = 10      # V2: claimed minutes at least this
V2_RATIO = 0.2         # V2: real viewing under this share of claimed minutes
V3_MIN_CIRCLES = 20    # V3
V3_MAX_SD_MIN = 10
V4_MIN_COINS = 1000    # V4
V4_MAX_SD_MIN = 5


def evaluate_viewing(ud: UserDay) -> tuple[list[str], list[str]]:
    """Return (rule codes, notes); empty when the input has no SD data."""
    if ud.sd_watch_min is None:
        return [], []
    sd, claim = ud.sd_watch_min, ud.watch_duration_min
    circles = ud.raw_cycles if ud.raw_cycles is not None else ud.max_cycle
    amt = ud.raw_coins if ud.raw_coins is not None else ud.coins_claimed
    codes: list[str] = []
    notes: list[str] = []
    if sd == 0:
        codes.append("NO_REAL_VIEWING")
        notes.append("no real SD viewing that day")
    if claim >= V1_MIN_CLAIM and sd < V2_RATIO * claim:
        codes.append("CLAIM_TIME_VS_VIEWING")
        notes.append(f"claimed {claim:g} min but really viewed {sd:g} min")
    if circles >= V3_MIN_CIRCLES and sd < V3_MAX_SD_MIN:
        codes.append("CYCLES_VS_VIEWING")
        notes.append(f"{circles:g} cycles with only {sd:g} min real viewing")
    if amt >= V4_MIN_COINS and sd < V4_MAX_SD_MIN:
        codes.append("COINS_VS_VIEWING")
        notes.append(f"{amt:g} source coins with only {sd:g} min real viewing")
    return codes, notes


def unwatched_share(ud: UserDay) -> float:
    if ud.sd_watch_min is None or ud.watch_duration_min <= 0:
        return 1.0 if ud.sd_watch_min == 0 else 0.0
    return max(0.0, 1.0 - ud.sd_watch_min / ud.watch_duration_min)

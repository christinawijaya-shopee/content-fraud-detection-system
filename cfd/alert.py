"""Daily fraud summary for one date, sent to the Seatalk group.

Dry-run by default; nothing is sent unless `--send` is given.

    python -m cfd.alert --input data/claims_v1 --format claims --date 2026-12-09
    python -m cfd.alert --input data/claims_v1 --format claims --date 2026-12-09 --send

The message has no data label by default (the group is the team's hackathon group). To add
a prefix such as "DUMMY DATA", set SEATALK_DATA_LABEL.
"""
from __future__ import annotations

import argparse
import dataclasses
from datetime import date
from pathlib import Path

from . import seatalk, whitebox
from .blackbox import BLACKBOX_CHOICES, make_detector
from .llm_blackbox import BlackboxError
from .config import load_cycle_rules
from .contract import AbnormalCase
from .loaders import FORMATS, load_input
from .report import DEFAULT_COIN_SCALE, format_seatalk, format_seatalk_clear, summarize

DEFAULT_LABEL = ""  # no prefix by default; set SEATALK_DATA_LABEL to add one


def build_message(day: date, cases: list[AbnormalCase], label: str = DEFAULT_LABEL, coin_scale: int = 1) -> str:
    day_cases = [c for c in cases if c.grass_date == day]
    summaries = summarize(day_cases)
    prefix = f"[{label}] " if label else ""
    if not summaries:
        return prefix + format_seatalk_clear(day)
    summary = dataclasses.replace(summaries[0], abnormal_coins=summaries[0].abnormal_coins * coin_scale)
    text = prefix + format_seatalk(summary, day_cases)
    if coin_scale != 1:
        text += f"\n\nNote: coin amounts are shown at demo scale x{coin_scale} (dummy data)."
    return text


def label_from_env(env: dict[str, str]) -> str:
    return env.get("SEATALK_DATA_LABEL", DEFAULT_LABEL)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Send one day's fraud summary to Seatalk (dry-run unless --send).")
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--format", choices=FORMATS, default="csv")
    p.add_argument("--rules", type=Path, default=Path("config/cycle_rules.csv"))
    p.add_argument("--blackbox", choices=BLACKBOX_CHOICES, default="none")
    p.add_argument("--coin-scale", type=int, default=DEFAULT_COIN_SCALE, help="demo display scale for coin amounts (1 = real)")
    p.add_argument("--sample-pct", type=float, default=1, help="viewing/all formats: keep this %% of the blackbox team's users")
    p.add_argument("--date", help="YYYY-MM-DD; default: the latest date in the data")
    p.add_argument("--send", action="store_true", help="actually send (otherwise dry run)")
    args = p.parse_args(argv)

    ruleset = load_cycle_rules(args.rules)
    user_days = load_input(args.input, args.format, ruleset, args.sample_pct)
    day = date.fromisoformat(args.date) if args.date else max(ud.grass_date for ud in user_days)
    cases = whitebox.evaluate_all(user_days, ruleset)
    try:
        detector = make_detector(args.blackbox, ruleset)
        cases += detector.detect_day(day, user_days) if hasattr(detector, "detect_day") else detector.detect(user_days)
    except BlackboxError as exc:
        raise SystemExit(f"blackbox failed, nothing sent: {exc}")
    env = seatalk.load_env()
    message = build_message(day, cases, label_from_env(env), args.coin_scale)
    if not args.send:
        print("DRY RUN, nothing sent. Message would be:\n" + message)
        return
    url = env.get("SEATALK_WEBHOOK_URL")
    if not url:
        raise SystemExit("SEATALK_WEBHOOK_URL is not set (see .env.example)")
    print("Seatalk response:", seatalk.send_text(url, message))


if __name__ == "__main__":
    main()

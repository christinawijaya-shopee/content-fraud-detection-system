"""Daily fraud summary for one date, sent to the Seatalk group.

Dry-run by default; nothing is sent unless `--send` is given.

    python -m cfd.alert --input data/tisa_dummy --format tisa --date 2026-12-09
    python -m cfd.alert --input data/tisa_dummy --format tisa --date 2026-12-09 --send

The message starts with a data label (default "DUMMY DATA", override with the
SEATALK_DATA_LABEL setting; set it empty for real data) so dummy results are never
mistaken for real fraud.
"""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from . import seatalk, whitebox
from .blackbox import make_detector
from .config import load_cycle_rules
from .contract import AbnormalCase
from .loaders import FORMATS, load_input
from .report import format_seatalk, summarize

DEFAULT_LABEL = "DUMMY DATA"


def build_message(day: date, cases: list[AbnormalCase], label: str = DEFAULT_LABEL) -> str:
    day_cases = [c for c in cases if c.grass_date == day]
    summaries = summarize(day_cases)
    prefix = f"[{label}] " if label else ""
    if not summaries:
        return f"{prefix}[Coin fraud] {day.isoformat()}\nNo abnormal users detected."
    return prefix + format_seatalk(summaries[0], day_cases)


def label_from_env(env: dict[str, str]) -> str:
    return env.get("SEATALK_DATA_LABEL", DEFAULT_LABEL)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Send one day's fraud summary to Seatalk (dry-run unless --send).")
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--format", choices=FORMATS, default="csv")
    p.add_argument("--rules", type=Path, default=Path("config/cycle_rules.csv"))
    p.add_argument("--blackbox", choices=["none", "dummy"], default="none")
    p.add_argument("--date", help="YYYY-MM-DD; default: the latest date in the data")
    p.add_argument("--send", action="store_true", help="actually send (otherwise dry run)")
    args = p.parse_args(argv)

    ruleset = load_cycle_rules(args.rules)
    user_days = load_input(args.input, args.format)
    cases = whitebox.evaluate_all(user_days, ruleset) + make_detector(args.blackbox, ruleset).detect(user_days)
    day = date.fromisoformat(args.date) if args.date else max(ud.grass_date for ud in user_days)
    env = seatalk.load_env()
    message = build_message(day, cases, label_from_env(env))
    if not args.send:
        print("DRY RUN, nothing sent. Message would be:\n" + message)
        return
    url = env.get("SEATALK_WEBHOOK_URL")
    if not url:
        raise SystemExit("SEATALK_WEBHOOK_URL is not set (see .env.example)")
    print("Seatalk response:", seatalk.send_text(url, message))


if __name__ == "__main__":
    main()

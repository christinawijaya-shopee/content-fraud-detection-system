"""Daily run: load data and rules, run whitebox + blackbox, write outputs.

Nothing is sent to Seatalk; messages are written to a local file (dry-run sink)
until sending is explicitly wired up.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import whitebox
from .blackbox import BlackboxDetector, NullBlackbox, make_detector
from .config import load_cycle_rules
from .contract import AbnormalCase, write_cases
from .loaders import FORMATS, load_input
from .report import format_seatalk, summarize


def run(
    input_csv: Path,
    rules_csv: Path,
    out_dir: Path,
    detector: BlackboxDetector | None = None,
    fmt: str = "csv",
) -> list[AbnormalCase]:
    ruleset = load_cycle_rules(rules_csv)  # raises on invalid config; nothing is written
    user_days = load_input(input_csv, fmt)
    cases = whitebox.evaluate_all(user_days, ruleset)
    cases += (detector or NullBlackbox()).detect(user_days)

    out_dir.mkdir(parents=True, exist_ok=True)
    write_cases(cases, out_dir / "abnormal_cases.csv")
    messages = [format_seatalk(s, cases) for s in summarize(cases)]
    (out_dir / "seatalk_dry_run.txt").write_text("\n\n".join(messages) + "\n", encoding="utf-8")
    return cases


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Run coin fraud detection for the given data.")
    p.add_argument("--input", type=Path, required=True, help="user-day CSV, or the Tisa tables directory with --format tisa")
    p.add_argument("--format", choices=FORMATS, default="csv")
    p.add_argument("--rules", type=Path, default=Path("config/cycle_rules.csv"))
    p.add_argument("--out-dir", type=Path, default=Path("out"))
    p.add_argument("--blackbox", choices=["none", "dummy"], default="none")
    args = p.parse_args(argv)
    detector = make_detector(args.blackbox, load_cycle_rules(args.rules))
    cases = run(args.input, args.rules, args.out_dir, detector, args.format)
    print(f"{len(cases)} abnormal user-days written to {args.out_dir}")


if __name__ == "__main__":
    main()

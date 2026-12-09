"""Write the committed 1% sample of the blackbox team's tables (same users on every day).

  python scripts/make_viewing_sample.py [--pct 1]
Reads data/viewing_full/ (full export, git-ignored) and writes data/viewing_sample/ with the same file
names and columns. The user choice is the loader's own hash (cfd.loaders._kept), so loading the sample
at the default --sample-pct 1 gives exactly what loading the full files at 1% gives.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cfd.loaders import VIEWING_FILES, _kept  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--src", type=Path, default=Path("data/viewing_full"))
    p.add_argument("--dst", type=Path, default=Path("data/viewing_sample"))
    p.add_argument("--pct", type=float, default=1)
    a = p.parse_args()
    a.dst.mkdir(parents=True, exist_ok=True)
    for name in VIEWING_FILES:
        n = kept = 0
        with open(a.src / name, newline="", encoding="utf-8-sig") as fi, \
             open(a.dst / name, "w", newline="", encoding="utf-8") as fo:
            reader = csv.DictReader(fi)
            writer = csv.DictWriter(fo, fieldnames=reader.fieldnames, quoting=csv.QUOTE_ALL)
            writer.writeheader()
            for row in reader:
                n += 1
                if _kept(row["user_id"].strip(), a.pct):
                    writer.writerow(row)
                    kept += 1
        print(f"{name}: kept {kept} of {n} rows")


if __name__ == "__main__":
    main()

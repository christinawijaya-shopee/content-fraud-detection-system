# content-fraud-detection-system
Content Fraud Detection System for Shopee ID BI Hackathon

Detects abnormal coin claims per user per day. Two detectors feed one output:

- **Whitebox** (`cfd/whitebox.py`): deterministic rules, driven by the table in `config/cycle_rules.csv`.
- **Blackbox** (`cfd/blackbox.py`): interface for the learned detector. Currently a stub that flags nothing.
- **Outputs**: `out/abnormal_cases.csv` (dashboard feed) and `out/seatalk_dry_run.txt` (Seatalk message text; nothing is sent).

## Run

```powershell
python scripts/make_dummy_data.py data/dummy_user_days.csv
python -m cfd.pipeline --input data/dummy_user_days.csv --out-dir out
python -m unittest discover -s tests -t .
```

Everything at once (all datasets in `data/`, one dashboard, AI blackbox when `OPENAI_API_KEY` is set): `python -m cfd.server`. Add `--demo` to also post each day's summary to Seatalk when a replay finishes.

Kak Juli's tables (CSV exports in `data/kak_juli/`, git-ignored) run with `--format kakjuli --sample-pct 10`; see AGENTS.md for the hackathon scaling.

Tisa's dummy tables (30 days) run with `--format tisa` and a directory:

```powershell
python -m cfd.server --input data/tisa_dummy --format tisa --port 8000
```

Python 3 standard library only; no installs needed.

## Dashboard

```powershell
python -m cfd.server --input data/dummy_user_days.csv --port 8000
```

Open http://127.0.0.1:8000/. The page (`web/index.html`) is Viana's design wired to a small JSON API (`/api/dates`, `/api/day?date=YYYY-MM-DD`, `/api/status`). The input CSV and `config/cycle_rules.csv` are re-read when they change; if a new file is invalid the last valid data keeps being served and the page shows an error banner. The server only listens on localhost.

**Blackbox demo:** add `--blackbox dummy` to the server (or pipeline) command to include a stand-in blackbox. It is NOT a trained model, just two hand-written patterns (long watch with almost no scrolling; claiming exactly a cycle's cap right after its minimum watch time) so the ML badge and reasons can be shown. Click any row in the table to expand **Why flagged**: rule text for whitebox rows, the model's reasons (value vs typical) for ML rows. The reason format is the `reasons` field in `cfd/contract.py`; the real model should fill the same field. Settings has a *Show* filter (All / Rule-based only / Blackbox only).

**Replay (demo mode):** since the hackathon has no live data feed, *Play* replays the selected date's abnormal users one user at a time, in input-file order, as if they were arriving live. KPIs grow with the replay, newest rows are highlighted on top, and it stops when the day is complete. *Settings* sets the speed (time per user), the Show filter and rows shown; *Reset replay* shows the full day again. Changing the date stops the replay. `scripts/make_dummy_data.py` creates about 30 abnormal users per day.

KPI definitions: *Active earners* = users with coins claimed > 0 that day. *Abnormal coins* = excess over the lowest allowance. *Withdrawn by abnormal user* = per user, the smaller of coins withdrawn and the excess. Coins are shown as Rp at 1 coin = Rp 1, as in the original design (assumption, please confirm).

## Changing the cycle rules

Edit `config/cycle_rules.csv`. To change a rule from a date onward, set `effective_to` on the old rows and add new rows with a new `effective_from`. Add a `segment` value for per-segment rules; `ALL` is the fallback. Invalid tables (cycle gaps, non-increasing durations) are rejected and nothing runs.

## Input contract (`UserDay`, one row per user per day)

`grass_date, user_id, segment, max_cycle, watch_duration_min, coins_claimed, coins_withdrawn, withdraw_count, scroll_depth`

This schema is an assumption until the real CSV arrives; adjust `cfd/contract.py` to match it.

## Whitebox rules

See the docstring in `cfd/whitebox.py` for exact definitions. In short, a user-day is abnormal if coins claimed exceed the cumulative allowance by cycle reached or by watch duration, if there is more than one withdrawal, if the cycle is not defined, or if the cycle reached is higher than the watch time unlocks.

**AI blackbox:** `--blackbox llm` uses the OpenAI API (key in `.env`, see `.env.example`) with `config/blackbox_kb.md`. Costs money per run (cached in `cache/`), sends anonymised numeric features only. Experimental: on Tisa's dummy data it flags many normal users.

## Deploy (live server)

The app is the Python standard library only (no `pip install`). To serve it beyond your own machine:

```
set CFD_ACCESS_PASSWORD=...   # required with --host 0.0.0.0; browsers ask for it (any user name)
set OPENAI_API_KEY=...        # optional: AI blackbox + Ask AI
python -m cfd.server --host 0.0.0.0 --port 8000        # add --demo to let it post to Seatalk
```

Or with Docker (not tested yet): see the `Dockerfile` at the top of the repo. Notes:
- Secrets come from environment variables on the host; `.env` is never copied into the image.
- Mount `cache/` as a volume so AI results survive restarts (otherwise each date is re-run).
- `data/kak_juli/` (full, 93 MB) is git-ignored, but a 1% sample is committed in `data/kak_juli_sample/` and used automatically, so a fresh checkout or image already has Kak Juli's data at the default settings.
- Do not use `--demo` / `--allow-seatalk-send` on a link others can open.

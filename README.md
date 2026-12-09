# Coin Fraud Alert (TAXI in CFD)

Content Fraud Detection System for the Shopee ID BI Hackathon. It finds abnormal Watch & Earn coin claims per user per day and shows them on a dashboard, with a daily Seatalk summary.

> **Everything here runs on dummy data.** There is no connection to real data, and no number is a real fraud result. Coin amounts on the dashboard and in the Seatalk message are shown at a **demo scale** (x50 by default) so the dummy impact reads realistically; the page and the message say so.

## Quick start

Python 3 standard library only, no installs. From this folder:

```powershell
python -m cfd.server
```

Open http://127.0.0.1:8000/. This loads all the dummy data at once (70 days, 2026-10-01 to 2026-12-09) and turns on the AI blackbox when `OPENAI_API_KEY` is set in `.env` (see `.env.example`). Seatalk sending stays **off**.

```powershell
python -m cfd.server --demo
```

Same, plus Seatalk: the send button is enabled and each day's summary is posted to the Seatalk group when its replay finishes (once per date per run, at most one send a minute). Do not use it on a link others can open.

Useful flags: `--port`, `--blackbox none|dummy|llm`, `--coin-scale 1` (show measured values), `--sample-pct N` (share of Kak Juli's users), `--no-assistant`. Run `python -m cfd.server --help` for all of them.

Tests: `python -m unittest discover -s tests -t .`

## How it works

Two detectors feed one output:

- **Whitebox** (`cfd/whitebox.py`, `cfd/viewing.py`): deterministic rules driven by the cycle table in `config/cycle_rules.csv`.
- **Blackbox** (`cfd/llm_blackbox.py`): an OpenAI model that applies the fraud patterns in `config/blackbox_kb.md` (distilled from Kak Juli's Data Studio v5 analysis) to new data. It only looks at user-days the whitebox passed, so it adds suggestions and never changes the rules' results.

A user flagged by several rules, or by both detectors, counts once.

### Whitebox rules

| Shown as | Rule | Meaning |
| --- | --- | --- |
| R1 | `CLAIM_EXCEEDS_CYCLE` | Coins claimed > cumulative max coin of the cycle reached |
| R2 | `CLAIM_EXCEEDS_DURATION` | Coins claimed > cumulative max coin the watch time unlocks |
| R2 | `CLAIM_VS_REAL_VIEWING` | Claimed minutes, cycles or coins far above the user's real viewing (Kak Juli's four checks; needs real-viewing data). A separate rule in the logic, shown as R2 for now |
| R3 | `WITHDRAW_COUNT_GT_1` | More than one successful drama withdraw in a day |
| R4 | `CYCLE_EXCEEDS_DEFINED` | Cycle reached is not in the rule table |
| R5 | `CYCLE_DURATION_MISMATCH` | Cycle reached is higher than the watch time unlocks |
| ML | blackbox | Flagged by the AI blackbox. A suggestion for an analyst to check, not proof |

Exact definitions are in the docstrings of `cfd/whitebox.py` and `cfd/viewing.py`. Cycle minutes and coins are cumulative: 5 / 20 / 65 / 165 minutes and 400 / 50,400 / 125,400 / 225,400 coins.

**Abnormal coins** = coins claimed above the lower of the cycle and watch-time allowances; for the real-viewing rule, coins claimed times the share of claimed minutes with no real viewing. 1 coin = Rp 1.

### Changing the cycle rules

Edit `config/cycle_rules.csv`. To change a rule from a date onward, set `effective_to` on the old rows and add new rows with a new `effective_from`. Add a `segment` value for per-segment rules; `ALL` is the fallback. Invalid tables (cycle gaps, non-increasing durations) are rejected and nothing runs.

## Data

`python -m cfd.server` uses `--format all`, which merges these parts of `data/`:

| Folder | What | Notes |
| --- | --- | --- |
| `tisa_dummy/` | Tisa's dummy tables v1, 30 days | Our rules match her answer key on every row |
| `tisa_dummy_v2/` | Tisa's dummy tables v2, 40 days | Includes "probe" fraudsters just over the limit; matches her key on every row |
| `kak_juli_sample/` | 1% sample of Kak Juli's tables | Used when the full export `kak_juli/` (about 93 MB, git-ignored) is absent |

Kak Juli's tables are scaled for the hackathon: cycles are derived from her claimed minutes using our cycle table (0 to 4), and coins are capped at our limits. Fraud on that data is caught by the real-viewing rule. See `AGENTS.md` for the exact mapping and results. A (date, user) pair must be unique across parts.

Other formats: `--format csv` (one row per user-day, `cfd/contract.py`), `--format tisa` (one Tisa directory), `--format kakjuli` (Kak Juli's directory). `scripts/make_dummy_data.py` creates the small generated CSV, and `scripts/make_kakjuli_sample.py` rebuilds the committed sample from the full export.

## Dashboard

The page (`web/index.html`, Viana's design) talks to a small JSON API (`/api/dates`, `/api/day`, `/api/range`, `/api/status`).

- **Replay (demo mode):** *Play* replays the selected date's abnormal users one at a time, as if they arrived live. It starts automatically once a day is ready. KPIs grow with the replay.
- **Date range:** From and to pickers show cumulative totals for the selected period.
- **Settings:** speed, the *Show* filter (all, rule-based only, blackbox only) and rows shown (default All). *Reset replay* shows the full day.
- **Why flagged:** click a row to see the rule text, or the model's reasons for ML rows.
- **AI blackbox loading:** a taxi animation shows while the AI runs for a date. The first time a date is opened it can take a minute or two; results are cached in `cache/`.
- **Ask AI:** a chat panel with a section picker that explains terms and rows, and suggests a recommended action. Needs `OPENAI_API_KEY`; turn off with `--no-assistant`.
- **Send to Seatalk:** only with `--allow-seatalk-send` or `--demo`.

KPIs: *Active earners* = users with coins claimed > 0. *Abnormal coins* = excess over the allowance. *Withdrawn by abnormal user* = per user, the smaller of coins withdrawn and the excess.

## Seatalk

`python -m cfd.alert --input data --format all --date 2026-12-09` prints the day's summary as a dry run; add `--send` to post it. The webhook, signing secret and data label come from `.env`. The message ends with a dashboard link placeholder: set `DASHBOARD_URL` in `cfd/report.py` after deploying.

## AI blackbox

`--blackbox llm` (the default when a key is set) sends only anonymised numeric features to the OpenAI API, with row ids in place of user ids. It costs tokens per new date and is capped by `LLM_MAX_CALLS`. The model defaults to `gpt-5.4` (`BLACKBOX_MODEL`).

Blind test on Kak Juli's data (her rules switched off, one day, 2% sample): about 85% of labelled fraud caught with 3 false positives. The labels come from a curated generator and LLM output can vary between runs, so this is not production accuracy. Run it with `python scripts/eval_kakjuli_llm.py` (costs tokens).

## Deploy (live server)

To serve beyond your own machine:

```powershell
$env:CFD_ACCESS_PASSWORD = "..."   # required with --host 0.0.0.0; browsers ask for it (any user name)
$env:OPENAI_API_KEY = "..."        # optional: AI blackbox and Ask AI
python -m cfd.server --host 0.0.0.0 --port 8000
```

Or with Docker (not tested yet): see the `Dockerfile`.

- Secrets come from environment variables on the host; `.env` is never copied into the image.
- Mount `cache/` as a volume so AI results survive restarts.
- Keep Seatalk sending off (no `--demo`) on a link others can open.

## Project notes

`AGENTS.md` has the architecture, data contract, decisions, test commands and open items for the team.

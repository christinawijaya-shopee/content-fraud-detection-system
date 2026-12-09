# AGENTS.md

Shared context for anyone (human or AI session) working in this repo. Read it before changing code. Keep it current: when you add an entry point, schema or decision, update this file in the same change.

## What this is

**Coin Fraud Alert** ("TAXI in CFD") for the Shopee ID BI Hackathon. It detects abnormal coin claims in Watch & Earn, per user per day, and shows them on a dashboard and in a Seatalk message.

Why it matters (from the team whiteboard): P0 is direct loss, for example a coin case that lost about 6M. P1 is later loss through programs (superstar and creator programs). Whitebox catches known abuse, blackbox catches patterns nobody wrote a rule for.

**The hackathon runs on dummy data.** There is no real data connection. The dashboard replays dummy days as if they were live. Do not describe any number here as a real fraud result.

## Team and ownership

| Part | Owner |
| --- | --- |
| Whitebox data and logic | Tisa |
| Blackbox model | Kak Juli |
| UI design | Viana |
| Integration and website | the repo owner (Christina) |

Real dummy CSV and its column names will be provided by the team later. When it arrives, adjust `cfd/contract.py` (see "Input contract"). Scope is the ID market only.

## How to run

Python 3 standard library only. Nothing to install. (pytest is not installed; tests use `unittest`.)

```powershell
python scripts/make_dummy_data.py data/dummy_user_days.csv      # regenerate dummy input (seeded, deterministic)
python -m cfd.pipeline --input data/dummy_user_days.csv --out-dir out [--blackbox dummy]
python -m cfd.server   --input data/dummy_user_days.csv --port 8000 [--blackbox dummy]
python -m unittest discover -s tests -t .                       # all tests (23 at the time of writing)
```

- Dashboard: http://127.0.0.1:8000/ . The server binds to localhost only.
- The server does not hot-reload Python code: restart it after changing `cfd/`. It does re-read the CSV and `config/cycle_rules.csv` when they change, and keeps serving the last valid data if a reload fails (error shown as a banner).
- `out/` is git-ignored output (`abnormal_cases.csv`, `seatalk_dry_run.txt`).

## Architecture

```
user-day CSV ──► whitebox (rules from config/cycle_rules.csv) ─┐
                                                               ├─► AbnormalCase rows ─► api.build_day ─► web/index.html
user-day CSV ──► blackbox (interface; dummy for now) ──────────┘                      └► report.format_seatalk (dry-run text)
```

| Path | Role |
| --- | --- |
| `config/cycle_rules.csv` | Cycle rule table (data, not code). Edit this to change rules. |
| `cfd/config.py` | Loads and validates the rule table; effective dates; segment fallback. |
| `cfd/contract.py` | Shared input/output shapes: `UserDay`, `AbnormalCase`, CSV load/write. |
| `cfd/whitebox.py` | The deterministic rules (`allowances`, `evaluate`, `evaluate_all`). |
| `cfd/blackbox.py` | `BlackboxDetector` interface, `NullBlackbox`, `DummyBlackbox` (demo only), `make_detector`. |
| `cfd/report.py` | Daily summary and Seatalk message text. Nothing is sent. |
| `cfd/api.py` | Builds the dashboard payload for one day (KPIs, rows, why-flagged). |
| `cfd/server.py` | Local HTTP server: `/`, `/api/dates`, `/api/day?date=`, `/api/status`. |
| `cfd/pipeline.py` | Batch run writing `out/` files. |
| `web/index.html` | Dashboard (Viana's design, single file, no build step). |
| `scripts/make_dummy_data.py` | Seeded dummy data with planted fraud. |
| `tests/` | `unittest` tests for rules, config, API, dummy blackbox. |
| `assets/` | Logo files added by the team. Not used by the code yet. |

## The rules (whitebox)

Cycle table (default segment `ALL`):

| Cycle | Duration of the cycle (min) | Cumulative minutes (`min_duration_min` in the CSV) | Max coins of the cycle | Cumulative max coins |
| --- | --- | --- | --- | --- |
| 1 | 5 | 5 | 400 | 400 |
| 2 | 15 | 20 | 50,000 | 50,400 |
| 3 | 45 | 65 | 75,000 | 125,400 |
| 4 | 100 | 165 | 100,000 | 225,400 |

Source: Tisa's whitebox KB (`short-drama-coin-fraud-detection-rules.md`, given 2026-12-09). Both minutes and coins are **cumulative**. Finishing cycle 2 needs 5 + 15 = 20 total minutes and allows 400 + 50,000 = 50,400 coins in total. The CSV stores the cumulative minutes, so `min_duration_min` is 5, 20, 65, 165 (an earlier version of this repo wrongly used 5, 15, 45, 100). Minutes are inclusive: exactly 20 minutes unlocks cycle 2; under 5 minutes reaches no cycle and allows 0 coins. The values are for the dummy-data build and are not verified against production reward configuration.

Tisa's worked examples are tests (`test_tisa_worked_examples_with_shipped_config`): 2 min / 500 coins fraud; 5 min / 500 coins fraud; 20 min / 50,400 coins normal; 30 min / 60,000 coins fraud.

Definitions per user per day:
- `allowed_by_cycle` = cumulative coins of cycles 1..`max_cycle` reached.
- `allowed_by_duration` = cumulative coins of every cycle whose minimum watch time is met.
- A user-day is abnormal if any rule fires. Codes in code, short codes in the UI:

| UI | Code | Fires when |
| --- | --- | --- |
| R1 | `CLAIM_EXCEEDS_CYCLE` | coins claimed > `allowed_by_cycle` |
| R2 | `CLAIM_EXCEEDS_DURATION` | coins claimed > `allowed_by_duration` |
| R3 | `WITHDRAW_COUNT_GT_1` | more than 1 withdrawal that day (0 is fine) |
| R4 | `CYCLE_EXCEEDS_DEFINED` | cycle reached is not in the table (e.g. cycle 5) |
| R5 | `CYCLE_DURATION_MISMATCH` | cycle reached is higher than the watch time unlocks (e.g. cycle 5 after 1 minute, which has happened in a real fraud case) |
| ML | model name | flagged by the blackbox |

R1 to R3 are Tisa's `is_fraud_cycle_coin`, `is_fraud_duration` and `is_fraud_multi_withdraw` (`is_fraud` = any of them). R4 and R5 were added by us beyond Tisa's three rules, to cover the cycle-5-after-1-minute case; the team decided on 2026-12-09 to keep them.

Config behaviour: rows have `effective_from` / `effective_to` (inclusive) so past days replay under the rules that applied then; a `segment` column allows per-segment rules and `ALL` is the fallback; an invalid table (cycle gaps, non-increasing minutes, overlaps) is rejected, and a missing rule raises an error instead of guessing a value.

## Input contract (assumption until the real CSV arrives)

One row per user per day (`UserDay`): `grass_date, user_id, segment, max_cycle, watch_duration_min, coins_claimed, coins_withdrawn, withdraw_count, scroll_depth`. Negative values and missing columns are rejected.

Output, one row per abnormal user-day (`AbnormalCase`): `grass_date, user_id, source (whitebox|blackbox), rules_violated, coins_claimed, allowed_by_cycle, allowed_by_duration, abnormal_coins, detail, reasons`.

Definitions that matter:
- `abnormal_coins` = coins claimed above the lower of the two allowances. A withdrawal-only violation therefore shows 0.
- A user flagged by both whitebox and blackbox counts once; for coins we take the larger value (no double counting).
- Dashboard KPIs: *Active earners* = users with coins claimed > 0. *Withdrawn by abnormal user* = per user, the smaller of coins withdrawn and the excess (so it never exceeds 100%).
- Coins are shown as Rp at 1 coin = Rp 1, as in Viana's design. This is an assumption, not confirmed.

## Blackbox

Owner: Kak Juli. Plug in any class with `detect(user_days) -> list[AbnormalCase]` (see `cfd/blackbox.py`), return `source="blackbox"` and set `rules_violated` to the model name or version.

**Explainability is a requirement.** Fill `AbnormalCase.reasons` with a JSON list of `{feature, value, typical, text}`. The dashboard shows each `text` under "Why flagged" when a row is clicked, so nothing else needs to change. SHAP-style top features work well for tree models.

Candidate features: coins claimed, coins withdrawn, max cycle, scroll depth, watch duration. Whiteboard note: 1 scroll is at most about 2 minutes of watching, so scroll depth vs watch time is a useful signal.

`--blackbox dummy` uses `DummyBlackbox`, two hand-written heuristics (long watch with almost no scrolling; claiming exactly a cycle's cap right after its minimum watch time). **It is not a model.** Never present its output as ML results. The default is `--blackbox none`.

## Dashboard behaviour

- Layout is fluid (works in split screen); the table scrolls sideways in its own box on narrow widths.
- **Play** replays the selected date's abnormal users in input-file order to simulate a live feed; KPIs follow the replay; newest rows are highlighted on top; it stops when the day is complete. The replay adds **one user at a time** and the new row fades in. **Settings** has the speed (0.3 s, 0.6 s default, 1 s or 2 s per user), a Show filter (all, rule-based only, blackbox only) and rows shown. **Reset replay** shows the full day.
- Click a row to expand **Why flagged**.
- The date picker lists the dates in the data.
- The dummy data has no per-user timestamp, so replay order is just file order.

## Real data mapping (for when the dummy CSV is replaced)

From Tisa's KB. All ID tables. The first build uses dummy data, already filtered the same way (including `biz_id = 3` for coin claims, which is not in the table metadata, so the team will filter the dummy data instead).

| Input column | Real source |
| --- | --- |
| `coins_claimed` | `drama_watch_reward_claimed_amt_1d` (successful Short Drama watch-task claims only), `video.video_mart_dws_activity_content_reward_user_1d_id`, `biz_id = 3`, summed per user and day |
| `max_cycle` | `finish_circle_cnt_drama_task_1d`, same table: the highest cycle the user finished that day |
| `watch_duration_min` | `wt_min_1d`, `idecbi_mkt.content_short_drama_user_tbl_1d`, **summed per `user_id` and `grass_date`** (a user has several entrypoint rows a day) |
| `coins_withdrawn` | `drama_withdraw_amt_1d`, same reward table (an amount, not a count) |
| `withdraw_count` | `count(*)` of the withdraw rows `group by user, date` (decided 2026-12-09; the amount column alone cannot give a count) |
| `scroll_depth` | no source named yet; used only by the blackbox (Kak Juli) |

## Dummy data

`scripts/make_dummy_data.py` (seed 42): 3 days (2026-12-07 to 2026-12-09), 500 normal users a day, plus planted users, built on Tisa's cumulative minutes: 4 fixed whitebox cases (`F00001`-`F00004`), 26 random whitebox cases (`F00005`-`F00030`), and 8 blackbox-only cases (`M00001`-`M00008`). Expected result with `--blackbox dummy`: 38 abnormal users a day (30 whitebox, 8 ML) and no false positives on normal users. If you change the generator, regenerate and rerun the tests.

## Conventions

- Python standard library only unless there is a strong reason; if you add a dependency, record it here and in the README.
- Keep scoring logic deterministic and independent of the blackbox. The blackbox may add flags; it never changes whitebox results.
- Validate inputs and config; do not silently invent values. A bad new data file must not break the running dashboard.
- Never send real Seatalk messages. The current sink is a text file. Sending needs an explicit decision from the team.
- Add or update a test for any rule, config or API change, and run the full suite before saying something works. State clearly what you did not verify.
- Do not edit `data/dummy_user_days.csv` by hand; regenerate it.
- Do not commit `out/` or `__pycache__/` (already git-ignored).
- The page is a single self-contained `web/index.html`. Keep Viana's visual design (colors, cards, table) unless she or Christina asks for a change.

## Status and open questions

Done: whitebox rules and config table, shared contract, dummy data, batch pipeline, local server and API, dashboard with replay, Settings, why-flagged, ML filter, dummy blackbox, tests.

Not done / open:
- Real dummy CSV and its column names (team will provide).
- The real blackbox model and its reasons.
- Should ML-only users count any coins as "abnormal"? Today they show 0 because their claims are within the allowed amount.
- Confirm 1 coin = Rp 1.
- Whether the first non-dummy run still matches Tisa's KB: the cycle table is unverified against production reward configuration.
- Seatalk sending (message text exists, nothing is sent).
- Optional: an interface to edit the cycle rules (today: edit the CSV).
- The repo is not committed beyond the initial commit; coordinate with the team before pushing.

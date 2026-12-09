# AGENTS.md

Shared context for anyone (human or AI session) working in this repo. Read it before changing code. Keep it current: when you add an entry point, schema or decision, update this file in the same change.

## What this is

**Coin Fraud Alert** ("TAXI in CFD") for the Shopee ID BI Hackathon. It detects abnormal coin claims in Watch & Earn, per user per day, and shows them on a dashboard and in a Seatalk message.

Why it matters (from the team whiteboard): P0 is direct loss, for example a coin case that lost about 6M. P1 is later loss through programs (superstar and creator programs). Whitebox catches known abuse, blackbox catches patterns nobody wrote a rule for.

**Decided 2026-12-09: real data will not be used at all; everything is scoped to the hackathon on dummy data (the blackbox team's tables are scaled to our cycle rules, the whitebox team's v1/v2 already use them).** The open real-data questions below are kept for reference only.

**The hackathon runs on dummy data.** There is no real data connection. The dashboard replays dummy days as if they were live. Do not describe any number here as a real fraud result.

## Team and ownership

| Part | Owner |
| --- | --- |
| Whitebox data and logic | the whitebox team |
| Blackbox model | the blackbox team |
| UI design | Viana |
| Integration and website | the repo owner (Christina) |

The whitebox team's dummy tables (`data/claims_v1/`) are the main dummy data now; see "Real data mapping". Scope is the ID market only.

## How to run

Python 3 standard library only. Nothing to install. (pytest is not installed; tests use `unittest`.)

```powershell
python scripts/make_dummy_data.py data/dummy_user_days.csv      # regenerate dummy input (seeded, deterministic)
python -m cfd.pipeline --input data/dummy_user_days.csv --out-dir out [--blackbox dummy]
python -m cfd.server   --input data/dummy_user_days.csv --port 8000 [--blackbox dummy]
# The whitebox team's dummy tables (30 days, 38,111 user-days), a directory instead of one CSV:
python -m cfd.server   # one command, port 8000: EVERYTHING at once (AI blackbox when OPENAI_API_KEY is set; Seatalk sending off): data/claims_v1 + claims_v2 + viewing_full (1% of its users), 2026-10-01..2026-12-09
python -m cfd.server --blackbox llm --port 8000   # same, with the AI blackbox (needs OPENAI_API_KEY)
python -m cfd.server --demo   # same, plus Seatalk: posts the day's summary to the Seatalk group when a replay finishes (once per date per run)
python -m cfd.server   --input data/claims_v1 --format claims --port 8000
python -m cfd.server   --input data/viewing_full --format viewing --sample-pct 10 --port 8000   # the blackbox team's 1M-row tables, 10% of users
python scripts/eval_viewing.py --sample-pct 10   # our flags vs the is_fraud_label (evaluation only)
python -m cfd.pipeline --input data/claims_v1 --format claims --out-dir out
python -m cfd.alert    --input data/claims_v1 --format claims --date 2026-12-09   # DRY RUN of the Seatalk summary; add --send to really send
python -m cfd.server   --input data/claims_v1 --format claims --allow-seatalk-send # enables the dashboard's Send to Seatalk button
python -m unittest discover -s tests -t .                       # all tests (38 at the time of writing)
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
| `cfd/loaders.py` | Input formats: `csv` (one row per user-day), `claims` (the whitebox team's reward, stay and account-record tables) and `viewing` (the blackbox team's two exported Hive tables, scaled to our rules). |
| `cfd/loaders.py` format `all` | Merges `data/claims_v1` (v1), `data/claims_v2` and `data/viewing_full` into one data set; (date, user) must be unique across parts. Default for `cfd.server`. |
| `cfd/viewing.py` | the blackbox team's viewing-vs-claim rule (internal code CLAIM_VS_REAL_VIEWING, shown as R2 in the UI; real SD minutes vs claimed); run inside the whitebox when the input has `sd_watch_min`. |
| `cfd/whitebox.py` | The deterministic rules (`allowances`, `evaluate`, `evaluate_all`). |
| `cfd/blackbox.py` | `BlackboxDetector` interface, `NullBlackbox`, `DummyBlackbox` (demo only), `make_detector`. |
| `cfd/report.py` | Daily summary and Seatalk message text (building only; nothing is sent here). |
| `cfd/seatalk.py` | Posts one text message to the Seatalk group webhook. Dry-run unless `--send`. |
| `cfd/alert.py` | Builds one day's fraud summary message (no data label by default; optional prefix via `SEATALK_DATA_LABEL`) and sends it with `--send`. |
| `cfd/api.py` | Builds the dashboard payload for one day (KPIs, rows, why-flagged). |
| `cfd/assistant.py` | The dashboard's "Ask AI" helper: builds the facts for the picked section from the day payload and asks the OpenAI model. Read-only, key stays on the server, max 10 questions a minute and `ASSISTANT_MAX_CALLS` (300) a run. `POST /api/ask` (needs header `X-CFD-Confirm: 1`); on when `OPENAI_API_KEY` is set, off with `--no-assistant`. Tests use a fake transport (`tests/test_assistant.py`). |
| `cfd/server.py` | Local HTTP server: `/`, `/api/dates`, `/api/day?date=`, `/api/range?start=&end=` (cumulative), `/api/status`, and `POST /api/seatalk/send?date=` (disabled unless started with `--allow-seatalk-send`; needs header `X-CFD-Confirm: 1`; max 1 send per 60 s). |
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

Source: the whitebox team's whitebox KB (`short-drama-coin-fraud-detection-rules.md`, given 2026-12-09). Both minutes and coins are **cumulative**. Finishing cycle 2 needs 5 + 15 = 20 total minutes and allows 400 + 50,000 = 50,400 coins in total. The CSV stores the cumulative minutes, so `min_duration_min` is 5, 20, 65, 165 (an earlier version of this repo wrongly used 5, 15, 45, 100). Minutes are inclusive: exactly 20 minutes unlocks cycle 2; under 5 minutes reaches no cycle and allows 0 coins. The values are for the dummy-data build and are not verified against production reward configuration.

The whitebox team's worked examples are tests (`test_claims_worked_examples_with_shipped_config`): 2 min / 500 coins fraud; 5 min / 500 coins fraud; 20 min / 50,400 coins normal; 30 min / 60,000 coins fraud.

Definitions per user per day:
- `allowed_by_cycle` = cumulative coins of cycles 1..`max_cycle` reached.
- `allowed_by_duration` = cumulative coins of every cycle whose minimum watch time is met.
- A user-day is abnormal if any rule fires. Codes in code, short codes in the UI:

| UI | Code | Fires when |
| --- | --- | --- |
| R1 | `CLAIM_EXCEEDS_CYCLE` | coins claimed > `allowed_by_cycle` |
| R2 | `CLAIM_EXCEEDS_DURATION` | coins claimed > `allowed_by_duration` |
| R3 | `WITHDRAW_COUNT_GT_1` | more than 1 withdrawal that day (0 is fine). ON for the hackathon, which runs on the whitebox team's dummy data (decided 2026-12-09). It can be switched off with `CHECK_MULTI_WITHDRAW = False` in `cfd/whitebox.py` if the real withdraw source turns out to be wrong. |
| R4 | `CYCLE_EXCEEDS_DEFINED` | cycle reached is not in the table (e.g. cycle 5) |
| R5 | `CYCLE_DURATION_MISMATCH` | cycle reached is higher than the watch time unlocks (e.g. cycle 5 after 1 minute, which has happened in a real fraud case) |
| ML | model name | flagged by the blackbox |

R1 to R3 are the whitebox team's `is_fraud_cycle_coin`, `is_fraud_duration` and `is_fraud_multi_withdraw` (`is_fraud` = any of them). The dummy data has everything R3 needs (its account record table). On the real data the withdraw count source is only a proposal (see "Real data mapping"), so confirm it with the whitebox team before any real-data use. R4 and R5 were added by us beyond the whitebox team's three rules, to cover the cycle-5-after-1-minute case; the team decided on 2026-12-09 to keep them.

Config behaviour: rows have `effective_from` / `effective_to` (inclusive) so past days replay under the rules that applied then; a `segment` column allows per-segment rules and `ALL` is the fallback; an invalid table (cycle gaps, non-increasing minutes, overlaps) is rejected, and a missing rule raises an error instead of guessing a value.

## Input contract (assumption until the real CSV arrives)

One row per user per day (`UserDay`): `grass_date, user_id, segment, max_cycle, watch_duration_min, coins_claimed, coins_withdrawn, withdraw_count, scroll_depth`. Negative values and missing columns are rejected.

Output, one row per abnormal user-day (`AbnormalCase`): `grass_date, user_id, source (whitebox|blackbox), rules_violated, coins_claimed, allowed_by_cycle, allowed_by_duration, abnormal_coins, detail, reasons`.

Definitions that matter:
- `abnormal_coins` = coins claimed above the lower of the two allowances. A withdrawal-only violation therefore shows 0.
- A user flagged by both whitebox and blackbox counts once; for coins we take the larger value (no double counting).
- **Blackbox (ML) abnormal coins are an estimate:** coins claimed x the model's confidence (the demo heuristic blackbox uses half the claim), because the rules saw nothing wrong with the claim itself. It is an expected value, not a measured excess, and the Ask AI helper says so.
- Dashboard KPIs: *Active earners* = users with coins claimed > 0. *Withdrawn by abnormal user* = per user, the smaller of coins withdrawn and the excess (so it never exceeds 100%).
- **Demo coin scale:** the dashboard and Seatalk message multiply coin amounts by `DEFAULT_COIN_SCALE` (50, `cfd/report.py`; `--coin-scale 1` shows the measured values) so the dummy impact reads as hundreds of millions per day. It is applied only to displayed coin amounts after detection, never to scoring, and the dashboard caption says "demo scale" (the Seatalk message carries no scale note, by the owner's decision). `cfd.server` also defaults to `--sample-pct 1` (the blackbox team's days then have about the same user count as the whitebox team's).
- Coins are shown as Rp at 1 coin = Rp 1, as in Viana's design. Confirmed by the user on 2026-12-09.

## Blackbox

**LLM blackbox (`--blackbox llm`, `cfd/llm_blackbox.py`):** sends only users who claimed coins and passed every whitebox rule to the OpenAI API (default `gpt-5.4`, env `BLACKBOX_MODEL`), grounded in `config/blackbox_kb.md` (distilled from the blackbox team's KB) plus the cycle table. It runs lazily per date, batches 40 rows, caches results in `cache/blackbox/` (git-ignored), and stops at `LLM_MAX_CALLS` (default 400). User ids are replaced by row ids in the request; only numeric behaviour features and history leave the machine. If the API fails the dashboard falls back to rules and shows a banner. Needs `OPENAI_API_KEY` in `.env`. Tests use a fake transport (`tests/test_llm_blackbox.py`); 66 tests total.

**Blackbox is the LLM (decided 2026-12-09):** the blackbox team ran the pattern search in Data Studio v5 and mapped it into the KB; the LLM re-applies those patterns to new data. Blind test on the blackbox team's data (`scripts/eval_viewing_llm.py --views A`, its rules off, 2026-11-18, 2% sample, prompt v4, low reasoning effort, batches of 40): `gpt-5.4` catches 274 of 323 labelled fraud (84.8%) with 3 false positives; `gpt-5.4-mini` 260 of 323 with 3; batches of 15 no better; medium reasoning effort worse (196). It misses small-claim users with no SD row (indistinguishable from the 'Normal, no SD row' group). Labels are a curated generator, not production accuracy; the LLM output can vary between runs.
Measured on the whitebox team's dummy data, 2026-12-09 (curated labels, not ground truth), prompt v2, min confidence 0.9: 933 examined, 123 flagged: 112 `normal_user` (13% of normals) and 10 of 71 stealth-fraud profile rows. Prompt v1 flagged 280 (258 normal). Still noisy: the whitebox team's normal users have wide coins-per-minute ranges, so numeric features barely separate its stealth profiles. Do not present as accurate; real data and the blackbox team's review are needed.


Owner: the blackbox team. Plug in any class with `detect(user_days) -> list[AbnormalCase]` (see `cfd/blackbox.py`), return `source="blackbox"` and set `rules_violated` to the model name or version.

**Explainability is a requirement.** Fill `AbnormalCase.reasons` with a JSON list of `{feature, value, typical, text}`. The dashboard shows each `text` under "Why flagged" when a row is clicked, so nothing else needs to change. SHAP-style top features work well for tree models.

Candidate features: coins claimed, coins withdrawn, max cycle, scroll depth, watch duration. Whiteboard note: 1 scroll is at most about 2 minutes of watching, so scroll depth vs watch time is a useful signal.

`--blackbox dummy` uses `DummyBlackbox`, two hand-written heuristics (long watch with almost no scrolling; claiming exactly a cycle's cap right after its minimum watch time). **It is not a model.** Never present its output as ML results. The default is `--blackbox none`.

## Dashboard behaviour

- Layout is fluid (works in split screen); the table scrolls sideways in its own box on narrow widths.
- **Play** replays the selected date's abnormal users in input-file order to simulate a live feed; KPIs follow the replay; newest rows are highlighted on top; it stops when the day is complete. The replay adds **one user at a time** and the new row fades in. **Settings** has the speed (0.3 s, 0.6 s default, 1 s or 2 s per user), a Show filter (all, rule-based only, blackbox only) and rows shown. **Reset replay** shows the full day.
- Click a row to expand **Why flagged**.
- **Ask AI** (button bottom right, only when the server reports `assistant_enabled`): a chat panel, beside the dashboard on wide screens and a bottom sheet on narrow ones. **Pick section** lets the user click a KPI card, a table row, the table or the rule legend (`data-ask` attributes) so the question is about only that part. The answer is built from the picked section's data on the server; numbers are for the whole day, not the replay position. It explains what is shown and cannot change data or send messages. Answers come from a language model and can be wrong; the prompt tells it to say when the facts do not answer.
- The date picker lists the dates in the data.
- **Date range (From / to):** picking two different dates loads `/api/range` and shows cumulative totals. Abnormal users and active earners count each user once; abnormal coins and withdrawn coins are summed over the days; table rows are user-days with their date (shown next to the user id), and the range is shown all at once instead of replayed. Seatalk summaries stay per day (the button and auto-send refuse a range). With the AI blackbox on, a range longer than 7 days (`MAX_LLM_RANGE_DAYS` in `cfd/server.py`) skips the blackbox and shows rule-based results only, with a notice, because the blackbox runs once per date and costs API calls. The Ask AI chat sees the range too.
- The dummy data has no per-user timestamp, so replay order is just file order.

## Real data mapping (for when the dummy CSV is replaced)

From the whitebox team's KB. All ID tables. The first build uses dummy data, already filtered the same way (including `biz_id = 3` for coin claims, which is not in the table metadata, so the team will filter the dummy data instead).

| Input column | Real source |
| --- | --- |
| `coins_claimed` | `drama_watch_reward_claimed_amt_1d` (successful Short Drama watch-task claims only), `video.video_mart_dws_activity_content_reward_user_1d_id`, `biz_id = 3`, summed per user and day |
| `max_cycle` | `finish_circle_cnt_drama_task_1d`, same table: the highest cycle the user finished that day |
| `watch_duration_min` | `wt_min_1d`, `idecbi_mkt.content_short_drama_user_tbl_1d`, **summed per `user_id` and `grass_date`** (a user has several entrypoint rows a day) |
| `coins_withdrawn` | `drama_withdraw_amt_1d`, same reward table (an amount, not a count) |
| `withdraw_count` | count of account records per user and day with `opt_type = 3` AND `state = 3` AND `drama_reward_withdraw_amount > 0` (successful drama withdraws, the whitebox team's definition). A plain `count(*)` is wrong: on the whitebox team's data it flags 6,253 rows that the answer key calls normal, because failed withdraws, withdraws without drama coins and other `opt_type` values are counted too. Its source is still a proposal, not confirmed. |
| `scroll_depth` | no source named yet; used only by the blackbox (the blackbox team) |

## The blackbox team's tables (`data/viewing_full/`, git-ignored, ~93 MB; committed 1% sample in `data/viewing_sample/`, ~1 MB)

`--format all` uses the full export when `data/viewing_full/` exists and falls back to the committed 1% sample (`scripts/make_viewing_sample.py`, same users as the loader's 1% hash, so results are identical at the default `--sample-pct 1`). Anyone cloning the repo gets the blackbox team's data without the big files.

`dev_idecbi_mkt.mkt_fraud_sd_dummy_reward_1d` and `..._sd_user_1d`, exported to CSV (1,000,000 reward rows, 935,000 SD rows; 7 days 2026-11-15..21; 105,000 labelled fraud). Query them only read-only via `di scheduler adhoc-task read-submit` (project `idecbi_mkt`, region SG). Use `--format viewing [--sample-pct N]`.
- Its cycles equal its claimed minutes by construction (generator copies one from the other), and its coin rates (~30/cycle normal, ~54 fraud) are generator assumptions, unconfirmed with the task design.
- **Hackathon scaling (demo only; the real cycle config replaces it):** minutes unchanged; `max_cycle` = cycles our rule table unlocks at those minutes (0-4); coins = min(1, raw coins / (33 x raw cycles)) x our cumulative limit. Withdraw count 1, scroll 0. R1/R2/R4/R5 therefore stay quiet; fraud is caught by its the real-viewing rule (shown as R2) (`cfd/viewing.py`). Missing SD row = 0 minutes (its COALESCE), so the 5,000 "Normal, no SD row" users are flagged: a known false-positive group by its rules.
- Abnormal coins for the real-viewing rule = coins claimed x share of claimed minutes with no real viewing.
- Result on a 10% sample (`scripts/eval_viewing.py`): recall 100%, precision ~94.7% (false positives: look-alike heavy users via V3 about 3.6%, no-SD-row users via V1). Labels come from a curated generator, so this is not production accuracy.

## The whitebox team's dummy data v2 (`data/claims_v2/`)

Second package from the whitebox team, same schema with `_v2` file names: 40 days (2026-10-01..2026-11-09), 74,864 user-days, 5,661 fraud rows (7.6%), ids 10001+ and 91001+ (no overlap with v1), new `fraudster_probe` profile (claims 1-500 coins over the limit). Our whitebox matches the answer key on all 74,864 rows (0 mismatches). Use `--format claims --input data/claims_v2`, or `--format all` for everything (v1 + v2 + the blackbox team).

## The whitebox team's dummy data (`data/claims_v1/`)

Four CSVs from the whitebox team (copied unchanged from its package): `dummy_sd_reward_user_1d.csv`, `dummy_sd_user_stay_1d.csv`, `dummy_sd_account_record.csv`, and the answer key `dummy_sd_expected_result.csv`. 30 days (2026-11-10 to 2026-12-09), 38,111 user-days, 4,230 users, 1,634 fraud rows in its key, profiles `normal_user`, `fraudster_inflate`, `fraudster_bot`, `fraudster_multi_wd`, `fraudster_combo` and 33 hand-written `manual` scenarios (ids 1001-1030). Use `--format claims`; the loader (`cfd/loaders.py`) joins the three input tables. `scroll_depth` has no source there, so it is 0 and the dummy blackbox flags nothing on this data.

Verified 2026-12-09: our whitebox matches the answer key on all 38,111 rows for R1, R2 and R3 (`tests/test_loaders.py`, skipped if the files are absent) and flags exactly its 1,634 fraud rows. R4 and R5 fired on 574 rows, all fraud in its key, never alone, so on this data they add no new catches and no false positives. Its highest finished cycle is 4.

Replay order for that data is the order of the reward file, so hand-written scenarios come first on 8 and 9 Dec.

**Open conflict:** the blackbox team's fraud-pattern KB (real November data) shows normal users finishing about 25 cycles a day and fraud users about 83, while the cycle table has 4 cycles. On real data, R4 (cycle not defined) would flag most users. The whitebox team and the blackbox team need to confirm whether they describe the same "cycle" before any real-data use.

## Our own dummy data (`data/dummy_user_days.csv`)

`scripts/make_dummy_data.py` (seed 42): 3 days (2026-12-07 to 2026-12-09), 500 normal users a day, plus planted users, built on the whitebox team's cumulative minutes: 4 fixed whitebox cases (`F00001`-`F00004`), 26 random whitebox cases (`F00005`-`F00030`), and 8 blackbox-only cases (`M00001`-`M00008`). Expected result with `--blackbox dummy`: 38 abnormal users a day (30 whitebox, 8 ML) and no false positives on normal users. If you change the generator, regenerate and rerun the tests.

## Conventions

- Python standard library only unless there is a strong reason; if you add a dependency, record it here and in the README.
- Keep scoring logic deterministic and independent of the blackbox. The blackbox may add flags; it never changes whitebox results.
- Validate inputs and config; do not silently invent values. A bad new data file must not break the running dashboard.
- Seatalk: `cfd/seatalk.py` can post to the group webhook but is **dry-run unless `--send` is passed** (`python -m cfd.seatalk --test [--send]`). The daily summary (`cfd.alert`) and the dashboard's Send to Seatalk button (only with `--allow-seatalk-send`, with a confirm dialog and a 60 s limit) are the only senders; messages have no data label by default, because the bot posts in the team's hackathon group (optional prefix via `SEATALK_DATA_LABEL`). Do not add automatic or scheduled sending without an explicit decision from the team. Secrets live in the git-ignored `.env` (`OPENAI_API_KEY`, `SEATALK_WEBHOOK_URL`, `SEATALK_SIGNING_SECRET`; template in `.env.example`); never print, log or commit them. One test message was sent to the group on 2026-12-09 with the plain text body format and was accepted. The signing secret is loaded but **not applied**: how to sign requests is not verified (the SeaTalk docs need a login), and the unsigned request was accepted anyway.
- Add or update a test for any rule, config or API change, and run the full suite before saying something works. State clearly what you did not verify.
- Do not edit `data/dummy_user_days.csv` by hand; regenerate it. Do not edit the files in `data/claims_v1/`; they come from the whitebox team.
- Do not commit `out/` or `__pycache__/` (already git-ignored).
- The page is a single self-contained `web/index.html`. Keep Viana's visual design (colors, cards, table) unless she or Christina asks for a change.

## Status and open questions

Done: whitebox rules and config table, shared contract, dummy data, batch pipeline, local server and API, dashboard with replay, Settings, why-flagged, ML filter, dummy blackbox, tests.

Not done / open:
- Where `data/claims_v1/` and the generated dummy data should live in git (about 7.5 MB for the whitebox team's four files).
- The real blackbox model and its reasons.
- Whether the first non-dummy run still matches the whitebox team's KB: the cycle table is unverified against production reward configuration.
- Seatalk: the daily summary can be sent from the CLI (`cfd.alert --send`) or the dashboard button (`--allow-seatalk-send`); nothing is scheduled, and the signing secret is still not applied.
- Optional: an interface to edit the cycle rules (today: edit the CSV).
- The repo is not committed beyond the initial commit; coordinate with the team before pushing.

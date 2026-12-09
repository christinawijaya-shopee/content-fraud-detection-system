---
name: hackathon-deck
description: Build the pitch deck for the TAXI in CFD (Coin Fraud Alert) hackathon project. Use when the user asks for the hackathon deck, pitch, demo slides, or a status/progress deck for this repo. Pulls every number from a real run of the repo's dummy data, follows the project's visual identity, and never presents dummy results as real fraud results.
---

# Hackathon deck: TAXI in CFD (Coin Fraud Alert)

Build a short pitch deck for the Shopee ID BI Hackathon. The deck explains the problem, the approach, a live-demo walkthrough, and what is still open. Read `AGENTS.md` first; it is the source of truth for rules, owners and open questions.

## Before you start

1. Read `AGENTS.md` and `README.md`. Do not rely on memory of the project.
2. Confirm with the user, only if not already stated: audience (judges, managers, team), time slot (default 5 minutes, about 8 slides), and output format (default: PowerPoint via the `anthropic-skills:pptx` skill; Google Slides only if asked).
3. Ask whether the real dummy CSV or the real blackbox model has arrived since `AGENTS.md` was written. If yes, regenerate the numbers; if no, say so in the deck.

## Get the numbers from a real run (never invent them)

Write outputs to a temp folder, not `out/`, so the repo is untouched:

```powershell
python -m cfd.pipeline --input data/dummy_user_days.csv --out-dir $env:TEMP\cfd_deck --blackbox dummy
python -m unittest discover -s tests -t .
```

Read `$env:TEMP\cfd_deck\abnormal_cases.csv` and `seatalk_dry_run.txt`. Compute from them: abnormal user-days per day, whitebox vs ML split, abnormal coins per day, and counts per rule (R1 to R5). For KPI definitions use `cfd/api.py` (`build_day`) so the deck matches the dashboard. Record the test count and result you actually saw.

State on the numbers slide: dataset (`data/dummy_user_days.csv`, seed 42, 3 days, dummy), blackbox mode (`dummy`, hand-written heuristics, not a model), and the date you ran it.

## Honesty rules (do not break these)

- Every figure is from dummy data. Label it "dummy data" wherever a number appears. Never write "we caught X fraud" or imply production results or recall.
- `--blackbox dummy` is two heuristics, not machine learning. Say "ML slot demonstrated with a placeholder detector" and credit Kak Juli's real model as pending.
- The whiteboard P0 example (a coin case that lost about 6M) is context for why this matters, not a result of this system. Attribute it to the team whiteboard.
- 1 coin = Rp 1 is an unconfirmed assumption; R4 and R5 are our additions pending Tisa's confirmation. Put both on the open-questions slide.
- Seatalk: the deck may show the message text, but must say nothing is sent.
- Credit the team: Tisa (whitebox), Kak Juli (blackbox), Viana (UI design), Christina (integration and website).

## Storyline (adapt slide count to the time slot)

1. **Title**: TAXI in CFD, tagline "WATCH · EARN · DETECT". Use the logo with name.
2. **Problem**: abnormal coin claims in Watch & Earn cause direct loss (P0) and later program loss (P1). One concrete example, labelled as from the whiteboard.
3. **Approach**: two detectors, one output. Whitebox (known abuse, deterministic rules) plus blackbox (patterns nobody wrote a rule for). Use the architecture flow from `AGENTS.md`.
4. **Whitebox rules**: cycle table (5/15/45/100 min; 400, 50,000, 75,000, 100,000 coins, cumulative) and R1 to R5 in one line each. Mention rules live in a CSV, editable without code, with effective dates.
5. **Blackbox and explainability**: pluggable interface; every flag carries "Why flagged" reasons. Show a screenshot of an expanded row.
6. **Demo**: dashboard screenshots (see below) and the replay feature: Play, Settings, ML filter, why-flagged.
7. **Results on dummy data**: the numbers you computed, with the dummy-data label and the honest caveats above.
8. **Next steps and open questions**: real CSV, real model, ML-only coin treatment, R4/R5 and Rp confirmation, Seatalk sending decision, rule editor.

Drop slides 5 or 7 first if time is short; never drop the open-questions slide.

## Screenshots

Start the dashboard and capture it with the browser tools:

```powershell
python -m cfd.server --input data/dummy_user_days.csv --port 8000 --blackbox dummy
```

Open http://127.0.0.1:8000/ and capture: full dashboard, one expanded "Why flagged" row, and the ML filter. Stop the server afterwards. Save images in a scratch folder, not in `assets/`.

## Visual identity

- Logo files are in `assets/`: `logo.png` / `logo.svg` (icon) and `logo-with-name.png` / `logo-with-name.svg` (lockup), transparent background. The roof sign is an alert icon.
- Colors (from `web/index.html`): background `#FAF7FB`, text `#2B2B3C`, muted `#7A7487`, accent pink `#D9668F` (soft `#FCE7EF`, mid `#F4B8CC`), accent blue `#4F86C6` (soft `#E3EEFA`), Shopee orange `#EE4D2D` for emphasis and alerts. Logo gradient runs `#FFC2A8`, `#F4B8CC`, `#A9C8EC`.
- Font: Inter, falling back to Segoe UI. Bold dark headings, generous whitespace, rounded cards, light background. Keep it consistent with Viana's dashboard design.
- One idea per slide, headline states the takeaway, no walls of text.

## Output and checks

- Save the deck outside the repo's tracked code, for example `docs/` or a path the user names; do not overwrite existing files, and do not commit unless asked.
- Render the slides and look at each one for overflow, clipped text and readable contrast before reporting done.
- In your final message list: the file path, which numbers came from which run, the test result you saw, and anything you could not verify (for example, if you did not capture live screenshots).

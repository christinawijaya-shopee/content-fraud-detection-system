# Coin Fraud Alert (TAXI in CFD)

**Catch abnormal Watch & Earn coin claims every day, before the loss grows.**
Built for the Shopee ID BI Hackathon.

> **Everything here runs on dummy data.** No real user data is used, and no number is a real fraud result. Coin amounts on the dashboard and in the Seatalk message are shown at a **demo scale** (x50) so the impact is readable; the dashboard says so in its caption.

## The problem

Watch & Earn pays coins for watching short drama. Some users claim coins without really watching, finishing cycles in minutes or claiming far more than a cycle allows. Each case is direct loss (one past coin case cost about 6M), and fraud that nobody wrote a rule for keeps growing into later losses through programs.

## What we built

A daily fraud check with two layers, one dashboard and one Seatalk alert:

| Layer | What it does | Why |
| --- | --- | --- |
| **Whitebox rules** | Deterministic checks of each user's claims against a cycle table you can edit as a CSV | Catches known abuse, always explainable, and adapts when the reward rules change |
| **AI blackbox** | An OpenAI model applies the fraud patterns found in our Data Studio v5 analysis to new data | Catches abuse that no rule describes yet, and says why in plain language |

Every flagged user shows **why** they were flagged, and the dashboard has an **Ask AI** helper that explains any card, row or rule in plain words.

## 2-minute tour (for judges)

```powershell
python -m cfd.server
```

Open http://127.0.0.1:8000/ (Python 3 only, nothing to install).

1. **It replays a day live.** Abnormal users appear one at a time, newest on top, and the cards (abnormal users, abnormal coins, coins already withdrawn) grow as it plays. Pick any of 70 days, or a *From / to* range for cumulative totals.
2. **Click any row** for *Why flagged*: the rule in plain words, or the AI's reasons with the user's numbers next to what is typical.
3. **Pick a section in Ask AI** (bottom right), such as a card or a row, and ask "what does this mean?" or "what should we do?".
4. **Settings** filters rule-based vs blackbox flags and sets the replay speed.
5. **The Seatalk alert:** `python -m cfd.server --demo` also posts the day's summary to the team group when a replay finishes.

## The rules

Cycle minutes and coins are cumulative: cycle 1 = 5 min / 400 coins, cycle 2 = 20 min / 50,400 coins, cycle 3 = 65 min / 125,400 coins, cycle 4 = 165 min / 225,400 coins.

| Shown as | Fires when |
| --- | --- |
| **R1** | Coins claimed are above the maximum for the cycle reached |
| **R2** | Coins claimed are above the maximum the watch time unlocks, or claimed time, cycles or coins are far above the user's real viewing |
| **R3** | More than one successful drama withdraw in a day |
| **R4** | The cycle reached does not exist in the rule table |
| **R5** | The cycle reached is higher than the watch time unlocks (for example cycle 5 after 1 minute) |
| **ML** | The AI blackbox flagged it. A suggestion for an analyst to check, not proof |

To change a rule, edit `config/cycle_rules.csv`; no code change. Rules can have effective dates and per-segment values, and an invalid table is rejected before anything runs.

## How well does it work?

All results are on dummy data with curated labels, so they show that the logic works, not production accuracy.

| Check | Result |
| --- | --- |
| Whitebox vs the dataset answer keys (two packages) | Matches on all 38,111 and all 74,864 user-days, 0 mismatches |
| Whitebox + real-viewing rule on the viewing dataset (10% sample) | 100% of labelled fraud caught, about 94.7% of flags correct |
| AI blackbox, blind test with the viewing rule switched off (1 day, 2% sample) | 274 of 323 labelled fraud caught (about 85%) with 3 false positives |

The AI blackbox can vary between runs and can be wrong, which is why it only adds suggestions and never changes what the rules decided. Known weak spot: small claims from users with no viewing record look the same as some normal users.

## How it works

```
claims dummy tables ─┐
viewing dummy tables ─┼─► load + merge ─► whitebox rules ─┐
generated demo data  ─┘                                    ├─► flagged users ─► dashboard
                                          AI blackbox ─────┘                 └► Seatalk summary
                                       (only users the rules passed)
```

- **Data:** 70 days (2026-10-01 to 2026-12-09), about 120,000 user-days, from three dummy sources merged into one data set: two packages of claims tables (`data/claims_v1`, `data/claims_v2`) and a sample of the viewing tables (`data/viewing_sample`). The viewing tables add real short-drama viewing minutes, scaled to our cycle table for the hackathon. A user flagged by several rules or by both layers counts once.
- **Privacy of the AI step:** only anonymised numeric features are sent, with row numbers in place of user ids. Results are cached per date, and a call cap stops runaway cost.
- **Safety:** nothing is sent to Seatalk unless you start the server with `--demo`, and it sends at most once per date per run.

## Run it

```powershell
python -m cfd.server            # everything, AI blackbox on when OPENAI_API_KEY is set in .env
python -m cfd.server --demo     # plus the Seatalk send button and the end-of-replay summary
python -m unittest discover -s tests -t .     # 99 tests
```

Useful flags: `--port`, `--blackbox none|dummy|llm`, `--coin-scale 1` (show measured values), `--no-assistant`. Copy `.env.example` to `.env` and add your own keys; `.env` is never committed.

The first time a date is opened with the AI blackbox on, it takes a minute or two (a taxi shows while it runs); after that it is instant.

## Deploy

To serve beyond one machine, set a password and bind to all addresses:

```powershell
$env:CFD_ACCESS_PASSWORD = "..."      # required with --host 0.0.0.0
python -m cfd.server --host 0.0.0.0 --port 8000
```

A `Dockerfile` is included (not yet tested). Keep Seatalk sending off on any link others can open. Secrets come from environment variables, and `cache/` should persist between restarts.

## Limits we want you to know

- Dummy data only; the cycle table is a hackathon configuration, not verified against production rewards.
- The dashboard replays recorded days as if live; there is no real-time feed.
- The AI blackbox is a language model reading numbers, not a trained model. Treat its flags as leads.
- Coin amounts are scaled for display (x50). `--coin-scale 1` shows the measured values.

## Repo map

| Path | What |
| --- | --- |
| `cfd/` | The app: rules (`whitebox.py`, `viewing.py`), AI blackbox, loaders, API, server, Seatalk |
| `web/index.html` | The dashboard (single file, no build step) |
| `config/` | Cycle rule table and the AI's knowledge base |
| `data/` | Dummy datasets |
| `scripts/` | Data generators and evaluation scripts |
| `tests/` | 99 unit tests |
| `AGENTS.md` | Architecture, data contract, decisions and open items for the team |

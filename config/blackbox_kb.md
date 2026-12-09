# Blackbox knowledge base (sent to the model as context)

Distilled from the blackbox team's "Short Drama Watch Task Reward Fraud Pattern" notes (analysis of real November 2026 data).
Edit this file to change what the blackbox knows. It is sent to the OpenAI API, so keep it free of internal table
names, real user ids and exact real counts. Only ratios and patterns belong here.

## What the fraud looked like
Fraudsters abused the Short Drama watch task in the games rewards area. They claimed watch-task coins and finished
task cycles without really watching short drama. Credited cycles and coins ended far above their real viewing.

## Signals that separated fraud from normal claimers (real data, ratios only)
- Real short drama watch time: fraud claimers had a median near 0 minutes; normal claimers had a long watch time
  (about an hour). Most fraud claimers had no short drama viewing record at all that day, almost no normal claimers did.
- Coins per minute of real viewing: fraud about 20 times higher than normal (about 450 vs about 20 coins per minute).
- Cycles finished and coins claimed were several times higher for fraud than for normal claimers.
- The credited watch duration in the reward data is roughly 1 minute per cycle for everyone, so it is the credited
  threshold, not proof of real viewing. Do not treat it as evidence the user watched.
- Early fraudsters showed some real viewing but far less than the cycles they completed ("token viewing").
- Fraud users do not cheat every day. On other days they behave like normal users, so repeated rule violations on
  earlier days make a user more suspicious on a day that looks clean.

## Candidate alert rules from the analysis (thresholds are untuned, scale differs from the demo data)
- No real viewing at all while claiming coins.
- Credited time at least 10 minutes while real viewing is under 20 percent of it.
- Many cycles finished while real viewing is very low.
- Large coin claim while real viewing is very low.

## Caveats
- The real analysis may be partly circular and normal claimers may hide undetected fraud.
- Absolute numbers from the real data do not carry over to the demo data, which has only cycles 0 to 4 with the cap
  table below. Use ratios and comparisons with the same day's typical users instead.

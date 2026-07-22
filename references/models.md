# Modelling Reference

## Market baseline (the bar to beat)
De-vigged market probability is the strongest single predictor of football
outcomes. Methods in `scripts/odds_utils.py`:
- proportional: divide raw 1/odds by their sum. Fast, biased at extremes.
- power: solve Σ(1/oᵢ)^k = 1. Better tails.
- shin (default for 1X2): models insider proportion z; corrects the
  favourite-longshot bias (favourites under-margined, longshots over-).
Prefer Pinnacle quotes when present in the snapshot. A model that cannot
beat the closing shin-fair probability over a sample has no edge —
this is what CLV in scorekeeper.py measures.

## Dixon-Coles (scripts/dixon_coles.py)
Poisson goals with attack/defence/home params, low-score correction τ for
(0-0, 1-0, 0-1, 1-1), exponential time-decay weights (default half-life
365 days). World Cup notes:
- Neutral venue: `--neutral` (γ dropped); hosts at home: `--hosts`.
- National-team samples are thin: include qualifiers + friendlies in the
  training CSV, weight friendlies down by duplicating importance via decay
  or pre-filtering; expect wide uncertainty for low-data teams and SAY SO.
- Lineup/weather adjustments enter as bounded log-lambda tweaks (|adj|≤0.3)
  — they are agent-supplied, must cite tier A/B evidence, and are logged.

## Elo (scripts/elo.py)
World-Football-Elo style: K scaled by importance and goal difference,
+60 rating points for home (hosts only at WC). Draw probability =
base_draw_rate · exp(−(Δ/400)²), renormalised. Low-parameter and robust
exactly where DC is data-starved — that is why both run and blend 50/50
(logit space) inside agent1.

## Aggregation (scripts/aggregator.py)
Per-outcome weighted mean of logits, renormalised. Market anchor weight
0.5 default; remaining mass split equally across agent1/4/5 (user spec).
`disagreement_band` = min/max of input probabilities per outcome — an
honest spread, not a formal CI. Its lower bound drives the no-bet rule.

## Staking (scripts/kelly.py)
f* = (pO−1)/(O−1). Full Kelly is hypersensitive to p-estimation error →
default 0.25 fraction, hard cap 2% bankroll per position. NO-BET if the
edge at the band's lower bound ≤ 0. Output is informational sizing only.

## Evaluation (scripts/scorekeeper.py)
Log EVERY source's vector before kickoff; settle after. Track Brier, RPS
(the standard ordered-outcome score for 1X2), log loss, and CLV of taken
prices vs closing fair odds. Accuracy/hit-rate is NOT tracked on purpose —
with draws at 25–30% it misleads. 104 matches is a small sample: judge by
CLV and calibration, not short-run ROI.

## World Cup specifics worth modelling
- Neutral venues (no home edge except USA/MEX/CAN at home).
- Heat/humidity at southern US venues → totals suppression; check
  venue `weather_relevance` before applying (many roofs are closed).
- Altitude: Mexico City 2240m, Guadalajara 1566m.
- Group round 3: simultaneous kickoffs, third-place qualification → teams
  may play for specific results; qualification_sim.py quantifies stakes.
  Markets historically misprice dead-rubber motivation — flag, don't guess.
- Squad churn between club season and tournament: prefer last-12-month
  national-team data + Elo over stale club-form proxies.

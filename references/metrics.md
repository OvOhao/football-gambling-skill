# Metrics Reference — what to use, what to ignore

Graded by predictive value for pre-match World Cup forecasting. The guiding
rule: feed underlying-performance and context metrics into the models with
HARD CAPS; never let a single descriptive stat override the statistical +
market baseline.

## Tier A — underlying performance (the Benham principle)
These predict better than goals because they are lower-variance. Source:
FBref (free, Opta), Understat (free, top-5 leagues), Sportmonks (paid).

| Metric | What it adds | How we use it |
|---|---|---|
| **npxG** (non-penalty xG) | chance quality minus the 76%-conversion penalty distortion | correct DC attack/defence strength: `xg_adj = clip(ln(npxG_for/goals_for), -0.2, 0.2)`, passed to dixon_coles --xg-home/--xg-away |
| **npxG against** | defensive solidity by chance quality conceded | same channel, defensive side |
| **xGOT / PSxG** | shot placement after the shot; vs goals conceded = goalkeeper quality | agent3 set_piece/GK note; large GK over-performance → small opponent-λ reduction |
| **xG over/underperformance** | finishing variance that will regress | flag in agent3: a team scoring >> npxG is riding variance, expect regression — do NOT extrapolate hot form |

The minutes-weighted xG of the expected XI (not last season's team) is what
matters; coverage is biased to European-based players (see agents.md
data_coverage rule).

## Tier B — style & matchup (relational, not absolute)
Do not predict results directly; they predict STYLE CLASHES. Feed agent3's
structured fields only, under the ±0.15 tactical cap.

| Metric | Reads | Feeds |
|---|---|---|
| **PPDA** | pressing intensity (low = aggressive high press) | `style_matchup`: high-press vs build-from-back is the classic exploit |
| **Field Tilt** | territorial dominance (better than possession %) | `progression.compactness`, tempo_expectation |
| **xT (expected threat)** | ball progression value into danger | `progression.dribble_threat`, line_matchups |
| **set-piece xG for/against** | dead-ball edge | `set_piece` four-way fields |

Caution: transition/vertical teams beat xG models short-term via spacing
but regress long-term — that is exactly why the cap exists.

## Tier C — context (cheap, schedule-derived, often ignored)
Computed by context_factors.py at ZERO external-data cost.

| Metric | Effect | Channel |
|---|---|---|
| **rest-day differential** | fatigue edge in a congested calendar | ±0.06 log-λ, via context_factors |
| **travel distance** | continental travel across US/CAN/MEX | ±0.04 log-λ (relative gap only) |
| **altitude** | Mexico City 2240m, Guadalajara 1566m: stamina + ball flight | agent3 note; favours acclimatised side, suppresses late tempo |
| **match motivation** | group round-3 dead rubbers / rotation | agent2 strategic_pressure — CAVEAT ONLY, never a direct prob change |

## Market-structure signals (price, not performance — the Bloom domain)
| Signal | Meaning | Tool |
|---|---|---|
| **steam (synchronised move)** | all books move together = informed money; one book alone = noise | line_movement.py across books |
| **open→close trajectory** | slope/speed; sharp early move often = breaking news | line_movement.py |
| **cross-market coherence** | 1X2 vs AH vs totals should imply consistent probs; conflict = a lagging market = edge | agent (Bloom) check |
| **CLV** | did we beat the closing price | scorekeeper.py — the ground-truth skill metric |

## Market layering (which market for which question)
| Market | Best for | Skill support |
|---|---|---|
| 1X2 | lay-audience explanation | DC + aggregator |
| Asian handicap | professional strength-gap pricing, removes draw | dixon_coles `asian_handicap` (derived from score matrix, zero new model) |
| Totals | tempo / lineup / weather / altitude | DC totals + xg/context adj |
| BTTS | both attacks/defences structure | DC `btts` |
| Player props | needs confirmed XI + role | gated: kelly --market-type player_props |

**Line shopping** (line_shopping.py): take the best available price across
books, but a price far ABOVE consensus is usually a stale/low-liquidity/
regional line, not free money — flagged, not trusted.

**Lineup gating**: totals / BTTS / player props with no confirmed XI and
>90 min to kickoff yield a provisional view only (kelly no_bet). Official
XIs drop ~60-75 min pre-kickoff.

## Explicitly DO NOT use (false friends)
- **possession %** — near-zero predictive value; a team can hold 60% in its
  own half. Use Field Tilt instead.
- **raw shot counts** — unweighted; replaced entirely by xG family.
- **"last 5 results" form tables** — tiny sample, opponent-unadjusted;
  already absorbed by Elo + DC time-decay. Double-counting adds noise.
- **head-to-head history** — national squads turn over every few years;
  decade-old meetings are meaningless. Narrative appendix only.
- **bets % / handle %** — not real money flow; weak signal at best
  (see references and the pro-research doc).
- **media power rankings / "big name" reputation** — decompose strength into
  computable variables instead (the Benham principle).

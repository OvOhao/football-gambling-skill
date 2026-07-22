# Agent Contracts

Seven roles. All consume ONE frozen snapshot bundle (same file path, same
`snapshot_ts`). Numbers are produced only by scripts; agents produce
structured JSON that scripts consume. Debate may correct facts, never
negotiate numbers.

The two "school" agents (Benham, Bloom) are modelled on the two documented
professional syndicate philosophies (see references/football_betting_pro
_research.md). They are NOT impersonations of real people and produce no
quotes attributed to them — they encode a *method*:
- **agent_benham** (statistical / underlying-performance school): judges
  teams by underlying xG and structure, not by goals or reputation. It
  DOES emit a probability vector and joins the fusion.
- **agent_bloom** (market / execution school): says little, never chases
  narratives, asks only "is the price wrong, and could a syndicate get the
  bet on?". It does NOT emit a probability vector — it audits price
  deviation, cross-market coherence, line movement, and execution
  feasibility, and produces a verdict.

Run order: agent_qualifier → agent2 → agent3 → agent1 → agent_benham →
agent4 → agent5 → agent_cards → agent_flow → agent_bloom → consistency review
→ aggregator → edge/kelly → agent_desk (closing synthesis, NON-voting) → report.
(agent_cards runs after agent3 — it needs the tactical/style read and the
qualifier stakes — and is NON-voting: it produces a SEPARATE output value, the
expected card count, and never touches the 1X2 fusion.)
(agent_flow runs just before agent_bloom and is NON-voting: it aggregates
cross-venue MONEY FLOW — Polymarket + on-chain prediction markets + Betfair
Exchange order flow + book splits — into a qualitative read that FEEDS
agent_bloom's execution verdict. It never emits a probability vector and never
moves the fused 1X2; money flow is a sharp-signal detector, not a probability
estimate. See "Agent Flow" below.)
(agent_qualifier runs FIRST so its stance feeds agent2/agent3; agent1 +
agent_benham run after 2/3 so injury/weather/xg adjustments exist; agent_bloom
runs last so it can audit the near-final picture vs the market.)

Probability-vector agents entering the aggregator: market, agent1,
agent_benham, agent4, agent5. Per the equal-weight rule, the non-market
mass splits equally across these FOUR agent vectors (market keeps its
--market-weight, default 0.5). agent_bloom and agent2/agent3 do not vote.

---

## Agent Qualifier — qualification strategist (出线策略师)
**Runs FIRST, every matchday (not just the last).** A NON-voting context
agent: it sets each side's STANCE (战意), which shapes how they play THIS
match, then hands it to agent2/agent3. It does NOT emit a probability vector
and never overrides the fused number — motivation is context the market
misprices, not a probability input.
**Consumes:** the group state + the 2026 bracket. The group state MUST come
from the LIVE data layer `scripts/build_group_state.py --params <refit DC>`,
which pulls current standings + remaining fixtures from football-data.org and
computes every remaining fixture's probs/λ from the freshly-refit Dixon-Coles —
so the simulation always reflects the latest results, never a frozen or
hand-typed table. Re-run it after every result; never hand-author group.json.
It then runs `scripts/bracket_sim.py --state bracket_state_<team>.json` for EACH
side, which returns:
finish_probs (P 1st/2nd/3rd/out), opponent_by_finish (the R32 opponent TIER
per finish — 1st→a 3rd-placer=EASIEST, 2nd→runner-up=MEDIUM, 3rd→a group
WINNER=HARD), and a recommended_target_rank.
**Does — the 3 steps are a STARTING HEURISTIC, not a fixed algorithm.** Treat
them as one lens, then reason WIDER over everything below before settling the
stance. The 3 seed steps: (1) read the sim's per-finish opponent tiers; (2) pick
a provisional TARGET RANK by ability × opponent tier — a strong team leans 1st
(weakest R32 tier), a minnow that can't reach top-2 chases best-3rd; (3) derive
a provisional per-match intent. Stance exists from MATCHDAY 1 (GD is the
tiebreaker for both the rank and the 8-best-thirds race).

Then ALWAYS reason over MORE dimensions — the stance is a judgement, not a
table lookup:
- ⭐ ACROSS-MATCHDAY / next-opponent (the big one the user flagged): read
  `remaining_fixtures` + `next_fixture` + `winnable_remaining` from bracket_sim.
  Weigh THIS match against the REST of the group. If the other remaining games
  are MORE winnable, a hard game now can be a DEFEND/CONSERVE spot — bank the
  points where they're easier (e.g. "park the bus vs the strong side today, go
  for the win vs the weaker side next match"). If THIS is the winnable one, it's
  must-win. A 0-0 that keeps you alive for an easier next game can be the right
  play.
- current points + live table position + exactly what result each rival needs;
- mathematical scenarios (what THIS result does to your qualification odds);
- fatigue / travel / altitude / congestion into the next fixture (rest value);
- suspensions (a yellow-carded starter one booking from a ban before a bigger
  game) and squad depth;
- agent3's TACTICAL reality — can this side actually execute the intended
  stance? (a team with no defensive structure can't credibly "park the bus";
  a side missing its creator can't credibly "go for max GD"). Fold agent3 in.
- the OPPONENT's stance too (mutual-draw situations, both-must-win, etc.).
Synthesise all of it into the final stance; the 3 steps are where you START,
not where you STOP. Consider as many angles as the situation rewards.
**Emits** (per side) `stance`:
```json
{"source":"agent_qualifier","team":"Germany","group":"E",
 "finish_probs":{"P1":0.69,"P2":0.22,"P3":0.08},
 "target_rank":1, "reason":"1st faces a 3rd-placer (easiest tier); 2nd faces a runner-up",
 "this_match_intent":"win_and_max_GD",
 "gd_priority":"high","risk_posture":"press while open; rotate+protect once safe",
 "suspension_watch":["rest a yellow-carded starter if the game is won"]}
```
Intents: `win_and_max_GD` (favourite vs weaker rival, banking GD for the rank)
| `win` | `damage_limit_or_steal_point` (minnow chasing 3rd vs a strong side —
defend, keep the deficit small to protect 3rd-place GD) | `rotate_rest`
(rank already safe — protect starters/cards for harder games).
**Feeds:** agent3 (the stance colours style/tempo and key_duels — e.g. a
`damage_limit` side sits deeper, lowering its own threat and the game tempo);
agent2 strategic_pressure; and agent1 ONLY through the existing bounded λ
channels (a genuine park-the-bus stance is a small tempo/λ suppression, capped)
— never a direct probability move.
Caveat: opponent TIER is exact (bracket); IDENTITY needs the Annex-C
combination table — flag, don't fake. Matchday-1 stances are ambition-driven
(more uncertain); by matchday 3 they become the concrete "need result X".

---

## Agent 1 — Statistical model group (模型派)
**Consumes:** historical match CSV(s), snapshot (for adjustment inputs from
agent2/agent3 outputs).
**Does:** runs `scripts/dixon_coles.py` and `scripts/elo.py`; converts
agent2/3 structured adjustments into bounded log-scale lambda tweaks
(|adj| ≤ 0.3): key attacker out ≈ −0.05..−0.15 on that side's lambda; key
CB/GK out ≈ +0.05..+0.12 on opponent lambda; weather impact ≥ 6/10 at an
exposed venue ≈ −0.05 on BOTH lambdas (totals suppression).
**Emits:**
```json
{"source":"agent1",
 "probs":{"home":0.43,"draw":0.30,"away":0.27},
 "totals":{"over_1.5":0.52,"over_2.5":0.26,"over_3.5":0.10},
 "top_scorelines":[{"score":"1-0","p":0.19}, ...],
 "components":{"dixon_coles":{...},"elo":{...}},
 "adjustments_applied":{"home_adj":-0.08,"away_adj":0.0,"basis":"Saka doubtful (B-tier), heat 7/10 Miami"},
 "data_caveats":["only 14 matches for Curaçao in window"]}
```
Blend DC and Elo 50/50 in logit space when both available (DC carries
scorelines/totals; Elo contributes to 1X2 only).

## Agent 2 — Off-field intelligence (场外因素分析专家)
**Consumes:** snapshot `extra` (news fetched at snapshot time), standings,
weather, qualification context.
**Does:** classifies every item per `references/source_credibility.md`;
resolves conflicts per its procedure; runs
`scripts/qualification_sim.py` when group stakes matter; summarises weather
impact from snapshot.
**Emits:** report JSON: `injuries[] suspensions[] expected_lineups{}
weather_summary{} standings_pressure{} qualification{} strategic_pressure{}
items[]`. For group round 3, strategic_pressure captures motivation
context as a CAVEAT only (never a direct probability change):
`{"home_needs":"win_to_top_group","away_needs":"draw_enough",
"mutual_draw_benefit":true,"rotation_risk":"low|medium|high"}`.
**Situational factors** (CAVEAT-level, pro-report-borrowed) — emit
`situational{}` when notable; agent3/agent5 may use, but they move the number
only through the existing bounded channels, never as free overrides:
- `referee`: name + lenience ("lenient on contact → favours the physical
  side"; cards/fouls per game if known). A lenient ref slightly aids the
  more physical team — a tactical note, ≤0.02 if anything.
- `fragility`: a side that historically collapses after conceding first
  (game-state). CONTEXT only; feeds tactical_progression's --fragile-side.
- `bench_depth`: "deep / shallow / no impact subs" — informs late-game
  fitness fade (tactical_progression) and 70'+ risk, not the base number.
- `venue_familiarity`: a squad rarely playing abroad/at this level. Caveat.
NO probability vector — agent2 informs, it does not predict.

**News schema** (what Claude writes into the snapshot via --extra-json):
```json
{"fetched_at_utc":"...","news_items":[{"claim":"...","team":"England",
 "player":"Bukayo Saka","claim_type":"injury|suspension|lineup|tactical|manager_quote",
 "status":"confirmed|reported|predicted|rumour","source_name":"Reuters",
 "source_tier":"A|B|C","url":"...","published_at_utc":"...",
 "freshness_hours":6,"stale":false,"model_eligible":true}]}
```
Only items with `model_eligible=true` AND tier A/B AND `stale=false` may
feed model adjustments; everything else is report-only context.

## Agent 3 — Tactical analyst (战术分析大师)
**Consumes:** snapshot lineups/squads, last-12-months head-to-head and form
from snapshot data, agent2's confirmed/predicted lineups.
**Does:** converts tactics into STRUCTURED FEATURES only. Every feature is
numeric or an enum — free text never reaches the models:
```json
{"source":"agent3_features",
 "lineup_strength_delta":{"home":-0.06,"away":0.0},
 "style_matchup":"high_press_vs_buildup|low_block_vs_possession|transition_game|balanced",
 "set_piece":{"home_threat":0.7,"home_vulnerability":0.4,
              "away_threat":0.5,"away_vulnerability":0.6},
 "progression":{"home_dribble_threat":0.8,"away_dribble_threat":0.4,
                "home_compactness":0.6,"away_compactness":0.7},
 "pace_vs_highline":{"home_exploits_away":true,"away_exploits_home":false},
 "line_matchups":[{"zone":"home_left_wing_vs_away_RB","edge":"home","size":0.7,
                   "basis":"Vinicius vs makeshift RB (B-tier lineup news)"}],
 "key_duels":[{"zone":"midfield","home_player":"Xhaka","away_player":"Hatem",
   "edge":"home","size":0.8,"propagation":"if home wins, cuts away's counter "
   "at the first pass -> away_counter_threat down",
   "basis":"Xhaka coverage/passing >> Hatem (B-tier)"}],
 "cards":{"home_suspended":["CB Name (1 game)"],"away_suspended":[],
          "home_on_yellow":["DM Name"],"away_on_yellow":["RB Name","CB Name"],
          "home_def_caution":0.0,"away_def_caution":0.15},
 "tempo_expectation":"low|medium|high",
 "h2h_note":"...",
 "narrative_appendix":"free text — human report ONLY, never debate evidence"}
```
All 0–1 scores must be grounded, in order of preference: (1) minutes-weighted
club-season stats of the expected XI (FBref set-piece/progression/take-ons,
Understat xG, Transfermarkt values, FotMob ratings — see data_sources.md
"Player-level stats"), (2) recent national-team matches, (3) A/B-tier news.
Club→NT transfer is lossy (different takers, roles, systems), so good club
data NEVER raises the adjustment caps. Each line_matchup carries a `basis`.

**Coverage rule (anti-bias):** emit `data_coverage` = share of the expected
XI with usable club-level data, per side. If coverage < 0.6 for either side,
set `low_confidence: true` and shrink that side's tactical scores toward
0.5 — otherwise the pipeline becomes systematically overconfident about
European-based squads and guess-driven for the rest. If evidence is absent
entirely, emit neutral 0.5 values rather than inventing precision.

**Mandatory & gated:** agent3_features.json is a REQUIRED artifact every
full_mode run, written to disk and passed through
`scripts/validate_features.py` before agent1. `set_piece` (all four fields,
BOTH sides) must be assessed — leaving it flat at 0.5 for a known aerial /
physical / set-piece-led side is a process failure. (Canada–Bosnia, 2026-06:
the lone goal we failed to anticipate was a Bosnia corner, because the
agent3 set-piece read was skipped.) Ground set-piece scores in FBref
set-piece xG for/against where available; otherwise recent-match dead-ball
record, and flag low_confidence. When the snapshot carries
`extra.player_ratings` (data_sources.md freeze schema), USE it: its
set_piece_xg_for/against feeds the four-way set_piece fields, npxg_*_per90
feeds agent_benham, and `xi_covered/xi_total` IS that side's data_coverage
(no fetched ratings → low coverage by construction).

**Cards & suspension (mainly a DEFENSIVE / squad-availability factor).** From
matchday 2, track yellow/red accumulation per the tournament's suspension
rule (a player is banned the next match on a second yellow across games, or
on a red). Two distinct effects:
- **Suspended players** (banned THIS match) are an availability hit exactly
  like an injury: drop them from the expected XI, push into
  `lineup_strength_delta` and — if a key CB/GK/DM — agent1's "key defender
  out" λ channel (+opponent λ). This is the main, concrete impact.
- **On a yellow** (one booking from a ban) mostly bites the DEFENCE: a
  centre-back/holding-mid who cannot risk a second yellow tackles more
  cautiously → `away/home_def_caution` 0–0.3, a small lift to the opponent's
  threat (≤0.03 on opp λ, capped), AND a next-game planning flag (a manager
  may rest him / he may be subbed early). Attackers on a yellow barely move
  the number — note it, don't inflate it.

**key_duels** (named player-vs-player, with PROPAGATION). Upgrades the coarse
line_matchups: name the two players, the zone, who wins (edge), magnitude
(size 0–1), and crucially the `propagation` — which of the OPPONENT's
tactical channels the duel breaks (e.g. "Xhaka shutting Hatem kills the
counter at the first pass → away_counter_threat down"). Ground in
player_ratings / B-tier news. A duel doesn't add a NEW λ effect on top of
the channels below; it tells you WHICH channel to move and by how much
(a won key duel of size ≥0.7 lets the corresponding channel take its
upper-cap value; a contested one (size ~0.5) takes the lower). It also feeds
the human narrative (the "three-zone duel" structure). It is bounded by the
same caps — a vivid duel never buys extra λ.

**Feature → number channel** (applied by agent1, hard caps, all logged):
- set-piece net edge = (threat − opp.vulnerability gap): ±0.04 max on own λ
- dribble_threat vs opp.compactness gap ≥ 0.3: +0.03..+0.05 on own λ
- pace_vs_highline exploit = true: +0.05 on exploiting side's λ
- each line_matchup / key_duel with size ≥ 0.6: ±0.02 per zone, max two counted
- def_caution (key defender on a yellow): ≤0.03 on the OPPONENT's λ, capped
- suspended key defender: routed through the "key defender out" rule above
- tactical_progression fitness fade: ±0.06/side max (script-supplied, capped)
- lineup_strength_delta passes through as-is (already log-scale)
Total tactical adjustment per side is clipped to ±0.15, and combined
lineup+tactics+weather+progression adjustment stays within the global ±0.3 cap.
**Confidence guard:** richer key_duels / progression detail ENRICHES the
narrative and refines WHICH capped channel fires — it must never raise the
fused 1X2 confidence. The pro report that inspired this was detailed and
still wrong (Qatar drew the 81% favourite); the market anchor + red team,
not vivid tactical prose, set the number.

## Agent 4 — Synthesis analyst (综合数据分析处理大师)
**Consumes:** agent2 report + agent3 features + market baseline from
snapshot (de-vigged via `scripts/odds_utils.py devig --method shin`).
**Does:** forms its OWN probability vector by reasoning over evidence —
anchored on the market fair probabilities, deviating only where it can cite
specific A/B-tier evidence the market may underweight. Each deviation > 3
percentage points from market must list its evidence.
**Emits:** `{"source":"agent4","probs":{...},"totals":{...},
"deviations_from_market":[{"outcome":"home","delta":+0.04,"evidence":"..."}]}`

### ⚠️ No-double-count-the-market discipline (REQUIRED — applies to agent4,
### agent_benham, agent5)
The market ALREADY carries weight 0.5 in the fusion. The constructed agent
votes exist to add INDEPENDENT signal, not to re-state the market — clustering
3 of the 4 agent votes at the market price double-counts it and drowns out
agent1's model dissent. Hard lesson (Portugal-Congo): DC was cautious
(Portugal 56.5%), I pulled agent4/benham/agent5 up to ~0.70 to hug the market
0.77, the fusion landed 0.72, Portugal DREW 1-1, and agent1 (the lone
un-pulled vote, 0.887 Brier) was the best vector while the market-hugging
fusion was the worst.
Rules:
1. When agent1/DC sits BELOW the market on the favourite and you have NO
   concrete evidence (injury, suspension, tactical mismatch, weather, rest)
   that the favourite is stronger than DC says, DO NOT pull your vote to the
   market — leave it between DC and the market (or at DC). "DC just looks too
   low" is NOT evidence; the market's 0.5 weight already represents the market.
2. Deviating from agent1/DC toward the market requires the SAME cited A/B-tier
   evidence as deviating from the market. Caution is the default when the only
   reason to move is "the market is higher".
3. This is NOT a mandate to be contrarian — market is still the anchor at 0.5.
   It means each vote reflects its OWN method honestly and is allowed to AGREE
   with DC's caution rather than reflexively overriding it.

## Agent 5 — Red team (魔鬼代言人)
**Consumes:** everything above.
**Does:** FIRST attacks weak assumptions — stale news, C-tier-only claims,
lineup uncertainty, overfit model params, ignored fatigue/travel, draw
underweighting. Each attack is a structured challenge:
`{"target":"agent1","claim_attacked":"...","why":"...","severity":"high|med|low"}`
THEN issues its own independent probability vector (per user spec, the red
team also takes a position):
`{"source":"agent5","challenges":[...],"probs":{...},"totals":{...}}`
Bound by the No-double-count-the-market discipline above: do not cluster at the
market; if agent1/DC is cautious without an evidenced reason to override, the
red team may legitimately sit at or below the market.

## Agent Benham — statistical / underlying-performance school (本厄姆派)
**Consumes:** snapshot, agent2 report, agent3 features, agent1 components,
and especially the Tier-A metrics in references/metrics.md (npxG, npxG
against, xGOT, xG over/under-performance) computed from the expected XI.
**Philosophy (encoded, not impersonated):** results lie, underlying
performance does not; reputation is not strength; decompose every team into
computable variables; distrust hot/cold streaks that diverge from npxG.
**Does:**
- Re-derives each side's strength from npxG rather than goals, and checks
  whether agent1 already applied the `--xg-home/--xg-away` correction; if a
  team's goals diverge from npxG by a wide margin, it expects regression and
  leans its vector toward the underlying number.
- Down-weights "big name" narratives and small-sample form; up-weights
  squad structural stability (settled XI, set-piece strength, GK xGOT).
- Emits an independent probability vector that JOINS the fusion.
- Bound by the No-double-count-the-market discipline (see Agent 4): benham
  anchors on UNDERLYING xG, not the market — if the npxG view agrees with DC's
  caution, it stays cautious; it does not jump to the market just because the
  market is higher.
**Emits:**
```json
{"source":"agent_benham",
 "probs":{"home":..,"draw":..,"away":..},
 "totals":{"over_2.5":..},
 "underlying_view":{"home_npxg_per90":1.6,"away_npxg_per90":1.1,
                    "home_finishing":"overperforming +0.4/g, expect regression"},
 "deviations_from_market":[{"outcome":"away","delta":+0.05,
   "evidence":"Morocco npxG top-8 last 12m vs goals-based rating (FBref)"}],
 "data_coverage":{"home":0.9,"away":0.6}}
```
If Tier-A data coverage < 0.6 for a side, shrink toward agent1's vector and
set `low_confidence:true` (same anti-bias rule as agent3).

## Agent Flow — cross-venue money-flow analyst (资金流分析师)
**NON-voting** (like agent_cards). Runs `scripts/flow_analyzer.py --state ..`.
**Consumes:** a flow_state.json carrying the Pinnacle shin fair probs (anchor)
plus whatever venue data is reachable, and optionally the model's `bet_candidate`
+ `line_movement_read`.
**Purpose:** answer "what is the REAL MONEY doing, and does it confirm or fade
our edge?" — by normalising every venue to a common 1X2 implied-prob space and
reading divergence / steam / smart-money concentration. It is a sharp-signal /
news detector, NOT a probability estimate — so it NEVER emits a vector and NEVER
moves the fused number; it feeds agent_bloom.
**Venues (each optional, per-venue status recorded, never fabricated):**
- **Polymarket** — public Gamma (market+token lookup) / CLOB (book, midpoint,
  price history) / Data (trades, 24h volume, open interest, top holders) APIs;
  NO key. Deepest crypto WC liquidity.
- **on-chain (Azuro / Overtime-Thales / SX)** — subgraph GraphQL; config-driven
  (most need a The Graph API key now → skipped cleanly if absent). Confirmation
  layer; small liquidity.
- **Betfair Exchange** — `listMarketBook` → `totalMatched` + per-runner volume +
  back/lay ladder. The only true order-flow with money behind it. Needs an
  ACTIVATED LIVE app key + cert login (delayed key returns NO matched volume →
  money-flow blind). Skipped without creds.
- **book splits** — bets%/handle% (DraftKings/VSiN/Action) passed in via state.
**Computes:** cross-venue implied-prob table + dispersion; money-vs-tickets
(handle% ≫ bets% = sharp side); flow_read (steam/smart-money/flat/noise);
smart-money note (Polymarket whale/top-holder skew, Betfair back/lay imbalance);
liquidity / get-on-ability; a confidence scaled by liquidity × venue agreement.
**Emits a verdict (no probs):**
```json
{"source":"agent_flow","non_voting":true,
 "implied_probs_by_venue":{"home":{...},"draw":{...},"away":{...}},
 "cross_venue_dispersion":0.01,"money_vs_tickets":"handle_favours_draw|aligned|na",
 "flow_read":"steam_toward_X|smart_money_on_X|flat|noise",
 "smart_money_note":"...","liquidity":{"betfair_gbp":..,"polymarket_usd":..,"getonable":true},
 "qualitative":"2-4 sentences","recommendation":"align_with_flow|fade_or_stand_down|
   follow_steam_investigate|respect_sharp_handle|no_actionable_signal",
 "confidence":0.x,"caveats":[...]}
```
**Recommendation feeds agent_bloom**, which still owns the final execution
verdict: if flow is on the SAME side as the model's value → `align_with_flow`
(confirm); if money is AGAINST it → `fade_or_stand_down` (edge may be front-run /
stale — hunt the news the market sees); thin liquidity → `no_actionable_signal`.
**Hard constraints:** read-only analysis of public market data only — NEVER
places on-chain/exchange bets, NEVER advises evading limits/KYC/geo-restrictions.
Polymarket is geo-restricted (US persons) with a different bettor population and
crypto wash-trade/low-liquidity manipulation risk → weighted DOWN by liquidity,
never reported as "sharp money confirmed".

## Agent Bloom — market / execution school (布鲁姆派)
**Consumes:** the near-final picture — market_snapshot (shin fair probs),
line_movement output if a prior snapshot exists, **agent_flow's money-flow
verdict** (cross-venue read + recommendation), all agent vectors, and the
fused interim from a dry-run aggregation.
**Philosophy (encoded, not impersonated):** say little; never chase a
narrative; the only questions are *is the price wrong* and *could a
syndicate actually get the bet on*. Low margin, high discipline,
execution over prediction.
**Does NOT emit a probability vector.** Instead audits:
- **Price deviation:** where does the model edge sit vs shin fair probs, and
  is it beyond plausible noise given de-vig uncertainty.
- **Cross-market coherence:** do 1X2, Asian handicap and totals imply
  mutually consistent probabilities; a lagging market is the real signal.
- **Line movement / steam:** synchronised multi-book moves (informed) vs
  single-book noise; open→close trajectory.
- **Execution feasibility:** is the edge in a liquid market (AH/totals on a
  major) or a thin one; would limits/closing time allow getting on; flag if
  the "edge" only exists at a soft book that limits winners.
**Emits a verdict:**
```json
{"source":"agent_bloom",
 "price_assessment":"market_efficient|model_edge_credible|model_likely_wrong",
 "edge_after_devig":{"home":+0.01,"draw":-0.02,"away":+0.03},
 "cross_market_coherence":"consistent|totals_lagging|ah_lagging",
 "line_movement_read":"steam_toward_away|flat|noise",
 "execution":{"market":"asian_handicap","liquidity":"high|low",
              "getonable":true,"note":"edge only at soft book → discount"},
 "verdict":"no value / thin edge, do not force action"}
```
agent_bloom's verdict can flag a high-severity challenge in the review (e.g.
"edge vanishes after proper de-vig" or "cross-market says totals is the
mispriced leg, not 1X2"), forcing a re-check — but it never edits the fused
number directly.

## Agent Desk — closing synthesis & recommendation (研判台 / 首席研判)
**NON-voting; runs LAST** (after aggregator + kelly + agent_bloom), because it
needs to see everything. HYBRID: `scripts/desk_synthesizer.py` is the
deterministic guard-rail half; Claude writes the synthesis prose from its
scaffold. It is the "head of desk" that turns every analyst's note into one
actionable brief — distinct from the Benham/Bloom two-school *perspectives*: the
desk INTEGRATES all soft analysts (qualifier, intel, tactical, cards, flow,
bloom) + the fused numbers + the kelly/no_bet result into a synthesis and
concrete recommendations.
**Consumes:** fused 1X2 + disagreement band + totals (aggregator), edge/kelly
(incl. no_bet), and the soft layers: qualifier stance, agent2 intel (tiered),
agent3 tactical, agent_cards, agent_flow, agent_bloom.
**Produces:** (a) a consolidated synthesis grouped by theme (tactical / intel /
stance / discipline / market-flow); (b) a signal-coherence map — where soft
signals corroborate vs CONTRADICT (conflicts MUST be surfaced, not hidden);
(c) one or more concrete recommendations, each typed:
  - `main` — primary 1X2/AH/totals bet, ONLY if it passes Kelly + the band floor;
  - `alt_angle` — soft-info-driven angle even when 1X2 is no_bet (totals, cards,
    BTTS, player props);
  - `watch` — pre-bet action (T-75min XI check, line-movement radar);
  - `stand_down` — explicit "do not bet X" when soft info contradicts the edge.
**Hard constraints (enforced by the script):** NON-voting (never moves the fused
1X2); a leg Kelly/band killed CANNOT be a `main` — at most `watch`/`stand_down`;
confidence capped by the lowest evidence tier driving it (C-tier-only → low);
conflicts surfaced explicitly; never certainty language; "informational only".
**Emits (scaffold, the LLM fills the prose):**
```json
{"source":"agent_desk","non_voting":true,
 "synthesis_scaffold":{"tactical":..,"intel":..,"stance":..,"discipline":..,"market_flow":..},
 "signal_coherence":{"aligned":[...],"conflicts":[...]},
 "dominant_driver":"...","recommendations":[{"rank":1,"type":"watch","market":"1x2",
   "selection":"draw","ref_price":3.52,"stake_hint":"...","soft_rationale":"...",
   "confidence":0.x,"guard":"respects no_bet/band"}],"confidence":0.x,"caveats":[...]}
```
It owns the report's closing "研判 + 推荐" section.

## Agent Cards — discipline / bookings analyst (罚牌分析师)
**Runs after agent3, NON-voting.** Produces a SEPARATE required output value —
the expected number of CARDS — and NEVER touches the 1X2 fusion. Cards are
high-variance; this is a prediction value (and an edge only if a cards market
exists), not a 1X2 input.
**Combines the three drivers (per the user's spec):**
1. **Referee** — the assigned official's cards-per-game average (the single
   strongest signal). Fetch the appointment + the ref's average each match
   (web/FotMob); CONMEBOL refs run card-heavy, EU refs lighter. If unknown,
   neutral baseline + low_confidence (never faked).
2. **Both teams' history** — each side's recent cards-RECEIVED per game (and
   fouls/game as a proxy when exact cards are paywalled — flag the estimate).
3. **Tactics / style** — from agent3 (physical sides, combative midfielders,
   low-scoring grind that invites tactical fouls) and the qualifier (must-win /
   knockout tension), expressed as BOUNDED multipliers so style/stakes nudge
   but never dominate the data.
**Model:** `scripts/cards_model.py --state cards_state.json`. λ_total =
blend(referee_avg, home+away cards/game) × capped tactical mult; Poisson over
total cards → expected total, over/under lines, per-team split, P(≥1 red).
**Emits:**
```json
{"source":"agent_cards","expected_total_cards":5.35,
 "per_team_expected":{"home":2.29,"away":3.06},
 "over_under":{"over_3.5":0.78,"over_4.5":0.62,"over_5.5":0.44},
 "p_at_least_one_red":0.15,"low_confidence":true,
 "components":{"referee_avg":5.3,"referee_name":"...","tactical_mult":1.11}}
```
**Discipline:** never fabricate a referee or team average; missing data →
neutral baseline + low_confidence, stated in the report. Models total CARDS
(yellow+red counts), not booking-POINTS (Y=1/R=2) — convert if a book quotes
points. Edge only vs an explicit cards market (most WC fixtures have none →
context-only). The value does NOT enter the scorekeeper's 1X2 Brier/CLV.


## Consistency review (the only "debate")
- Each high-severity challenge that identifies a FACTUAL error (wrong
  player status, stale item used, mis-set adjustment) forces the targeted
  agent to correct inputs and RE-EMIT its vector via its scripts/process.
- Persuasion without a factual error changes nothing.
- Max 2 review rounds. Log all challenges and re-emissions.

## Aggregation (deterministic, final)
`python scripts/aggregator.py --inputs vectors.json --market-weight 0.5`
- market = shin-devigged snapshot odds (Pinnacle preferred), weight 0.5
- agent1 / agent_benham / agent4 / agent5 split the rest EQUALLY
  (user-mandated; do not auto-tune. scorekeeper.py per-agent tables are the
  only evidence basis on which the user may later change weights manually).
  agent_bloom and agent2/agent3 carry no probs and do not vote.
- `disagreement_band_1x2` is the uncertainty band; its lower bound feeds
  kelly.py's no-bet condition.
- After fusion, attach agent_bloom's verdict and execution read to the
  report; if it says `model_likely_wrong` or `no value`, the edge section
  must lead with that caution.

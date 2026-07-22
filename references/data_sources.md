# Data Sources (verified 2026-06)

All endpoints below were verified against official docs. Refresh rates are
quoted from provider documentation. Keys go in environment variables.

## Tier 1 — primary (used by scripts/snapshot.py)

### The Odds API (odds + line movement) — `THE_ODDS_API_KEY`
- Base: `https://api.the-odds-api.com/v4`
- Sport keys: `soccer_fifa_world_cup`, `soccer_fifa_world_cup_winner`
- Odds: `/sports/soccer_fifa_world_cup/odds?regions=us,uk,eu,au&markets=h2h,totals&oddsFormat=decimal&apiKey=KEY`
  - ⭐ ALWAYS use `regions=us,uk,eu,au` (snapshot.py default). `au` adds the
    Australian books — **sportsbet, tab, ladbrokes_au, neds, pointsbetau,
    betr_au, tabtouch, playup, betfair_ex_au** — which are recreational/public-
    money indicators: when the AU books are SHORTER than Pinnacle on a side, AU
    public money is piling on it (e.g. 2026-06-25 CZE-MEX: Pinnacle Mexico 1.78
    but sportsbet 1.75 / TAB 1.70 → AU public heavy on Mexico). `us` adds
    draftkings/fanduel/betmgm/bovada/betrivers. Cross-book dispersion + the
    AU-vs-Pinnacle gap are the fine-grained "small move" signals; line_shopping
    gives best price across all ~59 books. Cost: 4 regions × 2 markets = 8
    credits/call (budget vs the 500/mo free tier).
  - ❌ **bet365 is NOT on The Odds API (any region)** and we do NOT scrape it
    directly (anti-bot/geo/ToS). To add bet365 you need a paid aggregator that
    carries it (OddsJam / OpticOdds / BetsAPI) — provide that key to wire it in;
    otherwise the AU+US+UK+EU book set + Pinnacle + Polymarket + Betfair cover it.
    (Crownbet no longer exists — merged into Sportsbet.)
- Event odds (props etc.): `/sports/{sport}/events/{eventId}/odds?...`
- Refresh: featured markets 60s pre-match / 40s in-play; outrights 5min;
  exchange markets 30s/20s. Interval tightens from T-6h to kickoff.
- Historical snapshots: 5-min granularity, PAID plans only.
- Free tier: 500 credits/month — one region+market call costs multiple
  credits. Multiple keys may be set comma-separated; snapshot.py rotates.
- Use the Pinnacle book in responses as the "sharp" reference price.

### API-Football (OPTIONAL, paid plans only) — `API_FOOTBALL_KEY`
- Activates automatically in snapshot.py when the key is set. Free plans do
  NOT cover season 2026 — absence of this key is the normal free-stack state.
- Used endpoints: `/fixtures?league=1&season=2026&date=`,
  `/fixtures/lineups`, `/injuries?fixture=`, `/standings?league=1&season=2026`.
- When present, it becomes the primary lineups/injuries structured source,
  cross-checked against news pages.

### BALLDONTLIE FIFA World Cup API — `BALLDONTLIE_KEY` (free signup)
- Status: functional but less battle-tested than the other sources — on the
  FIRST real run verify field schema and 2026 coverage before agents rely
  on it; snapshot.py records per-endpoint errors for exactly this purpose.
- Base: `https://api.balldontlie.io/fifa/worldcup/v1`
- Auth header: `Authorization: YOUR_KEY`
- Endpoints: `/teams /matches /standings /lineups /events /odds
  /player_stats /team_stats` ; `seasons[]=2018|2022|2026`
- Purpose-built for the World Cup; includes odds, shot maps. Free tier is
  rate-limited — cache responses inside the snapshot.

### football-data.org v4 (cross-check) — `FOOTBALL_DATA_TOKEN`
- Base: `https://api.football-data.org/v4` ; World Cup code `WC` (id 2000)
- `/competitions/WC/matches`, `/competitions/WC/standings`
- No odds / no injuries. Use only to validate fixtures, scores, tables.

### Open-Meteo (weather) — no key
- `https://api.open-meteo.com/v1/forecast?latitude=..&longitude=..&hourly=temperature_2m,relative_humidity_2m,precipitation,precipitation_probability,wind_speed_10m,wind_gusts_10m,cloud_cover&start_date=..&end_date=..&timezone=UTC`
- Hourly, 16-day horizon; North America has 15-min data and 1–3h model
  updates (HRRR). Historical Forecast API (same format, from ~2021) for
  backtesting. Free non-commercial 10k calls/day, CC BY attribution.
- ALWAYS query venue coordinates from assets/venues.json, never city names.
- Venue roof matters more than the forecast: weather features are scaled by
  `weather_relevance` (fixed/retractable roofs ≈ 0.1–0.3).

## Tier 2 — fetched by Claude with web tools, written into the snapshot

### Player-level stats (for agent3 tactical scores)
Aggregate the expected XI's club-season numbers (minutes-weighted) to ground
set-piece / progression / dribble scores:
- **FBref** (fbref.com, free, Opta-powered): per-player set-piece involvement,
  progressive carries/passes, successful take-ons, aerial duels, SCA/GCA.
  Player pages + league tables; fetch pages at snapshot time.
- **Understat** (understat.com, free): xG/xA shot-level data, top-5 European
  leagues only — coverage gap for non-European-based players.
- **Transfermarkt**: squad market values (lineup_strength_delta grounding).
- **FotMob**: match ratings and recent national-team form, unofficial.
Caveats: club→NT transfer is attenuated (caps unchanged); coverage is biased
toward European leagues — agent3 MUST report `data_coverage` per side and
degrade confidence below 0.6 (see agents.md). Fetch pages via web tools at
snapshot time; do not build scrapers against these sites in production.

**Freeze schema** — write what you fetch into the snapshot via --extra-json
under `player_ratings`, so agent3/agent_benham read frozen data, not live
pages. Per side, cover as much of the expected XI as you can find:
```json
"player_ratings": {
  "Paraguay": {
    "source": "FBref+FotMob", "fetched_at_utc": "...",
    "xi_covered": 8, "xi_total": 11,
    "set_piece_xg_for_per90": 0.22, "set_piece_xg_against_per90": 0.10,
    "npxg_for_per90": 1.15, "npxg_against_per90": 1.00,
    "aerial_threats": ["G. Gomez", "Alderete"],
    "key_players": [{"name":"...","fotmob_rating":7.3,"role":"...",
      "last_match":{"opponent":"...","comp":"WC2026 MD1","minutes":90,
        "rating":7.8,"goals":1,"assists":0,"knock":false}}],
    "team_last_match":{"opponent":"...","comp":"WC2026 MD1","result":"W 2-1",
      "date_utc":"...","note":"who impressed / faded / picked up a knock"}
  },
  "United States": { ... }
}
```
`last_match` (per key player) and `team_last_match` carry the MOST RECENT
showing — prefer the team's already-played WC game (top weight, see SKILL.md
in-tournament rule). agent3 reads it for form/fitness and
`lineup_strength_delta` (a starter who played 90' and rated 7.5 last match is
sharper than one returning from a knock); agent_benham folds the WC-game
npxG in. A player who picked up a `knock` is a lineup risk — flag, don't
assume he starts.
`xi_covered / xi_total` IS the per-side `data_coverage` agent3 should report
(≥0.6 → full-confidence tactical scores; below → shrink toward 0.5). When
`player_ratings` is absent, agent3 falls back to B-tier news + judgement and
coverage is low by construction — say so. set_piece_xg_for/against feeds the
four-way `set_piece` fields; npxg_*_per90 feeds agent_benham's vector.

### ESPN unofficial endpoints (free, no key, no SLA)
- Scoreboard: `http://site.api.espn.com/apis/site/v2/sports/soccer/fifa.world/scoreboard`
- Standings: `https://site.api.espn.com/apis/v2/sports/soccer/fifa.world/standings`
- Team news: `https://site.api.espn.com/apis/site/v2/sports/soccer/fifa.world/news`
- Undocumented; structure can change without notice. Treat as best-effort.

### Pre-match news pages (fetch, summarise into snapshot `extra`)
- ESPN World Cup injury tracker (single page, continuously updated)
- theScore World Cup injury tracker (per-player status granularity)
- RotoWire World Cup page (predicted + confirmed lineups; lineups release
  ~60–75 min before kickoff)
- BBC Sport football, FIFA.com official match pages
- Reuters has NO public RSS; reach it via news pages or paid aggregators.
- NewsAPI free tier has a 24h delay — unusable for pre-match freshness.

### Information SPEED & freshness — pull the fastest source, at the right moment
We can't subscribe to push feeds via web tools, so the edge is (1) picking
the sources that PUBLISH fastest and (2) pulling them at the critical window,
not 15 h early. Ranked fastest → slowest by info type:

| Info | Fastest (pull at T-75min) | Slower / fallback | Notes |
|---|---|---|---|
| **Confirmed XI** | Sofascore, FotMob, Flashscore (push the instant it's posted); official federation/team **X** accounts; FIFA.com match page | RotoWire/ESPN *predicted* XIs | RotoWire is a PROJECTION; treat as B(predicted) until a confirmed feed shows the real XI |
| **Breaking injury / late fitness test** | beat reporters on **X** (fastest, but C-tier until an A/B outlet confirms); team official channel (A) | ESPN/theScore trackers | a fitness test fails ~T-90min — only a T-75min pull catches it |
| **Suspensions / cards** | FIFA.com, Sofascore match page | ESPN | from matchday 2; feeds agent3 `cards` |
| **Line movement / sharp money** | `scripts/line_read.py` — multi-source CAPTURE+DIFF (Pinnacle sharp anchor / AU-avg public / **bet365 via BetsAPI, FREE 500k-req/mo = high-freq tracker**) | The Odds API snapshot cadence | judges from the CHANGE, see below |
| **Live in-play** (mode E) | Sofascore live, FotMob live, ESPN live (minute/cards/xG) | The Odds API /scores (score only) | The Odds API has no minute/cards |

**The line is a news detector (use the market's speed FOR you).** The single
cheapest way to never miss what the market already knows: take a fresh market
snapshot near kickoff and diff it with `line_movement.py`. If a price moved
(esp. Pinnacle/Betfair) and you have NO public news explaining it, that move
IS the signal — informed money saw something (a leaked XI, a failed fitness
test). Go search for the news the market is already pricing, before T-75min.

**JUDGING FROM THE CHANGE (not just the level) — `scripts/line_read.py`.** Run
it at T-6h (baseline), T-30min, and pre-KO. It captures each source in prob
space, diffs vs the previous capture, and CLASSIFIES the move so you judge from
the change, not a single snapshot:
- **CONSENSUS_STEAM** (all sources move the same way ≥1.5pp) → informed/news;
  FOLLOW it. If it moves toward your bet = CONFIRM, against = ⚠ reduce/reconsider.
- **SHARP_LEADS** (Pinnacle/bet365 move, AU flat) → sharp money; the sharp
  direction is the truth, AU will catch up.
- **PUBLIC_DRIFT** (AU/soft books move, Pinnacle flat) → recreational money;
  Pinnacle is the truth, the drift is often fade-able.
- **STABLE** → no informed move (e.g. 2026-06-25 CZE-MEX pre-KO: over2.5 held at
  AU 0.467 / bet365 0.474 → my under bet not threatened).
Usage: `line_read.py --home H --away A --b365-fi <FI> --bet-outcome under2.5|home|...`
(`under2.5` auto-inverts the over2.5 line). bet365 FI from BetsAPI
`/v1/bet365/upcoming?sport_id=1`. Because bet365 is FREE & unlimited it is the
high-frequency leg; Pinnacle/AU (Odds-API credits) are pulled less often.

**Timing rule.** Build the analysis snapshot when asked, but for any bet take
a SECOND snapshot at ~T-75min (snapshot.py --lineups-confirmed) pulling the
Sofascore/FotMob confirmed XI + a fresh market read; diff with line_movement.
Never act on the T-15h predicted-XI snapshot — that is the stale data the
market has long since moved past.

**Fetch practicality.** Sofascore/FotMob/Flashscore publish fast but render
client-side — WebFetch on the HTML page often returns nothing. Target their
UNOFFICIAL JSON instead (e.g. ESPN
`site.api.espn.com/apis/site/v2/sports/soccer/fifa.world/scoreboard` — verified
live, carries status/minute/events). For Sofascore/FotMob use their
api/JSON endpoints, not the web page. X is fastest for breaking news but is
hard to fetch and noisy — only promote an X claim to B/A once a listed
outlet corroborates it (source_credibility.md).

## Tier 3 — money flow (optional, strongest real-money signal)

**Consumed by `agent_flow` (scripts/flow_analyzer.py) — NON-voting.** All of
Tier 3 is read-only sharp-signal detection; it informs the bet decision via
agent_bloom and NEVER moves the fused probability. Read-only only: the skill
never places on-chain/exchange bets and never advises evading limits/KYC/geo.

### Polymarket — public, NO key (deepest crypto WC liquidity)
- **Gamma** `https://gamma-api.polymarket.com` — markets/events/sports/search →
  find the fixture market + its outcome TOKEN IDs (and `volume24hr`).
- **CLOB** `https://clob.polymarket.com` — `/midpoint?token_id=`, `/book?token_id=`,
  `/price?token_id=&side=`, price history. Public read needs no auth.
- **Data** `https://data-api.polymarket.com` — `/trades?market=<condition_id>`,
  `/holders`, positions, open interest → smart-money/whale concentration.
- Convert outcome-token midpoints to implied probs and normalise to 1X2. Pass
  `token_ids{home,draw,away}` (+ `condition_id`) or prefetched `probs` in the
  flow_state. Geo-restricted for US persons; different bettor population +
  wash-trade risk → weight by liquidity, never "sharp confirmed".

### On-chain sportsbooks (Azuro / Overtime-Thales / SX) — subgraph GraphQL
- Config-driven in flow_state (`{url, query, api_key}`); most The Graph
  decentralised endpoints now need an API key → flow_analyzer skips cleanly if
  absent. Smaller liquidity → confirmation layer only.

### Betfair Exchange API — requires Betfair account + LIVE app key
- `listMarketBook` → totalMatched + per-price traded volume + back/lay ladder
  (max 5 req/s per marketId). Exchange Stream API for push updates.
- DELAYED app keys do NOT return totalMatched → money-flow BLIND; you need an
  ACTIVATED LIVE key. World Cup match-odds markets routinely match millions GBP
  — real order flow, unlike bets%/handle% pages.
- **Getting a key:** open + KYC-verify a Betfair account → Developer Program
  Accounts API Demo Tool → run `createDeveloperAppKeys` (unique app name) → get
  a Delayed (active) + Live (inactive) key. Activate Live: KYC-verified account
  + one-off fee (~£299–£499; AUS via Betfair AU is a separate/free flow). For
  non-interactive use, create a self-signed SSL cert and log in via
  `identitysso-cert.betfair.com/api/certlogin` for a session token.
- **env:** `BETFAIR_APP_KEY`, `BETFAIR_USERNAME`, `BETFAIR_PASSWORD`,
  `BETFAIR_CERT`, `BETFAIR_KEY` (cert/key file paths). flow_analyzer maps
  runners→home/draw/away via flow_state `betfair.runner_map`.

### Betting splits pages (US books; weaker, percentage-only)
- DraftKings splits, VSiN (≈5-min refresh, DK-based), Action Network.
- Output only as `market_signal` fields (bets_pct, handle_pct, gap,
  reverse_line_movement) — never as "sharp money confirmed". Passed to
  flow_analyzer as `splits{bets_pct,handle_pct}`; handle% ≫ bets% = sharp side.

### Betting splits pages (US books; weaker, percentage-only)
- DraftKings splits, VSiN (≈5-min refresh, DK-based), Action Network.
- Output only as `market_signal` fields (bets_pct, handle_pct, gap,
  reverse_line_movement) — never as "sharp money confirmed".

## Backtest data
- football-data.co.uk free CSVs (historical odds incl. Pinnacle closes)
- BALLDONTLIE seasons 2018/2022 for World Cup history
- The Odds API historical endpoint (paid) for line-movement studies

## Known constraints (state these in reports when relevant)
- API-Football free tier does NOT cover current seasons → not in the free
  stack. If the user has a paid key, endpoints are in this repo's history:
  `/fixtures /injuries /standings /odds /predictions` with `league=1`.
- "Free + real-time + high quality" is a triangle: the free stack above is
  adequate for pre-match analysis but cannot do dense intraday odds
  tracking. Say so rather than fabricating granularity.

### FotMob semi-auto player_ratings (browser, bypasses 403)
FBref/Sofascore block automation even in a real browser (Sofascore data pages
403). FotMob works: real Chrome (agent-browser) loads the page, data is in
`__NEXT_DATA__`. Working pipeline:
  scripts/fotmob_ratings.sh <team-slug> --name "Germany"
resolves slug→id (assets/fotmob_team_ids.json, all 48 WC teams), fetches the
team page via scripts/browser_fetch.sh, parses with scripts/fotmob_extract.py.
RELIABLE: squad names/heights/ids + aerial threats (height≥188) → grounds
key_duels. VARIABLE: per-category stat leaders (rating/xG/xA/chances) — present
when FotMob tracked that team's recent comp (e.g. Switzerland qualifying), empty
for friendly-only teams (Germany/Curaçao pre-tournament). It is a HINT layer;
agent3 still sets data_coverage/low_confidence honestly. Be polite (built-in 2s
sleep), low volume, personal-research use.

# Source Credibility Table (FIXED — classify only, never re-judge)

Agent2 assigns each news item a tier by matching its origin to this table.
The LLM's job is classification, not discretion. If a source is not listed,
assign tier C and flag `unlisted_source: true`.

| Tier | Sources | Treatment |
|---|---|---|
| A | Official federation/team announcements; FIFA.com; official press conferences (direct quotes from manager/medical staff); official squad lists | Treat as fact. Overrides lower tiers on conflict. |
| B | ESPN, BBC Sport, Reuters, theScore, The Athletic, Sky Sports, major national outlets (L'Équipe, Marca, Globo, Kicker, etc.) | Treat as reliable reporting. On conflict within B: prefer the more recent, and the outlet closest to the team's country. |
| B (predicted) | RotoWire predicted lineups; ESPN projected XIs; any "expected/predicted" lineup | Reliable as *projection* — always carry the label `predicted`, never present as confirmed. |
| C | Aggregator accounts, fan sites, social media posts, tipster content, unlisted sources | Use only as a lead to verify against A/B. Never let a C-only claim adjust model inputs. |

## Conflict resolution procedure
1. Higher tier wins.
2. Same tier → newer timestamp wins; record both with `conflict: true`.
3. A-tier silence + B-tier claim → report as "B-tier reported, not officially
   confirmed".
4. Output every item with: `claim, tier, source_name, url, published_at,
   freshness_hours, conflict`.

## Freshness rules (per claim_type)
| claim_type | stale after | note |
|---|---|---|
| confirmed lineup | 75 min | official XIs drop ~60-75 min pre-kickoff; anything earlier claiming "confirmed" is suspect |
| predicted lineup | 24 h | always labelled `predicted`, never confirmed |
| injury report | 72 h | tournament squads change fast |
| manager press conference | 48 h | |
| training absence report | 48 h | |
| social media / unlisted | n/a | never model-eligible regardless of freshness |
Stale items get `stale: true` and are excluded from model adjustments
until re-verified.

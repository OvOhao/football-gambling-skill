"""cards_model.py — discipline / bookings model for the agent_cards analyst.

Predicts the number of CARDS in a match by blending the three drivers the user
specified: (1) the assigned referee's cards-per-game average — the single
strongest signal in any bookings model; (2) both teams' recent cards-RECEIVED
per game (historical discipline); (3) tactical/style multipliers from agent3 +
the qualifier (physical sides, must-win stakes, derby heat, low-scoring grind).

Both the referee term and the (home+away) team term are estimates of the SAME
quantity — total cards shown in this match — so we blend them, then apply a
BOUNDED product of tactical multipliers (capped so style/stakes can nudge but
never dominate the data). Output is a Poisson distribution over total cards:
expected total, over/under lines, a per-team split, and P(>=1 red).

Discipline: never fabricate. If the referee or a team's average is unknown,
pass a neutral baseline AND set low_confidence — the model shrinks toward the
competition mean and SAYS so. Cards are high-variance; this is a CONTEXT output
value, and only an explicit cards market (if present) turns it into an edge.

Input state JSON (scripts/build_cards_state or agent_cards assembles it):
{
  "fixture": "Sweden vs Tunisia",
  "referee": {"name": "...", "avg_cards": 4.2, "avg_reds": 0.15, "source": "..."},
  "home": {"team": "Sweden",  "cards_per_game": 1.8, "n": 10, "source": "..."},
  "away": {"team": "Tunisia", "cards_per_game": 2.6, "n": 10, "source": "..."},
  "tactical": {"stakes_mult": 1.08, "style_mult": 1.05, "extra_mult": 1.0,
               "notes": "both must-win; Laïdouni/physical Tunisia; low-scoring grind"},
  "w_referee": 0.5,
  "lines": [3.5, 4.5, 5.5],
  "low_confidence": false
}

CLI: python cards_model.py --state cards_state.json
"""
import argparse
import json
import math

# Competition fallbacks (men's World Cup group stage, broad public priors).
# Used ONLY when real data is missing, and they force low_confidence.
DEFAULT_REF_CARDS = 4.0
DEFAULT_REF_REDS = 0.12
DEFAULT_TEAM_CPG = 2.0          # cards received per game, neutral
MULT_CAP = (0.80, 1.30)         # tactical product is bounded — data leads
LAMBDA_CAP = 9.0                # sanity ceiling on total cards
DEFAULT_LINES = [3.5, 4.5, 5.5]


def pois_over(lmbda, line):
    """P(total > line) for an integer-count Poisson (line is .5)."""
    k = int(math.floor(line))   # over 3.5 == >=4 == 1 - P(0..3)
    cdf = sum(math.exp(-lmbda) * lmbda ** i / math.factorial(i)
              for i in range(0, k + 1))
    return round(1.0 - cdf, 4)


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    st = json.load(open(args.state))

    warns = []
    low_conf = bool(st.get("low_confidence"))

    ref = st.get("referee") or {}
    ref_avg = ref.get("avg_cards")
    if ref_avg is None:
        ref_avg = DEFAULT_REF_CARDS
        low_conf = True
        warns.append("referee avg_cards missing — using competition baseline "
                     f"{DEFAULT_REF_CARDS}; low_confidence forced")
    ref_reds = ref.get("avg_reds", DEFAULT_REF_REDS)

    home, away = st.get("home") or {}, st.get("away") or {}
    h_cpg = home.get("cards_per_game")
    a_cpg = away.get("cards_per_game")
    if h_cpg is None:
        h_cpg = DEFAULT_TEAM_CPG
        low_conf = True
        warns.append("home cards_per_game missing — neutral baseline; low_confidence")
    if a_cpg is None:
        a_cpg = DEFAULT_TEAM_CPG
        low_conf = True
        warns.append("away cards_per_game missing — neutral baseline; low_confidence")

    # blend the two same-unit estimates of total cards in this match
    w_ref = clamp(st.get("w_referee", 0.5), 0.0, 1.0)
    team_total = h_cpg + a_cpg
    lambda_base = w_ref * ref_avg + (1.0 - w_ref) * team_total

    # bounded tactical product (style/stakes nudge, never dominate)
    tac = st.get("tactical") or {}
    raw_mult = (tac.get("stakes_mult", 1.0) * tac.get("style_mult", 1.0)
                * tac.get("extra_mult", 1.0))
    mult = clamp(raw_mult, *MULT_CAP)
    if raw_mult != mult:
        warns.append(f"tactical multiplier {raw_mult:.3f} capped to {mult:.2f} "
                     f"(bounds {MULT_CAP}) — style/stakes cannot dominate data")

    lambda_total = clamp(lambda_base * mult, 0.5, LAMBDA_CAP)

    # per-team split by cards-received share, with optional tactical tilt
    share_h = h_cpg / team_total if team_total else 0.5
    tilt = clamp(tac.get("home_tilt", 0.0), -0.15, 0.15)  # +tilt -> more on home
    share_h = clamp(share_h + tilt, 0.05, 0.95)
    exp_home = round(lambda_total * share_h, 2)
    exp_away = round(lambda_total * (1 - share_h), 2)

    lines = st.get("lines") or DEFAULT_LINES
    over_under = {f"over_{ln}": pois_over(lambda_total, ln) for ln in lines}

    # reds: independent thinned Poisson, scaled by stakes only (style already in)
    red_lambda = ref_reds * clamp(tac.get("stakes_mult", 1.0), 0.8, 1.3)
    p_red = round(1.0 - math.exp(-red_lambda), 4)

    out = {
        "source": "agent_cards",
        "fixture": st.get("fixture"),
        "expected_total_cards": round(lambda_total, 2),
        "per_team_expected": {"home": exp_home, "away": exp_away},
        "over_under": over_under,
        "p_at_least_one_red": p_red,
        "most_likely_total": int(round(lambda_total)),
        "components": {
            "referee_avg": ref_avg, "referee_name": ref.get("name"),
            "home_cards_per_game": h_cpg, "away_cards_per_game": a_cpg,
            "w_referee": w_ref, "lambda_base": round(lambda_base, 3),
            "tactical_mult": round(mult, 3),
        },
        "low_confidence": low_conf,
        "tactical_notes": tac.get("notes"),
        "basis": ("blend(referee_avg, home+away cards/game) x bounded tactical "
                  "mult; Poisson over total cards. CONTEXT value — cards are "
                  "high-variance; edge only vs an explicit cards market."),
        "warnings": warns,
        "caveat": "Total CARDS (yellow+red counts), not booking-points (Y=1/R=2) "
                  "markets — convert if a book quotes points.",
    }
    s = json.dumps(out, indent=2, ensure_ascii=False)
    if args.out:
        open(args.out, "w").write(s)
        print(f"cards model -> {args.out}  (E[cards]={out['expected_total_cards']}, "
              f"low_confidence={low_conf})")
    else:
        print(s)


if __name__ == "__main__":
    main()

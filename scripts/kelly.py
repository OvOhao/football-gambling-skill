"""Fractional Kelly with hard risk caps and a no-bet condition.

f_full = (p*O - 1) / (O - 1)   for decimal odds O and model probability p.

No-bet condition: stake only if the LOWER bound of the probability
disagreement band still yields positive edge after margin. Hard caps:
fraction of Kelly (default 0.25), max single stake (default 2% bankroll).

This script is informational only — it sizes a hypothetical stake; it never
places orders. Output always carries risk flags.

CLI:
  python kelly.py --prob 0.48 --prob-low 0.43 --odds 2.25 \
      --kelly-fraction 0.25 --max-stake-pct 2.0
"""
import argparse
import json


def kelly(prob, odds):
    b = odds - 1
    return (prob * odds - 1) / b if b > 0 else 0.0


def evaluate(prob, odds, prob_low=None, kelly_fraction=0.25,
             max_stake_pct=2.0, market_type="1x2",
             lineup_confirmed=True, minutes_to_kickoff=None):
    if not 0 < prob < 1:
        raise SystemExit("prob must be in (0,1)")
    if odds <= 1:
        raise SystemExit("decimal odds must be > 1")
    if prob_low is not None and not 0 < prob_low <= prob:
        raise SystemExit("prob_low must be in (0, prob]")
    if not 0 < kelly_fraction <= 1:
        raise SystemExit("kelly_fraction must be in (0,1]")
    edge = prob * odds - 1
    f_full = max(kelly(prob, odds), 0.0)
    f_frac = f_full * kelly_fraction
    stake_pct = min(f_frac * 100, max_stake_pct)
    lower_edge = (prob_low * odds - 1) if prob_low is not None else None
    # lineup gating: player props / BTTS / totals depend heavily on the XI;
    # with no confirmed lineup and >90 min to kickoff, only a provisional
    # view is allowed (official XIs drop ~60-75 min pre-kickoff).
    lineup_dependent = market_type in ("player_props", "btts", "totals")
    lineup_block = (lineup_dependent and not lineup_confirmed
                    and (minutes_to_kickoff is None
                         or minutes_to_kickoff > 90))
    no_bet = (edge <= 0 or (lower_edge is not None and lower_edge <= 0)
              or lineup_block)
    break_even = 1.0 / odds
    risk_flags = []
    if edge > 0 and lower_edge is not None and lower_edge <= 0:
        risk_flags.append("positive central edge but negative lower-bound "
                          "edge — disagreement band too wide")
    if prob_low is not None and prob - prob_low > 0.10:
        risk_flags.append("model disagreement exceeds 10pp")
    if odds >= 5.0:
        risk_flags.append("longshot price: estimation error dominates")
    return {
        "ev_per_unit": round(edge, 4),
        "break_even_probability": round(break_even, 4),
        "margin_of_safety_pp": (round((prob_low - break_even) * 100, 2)
                                if prob_low is not None else None),
        "risk_flags": risk_flags,
        "model_probability": prob,
        "probability_lower_bound": prob_low,
        "decimal_odds": odds,
        "edge": round(edge, 4),
        "edge_at_lower_bound": (round(lower_edge, 4)
                                if lower_edge is not None else None),
        "kelly_full_pct": round(f_full * 100, 2),
        "kelly_fraction_used": kelly_fraction,
        "suggested_stake_pct_of_bankroll": 0.0 if no_bet else round(stake_pct, 2),
        "no_bet": no_bet,
        "no_bet_reason": (
            None if not no_bet else
            ("lineup-dependent market without confirmed XI (>90 min to "
             "kickoff) — provisional view only, no bet"
             if lineup_block else
             "edge not positive at the lower bound of the disagreement "
             "band — do not bet")),
        "provisional_only": lineup_block,
        "disclaimer": ("Informational analysis only. Not betting advice. "
                       "Probabilities are estimates; losses are possible and "
                       "expected over short samples."),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prob", type=float, required=True)
    ap.add_argument("--prob-low", type=float, default=None,
                    help="lower bound of disagreement band for this outcome")
    ap.add_argument("--odds", type=float, required=True)
    ap.add_argument("--kelly-fraction", type=float, default=0.25)
    ap.add_argument("--max-stake-pct", type=float, default=2.0)
    ap.add_argument("--market-type", default="1x2",
                    choices=["1x2", "asian_handicap", "totals", "btts",
                             "player_props"])
    ap.add_argument("--lineup-confirmed", action="store_true", default=True)
    ap.add_argument("--no-lineup", dest="lineup_confirmed",
                    action="store_false")
    ap.add_argument("--minutes-to-kickoff", type=int, default=None)
    args = ap.parse_args()
    print(json.dumps(evaluate(args.prob, args.odds, args.prob_low,
                              args.kelly_fraction, args.max_stake_pct,
                              args.market_type, args.lineup_confirmed,
                              args.minutes_to_kickoff),
                     indent=2))


if __name__ == "__main__":
    main()

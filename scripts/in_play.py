"""in_play.py — LIVE in-match win/draw/away update.

⚠️ THIS IS THE EXPLICIT IN-PLAY MODE. It BREAKS core rule #1 (one frozen
snapshot, never fetch live data) on purpose — that rule governs the
pre-match product; live tracking is a different one. Nothing here feeds the
frozen pre-match pipeline or the scorekeeper pre-match log. Label every
output as live/provisional and timestamp it.

Model: remaining-time Poisson. The pre-match full-match expected goals
(lambda_home, lambda_away from dixon_coles predict) are the prior; scoring
rate over the rest of the match is lambda * (minutes_remaining / full_time),
optionally scaled for red cards. Final score = current score + Poisson draws
on the remaining minutes; P(home/draw/away), live totals, top final
scorelines and live expected goals fall out of that distribution.

Caveats baked into the report:
- game-state effects (a leader killing the game, a chaser pushing) are NOT
  modelled beyond red cards — flag, don't fake precision;
- in-play prices move/suspend in seconds: any edge has latency + void risk,
  so live Kelly must be even more conservative than pre-match (use a smaller
  fraction and respect suspensions).

CLI:
  python in_play.py --lambda-home 1.6 --lambda-away 1.0 \
    --minute 60 --home-score 0 --away-score 1 [--red-home 0 --red-away 0] \
    [--injury 5] [--live-odds H D A]   # optional: devig + live edge
"""
import argparse
import json
import os
import sys

import numpy as np
from scipy.stats import poisson

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from odds_utils import DEVIG  # noqa: E402

MAXG = 12  # additional goals per side ceiling


def remaining_lambdas(lh, la, minute, injury, red_h, red_a):
    full = 90.0 + injury
    rem = max(0.0, full - minute)
    frac = rem / full
    # a red card: sent-off side attacks less and concedes more (bounded)
    rh = (0.72 ** red_h) * (1.12 ** red_a)
    ra = (0.72 ** red_a) * (1.12 ** red_h)
    return lh * frac * rh, la * frac * ra, rem


def live(lh, la, minute, hs, as_, injury, red_h, red_a):
    lrh, lra, rem = remaining_lambdas(lh, la, minute, injury, red_h, red_a)
    P = np.outer(poisson.pmf(np.arange(MAXG), lrh),
                 poisson.pmf(np.arange(MAXG), lra))  # P[add_home, add_away]
    hw = dw = aw = 0.0
    finals = {}
    total_pmf = {}
    for ah in range(MAXG):
        for aa in range(MAXG):
            p = float(P[ah, aa])
            fh, fa = hs + ah, as_ + aa
            if fh > fa:
                hw += p
            elif fa > fh:
                aw += p
            else:
                dw += p
            finals[(fh, fa)] = finals.get((fh, fa), 0.0) + p
            total_pmf[fh + fa] = total_pmf.get(fh + fa, 0.0) + p
    s = hw + dw + aw
    hw, dw, aw = hw / s, dw / s, aw / s
    top = sorted(finals.items(), key=lambda kv: -kv[1])[:5]
    exp_total = sum(k * v for k, v in total_pmf.items())

    def over(line):
        return round(sum(v for k, v in total_pmf.items() if k > line), 4)

    return {
        "state": {"minute": minute, "score": f"{hs}-{as_}",
                  "red_home": red_h, "red_away": red_a,
                  "minutes_remaining": round(rem, 1)},
        "remaining_lambda": {"home": round(lrh, 3), "away": round(lra, 3)},
        "live_probs": {"home": round(hw, 4), "draw": round(dw, 4),
                       "away": round(aw, 4)},
        "live_fair_odds": {"home": round(1 / hw, 3) if hw else None,
                           "draw": round(1 / dw, 3) if dw else None,
                           "away": round(1 / aw, 3) if aw else None},
        "top_final_scorelines": [{"score": f"{a}-{b}", "p": round(p, 4)}
                                 for (a, b), p in top],
        "live_totals": {"over_1.5": over(1.5), "over_2.5": over(2.5),
                        "over_3.5": over(3.5)},
        "expected_final_total_goals": round(exp_total, 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lambda-home", type=float, required=True)
    ap.add_argument("--lambda-away", type=float, required=True)
    ap.add_argument("--minute", type=float, required=True)
    ap.add_argument("--home-score", type=int, required=True)
    ap.add_argument("--away-score", type=int, required=True)
    ap.add_argument("--red-home", type=int, default=0)
    ap.add_argument("--red-away", type=int, default=0)
    ap.add_argument("--injury", type=float, default=5.0)
    ap.add_argument("--live-odds", nargs=3, type=float, default=None,
                    help="live decimal odds H D A -> devig + edge")
    ap.add_argument("--devig-method", choices=list(DEVIG), default="shin")
    args = ap.parse_args()

    out = {"mode": "in_play",
           "warning": "LIVE estimate — breaks the frozen-snapshot rule by "
                      "design; not a pre-match prediction. Prices move/suspend "
                      "in seconds; any edge carries latency + void risk.",
           **live(args.lambda_home, args.lambda_away, args.minute,
                  args.home_score, args.away_score, args.injury,
                  args.red_home, args.red_away)}

    if args.live_odds:
        fair = dict(zip(("home", "draw", "away"),
                        DEVIG[args.devig_method](list(args.live_odds))))
        lp = out["live_probs"]
        out["live_market"] = {
            "method": args.devig_method,
            "live_fair_probs": {k: round(v, 4) for k, v in fair.items()},
            "edge_vs_market": {k: round(lp[k] - fair[k], 4)
                               for k in ("home", "draw", "away")},
            "note": "In-play edge: size with a SMALLER Kelly fraction than "
                    "pre-match and expect suspensions on any sharp move.",
        }
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

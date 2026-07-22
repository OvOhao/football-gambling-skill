"""tactical_progression.py — pre-match phase-by-phase progression推演.

Borrowed from pro match-analysis reports (Qatar-Switzerland deep dive,
2026-06): they don't output one number, they walk the match — first half /
second half, with explicit MECHANISMS (a side's fitness fading after ~60',
a "collapse after conceding first" game-state). This decomposes the model's
match lambdas into a time profile, applies a BOUNDED fitness fade, and emits
a phased narrative scaffold + first-goal timing.

DISCIPLINE (hard): this ENRICHES the story and feeds a SMALL capped lambda
nudge (|adj| <= 0.06/side, like context_factors) — it does NOT inflate the
1X2. Game-state (fragility) is a CAVEAT only, never a direct prob change.
That pro report was rich AND wrong (predicted a comfortable Swiss win;
Qatar drew 1-1): granularity must not buy confidence.

CLI:
  python tactical_progression.py --lambda-home 0.7 --lambda-away 2.5 \
    --fade-side home --fade-from-min 60 --fade-strength 0.25 \
    [--fragile-side home]
"""
import argparse
import json
import math

BUCKETS = [(0, 15), (15, 30), (30, 45), (45, 60), (60, 75), (75, 90)]


def rates(lh, la, fade_side, fade_from, fade_strength):
    """per-minute scoring rate arrays (len 90), with a bounded late fade."""
    base_h, base_a = lh / 90.0, la / 90.0
    fs = max(0.0, min(0.3, fade_strength))
    rh, ra = [], []
    for m in range(90):
        h, a = base_h, base_a
        if fs and m >= fade_from:
            if fade_side == "home":
                h *= (1 - fs); a *= (1 + 0.5 * fs)
            elif fade_side == "away":
                a *= (1 - fs); h *= (1 + 0.5 * fs)
        rh.append(h); ra.append(a)
    return rh, ra


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lambda-home", type=float, required=True)
    ap.add_argument("--lambda-away", type=float, required=True)
    ap.add_argument("--fade-side", choices=["home", "away", "none"], default="none")
    ap.add_argument("--fade-from-min", type=int, default=60)
    ap.add_argument("--fade-strength", type=float, default=0.0,
                    help="0-0.3 fraction the fading side's late rate drops")
    ap.add_argument("--fragile-side", choices=["home", "away", "none"],
                    default="none", help="tends to collapse after conceding 1st")
    args = ap.parse_args()

    rh, ra = rates(args.lambda_home, args.lambda_away, args.fade_side,
                   args.fade_from_min, args.fade_strength)

    # phase expected goals
    phases = []
    for a, b in BUCKETS:
        phases.append({"window": f"{a}-{b}",
                       "home_xg": round(sum(rh[a:b]), 3),
                       "away_xg": round(sum(ra[a:b]), 3)})
    half = [{"half": "1st (0-45)",
             "home_xg": round(sum(rh[:45]), 3), "away_xg": round(sum(ra[:45]), 3)},
            {"half": "2nd (45-90)",
             "home_xg": round(sum(rh[45:]), 3), "away_xg": round(sum(ra[45:]), 3)}]

    # first-goal timing via per-minute hazard
    S = 1.0
    p_first = {"home": 0.0, "away": 0.0}
    win_p = []
    for m in range(90):
        ph = S * (1 - math.exp(-rh[m]))
        pa = S * (1 - math.exp(-ra[m]))
        p_first["home"] += ph
        p_first["away"] += pa
        S *= math.exp(-(rh[m] + ra[m]))
        win_p.append(ph + pa)
    p_first = {k: round(v, 4) for k, v in p_first.items()}
    p_first["no_goal"] = round(S, 4)
    modal = max(BUCKETS, key=lambda ab: sum(win_p[ab[0]:ab[1]]))

    # bounded lambda nudge from the fade (net change vs base), capped +/-0.06
    adj_h = round(sum(rh) - args.lambda_home, 4)
    adj_a = round(sum(ra) - args.lambda_away, 4)
    cap = lambda x: round(max(-0.06, min(0.06, x)), 4)
    out = {
        "lambda_in": {"home": args.lambda_home, "away": args.lambda_away},
        "half_xg": half,
        "phase_xg": phases,
        "first_goal_prob": p_first,
        "modal_first_goal_window": f"{modal[0]}-{modal[1]}",
        "suggested_lambda_adj": {"home": cap(adj_h), "away": cap(adj_a)},
        "fitness_note": (f"{args.fade_side} fades from {args.fade_from_min}' "
                         f"(strength {args.fade_strength}); late xG shifts to "
                         f"the fresher side"
                         if args.fade_side != "none" and args.fade_strength
                         else "no fitness fade modelled"),
        "gamestate_caveat": (
            f"{args.fragile_side} flagged fragile — tends to concede in "
            "clusters after the first goal. CONTEXT ONLY: do NOT move the "
            "fused probability for it; markets misprice motivation/momentum."
            if args.fragile_side != "none" else None),
        "confidence_guard": ("This is a descriptive time-decomposition of the "
                             "model lambdas + a capped nudge. It must NOT raise "
                             "the report's 1X2 confidence — the pro report this "
                             "imitates was detailed and still wrong (Qatar drew "
                             "the 81% favourite). Market anchor + red team rule."),
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

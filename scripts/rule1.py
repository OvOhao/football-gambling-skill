"""rule1.py — Rule 1: DC-relative betting signals (totals + 1X2).

Discovered by full-sample backtest on this WC (17 settled matches): the single
most DISCRIMINATING per-match signal for both markets is how DC reads the game
RELATIVE to the market — because DC under-bias makes its threshold-crossings and
its dissent from the market genuinely predictive.

  TOTALS  — read DC's own over_2.5:
    dc_over25 >= 0.45  -> BET OVER 2.5   (went over 88%, 7/8)
    dc_over25 <  0.45  -> SKIP totals    (44%, 4/9 — coin-flip)

  1X2     — read gap = market_fav_prob - dc_fav_prob (how much MORE the market
            rates the favourite than DC does):
    fav_prob < 0.55                -> no clear favourite -> PASS
    gap <  0.15  (DC agrees)       -> BACK the favourite to WIN   (won 88%, 7/8)
    gap >= 0.15  (DC << market)    -> FADE the favourite          (fav won only
                                       43%, 3/7 — the market is over-pricing a
                                       favourite DC distrusts; it gets held/drawn)

Honest caveats baked in: IN-SAMPLE, n~7-9 per cell; the thresholds (0.45, 0.15)
were fit on these 17 games and MUST be re-calibrated as n grows. Large, mechanis-
tically sensible effects (88% vs 43-44%) — but size small and keep scoring it.

CLI:
  python dixon_coles.py predict ... > dc.json
  python rule1.py --dc dc.json --market <Hs> <Ds> <As>
"""
import argparse
import json

DC_OVER_THRESHOLD = 0.45   # DC over_2.5 at/above this -> bet OVER (88% so far)
DC_MARKET_GAP = 0.15       # market_fav - dc_fav at/above this -> FADE favourite
MIN_FAV = 0.55             # below this, no clear favourite -> pass on 1X2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dc", required=True, help="dixon_coles predict output JSON")
    ap.add_argument("--market", nargs=3, type=float, required=True,
                    metavar=("H", "D", "A"), help="shin-devigged market probs")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    dc = json.load(open(args.dc))
    dc_o25 = dc["totals"]["over_2.5"]
    dcp = dc["probs_1x2"]
    mk = {"home": args.market[0], "draw": args.market[1], "away": args.market[2]}

    # ---- totals signal ----
    totals_fires = dc_o25 >= DC_OVER_THRESHOLD
    totals = {
        "dc_over_2.5": round(dc_o25, 4),
        "threshold": DC_OVER_THRESHOLD,
        "fires": totals_fires,
        "recommendation": ("BET OVER 2.5 (small) — but DEFER if money disagrees"
                           if totals_fires else "SKIP totals (coin-flip zone)"),
        "historical": "OVER 7/9 (78%) when fires (was 7/8; 1st OOS miss CZE-RSA "
                      "1-1); 44% (4/9) when not",
        "money_hedge": ("When DC fires OVER but Polymarket over_2.5 < ~0.48, the "
                        "MONEY has been the better guide (CZE-RSA: money 0.445 → "
                        "went UNDER). Defer / size extra-small on money-disagreement."),
    }

    # ---- 1X2 signal ----
    fav_side = "home" if mk["home"] >= mk["away"] else "away"
    fav_prob = mk[fav_side]
    dc_fav = dcp[fav_side]
    gap = round(fav_prob - dc_fav, 4)
    if fav_prob < MIN_FAV:
        x2_verdict = "PASS (no clear favourite, market fav < 0.55)"
        x2_action = "pass"
    elif gap < DC_MARKET_GAP:
        x2_verdict = (f"BACK the favourite ({fav_side}) to WIN — DC agrees with "
                      "the market (gap < 0.15)")
        x2_action = "back_favourite"
    else:
        x2_verdict = (f"FADE the favourite ({fav_side}) — DC sits {gap:.2f} below "
                      "the market. ⚠️ ONLY fade if the money ALSO doubts it: when "
                      "a liquid Polymarket CONFIRMS the favourite (~= market), do "
                      "NOT fade (USA-AUS: $4.9M confirmed USA, DC said 23%, USA won "
                      "2-0 — fade lost). Fade record now 4/8 (50%), unreliable.")
        x2_action = "fade_favourite_CHECK_MONEY"
    x2 = {
        "market_fav_side": fav_side,
        "market_fav_prob": round(fav_prob, 4),
        "dc_fav_prob": round(dc_fav, 4),
        "gap_market_minus_dc": gap,
        "action": x2_action,
        "verdict": x2_verdict,
        "historical": ("BACK works: fav wins 90% (9/10) when gap<0.15 & fav>=0.55 "
                       "(OOS: SUI 4-1, MAR 0-1 won). FADE is UNRELIABLE: fav still "
                       "wins 50% (4/8) when gap>=0.15 — USA 2-0 win killed the fade "
                       "when $4.9M money confirmed USA. Back > Fade; gate the fade "
                       "on the money doubting the favourite too."),
    }

    out = {
        "rule": "rule1",
        "totals_signal": totals,
        "x2_signal": x2,
        "caveats": [
            "IN-SAMPLE on 17 WC matches; n~7-9 per cell — effects are large "
            "(88% vs 43-44%) and mechanistic, but WILL regress; size small.",
            "Thresholds 0.45 / 0.15 were fit on this sample — re-calibrate as "
            "the settled-match count grows; not eternal constants.",
            "Read-only / informational; respect the skill's no-bet discipline "
            "and Kelly sizing. Rule 1 informs the bet decision, never overrides "
            "the fused 1X2 probability.",
        ],
    }
    s = json.dumps(out, indent=2, ensure_ascii=False)
    if args.out:
        open(args.out, "w").write(s)
        print(f"rule1 -> {args.out}  (totals={'OVER' if totals_fires else 'skip'}, "
              f"1X2={x2_action})")
    else:
        print(s)


if __name__ == "__main__":
    main()

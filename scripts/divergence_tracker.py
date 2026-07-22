"""divergence_tracker.py — does the model have edge WHEN it fights the market?

The no-bet rule can never bet a model-vs-market divergence (the band's lower
bound is always the market). So the skill never stakes those spots — but we
keep losing/winning them on paper (USA-Paraguay: model wrong; Brazil-Morocco:
model right on the draw; Australia-Turkey: model right, won 2-0). This tool
isolates the divergence games from a settled scorekeeper db and measures,
on PAPER ONLY, whether backing the model's divergent side at the CLOSING
price would have been +EV. It changes NO betting rule — it just accumulates
the evidence needed to decide later whether to open a small "divergence bet"
lane.

A "divergence game": the outcome where agent1 most exceeds the market by
>= --min-pp. That outcome is the "model's side". We then check the result
and the paper P&L of a 1-unit back at closing_odds[model_side], plus whether
that side was the market underdog (longer price than the market favourite).

CLI:
  python divergence_tracker.py --db ~/worldcup/logs/predictions.jsonl \
    [--min-pp 0.08] [--model agent1]
Needs records settled AFTER the scorekeeper change that stores closing_odds.
"""
import argparse
import json
import os
from collections import defaultdict

OUTCOMES = ("home", "draw", "away")


def _load(db):
    if not os.path.exists(db):
        return []
    return [json.loads(l) for l in open(db) if l.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--min-pp", type=float, default=0.08,
                    help="model-minus-market gap (fraction) to count as a divergence")
    ap.add_argument("--model", default="agent1")
    args = ap.parse_args()

    rows = [r for r in _load(args.db) if r.get("settled")]
    by_fix = defaultdict(dict)
    for r in rows:
        by_fix[r["fixture_id"]][r["source"]] = r

    games, skipped = [], []
    for fix, srcs in by_fix.items():
        m, mk = srcs.get(args.model), srcs.get("market")
        if not m or not mk or "closing_odds" not in m:
            skipped.append(fix)
            continue
        result = m["result"]
        # model's side = outcome it most over-weights vs market
        side = max(OUTCOMES, key=lambda o: m["probs"][o] - mk["probs"][o])
        gap = round(m["probs"][side] - mk["probs"][side], 4)
        if gap < args.min_pp:
            continue
        odds = m["closing_odds"][side]
        won = (result == side)
        pnl = round((odds - 1) if won else -1.0, 3)
        fav = min(OUTCOMES, key=lambda o: m["closing_odds"][o])  # market fav
        games.append({
            "fixture": fix, "model_side": side, "gap_pp": round(gap * 100, 1),
            "model_p": m["probs"][side], "market_p": mk["probs"][side],
            "closing_odds": odds, "underdog": side != fav,
            "result": result, "won": won, "pnl": pnl,
            "model_shadow_clv_pct": m.get("shadow_clv_pct"),
        })

    n = len(games)
    out = {"min_pp": args.min_pp, "model": args.model,
           "n_divergence_games": n, "n_skipped_no_close": len(skipped)}
    if n:
        wins = sum(g["won"] for g in games)
        staked = n  # 1 unit each
        ret = sum((g["closing_odds"] if g["won"] else 0) for g in games)
        scl = [g["model_shadow_clv_pct"] for g in games
               if g["model_shadow_clv_pct"] is not None]
        dogs = [g for g in games if g["underdog"]]
        out.update({
            "model_side_record": f"{wins}-{n - wins}",
            "hit_rate": round(wins / n, 3),
            "paper_roi_pct": round((ret - staked) / staked * 100, 1),
            "paper_pnl_units": round(ret - staked, 3),
            "mean_model_shadow_clv_pct": (round(sum(scl) / len(scl), 2)
                                          if scl else None),
            "underdog_subset": {
                "n": len(dogs),
                "record": f"{sum(d['won'] for d in dogs)}-"
                          f"{len(dogs) - sum(d['won'] for d in dogs)}",
                "roi_pct": (round((sum(d['closing_odds'] for d in dogs if d['won'])
                                   - len(dogs)) / len(dogs) * 100, 1)
                            if dogs else None)},
            "verdict": ("PAPER ONLY — measurement, not a bet signal. Need "
                        "~15-20 divergence games before this ROI/CLV is worth "
                        "acting on; one upset swings small samples wildly."),
            "games": sorted(games, key=lambda g: -g["gap_pp"]),
        })
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

"""Deterministic aggregator: market anchor + equal-weight agent vectors.

Final numbers are produced HERE, never by agent debate. Fusion is done in
logit space per outcome, then renormalised.

Weights (per user spec):
  market anchor weight  = --market-weight (default 0.5)
  probability agents    = remaining weight split EQUALLY
Only entries that carry a "probs" dict participate; reports/features
(agent2/agent3) are ignored with a notice. Validation: each probs must
contain home/draw/away summing to ~1; a market entry is required unless
--allow-no-market is passed.

Input file: JSON list of entries
  [{"source":"market","probs":{"home":..,"draw":..,"away":..}},
   {"source":"agent1","probs":{...},"totals":{"over_2.5":..}},
   {"source":"agent4","probs":{...}},
   {"source":"agent5","probs":{...}}]
"market" = de-vigged (shin) snapshot probabilities (see market_snapshot.
fair_probs_shin in the snapshot bundle). Totals keys are fused over the
UNION of keys across entries, with per-key coverage reported.

CLI:
  python aggregator.py --inputs vectors.json --market-weight 0.5
"""
import argparse
import json
import math

EPS = 1e-6
OUTCOMES = ("home", "draw", "away")


def logit(p):
    p = min(max(p, EPS), 1 - EPS)
    return math.log(p / (1 - p))


def inv_logit(x):
    return 1 / (1 + math.exp(-x))


def validate(entries, allow_no_market=False):
    notices, prob_entries = [], []
    for e in entries:
        if "probs" not in e:
            notices.append(f"entry '{e.get('source')}' has no probs — "
                           "ignored (reports/features do not vote)")
            continue
        missing = [k for k in OUTCOMES if k not in e["probs"]]
        if missing:
            raise SystemExit(f"{e['source']}: probs missing {missing}")
        s = sum(e["probs"][k] for k in OUTCOMES)
        if not 0.98 <= s <= 1.02:
            raise SystemExit(f"{e['source']}: probs sum to {s:.4f}")
        for k in OUTCOMES:
            v = e["probs"][k]
            if v < 0.01 or v > 0.95:
                notices.append(f"{e['source']}: extreme {k}={v} — check "
                               "for overconfidence")
        prob_entries.append(e)
    market = [e for e in prob_entries if e["source"] == "market"]
    agents = [e for e in prob_entries if e["source"] != "market"]
    if not market and not allow_no_market:
        raise SystemExit("no market entry — pass --allow-no-market to "
                         "proceed without the anchor (not recommended)")
    if len(market) > 1:
        raise SystemExit("multiple market entries")
    if not agents:
        raise SystemExit("no agent probability vectors supplied")
    if len(agents) < 2:
        notices.append("only one agent vector — disagreement band is "
                       "degenerate")
    return market, agents, notices


def fuse(entries, market_weight=0.5, allow_no_market=False,
         opener_draw_boost=0.0):
    market, agents, notices = validate(entries, allow_no_market)
    weights = {}
    if market:
        weights["market"] = market_weight
        per_agent = (1 - market_weight) / len(agents)
    else:
        per_agent = 1.0 / len(agents)
    for e in agents:
        weights[e["source"]] = per_agent
    voting = market + agents

    def fuse_dict(key):
        keys = sorted({k for e in voting if key in e for k in e[key]})
        if not keys:
            return None, None, None
        fused, spread, coverage = {}, {}, {}
        for k in keys:
            vals, ws, srcs = [], [], []
            for e in voting:
                if key in e and k in e[key]:
                    vals.append(e[key][k])
                    ws.append(weights[e["source"]])
                    srcs.append(e["source"])
            wsum = sum(ws)
            z = sum(w * logit(v) for w, v in zip(ws, vals)) / wsum
            fused[k] = inv_logit(z)
            spread[k] = [min(vals), max(vals)]
            coverage[k] = srcs
        return fused, spread, coverage

    p1x2, spread, _ = fuse_dict("probs")
    s = sum(p1x2.values())
    p1x2 = {k: round(v / s, 4) for k, v in p1x2.items()}
    # OPTIONAL group-opener draw boost. Football prior: opening group games are
    # cagier (slightly elevated draw rate); WC2026 MD1 backtest had 3 draws in
    # 8 vs 1.94 market-predicted. Move a SMALL bounded amount from the larger of
    # home/away into the draw. Keep CONSERVATIVE (~0.02-0.03) — the 8-game
    # Brier-optimum (0.08) is overfitting a draw-heavy sample; do NOT chase it.
    if opener_draw_boost and 0 < opener_draw_boost <= 0.05:
        big = "home" if p1x2["home"] >= p1x2["away"] else "away"
        take = min(opener_draw_boost, p1x2[big] * 0.5)
        p1x2[big] = round(p1x2[big] - take, 4)
        p1x2["draw"] = round(p1x2["draw"] + take, 4)
        notices.append(f"opener_draw_boost {opener_draw_boost} applied "
                       f"({take:.3f} {big}->draw); conservative prior, small sample")
    totals, totals_spread, totals_cov = fuse_dict("totals")
    out = {
        "weights": {k: round(v, 4) for k, v in weights.items()},
        "notices": notices,
        "probs_1x2": p1x2,
        "fair_odds": {k: round(1 / v, 3) for k, v in p1x2.items()},
        "disagreement_band_1x2": {k: [round(a, 4), round(b, 4)]
                                  for k, (a, b) in spread.items()},
    }
    if totals:
        out["totals"] = {k: round(v, 4) for k, v in totals.items()}
        out["disagreement_band_totals"] = {
            k: [round(a, 4), round(b, 4)] for k, (a, b) in
            totals_spread.items()}
        out["totals_coverage"] = totals_cov
    if market:
        m = market[0]["probs"]
        out["edge_vs_market"] = {
            k: round(p1x2[k] - m.get(k, 0), 4) for k in p1x2}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--market-weight", type=float, default=0.5)
    ap.add_argument("--allow-no-market", action="store_true")
    ap.add_argument("--opener-draw-boost", type=float, default=0.0,
                    help="group-stage cagey-opener draw nudge (conservative "
                         "~0.02-0.03; off by default; capped 0.05)")
    args = ap.parse_args()
    entries = json.load(open(args.inputs))
    print(json.dumps(fuse(entries, args.market_weight,
                          args.allow_no_market,
                          args.opener_draw_boost), indent=2))


if __name__ == "__main__":
    main()

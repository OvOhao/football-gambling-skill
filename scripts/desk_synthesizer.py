"""agent_desk — closing synthesis & recommendation desk (NON-VOTING, hybrid).

This is the DETERMINISTIC half (the "guard rail"). It ingests every soft-info
agent's output + the fused numbers + the kelly/edge result, ENFORCES the betting
discipline mechanically, detects signal coherence/conflicts, scores a confidence
capped by evidence tier, and emits a RECOMMENDATION SCAFFOLD + coherence map.
Claude (the LLM half) then writes the qualitative synthesis prose from this
scaffold per the agents.md contract. Same philosophy as the rest of the skill:
guards/numbers come from the script, judgement from the agent.

NON-VOTING: never touches the fused 1X2. Recommendations NEVER override the
no_bet / disagreement-band / Kelly discipline — a leg Kelly killed cannot be a
`main` bet; at most it becomes a `watch` (revisit at a better price) or
`stand_down`. Confidence is capped by the lowest evidence tier driving it.

Input: desk_state.json (see --state). Output: the agent_desk scaffold JSON.
"""
from __future__ import annotations

import argparse
import json
import os

OUTCOMES = ("home", "draw", "away")
TIER_CAP = {"A": 0.80, "B": 0.65, "C": 0.45}


def _cap_conf(base, tier, low_conf):
    c = min(base, TIER_CAP.get(tier, 0.45))
    if low_conf:
        c = min(c, 0.40)
    return round(c, 2)


def build(st):
    fused = st.get("fused", {})
    band = st.get("disagreement_band", {})
    kelly = st.get("kelly", {})
    mkt = st.get("market_prices", {})
    soft = st.get("soft", {})
    flow = soft.get("flow", {})
    intel = soft.get("intel", {})
    tactical = soft.get("tactical", {})
    cards = soft.get("cards")
    tot = st.get("totals", {})
    tier = intel.get("top_tier", "C")
    lineups_ok = st.get("lineups_confirmed", False)

    recs = []
    value_leg = None          # the model's positive-edge 1X2 leg (if any)
    bettable_main = False

    # ---- 1X2 legs: enforce kelly/no_bet discipline -------------------------
    for leg in OUTCOMES:
        k = kelly.get(leg) or {}
        edge = k.get("edge")
        if edge is None:
            continue
        no_bet = bool(k.get("no_bet", True))
        if edge > 0 and not no_bet:
            bettable_main = True
            recs.append({
                "rank": 1, "type": "main", "market": "1x2", "selection": leg,
                "ref_price": mkt.get(leg),
                "stake_hint": k.get("stake_hint") or "fractional Kelly (see kelly.py)",
                "soft_rationale": "model edge survives the disagreement-band floor",
                "confidence": _cap_conf(0.6 + min(edge, 0.1), tier, False),
                "guard": "passes Kelly + band; "
                         + ("provisional until XIs confirmed" if not lineups_ok
                            else "lineups confirmed")})
        elif edge > 0 and no_bet:
            value_leg = leg     # +EV-looking but band/price killed it
    # the value leg becomes a watch OR a stand_down (never a main)
    if value_leg:
        k = kelly.get(value_leg, {})
        fades = flow.get("recommendation") == "fade_or_stand_down"
        if fades:
            recs.append({
                "rank": len(recs) + 1, "type": "stand_down", "market": "1x2",
                "selection": value_leg, "ref_price": mkt.get(value_leg),
                "stake_hint": "no bet",
                "soft_rationale": "central edge looked positive but (a) it fails the "
                "disagreement-band lower bound AND (b) money flow is fading this side "
                "— likely front-run / stale",
                "confidence": _cap_conf(0.55, tier, False),
                "guard": "respects no_bet; flow-confirmed stand-down"})
        else:
            recs.append({
                "rank": len(recs) + 1, "type": "watch", "market": "1x2",
                "selection": value_leg, "ref_price": mkt.get(value_leg),
                "stake_hint": "no bet now — revisit at a longer price",
                "soft_rationale": "only +EV-looking leg, but edge is negative at the "
                f"band floor ({k.get('edge_lower')}); would clear with a longer price "
                "or higher conviction",
                "confidence": _cap_conf(0.5, tier, False),
                "guard": "respects no_bet / band rule"})

    # ---- totals alt_angle ---------------------------------------------------
    if tot:
        line = tot.get("line")
        mo = tot.get("model_over", {})
        mkt_o = tot.get("market_over")          # comparable market over prob, if given
        key = "2.5" if "2.5" in mo else next(iter(mo), None)
        if key and mo.get(key) is not None:
            mp = mo[key]
            lean = "under" if mp < 0.5 else "over"
            edge_note = ""
            if mkt_o is not None:
                d = mp - mkt_o
                edge_note = (f" (model over_{key} {mp:.2f} vs market {mkt_o:.2f}, "
                             f"{d:+.2f})")
            priced = (mkt_o is not None and abs(mp - mkt_o) < 0.04)
            recs.append({
                "rank": len(recs) + 1,
                "type": "alt_angle" if not priced else "context",
                "market": "totals", "selection": f"{lean} {line}",
                "ref_price": None,
                "stake_hint": ("small / context — already priced" if priced
                               else "alt angle if a totals price offers value"),
                "soft_rationale": f"model leans {lean}{edge_note}; "
                + (f"tactical tempo={tactical.get('tempo')}" if tactical.get('tempo')
                   else "tempo read n/a"),
                "confidence": _cap_conf(0.5, tier, tactical.get("low_confidence")),
                "guard": "totals is independent of the no_bet 1X2 call"})

    # ---- cards alt_angle / context -----------------------------------------
    if cards:
        recs.append({
            "rank": len(recs) + 1, "type": "context", "market": "cards",
            "selection": f"~{cards.get('expected_total')} cards / P(red) "
                         f"{cards.get('p_red')}",
            "ref_price": None, "stake_hint": "context — most WC fixtures have no "
            "cards market",
            "soft_rationale": "from agent_cards (referee + team profile)",
            "confidence": _cap_conf(0.4, tier, cards.get("low_confidence", True)),
            "guard": "high-variance; does NOT affect 1X2 / Brier"})

    # ---- watch items --------------------------------------------------------
    if not lineups_ok:
        recs.append({
            "rank": len(recs) + 1, "type": "watch", "market": "n/a",
            "selection": "T-75min confirmed-XI snapshot + line_movement diff",
            "ref_price": None, "stake_hint": "pre-bet action",
            "soft_rationale": "XIs not confirmed; key fitness items unresolved",
            "confidence": 0.7, "guard": "mandatory before any bet"})
    if (value_leg or bettable_main):
        recs.append({
            "rank": len(recs) + 1, "type": "watch", "market": "n/a",
            "selection": "line-movement radar (Pinnacle/Betfair) before kickoff",
            "ref_price": None, "stake_hint": "pre-bet action",
            "soft_rationale": "if price moves with no public news, money saw "
            "something — find it before acting",
            "confidence": 0.65, "guard": "the line is a news detector"})

    # ---- signal coherence map ----------------------------------------------
    aligned, conflicts = [], []
    tempo = tactical.get("tempo")
    line = tot.get("line")
    if tempo == "low" and line is not None and line <= 2.25:
        aligned.append(f"low-scoring: tactical tempo low + low total line ({line})")
    fr = flow.get("flow_read", "")
    if fr.startswith("smart_money_on_"):
        side = fr.split("_")[-1]
        if value_leg and side == value_leg:
            aligned.append(f"money flow on the same side as the model value ({side})")
        elif value_leg:
            conflicts.append(f"money flow on {side} vs model value on {value_leg}")
    bloom_v = (soft.get("bloom") or {}).get("price_assessment")
    if bloom_v == "market_efficient" and not bettable_main:
        aligned.append("bloom: price efficient — consistent with no main bet")

    # ---- dominant driver + overall confidence ------------------------------
    if not bettable_main and not value_leg:
        dominant = "price is efficient / model agrees with market — no 1X2 angle"
    elif value_leg:
        dominant = (f"the {value_leg} leg is the only mispricing signal; "
                    "discipline gates whether it is actionable")
    else:
        dominant = "a bettable model edge survives the discipline gates"
    overall = 0.45 + 0.1 * len(aligned) - 0.12 * len(conflicts)
    overall = _cap_conf(max(0.2, overall), tier,
                        tactical.get("low_confidence") and not bettable_main)

    return {
        "source": "agent_desk",
        "non_voting": True,
        "fixture": st.get("fixture"),
        "synthesis_scaffold": {
            "tactical": tactical.get("summary") or tactical,
            "intel": intel.get("summary") or intel.get("notes"),
            "stance": soft.get("qualifier"),
            "discipline": cards if cards else "n/a",
            "market_flow": {"flow": flow, "bloom": soft.get("bloom")},
        },
        "signal_coherence": {"aligned": aligned, "conflicts": conflicts},
        "dominant_driver": dominant,
        "recommendations": recs,
        "confidence": overall,
        "caveats": [
            "NON-VOTING: synthesis + recommendations only — never moves the fused 1X2.",
            "Recommendations respect the no_bet / band / Kelly discipline: a "
            "band-killed leg is at most a watch/stand_down, never a main bet.",
            "Confidence capped by evidence tier; C-tier-only drivers stay low.",
            "Informational only, not betting advice. Never certainty language.",
        ],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    st = json.load(open(os.path.expanduser(args.state)))
    out = build(st)
    if args.out:
        json.dump(out, open(os.path.expanduser(args.out), "w"), indent=2,
                  ensure_ascii=False)
        n_main = sum(1 for r in out["recommendations"] if r["type"] == "main")
        print(f"agent_desk -> {args.out}  ({len(out['recommendations'])} recs, "
              f"{n_main} main, conf={out['confidence']})")
    else:
        print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

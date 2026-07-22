"""blend_models.py — agent1's DC + Elo fusion, scripted.

Per design rule "numbers come from scripts": blends Dixon-Coles and Elo
1X2 vectors 50/50 in logit space (configurable), carries DC's totals and
scorelines through, and emits a ready-to-aggregate agent1 entry.

CLI:
  python dixon_coles.py predict ... > /tmp/dc.json
  python elo.py predict ... > /tmp/elo.json
  python blend_models.py --dc /tmp/dc.json --elo /tmp/elo.json \
      [--weight-dc 0.5] [--basis "Saka doubtful; heat 7/10"] > agent1.json
"""
import argparse
import json
import math


def logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def inv(x):
    return 1 / (1 + math.exp(-x))


def underdog_elo_guard(dc_p, el_p, mkt, gap, guard_w):
    """Bounded, evidence-backed guard. Elo has repeatedly OVER-rated the
    underdog when it dissents from a DC+market consensus on the favourite
    (USA-Paraguay, NED-JPN, SWE-TUN — all wrong, agent1 worst-Brier each time).
    When (a) DC agrees with the market on the favourite, AND (b) Elo flips the
    favourite to the underdog, AND (c) Elo gives that underdog at least `gap`
    more win-prob than the market does, we DOWN-WEIGHT Elo (weight_dc -> guard_w,
    typically 0.75). Returns (new_weight_dc, info|None). Conservative: only fires
    on a clear flip+margin; otherwise leaves the 50/50 blend untouched."""
    fav = "home" if mkt["home"] >= mkt["away"] else "away"
    dog = "away" if fav == "home" else "home"
    dc_fav = "home" if dc_p["home"] >= dc_p["away"] else "away"
    elo_fav = "home" if el_p["home"] >= el_p["away"] else "away"
    margin = el_p[dog] - mkt[dog]
    # Fire when DC agrees with the market on the favourite AND Elo over-rates the
    # underdog by >= gap vs the market. Upgrade (validated on Austria-Jordan,
    # 4th miss): a full FLIP is NOT required — Elo over-pricing the dog while
    # nominally still favouring the favourite (Jordan 0.32 vs market 0.10, no
    # flip) is the same bad signal and was suppressing agent1 to worst-Brier.
    if dc_fav == fav and margin >= gap:
        flipped = elo_fav == dog
        kind = "flips the favourite" if flipped else "no flip but large over-pricing"
        return guard_w, {
            "fired": True, "favourite": fav, "underdog": dog,
            "elo_flipped_favourite": flipped,
            "elo_underdog_prob": round(el_p[dog], 4),
            "market_underdog_prob": round(mkt[dog], 4),
            "margin_over_market": round(margin, 4),
            "weight_dc_applied": guard_w,
            "reason": (f"Elo over-rates {dog} by +{margin:.2f} vs market ({kind}) "
                       f"while DC agrees with the market on {fav} — down-weight Elo")}
    return None, {"fired": False}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dc", required=True, help="dixon_coles predict output")
    ap.add_argument("--elo", default=None, help="elo predict output")
    ap.add_argument("--weight-dc", type=float, default=0.5)
    ap.add_argument("--market", nargs=3, type=float, default=None,
                    metavar=("H", "D", "A"),
                    help="shin-devigged market probs; enables the guard check")
    ap.add_argument("--underdog-elo-guard", action="store_true",
                    help="enable the Elo-overrates-underdog guard (needs --market)")
    ap.add_argument("--guard-gap", type=float, default=0.15,
                    help="min Elo-over-market underdog margin to fire (default 0.15)")
    ap.add_argument("--guard-weight-dc", type=float, default=0.75,
                    help="weight_dc to apply when the guard fires (default 0.75)")
    ap.add_argument("--basis", default="",
                    help="evidence note for adjustments applied upstream")
    args = ap.parse_args()
    dc = json.load(open(args.dc))
    if args.elo:
        el = json.load(open(args.elo))
        w = args.weight_dc
        guard = {"enabled": bool(args.underdog_elo_guard), "fired": False}
        if args.underdog_elo_guard and args.market:
            mkt = {"home": args.market[0], "draw": args.market[1],
                   "away": args.market[2]}
            new_w, info = underdog_elo_guard(
                dc["probs_1x2"], el["probs_1x2"], mkt,
                args.guard_gap, args.guard_weight_dc)
            guard.update(info)
            if new_w is not None:
                w = new_w
        elif args.underdog_elo_guard and not args.market:
            guard["note"] = "guard enabled but --market not supplied — skipped"
        probs = {k: inv(w * logit(dc["probs_1x2"][k])
                        + (1 - w) * logit(el["probs_1x2"][k]))
                 for k in dc["probs_1x2"]}
        s = sum(probs.values())
        probs = {k: round(v / s, 4) for k, v in probs.items()}
        components = {"dixon_coles": dc["probs_1x2"],
                      "elo": el["probs_1x2"], "weight_dc": w,
                      "underdog_elo_guard": guard}
    else:
        probs = dc["probs_1x2"]
        components = {"dixon_coles": dc["probs_1x2"], "elo": None}
    print(json.dumps({
        "source": "agent1",
        "probs": probs,
        "totals": dc.get("totals"),
        "top_scorelines": dc.get("top_scorelines"),
        "components": components,
        "adjustments_applied": {**dc.get("adjustments", {}),
                                "basis": args.basis},
        "warnings": dc.get("warnings", []),
    }, indent=2))


if __name__ == "__main__":
    main()

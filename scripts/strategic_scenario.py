"""strategic_scenario.py — compute, don't guess, final-round group stakes.

The qualification_sim gives qualify% / group-winner%. This answers the
sharper question a team actually faces on the last matchday: "given the
table, what result do I need — and does finishing 1st vs 2nd hand me an
easier or harder round-of-32 opponent, i.e. is it worth chasing the win?"

It ENUMERATES every home/draw/away combination of the remaining group
fixtures (3^k, with k=2 on a normal final matchday = 9 cases), ranks the
final table by points, and reports for each team: how each of its own
results (win/draw/loss) maps to a finishing position, plus — if an
r32_map is supplied — the opponent strength attached to each position
(the avoid-the-favourite read). Output is CONTEXT for agent2's
strategic_pressure: it never overrides the fused probability. Markets
misprice motivation; we surface the incentive, we do not assume a team
will act on it (or rotate).

Limitation: ranking is by POINTS only. When points tie, the case is flagged
`gd_decides` — goal difference / goals-for / head-to-head then settle it and
that needs scorelines (run qualification_sim for the full GD Monte Carlo).

Input JSON:
{
 "group": "B",
 "standings": [{"team":"Canada","points":1},{"team":"Bosnia","points":1},
               {"team":"X","points":3},{"team":"Y","points":1}],
 "remaining": [{"home":"Canada","away":"Y"},{"home":"X","away":"Bosnia"}],
 "r32_map": {"1":{"opponent":"Group A runner-up","strength":0.45},
             "2":{"opponent":"Group A winner","strength":0.70},
             "3":{"opponent":"a group winner","strength":0.68}}   # optional
}
CLI: python strategic_scenario.py --state group.json
"""
import argparse
import itertools
import json
from collections import defaultdict


def final_positions(standings, remaining, combo):
    pts = {s["team"]: s["points"] for s in standings}
    for m, res in zip(remaining, combo):
        if res == "home":
            pts[m["home"]] += 3
        elif res == "away":
            pts[m["away"]] += 3
        else:
            pts[m["home"]] += 1
            pts[m["away"]] += 1
    order = sorted(pts, key=lambda t: -pts[t])
    pos, gd_decides = {}, False
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and pts[order[j + 1]] == pts[order[i]]:
            j += 1
        if j > i:
            gd_decides = True  # a points tie spans positions i..j
        for k in range(i, j + 1):
            pos[order[k]] = i + 1  # tied teams share the top of their band
        i = j + 1
    return pos, gd_decides


def own_result(team, m):
    if m["home"] == team:
        return "home"
    if m["away"] == team:
        return "away"
    return None


# R32 opponent strength by the tier bracket_sim assigns to each finishing slot
# (tier 1 = a group WINNER = hardest; 2 = runner-up; 3 = a third-placer =
# easiest). Numeric so the value model can reward the easier path. Defaults are
# coarse, deliberately — refine per-opponent only when identity is known.
TIER_STRENGTH = {1: 0.68, 2: 0.55, 3: 0.42}


def r32_from_bracket(path):
    """Build position->{strength,opponent} from a bracket_sim.py output file.
    opponent_by_finish is keyed by group-position, identical for every team in
    the group, so one bracket_sim run seeds the whole group's value model."""
    b = json.load(open(path))
    obf = b.get("opponent_by_finish", {})
    out = {}
    for f in (1, 2, 3):
        slot = obf.get(f"finish_{f}")
        if not slot or slot.get("opponent_tier") is None:
            continue
        out[str(f)] = {"strength": TIER_STRENGTH.get(slot["opponent_tier"]),
                       "opponent": slot.get("opponent"),
                       "opponent_tier": slot["opponent_tier"]}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--r32-from-bracket", default=None,
                    help="a bracket_sim.py output JSON — auto-derive the R32 "
                         "opponent strength per finishing slot (no hand r32_map)")
    args = ap.parse_args()
    st = json.load(open(args.state))
    teams = [s["team"] for s in st["standings"]]
    remaining = st["remaining"]
    r32 = st.get("r32_map", {})
    if args.r32_from_bracket:
        r32 = r32_from_bracket(args.r32_from_bracket) or r32

    # team -> own result ('win'/'draw'/'loss') -> Counter of finishing pos
    agg = {t: {"win": defaultdict(int), "draw": defaultdict(int),
               "loss": defaultdict(int)} for t in teams}
    any_gd = False
    for combo in itertools.product(("home", "draw", "away"),
                                   repeat=len(remaining)):
        pos, gd = final_positions(st["standings"], remaining, combo)
        any_gd = any_gd or gd
        for t in teams:
            mi = next((i for i, m in enumerate(remaining)
                       if own_result(t, m)), None)
            if mi is None:
                continue  # team has no remaining game
            side = own_result(t, remaining[mi])
            r = combo[mi]
            label = ("win" if r == side
                     else "draw" if r == "draw" else "loss")
            agg[t][label][pos[t]] += 1

    def summarise(counter):
        tot = sum(counter.values())
        if not tot:
            return None
        return {f"P{p}": round(counter[p] / tot, 2)
                for p in sorted(counter)}

    report = {"group": st.get("group"), "gd_can_decide": any_gd,
              "note": ("Positions by points only; gd_decides cases need "
                       "qualification_sim for the GD tiebreak. CONTEXT for "
                       "agent2 strategic_pressure — never overrides the "
                       "fused probability."),
              "teams": {}}
    # ---- ONE value model (no per-team special cases) -------------------
    # A team maximises EXPECTED TOURNAMENT VALUE, not "a win". Each finishing
    # position has a value V(pos): eliminated = 0; qualifying = QUAL_BASE plus a
    # bonus that DECREASES with the strength of the R32 opponent that slot
    # inherits (an easier path is worth more) — so V(1st) can be < V(2nd) when
    # topping the group draws the favourite. Then per own result r:
    #   EV(r) = sum_pos P(finish=pos | r) * V(pos)
    # and the whole behaviour falls out of two gradients on EV:
    #   chase  = EV(win)  - EV(draw)  -> value of converting a draw into a win
    #   defend = EV(draw) - EV(loss)  -> value of not losing
    # The (target, chase, defend) triple is the complete read; "secures by a
    # draw", "prefer 2nd to dodge the favourite", "must-win", "rotate" are all
    # just regions of this same space, read against the CURRENT table.
    QUAL_BASE, AVOID_W, EPS = 1.0, 0.5, 0.05

    def pos_value(pos):                 # pos like "P1"
        key = pos[1:]
        qualifies = int(key) <= 2 or (key in r32)   # top-2 proxy (+explicit 3rd)
        if not qualifies:
            return 0.0
        s = (r32.get(key) or {}).get("strength") if r32 else None
        return QUAL_BASE + (AVOID_W * (1.0 - s) if s is not None else 0.0)

    for t in teams:
        rec = {k: summarise(agg[t][k]) for k in ("win", "draw", "loss")}

        # qualification proxy (top-2) per result — the raw "what each result does"
        def p_top2(k):
            d = rec[k]
            return None if not d else round(d.get("P1", 0.0) + d.get("P2", 0.0), 2)
        q = {k: p_top2(k) for k in ("win", "draw", "loss")}
        rec["p_qualify_top2_by_result"] = q
        SECURE = 0.99
        order = [("loss", q["loss"]), ("draw", q["draw"]), ("win", q["win"])]
        rec["min_result_to_qualify"] = next(
            (k for k, v in order if (v or 0) >= SECURE), "win")

        if r32:
            rec["r32_by_position"] = {p: r32.get(p[1:], {})
                                      for p in ("P1", "P2", "P3")}

        # EV(result) under the value model, then the two gradients.
        def ev(k):
            d = rec[k]
            return None if not d else round(
                sum(prob * pos_value(pos) for pos, prob in d.items()), 3)
        evs = {k: ev(k) for k in ("win", "draw", "loss")}
        rec["ev_by_result"] = evs
        avail = [k for k in ("win", "draw", "loss") if evs[k] is not None]
        target = max(avail, key=lambda k: evs[k]) if avail else "win"
        rec["target_result"] = target            # argmax EV — may be draw/loss
        chase = (evs["win"] - evs["draw"]) if None not in (
            evs["win"], evs["draw"]) else None
        defend = (evs["draw"] - evs["loss"]) if None not in (
            evs["draw"], evs["loss"]) else None
        rec["chase_value"] = None if chase is None else round(chase, 3)
        rec["defend_value"] = None if defend is None else round(defend, 3)

        # behaviour = region of (chase, defend) space. One ladder, no team
        # names. When BOTH gradients are positive the ASYMMETRY decides: defend
        # >> chase means "not-losing dominates" -> secure first, take the win
        # only if cheap (cautious) — which is why a side that has more to lose
        # than to gain plays for the point even though a win is nominally best.
        if chase is None or defend is None:
            posture, read = "unknown", "insufficient remaining-fixture coverage"
        elif chase < -EPS:
            posture = "prefer_not_to_win"
            read = ("winning is worth LESS than a draw (tops into a harder "
                    "path) — won't over-extend; lean DRAW + UNDER (soft: teams "
                    "rarely actively lose)")
        elif chase <= EPS and defend <= EPS:
            posture = "indifferent_safe"
            read = ("result barely changes value — rotate/conserve, protect "
                    "cards & legs; low stakes, noisy")
        elif chase <= EPS and defend > EPS:
            posture = "protect_result"
            read = ("a draw is as valuable as a win but DEFEAT costs "
                    "qualification — defend the result; lean UNDER + DRAW")
        elif defend <= EPS:
            # defend≈0 is AMBIGUOUS — split by the value FLOOR. A high floor
            # (worst result still qualifies) = safe, chasing seed; a ~0 floor
            # (draw & loss both eliminate) = doomed unless they win.
            floor = min(v for v in evs.values() if v is not None)
            if (evs["win"] or 0) - floor > EPS and floor < 0.5 * QUAL_BASE:
                posture = "win_or_out"
                read = ("only a win survives — all-in, desperate attacking; "
                        "high tempo and HIGH variance (over-lean, but volatile)")
            else:
                posture = "chase_seed_no_fear"
                read = ("through already, pushing for the better finish with "
                        "nothing to lose — open, higher tempo")
        elif defend >= 2 * chase:
            posture = "secure_first"
            read = ("a win is best but NOT-LOSING is worth far more than the "
                    "upgrade (defend >> chase) — cautious: bank the point, take "
                    "the win only if it comes cheap; mild UNDER/DRAW lean")
        elif chase >= 2 * defend:
            posture = "press_for_win"
            read = ("the win is worth far more than the safety of a draw "
                    "(chase >> defend) — committed to attacking, higher tempo")
        else:
            posture = "must_win"
            read = ("winning and not-losing carry comparable real value — full "
                    "effort, normal/high tempo")
        rec["posture"] = posture
        rec["posture_read"] = read
        report["teams"][t] = rec

    report["legend"] = (
        "ONE value model: EV(result)=sum P(pos|result)*V(pos), V(pos)=QUAL_BASE"
        "+AVOID_W*(1-R32_opp_strength) for qualifying slots, 0 if eliminated. "
        "target_result=argmax EV (may be draw/loss). chase_value=EV(win)-EV(draw)"
        " (<0 => no reason to win), defend_value=EV(draw)-EV(loss). posture is the"
        " region of that space: must_win | protect_result (draw-secures, defend) |"
        " prefer_not_to_win (dodge the favourite) | chase_seed_no_fear | "
        "indifferent_safe (rotate). Read posture+gradients against the CURRENT "
        "table; fold into tempo/totals/draw as CONTEXT only — never the fused "
        "probability. top-2 is the in-group proxy; best-3rd & GD tiebreaks need "
        "qualification_sim (points-only enumerator flags gd_can_decide).")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

"""bracket_sim.py — qualification-strategy core for the agent_qualifier.

Answers the user's 3-step question for a TARGET team:
  1) simulate the team's group (GD-aware) -> P(finish 1st/2nd/3rd/out)
  2) map each finish to its R32 opponent TYPE via the fixed 2026 bracket
     (assets/r32_bracket_2026.json): 1st faces a 3rd-placer (weakest tier),
     2nd faces a runner-up or winner (per slot), 3rd faces a group WINNER
     (strongest tier).
  3) recommend a target rank (the achievable finish with the easiest opponent
     tier) and a per-match STANCE hint (win+max-GD vs the minnow to secure the
     rank; damage-limit / steal a point if you're chasing 3rd; rotate once safe).

Output is CONTEXT for the agent_qualifier -> agent3, never a probability
override (markets misprice motivation; we surface the incentive). Opponent
TYPE (winner/runner-up/third) is robust to the exact bracket; the precise
opponent IDENTITY needs the Annex-C 495-combination table — flagged, not faked.

Input state JSON:
{
 "target": {"group": "E", "team": "Germany"},
 "group": {
   "standings": [{"team":"Germany","points":0,"gf":0,"ga":0}, ...4 teams...],
   "remaining": [{"home":"Germany","away":"Curaçao",
                  "probs":{"home":0.93,"draw":0.05,"away":0.02},
                  "lambda_home":3.0,"lambda_away":0.4}, ...]
 }
}
CLI: python bracket_sim.py --state group.json [--sims 20000] [--seed 1]
"""
import argparse
import json
import os
import random

import numpy as np
from scipy.stats import poisson

HERE = os.path.dirname(os.path.abspath(__file__))
MAXG = 8


def load_bracket():
    return json.load(open(os.path.join(HERE, "..", "assets",
                                       "r32_bracket_2026.json")))


def draw_score(probs, lh=1.4, la=1.2):
    u = random.random()
    o = "home" if u < probs["home"] else (
        "draw" if u < probs["home"] + probs["draw"] else "away")
    P = np.outer(poisson.pmf(np.arange(MAXG), lh),
                 poisson.pmf(np.arange(MAXG), la))
    mask = (np.tril(np.ones_like(P), -1) if o == "home"
            else np.triu(np.ones_like(P), 1) if o == "away" else np.eye(MAXG))
    Pc = P * mask
    Pc /= Pc.sum()
    idx = np.random.choice(MAXG * MAXG, p=Pc.ravel())
    return idx // MAXG, idx % MAXG


def sim_group_once(standings, remaining):
    rows = {s["team"]: {"pts": s["points"], "gf": s["gf"], "ga": s["ga"]}
            for s in standings}
    for m in remaining:
        pr = m.get("probs") or {"home": 0.37, "draw": 0.26, "away": 0.37}
        hg, ag = draw_score(pr, m.get("lambda_home", 1.4),
                            m.get("lambda_away", 1.2))
        rows[m["home"]]["gf"] += hg
        rows[m["home"]]["ga"] += ag
        rows[m["away"]]["gf"] += ag
        rows[m["away"]]["ga"] += hg
        if hg > ag:
            rows[m["home"]]["pts"] += 3
        elif ag > hg:
            rows[m["away"]]["pts"] += 3
        else:
            rows[m["home"]]["pts"] += 1
            rows[m["away"]]["pts"] += 1
    ranked = sorted(rows.items(),
                    key=lambda kv: (kv[1]["pts"], kv[1]["gf"] - kv[1]["ga"],
                                    kv[1]["gf"], random.random()), reverse=True)
    return {t: i + 1 for i, (t, _) in enumerate(ranked)}


def opponent_tier(bracket, group, finish):
    """Return (tier, slot_desc) of the R32 opponent for finishing `finish`
    in `group`. tier: 1=winner(hard), 2=runner-up(mid), 3=third(weak)."""
    code = f"{finish}{group}"
    for m in bracket["matches"]:
        for here, other in ((m["a"], m["b"]), (m["b"], m["a"])):
            if here == code:
                if other.startswith("3:"):
                    return 3, f"best-3rd from {other[2:]}"
                return int(other[0]), f"{'winner' if other[0]=='1' else 'runner-up'} of Group {other[1]}"
    # 3rd place: target itself is a 3rd -> goes to a '3:' slot vs a WINNER
    if finish == 3:
        winners = [m["a"] if m["b"].startswith("3:") and group in m["b"][2:].split("/")
                   else (m["b"] if m["a"].startswith("3:") and group in m["a"][2:].split("/") else None)
                   for m in bracket["matches"]]
        ws = sorted({w for w in winners if w and not w.startswith("3:")})
        if ws:
            return 1, f"a group WINNER ({', '.join('1'+w[1] if False else w for w in ws)})"
    return None, "n/a (does not qualify / bracket gap)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--sims", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()
    if args.seed is not None:
        random.seed(args.seed)
        np.random.seed(args.seed)
    st = json.load(open(args.state))
    bracket = load_bracket()
    tgt = st["target"]["team"]
    grp = st["target"]["group"]

    pos_count = {1: 0, 2: 0, 3: 0, 4: 0}
    for _ in range(args.sims):
        finish = sim_group_once(st["group"]["standings"],
                                st["group"]["remaining"]).get(tgt)
        pos_count[finish] = pos_count.get(finish, 0) + 1
    pfin = {f"P{p}": round(pos_count[p] / args.sims, 3) for p in (1, 2, 3, 4)}

    opp = {}
    for f in (1, 2, 3):
        tier, desc = opponent_tier(bracket, grp, f)
        opp[f"finish_{f}"] = {"opponent_tier": tier, "opponent": desc,
                              "difficulty": {1: "HARD", 2: "MEDIUM",
                                             3: "EASIEST"}.get(tier)}
    # recommend the achievable finish with the easiest opponent tier
    # easiest opponent = HIGHEST tier number (3=third-placer weakest, 1=winner
    # hardest). Among reachable ranks (P>=5%), pick the one whose opponent tier
    # is highest; tie-break to the more likely / higher finish.
    reachable = [(f, opp[f"finish_{f}"]["opponent_tier"], pfin[f"P{f}"])
                 for f in (1, 2) if pfin[f"P{f}"] >= 0.05
                 and opp[f"finish_{f}"]["opponent_tier"]]
    target_rank = (max(reachable, key=lambda x: (x[1], x[2]))[0]
                   if reachable else None)

    # ACROSS-MATCHDAY view: the target's OWN remaining group games, with its
    # per-game result probs + a strength label — so the analyst can reason about
    # WHERE points are easier to bank (e.g. defend/rest vs a strong side THIS
    # match because a weaker opponent is NEXT and is the realistic points source).
    remaining_fixtures = []
    for m in st["group"]["remaining"]:
        if tgt not in (m["home"], m["away"]):
            continue
        side = "home" if m["home"] == tgt else "away"
        opp_team = m["away"] if side == "home" else m["home"]
        pr = m.get("probs") or {}
        win = pr.get(side)
        loss = pr.get("away" if side == "home" else "home")
        draw = pr.get("draw")
        label = (None if win is None else
                 "FAVOURED" if win >= 0.45 else
                 "EVEN" if win >= 0.30 else "UNDERDOG")
        remaining_fixtures.append({
            "opponent": opp_team, "venue": side,
            "win_prob": round(win, 3) if win is not None else None,
            "draw_prob": round(draw, 3) if draw is not None else None,
            "loss_prob": round(loss, 3) if loss is not None else None,
            "strength": label, "utcDate": m.get("utcDate")})
    remaining_fixtures.sort(key=lambda r: r.get("utcDate") or "")
    next_fixture = remaining_fixtures[0] if remaining_fixtures else None
    # where are the realistic points? the games the target is FAVOURED/EVEN in
    winnable = [r["opponent"] for r in remaining_fixtures
                if r["strength"] in ("FAVOURED", "EVEN")]

    out = {
        "target": tgt, "group": grp, "sims": args.sims,
        "finish_probs": pfin,
        "opponent_by_finish": opp,
        "remaining_fixtures": remaining_fixtures,
        "next_fixture": next_fixture,
        "winnable_remaining": winnable,
        "across_matchday_note": (
            "Use remaining_fixtures to weigh THIS match against the rest: if the "
            "next/other remaining games are more winnable, a hard game now can be "
            "a defend/rest spot (bank points where they're easier); if THIS is the "
            "winnable one, it's must-win. This is a KEY input the 3-step heuristic "
            "alone does not capture — reason over the whole remaining schedule."),
        "recommended_target_rank": target_rank,
        "rationale": (f"finish {target_rank} gives the easiest R32 opponent "
                      f"tier ({opp[f'finish_{target_rank}']['difficulty']}) "
                      "among reachable ranks" if target_rank else
                      "no clearly reachable rank — read finish_probs"),
        "stance_hint": ("To LOCK the target rank, win + maximise GD vs weaker "
                        "group rivals (GD is the tiebreaker for the rank AND "
                        "the 8-best-thirds race); damage-limit / steal a point "
                        "vs stronger rivals if chasing 3rd; rotate once a rank "
                        "is mathematically safe to rest starters / avoid cards."),
        "caveats": ["opponent TYPE is exact (bracket); IDENTITY needs the "
                    "Annex-C 495-combination table — not modelled",
                    "CONTEXT for agent_qualifier->agent3; never overrides the "
                    "fused probability"],
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

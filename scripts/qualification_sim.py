"""Qualification Monte Carlo for the 2026 format.

48 teams, 12 groups of 4; top two per group + 8 best third-placed teams
advance to the round of 32. Tiebreakers applied (within group and across
thirds): points > goal difference > goals for > random (drawing-of-lots
proxy for criteria we cannot compute, e.g. fair play).

Input JSON:
{
  "groups": {
    "A": {
      "standings": [{"team":"Mexico","played":1,"points":3,"gf":2,"ga":0}, ...],
      "remaining": [
        {"home":"Mexico","away":"South Korea",
         "probs":{"home":0.45,"draw":0.27,"away":0.28},   # from your models
         "lambda_home":1.5,"lambda_away":1.0}              # optional, for GD sims
      ]
    }, ...
  }
}
If "probs" missing, a uniform-ish default is used (flagged in output).
If lambdas missing, conditional Poisson scorelines are drawn from a
default tempo of 2.6 total goals.

CLI:
  python qualification_sim.py --state group_state.json --sims 20000
"""
import argparse
import json
import random

import numpy as np
from scipy.stats import poisson

MAX_G = 8


def draw_score(probs, lam_h=1.4, lam_a=1.2):
    """Sample outcome from probs, then a scoreline consistent with it."""
    u = random.random()
    if u < probs["home"]:
        outcome = "home"
    elif u < probs["home"] + probs["draw"]:
        outcome = "draw"
    else:
        outcome = "away"
    P = np.outer(poisson.pmf(np.arange(MAX_G), lam_h),
                 poisson.pmf(np.arange(MAX_G), lam_a))
    if outcome == "home":
        mask = np.tril(np.ones_like(P), -1)
    elif outcome == "away":
        mask = np.triu(np.ones_like(P), 1)
    else:
        mask = np.eye(MAX_G)
    Pc = P * mask
    Pc /= Pc.sum()
    idx = np.random.choice(MAX_G * MAX_G, p=Pc.ravel())
    return idx // MAX_G, idx % MAX_G


def simulate_once(state):
    tables = {}
    for gname, g in state["groups"].items():
        rows = {s["team"]: {"pts": s["points"], "gf": s["gf"], "ga": s["ga"]}
                for s in g["standings"]}
        for m in g.get("remaining", []):
            probs = m.get("probs") or {"home": 0.37, "draw": 0.26, "away": 0.37}
            hg, ag = draw_score(probs, m.get("lambda_home", 1.4),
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
                        key=lambda kv: (kv[1]["pts"],
                                        kv[1]["gf"] - kv[1]["ga"],
                                        kv[1]["gf"],
                                        random.random()),
                        reverse=True)
        tables[gname] = ranked
    qualified = set()
    thirds = []
    for gname, ranked in tables.items():
        qualified.add(ranked[0][0])
        qualified.add(ranked[1][0])
        t, st = ranked[2]
        thirds.append((st["pts"], st["gf"] - st["ga"], st["gf"],
                       random.random(), t))
    thirds.sort(reverse=True)
    for rec in thirds[:8]:
        qualified.add(rec[-1])
    winners = {g: tables[g][0][0] for g in tables}
    return qualified, winners


def run(state, sims):
    q_count, w_count, default_used = {}, {}, False
    for g in state["groups"].values():
        for m in g.get("remaining", []):
            if not m.get("probs"):
                default_used = True
    for _ in range(sims):
        qualified, winners = simulate_once(state)
        for t in qualified:
            q_count[t] = q_count.get(t, 0) + 1
        for t in winners.values():
            w_count[t] = w_count.get(t, 0) + 1
    all_teams = []
    for g in state["groups"].values():
        all_teams += [s_["team"] for s_ in g["standings"]]
    teams = sorted(all_teams, key=lambda t: -q_count.get(t, 0))
    return {
        "sims": sims,
        "tiebreaker_limitations": [
            "head-to-head among tied teams not applied (FIFA criterion 4)",
            "fair-play points not supplied; drawing of lots approximated "
            "by random tie-break",
        ],
        "warning": ("default match probabilities used for some fixtures — "
                    "supply model probs for accuracy" if default_used else None),
        "qualify_prob": {t: round(q_count.get(t, 0) / sims, 4) for t in teams},
        "group_winner_prob": {t: round(w_count.get(t, 0) / sims, 4)
                              for t in sorted(w_count, key=lambda t: -w_count[t])},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--sims", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()
    if args.seed is not None:
        random.seed(args.seed)
        np.random.seed(args.seed)
    state = json.load(open(args.state))
    print(json.dumps(run(state, args.sims), indent=2))


if __name__ == "__main__":
    main()

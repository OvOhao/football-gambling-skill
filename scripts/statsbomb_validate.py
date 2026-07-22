"""statsbomb_validate.py — does an xG / set-piece feature actually carry signal?
Run on the sb_features.csv cache. Answers, with the n and caveats, the three
go/no-go questions BEFORE any feature is wired into the model:

  1. SET-PIECE SHARE — how much of tournament scoring is set-pieces (calibrates
     whether it's worth a feature at all). Robust descriptive, no splitting.
  2. REPEATABILITY — is a team's set-piece xG rate a STABLE skill or noise?
     Split each team's matches in half, correlate the per-match rate across
     halves (across teams with >= MIN matches). Open-play xG is the benchmark
     (known-repeatable). If set-piece r ~ 0, it's noise -> do NOT model it.
  3. xG vs GOALS as a predictor — does a team's past xG predict its future GOALS
     better than its past goals do? (xG less noisy => should.) Validates using
     xG for strength (the Benham principle) on tournament data.

CLI: python statsbomb_validate.py --features runs/sb_features.csv [--min 5]
"""
import argparse
import csv
import statistics
from collections import defaultdict


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = sum((x - mx) ** 2 for x in xs) ** 0.5
    sy = sum((y - my) ** 2 for y in ys) ** 0.5
    return round(cov / (sx * sy), 3) if sx and sy else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default="runs/sb_features.csv")
    ap.add_argument("--min", type=int, default=5,
                    help="min matches per team for split-half tests")
    args = ap.parse_args()
    rows = list(csv.DictReader(open(args.features)))
    for r in rows:
        for k in ("gf", "ga", "xg_for", "xg_against", "op_xg_for",
                  "sp_xg_for", "sp_xg_against", "sp_goals_for", "pen_xg_for"):
            r[k] = float(r[k])

    n_team_matches = len(rows)
    # --- 1. set-piece share ----------------------------------------------
    tot_g = sum(r["gf"] for r in rows)
    tot_spg = sum(r["sp_goals_for"] for r in rows)
    tot_xg = sum(r["xg_for"] for r in rows)
    tot_spxg = sum(r["sp_xg_for"] for r in rows)
    tot_penxg = sum(r["pen_xg_for"] for r in rows)
    share = {
        "set_piece_goal_share": round(tot_spg / tot_g, 3) if tot_g else None,
        "set_piece_xg_share": round(tot_spxg / tot_xg, 3) if tot_xg else None,
        "penalty_xg_share": round(tot_penxg / tot_xg, 3) if tot_xg else None,
        "avg_xg_per_team_match": round(tot_xg / n_team_matches, 3),
    }

    # group by team, keep match order by date
    by_team = defaultdict(list)
    for r in sorted(rows, key=lambda r: r["date"]):
        by_team[r["team"]].append(r)
    eligible = {t: ms for t, ms in by_team.items() if len(ms) >= args.min}

    # --- 2. repeatability (split-half across teams) ----------------------
    def split_half_corr(metric):
        a, b = [], []
        for t, ms in eligible.items():
            odd = [m[metric] for m in ms[1::2]]
            even = [m[metric] for m in ms[0::2]]
            if odd and even:
                a.append(sum(even) / len(even))
                b.append(sum(odd) / len(odd))
        return pearson(a, b), len(a)

    rep = {}
    for metric in ("op_xg_for", "sp_xg_for", "sp_xg_against", "xg_for"):
        r, n = split_half_corr(metric)
        rep[metric] = {"split_half_r": r, "n_teams": n}

    # --- 3. xG vs goals as predictor of future goals ---------------------
    # first-half mean of (xg_for / gf) vs second-half mean gf, across teams
    xg_pred, g_pred, fut = [], [], []
    for t, ms in eligible.items():
        h = len(ms) // 2
        first, second = ms[:h], ms[h:]
        if not first or not second:
            continue
        xg_pred.append(sum(m["xg_for"] for m in first) / len(first))
        g_pred.append(sum(m["gf"] for m in first) / len(first))
        fut.append(sum(m["gf"] for m in second) / len(second))
    pred = {
        "past_xG_to_future_goals_r": pearson(xg_pred, fut),
        "past_goals_to_future_goals_r": pearson(g_pred, fut),
        "n_teams": len(fut),
        "verdict": None,
    }
    if pred["past_xG_to_future_goals_r"] is not None:
        pred["verdict"] = ("xG is the better forward signal"
                           if (pred["past_xG_to_future_goals_r"] or 0) >
                           (pred["past_goals_to_future_goals_r"] or 0)
                           else "goals predict as well or better here")

    import json
    print(json.dumps({
        "n_matches": len({r["match_id"] for r in rows}),
        "n_team_matches": n_team_matches,
        "n_teams_eligible(>=min)": len(eligible),
        "min_matches": args.min,
        "1_set_piece_share": share,
        "2_repeatability_split_half": rep,
        "2_note": ("compare sp_xg_for r to op_xg_for r (the repeatable "
                   "benchmark); sp ~0 or << op => set-piece attack is mostly "
                   "noise at this sample, do NOT build a per-team SP feature"),
        "3_xg_vs_goals_predictiveness": pred,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

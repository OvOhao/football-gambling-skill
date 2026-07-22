"""backtest.py — out-of-sample validator + variant comparator for the quant core.

"Did the change actually make predictions better?" — answered on a dated
train/test split, never on one game. Trains Dixon-Coles strictly before
--cutoff, predicts every test match on/after it, scores 1X2 (Brier/RPS/logloss)
AND totals (over-2.5 Brier/logloss) against the real result.

It does three things the half-life sweeper did not:
  1. DIAGNOSE bias by favourite strength — buckets test matches by the model's
     P(stronger side) and prints predicted-vs-actual draw rate, favourite win
     rate, and over-2.5 rate. This is how we SEE whether "the model draws too
     much / over-predicts overs in lopsided games" is real before correcting it.
  2. TOTALS dispersion (#4): sweep the Negative-Binomial size R and score totals
     out-of-sample — pick the R that wins, or confirm pure Poisson wins.
  3. GAME-STATE suppression (#2): test deflating the scoring rate as the strength
     mismatch grows (leader manages the game) — keep only if it lowers OOS error.
Plus an epistemic-confidence read (#7): Brier bucketed by how much training data
backs the two teams — justifies (or not) shrinking thin-data picks to market.

Only goal-level inputs are used (the only history we have), so player/lineup,
weather, referee and event-data ideas are NOT validatable here — they need their
own datasets first; this harness deliberately does not pretend otherwise.

CLI:
  python backtest.py --matches ~/worldcup/intl_matches_24m.csv --cutoff 2026-03-01
    [--halflife 365] [--dispersions 6,8,10,12,16] [--gs-k 0,0.05,0.1,0.15]
"""
import argparse
import csv
import json
import math
import os
import sys
from datetime import datetime

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dixon_coles import fit, score_matrix, overdispersed_matrix  # noqa: E402

OUTCOMES = ("home", "draw", "away")
LAMBDA_CAP = 3.5


def read_csv(path):
    rows = []
    for r in csv.DictReader(open(path)):
        rows.append({
            "date": datetime.fromisoformat(r["date"]),
            "home": r["home"].strip(), "away": r["away"].strip(),
            "hg": int(r["home_goals"]), "ag": int(r["away_goals"]),
            "neutral": str(r.get("neutral", "0")).strip()
            in ("1", "1.0", "True"),
        })
    return rows


def result(hg, ag):
    return "home" if hg > ag else ("away" if ag > hg else "draw")


def rps(p, res):
    cp = co = s = 0.0
    for o in OUTCOMES:
        cp += p[o]
        co += 1.0 if o == res else 0.0
        s += (cp - co) ** 2
    return s / 2


def lam_mu(params, home, away, neutral):
    gamma = 0.0 if neutral else params["home_advantage"]
    lam = math.exp(params["attack"][home] + params["defence"][away] + gamma)
    mu = math.exp(params["attack"][away] + params["defence"][home])
    return min(lam, LAMBDA_CAP), min(mu, LAMBDA_CAP)


def probs_from_matrix(P):
    g = np.arange(P.shape[0])
    total = g[:, None] + g[None, :]
    return ({"home": float(np.tril(P, -1).sum()),
             "draw": float(np.trace(P)),
             "away": float(np.triu(P, 1).sum())},
            float(P[total > 2.5].sum()))


def predict_variant(params, home, away, neutral, dispersion=None, gs_k=0.0,
                    tot_boost=1.0):
    """1X2 + P(over2.5) under a model variant.
    gs_k: game-state suppression — deflate BOTH scoring rates by gs_k*mismatch.
    tot_boost: multiply BOTH scoring rates by this for the TOTALS matrix only
      (1X2 unchanged) — the directional fix for the under-prediction of overs."""
    lam, mu = lam_mu(params, home, away, neutral)
    if gs_k:
        mismatch = abs(lam - mu) / (lam + mu) if (lam + mu) else 0.0
        f = max(0.5, 1.0 - gs_k * mismatch)
        lam, mu = lam * f, mu * f
    P1x2, _ = probs_from_matrix(score_matrix(lam, mu, params["rho"])[0])
    tl, tm = lam * tot_boost, mu * tot_boost
    if dispersion:
        Ptot = overdispersed_matrix(tl, tm, params["rho"], dispersion)
    else:
        Ptot = score_matrix(tl, tm, params["rho"])[0]
    _, over = probs_from_matrix(Ptot)
    return P1x2, over


def score_set(params, test, seen, dispersion=None, gs_k=0.0, tot_boost=1.0):
    sb = sr = sl = 0.0           # 1X2 brier/rps/logloss
    tb = tl = 0.0                # totals brier/logloss (over2.5)
    n = 0
    for m in test:
        if m["home"] not in seen or m["away"] not in seen:
            continue
        p, over = predict_variant(params, m["home"], m["away"], m["neutral"],
                                   dispersion, gs_k, tot_boost)
        res = result(m["hg"], m["ag"])
        sb += sum((p[o] - (1.0 if o == res else 0.0)) ** 2 for o in OUTCOMES)
        sr += rps(p, res)
        sl += -math.log(max(p[res], 1e-12))
        is_over = (m["hg"] + m["ag"]) > 2.5
        tb += (over - (1.0 if is_over else 0.0)) ** 2
        tl += -math.log(max(over if is_over else 1 - over, 1e-12))
        n += 1
    if not n:
        return None
    return {"n": n, "brier": round(sb / n, 4), "rps": round(sr / n, 4),
            "logloss": round(sl / n, 4),
            "tot_brier": round(tb / n, 4), "tot_logloss": round(tl / n, 4)}


def diagnose(params, test, seen):
    """Calibration by favourite strength — is the draw/over bias real?"""
    buckets = {"toss<.45": [], "mid.45-.6": [], "fav.6-.75": [], "heavy>.75": []}
    for m in test:
        if m["home"] not in seen or m["away"] not in seen:
            continue
        p, over = predict_variant(params, m["home"], m["away"], m["neutral"])
        pfav = max(p["home"], p["away"])
        fav = "home" if p["home"] >= p["away"] else "away"
        res = result(m["hg"], m["ag"])
        key = ("heavy>.75" if pfav > 0.75 else "fav.6-.75" if pfav > 0.6
               else "mid.45-.6" if pfav > 0.45 else "toss<.45")
        buckets[key].append({
            "p_draw": p["draw"], "drew": res == "draw",
            "p_fav": pfav, "fav_won": res == fav,
            "p_over": over, "over": (m["hg"] + m["ag"]) > 2.5})
    table = {}
    for k, rs in buckets.items():
        if not rs:
            continue
        n = len(rs)
        table[k] = {
            "n": n,
            "pred_draw": round(sum(r["p_draw"] for r in rs) / n, 3),
            "actual_draw": round(sum(r["drew"] for r in rs) / n, 3),
            "pred_fav_win": round(sum(r["p_fav"] for r in rs) / n, 3),
            "actual_fav_win": round(sum(r["fav_won"] for r in rs) / n, 3),
            "pred_over2.5": round(sum(r["p_over"] for r in rs) / n, 3),
            "actual_over2.5": round(sum(r["over"] for r in rs) / n, 3)}
    return table


def confidence(params, test, seen, train_counts):
    """Brier bucketed by min(team training-match count) — does thin data =
    worse calibration (justifying shrink-to-market for low-coverage picks)?"""
    buckets = {"thin<15": [], "mid15-30": [], "rich>30": []}
    for m in test:
        if m["home"] not in seen or m["away"] not in seen:
            continue
        cov = min(train_counts.get(m["home"], 0), train_counts.get(m["away"], 0))
        p, _ = predict_variant(params, m["home"], m["away"], m["neutral"])
        res = result(m["hg"], m["ag"])
        b = sum((p[o] - (1.0 if o == res else 0.0)) ** 2 for o in OUTCOMES)
        key = "thin<15" if cov < 15 else "mid15-30" if cov < 30 else "rich>30"
        buckets[key].append(b)
    return {k: {"n": len(v), "brier": round(sum(v) / len(v), 4)}
            for k, v in buckets.items() if v}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matches", required=True)
    ap.add_argument("--cutoff", required=True)
    ap.add_argument("--halflife", type=float, default=365.0)
    ap.add_argument("--dispersions", default="6,8,10,12,16")
    ap.add_argument("--gs-k", default="0,0.05,0.1,0.15,0.2")
    args = ap.parse_args()

    cut = datetime.fromisoformat(args.cutoff)
    rows = read_csv(args.matches)
    train = [r for r in rows if r["date"] < cut]
    test = [r for r in rows if r["date"] >= cut]
    params = fit(train, halflife_days=args.halflife)
    seen = set(params["attack"])
    train_counts = {}
    for r in train:
        train_counts[r["home"]] = train_counts.get(r["home"], 0) + 1
        train_counts[r["away"]] = train_counts.get(r["away"], 0) + 1

    out = {"cutoff": args.cutoff, "halflife": args.halflife,
           "n_train": len(train), "n_test": len(test)}
    base = score_set(params, test, seen)
    out["n_scored"] = base["n"]
    out["baseline"] = base
    out["diagnosis_by_favourite_strength"] = diagnose(params, test, seen)
    out["epistemic_confidence"] = confidence(params, test, seen, train_counts)

    # #4 dispersion sweep (totals only)
    disp = {"poisson(baseline)": {"tot_brier": base["tot_brier"],
                                  "tot_logloss": base["tot_logloss"]}}
    for R in [float(x) for x in args.dispersions.split(",")]:
        s = score_set(params, test, seen, dispersion=R)
        disp[f"R={R:g}"] = {"tot_brier": s["tot_brier"],
                            "tot_logloss": s["tot_logloss"]}
    best_disp = min(disp, key=lambda k: disp[k]["tot_brier"])
    out["totals_dispersion_sweep"] = disp
    out["best_dispersion_by_tot_brier"] = best_disp

    # #2 game-state suppression sweep (1X2 + totals)
    gs = {}
    for k in [float(x) for x in args.gs_k.split(",")]:
        s = score_set(params, test, seen, gs_k=k)
        gs[f"k={k:g}"] = {"brier": s["brier"], "rps": s["rps"],
                          "logloss": s["logloss"],
                          "tot_brier": s["tot_brier"]}
    best_gs = min(gs, key=lambda k: gs[k]["logloss"])
    out["game_state_suppression_sweep"] = gs
    out["best_gs_by_logloss"] = best_gs

    # the REAL fix: directional totals boost (raise totals mean; 1X2 untouched)
    tb_sweep = {}
    for boost in [1.0, 1.05, 1.10, 1.15, 1.20, 1.25, 1.30]:
        s = score_set(params, test, seen, tot_boost=boost)
        tb_sweep[f"boost={boost:g}"] = {"tot_brier": s["tot_brier"],
                                        "tot_logloss": s["tot_logloss"]}
    best_boost = min(tb_sweep, key=lambda k: tb_sweep[k]["tot_brier"])
    out["totals_boost_sweep"] = tb_sweep
    out["best_totals_boost_by_tot_brier"] = best_boost

    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

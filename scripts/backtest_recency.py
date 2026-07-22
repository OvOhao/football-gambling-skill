"""backtest_recency.py — pick the Dixon-Coles time-decay half-life by data.

Recency is already modelled (DC exponential time-decay, --halflife-days).
The open question is HOW MUCH to weight recent matches: a short half-life
tracks current form but throws away sample (national-team data is thin); a
long one is stable but stale. Rather than guess, this does a dated
train/test split and scores several half-lives on held-out recent matches
by logloss / RPS / Brier (the same metrics the scorekeeper uses). Lower is
better on all three; pick the half-life that wins, not a round number.

Method: train on matches strictly before --cutoff, predict every test match
on/after it (using its real neutral flag), score the 1X2 vector vs the
actual result. Teams unseen in training are skipped (logged).

CLI:
  python backtest_recency.py --matches ~/worldcup/intl_matches_24m.csv \
    --cutoff 2026-03-01 --halflives 90,180,270,365,540,730
"""
import argparse
import csv
import json
import math
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dixon_coles import fit, predict  # noqa: E402

OUTCOMES = ("home", "draw", "away")


def read_csv(path):
    rows = []
    for r in csv.DictReader(open(path)):
        rows.append({
            "date": datetime.fromisoformat(r["date"]),
            "home": r["home"].strip(), "away": r["away"].strip(),
            "hg": int(r["home_goals"]), "ag": int(r["away_goals"]),
            "neutral": str(r.get("neutral", "0")).strip() in ("1", "1.0", "True"),
            "importance": float(r.get("importance", 1.0) or 1.0),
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


def score_one(p, res):
    brier = sum((p[o] - (1.0 if o == res else 0.0)) ** 2 for o in OUTCOMES)
    ll = -math.log(max(p[res], 1e-12))
    return brier, rps(p, res), ll


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matches", required=True)
    ap.add_argument("--cutoff", required=True, help="ISO date; test = on/after")
    ap.add_argument("--halflives", default="90,180,270,365,540,730")
    ap.add_argument("--importance-pows", default="1.0",
                    help="comma list; sweep the importance exponent "
                         "(0 = ignore importance)")
    args = ap.parse_args()

    cut = datetime.fromisoformat(args.cutoff)
    rows = read_csv(args.matches)
    train_rows = [r for r in rows if r["date"] < cut]
    test_rows = [r for r in rows if r["date"] >= cut]
    hls = [float(x) for x in args.halflives.split(",")]
    ips = [float(x) for x in args.importance_pows.split(",")]

    out = {"cutoff": args.cutoff, "n_train": len(train_rows),
           "n_test_total": len(test_rows), "by_config": {}}
    best = None
    for hl in hls:
        for ip in ips:
            params = fit(train_rows, halflife_days=hl, importance_pow=ip)
            seen = set(params["attack"])
            n = 0
            sb = sr = sl = 0.0
            for m in test_rows:
                if m["home"] not in seen or m["away"] not in seen:
                    continue
                pr = predict(params, m["home"], m["away"],
                             neutral=m["neutral"])["probs_1x2"]
                b, r_, l_ = score_one(pr, result(m["hg"], m["ag"]))
                sb += b
                sr += r_
                sl += l_
                n += 1
            key = f"hl{int(hl)}_imp{ip}"
            rec = {"n_scored": n, "logloss": round(sl / n, 4),
                   "rps": round(sr / n, 4), "brier": round(sb / n, 4)}
            out["by_config"][key] = rec
            if best is None or rec["logloss"] < out["by_config"][best]["logloss"]:
                best = key
    out["best_by_logloss"] = best
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()

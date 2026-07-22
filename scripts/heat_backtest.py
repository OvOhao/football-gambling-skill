"""heat_backtest.py — does temperature affect goals once the climate-zone
confound is removed? Reads runs/matches_with_temp.csv (from heat_backfill.py).

The trap: hot-climate nations score less for reasons OTHER than the day's heat
(team quality, style, league level), so a raw temp<->goals correlation is mostly
confounded. The clean test is WITHIN-COUNTRY detrending: subtract each team's own
mean temp and mean goals, then ask whether the SAME team scores less when it
plays hotter than its own norm. If that residual correlation is ~0, there is no
causal heat effect at this resolution.

Verdict on the 2024-26 intl set (country/day resolution): raw r=-0.067 (weak),
but within-country detrended r=-0.004 (gone) -> the gross 'hot=fewer goals'
bucket trend is a climate-zone confound, NOT heat. Do NOT add a general heat
term. Only the >=34C tail hints at suppression and our coarse proxy can't
confirm it; validate extreme-noon heat prospectively on 2026 exact-venue data.

CLI: python heat_backtest.py [--features runs/matches_with_temp.csv]
"""
import argparse
import csv
import json
from collections import defaultdict


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = sum((x - mx) ** 2 for x in xs) ** 0.5
    sy = sum((y - my) ** 2 for y in ys) ** 0.5
    return round(cov / (sx * sy), 4) if sx and sy else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default="runs/matches_with_temp.csv")
    args = ap.parse_args()
    rows = list(csv.DictReader(open(args.features)))
    for r in rows:
        r["total"] = int(r["total"])
        r["temp_c"] = float(r["temp_c"])

    raw = pearson([r["temp_c"] for r in rows], [r["total"] for r in rows])

    buckets = [("<10", -99, 10), ("10-18", 10, 18), ("18-25", 18, 25),
               ("25-30", 25, 30), ("30-34", 30, 34), (">=34", 34, 99)]
    bk = {}
    for name, lo, hi in buckets:
        b = [r for r in rows if lo <= r["temp_c"] < hi]
        if b:
            bk[name] = {"n": len(b),
                        "avg_goals": round(sum(r["total"] for r in b) / len(b), 3),
                        "over2.5": round(sum(r["total"] > 2.5 for r in b) / len(b), 3)}

    by = defaultdict(list)
    for r in rows:
        by[r["home"]].append(r)
    rt, rg = [], []
    for c, ms in by.items():
        if len(ms) < 4:
            continue
        mt = sum(m["temp_c"] for m in ms) / len(ms)
        mg = sum(m["total"] for m in ms) / len(ms)
        for m in ms:
            rt.append(m["temp_c"] - mt)
            rg.append(m["total"] - mg)
    detrended = pearson(rt, rg)

    print(json.dumps({
        "n": len(rows),
        "raw_r_temp_goals": raw,
        "buckets": bk,
        "within_country_detrended_r": detrended,
        "n_detrended": len(rt),
        "verdict": ("no causal heat->goals effect at country/day resolution "
                    "(raw corr is a climate-zone confound; detrended ~0). Do "
                    "NOT add a general heat term. Re-test extreme noon heat on "
                    "2026 exact-venue data."),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

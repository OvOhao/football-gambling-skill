"""Football Elo for national teams (World Football Elo style).

- K scaled by match importance and goal difference
- Win expectancy from rating gap; draws via a logistic draw model whose
  base rate is calibrated on the training data
- Suited to international football where per-team samples are small

Input CSV columns: date,home,away,home_goals,away_goals[,neutral][,importance]
  neutral: 1/0 (default 0)   importance: K multiplier (default 1.0;
  use ~1.5 qualifiers, ~2.0 World Cup, ~0.75 friendlies)

CLI:
  python elo.py fit --matches intl_matches.csv --out elo_ratings.json
  python elo.py predict --ratings elo_ratings.json --home Brazil --away Morocco --neutral
"""
import argparse
import csv
import json
import math
from datetime import datetime

BASE = 1500.0
K0 = 40.0
HOME_ELO = 60.0  # rating-point equivalent of home advantage


def expected(r_a, r_b):
    return 1.0 / (1 + 10 ** ((r_b - r_a) / 400.0))


def gd_mult(gd):
    if gd <= 1:
        return 1.0
    if gd == 2:
        return 1.5
    return (11 + gd) / 8.0


def fit(rows):
    ratings = {}
    draws, total = 0, 0
    for m in rows:
        h, a = m["home"], m["away"]
        ratings.setdefault(h, BASE)
        ratings.setdefault(a, BASE)
        adv = 0.0 if m["neutral"] else HOME_ELO
        we = expected(ratings[h] + adv, ratings[a])
        res = 1.0 if m["hg"] > m["ag"] else (0.5 if m["hg"] == m["ag"] else 0.0)
        k = K0 * m["importance"] * gd_mult(abs(m["hg"] - m["ag"]))
        delta = k * (res - we)
        ratings[h] += delta
        ratings[a] -= delta
        draws += m["hg"] == m["ag"]
        total += 1
    return ratings, draws / max(total, 1)


def predict(ratings, base_draw, home, away, neutral=True, hosts=False):
    for t in (home, away):
        if t not in ratings:
            raise SystemExit(f"team '{t}' has no Elo rating")
    adv = HOME_ELO if (hosts or not neutral) else 0.0  # neutral default True
    diff = (ratings[home] + adv) - ratings[away]
    we = expected(ratings[home] + adv, ratings[away])  # win-or-half-draw expectancy
    # draw probability shrinks as |diff| grows (empirical logistic shape)
    p_draw = base_draw * math.exp(-((diff / 400.0) ** 2))
    p_home = max(we - p_draw / 2, 1e-4)
    p_away = max(1 - we - p_draw / 2, 1e-4)
    s = p_home + p_draw + p_away
    return {
        "model": "elo",
        "fixture": f"{home} vs {away}",
        "rating_home": round(ratings[home], 1),
        "rating_away": round(ratings[away], 1),
        "probs_1x2": {"home": round(p_home / s, 4),
                      "draw": round(p_draw / s, 4),
                      "away": round(p_away / s, 4)},
    }


def load(path):
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            rows.append({
                "date": datetime.fromisoformat(r["date"]),
                "home": r["home"].strip(), "away": r["away"].strip(),
                "hg": int(r["home_goals"]), "ag": int(r["away_goals"]),
                "neutral": str(r.get("neutral", "0")).strip() in ("1", "true"),
                "importance": float(r.get("importance", 1.0) or 1.0),
            })
    rows.sort(key=lambda x: x["date"])  # Elo is sequential: order matters
    return rows


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fit")
    f.add_argument("--matches", required=True)
    f.add_argument("--out", required=True)
    p = sub.add_parser("predict")
    p.add_argument("--ratings", required=True)
    p.add_argument("--home", required=True)
    p.add_argument("--away", required=True)
    p.add_argument("--neutral", action="store_true", default=True,
                   help="neutral venue (DEFAULT for World Cup)")
    p.add_argument("--home-venue", action="store_true",
                   help="ordinary home match: apply home advantage")
    p.add_argument("--hosts", action="store_true")
    args = ap.parse_args()
    if args.cmd == "fit":
        ratings, base_draw = fit(load(args.matches))
        with open(args.out, "w") as fh:
            json.dump({"ratings": {k: round(v, 2) for k, v in ratings.items()},
                       "base_draw_rate": round(base_draw, 4)}, fh, indent=2)
        print(json.dumps({"ok": True, "n_teams": len(ratings),
                          "base_draw_rate": round(base_draw, 4)}))
    else:
        data = json.load(open(args.ratings))
        neutral = not (args.hosts or args.home_venue)
        print(json.dumps(predict(data["ratings"], data["base_draw_rate"],
                                 args.home, args.away, neutral,
                                 args.hosts), indent=2))


if __name__ == "__main__":
    main()

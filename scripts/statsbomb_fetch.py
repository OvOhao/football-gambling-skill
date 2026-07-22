"""statsbomb_fetch.py — pull StatsBomb OPEN DATA (free, GitHub raw, no scraping,
research-licensed) for major men's international tournaments.

Why: the +10% totals boost was validated on intl_matches_24m.csv, which is
mostly friendlies/qualifiers. The matches we actually PREDICT are major-
tournament games, whose scoring dynamics differ. This pulls the real
tournament results so the boost (and any totals work) is checked against the
right population, and exposes the match list for the heavier xG/set-piece
extraction (events) when needed.

Modes:
  matches  — per-competition matches.json (scores only; cheap, ~5 small files).
             Emits a tidy CSV/JSON of date,home,away,hg,ag and prints the
             tournament over-2.5 base rate.
  events   — fetch one match's events (xG, set-pieces) — heavy (~1-3 MB each);
             used for the xG/set-piece feature build, sampled deliberately.

CLI:
  python statsbomb_fetch.py matches [--out runs/sb_tourn_matches.csv]
  python statsbomb_fetch.py events --match-id 3869685 --out /tmp/ev.json
"""
import argparse
import csv
import json
import urllib.request

RAW = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
# modern men's tournaments with StatsBomb xG (2018+):
TOURNAMENTS = [
    ("FIFA World Cup 2022", 43, 106),
    ("FIFA World Cup 2018", 43, 3),
    ("UEFA Euro 2024", 55, 282),
    ("UEFA Euro 2020", 55, 43),
    ("Copa America 2024", 223, 282),
]


def get(url):
    return json.load(urllib.request.urlopen(url, timeout=30))


def fetch_matches():
    rows = []
    per_comp = {}
    for name, cid, sid in TOURNAMENTS:
        ms = get(f"{RAW}/matches/{cid}/{sid}.json")
        n = over = goals = 0
        for m in ms:
            hg, ag = m.get("home_score"), m.get("away_score")
            if hg is None or ag is None:
                continue
            tot = hg + ag
            rows.append({
                "tournament": name,
                "date": m.get("match_date"),
                "home": m["home_team"]["home_team_name"],
                "away": m["away_team"]["away_team_name"],
                "hg": hg, "ag": ag, "total": tot,
                "over2.5": int(tot > 2.5),
                "match_id": m.get("match_id"),
                "stage": (m.get("competition_stage") or {}).get("name"),
            })
            n += 1
            over += tot > 2.5
            goals += tot
        per_comp[name] = {"n": n, "avg_goals": round(goals / n, 3) if n else 0,
                          "over2.5_rate": round(over / n, 3) if n else 0}
    return rows, per_comp


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    pm = sub.add_parser("matches")
    pm.add_argument("--out", default=None)
    pe = sub.add_parser("events")
    pe.add_argument("--match-id", type=int, required=True)
    pe.add_argument("--out", required=True)
    args = ap.parse_args()

    if args.mode == "events":
        ev = get(f"{RAW}/events/{args.match_id}.json")
        json.dump(ev, open(args.out, "w"))
        print(json.dumps({"ok": True, "match_id": args.match_id,
                          "events": len(ev), "out": args.out}))
        return

    rows, per_comp = fetch_matches()
    tot_n = sum(c["n"] for c in per_comp.values())
    tot_over = sum(c["over2.5_rate"] * c["n"] for c in per_comp.values())
    if args.out:
        with open(args.out, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    print(json.dumps({
        "n_matches": tot_n,
        "overall_over2.5_rate": round(tot_over / tot_n, 3),
        "overall_avg_goals": round(sum(r["total"] for r in rows) / tot_n, 3),
        "by_tournament": per_comp,
        "out": args.out,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

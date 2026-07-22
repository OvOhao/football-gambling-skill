"""fetch_result.py — alias-aware final-score fetch for settling.

Added after the Canada-Bosnia review: the ad-hoc settle script matched the
canonical name "Bosnia and Herzegovina" against the scores feed's
"Bosnia & Herzegovina" and returned NOTFOUND. This resolves both sides
through assets/team_aliases.json (canonical + variants, case-insensitive,
same logic as snapshot.py) so settling never misses on a name variant.

Reads THE_ODDS_API_KEY from the environment. Prints one JSON line:
  {"status":"final","home":..,"away":..,"home_score":N,"away_score":N,
   "result":"home|draw|away","commence_time":..}
  {"status":"pending"}  |  {"status":"notfound"}  |  {"status":"no_key"}

CLI:
  python fetch_result.py --home Canada --away "Bosnia and Herzegovina" \
    [--sport soccer_fifa_world_cup] [--days-from 3]
"""
import argparse
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def _alias_sets():
    a = json.load(open(os.path.join(HERE, "..", "assets",
                                    "team_aliases.json")))["aliases"]
    out = {}
    for canon, variants in a.items():
        out[canon] = {canon.lower(), *(v.lower() for v in variants)}
    return out


def _names_for(team, amap):
    names = {team.lower()}
    if team in amap:
        names |= amap[team]
    else:
        for canon, s in amap.items():
            if team.lower() in s:
                names |= s | {canon.lower()}
                break
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    ap.add_argument("--away", required=True)
    ap.add_argument("--sport", default="soccer_fifa_world_cup")
    ap.add_argument("--days-from", type=int, default=3)
    args = ap.parse_args()

    key = os.environ.get("THE_ODDS_API_KEY", "").split(",")[0]
    if not key:
        print(json.dumps({"status": "no_key"}))
        sys.exit(0)

    amap = _alias_sets()
    home_names = _names_for(args.home, amap)
    away_names = _names_for(args.away, amap)

    url = (f"https://api.the-odds-api.com/v4/sports/{args.sport}/scores/"
           f"?daysFrom={args.days_from}&apiKey={key}")
    with urllib.request.urlopen(url, timeout=30) as r:
        events = json.load(r)

    for e in events:
        h, a = (e.get("home_team") or "").lower(), (e.get("away_team") or "").lower()
        if h in home_names and a in away_names:
            if not e.get("completed"):
                print(json.dumps({"status": "pending",
                                  "commence_time": e.get("commence_time")}))
                return
            sc = {s["name"].lower(): int(s["score"]) for s in e["scores"]}
            hs = sc.get((e.get("home_team") or "").lower())
            aw = sc.get((e.get("away_team") or "").lower())
            res = "home" if hs > aw else ("away" if aw > hs else "draw")
            print(json.dumps({"status": "final", "home": e.get("home_team"),
                              "away": e.get("away_team"), "home_score": hs,
                              "away_score": aw, "result": res,
                              "commence_time": e.get("commence_time")},
                             ensure_ascii=False))
            return
    print(json.dumps({"status": "notfound"}))


if __name__ == "__main__":
    main()

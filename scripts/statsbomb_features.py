"""statsbomb_features.py — build per-team-per-match xG & set-piece features from
StatsBomb open-data events (major men's tournaments).

Streams each match's event file, extracts only the shot events, discards the
raw (keeps memory flat), and appends one row per (match, team) to a cache CSV.
Resumable: match_ids already in the cache are skipped, so a re-run continues
where it stopped. The cache is the input to validate_features-style backtests.

Per shot we read: team, xg (shot.statsbomb_xg), goal (outcome==Goal),
play_pattern (set-piece = From Corner / From Free Kick / From Throw In),
shot.type (Penalty tracked separately). Aggregated per team per match into:
  gf/ga, xg_for/against, op_xg_for/against (open play), sp_xg_for/against
  (set-piece, excl. penalties), sp_goals_for/against, pen_xg_for, shots_for/ag.

CLI:
  python statsbomb_features.py --matches runs/sb_tourn_matches.csv
    --out runs/sb_features.csv [--limit N]
"""
import argparse
import csv
import os
import time
import urllib.request

RAW = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
SET_PIECE = {"From Corner", "From Free Kick", "From Throw In"}
FIELDS = ["match_id", "tournament", "date", "team", "opponent", "is_home",
          "gf", "ga", "xg_for", "xg_against", "op_xg_for", "op_xg_against",
          "sp_xg_for", "sp_xg_against", "sp_goals_for", "sp_goals_against",
          "pen_xg_for", "shots_for", "shots_against"]


def get(url, tries=3):
    for i in range(tries):
        try:
            return __import__("json").load(urllib.request.urlopen(url, timeout=40))
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2)


def extract_match(events, home, away):
    """Return {team: feature dict} for the two teams from a match's events."""
    acc = {home: _blank(), away: _blank()}
    for e in events:
        if (e.get("type") or {}).get("name") != "Shot":
            continue
        if e.get("period") == 5:        # penalty SHOOTOUT — not match play
            continue
        team = (e.get("team") or {}).get("name")
        if team not in acc:
            continue
        opp = away if team == home else home
        shot = e.get("shot") or {}
        xg = float(shot.get("statsbomb_xg") or 0.0)
        is_goal = (shot.get("outcome") or {}).get("name") == "Goal"
        patt = (e.get("play_pattern") or {}).get("name")
        stype = (shot.get("type") or {}).get("name")
        is_pen = stype == "Penalty"
        is_sp = (patt in SET_PIECE) and not is_pen
        # FOR the shooting team
        a = acc[team]
        a["shots_for"] += 1
        a["xg_for"] += xg
        if is_goal:
            a["gf"] += 1
        if is_pen:
            a["pen_xg_for"] += xg
        elif is_sp:
            a["sp_xg_for"] += xg
            if is_goal:
                a["sp_goals_for"] += 1
        else:
            a["op_xg_for"] += xg
        # AGAINST the opponent
        d = acc[opp]
        d["shots_against"] += 1
        d["xg_against"] += xg
        if is_goal:
            d["ga"] += 1
        if not is_pen and is_sp:
            d["sp_xg_against"] += xg
            if is_goal:
                d["sp_goals_against"] += 1
        elif not is_pen:
            d["op_xg_against"] += xg
    return acc


def _blank():
    return {k: 0 for k in ("gf", "ga", "shots_for", "shots_against",
                           "sp_goals_for", "sp_goals_against")} | \
           {k: 0.0 for k in ("xg_for", "xg_against", "op_xg_for",
                             "op_xg_against", "sp_xg_for", "sp_xg_against",
                             "pen_xg_for")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matches", default="runs/sb_tourn_matches.csv")
    ap.add_argument("--out", default="runs/sb_features.csv")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    matches = list(csv.DictReader(open(args.matches)))
    done = set()
    if os.path.exists(args.out):
        done = {r["match_id"] for r in csv.DictReader(open(args.out))}
    todo = [m for m in matches if str(m["match_id"]) not in done]
    if args.limit:
        todo = todo[:args.limit]

    new = not os.path.exists(args.out)
    fh = open(args.out, "a", newline="")
    w = csv.DictWriter(fh, fieldnames=FIELDS)
    if new:
        w.writeheader()

    n = 0
    for m in todo:
        mid = m["match_id"]
        try:
            ev = get(f"{RAW}/events/{mid}.json")
        except Exception as e:
            print(f"  SKIP {mid}: fetch failed ({e})", flush=True)
            continue
        feats = extract_match(ev, m["home"], m["away"])
        for team, f in feats.items():
            row = {"match_id": mid, "tournament": m["tournament"],
                   "date": m["date"], "team": team,
                   "opponent": m["away"] if team == m["home"] else m["home"],
                   "is_home": int(team == m["home"])}
            for k, v in f.items():
                row[k] = round(v, 4) if isinstance(v, float) else v
            w.writerow(row)
        fh.flush()
        n += 1
        if n % 20 == 0:
            print(f"  {n}/{len(todo)} matches processed", flush=True)
        time.sleep(0.3)
    fh.close()
    print(f"DONE: +{n} matches -> {args.out} "
          f"({len(done)+n} total cached)", flush=True)


if __name__ == "__main__":
    main()

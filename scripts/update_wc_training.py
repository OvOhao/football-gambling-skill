"""update_wc_training.py — fold every COMPLETED World Cup match into training.

Implements the in-tournament-weight rule (SKILL.md): the tournament's already-
played results are the most representative data, so they go into the training
CSV at the TOP importance (2.0) and the models are refit. Pulls all completed
WC matches from The Odds API /scores (not just the ones we predicted), maps
feed names to canonical training names, sets neutral (hosts US/MEX/CAN at
home), dedupes, appends to a copy of the base CSV, and refits DC + Elo.

Only completed matches are used — pending fixtures are skipped. Run it after
each matchday; re-running is idempotent (dedupe by date+home+away).

CLI:
  python update_wc_training.py --base ~/worldcup/intl_matches_24m.csv \
    --dc-out ~/worldcup/dc_params.json --elo-out ~/worldcup/elo_ratings.json \
    [--elo-base ~/worldcup/intl_matches_elo_2010.csv] [--halflife 540] [--days 3]
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HOSTS = {"United States", "Mexico", "Canada"}


def reverse_aliases():
    a = json.load(open(os.path.join(HERE, "..", "assets",
                                    "team_aliases.json")))["aliases"]
    rev = {}
    for canon, variants in a.items():
        rev[canon.lower()] = canon
        for v in variants:
            rev[v.lower()] = canon
    return rev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="base DC training CSV")
    ap.add_argument("--dc-out", required=True)
    ap.add_argument("--elo-out", default=None)
    ap.add_argument("--elo-base", default=None)
    ap.add_argument("--halflife", type=float, default=540.0)
    ap.add_argument("--days", type=int, default=3, help="scores daysFrom")
    ap.add_argument("--importance", type=float, default=2.0)
    ap.add_argument("--sport", default="soccer_fifa_world_cup")
    args = ap.parse_args()

    rev = reverse_aliases()

    # PRIMARY source: football-data.org — returns EVERY finished WC match with
    # no day-window limit, so older results never silently fall out of the
    # refit as the tournament progresses (The Odds API /scores caps daysFrom at
    # 3, which dropped the opener once matchday 2 began). The Odds API is kept
    # only as a SCORE FALLBACK for the occasional match football-data has marked
    # FINISHED but not yet back-filled the score on (e.g. Canada-Bosnia).
    fd_token = os.environ.get("FOOTBALL_DATA_TOKEN", "")
    if not fd_token:
        raise SystemExit("FOOTBALL_DATA_TOKEN not set")
    req = urllib.request.Request(
        "https://api.football-data.org/v4/competitions/WC/matches?status=FINISHED",
        headers={"X-Auth-Token": fd_token})
    with urllib.request.urlopen(req, timeout=30) as r:
        fd = json.load(r)
    fd_matches = fd.get("matches", [])

    # Odds-API completed matches: (1) score fallback for fd FINISHED-but-unfilled
    # rows, AND (2) a source of EXTRA completed matches fd has not yet marked
    # FINISHED at all (fd lags minutes-hours; e.g. Ivory Coast-Ecuador) — so a
    # just-finished result still enters the refit. Keyed by canonical (home,away)
    # -> (hg, ag, date). Union of both feeds = always the latest COMPLETE set.
    odds_completed = {}
    key = os.environ.get("THE_ODDS_API_KEY", "").split(",")[0]
    if key:
        try:
            url = (f"https://api.the-odds-api.com/v4/sports/{args.sport}/scores/"
                   f"?daysFrom={min(args.days, 3)}&apiKey={key}")
            with urllib.request.urlopen(url, timeout=30) as r:
                for e in json.load(r):
                    if not e.get("completed") or not e.get("scores"):
                        continue
                    h0, a0 = e["home_team"], e["away_team"]
                    sc = {s["name"]: int(s["score"]) for s in e["scores"]}
                    if sc.get(h0) is not None and sc.get(a0) is not None:
                        odds_completed[(rev.get(h0.lower(), h0),
                                        rev.get(a0.lower(), a0))] = (
                            sc[h0], sc[a0], e.get("commence_time", "")[:10])
        except Exception:
            pass  # best-effort; football-data is the spine

    rows, skipped = {}, 0
    for m in fd_matches:
        h = rev.get(m["homeTeam"]["name"].lower(), m["homeTeam"]["name"])
        a = rev.get(m["awayTeam"]["name"].lower(), m["awayTeam"]["name"])
        ft = m.get("score", {}).get("fullTime", {})
        hg, ag = ft.get("home"), ft.get("away")
        if hg is None or ag is None:  # football-data not back-filled — fall back
            oc = odds_completed.get((h, a))
            if oc:
                hg, ag = oc[0], oc[1]
        if hg is None or ag is None:
            skipped += 1
            continue
        date = m["utcDate"][:10]
        neutral = 0 if h in HOSTS else 1
        rows[(date, h, a)] = [date, h, a, int(hg), int(ag), neutral,
                              args.importance]

    # union: add Odds-API-completed matches fd has not marked FINISHED yet
    added_via_odds = 0
    for (h, a), (hg, ag, date) in odds_completed.items():
        if any(r[1] == h and r[2] == a for r in rows.values()):
            continue  # already covered by football-data
        neutral = 0 if h in HOSTS else 1
        rows[(date or "", h, a)] = [date, h, a, int(hg), int(ag), neutral,
                                    args.importance]
        added_via_odds += 1

    wc = sorted(rows.values())
    wc_csv = os.path.join(HERE, "..", "runs", "wc2026_results.csv")
    with open(wc_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "home", "away", "home_goals", "away_goals",
                    "neutral", "importance"])
        w.writerows(wc)
    print(json.dumps({"completed_added": len(wc), "skipped_pending": skipped,
                      "added_via_odds_union": added_via_odds,
                      "wc_results_csv": wc_csv,
                      "matches": [f"{r[1]} {r[3]}-{r[4]} {r[2]}" for r in wc]},
                     indent=2, ensure_ascii=False))
    if not wc:
        print("no completed WC matches yet — models unchanged")
        return

    # build combined training CSV (base + WC) and refit DC
    combined = "/tmp/train_with_wc.csv"
    with open(combined, "w") as out:
        out.write(open(args.base).read())
        if not out.tell() or open(args.base).read().endswith("\n") is False:
            out.write("\n")
        for r in wc:
            out.write(",".join(str(x) for x in r) + "\n")
    py = sys.executable
    subprocess.run([py, os.path.join(HERE, "dixon_coles.py"), "fit",
                    "--matches", combined, "--halflife-days", str(args.halflife),
                    "--importance-pow", "1.0", "--out", args.dc_out], check=True)
    print(f"  DC refit -> {args.dc_out}")
    if args.elo_out and args.elo_base:
        elo_combined = "/tmp/elo_train_with_wc.csv"
        with open(elo_combined, "w") as out:
            out.write(open(args.elo_base).read())
            for r in wc:
                out.write(",".join(str(x) for x in r) + "\n")
        subprocess.run([py, os.path.join(HERE, "elo.py"), "fit",
                        "--matches", elo_combined, "--out", args.elo_out],
                       check=True)
        print(f"  Elo refit -> {args.elo_out}")


if __name__ == "__main__":
    main()

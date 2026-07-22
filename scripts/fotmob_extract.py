"""fotmob_extract.py — parse a FotMob TEAM-page __NEXT_DATA__ dump into a
player_ratings block (data_sources.md freeze schema).

Pipeline: browser_fetch.sh fetches the team page (real Chrome bypasses the
403s); this parses the embedded JSON — NO live API, NO fragile DOM scraping
beyond the one __NEXT_DATA__ blob. Extracts the squad (name/height/id/role,
height grounds aerial duels) and the team's per-category stat LEADERS
(goals, rating, xG, xA, chances created, big chances, long balls — the
fields key_duels / agent_benham actually use), without hitting 11 player
pages.

Caveats baked in: national-team season samples are tiny (values may be 0-2);
non-European players still thin; this is a HINT layer, agent3 still sets
data_coverage / low_confidence honestly.

CLI:
  scripts/browser_fetch.sh "https://www.fotmob.com/teams/6717/overview/switzerland" --out t.json
  python fotmob_extract.py --team-json t.json [--side away] [--team-name Switzerland]
"""
import argparse
import json

# category localizedTitleId -> our short key
WANT = {
    "rating_title": "rating", "goals_title": "goals",
    "expected_goals": "xg", "expected_goals_per_90": "xg_per90",
    "expected_assists": "xa", "chances_created": "chances_created",
    "big_chance_created_team_title": "big_chances",
    "goals_and_assists": "goals_assists",
    "accurate_long_balls_title": "long_balls",
}
AERIAL_CM = 188  # >= this height -> flag as aerial threat


def top3(cat):
    out = []
    for p in (cat.get("topThree") or [])[:3]:
        v = p.get("value", p.get("statValue"))
        out.append({"name": p.get("name"), "value": v})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--team-json", required=True)
    ap.add_argument("--side", choices=["home", "away"], default=None)
    ap.add_argument("--team-name", default=None)
    args = ap.parse_args()

    d = json.load(open(args.team_json))
    fb = d["props"]["pageProps"]["fallback"]
    key = next((k for k in fb if k.startswith("team-")), None)
    if not key:
        raise SystemExit("no team-* key in fallback — wrong page?")
    t = fb[key]

    # squad: name/height/id/role
    squad = []
    for grp in (t.get("squad", {}).get("squad") or []):
        role = grp.get("title")
        for m in (grp.get("members") or []):
            if role == "coach":
                continue
            squad.append({"name": m.get("name"), "id": m.get("id"),
                          "height": m.get("height"), "role": role})
    aerial = [p["name"] for p in squad
              if isinstance(p.get("height"), (int, float)) and p["height"] >= AERIAL_CM]

    # stat leaders
    leaders = {}
    for cat in (t.get("stats", {}).get("players") or []):
        tid = cat.get("localizedTitleId") or cat.get("name")
        if tid in WANT and cat.get("topThree"):
            leaders[WANT[tid]] = top3(cat)

    # key players = union of top-1 in rating / xg / chances_created
    kp_names = []
    for k in ("rating", "xg", "chances_created", "goals"):
        if leaders.get(k):
            n = leaders[k][0]["name"]
            if n and n not in kp_names:
                kp_names.append(n)
    key_players = []
    for n in kp_names[:5]:
        notes = [f"{k}={leaders[k][0]['value']}" for k in leaders
                 if leaders[k] and leaders[k][0]["name"] == n]
        key_players.append({"name": n, "note": "; ".join(notes)})

    block = {
        "source": "FotMob (team page __NEXT_DATA__)",
        "fotmob_team_key": key,
        "squad_size": len(squad),
        "tallest": sorted([p for p in squad if isinstance(p.get("height"),
                          (int, float))], key=lambda p: -p["height"])[:4],
        "aerial_threats": aerial,
        "stat_leaders": leaders,
        "key_players": key_players,
        "caveat": ("national-team season samples are small (values may be "
                   "0-2); HINT layer — agent3 still sets data_coverage honestly"),
    }
    out = {(args.team_name or args.side or "team"): block}
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

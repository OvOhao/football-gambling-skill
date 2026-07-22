"""fifa_fetch.py — official FIFA team & player statistics for the 2026 World Cup,
the data the tactical layer (agent3) needs in the knockouts (possession, xG,
shots, conversion, defending, distribution, goalkeeping; player goals/assists/
shots etc.) — the numbers behind fifa.com/.../statistics/team-statistics.

Source: FIFA's gameDay backend (gameday-prod.fifa.mangodev.co.uk). Access:
  1. GET a short-lived bearer token from cxm-api.fifa.com (no auth).
  2. GET "stories" (one stat leaderboard per metric) with Authorization: Bearer.
Each story's actors[] carry, in their `tags`, the FULL stat bundle for every
entity (team or player) — so ONE story per category yields all teams' profiles.
Public read-only data; polite (token cached, sleeps, 429 backoff). No scraping
of HTML, no circumventing controls.

CLI:
  python fifa_fetch.py teams [--out runs/fifa_team_stats.json]
  python fifa_fetch.py players [--team Brazil] [--out runs/fifa_player_stats.json]
  python fifa_fetch.py show --team Brazil          # quick per-team profile
"""
import argparse
import json
import os
import time
import urllib.parse
import urllib.request

SEASON = "285023"  # FIFA World Cup 2026
TOKEN_URL = "https://cxm-api.fifa.com/fifaplusweb/api/external/gameDay/token"
STORIES = "https://gameday-prod.fifa.mangodev.co.uk/1-0/stories"
# stat categories (gct_* = game-classification tag); each carries its own stat tags
CATEGORIES = ["gct_attack", "gct_defending", "gct_distribution",
              "gct_goalkeeping", "gct_general"]
TOKCACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "..", "runs", ".fifa_token.json")
UA = "Mozilla/5.0"


def _get(url, hdr=None, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=hdr or {
                "User-Agent": UA, "Accept": "application/json"})
            return json.load(urllib.request.urlopen(req, timeout=30))
        except urllib.error.HTTPError as e:
            if e.code == 429 and i < tries - 1:
                time.sleep(3 * (i + 1))           # polite backoff
                continue
            if i == tries - 1:
                raise
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2)


def token():
    if os.path.exists(TOKCACHE):
        c = json.load(open(TOKCACHE))
        if c.get("exp", 0) > time.time() + 120:
            return c["token"]
    t = _get(TOKEN_URL)["token"]
    # JWT exp is in the payload; cheap parse, fall back to 20-min ttl
    try:
        import base64
        pl = t.split(".")[1]
        pl += "=" * (-len(pl) % 4)
        exp = json.loads(base64.urlsafe_b64decode(pl)).get("exp", 0)
    except Exception:
        exp = time.time() + 1200
    json.dump({"token": t, "exp": exp}, open(TOKCACHE, "w"))
    return t


def _story(cat, tok, limit=25):
    """Fetch stories for a category — each actor carries the FULL stat tag
    bundle for its entity, so a few stories cover all teams AND all players
    (team and player leaderboards are separate story docs in the category)."""
    q = (f"(and resourceStatus==`urn:gd:resourceStatus:active` "
         f"_externalId~`urn:gd:story:classification:{cat}:competitionId:"
         f"{SEASON}:(.*):rank_asc:page:1$`)")
    url = STORIES + "?" + urllib.parse.urlencode({"query": q, "skip": 0,
                                                  "limit": limit})
    d = _get(url, {"Authorization": f"Bearer {tok}", "Accept": "application/json",
                   "User-Agent": UA})
    return (d or {}).get("items", [])


def _parse_actor(a):
    tags = {t["name"]: t["value"] for t in a.get("tags", [])}
    P = "urn:gd:tag:football:stats:"
    stats = {k[len(P):]: v for k, v in tags.items() if k.startswith(P)}
    name = (a.get("name") or {}).get("eng") or \
        tags.get("urn:gd:tag:story:team:name:eng") or \
        tags.get("urn:gd:tag:story:player:name:eng")
    return {
        "id": (a.get("key") or {}).get("_externalId"),
        "name": name,
        "abbr": tags.get("urn:gd:tag:story:team:abbreviation"),
        "team": tags.get("urn:gd:tag:story:player:team:name:eng"),
        "stats": stats,
    }


def collect(kind, tok, want_team=None):
    """Merge stat tags across all categories into {entity: {name, stats{}}}."""
    out = {}
    for cat in CATEGORIES:
        try:
            items = _story(cat, tok, limit=(1 if kind == "team" else 25))
        except Exception as e:
            print(f"  (skip {cat}: {str(e)[:60]})")
            continue
        # find a story whose actors are of the requested keyType
        for st in items:
            for a in st.get("actors", []):
                if (a.get("key") or {}).get("keyType") != kind:
                    continue
                rec = _parse_actor(a)
                if not rec["id"]:
                    continue
                e = out.setdefault(rec["id"], {"name": rec["name"],
                                               "abbr": rec["abbr"],
                                               "team": rec["team"], "stats": {}})
                e["stats"].update(rec["stats"])
                if rec["name"]:
                    e["name"] = rec["name"]
        time.sleep(1.2)                            # polite between categories
    return out


# curated tactical metrics: (tag, label, higher_is_better)
TACTICAL = [
    ("possession", "possession %", True),
    ("xg", "xG (for)", True),
    ("goals", "goals", True),
    ("attempt_at_goal", "shots", True),
    ("attempt_at_goal_on_target", "shots on target", True),
    ("attempt_at_goal_conversion_rate", "conversion %", True),
    ("attempt_at_goal_inside_the_penalty_area", "shots in box", True),
    ("headed_attempt_at_goal", "headed shots", True),
    ("crosses", "crosses", True),
    ("crossing_accuracy_rate", "cross accuracy %", True),
    ("corners", "corners", True),
    ("defensive_pressures_applied", "defensive pressures", True),
    ("forced_turnovers", "forced turnovers", True),
    ("ball_recovery_time", "ball-recovery time (s, lower=press)", False),
    ("clean_sheets", "clean sheets", True),
    ("goalkeeper_save_percentage", "GK save %", True),
]


def _rank(data, tag, value, higher):
    vals = [e["stats"].get(tag) for e in data.values()
            if isinstance(e["stats"].get(tag), (int, float))]
    if value is None or not vals:
        return None
    vals.sort(reverse=higher)
    return vals.index(value) + 1 if value in vals else None


def matchup(data, home, away):
    def find(nm):
        for e in data.values():
            if (e["name"] or "").lower() == nm.lower():
                return e
        for e in data.values():
            if nm.lower() in (e["name"] or "").lower():
                return e
        return None
    h, a = find(home), find(away)
    if not h or not a:
        print(f"team not found (home={bool(h)} away={bool(a)}); run `teams` first")
        return
    n = len(data)
    print(f"FIFA OFFICIAL STATS — {h['name']} vs {a['name']} "
          f"(value [rank/{n}], tournament so far)")
    print(f"  {'metric':<38}{h['name'][:12]:>16}{a['name'][:12]:>16}")
    for tag, label, hib in TACTICAL:
        hv, av = h["stats"].get(tag), a["stats"].get(tag)
        if hv is None and av is None:
            continue
        hr, ar = _rank(data, tag, hv, hib), _rank(data, tag, av, hib)
        hs = f"{hv} [{hr}]" if hv is not None else "-"
        as_ = f"{av} [{ar}]" if av is not None else "-"
        print(f"  {label:<38}{hs:>16}{as_:>16}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("teams", "players", "show"):
        p = sub.add_parser(c)
        p.add_argument("--team", default=None)
        p.add_argument("--out", default=None)
    m = sub.add_parser("matchup")
    m.add_argument("--home", required=True)
    m.add_argument("--away", required=True)
    m.add_argument("--stats", default="runs/fifa_team_stats.json")
    args = ap.parse_args()

    if args.cmd == "matchup":
        if not os.path.exists(args.stats):
            print(f"{args.stats} missing — run `fifa_fetch.py teams` first")
            return
        matchup(json.load(open(args.stats)), args.home, args.away)
        return

    tok = token()

    if args.cmd in ("teams", "show"):
        data = collect("team", tok)
        if args.cmd == "show" or args.team:
            tgt = (args.team or "").lower()
            for e in data.values():
                if not tgt or tgt in (e["name"] or "").lower():
                    print(json.dumps(e, ensure_ascii=False, indent=1))
            return
        out = args.out or "runs/fifa_team_stats.json"
        json.dump(data, open(out, "w"), ensure_ascii=False, indent=1)
        print(json.dumps({"ok": True, "teams": len(data), "out": out,
                          "sample_metrics": sorted(next(iter(data.values()))["stats"])[:20]}))
        return

    if args.cmd == "players":
        data = collect("player", tok, args.team)
        if args.team:
            tgt = args.team.lower()
            data = {k: v for k, v in data.items()
                    if tgt in (v.get("team") or "").lower()}
        out = args.out or "runs/fifa_player_stats.json"
        json.dump(data, open(out, "w"), ensure_ascii=False, indent=1)
        print(json.dumps({"ok": True, "players": len(data), "out": out}))


if __name__ == "__main__":
    main()

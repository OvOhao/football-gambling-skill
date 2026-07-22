"""build_group_state.py — LIVE data layer for the qualification strategist.

Builds the group-state JSON that qualification_sim.py and bracket_sim.py consume,
pulling EVERYTHING fresh on every run so the simulation is never stale:

  * group composition, current standings (played / points / gf / ga) and the
    list of remaining fixtures come LIVE from football-data.org
    /competitions/WC/matches — status FINISHED -> folded into standings;
    TIMED / SCHEDULED / IN_PLAY -> remaining;
  * each remaining fixture's 1X2 probs + Poisson lambdas are computed on the
    spot from the REFIT Dixon-Coles params passed via --params, i.e. whatever
    the latest in-tournament refit is (run update_wc_training.py first) — never
    a frozen, hand-typed number.

Nothing about standings or fixtures is hardcoded. Team names are mapped
feed -> canonical via assets/team_aliases.json; any name the DC model does not
know is reported in `warnings`, never silently defaulted. Host advantage
(gamma) is applied only when the nominal home team is an actual host nation
(United States / Mexico / Canada) — every other WC match is neutral.

Output (default, --out): qualification_sim.py native shape
  {"meta": {...}, "groups": {"A": {"standings":[...], "remaining":[...]}, ...}}
With --target "Germany": ALSO writes the bracket_sim.py single-group state for
that team's group (auto-detected) to --bracket-out (default
bracket_state_<team>.json) and prints its path.

CLI:
  FOOTBALL_DATA_TOKEN=... python build_group_state.py \
      --params ~/worldcup/dc_params.json --out group_state.json \
      [--target Germany] [--bracket-out b.json] [--token TOK]
"""
import argparse
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dixon_coles as dc  # noqa: E402  (predict + raw params loader)

HOSTS = {"United States", "Mexico", "Canada"}
WC_MATCHES_URL = "https://api.football-data.org/v4/competitions/WC/matches"


def reverse_aliases():
    a = json.load(open(os.path.join(HERE, "..", "assets",
                                    "team_aliases.json")))["aliases"]
    rev = {}
    for canon, variants in a.items():
        rev[canon.lower()] = canon
        for v in variants:
            rev[v.lower()] = canon
    return rev


def fetch_matches(token):
    req = urllib.request.Request(WC_MATCHES_URL,
                                 headers={"X-Auth-Token": token})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if not data.get("matches"):
        raise SystemExit(f"football-data returned no matches: "
                         f"{data.get('message') or data}")
    return data["matches"]


def fetch_odds_score_fallback(rev, sport, days=3):
    """Best-effort score fallback from The Odds API /scores, keyed by canonical
    (home, away). football-data occasionally marks a match FINISHED before it
    back-fills the score (e.g. Canada-Bosnia); this fills that gap so a group's
    standings are never silently a game short. daysFrom is capped at 3 by the
    API — fine, since this only ever patches very recent FINISHED matches.
    Returns {} on any error (the football-data feed remains the spine)."""
    key = os.environ.get("THE_ODDS_API_KEY", "").split(",")[0]
    if not key:
        return {}
    url = (f"https://api.the-odds-api.com/v4/sports/{sport}/scores/"
           f"?daysFrom={min(days, 3)}&apiKey={key}")
    out = {}
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            for e in json.load(r):
                if not e.get("completed") or not e.get("scores"):
                    continue
                h0, a0 = e["home_team"], e["away_team"]
                sc = {s["name"]: s["score"] for s in e["scores"]}
                if sc.get(h0) is not None and sc.get(a0) is not None:
                    out[(rev.get(h0.lower(), h0), rev.get(a0.lower(), a0))] = (
                        int(sc[h0]), int(sc[a0]))
    except Exception:
        return {}
    return out


def group_letter(m):
    g = m.get("group") or ""
    return g.split("_")[-1] if g else None  # 'GROUP_E' -> 'E'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", required=True, help="REFIT dc_params.json")
    ap.add_argument("--out", default=None, help="group_state.json (qualification_sim)")
    ap.add_argument("--target", default=None, help="team -> also emit bracket_sim state")
    ap.add_argument("--bracket-out", default=None)
    ap.add_argument("--token", default=None)
    ap.add_argument("--sport", default="soccer_fifa_world_cup")  # unused; parity
    args = ap.parse_args()

    token = args.token or os.environ.get("FOOTBALL_DATA_TOKEN", "")
    if not token:
        raise SystemExit("FOOTBALL_DATA_TOKEN not set (pass --token)")
    params = json.load(open(os.path.expanduser(args.params)))
    rev = reverse_aliases()
    warnings = []

    def canon(name):
        c = rev.get(name.lower(), name)
        if c not in params["attack"]:
            warnings.append(f"team '{name}' (-> '{c}') not in DC params — "
                            "fixture skipped, NOT defaulted")
            return None
        return c

    matches = fetch_matches(token)
    gs = [m for m in matches if m.get("stage") == "GROUP_STAGE"]
    score_fallback = fetch_odds_score_fallback(rev, args.sport)

    # group -> {team -> standing row} and remaining fixture list
    groups = {}
    for m in gs:
        gl = group_letter(m)
        if not gl:
            continue
        h = canon(m["homeTeam"]["name"])
        a = canon(m["awayTeam"]["name"])
        if h is None or a is None:
            continue
        g = groups.setdefault(gl, {"st": {}, "remaining": []})
        for t in (h, a):
            g["st"].setdefault(t, {"team": t, "played": 0, "points": 0,
                                   "gf": 0, "ga": 0})
        if m["status"] == "FINISHED":
            ft = m.get("score", {}).get("fullTime", {})
            hg, ag = ft.get("home"), ft.get("away")
            if hg is None or ag is None:  # not back-filled — try Odds API
                hg, ag = score_fallback.get((h, a), (None, None))
            if hg is None or ag is None:
                warnings.append(f"{h} vs {a} FINISHED but no score "
                                "(football-data unfilled + no Odds fallback) "
                                "— skipped")
                continue
            g["st"][h]["played"] += 1
            g["st"][a]["played"] += 1
            g["st"][h]["gf"] += hg
            g["st"][h]["ga"] += ag
            g["st"][a]["gf"] += ag
            g["st"][a]["ga"] += hg
            if hg > ag:
                g["st"][h]["points"] += 3
            elif ag > hg:
                g["st"][a]["points"] += 3
            else:
                g["st"][h]["points"] += 1
                g["st"][a]["points"] += 1
        else:  # TIMED / SCHEDULED / IN_PLAY -> remaining, predict from refit DC
            try:
                pr = dc.predict(params, h, a, neutral=True, hosts=(h in HOSTS))
            except SystemExit as e:
                warnings.append(f"predict failed {h} vs {a}: {e}")
                continue
            g["remaining"].append({
                "home": h, "away": a,
                "probs": pr["probs_1x2"],
                "lambda_home": pr["lambda_home"],
                "lambda_away": pr["lambda_away"],
                "utcDate": m.get("utcDate"),
                "hosts": h in HOSTS,
            })

    for gl, g in groups.items():
        if len(g["st"]) != 4:
            warnings.append(f"group {gl} has {len(g['st'])} teams (expected 4)")

    out_groups = {gl: {"standings": sorted(
        g["st"].values(),
        key=lambda r: (r["points"], r["gf"] - r["ga"], r["gf"]), reverse=True),
        "remaining": g["remaining"]}
        for gl, g in sorted(groups.items())}

    n_fin = sum(1 for m in gs if m["status"] == "FINISHED")
    n_rem = sum(len(g["remaining"]) for g in out_groups.values())
    state = {
        "meta": {
            "source": "football-data.org /competitions/WC/matches (LIVE)",
            "dc_params": os.path.expanduser(args.params),
            "dc_fitted_at": params.get("fitted_at"),
            "dc_n_matches": params.get("n_matches"),
            "group_stage_finished": n_fin,
            "remaining_fixtures_modelled": n_rem,
            "note": ("standings + fixtures are LIVE; remaining probs/lambdas "
                     "come from the refit DC above — re-run after each result"),
        },
        "groups": out_groups,
        "warnings": warnings,
    }

    out_path = args.out
    if out_path:
        json.dump(state, open(out_path, "w"), indent=2, ensure_ascii=False)
    else:
        print(json.dumps(state, indent=2, ensure_ascii=False))

    if args.target:
        tgt = rev.get(args.target.lower(), args.target)
        grp = next((gl for gl, g in out_groups.items()
                    if any(s["team"] == tgt for s in g["standings"])), None)
        if not grp:
            raise SystemExit(f"target '{tgt}' not found in any group")
        bracket = {
            "target": {"group": grp, "team": tgt},
            "group": out_groups[grp],
            "meta": state["meta"],
        }
        bpath = args.bracket_out or os.path.join(
            os.getcwd(), f"bracket_state_{tgt.replace(' ', '_')}.json")
        json.dump(bracket, open(bpath, "w"), indent=2, ensure_ascii=False)
        print(f"bracket_sim state ({tgt}, Group {grp}) -> {bpath}")

    if out_path:
        print(f"group_state -> {out_path}  "
              f"(finished {n_fin}, remaining modelled {n_rem}, "
              f"warnings {len(warnings)})")
    for w in warnings:
        print("  WARN:", w, file=sys.stderr)


if __name__ == "__main__":
    main()

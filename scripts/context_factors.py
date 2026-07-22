"""context_factors.py — cheap, schedule-derived edges often left on the table.

Computes rest-day differential, travel distance since last match, and venue
altitude effects. All inputs come from the fixture schedule + venues.json,
so this costs no external data. Outputs bounded log-lambda nudges that
agent1 may pass to dixon_coles (combined with all other adjustments under
the global +/-0.3 cap), plus human-readable notes for agent2/agent3.

These matter at a World Cup specifically: congested calendar, continental
travel across US/CAN/MEX, and Mexico City / Guadalajara altitude. Travel uses
the team's home city (assets/team_home_coords.json) as the departure point
when no explicit --venue-last is given, so the arrival leg is counted. The
altitude term is a bounded penalty on each side NOT flagged acclimatised
(host nation / altitude home are exempt via --home/away-acclimatized).

CLI:
  python context_factors.py \
    --home Mexico --away "South Africa" --home-acclimatized \
    --home-last-utc 2026-06-05T02:00 --away-last-utc 2026-05-29T17:00 \
    --venue-id mexico_city --kickoff-utc 2026-06-11T19:00
"""
import argparse
import json
import math
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
VENUES = {v["id"]: v for v in json.load(
    open(os.path.join(HERE, "..", "assets", "venues.json")))["venues"]}
try:
    TEAM_HOME = {k: v for k, v in json.load(
        open(os.path.join(HERE, "..", "assets",
                          "team_home_coords.json"))).items()
        if not k.startswith("_")}
except (FileNotFoundError, ValueError):
    TEAM_HOME = {}


def haversine_km(a, b):
    R = 6371.0
    dlat = math.radians(b["lat"] - a["lat"])
    dlon = math.radians(b["lon"] - a["lon"])
    x = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(a["lat"])) * math.cos(math.radians(b["lat"]))
         * math.sin(dlon / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(x))


def rest_days(last_utc, kickoff_utc):
    d0 = datetime.fromisoformat(last_utc)
    d1 = datetime.fromisoformat(kickoff_utc)
    return (d1 - d0).total_seconds() / 86400.0


def evaluate(args):
    v = VENUES[args.venue_id]
    notes = []
    # rest differential
    rd_home = rest_days(args.home_last_utc, args.kickoff_utc) \
        if args.home_last_utc else None
    rd_away = rest_days(args.away_last_utc, args.kickoff_utc) \
        if args.away_last_utc else None
    home_adj = away_adj = 0.0
    if rd_home is not None and rd_away is not None:
        diff = rd_home - rd_away  # positive => home better rested
        # ~0.02 log-lambda per extra rest day, capped at 0.06
        nudge = max(-0.06, min(0.06, 0.02 * diff))
        home_adj += nudge
        away_adj -= nudge
        if abs(diff) >= 1:
            notes.append(f"rest differential {diff:+.1f} days "
                         f"({'home' if diff > 0 else 'away'} fresher)")
    # travel since last match — departure point is an explicit WC venue-last
    # if given, else the team's home city (assets/team_home_coords.json), so
    # the pre-tournament arrival leg actually gets counted (the common case).
    travel = {}
    for side, team, vl in (("home", args.home, args.home_venue_last),
                           ("away", args.away, args.away_venue_last)):
        dep = VENUES[vl] if (vl and vl in VENUES) else TEAM_HOME.get(team)
        if dep is not None:
            km = haversine_km(dep, v)
            travel[side] = round(km)
            if km >= 2500:
                notes.append(f"{side} long travel {round(km)}km since last match")
    if "home" in travel and "away" in travel:
        # only the *relative* extra travel matters; ~0.01 per 1000km gap, cap 0.04
        gap = (travel["away"] - travel["home"]) / 1000.0
        nudge = max(-0.04, min(0.04, 0.01 * gap))
        home_adj += nudge
        away_adj -= nudge
    # altitude — bounded penalty on each UN-acclimatised side (a sea-level team
    # arriving at depth loses late-game stamina). For a non-host away side this
    # does NOT double-count home advantage (--hosts is a separate channel), so
    # it legitimately enters lambda. Exempt a side with --home/away-acclimatized
    # (host nation, or a team whose home/last match is itself at altitude).
    alt_note = None
    if v["altitude_m"] >= 1500:
        alt_pen = 0.05 if v["altitude_m"] >= 2000 else 0.03
        alt_note = (f"altitude {v['altitude_m']}m: stamina + ball flight; "
                    "suppresses late-game tempo")
        notes.append(alt_note)
        if not args.home_acclimatized:
            home_adj -= alt_pen
            notes.append(f"home not acclimatised to {v['altitude_m']}m "
                         f"-> -{alt_pen} lambda")
        if not args.away_acclimatized:
            away_adj -= alt_pen
            notes.append(f"away not acclimatised to {v['altitude_m']}m "
                         f"-> -{alt_pen} lambda")
    return {
        "rest_days": {"home": rd_home, "away": rd_away},
        "travel_km": travel,
        "altitude_m": v["altitude_m"],
        "altitude_note": alt_note,
        "suggested_lambda_adj": {
            "home": round(max(-0.1, min(0.1, home_adj)), 4),
            "away": round(max(-0.1, min(0.1, away_adj)), 4)},
        "notes": notes,
        "caps": "context adj clipped to +/-0.1 per side; agent1 folds this "
                "into the global +/-0.3 limit alongside lineup/tactics/weather",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    ap.add_argument("--away", required=True)
    ap.add_argument("--venue-id", required=True)
    ap.add_argument("--kickoff-utc", required=True)
    ap.add_argument("--home-last-utc", default=None)
    ap.add_argument("--away-last-utc", default=None)
    ap.add_argument("--home-venue-last", default=None)
    ap.add_argument("--away-venue-last", default=None)
    ap.add_argument("--home-acclimatized", action="store_true",
                    help="home side acclimatised to altitude (host / altitude home)")
    ap.add_argument("--away-acclimatized", action="store_true",
                    help="away side acclimatised to altitude")
    args = ap.parse_args()
    print(json.dumps(evaluate(args), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

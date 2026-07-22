"""snapshot.py — build ONE frozen, timestamped data bundle per fixture.

Every agent in the pipeline MUST consume the same bundle file. No agent may
fetch live data after the bundle is written (news text gathered by Claude
via web tools should be written INTO the bundle before agents run,
following the news schema in references/agents.md).

Sources (all optional; missing sources are recorded, never silently skipped):
  the_odds_api      odds snapshot (THE_ODDS_API_KEY; comma-separate several
                    keys for quota rotation). Produces a normalised
                    market_snapshot with shin fair probabilities.
  api_football      OPTIONAL paid source (API_FOOTBALL_KEY): lineups,
                    injuries, standings for league=1&season=2026.
  football_data_org standings / fixture status (FOOTBALL_DATA_TOKEN)
  balldontlie       World Cup standings/odds (BALLDONTLIE_KEY) — verify
                    coverage on first run
  open_meteo        hourly weather at venue coordinates (no key)

Usage:
  python snapshot.py --fixture-id WC26_0042 --home "Brazil" --away "Morocco" \
      --venue-id miami --kickoff-utc 2026-06-13T19:00:00 \
      --out snapshots/ [--mock] [--extra-json news.json] \
      [--odds-regions eu,uk,au] [--odds-markets h2h,totals] \
      [--sport-key soccer_fifa_world_cup] \
      [--preferred-books pinnacle,betfair_ex_eu,betfair_ex_uk,bet365]
"""
import argparse
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from odds_utils import devig_shin, overround  # noqa: E402

VENUES = json.load(open(os.path.join(HERE, "..", "assets", "venues.json")))
MATCH_WINDOW_H = 12


def _get(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def venue(venue_id):
    for v in VENUES["venues"]:
        if v["id"] == venue_id:
            return v
    raise SystemExit(f"unknown venue_id '{venue_id}' — see assets/venues.json")


# ---------- team-name matching (normalised, exact against alias set) ----------
def norm_name(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return re.sub(r"\s+", " ", s)


def _alias_map():
    try:
        return json.load(open(os.path.join(
            HERE, "..", "assets", "team_aliases.json")))["aliases"]
    except Exception:  # noqa: BLE001
        return {}


def _team_match(query_name, api_name):
    amap = _alias_map()
    qset = {norm_name(query_name)} | {norm_name(a)
                                      for a in amap.get(query_name, [])}
    return norm_name(api_name) in qset


# ----------------------------- The Odds API -----------------------------
def fetch_odds(home, away, kickoff_utc, regions, markets, sport_key):
    keys = [k for k in os.environ.get("THE_ODDS_API_KEY", "").split(",") if k]
    if not keys:
        return {"status": "skipped", "reason": "THE_ODDS_API_KEY not set"}
    try:
        ko = datetime.fromisoformat(kickoff_utc).replace(tzinfo=timezone.utc)
    except ValueError:
        return {"status": "error", "reason": f"bad kickoff_utc {kickoff_utc}"}
    last_err = None
    for key in keys:  # rotate through backup keys on quota errors
        url = (f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds"
               f"?regions={regions}&markets={markets}&oddsFormat=decimal"
               f"&apiKey={key}")
        try:
            data = _get(url)
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
            continue
        match, swapped, best_dt = [], False, None
        for e in data:
            h, a = e.get("home_team", ""), e.get("away_team", "")
            names_ok = sw = False
            if _team_match(home, h) and _team_match(away, a):
                names_ok = True
            elif _team_match(home, a) and _team_match(away, h):
                names_ok, sw = True, True
            if not names_ok:
                continue
            try:
                ct = datetime.fromisoformat(
                    e.get("commence_time", "").replace("Z", "+00:00"))
            except ValueError:
                continue
            delta_h = abs((ct - ko).total_seconds()) / 3600
            if delta_h <= MATCH_WINDOW_H:
                match.append(e)
                swapped = sw
                best_dt = round(delta_h * 60)
        out = {"status": "ok", "events": match, "matched": bool(match),
               "orientation_swapped": swapped,
               "time_delta_minutes": best_dt,
               "match_confidence": ("high" if match and best_dt is not None
                                    and best_dt <= 120 else
                                    ("medium" if match else None)),
               "fetched_events_total": len(data)}
        if not match:
            out["all_fixture_names"] = [
                f"{e.get('home_team')} vs {e.get('away_team')} "
                f"@ {e.get('commence_time')}" for e in data][:30]
        return out
    return {"status": "error", "reason": last_err}


def build_market_snapshot(odds_result, home, away, preferred_books):
    """Normalised reference-book view so agents never parse raw schema."""
    if not odds_result.get("matched"):
        return None
    ev = odds_result["events"][0]
    books = {bk["key"]: bk for bk in ev.get("bookmakers", [])}
    ref = next((b for b in preferred_books if b in books), None) \
        or next(iter(books), None)
    if ref is None:
        return None
    snap = {"source": "the_odds_api", "reference_book": ref,
            "available_books": sorted(books),
            "last_update": books[ref].get("last_update")}
    for mk in books[ref].get("markets", []):
        if mk["key"] == "h2h":
            prices = {}
            for o in mk.get("outcomes", []):
                if _team_match(home, o["name"]):
                    prices["home"] = {"name": o["name"], "price": o["price"]}
                elif _team_match(away, o["name"]):
                    prices["away"] = {"name": o["name"], "price": o["price"]}
                else:
                    prices["draw"] = {"name": o["name"], "price": o["price"]}
            if len(prices) == 3:
                odds = [prices["home"]["price"], prices["draw"]["price"],
                        prices["away"]["price"]]
                fair = devig_shin(odds)
                snap["h2h"] = prices
                snap["overround"] = round(overround(odds), 5)
                snap["fair_probs_shin"] = {
                    "home": round(fair[0], 4), "draw": round(fair[1], 4),
                    "away": round(fair[2], 4)}
        elif mk["key"] == "totals":
            lines = {}
            for o in mk.get("outcomes", []):
                pt = str(o.get("point"))
                lines.setdefault(pt, {})[o["name"].lower()] = o["price"]
            snap["totals"] = lines
    return snap


# ------------------------ optional: API-Football ------------------------
def fetch_api_football(home, away, kickoff_utc):
    """Activates only when API_FOOTBALL_KEY is set (paid plans cover 2026).
    Free plans do NOT include the current season — absence is normal."""
    key = os.environ.get("API_FOOTBALL_KEY")
    if not key:
        return {"status": "skipped",
                "reason": "API_FOOTBALL_KEY not set (optional paid source)"}
    H = {"x-apisports-key": key}
    base = "https://v3.football.api-sports.io"
    day = kickoff_utc[:10]
    out = {"status": "ok"}
    try:
        fx = _get(f"{base}/fixtures?league=1&season=2026&date={day}",
                  headers=H)
        target = None
        for f in fx.get("response", []):
            th = f["teams"]["home"]["name"]
            ta = f["teams"]["away"]["name"]
            if (_team_match(home, th) and _team_match(away, ta)) or \
               (_team_match(home, ta) and _team_match(away, th)):
                target = f
                break
        if not target:
            return {"status": "ok", "matched": False,
                    "fixtures_on_day": len(fx.get("response", []))}
        fid = target["fixture"]["id"]
        out.update({"matched": True, "fixture_id": fid})
        for name, path in [("lineups", f"/fixtures/lineups?fixture={fid}"),
                           ("injuries", f"/injuries?fixture={fid}"),
                           ("standings", "/standings?league=1&season=2026")]:
            try:
                out[name] = _get(base + path, headers=H).get("response")
            except Exception as e:  # noqa: BLE001
                out[name] = {"error": str(e)}
        return out
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "reason": str(e)}


# ----------------------------- other sources -----------------------------
def fetch_standings_fdo():
    token = os.environ.get("FOOTBALL_DATA_TOKEN")
    if not token:
        return {"status": "skipped", "reason": "FOOTBALL_DATA_TOKEN not set"}
    try:
        data = _get("https://api.football-data.org/v4/competitions/WC/standings",
                    headers={"X-Auth-Token": token})
        return {"status": "ok", "standings": data.get("standings", [])}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "reason": str(e)}


def fetch_balldontlie():
    key = os.environ.get("BALLDONTLIE_KEY")
    if not key:
        return {"status": "skipped", "reason": "BALLDONTLIE_KEY not set"}
    out = {"status": "ok"}
    base = "https://api.balldontlie.io/fifa/worldcup/v1"
    for name, path in [("standings", "/standings"), ("odds", "/odds")]:
        try:
            out[name] = _get(base + path, headers={"Authorization": key})
        except Exception as e:  # noqa: BLE001
            out[name] = {"error": str(e)}
    return out


def fetch_weather(v, kickoff_utc):
    day = kickoff_utc[:10]
    url = ("https://api.open-meteo.com/v1/forecast?"
           + urllib.parse.urlencode({
               "latitude": v["lat"], "longitude": v["lon"],
               "hourly": ("temperature_2m,relative_humidity_2m,precipitation,"
                          "precipitation_probability,wind_speed_10m,"
                          "wind_gusts_10m,cloud_cover"),
               "start_date": day, "end_date": day, "timezone": "UTC"}))
    try:
        data = _get(url)
        hours = data["hourly"]["time"]
        target = kickoff_utc[:13]
        hits = [k for k, t in enumerate(hours) if t.startswith(target)]
        if not hits:
            return {"status": "error",
                    "reason": "kickoff hour not in Open-Meteo response",
                    "target_hour": target,
                    "available_first": hours[0] if hours else None,
                    "available_last": hours[-1] if hours else None}
        i = hits[0]
        w = {k: data["hourly"][k][i] for k in data["hourly"] if k != "time"}
        now = datetime.now(timezone.utc)
        ko = datetime.fromisoformat(kickoff_utc).replace(tzinfo=timezone.utc)
        return {"status": "ok", "at_kickoff_utc": hours[i], "values": w,
                "forecast_horizon_hours": round(
                    (ko - now).total_seconds() / 3600, 1),
                "impact": weather_impact(w, v)}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "reason": str(e)}


def weather_impact(w, v):
    """0-10 heuristic; scaled by venue roof exposure. Feed to agent2/agent3
    as a flag, and to dixon_coles via small lambda adjustments if extreme."""
    score, notes = 0.0, []
    t = w.get("temperature_2m", 20)
    h = w.get("relative_humidity_2m", 50)
    wind = w.get("wind_speed_10m", 0)
    rain_p = w.get("precipitation_probability", 0)
    if t >= 32:
        score += 3
        notes.append("extreme heat: stamina/pressing drop, slower tempo")
    elif t >= 28:
        score += 1.5
        notes.append("high heat")
    if t >= 27 and h >= 65:
        score += 2
        notes.append("heat+humidity: hydration breaks likely")
    if wind >= 30:
        score += 2
        notes.append("strong wind: long balls/set pieces affected")
    if rain_p >= 60:
        score += 1.5
        notes.append("likely rain: surface speed, error rate up")
    if v["altitude_m"] >= 1500:
        score += 1.5
        notes.append(f"altitude {v['altitude_m']}m: ball flight + stamina")
    score *= v["weather_relevance"]
    out = {"score_0_10": round(min(score, 10), 1),
           "venue_roof": v["roof"],
           "weather_relevance": v["weather_relevance"],
           "notes": notes}
    if v["roof"] == "retractable":
        out["roof_status"] = "unknown"
        out["notes"].append("retractable roof: closed-roof would nullify "
                            "weather — verify on matchday news")
    return out


def mock_bundle(home, away, preferred_books):
    odds = {"status": "ok", "matched": True, "orientation_swapped": False,
            "time_delta_minutes": 0, "match_confidence": "high",
            "events": [{
                "home_team": home, "away_team": away,
                "commence_time": "2026-06-13T19:00:00Z",
                "bookmakers": [{"key": "pinnacle", "last_update": "mock",
                                "markets": [
                    {"key": "h2h", "outcomes": [
                        {"name": home, "price": 1.95},
                        {"name": "Draw", "price": 3.50},
                        {"name": away, "price": 4.20}]},
                    {"key": "totals", "outcomes": [
                        {"name": "Over", "point": 2.5, "price": 1.91},
                        {"name": "Under", "point": 2.5, "price": 1.95}]},
                ]}]}]}
    return {"the_odds_api": odds,
            "market_snapshot": build_market_snapshot(
                odds, home, away, preferred_books),
            "api_football": {"status": "mock"},
            "football_data_org": {"status": "mock"},
            "balldontlie": {"status": "mock"}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture-id", required=True)
    ap.add_argument("--home", required=True)
    ap.add_argument("--away", required=True)
    ap.add_argument("--venue-id", required=True)
    ap.add_argument("--kickoff-utc", required=True,
                    help="e.g. 2026-06-13T19:00:00")
    ap.add_argument("--out", default="snapshots")
    ap.add_argument("--extra-json", default=None,
                    help="news JSON (schema in references/agents.md)")
    ap.add_argument("--odds-regions", default="us,uk,eu,au")  # au adds sportsbet/TAB/Ladbrokes-AU/Neds/pointsbet/betr; us adds dk/fanduel/betmgm
    ap.add_argument("--odds-markets", default="h2h,totals")
    ap.add_argument("--sport-key", default="soccer_fifa_world_cup")
    ap.add_argument("--preferred-books",
                    default="pinnacle,betfair_ex_eu,betfair_ex_uk,bet365")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--lineups-confirmed", action="store_true",
                    help="set when the --extra-json carries OFFICIAL XIs "
                         "(released ~T-75min), not predicted ones")
    args = ap.parse_args()

    v = venue(args.venue_id)
    books = args.preferred_books.split(",")
    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y%m%dT%H%M%SZ")
    try:
        ko = datetime.fromisoformat(args.kickoff_utc.replace("Z", "+00:00"))
        if ko.tzinfo is None:
            ko = ko.replace(tzinfo=timezone.utc)
        mins_to_ko = round((ko - now).total_seconds() / 60.0)
    except ValueError:
        mins_to_ko = None
    bundle = {
        "fixture_id": args.fixture_id,
        "snapshot_ts": ts,
        "home": args.home, "away": args.away,
        "kickoff_utc": args.kickoff_utc,
        "minutes_to_kickoff": mins_to_ko,
        "lineups_confirmed": bool(args.lineups_confirmed),
        "venue": v,
        "frozen": True,
        "rule": ("All agents must read this file only. Re-run snapshot.py to "
                 "refresh; never fetch live data mid-pipeline. For a bet, "
                 "take a fresh snapshot at ~T-75min with official XIs "
                 "(--lineups-confirmed) and diff with line_movement.py."),
    }
    if args.mock:
        bundle.update(mock_bundle(args.home, args.away, books))
        bundle["weather"] = {"status": "mock",
                             "impact": weather_impact(
                                 {"temperature_2m": 31,
                                  "relative_humidity_2m": 70,
                                  "wind_speed_10m": 12,
                                  "precipitation_probability": 20}, v)}
    else:
        oa = fetch_odds(args.home, args.away, args.kickoff_utc,
                        args.odds_regions, args.odds_markets, args.sport_key)
        bundle["the_odds_api"] = oa
        bundle["market_snapshot"] = build_market_snapshot(
            oa, args.home, args.away, books)
        bundle["api_football"] = fetch_api_football(
            args.home, args.away, args.kickoff_utc)
        bundle["football_data_org"] = fetch_standings_fdo()
        bundle["balldontlie"] = fetch_balldontlie()
        bundle["weather"] = fetch_weather(v, args.kickoff_utc)
    if args.extra_json:
        bundle["extra"] = json.load(open(args.extra_json))

    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, f"{args.fixture_id}_{ts}.json")
    with open(path, "w") as f:
        json.dump(bundle, f, ensure_ascii=False, indent=2)
    statuses = {k: bundle[k].get("status") for k in
                ("the_odds_api", "api_football", "football_data_org",
                 "balldontlie", "weather") if k in bundle}
    print(json.dumps({"ok": True, "snapshot": path, "sources": statuses,
                      "market_snapshot_ready": bundle.get(
                          "market_snapshot") is not None}))
    if any(s in ("error",) for s in statuses.values()):
        print("WARNING: some sources errored — agents must state this in "
              "their reports.", file=sys.stderr)


if __name__ == "__main__":
    main()

"""heat_backfill.py — attach a temperature to each home-hosted historical match
so the heat->goals hypothesis can be backtested.

We have NO per-match venue in the data, so location is imputed at COUNTRY level:
the home team's country, geocoded once (Open-Meteo geocoding, cached), then the
daily MAX temperature for the match date from Open-Meteo's free historical
ARCHIVE API (no key, no scraping). This is a COARSE proxy — it captures the big
drivers of match temperature (season + climate zone) but NOT the within-country
venue (a Brazil game is tagged with a country point, not Rio vs Manaus) and NOT
the kickoff hour (daily max is the warm-afternoon proxy). Neutral-venue matches
are excluded (location unknown). Honest resolution = country/day; the backtest
must be read with that noise floor in mind.

Output: runs/matches_with_temp.csv  (date,home,away,hg,ag,total,temp_c).
Caches: runs/geo_cache.json, runs/temp_cache.json (re-runs are cheap).

CLI: python heat_backfill.py --matches ~/worldcup/intl_matches_24m.csv
"""
import argparse
import csv
import json
import os
import time
import urllib.parse
import urllib.request
from collections import defaultdict

GEO = "https://geocoding-api.open-meteo.com/v1/search"
ARCH = "https://archive-api.open-meteo.com/v1/archive"


def get(url):
    return json.load(urllib.request.urlopen(url, timeout=40))


def load_cache(p):
    return json.load(open(p)) if os.path.exists(p) else {}


def geocode(name, cache):
    if name in cache:
        return cache[name]
    q = urllib.parse.urlencode({"name": name, "count": 1})
    try:
        r = get(f"{GEO}?{q}").get("results", [])
        cache[name] = ([r[0]["latitude"], r[0]["longitude"]] if r else None)
    except Exception:
        cache[name] = None
    time.sleep(0.2)
    return cache[name]


def temps_for(latlon, start, end, cache):
    """daily temperature_2m_max over [start,end] at coords; cached per coord."""
    key = f"{latlon[0]:.2f},{latlon[1]:.2f}"
    if key in cache:
        return cache[key]
    q = urllib.parse.urlencode({
        "latitude": latlon[0], "longitude": latlon[1],
        "start_date": start, "end_date": end,
        "daily": "temperature_2m_max", "timezone": "auto"})
    try:
        d = get(f"{ARCH}?{q}")["daily"]
        cache[key] = dict(zip(d["time"], d["temperature_2m_max"]))
    except Exception:
        cache[key] = {}
    time.sleep(0.2)
    return cache[key]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matches", required=True)
    ap.add_argument("--out", default="runs/matches_with_temp.csv")
    args = ap.parse_args()

    rows = [r for r in csv.DictReader(open(args.matches))
            if str(r.get("neutral", "0")).strip() not in ("1", "1.0", "True")]
    # per home country, the date range we need
    span = defaultdict(lambda: ["9999", "0000"])
    for r in rows:
        c = r["home"].strip()
        span[c][0] = min(span[c][0], r["date"])
        span[c][1] = max(span[c][1], r["date"])

    geo_cache = load_cache("runs/geo_cache.json")
    temp_cache = load_cache("runs/temp_cache.json")
    country_temps = {}
    n_country = 0
    for c, (lo, hi) in span.items():
        ll = geocode(c, geo_cache)
        if ll:
            country_temps[c] = temps_for(ll, lo, hi, temp_cache)
        n_country += 1
        if n_country % 25 == 0:
            json.dump(geo_cache, open("runs/geo_cache.json", "w"))
            json.dump(temp_cache, open("runs/temp_cache.json", "w"))
            print(f"  {n_country}/{len(span)} countries", flush=True)
    json.dump(geo_cache, open("runs/geo_cache.json", "w"))
    json.dump(temp_cache, open("runs/temp_cache.json", "w"))

    out = []
    miss = 0
    for r in rows:
        c = r["home"].strip()
        t = country_temps.get(c, {}).get(r["date"])
        if t is None:
            miss += 1
            continue
        out.append({"date": r["date"], "home": c, "away": r["away"].strip(),
                    "hg": int(r["home_goals"]), "ag": int(r["away_goals"]),
                    "total": int(r["home_goals"]) + int(r["away_goals"]),
                    "temp_c": round(float(t), 1)})
    with open(args.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print(json.dumps({"non_neutral_in": len(rows), "with_temp": len(out),
                      "missing_temp": miss, "countries": len(span),
                      "out": args.out}, indent=2))


if __name__ == "__main__":
    main()

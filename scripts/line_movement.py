"""line_movement.py — compare two frozen snapshots of the same fixture.

Reports per-bookmaker h2h price changes and the shift in shin-fair
probabilities (using the sharpest available book, Pinnacle preferred).
Feeds the "Market" section of the report; movement toward an outcome
between T-6h and T-60min is the classic informed-money proxy.

CLI:
  python line_movement.py --old snapshots/X_20260613T130000Z.json \
                          --new snapshots/X_20260613T180000Z.json
"""
import argparse
import json

from odds_utils import devig_shin

PREFERRED = ["pinnacle", "betfair_ex_eu", "bet365", "williamhill"]


def h2h_prices(snapshot):
    """{bookmaker: {outcome_name: price}} from a snapshot bundle."""
    out = {}
    oa = snapshot.get("the_odds_api", {})
    for ev in oa.get("events", []):
        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                if mk.get("key") != "h2h":
                    continue
                out[bk["key"]] = {o["name"]: o["price"]
                                  for o in mk.get("outcomes", [])}
    return out


def pick_book(books):
    for p in PREFERRED:
        if p in books:
            return p
    return next(iter(books), None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--alert-pp", type=float, default=2.0,
                    help="fair-prob shift (pp) that trips the news radar")
    args = ap.parse_args()
    old = json.load(open(args.old))
    new = json.load(open(args.new))
    ob, nb = h2h_prices(old), h2h_prices(new)
    common = sorted(set(ob) & set(nb))
    moves = {}
    for bk in common:
        moves[bk] = {name: {"old": ob[bk].get(name), "new": p,
                            "delta": (round(p - ob[bk][name], 3)
                                      if ob[bk].get(name) else None)}
                     for name, p in nb[bk].items()}
    ref = pick_book({b: 1 for b in common})
    fair_shift = None
    if ref and len(nb[ref]) == 3:
        names = list(nb[ref].keys())
        po = devig_shin([ob[ref][n] for n in names])
        pn = devig_shin([nb[ref][n] for n in names])
        fair_shift = {n: {"old": round(a, 4), "new": round(b, 4),
                          "shift_pp": round((b - a) * 100, 2)}
                      for n, a, b in zip(names, po, pn)}
    # news radar: any material fair-prob shift the market priced in
    radar = {"alert_pp": args.alert_pp, "material_moves": [], "verdict": None}
    if fair_shift:
        for n, s in fair_shift.items():
            if abs(s["shift_pp"]) >= args.alert_pp:
                radar["material_moves"].append(
                    {"outcome": n, "shift_pp": s["shift_pp"]})
        if radar["material_moves"]:
            radar["verdict"] = (
                "MATERIAL MOVE — the market re-priced since the old snapshot. "
                "Confirm you have news (XI, fitness, suspension) explaining "
                "EACH move. If you don't, informed money saw something you "
                "haven't — go find it BEFORE acting on any edge.")
        else:
            radar["verdict"] = ("stable — no material move; the old read still "
                                "reflects what the market knows.")
    print(json.dumps({
        "fixture_id": new.get("fixture_id"),
        "from_ts": old.get("snapshot_ts"), "to_ts": new.get("snapshot_ts"),
        "minutes_to_kickoff": new.get("minutes_to_kickoff"),
        "lineups_confirmed": new.get("lineups_confirmed"),
        "reference_book": ref,
        "fair_probability_shift": fair_shift,
        "news_radar": radar,
        "bookmaker_moves": moves,
        "note": ("Consistent shift across books toward one outcome between "
                 "snapshots is an informed-money proxy, not proof."),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

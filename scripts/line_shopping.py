"""line_shopping.py — cross-book price comparison + dispersion flags.

Line shopping is basic professional hygiene: the same 1X2/AH/totals price
varies across books, and consistently taking the best price materially
lifts long-run ROI. This reads the raw the_odds_api events in a snapshot
(which already carry many bookmakers) and reports, per outcome:
  best price + which book, consensus (median), reference (sharp) price,
  and price dispersion. A book far off consensus is flagged as a likely
  stale/low-liquidity/regional price — NOT necessarily a real edge.

CLI:
  python line_shopping.py --snapshot snapshots/X_....json [--market h2h]
"""
import argparse
import json
import statistics

SHARP_BOOKS = ["pinnacle", "betfair_ex_eu", "betfair_ex_uk"]
DISPERSION_FLAG = 0.06  # >6% above consensus on a price = suspicious


def collect(snapshot, market_key):
    """{outcome_name: [(book, price), ...]}"""
    out = {}
    for ev in snapshot.get("the_odds_api", {}).get("events", []):
        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                if mk.get("key") != market_key:
                    continue
                for o in mk.get("outcomes", []):
                    label = o["name"]
                    if o.get("point") is not None:
                        label = f"{o['name']} {o['point']}"
                    out.setdefault(label, []).append((bk["key"], o["price"]))
    return out


def analyse(prices_by_outcome):
    report = {}
    for outcome, pairs in prices_by_outcome.items():
        prices = [p for _, p in pairs]
        if not prices:
            continue
        best_book, best = max(pairs, key=lambda x: x[1])
        consensus = statistics.median(prices)
        ref = next((p for b in SHARP_BOOKS for bk, p in pairs if bk == b), None)
        flags = []
        # a price far ABOVE consensus is the suspicious one (too-good-to-be-true)
        if best > consensus * (1 + DISPERSION_FLAG):
            flags.append(f"{best_book} {best} is {round((best/consensus-1)*100)}%"
                         " above consensus — likely stale/low-liquidity/"
                         "regional, verify before trusting as edge")
        report[outcome] = {
            "best_price": best, "best_book": best_book,
            "consensus_median": round(consensus, 3),
            "reference_sharp": ref,
            "n_books": len(prices),
            "price_dispersion": round(max(prices) - min(prices), 3),
            "flags": flags,
        }
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--market", default="h2h",
                    help="h2h | totals | spreads (Asian handicap)")
    args = ap.parse_args()
    snap = json.load(open(args.snapshot))
    rep = analyse(collect(snap, args.market))
    print(json.dumps({
        "fixture_id": snap.get("fixture_id"),
        "market": args.market,
        "note": ("Take the best price, but a price far above consensus is "
                 "usually a bad line, not free money."),
        "by_outcome": rep,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

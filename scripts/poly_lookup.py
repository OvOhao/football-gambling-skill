"""poly_lookup.py — resolve a fixture to its Polymarket 1X2 token_ids.

Makes agent_flow's Polymarket leg a single reliable command instead of a manual
curl + clobTokenIds grep (which 404s on a bad slug guess). Finds the event by
slug fast-path (fifwc-<h3>-<a3>-YYYY-MM-DD) and, failing that, by listing live
events and matching the title to BOTH team names — then maps the three
"Will <X> win / draw" sub-markets to home/draw/away and takes each "Yes" token
(clobTokenIds[0]). Polymarket is public — NO key.

Output: {token_ids:{home,draw,away}, prices, vol24h_usd, open_interest_usd,
slug}. With --emit-flow-state + --market-fair H D A [--out], writes a ready
flow_state.json for flow_analyzer.py so the whole leg is two commands.

CLI:
  python poly_lookup.py --home France --away Senegal --date 2026-06-16
  python poly_lookup.py --home France --away Senegal --date 2026-06-16 \
    --emit-flow-state --market-fair 0.663 0.209 0.128 --out flow_state.json
"""
import argparse
import json
import re
import sys
import unicodedata
import urllib.parse
import urllib.request

GAMMA = "https://gamma-api.polymarket.com"
TIMEOUT = 15


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "wc-flow/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode())


def _norm(s):
    """lowercase, strip accents — so 'Sénégal' matches 'senegal'."""
    return "".join(c for c in unicodedata.normalize("NFKD", s or "")
                   if not unicodedata.combining(c)).lower()


def find_event(home, away, date, slug):
    if slug:
        ev = _get(f"{GAMMA}/events?slug={urllib.parse.quote(slug)}")
        if ev:
            return ev[0] if isinstance(ev, list) else ev
    h3, a3 = _norm(home)[:3], _norm(away)[:3]
    guess = f"fifwc-{h3}-{a3}-{date}"
    try:
        ev = _get(f"{GAMMA}/events?slug={guess}")
        if ev:
            return ev[0] if isinstance(ev, list) else ev
    except Exception:
        pass
    # robust fallback: scan live events, match title to BOTH team names
    hn, an = _norm(home), _norm(away)
    for off in (0, 100, 200, 300):
        try:
            evs = _get(f"{GAMMA}/events?closed=false&limit=100&offset={off}"
                       "&order=volume24hr&ascending=false")
        except Exception:
            break
        if not evs:
            break
        for e in evs:
            t = _norm(e.get("title"))
            # skip the sibling '- More Markets' / '- Exact Score' events — we
            # want the clean 1X2 event (their team-name titles match too).
            if "more market" in t or "exact score" in t:
                continue
            if hn in t and an in t:
                return e
    return None


def map_markets(event, home, away):
    """Map the 3 sub-markets to home/draw/away via their question text; take the
    'Yes' token (clobTokenIds[0]) and current Yes price for each."""
    hn, an = _norm(home), _norm(away)
    tids, prices = {}, {}
    for m in event.get("markets", []):
        q = _norm(m.get("question"))
        raw = m.get("clobTokenIds")
        toks = json.loads(raw) if isinstance(raw, str) else raw
        praw = m.get("outcomePrices")
        pr = json.loads(praw) if isinstance(praw, str) else praw
        if not toks:
            continue
        if "draw" in q:
            key = "draw"
        elif hn in q and "win" in q:
            key = "home"
        elif an in q and "win" in q:
            key = "away"
        else:
            continue
        tids[key] = toks[0]               # the "Yes" leg
        if pr:
            prices[key] = float(pr[0])
    return tids, prices


def _price_vol(m):
    praw = m.get("outcomePrices")
    pr = json.loads(praw) if isinstance(praw, str) else praw
    yes = float(pr[0]) if pr else None
    vol = float(m.get("volume24hr") or m.get("volumeNum") or 0)
    return yes, round(vol)


def fetch_goals_markets(base_slug, home, away):
    """Pull the '-more-markets' (full-match O/U totals, spread, BTTS) and
    '-exact-score' sibling events and parse the real money on GOALS. Team-only
    and half markets are skipped (noisy/thin). Best-effort; returns {} on miss.
    Output mirrors the report comparison: totals[line]=over_prob, spread,
    btts, exact_score[H-Y]=prob — each with 24h volume."""
    out = {"totals": {}, "spread": {}, "btts": None, "exact_score": {},
           "vol24h_usd": {"more_markets": None, "exact_score": None}}
    hn, an = _norm(home), _norm(away)
    # --- more markets: totals / spread / btts ---
    try:
        ev = _get(f"{GAMMA}/events?slug={base_slug}-more-markets")
        ev = (ev[0] if isinstance(ev, list) else ev) if ev else None
    except Exception:
        ev = None
    if ev:
        out["vol24h_usd"]["more_markets"] = ev.get("volume24hr")
        for m in ev.get("markets", []):
            q = m.get("question") or ""
            yes, vol = _price_vol(m)
            if yes is None:
                continue
            qn = _norm(q)
            if "half" in qn:                       # skip 1st/2nd half lines
                continue
            sp = re.search(r"spread:\s*(\w[\w ]*?)\s*\(\s*(-?\d+\.?\d*)\)", qn)
            if sp:
                side = "home" if _norm(sp.group(1)).startswith(hn[:4]) else (
                    "away" if _norm(sp.group(1)).startswith(an[:4]) else None)
                if side:
                    out["spread"][f"{side}_{sp.group(2)}"] = {"p": yes, "vol": vol}
                continue
            tail = q.rsplit(":", 1)[-1].strip()      # full-match O/U has tail 'O/U n'
            mt = re.match(r"O/U\s+([\d.]+)$", tail)
            if mt:
                out["totals"][f"over_{mt.group(1)}"] = {"over": yes, "vol": vol}
                continue
            if tail.lower().startswith("both teams to score") \
                    and "first half" not in qn:
                out["btts"] = {"p": yes, "vol": vol}
    # --- exact score ---
    try:
        ev2 = _get(f"{GAMMA}/events?slug={base_slug}-exact-score")
        ev2 = (ev2[0] if isinstance(ev2, list) else ev2) if ev2 else None
    except Exception:
        ev2 = None
    if ev2:
        out["vol24h_usd"]["exact_score"] = ev2.get("volume24hr")
        for m in ev2.get("markets", []):
            q = m.get("question") or ""
            yes, vol = _price_vol(m)
            if yes is None:
                continue
            sc = re.search(r"(\d+)\s*-\s*(\d+)", q)
            key = f"{sc.group(1)}-{sc.group(2)}" if sc else (
                "other" if "other" in q.lower() else None)
            if key:
                out["exact_score"][key] = {"p": yes, "vol": vol}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    ap.add_argument("--away", required=True)
    ap.add_argument("--date", required=True, help="YYYY-MM-DD (kickoff date)")
    ap.add_argument("--slug", default=None, help="override slug if known")
    ap.add_argument("--emit-flow-state", action="store_true")
    ap.add_argument("--market-fair", nargs=3, type=float, default=None,
                    metavar=("H", "D", "A"))
    ap.add_argument("--dc-totals", nargs=3, type=float, default=None,
                    metavar=("O15", "O25", "O35"),
                    help="DC over_1.5/2.5/3.5 — embedded for the money-vs-DC "
                         "totals comparison in flow_analyzer")
    ap.add_argument("--no-goals", action="store_true",
                    help="skip the totals/spread/exact-score money pull")
    ap.add_argument("--bet-candidate", default=None,
                    help="outcome to flag for flow (home/draw/away)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    ev = find_event(args.home, args.away, args.date, args.slug)
    if not ev:
        raise SystemExit(json.dumps({"error": "polymarket event not found",
                                     "home": args.home, "away": args.away,
                                     "date": args.date}))
    tids, prices = map_markets(ev, args.home, args.away)
    missing = [k for k in ("home", "draw", "away") if k not in tids]
    base_slug = ev.get("slug")
    goals = ({} if args.no_goals
             else fetch_goals_markets(base_slug, args.home, args.away))
    result = {
        "slug": base_slug, "title": ev.get("title"),
        "token_ids": tids, "yes_prices": prices,
        "vol24h_usd": ev.get("volume24hr"),
        "open_interest_usd": ev.get("liquidity") or ev.get("liquidityNum"),
        "missing_legs": missing,
        "goals_markets": goals,
    }

    if args.emit_flow_state:
        if not args.market_fair:
            raise SystemExit("--emit-flow-state needs --market-fair H D A")
        state = {
            "fixture": f"{args.home} vs {args.away}",
            "market_fair": {"home": args.market_fair[0],
                            "draw": args.market_fair[1],
                            "away": args.market_fair[2]},
            "polymarket": {"token_ids": tids,
                           "vol24h_usd": ev.get("volume24hr"),
                           "open_interest_usd": (ev.get("liquidity")
                                                 or ev.get("liquidityNum")),
                           "goals_markets": goals},
            "line_movement_read": "flat",
        }
        if args.dc_totals:
            state["dc_totals"] = {"over_1.5": args.dc_totals[0],
                                  "over_2.5": args.dc_totals[1],
                                  "over_3.5": args.dc_totals[2]}
        if args.bet_candidate:
            state["bet_candidate"] = {"outcome": args.bet_candidate}
        out = args.out or "flow_state.json"
        json.dump(state, open(out, "w"), indent=2, ensure_ascii=False)
        result["flow_state_written"] = out
        if missing:
            result["WARNING"] = f"missing legs {missing} — flow will be partial"
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

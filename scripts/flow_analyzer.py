"""agent_flow — cross-venue betting money-flow analyst (NON-VOTING).

Aggregates *real-money* signals from prediction markets and exchanges, normalises
them to a common 1X2 implied-probability space, detects cross-venue divergence /
steam / smart-money concentration, and emits a QUALITATIVE read + a recommendation
that FEEDS agent_bloom. It never emits a probability vector and never touches the
fused number (same contract as agent_cards): money flow is a sharp-signal / news
detector, not an independent estimate of the true probability — folding it into
the fused number would double-count the market anchor and import crypto noise.

Venues (each optional; per-venue status recorded, never fabricated):
  - Polymarket          public Gamma/CLOB/Data APIs, NO key.
  - on-chain (Azuro / Overtime-Thales / SX)   subgraph GraphQL (config-driven; many
                        now need a The Graph API key — skipped cleanly if absent).
  - Betfair Exchange    listMarketBook -> totalMatched + per-runner volume; needs a
                        LIVE app key + cert login (delayed key returns NO matched
                        volume -> money-flow blind). Skeleton; skipped without creds.
  - bookmaker splits    bets%/handle% passed in via state (weak, percentage-only).

LEGALITY: read-only analysis of public market data only. This module NEVER places
on-chain/exchange bets and NEVER advises circumventing limits/KYC/geo-restrictions.

Input: a state JSON (see --state). Output: the agent_flow verdict JSON.
"""
from __future__ import annotations

import argparse
import json
import os
import ssl
import statistics
import urllib.parse
import urllib.request
from urllib.error import HTTPError, URLError

TIMEOUT = 12
OUTCOMES = ("home", "draw", "away")

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
PM_DATA = "https://data-api.polymarket.com"

# Thresholds (documented, conservative — money flow is high-variance).
STEAM_PROB_GAP = 0.03        # a money venue >3pp off Pinnacle on a side = signal
HANDLE_TICKET_GAP = 0.08     # handle% - bets% > 8pp = sharp side
LIQ_BETFAIR_GBP = 250_000    # below this, Betfair signal is thin
LIQ_PM_USD = 50_000          # below this, Polymarket signal is thin/noisy


# ---------------------------------------------------------------- http helpers
def _get(url, headers=None, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "wc-flow/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _post(url, payload, headers=None, timeout=TIMEOUT, ctx=None):
    data = json.dumps(payload).encode()
    h = {"Content-Type": "application/json", "User-Agent": "wc-flow/1.0"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return json.loads(r.read().decode())


def _norm3(d):
    """Normalise a {home,draw,away} dict to sum 1 (only if all three present)."""
    if not d or any(d.get(k) is None for k in OUTCOMES):
        return d
    s = sum(float(d[k]) for k in OUTCOMES)
    return {k: round(float(d[k]) / s, 4) for k in OUTCOMES} if s > 0 else d


# --------------------------------------------------------------- venue fetchers
def fetch_polymarket(cfg, warns):
    """Best-effort. cfg may carry token_ids {home,draw,away}, a condition_id /
    slug to look up, OR pre-fetched `probs`/`vol24h_usd` (offline mode)."""
    if not cfg:
        return None, "skipped"
    if cfg.get("probs"):  # offline / pre-fetched
        out = {"probs": _norm3(cfg["probs"]),
               "vol24h_usd": cfg.get("vol24h_usd"),
               "open_interest_usd": cfg.get("open_interest_usd"),
               "top_holder_skew": cfg.get("top_holder_skew"),
               "source": "polymarket(prefetched)"}
        return out, "ok(prefetched)"
    tids = cfg.get("token_ids") or {}
    if not tids:
        warns.append("polymarket: no token_ids/probs in state — provide outcome "
                     "token_ids (Gamma /markets) or prefetched probs; skipped")
        return None, "skipped(no_ids)"
    probs, vol = {}, cfg.get("vol24h_usd")
    # per-token resilient: a token at an extreme price (or a resolved leg) can
    # 4xx on /midpoint — skip that leg, keep the others, never abort the venue.
    for k in OUTCOMES:
        if not tids.get(k):
            continue
        try:
            mp = _get(f"{CLOB}/midpoint?token_id={tids[k]}")
            probs[k] = float(mp.get("mid"))
        except (HTTPError, URLError, ValueError, TimeoutError, KeyError) as e:
            warns.append(f"polymarket midpoint {k} failed ({type(e).__name__}); "
                         "leg skipped")
    if cfg.get("condition_id"):
        try:
            m = _get(f"{GAMMA}/markets?condition_ids={cfg['condition_id']}")
            if isinstance(m, list) and m:
                vol = m[0].get("volume24hr") or m[0].get("volumeNum") or vol
        except (HTTPError, URLError, ValueError, TimeoutError):
            pass
    if not probs:
        return None, "error:empty"
    # only normalise to 1X2 if all three legs fetched; else pass partial through
    p = _norm3(probs) if all(probs.get(k) is not None for k in OUTCOMES) else probs
    return {"probs": p, "vol24h_usd": vol,
            "top_holder_skew": cfg.get("top_holder_skew"),
            "source": "polymarket(live)",
            "partial": not all(probs.get(k) is not None for k in OUTCOMES)}, \
        ("ok" if len(probs) == 3 else f"ok(partial:{len(probs)}/3)")


def fetch_subgraph(cfg, warns, name):
    """Generic on-chain subgraph (Azuro/Overtime/SX). cfg: {url, query, [api_key]}
    or prefetched {probs, vol_usd}. The Graph decentralised endpoints need an API
    key — without url+query (or a key) this cleanly skips."""
    if not cfg:
        return None, "skipped"
    if cfg.get("probs"):
        return ({"probs": _norm3(cfg["probs"]), "vol_usd": cfg.get("vol_usd"),
                 "source": f"{name}(prefetched)"}, "ok(prefetched)")
    if not (cfg.get("url") and cfg.get("query")):
        warns.append(f"{name}: no subgraph url/query (likely needs a The Graph "
                     "API key) — skipped")
        return None, "skipped(no_endpoint)"
    try:
        hdr = {}
        if cfg.get("api_key"):
            hdr["Authorization"] = f"Bearer {cfg['api_key']}"
        r = _post(cfg["url"], {"query": cfg["query"]}, headers=hdr)
        # caller-supplied query must shape into {probs:{...}, vol_usd:..}; we only
        # pass the raw data through if it already matches — never invent numbers.
        d = (r.get("data") or {}).get("flow") if isinstance(r, dict) else None
        if not d or not d.get("probs"):
            warns.append(f"{name}: subgraph returned no parseable flow.probs")
            return None, "error:unparsed"
        return {"probs": _norm3(d["probs"]), "vol_usd": d.get("vol_usd"),
                "source": f"{name}(live)"}, "ok"
    except (HTTPError, URLError, ValueError, TimeoutError) as e:
        warns.append(f"{name} subgraph error: {e}")
        return None, f"error:{type(e).__name__}"


def fetch_betfair(cfg, warns):
    """Skeleton: cert login + listMarketBook. Needs env BETFAIR_APP_KEY,
    BETFAIR_USERNAME, BETFAIR_PASSWORD, BETFAIR_CERT, BETFAIR_KEY (cert/key paths)
    and a LIVE (activated) app key — the DELAYED key returns no totalMatched.
    Accepts prefetched data for offline use."""
    if not cfg:
        return None, "skipped"
    if cfg.get("probs"):
        return ({"probs": _norm3(cfg["probs"]),
                 "matched_gbp": cfg.get("matched_gbp"),
                 "back_lay_imbalance": cfg.get("back_lay_imbalance"),
                 "source": "betfair(prefetched)"}, "ok(prefetched)")
    app = os.environ.get("BETFAIR_APP_KEY")
    user = os.environ.get("BETFAIR_USERNAME")
    pw = os.environ.get("BETFAIR_PASSWORD")
    crt = os.environ.get("BETFAIR_CERT")
    key = os.environ.get("BETFAIR_KEY")
    mkt = cfg.get("market_id")
    if not all([app, user, pw, crt, key]):
        warns.append("betfair: BETFAIR_APP_KEY/USERNAME/PASSWORD/CERT/KEY not all "
                     "set — skipped (delayed key has no matched volume anyway; "
                     "need an activated LIVE key). See data_sources.md.")
        return None, "skipped(no_creds)"
    if not mkt:
        warns.append("betfair: no market_id in state — skipped")
        return None, "skipped(no_market)"
    try:
        ctx = ssl.create_default_context()
        ctx.load_cert_chain(certfile=crt, keyfile=key)
        body = urllib.parse.urlencode({"username": user, "password": pw}).encode()
        req = urllib.request.Request(
            "https://identitysso-cert.betfair.com/api/certlogin",
            data=body,
            headers={"X-Application": app,
                     "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as r:
            tok = json.loads(r.read().decode()).get("sessionToken")
        if not tok:
            warns.append("betfair: cert login returned no sessionToken")
            return None, "error:login"
        rpc = {"jsonrpc": "2.0", "method": "SportsAPING/v1.0/listMarketBook",
               "params": {"marketIds": [mkt],
                          "priceProjection": {"priceData": ["EX_BEST_OFFERS"]}},
               "id": 1}
        book = _post("https://api.betfair.com/exchange/betting/json-rpc/v1", rpc,
                     headers={"X-Application": app, "X-Authentication": tok})
        # NOTE: mapping runners->home/draw/away requires the market catalogue
        # (listMarketCatalogue runnerName); left to the caller via cfg["runner_map"].
        return {"raw_marketbook": book.get("result"),
                "runner_map": cfg.get("runner_map"),
                "source": "betfair(live)"}, "ok(raw)"
    except (HTTPError, URLError, ValueError, TimeoutError, ssl.SSLError, OSError) as e:
        warns.append(f"betfair error: {e}")
        return None, f"error:{type(e).__name__}"


GOALS_DIVERGENCE = 0.10   # |money P(over) - DC P(over)| this big = flag it
FAV_MINNOW_PROB = 0.65    # market favourite >= this vs a weak side = mismatch


def goals_money_read(state):
    """Compare Polymarket GOALS money (full-match O/U totals) to our DC totals,
    and surface the highest-conviction exact-score money. The 1X2 market can
    agree with us while the goals money disagrees — e.g. DC sees a low-scoring
    grind but real money prices Over 2.5 ~2x higher (Argentina-Algeria). This
    is CONTEXT for the report's 'DC totals vs money totals' line, never a 1X2
    move."""
    g = ((state.get("polymarket") or {}).get("goals_markets")) or {}
    dc = state.get("dc_totals") or {}
    totals = g.get("totals") or {}
    if not totals:
        return None
    rows, max_div, hint = [], 0.0, None
    for line in ("1.5", "2.5", "3.5"):
        pm = (totals.get(f"over_{line}") or {}).get("over")
        d = dc.get(f"over_{line}")
        if pm is None:
            continue
        delta = round(pm - d, 3) if d is not None else None
        rows.append({"line": f"over_{line}", "dc": d, "polymarket": pm,
                     "delta_money_minus_dc": delta,
                     "vol24h": (totals.get(f"over_{line}") or {}).get("vol")})
        if delta is not None and abs(delta) > abs(max_div):
            max_div = delta
            hint = line
    read = "aligned"
    if abs(max_div) >= GOALS_DIVERGENCE:
        direction = "MORE" if max_div > 0 else "FEWER"
        # INFO only — do NOT recommend a totals bet off this. The divergence has
        # been a coin-flip: "lean toward money" went 2/3 (ARG-ALG money right →
        # 3 goals; ENG-CRO money right → 6; but POR-COD money said 55% over and
        # it finished 1-1 UNDER, DC's low read was right). Neither DC nor the
        # money is reliably better on totals — surface the gap, don't bet it.
        read = (f"money implies {direction} goals than DC (over_{hint} differs "
                f"{max_div:+.2f}). INFO ONLY — totals are high-variance and this "
                "divergence is ~coin-flip (POR-COD: money 55% over → went UNDER; "
                "ARG-ALG/ENG-CRO: money was closer). Do NOT bet totals off it.")

    # Fix A — favourite-vs-minnow small OVER 2.5 lean. Decision is FULL-SAMPLE
    # PROFITABILITY, not single results: over the WC's fav>=0.65 spots, betting
    # OVER 2.5 went 5/8 (62.5%) at avg odds ~1.84 (break-even 54.2%) = +EV,
    # ROI ~+13.5% (and still ~+8% with the Germany 8-goal blowout removed). The
    # earlier revert was an over-reaction to ONE loss (POR-COD 1-1); the
    # accumulated record says it is a real (if high-variance) edge. So: SMALL
    # OVER 2.5 lean, sized for the variance, re-evaluated only as n grows — no
    # more flip-flopping on a single game.
    mf = _norm3(state.get("market_fair"))
    over_lean = None
    if mf:
        fav_prob = max(mf["home"], mf["away"])
        if fav_prob >= FAV_MINNOW_PROB:
            o25 = (totals.get("over_2.5") or {}).get("over")
            over_lean = {
                "active": True, "favourite_prob": round(fav_prob, 3),
                "money_over_2.5": o25,
                "recommendation": "SMALL lean OVER 2.5 (full-sample +EV, high variance)",
                "hit_rate_so_far": "OVER 2.5 = 5/8 (62.5%) in fav>=0.65 spots; "
                                   "break-even 54%; ROI ~+13.5%",
                "rationale": ("favourite-vs-minnow: full-sample profitability says "
                              "OVER 2.5 is +EV (5/8, ROI +13.5%, +8% even ex the "
                              "GER blowout). Decision is the accumulated record, "
                              "NOT single games — the POR-COD 1-1 loss is within "
                              "expected variance. Size SMALL; re-evaluate only as "
                              "n grows. Goals are bimodal (blowout vs parked-bus) "
                              "so misses are normal; over many bets the edge pays.")}
            if read == "aligned":
                read = ("aligned on money-vs-DC, BUT favourite-vs-minnow → SMALL "
                        "OVER 2.5 lean (full-sample +EV: 5/8, ROI +13.5%; high "
                        "variance, size small).")
    es = g.get("exact_score") or {}
    top_scores = sorted(((k, v.get("p"), v.get("vol")) for k, v in es.items()
                         if v.get("p") is not None),
                        key=lambda x: -(x[1] or 0))[:5]
    return {
        "totals_vs_dc": rows,
        "totals_read": read,
        "over_lean": over_lean,
        "max_divergence": max_div,
        "btts_money": g.get("btts"),
        "spread_money": g.get("spread") or None,
        "top_exact_scores_money": [{"score": s, "p": p, "vol24h": v}
                                   for s, p, v in top_scores],
        "vol24h_usd": g.get("vol24h_usd"),
        "note": "goals/score money is CONTEXT (compare vs DC totals); sub-markets "
                "are thinner than the 1X2 — a consistent direction across "
                "totals+spread+scores is the robust signal.",
    }


# ----------------------------------------------------------------- analysis core
def analyse(state):
    warns, status = [], {}
    venues = {}

    base = _norm3(state.get("market_fair"))  # Pinnacle shin fair (the anchor)
    if base:
        venues["pinnacle"] = {"probs": base, "source": "snapshot.fair_probs_shin"}

    pm, status["polymarket"] = fetch_polymarket(state.get("polymarket"), warns)
    if pm:
        venues["polymarket"] = pm
    for nm in ("azuro", "overtime", "sx"):
        d, status[nm] = fetch_subgraph(state.get(nm), warns, nm)
        if d:
            venues[nm] = d
    bf, status["betfair"] = fetch_betfair(state.get("betfair"), warns)
    if bf and bf.get("probs"):
        venues["betfair"] = bf
    elif bf:
        venues["betfair"] = bf  # raw book; probs unmapped

    # ---- cross-venue implied-prob table + dispersion (full-3way venues only)
    implied = {k: {} for k in OUTCOMES}
    full = {}
    for v, d in venues.items():
        p = d.get("probs")
        if p and all(p.get(k) is not None for k in OUTCOMES):
            full[v] = p
            for k in OUTCOMES:
                implied[k][v] = p[k]
    disp = None
    if len(full) >= 2:
        disp = round(statistics.pstdev([p["home"] for p in full.values()]), 4)

    # ---- money vs tickets (book splits)
    splits = state.get("splits") or {}
    money_vs_tickets = "na"
    if splits.get("handle_pct") and splits.get("bets_pct"):
        for k in OUTCOMES:
            h = splits["handle_pct"].get(k, 0)
            b = splits["bets_pct"].get(k, 0)
            if h - b >= HANDLE_TICKET_GAP * 100:
                money_vs_tickets = f"handle_favours_{k}"
                break
        else:
            money_vs_tickets = "aligned"

    # ---- flow read: where do the MONEY venues sit vs the Pinnacle anchor?
    flow_read, notes = "flat", []
    money_venues = [v for v in ("betfair", "polymarket") if v in full]
    if base and money_venues:
        for k in OUTCOMES:
            diffs = [full[v][k] - base[k] for v in money_venues]
            if diffs and min(diffs) >= STEAM_PROB_GAP:
                flow_read = f"smart_money_on_{k}"
                notes.append(f"{'/'.join(money_venues)} price {k} "
                             f"{'+'.join(f'{x:+.2f}' for x in diffs)} vs Pinnacle")
                break
    # explicit line-movement input overrides to a steam read
    mv = state.get("line_movement_read")
    if mv and mv not in ("flat", "noise"):
        flow_read = mv
        notes.append(f"line_movement: {mv}")
    if not money_venues and not base:
        flow_read = "noise"

    # ---- smart-money note pieces
    pm_skew = (venues.get("polymarket") or {}).get("top_holder_skew")
    if pm_skew:
        notes.append(f"Polymarket top-holder skew: {pm_skew}")
    bf_imb = (venues.get("betfair") or {}).get("back_lay_imbalance")
    if bf_imb:
        notes.append(f"Betfair back/lay imbalance: {bf_imb}")

    # ---- liquidity / executability
    bf_gbp = (venues.get("betfair") or {}).get("matched_gbp")
    pm_usd = (venues.get("polymarket") or {}).get("vol24h_usd")
    getonable = bool((bf_gbp or 0) >= LIQ_BETFAIR_GBP or (pm_usd or 0) >= LIQ_PM_USD)
    thin = not getonable

    # ---- confidence: venues with data x liquidity x agreement
    n_money = len(money_venues)
    conf = 0.2 + 0.15 * n_money
    if disp is not None:
        conf += 0.2 * (1 - min(disp / 0.06, 1))     # tight cross-venue = more conf
    if getonable:
        conf += 0.15
    conf = round(min(conf, 0.9), 2)
    if thin:
        conf = round(min(conf, 0.4), 2)

    # ---- recommendation (vs the model's bet candidate, if supplied)
    cand = state.get("bet_candidate")               # {"outcome":"draw"} or None
    rec = "no_actionable_signal"
    rationale = "insufficient money-flow data to act"
    if thin:
        rec, rationale = "no_actionable_signal", (
            "liquidity below threshold (Betfair/Polymarket thin) — money-flow "
            "signal is noise on this fixture; defer to model + price")
    elif flow_read.startswith(("steam", "smart_money")):
        side = flow_read.split("_")[-1]
        if cand and cand.get("outcome") == side:
            rec, rationale = "align_with_flow", (
                f"informed money is on {side}, the same side as the model's "
                f"value — confirms the bet; size at the planned fraction")
        elif cand:
            rec, rationale = "fade_or_stand_down", (
                f"informed money is on {side}, AGAINST the model's "
                f"{cand.get('outcome')} value — your edge may be front-run / "
                f"stale; reduce or skip, hunt the news the market sees")
        else:
            rec, rationale = "follow_steam_investigate", (
                f"money leaning {side} with no model bet on the table — find the "
                f"news the market is pricing before T-75min")
    elif money_vs_tickets.startswith("handle_favours"):
        rec, rationale = "respect_sharp_handle", (
            f"{money_vs_tickets} (money disagrees with ticket count) — lean with "
            f"the handle side, not the public count")
    else:
        rec, rationale = "no_actionable_signal", (
            "venues broadly agree with the Pinnacle anchor; no exploitable "
            "money-flow divergence")

    caveats = [
        "NON-VOTING: does not move the fused 1X2 — feeds agent_bloom only.",
        "Polymarket is geo-restricted (US persons) and a different bettor "
        "population; crypto markets carry wash-trade / low-liquidity manipulation "
        "risk — weighted down by liquidity, never treated as 'sharp confirmed'.",
    ]
    if "betfair" in status and "ok" not in status["betfair"]:
        caveats.append("Betfair money-flow BLIND (no live key/creds) — the "
                       "strongest order-flow signal is missing this run.")
    if disp is None:
        caveats.append("Fewer than 2 full 3-way venues — cross-venue dispersion "
                       "not computed.")

    liq_str = "Liquidity unknown. "
    if bf_gbp or pm_usd:
        parts = []
        if bf_gbp:
            parts.append(f"Betfair £{bf_gbp:,.0f}")
        if pm_usd:
            parts.append(f"Polymarket ${pm_usd:,.0f}")
        liq_str = "Liquidity: " + " / ".join(parts) + ". "
    qual = (f"{rationale}. " +
            (("Signals: " + "; ".join(notes) + ". ") if notes else "") +
            (f"Cross-venue home-prob dispersion {disp}. " if disp is not None else "") +
            liq_str +
            ("Executable." if getonable else "Thin / hard to get on."))

    return {
        "source": "agent_flow",
        "non_voting": True,
        "fixture": state.get("fixture"),
        "venue_status": status,
        "implied_probs_by_venue": {k: implied[k] for k in OUTCOMES},
        "cross_venue_dispersion": disp,
        "money_vs_tickets": money_vs_tickets,
        "flow_read": flow_read,
        "smart_money_note": "; ".join(notes) or None,
        "liquidity": {"betfair_gbp": bf_gbp, "polymarket_usd": pm_usd,
                      "getonable": getonable},
        "qualitative": qual.strip(),
        "recommendation": rec,
        "confidence": conf,
        "goals_flow": goals_money_read(state),
        "caveats": caveats,
        "warnings": warns,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state", required=True,
                    help="flow state JSON: {fixture, market_fair{home,draw,away}, "
                         "polymarket{token_ids|probs,...}, azuro/overtime/sx{...}, "
                         "betfair{market_id,runner_map|probs}, splits{bets_pct,"
                         "handle_pct}, bet_candidate{outcome}, line_movement_read}")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    st = json.load(open(os.path.expanduser(args.state)))
    out = analyse(st)
    if args.out:
        json.dump(out, open(os.path.expanduser(args.out), "w"), indent=2)
        print(f"agent_flow -> {args.out}  (flow_read={out['flow_read']}, "
              f"rec={out['recommendation']}, conf={out['confidence']})")
    else:
        print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

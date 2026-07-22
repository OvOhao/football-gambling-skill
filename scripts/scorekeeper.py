"""Scorekeeper: log every prediction, settle after the match, track skill.

Storage: JSONL at --db (default predictions.jsonl). One record per
(fixture, source). Sources include market / agent1 / agent4 / agent5 / final.

Metrics per source:
  brier    multiclass Brier score (lower better; 1X2 baseline ~0.6 uniform)
  rps      ranked probability score (ordered home>draw>away; standard for 1X2)
  logloss  negative log likelihood
  clv      closing line value of the FINAL pick vs closing fair odds
Per-agent rolling skill is the evidence base for any future weight change
(weights stay equal by default per design spec — change them manually only
with this table in hand).

CLI:
  python scorekeeper.py log --db predictions.jsonl --fixture-id 123 \
      --source final --home 0.42 --draw 0.28 --away 0.30 \
      --taken-odds 2.25 --taken-outcome home
  python scorekeeper.py settle --db predictions.jsonl --fixture-id 123 \
      --result home --closing-odds 2.10 3.30 3.60
  python scorekeeper.py report --db predictions.jsonl
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from odds_utils import DEVIG  # noqa: E402

OUTCOMES = ["home", "draw", "away"]


def _load(db):
    if not os.path.exists(db):
        return []
    with open(db) as f:
        return [json.loads(line) for line in f if line.strip()]


def _save(db, rows):
    with open(db, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def brier(probs, result):
    return sum((probs[o] - (1.0 if o == result else 0.0)) ** 2
               for o in OUTCOMES)


def rps(probs, result):
    cum_p, cum_o, s = 0.0, 0.0, 0.0
    for o in OUTCOMES:
        cum_p += probs[o]
        cum_o += 1.0 if o == result else 0.0
        s += (cum_p - cum_o) ** 2
    return s / (len(OUTCOMES) - 1)


def logloss(probs, result):
    return -math.log(max(probs[result], 1e-12))


def cmd_log(args):
    rows = _load(args.db)
    rows.append({
        "fixture_id": args.fixture_id,
        "source": args.source,
        "logged_at": datetime.now(timezone.utc).isoformat(),
        "snapshot_ts": args.snapshot_ts,
        "probs": {"home": args.home, "draw": args.draw, "away": args.away},
        "taken_odds": args.taken_odds,
        "taken_outcome": args.taken_outcome,
        "settled": False,
    })
    _save(args.db, rows)
    print(json.dumps({"ok": True, "records": len(rows)}))


def cmd_settle(args):
    rows = _load(args.db)
    closing_fair = None
    if args.closing_odds:
        p = DEVIG[args.closing_devig_method](list(args.closing_odds))
        closing_fair = dict(zip(OUTCOMES, p))
    n = 0
    for r in rows:
        if r["fixture_id"] != args.fixture_id or r["settled"]:
            continue
        r["result"] = args.result
        r["brier"] = round(brier(r["probs"], args.result), 4)
        r["rps"] = round(rps(r["probs"], args.result), 4)
        r["logloss"] = round(logloss(r["probs"], args.result), 4)
        if closing_fair and r.get("taken_odds") and r.get("taken_outcome"):
            fair_close = 1 / closing_fair[r["taken_outcome"]]
            r["clv_pct"] = round((r["taken_odds"] / fair_close - 1) * 100, 2)
        # shadow CLV: works on EVERY settled game incl. no-bet ones. Did the
        # source assign more probability to the realised outcome than the
        # closing market did? >0 = sharper than the close on what happened;
        # accumulated across games it is a calibration-vs-close signal that a
        # no-bet discipline would otherwise leave unmeasured. NOT a staked CLV.
        if closing_fair:
            psrc, pcl = r["probs"][args.result], closing_fair[args.result]
            if psrc > 0 and pcl > 0:
                r["shadow_clv_pct"] = round((psrc / pcl - 1) * 100, 2)
            # store the close so downstream tools (divergence_tracker) can
            # compute model-side EV without re-supplying odds
            r["closing_odds"] = dict(zip(OUTCOMES, list(args.closing_odds)))
            r["closing_fair"] = {k: round(v, 4) for k, v in closing_fair.items()}
        r["settled"] = True
        n += 1
    _save(args.db, rows)
    print(json.dumps({"ok": True, "settled": n}))


# ----------------------------------------------------------- recommendations
# agent_desk emits typed recommendations (main / alt_angle / watch / stand_down),
# NOT probability vectors. These are tracked separately (kind=="rec") and scored
# by HIT-RATE / ROI / shadow-P&L — never folded into the Brier table.

def _rec_won(market, selection, result, total_goals):
    """Did the recommended selection hit? None = not auto-settleable / push."""
    if market == "1x2":
        return selection == result if selection in OUTCOMES else None
    if market == "totals" and total_goals is not None:
        parts = str(selection).split()
        try:
            direction, line = parts[0].lower(), float(parts[1])
        except (IndexError, ValueError):
            return None
        if total_goals == line:
            return None  # push
        return total_goals < line if direction == "under" else total_goals > line
    return None  # cards / props / n/a → settle manually


def cmd_log_rec(args):
    rows = _load(args.db)
    rows.append({
        "kind": "rec",
        "fixture_id": args.fixture_id,
        "source": "agent_desk",
        "logged_at": datetime.now(timezone.utc).isoformat(),
        "snapshot_ts": args.snapshot_ts,
        "rank": args.rank,
        "rec_type": args.rec_type,
        "market": args.market,
        "selection": args.selection,
        "ref_price": args.ref_price,
        "confidence": args.confidence,
        "settled": False,
    })
    _save(args.db, rows)
    print(json.dumps({"ok": True, "records": len(rows)}))


def cmd_settle_rec(args):
    rows = _load(args.db)
    n = 0
    for r in rows:
        if (r.get("kind") != "rec" or r["fixture_id"] != args.fixture_id
                or r["settled"]):
            continue
        won = _rec_won(r["market"], r["selection"], args.result, args.total_goals)
        price = r.get("ref_price")
        # shadow P&L of a 1u stake at ref_price (what betting it WOULD have done)
        shadow = (round((price - 1) if won else -1.0, 3)
                  if (won is not None and price) else None)
        r["won"] = won
        r["shadow_pnl_units"] = shadow
        t = r["rec_type"]
        if t in ("main", "alt_angle"):          # an actual position
            r["realized_pnl_units"] = shadow if shadow is not None else 0.0
            r["hit"] = won
        elif t == "watch":                       # we did NOT bet → 0 realized
            r["realized_pnl_units"] = 0.0
            r["would_have_won"] = won            # discipline cost/benefit = shadow
        elif t == "stand_down":                  # we correctly sat out if it lost
            r["realized_pnl_units"] = 0.0
            r["stand_down_correct"] = (won is False) if won is not None else None
        else:                                    # context / info
            r["realized_pnl_units"] = 0.0
            r["would_have_won"] = won
        r["result"] = args.result
        r["total_goals"] = args.total_goals
        r["settled"] = True
        n += 1
    _save(args.db, rows)
    print(json.dumps({"ok": True, "settled_recs": n}))


def cmd_rec_report(args):
    recs = [r for r in _load(args.db)
            if r.get("kind") == "rec" and r.get("settled")]
    by = {}
    for r in recs:
        by.setdefault(r["rec_type"], []).append(r)
    out = {}
    for t, rs in sorted(by.items()):
        scored = [r for r in rs if r.get("won") is not None]
        hits = [r for r in scored if r["won"]]
        realized = sum(r.get("realized_pnl_units", 0.0) or 0.0 for r in rs)
        shadow = [r["shadow_pnl_units"] for r in rs
                  if r.get("shadow_pnl_units") is not None]
        entry = {
            "n": len(rs),
            "n_scored": len(scored),
            "hit_rate": (round(len(hits) / len(scored), 3) if scored else None),
            "realized_pnl_units": round(realized, 3),
            "realized_roi": (round(realized / len(rs), 3) if rs else None),
            "shadow_pnl_units": (round(sum(shadow), 3) if shadow else None),
        }
        if t == "stand_down":
            sd = [r for r in rs if r.get("stand_down_correct") is not None]
            entry["stand_down_correct_rate"] = (
                round(sum(1 for r in sd if r["stand_down_correct"]) / len(sd), 3)
                if sd else None)
        if t in ("watch", "stand_down"):
            entry["note"] = ("realized=0 (no bet); shadow_pnl = what the "
                             "discipline skipped (+ = we missed winners)")
        out[t] = entry
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_report(args):
    rows = [r for r in _load(args.db)
            if r.get("settled") and r.get("kind") != "rec"]
    by = {}
    for r in rows:
        by.setdefault(r["source"], []).append(r)
    out = {}
    for src, rs in sorted(by.items()):
        clvs = [r["clv_pct"] for r in rs if "clv_pct" in r]
        shadows = [r["shadow_clv_pct"] for r in rs if "shadow_clv_pct" in r]
        out[src] = {
            "n": len(rs),
            "brier": round(sum(r["brier"] for r in rs) / len(rs), 4),
            "rps": round(sum(r["rps"] for r in rs) / len(rs), 4),
            "logloss": round(sum(r["logloss"] for r in rs) / len(rs), 4),
            "mean_clv_pct": (round(sum(clvs) / len(clvs), 2) if clvs else None),
            "mean_shadow_clv_pct": (round(sum(shadows) / len(shadows), 2)
                                    if shadows else None),
        }
    print(json.dumps(out, indent=2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="predictions.jsonl")
    sub = ap.add_subparsers(dest="cmd", required=True)

    l = sub.add_parser("log")
    l.add_argument("--fixture-id", required=True)
    l.add_argument("--source", required=True)
    l.add_argument("--snapshot-ts", default=None)
    l.add_argument("--home", type=float, required=True)
    l.add_argument("--draw", type=float, required=True)
    l.add_argument("--away", type=float, required=True)
    l.add_argument("--taken-odds", type=float, default=None)
    l.add_argument("--taken-outcome", choices=OUTCOMES, default=None)

    s = sub.add_parser("settle")
    s.add_argument("--fixture-id", required=True)
    s.add_argument("--result", choices=OUTCOMES, required=True)
    s.add_argument("--closing-odds", nargs=3, type=float, default=None,
                   help="closing decimal odds: home draw away")
    s.add_argument("--closing-devig-method", choices=list(DEVIG),
                   default="shin",
                   help="same method as the pipeline anchor (default shin)")

    sub.add_parser("report")

    lr = sub.add_parser("log-rec", help="log an agent_desk recommendation")
    lr.add_argument("--fixture-id", required=True)
    lr.add_argument("--snapshot-ts", default=None)
    lr.add_argument("--rank", type=int, default=None)
    lr.add_argument("--rec-type", required=True,
                    choices=["main", "alt_angle", "watch", "stand_down", "context"])
    lr.add_argument("--market", required=True)
    lr.add_argument("--selection", required=True)
    lr.add_argument("--ref-price", type=float, default=None)
    lr.add_argument("--confidence", type=float, default=None)

    sr = sub.add_parser("settle-rec", help="settle recommendations for a fixture")
    sr.add_argument("--fixture-id", required=True)
    sr.add_argument("--result", choices=OUTCOMES, required=True)
    sr.add_argument("--total-goals", type=int, default=None,
                    help="needed to settle totals recommendations")

    sub.add_parser("rec-report", help="hit-rate / ROI / shadow-P&L by rec type")

    args = ap.parse_args()
    {"log": cmd_log, "settle": cmd_settle, "report": cmd_report,
     "log-rec": cmd_log_rec, "settle-rec": cmd_settle_rec,
     "rec-report": cmd_rec_report}[args.cmd](args)


if __name__ == "__main__":
    main()

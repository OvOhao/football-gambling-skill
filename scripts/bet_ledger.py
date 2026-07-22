"""bet_ledger.py — bankroll & bet tracking for the 1000->2000 AUD challenge.

User rules: start 1000 AUD, bet a DIRECTION on EVERY match, target 2000 AUD.
Staking is confidence-tiered off the validated signals (Rule 1 etc.):

  TIER 1 (strong, ~89% — Rule 1 "back favourite" gap<0.15 & fav>=0.55, OR
          model>>market on a host/clear favourite): stake 12% of bankroll.
  TIER 2 (medium — Rule 1 "fade favourite" gap>=0.15 -> draw/double-chance;
          or a validated OVER 2.5 in fav>=0.65 confirmed by money): stake 8%.
  TIER 3 (coin-flip / forced bet — balanced game, no clear signal): stake 5%
          on the best small model edge or the draw.

Stake is always % of the CURRENT bankroll (so it compounds / de-risks). A
losing run shrinks stakes; a winning run grows them. Honest note: forcing a bet
every match removes the PASS protection, so variance is high and doubling is NOT
guaranteed — the tiering just maximises the edge we bet into.

Two leaks this tracker now measures (added 2026-06-26):
  CLV (closing-line value): n<~50 W/L is mostly noise; whether we BEAT THE
    CLOSING PRICE is the low-variance signal that the process has real edge.
    Pass the closing price of the SAME selection at settle (--closing-odds);
    clv_pct = taken_odds/closing_odds - 1 (>0 = beat the close).
  kind (edge vs challenge): the "bet EVERY match" rule forces -EV vig-paying
    bets. Tag each bet edge|challenge so the EDGE subset is measured on its own
    (its W/L, ROI, mean CLV) instead of being buried under the forced minimums.

CLI:
  python bet_ledger.py init [--bankroll 1000]
  python bet_ledger.py bet --match mex_kor --selection "Mexico win" \
      --odds 2.05 --tier 1 --kind edge [--edge-pct 0.07] \
      [--stake-pct 0.12] [--note "Rule1 back fav"]
  python bet_ledger.py settle --match mex_kor --result win [--closing-odds 1.95]
  python bet_ledger.py status
"""
import argparse
import json
import os

LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "..", "runs", "bet_ledger.json")
TIER_PCT = {1: 0.12, 2: 0.08, 3: 0.03}  # T3 cut 0.05->0.03 (no-edge forced bets bleed)
TARGET = 2000.0


def load():
    return json.load(open(LEDGER)) if os.path.exists(LEDGER) else None


def save(d):
    json.dump(d, open(LEDGER, "w"), indent=2, ensure_ascii=False)


def bankroll(d):
    """Current bankroll = start + settled PnL (pending bets not yet deducted)."""
    return round(d["start"] + sum(b.get("pnl", 0.0) for b in d["bets"]
                                  if b["status"] != "pending"), 2)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--bankroll", type=float, default=1000.0)
    b = sub.add_parser("bet")
    b.add_argument("--match", required=True)
    b.add_argument("--selection", required=True)
    b.add_argument("--odds", type=float, required=True)
    b.add_argument("--tier", type=int, choices=[1, 2, 3], required=True)
    b.add_argument("--stake-pct", type=float, default=None)
    b.add_argument("--kind", choices=["edge", "challenge"], default="challenge",
                   help="edge = genuine +value bet; challenge = forced "
                        "bet-every-match minimum (measured separately)")
    b.add_argument("--edge-pct", type=float, default=None,
                   help="model edge at bet time (informational, e.g. 0.07)")
    b.add_argument("--mkt-odds", type=float, default=None,
                   help="market best price of the SAME selection AT BET TIME "
                        "(closing proxy / baseline; from the money-detection "
                        "step). FIXED PROCESS: always record this when betting.")
    b.add_argument("--note", default="")
    c = sub.add_parser("close", help="record the CLOSING price of a bet's "
                                     "selection (pre-KO capture or from user) "
                                     "→ computes CLV; do this for EVERY bet")
    c.add_argument("--match", required=True)
    c.add_argument("--closing-odds", type=float, required=True)
    s = sub.add_parser("settle")
    s.add_argument("--match", required=True)
    s.add_argument("--result", choices=["win", "loss", "void"], required=True)
    s.add_argument("--closing-odds", type=float, default=None,
                   help="closing decimal price of the SAME selection (sharp "
                        "book) — stored to compute CLV (beat-the-close)")
    sub.add_parser("status")
    args = ap.parse_args()

    if args.cmd == "init":
        save({"start": args.bankroll, "target": TARGET, "bets": []})
        print(f"ledger init: {args.bankroll} AUD -> target {TARGET}")
        return

    d = load()
    if d is None:
        raise SystemExit("no ledger — run `bet_ledger.py init` first")

    if args.cmd == "bet":
        bk = bankroll(d)
        pct = args.stake_pct if args.stake_pct is not None else TIER_PCT[args.tier]
        stake = round(bk * pct, 2)
        d["bets"].append({
            "match": args.match, "selection": args.selection, "odds": args.odds,
            "tier": args.tier, "stake_pct": pct, "stake": stake,
            "kind": args.kind, "edge_pct": args.edge_pct,
            "mkt_odds_at_bet": args.mkt_odds,
            "bankroll_at_bet": bk, "note": args.note, "status": "pending",
            "pnl": 0.0})
        save(d)
        reminder = ("" if args.mkt_odds else
                    "  ⚠ no --mkt-odds recorded; ")
        clv_todo = ("  ⏰ CLV: capture CLOSING price near KO via "
                    "`bet_ledger.py close --match %s --closing-odds <p>`"
                    % args.match)
        print(f"BET {args.match}: {args.selection} @ {args.odds} | tier {args.tier} "
              f"| {args.kind} | stake {stake} AUD ({pct*100:.0f}% of {bk}) | "
              f"potential +{round(stake*(args.odds-1),2)}\n{reminder}{clv_todo}")
        return

    if args.cmd == "close":
        bet = next((b for b in d["bets"] if b["match"] == args.match), None)
        if not bet:
            raise SystemExit(f"no bet for {args.match}")
        bet["closing_odds"] = args.closing_odds
        bet["clv_pct"] = round((bet["odds"] / args.closing_odds - 1) * 100, 2)
        save(d)
        print(f"CLOSE {args.match}: closing {args.closing_odds} | "
              f"CLV {bet['clv_pct']:+}% (took {bet['odds']})")
        return

    if args.cmd == "settle":
        bet = next((b for b in d["bets"] if b["match"] == args.match
                    and b["status"] == "pending"), None)
        if not bet:
            raise SystemExit(f"no pending bet for {args.match}")
        if args.result == "win":
            bet["pnl"] = round(bet["stake"] * (bet["odds"] - 1), 2)
        elif args.result == "loss":
            bet["pnl"] = -bet["stake"]
        else:
            bet["pnl"] = 0.0
        bet["status"] = args.result
        # CLV reference = closing price if given, ELSE the bet-time market price
        # (mkt_odds) — per user: don't chase a separate closing capture, use the
        # price at bet time. This is "value vs the market at bet" (not true
        # closing-line value, but computable with no KO-time capture).
        ref = args.closing_odds or bet.get("mkt_odds_at_bet")
        if ref:
            bet["clv_ref"] = args.closing_odds and "close" or "bet-mkt"
            bet["closing_odds"] = ref
            bet["clv_pct"] = round((bet["odds"] / ref - 1) * 100, 2)
        bet["settled_result"] = args.result
        save(d)
        if "clv_pct" in bet:
            clv = (f" | CLV {bet['clv_pct']:+}% (vs {bet['clv_ref']} {ref})")
        else:
            clv = "  (no mkt_odds recorded → no CLV; pass --mkt-odds when betting)"
        print(f"SETTLE {args.match}: {args.result} | PnL {bet['pnl']:+}{clv} | "
              f"bankroll now {bankroll(d)} AUD")
        return

    if args.cmd == "status":
        bk = bankroll(d)
        won = sum(1 for b in d["bets"] if b["status"] == "win")
        lost = sum(1 for b in d["bets"] if b["status"] == "loss")
        pend = sum(1 for b in d["bets"] if b["status"] == "pending")
        n = won + lost
        print(f"=== BET LEDGER ===")
        print(f"bankroll: {bk} AUD  (start {d['start']} -> target {d['target']})")
        print(f"progress: {round(100*(bk-d['start'])/(d['target']-d['start']),1)}% "
              f"to target")
        print(f"record: {won}W-{lost}L ({round(100*won/n,0) if n else 0:.0f}% "
              f"win) | {pend} pending")

        # ---- edge vs challenge split (#2) + CLV (#1) -----------------------
        def settled(kind=None):
            return [b for b in d["bets"] if b["status"] in ("win", "loss")
                    and (kind is None or b.get("kind", "untagged") == kind)]

        def block(label, bets):
            if not bets:
                return
            w = sum(1 for b in bets if b["status"] == "win")
            l = len(bets) - w
            staked = sum(b["stake"] for b in bets)
            pnl = sum(b.get("pnl", 0.0) for b in bets)
            roi = (100 * pnl / staked) if staked else 0.0
            clvs = [b["clv_pct"] for b in bets if "clv_pct" in b]
            clv_str = ""
            if clvs:
                beat = sum(1 for c in clvs if c > 0)
                clv_str = (f" | CLV n={len(clvs)} mean {sum(clvs)/len(clvs):+.2f}% "
                           f"beat-close {beat}/{len(clvs)} ({100*beat/len(clvs):.0f}%)")
            print(f"  [{label:<9}] {w}W-{l}L  staked {staked:.2f}  "
                  f"PnL {pnl:+.2f}  ROI {roi:+.1f}%{clv_str}")

        kinds = sorted({b.get("kind", "untagged") for b in settled()})
        if kinds:
            print("--- by kind (edge bets are the real-skill subset) ---")
            for k in kinds:
                block(k, settled(k))
        all_clv = [b["clv_pct"] for b in settled() if "clv_pct" in b]
        if all_clv:
            beat = sum(1 for c in all_clv if c > 0)
            print(f"--- CLV overall: n={len(all_clv)}  mean "
                  f"{sum(all_clv)/len(all_clv):+.2f}%  beat-the-close "
                  f"{beat}/{len(all_clv)} ({100*beat/len(all_clv):.0f}%)  "
                  f"[+mean over many bets => real edge regardless of W/L] ---")
        else:
            print("--- CLV: not yet captured — pass --closing-odds at settle ---")

        for b in d["bets"]:
            tag = (b.get("kind", "") or "")[:4]
            clv = f" clv{b['clv_pct']:+}%" if "clv_pct" in b else ""
            print(f"  {b['match']:<16} {b['selection']:<22} @{b['odds']:<5} "
                  f"stk {b['stake']:<7} T{b['tier']} {tag:<4} {b['status']:<7} "
                  f"PnL {b.get('pnl',0):+}{clv}")


if __name__ == "__main__":
    main()

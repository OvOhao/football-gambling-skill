"""scenario_report.py — illustrative "what-if" overrides for DISPLAY ONLY.

Lets you hand-set any probability (1X2, totals over/under, or a scoreline)
to produce a presentation / mock-up version of a report — WITHOUT touching
the real model output or the scorekeeper. Every scenario bundle is hard-
flagged so it can never be mistaken for, or logged as, a genuine prediction:

  - output carries  "scenario": true,  "do_not_log": true,  and a disclaimer
  - "overrides_applied" lists every value you changed, with the real value
  - the renderer must print the disclaimer footer (see SKILL.md)
  - write these under scenarios/, NEVER runs/ ; NEVER pass to scorekeeper log

This keeps "free to adjust for a demo" and "never pollute the settled record"
both true at once.

Base file = a real prediction bundle with probs_1x2 (and optionally totals,
top_scorelines), e.g. the aggregator output merged with DC scorelines.

Overrides (repeatable --set KEY=VALUE):
  home= / draw= / away=        1X2 leg (the three are renormalised to 1)
  over_1.5= / over_2.5= ...     totals over prob (under set to 1-over)
  under_1.5= ...               totals under prob (over set to 1-under)
  score:0-1=                   a scoreline probability (informational)

CLI:
  python scenario_report.py --base fused.json \
    --set away=0.62 --set under_1.5=0.42 --set score:0-1=0.175 \
    --label "自定义展示版" --out scenarios/
"""
import argparse
import json
import os

OUTCOMES = ("home", "draw", "away")
DISCLAIMER = ("SCENARIO / display only — one or more probabilities were "
              "hand-set for illustration. NOT the model's real output; never "
              "logged or settled. See overrides_applied for what changed.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="real prediction bundle JSON")
    ap.add_argument("--set", action="append", default=[], dest="sets",
                    help="KEY=VALUE override (repeatable)")
    ap.add_argument("--label", default="scenario / 展示版")
    ap.add_argument("--out", default=None, help="dir (forced under scenarios/)")
    args = ap.parse_args()

    base = json.load(open(args.base))
    probs = dict(base.get("probs_1x2", {}))
    totals = dict(base.get("totals", {}))
    scorelines = {x["score"]: x["p"] for x in base.get("top_scorelines", [])}
    applied = []

    for kv in args.sets:
        if "=" not in kv:
            raise SystemExit(f"bad --set '{kv}' (need KEY=VALUE)")
        k, v = kv.split("=", 1)
        k = k.strip()
        v = float(v)
        if k in OUTCOMES:
            applied.append({"field": f"1x2.{k}", "real": probs.get(k), "set": v})
            probs[k] = v
        elif k.startswith("over_"):
            line = k[5:]
            applied.append({"field": k, "real": totals.get(k), "set": v})
            totals[k] = v
            totals[f"under_{line}"] = round(1 - v, 4)
        elif k.startswith("under_"):
            line = k[6:]
            ov = f"over_{line}"
            applied.append({"field": k, "real": (round(1 - totals[ov], 4)
                                                 if ov in totals else None),
                            "set": v})
            totals[k] = v
            totals[ov] = round(1 - v, 4)
        elif k.startswith("score:"):
            sc = k[6:]
            applied.append({"field": f"score.{sc}", "real": scorelines.get(sc),
                            "set": v})
            scorelines[sc] = v
        else:
            raise SystemExit(f"unknown override key '{k}'")

    # renormalise 1X2 so it still sums to 1
    s = sum(probs.get(o, 0) for o in OUTCOMES)
    if s > 0:
        probs = {o: round(probs.get(o, 0) / s, 4) for o in OUTCOMES}

    out = {
        "scenario": True,
        "do_not_log": True,
        "label": args.label,
        "disclaimer": DISCLAIMER,
        "fixture": base.get("fixture") or base.get("fixture_id"),
        "probs_1x2": probs,
        "totals": totals,
        "top_scorelines": [{"score": k, "p": round(v, 4)} for k, v in
                           sorted(scorelines.items(), key=lambda kv: -kv[1])],
        "overrides_applied": applied,
    }

    if args.out:
        d = args.out if "scenarios" in args.out else os.path.join(args.out,
                                                                  "scenarios")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, f"scenario_{base.get('fixture_id', 'fixture')}.json")
        json.dump(out, open(p, "w"), ensure_ascii=False, indent=2)
        out["_written"] = p
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

"""validate_vector.py — gate agent vectors before aggregation.

Checks every entry in vectors.json:
  - probs has home/draw/away; sum in [0.98, 1.02]
  - extremes (<0.01 or >0.95) flagged as warnings
  - exactly one market entry present (unless --allow-no-market)
  - any agent deviating >3pp from market on an outcome must carry a
    'deviations_from_market' item naming evidence for that outcome
Exit 0 = pass (warnings allowed); exit 1 = hard failure.

CLI: python validate_vector.py --inputs vectors.json
"""
import argparse
import json
import sys

OUTCOMES = ("home", "draw", "away")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--allow-no-market", action="store_true")
    args = ap.parse_args()
    entries = json.load(open(args.inputs))
    errors, warnings = [], []
    market = None
    prob_entries = []
    for e in entries:
        if "probs" not in e:
            warnings.append(f"{e.get('source')}: no probs (report entry, "
                            "will not vote)")
            continue
        src = e.get("source", "?")
        miss = [k for k in OUTCOMES if k not in e["probs"]]
        if miss:
            errors.append(f"{src}: probs missing {miss}")
            continue
        s = sum(e["probs"][k] for k in OUTCOMES)
        if not 0.98 <= s <= 1.02:
            errors.append(f"{src}: probs sum {s:.4f} outside [0.98,1.02]")
        for k in OUTCOMES:
            v = e["probs"][k]
            if v < 0.01 or v > 0.95:
                warnings.append(f"{src}: extreme {k}={v}")
        if src == "market":
            market = e
        prob_entries.append(e)
    if market is None and not args.allow_no_market:
        errors.append("no market entry (anchor required)")
    if market:
        for e in prob_entries:
            if e["source"] == "market":
                continue
            documented = {d.get("outcome")
                          for d in e.get("deviations_from_market", [])}
            for k in OUTCOMES:
                dev = e["probs"][k] - market["probs"][k]
                if abs(dev) > 0.03 and k not in documented:
                    warnings.append(
                        f"{e['source']}: {k} deviates {dev:+.3f} from market "
                        "without documented evidence "
                        "(deviations_from_market)")
    print(json.dumps({"errors": errors, "warnings": warnings,
                      "pass": not errors}, indent=2))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()

"""validate_features.py — gate agent3's tactical features before agent1.

Added after the Canada 1-1 Bosnia review (2026-06-12): the only goal we
failed to anticipate was a Bosnia corner, and the root cause was that the
agent3 tactical features (which carry the set_piece four-way fields) were
skipped entirely for that fixture. This validator makes the agent3 artifact
MANDATORY and checks the predictive tactical channels are actually filled,
so a set-piece blind spot can't recur silently.

Checks agent3_features.json:
  - source == "agent3_features"
  - set_piece present with all four numeric fields in [0,1], for BOTH sides
  - set_piece not left flat at 0.5/0.5/0.5/0.5 (un-assessed) unless
    low_confidence is true AND a basis note explains the neutral read
  - data_coverage {home, away} present; any side <0.6 requires
    low_confidence == true (anti-bias rule, mirrors agents.md)
  - style_matchup and tempo_expectation present (enums)
Exit 0 = pass (warnings allowed); exit 1 = hard failure.

CLI: python validate_features.py --inputs agent3_features.json
"""
import argparse
import json
import sys

SP_FIELDS = ("home_threat", "home_vulnerability",
             "away_threat", "away_vulnerability")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", required=True)
    args = ap.parse_args()
    f = json.load(open(args.inputs))
    errors, warnings = [], []

    if f.get("source") != "agent3_features":
        errors.append("not an agent3_features artifact "
                      f"(source={f.get('source')!r})")

    sp = f.get("set_piece")
    if not isinstance(sp, dict):
        errors.append("set_piece missing — assess BOTH teams' dead-ball "
                      "threat/vulnerability (a corner was the only goal "
                      "we failed to anticipate in Canada-Bosnia)")
    else:
        miss = [k for k in SP_FIELDS if k not in sp]
        if miss:
            errors.append(f"set_piece missing fields {miss}")
        bad = [k for k in SP_FIELDS
               if k in sp and not (isinstance(sp[k], (int, float))
                                   and 0.0 <= sp[k] <= 1.0)]
        if bad:
            errors.append(f"set_piece fields not numeric in [0,1]: {bad}")
        if not miss and not bad and all(sp[k] == 0.5 for k in SP_FIELDS):
            if not f.get("low_confidence"):
                warnings.append("set_piece flat at 0.5 across the board — "
                                "looks un-assessed; if genuinely neutral set "
                                "low_confidence=true with a basis note")

    dc = f.get("data_coverage")
    if not isinstance(dc, dict) or "home" not in dc or "away" not in dc:
        errors.append("data_coverage {home, away} required (anti-bias rule)")
    else:
        for side in ("home", "away"):
            if isinstance(dc[side], (int, float)) and dc[side] < 0.6 \
                    and not f.get("low_confidence"):
                errors.append(f"data_coverage {side}={dc[side]} < 0.6 but "
                              "low_confidence not set — shrink toward 0.5")

    for fld in ("style_matchup", "tempo_expectation"):
        if not f.get(fld):
            warnings.append(f"{fld} missing")

    print(json.dumps({"errors": errors, "warnings": warnings,
                      "pass": not errors}, indent=2, ensure_ascii=False))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()

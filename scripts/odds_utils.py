"""Odds utilities: conversion, implied probability, de-vigging.

De-vig methods:
  proportional - simple normalisation (default baseline)
  power        - solves sum(p_i^k)=1; better tail behaviour
  shin         - Shin (1992/1993) insider-trading model; corrects
                 favourite-longshot bias, recommended for 1X2.

CLI:
  python odds_utils.py devig --odds 2.10 3.30 3.60 --method shin
  python odds_utils.py convert --american -150
"""
import argparse
import json
import math


def american_to_decimal(a: float) -> float:
    return 1 + (a / 100.0 if a > 0 else 100.0 / abs(a))


def decimal_to_american(d: float) -> float:
    return round((d - 1) * 100) if d >= 2 else round(-100 / (d - 1))


def implied(odds):
    """Raw implied probabilities (contain margin)."""
    return [1.0 / o for o in odds]


def overround(odds) -> float:
    return sum(implied(odds)) - 1.0


def devig_proportional(odds):
    raw = implied(odds)
    s = sum(raw)
    return [p / s for p in raw]


def devig_power(odds, tol=1e-12, max_iter=200):
    """Find k such that sum((1/o)^k) = 1, return p_i = (1/o)^k."""
    raw = implied(odds)
    lo, hi = 0.5, 5.0
    for _ in range(max_iter):
        k = 0.5 * (lo + hi)
        s = sum(p ** k for p in raw)
        if abs(s - 1.0) < tol:
            break
        if s > 1.0:
            lo = k
        else:
            hi = k
    return [p ** k for p in raw]


def devig_shin(odds, tol=1e-12, max_iter=200):
    """Shin's method. Solves for insider proportion z via bisection.

    p_i = (sqrt(z^2 + 4(1-z) * pi_i^2 / B) - z) / (2(1-z))
    where pi_i are raw implied probs and B = sum(pi).
    """
    raw = implied(odds)
    B = sum(raw)

    def probs_for(z):
        return [
            (math.sqrt(z * z + 4 * (1 - z) * (p * p) / B) - z) / (2 * (1 - z))
            for p in raw
        ]

    lo, hi = 0.0, 0.2
    for _ in range(max_iter):
        z = 0.5 * (lo + hi)
        s = sum(probs_for(z))
        if abs(s - 1.0) < tol:
            break
        if s > 1.0:
            lo = z
        else:
            hi = z
    p = probs_for(z)
    s = sum(p)
    return [x / s for x in p]


def devig_auto(odds):
    """shin for 3+ outcome markets (1X2, favourite-longshot bias);
    power for 2-way markets (totals, AH) where Shin's insider model
    is not the right prior."""
    return devig_shin(odds) if len(odds) >= 3 else devig_power(odds)


DEVIG = {
    "proportional": devig_proportional,
    "power": devig_power,
    "shin": devig_shin,
    "auto": devig_auto,
}


def fair_odds(probs):
    return [1.0 / p for p in probs]


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("devig")
    d.add_argument("--odds", nargs="+", type=float, required=True,
                   help="decimal odds, e.g. home draw away")
    d.add_argument("--method", choices=DEVIG, default="auto")

    c = sub.add_parser("convert")
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--american", type=float)
    g.add_argument("--decimal", type=float)

    args = ap.parse_args()
    if args.cmd == "devig":
        p = DEVIG[args.method](args.odds)
        out = {
            "method": args.method,
            "decimal_odds": args.odds,
            "overround": round(overround(args.odds), 5),
            "fair_probabilities": [round(x, 5) for x in p],
            "fair_odds": [round(x, 3) for x in fair_odds(p)],
        }
    else:
        if args.american is not None:
            out = {"decimal": round(american_to_decimal(args.american), 4)}
        else:
            out = {"american": decimal_to_american(args.decimal)}
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

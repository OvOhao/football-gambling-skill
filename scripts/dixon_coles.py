"""Dixon-Coles (1997) football goal model with time decay.

Fits attack/defence strengths + home advantage + low-score correlation (rho)
on historical matches, then produces a full scoreline distribution for a
fixture, from which 1X2 / totals / top scorelines are derived.

For World Cup (neutral venue) predictions pass --neutral so the home
advantage term is dropped (hosts USA/MEX/CAN keep it via --hosts).

Input CSV columns: date,home,away,home_goals,away_goals
(ISO dates; e.g. exported from football-data.co.uk or BALLDONTLIE.)

CLI:
  python dixon_coles.py fit --matches intl_matches.csv --out dc_params.json \
      --halflife-days 365
  python dixon_coles.py predict --params dc_params.json \
      --home Brazil --away Morocco --neutral \
      [--home-adj -0.10 --away-adj 0.05]   # lineup/weather adjustments (log-scale)
"""
import argparse
import csv
import json
import math
from datetime import datetime

import numpy as np
from scipy.optimize import minimize
from scipy.stats import poisson

MAX_GOALS = 10


def tau(x, y, lam, mu, rho):
    """Dixon-Coles low-score correlation correction."""
    if x == 0 and y == 0:
        return 1 - lam * mu * rho
    if x == 0 and y == 1:
        return 1 + lam * rho
    if x == 1 and y == 0:
        return 1 + mu * rho
    if x == 1 and y == 1:
        return 1 - rho
    return 1.0


def load_matches(path):
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            rows.append({
                "date": datetime.fromisoformat(r["date"]),
                "home": r["home"].strip(),
                "away": r["away"].strip(),
                "hg": int(r["home_goals"]),
                "ag": int(r["away_goals"]),
                "importance": float(r.get("importance", 1.0) or 1.0),
            })
    return rows


def fit(matches, halflife_days=365.0, neutral_data=False, importance_pow=1.0):
    """Per-match weight = time-decay * importance**importance_pow. The
    `importance` column (friendlies low, qualifiers high, and — appended
    after each round — THIS World Cup's played matches at the top tier ~2.0)
    is how in-tournament form is up-weighted above stale friendlies, as the
    pipeline mandates. importance_pow=0 disables it (recovers pure decay)."""
    teams = sorted({m["home"] for m in matches} | {m["away"] for m in matches})
    idx = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    latest = max(m["date"] for m in matches)
    xi = math.log(2) / halflife_days
    w = np.array([math.exp(-xi * (latest - m["date"]).days)
                  * (m.get("importance", 1.0) ** importance_pow)
                  for m in matches])
    hi = np.array([idx[m["home"]] for m in matches])
    ai = np.array([idx[m["away"]] for m in matches])
    hg = np.array([m["hg"] for m in matches])
    ag = np.array([m["ag"] for m in matches])

    def unpack(p):
        atk = p[:n]
        dfn = p[n:2 * n]
        gamma = 0.0 if neutral_data else p[2 * n]
        rho = p[-1]
        return atk, dfn, gamma, rho

    m00 = (hg == 0) & (ag == 0)
    m01 = (hg == 0) & (ag == 1)
    m10 = (hg == 1) & (ag == 0)
    m11 = (hg == 1) & (ag == 1)

    def nll(p):
        atk, dfn, gamma, rho = unpack(p)
        lam = np.exp(atk[hi] + dfn[ai] + gamma)
        mu = np.exp(atk[ai] + dfn[hi])
        ll = (poisson.logpmf(hg, lam) + poisson.logpmf(ag, mu))
        corr = np.zeros(len(hg))
        corr[m00] = np.log(np.maximum(1 - lam[m00] * mu[m00] * rho, 1e-10))
        corr[m01] = np.log(np.maximum(1 + lam[m01] * rho, 1e-10))
        corr[m10] = np.log(np.maximum(1 + mu[m10] * rho, 1e-10))
        corr[m11] = np.log(np.maximum(1 - rho, 1e-10))
        # identifiability: mean(attack) == 0
        penalty = 1000.0 * (np.mean(atk)) ** 2
        return -np.sum(w * (ll + corr)) + penalty

    size = 2 * n + (1 if neutral_data else 2)
    x0 = np.concatenate([np.zeros(2 * n),
                         [] if neutral_data else [0.25], [-0.05]])
    res = minimize(nll, x0, method="L-BFGS-B",
                   bounds=[(-3, 3)] * (2 * n)
                   + ([] if neutral_data else [(-1, 1)]) + [(-0.5, 0.5)],
                   options={"maxiter": 5000, "maxfun": 200000})
    atk, dfn, gamma, rho = unpack(res.x)
    return {
        "teams": teams,
        "attack": {t: round(float(atk[idx[t]]), 5) for t in teams},
        "defence": {t: round(float(dfn[idx[t]]), 5) for t in teams},
        "home_advantage": round(float(gamma), 5),
        "rho": round(float(rho), 5),
        "halflife_days": halflife_days,
        "n_matches": len(matches),
        "fitted_at": latest.date().isoformat(),
        "converged": bool(res.success),
        "optimizer_message": str(res.message),
        "grad_max": round(float(np.max(np.abs(res.jac))), 6),
    }


def score_matrix(lam, mu, rho, max_goals=MAX_GOALS):
    P = np.outer(poisson.pmf(np.arange(max_goals + 1), lam),
                 poisson.pmf(np.arange(max_goals + 1), mu))
    clipped = False
    for x in (0, 1):
        for y in (0, 1):
            f = tau(x, y, lam, mu, rho)
            if f <= 0:
                f, clipped = 1e-8, True
            P[x, y] *= f
    return P / P.sum(), clipped


def overdispersed_matrix(lam, mu, rho, size, max_goals=MAX_GOALS):
    """Same Dixon-Coles matrix but each margin is Negative Binomial with the
    SAME MEAN (lam/mu) and a fatter tail — variance = mean + mean^2/size, so
    size->inf recovers Poisson. Real football goal counts are over-dispersed
    relative to a fixed-lambda Poisson (lambda itself is uncertain match to
    match), which makes the pure model OVER-CONFIDENT on totals — it puts too
    little mass past the line, so genuine 'under' reads tip over more often than
    it predicts. This widens the tails without moving E[goals]. Used for TOTALS
    ONLY; the 1X2/scoreline matrix stays pure DC (its calibration is validated).
    """
    from scipy.stats import nbinom
    k = np.arange(max_goals + 1)

    def nb(mean):
        p = size / (size + mean)          # mean = size*(1-p)/p
        return nbinom.pmf(k, size, p)
    P = np.outer(nb(lam), nb(mu))
    for x in (0, 1):
        for y in (0, 1):
            f = tau(x, y, lam, mu, rho)
            P[x, y] *= max(f, 1e-8)
    return P / P.sum()


def predict(params, home, away, neutral=True, hosts=False,
            home_adj=0.0, away_adj=0.0, xg_home=0.0, xg_away=0.0,
            totals_dispersion=None, totals_boost=1.10):
    """home_adj / away_adj: log-scale lambda adjustments from agents
    (lineup/tactics/weather), kept within [-0.3, 0.3].
    xg_home / xg_away: log-scale npxG-based corrections to attacking
    strength (see references/metrics.md). Computed as
    clip(ln(npxG_for/goals_for), -0.2, 0.2) over the last ~12 months;
    they nudge the goal-derived strength toward underlying performance
    (the Benham principle). Capped at +/-0.2 each.
    neutral=True (DEFAULT, World Cup standard): no home advantage."""
    for t in (home, away):
        if t not in params["attack"]:
            raise SystemExit(f"team '{t}' not in fitted params")
    xg_home = max(-0.2, min(0.2, xg_home))
    xg_away = max(-0.2, min(0.2, xg_away))
    gamma = params["home_advantage"] if (hosts or not neutral) else 0.0
    lam = math.exp(params["attack"][home] + params["defence"][away]
                   + gamma + home_adj + xg_home)
    mu = math.exp(params["attack"][away] + params["defence"][home]
                  + away_adj + xg_away)
    # lambda cap — no international side realistically has >~3.5 xG in one
    # match; without this, importance-weighted params blow up on extreme
    # mismatches (Qatar-Switzerland: mu=5.59 -> 98%, 0-6 scorelines). Cap and
    # warn so agent1 can down-weight DC there instead of trusting a blowup.
    LAMBDA_CAP = 3.5
    cap_warn = []
    if lam > LAMBDA_CAP:
        cap_warn.append(f"lambda_home {lam:.2f} capped to {LAMBDA_CAP} — "
                        "DC blowup on an extreme mismatch; down-weight DC vs Elo")
        lam = LAMBDA_CAP
    if mu > LAMBDA_CAP:
        cap_warn.append(f"lambda_away {mu:.2f} capped to {LAMBDA_CAP} — "
                        "DC blowup on an extreme mismatch; down-weight DC vs Elo")
        mu = LAMBDA_CAP
    P, tau_clipped = score_matrix(lam, mu, params["rho"])
    g = np.arange(P.shape[0])
    total = g[:, None] + g[None, :]
    home_win = float(np.tril(P, -1).sum())
    away_win = float(np.triu(P, 1).sum())
    draw = float(np.trace(P))
    flat = [((x, y), float(P[x, y])) for x in g for y in g]
    flat.sort(key=lambda kv: -kv[1])
    top5 = [{"score": f"{x}-{y}", "p": round(p, 4)} for (x, y), p in flat[:5]]
    # Totals correction (TOTALS ONLY — 1X2/scorelines/E[goals] stay pure DC,
    # whose calibration backtests clean). backtest.py on 2098 intl matches, TWO
    # independent hold-outs (cut 2026-02 n=302 & 2026-04 n=158), showed the pure
    # model SYSTEMATICALLY UNDER-PREDICTS overs (e.g. 60-75% fav band: pred 0.448
    # vs actual 0.614) — a DIRECTIONAL mean bias. A +10% lambda boost was the
    # best correction in BOTH windows (tot_brier 0.2489->0.2454 / 0.229->0.2272);
    # symmetric over-dispersion did ~nothing (bias is in the mean, not variance).
    tl, tm = lam * totals_boost, mu * totals_boost
    if totals_dispersion:
        Ptot = overdispersed_matrix(tl, tm, params["rho"], totals_dispersion)
    elif totals_boost != 1.0:
        Ptot, _ = score_matrix(tl, tm, params["rho"])
    else:
        Ptot = P
    totals = {
        f"over_{line}": round(float(Ptot[total > line].sum()), 4)
        for line in (1.5, 2.5, 3.5)
    }
    # Asian handicap: P(home margin > h) with quarter-line splitting.
    # diff = home_goals - away_goals over the score matrix.
    diff = g[:, None] - g[None, :]

    def ah_home(h):
        """home cover prob at handicap h (positive = home gives goals).
        Quarter lines (e.g. -0.25) split stake half/half; pushes return
        half-stake, reported as cover-share in [0,1]."""
        if h == int(h):  # whole line: exact push possible
            win = float(P[diff > -h].sum())
            push = float(P[diff == -h].sum())
            return round(win + 0.5 * push, 4) if push else round(win, 4)
        if abs(h * 2) % 2 == 1:  # half line (.5): no push
            return round(float(P[diff > -h].sum()), 4)
        # quarter line: average of the two adjacent half/whole lines
        return round(0.5 * (ah_home(h - 0.25) + ah_home(h + 0.25)), 4)

    handicaps = (-1.5, -1.0, -0.75, -0.5, -0.25, 0.0,
                 0.25, 0.5, 0.75, 1.0, 1.5)
    asian_handicap = {f"home_{h:+g}": ah_home(h) for h in handicaps}
    return {
        "model": "dixon_coles",
        "fixture": f"{home} vs {away}",
        "lambda_home": round(lam, 4),
        "lambda_away": round(mu, 4),
        "adjustments": {"home_adj": home_adj, "away_adj": away_adj,
                        "xg_home": round(xg_home, 4),
                        "xg_away": round(xg_away, 4)},
        "probs_1x2": {"home": round(home_win, 4), "draw": round(draw, 4),
                      "away": round(away_win, 4)},
        "totals": totals,
        "totals_boost": totals_boost,
        "totals_dispersion": totals_dispersion,
        "btts": round(float(P[1:, 1:].sum()), 4),
        "asian_handicap": asian_handicap,
        "top_scorelines": top5,
        "expected_goals_total": round(float((P * total).sum()), 3),
        "warnings": cap_warn + (["tau clipped to keep score probabilities "
                                 "positive"] if tau_clipped else []),
    }


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fit")
    f.add_argument("--matches", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--halflife-days", type=float, default=365.0)
    f.add_argument("--importance-pow", type=float, default=1.0,
                   help="exponent on the importance weight (0 = ignore; "
                        "1 = linear). WC matches carry the top importance.")
    f.add_argument("--neutral-data", action="store_true",
                   help="set if training data itself is mostly neutral-venue")

    p = sub.add_parser("predict")
    p.add_argument("--params", required=True)
    p.add_argument("--home", required=True)
    p.add_argument("--away", required=True)
    p.add_argument("--neutral", action="store_true", default=True,
                   help="neutral venue (DEFAULT for World Cup)")
    p.add_argument("--home-venue", action="store_true",
                   help="ordinary home match (backtests): apply home advantage")
    p.add_argument("--hosts", action="store_true",
                   help="host nation at home: apply home advantage")
    p.add_argument("--home-adj", type=float, default=0.0)
    p.add_argument("--away-adj", type=float, default=0.0)
    p.add_argument("--xg-home", type=float, default=0.0,
                   help="log npxG correction to home attack, clip +/-0.2")
    p.add_argument("--xg-away", type=float, default=0.0,
                   help="log npxG correction to away attack, clip +/-0.2")
    p.add_argument("--totals-boost", type=float, default=1.10,
                   help="multiply lambda for TOTALS only (1X2 untouched). "
                        "1.10 is backtest-validated (corrects a real under-"
                        "prediction of overs; best in two hold-outs). 1.0=off.")
    p.add_argument("--totals-dispersion", type=float, default=None,
                   help="Negative-Binomial size for TOTALS only. NOTE: the "
                        "backtest showed dispersion barely moves totals (the "
                        "bias is directional — use --totals-boost). Kept as an "
                        "option but not the validated fix. omit=off.")

    args = ap.parse_args()
    if args.cmd == "fit":
        params = fit(load_matches(args.matches), args.halflife_days,
                     args.neutral_data, importance_pow=args.importance_pow)
        with open(args.out, "w") as fh:
            json.dump(params, fh, indent=2)
        print(json.dumps({"ok": True, "out": args.out,
                          "n_teams": len(params["teams"]),
                          "converged": params["converged"]}))
    else:
        params = json.load(open(args.params))
        neutral = not (args.hosts or args.home_venue)
        out = predict(params, args.home, args.away, neutral, args.hosts,
                      args.home_adj, args.away_adj,
                      args.xg_home, args.xg_away,
                      totals_dispersion=args.totals_dispersion,
                      totals_boost=args.totals_boost)
        print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()

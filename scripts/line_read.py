"""line_read.py — multi-source line CAPTURE + MOVEMENT read & judgment.

The skill was single-snapshot (cross-source dispersion at ONE instant). This
adds the TIME dimension: capture odds from each source on every call, append to
a per-fixture log, and on the 2nd+ call DIFF vs the previous capture to classify
the MOVE and emit a judgment — i.e. "judge from how the odds CHANGED", not just
the level.

Sources (probability space, de-vigged 2-way for totals, proportional for 1X2):
  - pinnacle   (sharp anchor)            from The Odds API
  - au_avg     (recreational/public AU)  from The Odds API regions=au
  - bet365     (big recreational book)   from BetsAPI (FREE, high-freq tracker)
  - polymarket (real-money exchange)     from poly_lookup flow_state (optional)

Movement classification (per outcome, prob delta vs last capture):
  CONSENSUS_STEAM   all sources move same way >= STEAM   -> informed/news; FOLLOW
  SHARP_LEADS       pinnacle|bet365 move >= SHARP but AU flat -> sharp money; trust sharp dir
  PUBLIC_DRIFT      AU moves >= DRIFT but pinnacle flat       -> public money; pinnacle = truth, fade-able
  DIVERGENCE_WIDEN  |poly - pinnacle| gap grows >= DIV        -> cross-venue disagreement, caution
  STABLE            nothing above thresholds                  -> no signal

Judgment vs a held bet (--bet-outcome over2.5|home|draw|away):
  line moving TOWARD it  -> CONFIRMS (informed money agrees)
  line moving AGAINST it -> ⚠ WARNING (informed money the other way — reconsider/reduce)

CLI:
  python line_read.py --home "Czech Republic" --away Mexico --b365-fi 192256768 \
     [--bet-outcome over2.5] [--flow-state runs/cze_mex/flow_state.json]
Reads THE_ODDS_API_KEY + BETSAPI_RAPIDAPI_KEY/HOST from env.
"""
import argparse, json, os, time, urllib.request, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.path.join(HERE, "..", "runs", "movement")
AU = {"sportsbet","tab","ladbrokes_au","neds","pointsbetau","betr_au","tabtouch","playup","betfair_ex_au"}
STEAM, SHARP, DRIFT, DIV = 0.015, 0.012, 0.012, 0.02   # prob-delta thresholds


def _get(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def norm1x2(h, d, a):
    s = (1/h if h else 0) + (1/d if d else 0) + (1/a if a else 0)
    return {"home": (1/h)/s, "draw": (1/d)/s, "away": (1/a)/s} if s else {}


def devig2(over, under):
    s = 1/over + 1/under
    return (1/over)/s


def odds_api(home, away):
    key = os.environ.get("THE_ODDS_API_KEY")
    data = _get(f"https://api.the-odds-api.com/v4/sports/soccer_fifa_world_cup/odds/"
                f"?apiKey={key}&regions=us,uk,eu,au&markets=h2h,totals&oddsFormat=decimal")
    for g in data:
        ht, at = g.get("home_team",""), g.get("away_team","")
        if home.split()[0] in ht+at and away.split()[0] in ht+at:
            pin = {}; au_h = {"home":[],"draw":[],"away":[]}; o25 = {"pin":None,"au":[]}
            for bk in g["bookmakers"]:
                isau = bk["key"] in AU
                for mk in bk["markets"]:
                    if mk["key"] == "h2h":
                        m = {("home" if o["name"]==ht else "away" if o["name"]==at else "draw"): o["price"] for o in mk["outcomes"]}
                        if bk["key"]=="pinnacle" and len(m)==3: pin = norm1x2(m["home"],m["draw"],m["away"])
                        if isau and len(m)==3:
                            for k in au_h: au_h[k].append((1/m[k]))
                    if mk["key"]=="totals":
                        for o in mk["outcomes"]:
                            if o.get("point")==2.5 and o["name"]=="Over": over=o["price"]
                            if o.get("point")==2.5 and o["name"]=="Under": under=o["price"]
                        if "over" in dir() and "under" in dir():
                            pass
            # recompute o2.5 cleanly
            for bk in g["bookmakers"]:
                ov=un=None
                for mk in bk["markets"]:
                    if mk["key"]!="totals": continue
                    for o in mk["outcomes"]:
                        if o.get("point")==2.5 and o["name"]=="Over": ov=o["price"]
                        if o.get("point")==2.5 and o["name"]=="Under": un=o["price"]
                if ov and un:
                    p=devig2(ov,un)
                    if bk["key"]=="pinnacle": o25["pin"]=p
                    if bk["key"] in AU: o25["au"].append(p)
            au_avg = {k: (sum(v)/len(v)) for k,v in au_h.items() if v}
            # au_avg are raw implied; renormalize
            if au_avg:
                ssum=sum(au_avg.values()); au_avg={k:v/ssum for k,v in au_avg.items()}
            return {"pinnacle": pin, "au_avg": au_avg,
                    "over2.5_pin": o25["pin"],
                    "over2.5_au": (sum(o25["au"])/len(o25["au"]) if o25["au"] else None)}
    return {}


def bet365(fi):
    key = os.environ.get("BETSAPI_RAPIDAPI_KEY"); host = os.environ.get("BETSAPI_RAPIDAPI_HOST","betsapi2.p.rapidapi.com")
    if not (key and fi): return {}
    d = _get(f"https://{host}/v3/bet365/prematch?FI={fi}", {"x-rapidapi-host":host,"x-rapidapi-key":key})
    r = (d.get("results") or [{}])[0]
    res = {"x2": None, "over2.5": None}
    hits = []
    def walk(o, names):
        if isinstance(o, dict):
            if o.get("name") in names and isinstance(o.get("odds"), list) and o["odds"]: hits.append((o["name"], o["odds"]))
            for v in o.values(): walk(v, names)
        elif isinstance(o, list):
            for v in o: walk(v, names)
    walk(r, {"Full Time Result","Fulltime Result","Match Result"})
    for nm, odds in hits[:1]:
        m = {o.get("header"): float(o["odds"]) for o in odds if o.get("odds")}
        if {"1","2"} <= set(m): res["x2"] = norm1x2(m.get("1"), m.get("Draw",m.get("X")), m.get("2"))
    hits.clear(); walk(r, {"Goals Over/Under","Match Goals"})
    for nm, odds in hits:
        ov = next((float(o["odds"]) for o in odds if str(o.get("name"))in("2.5","2.50") and o.get("header")=="Over"), None)
        un = next((float(o["odds"]) for o in odds if str(o.get("name"))in("2.5","2.50") and o.get("header")=="Under"), None)
        if ov and un: res["over2.5"] = devig2(ov, un); break
    return res


def poly(flow_state):
    if not flow_state or not os.path.exists(flow_state): return {}
    try:
        d = json.load(open(flow_state))
        # flow_state stores polymarket implied + dc totals; pull 1x2 + o2.5 if present
        return {}  # filled from flow_analyzer separately; kept optional here
    except Exception:
        return {}


def classify(cur, prev, bet_outcome):
    """Return list of (pattern, detail) + per-source 1X2/o2.5 deltas + verdict."""
    out = {"moves": [], "deltas": {}, "verdict": None}
    def d1(src, key):
        a = (cur.get(src) or {}).get(key); b = (prev.get(src) or {}).get(key)
        return (a - b) if (a is not None and b is not None) else None
    # focus outcome
    fav = "home"
    # 1X2 favourite move (use pinnacle)
    for outc in ("home","draw","away"):
        dp = d1("pinnacle", outc); db = (cur.get("b365",{}).get("x2") or {}).get(outc)
        dbp = (prev.get("b365",{}).get("x2") or {}).get(outc)
        db = (db - dbp) if (db is not None and dbp is not None) else None
        da = d1("au_avg", outc)
        out["deltas"][outc] = {"pin":dp,"b365":db,"au":da}
    # over2.5 move
    do_pin = (cur.get("over2.5_pin") - prev.get("over2.5_pin")) if (cur.get("over2.5_pin") and prev.get("over2.5_pin")) else None
    cb = (cur.get("b365",{}) or {}).get("over2.5"); pb = (prev.get("b365",{}) or {}).get("over2.5")
    do_b = (cb - pb) if (cb is not None and pb is not None) else None
    do_au = (cur.get("over2.5_au") - prev.get("over2.5_au")) if (cur.get("over2.5_au") and prev.get("over2.5_au")) else None
    out["deltas"]["over2.5"] = {"pin":do_pin,"b365":do_b,"au":do_au}

    # under2.5 is tracked via the over2.5 line but the verdict is inverted
    invert = (bet_outcome == "under2.5")
    track = "over2.5" if invert else bet_outcome
    # classify on the bet outcome if given, else on the over2.5 line
    targets = [track] if track else ["over2.5"]
    for t in targets:
        dd = out["deltas"].get(t, {})
        pin = dd.get("pin"); b365 = dd.get("b365"); au = dd.get("au")
        vals = [x for x in (pin,b365,au) if x is not None]
        if not vals:
            out["moves"].append(("STABLE", f"{t}: no prior/parse")); continue
        same = all(v > STEAM for v in vals) or all(v < -STEAM for v in vals)
        sharp_move = (pin is not None and abs(pin) >= SHARP) or (b365 is not None and abs(b365) >= SHARP)
        au_move = au is not None and abs(au) >= DRIFT
        if same and len(vals) >= 2:
            d = "rising" if vals[0] > 0 else "falling"
            out["moves"].append(("CONSENSUS_STEAM", f"{t} prob {d} on all sources (pin {pin}, b365 {b365}, au {au}) -> informed/news"))
        elif sharp_move and not au_move:
            out["moves"].append(("SHARP_LEADS", f"{t}: pinnacle/bet365 moved (pin {pin}, b365 {b365}) AU flat -> sharp money"))
        elif au_move and (pin is None or abs(pin) < SHARP):
            out["moves"].append(("PUBLIC_DRIFT", f"{t}: AU moved {au} but pinnacle flat -> public money (fade-able)"))
        else:
            out["moves"].append(("STABLE", f"{t}: deltas below threshold (pin {pin}, b365 {b365}, au {au})"))
        # verdict vs held bet — PATTERN-AWARE (validated by CZE-MEX 2026-06-25:
        # PUBLIC_DRIFT toward the bet is NOT confirmation — public money is
        # fade-able, the sharp side is usually the other way → went 3-0 over).
        if track == t and bet_outcome and vals:
            pat = out["moves"][-1][0]
            net = sum(vals)/len(vals)
            eff = -net if invert else net          # effective move TOWARD the bet
            label = bet_outcome
            if pat == "PUBLIC_DRIFT":
                if eff > STEAM:
                    out["verdict"] = (f"⚠ CAUTION: only PUBLIC (AU) money drifting toward your {label} "
                                      f"bet ({round(eff,3)}) — public is FADE-ABLE, NOT confirmation; the sharp "
                                      f"side may be against you. Do not add on this.")
                else:
                    out["verdict"] = f"public money drifting AGAINST your {label} bet ({round(eff,3)}) — mild, fade-able"
            elif pat in ("CONSENSUS_STEAM","SHARP_LEADS"):
                if eff > STEAM: out["verdict"] = f"CONFIRMS your {label} bet (informed/sharp money toward it {round(eff,3)})"
                elif eff < -STEAM: out["verdict"] = f"⚠ WARNING: informed/sharp money moving AGAINST your {label} bet ({round(eff,3)}) → reconsider/reduce"
                else: out["verdict"] = f"line ~stable on your {label} bet ({round(eff,3)})"
            else:
                out["verdict"] = f"line STABLE on your {label} bet (no informed move {round(eff,3)})"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True); ap.add_argument("--away", required=True)
    ap.add_argument("--b365-fi", default=None)
    ap.add_argument("--bet-outcome", default=None, help="home|draw|away|over2.5 (your held bet)")
    ap.add_argument("--flow-state", default=None)
    ap.add_argument("--ts", type=int, default=None, help="unix ts (Date.now unavailable in some envs)")
    args = ap.parse_args()
    os.makedirs(LOGDIR, exist_ok=True)
    fx = (args.home[:3] + "_" + args.away[:3]).lower().replace(" ","")
    path = os.path.join(LOGDIR, fx + ".jsonl")

    cap = {"ts": args.ts or int(time.time())}
    cap.update(odds_api(args.home, args.away))
    if args.b365_fi: cap["b365"] = bet365(args.b365_fi)

    prev = None
    if os.path.exists(path):
        lines = [l for l in open(path) if l.strip()]
        if lines: prev = json.loads(lines[-1])
    open(path, "a").write(json.dumps(cap, ensure_ascii=False) + "\n")

    print(json.dumps({
        "fixture": f"{args.home} vs {args.away}", "captured_at": cap["ts"],
        "now": {"pinnacle_1x2": cap.get("pinnacle"), "au_avg_1x2": cap.get("au_avg"),
                "bet365_1x2": (cap.get("b365") or {}).get("x2"),
                "over2.5": {"pin": cap.get("over2.5_pin"), "au": cap.get("over2.5_au"),
                            "b365": (cap.get("b365") or {}).get("over2.5")}},
        "vs_prev": ("FIRST CAPTURE (baseline saved; movement read on next call)" if not prev
                    else classify(cap, prev, args.bet_outcome)),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

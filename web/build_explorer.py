"""Build the Deposit Beta Explorer page from the champion models.

Usage: python web/build_explorer.py [--check]
Reads web/explorer.template.html and writes web/deposit-beta-explorer.html, a single self-contained
file that the personal site copies in when it deploys. Run it after the champions, the data or the
scenarios change. --check writes nothing and exits 1 if the committed page is out of date.

What comes from the model (bank_plots.DATA_VINTAGE, champions under backtest.DEFAULT_SELECT):
  beta            long-run theta of the champion
  speedUp/Down    the explorer's one-parameter repricing speed, least squares against the champion's
                  own 200 bp ramp scenarios (projection/run_scenarios.py), k = 1..12
  cost, rest      last actual deposit rate, and the champion's base-scenario equilibrium
  mUp, mDn        change in the replayed deposit rate / change in FFT, over 2021Q4-2024Q2 and
                  2024Q2-last quarter. The replay is dynamic from 2021Q4 on actual FFT, with
                  full-sample coefficients, so it is not an out-of-sample test
  aUp, aDn        the same ratios for the actual deposit rate
The betas disclosed by the banks are typed into the template; they do not come from this project.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "projection"))
import project as pj  # noqa: E402

bt, bp = pj.bt, pj.bp
TEMPLATE, OUTPUT, MARK = HERE / "explorer.template.html", HERE / "deposit-beta-explorer.html", "/*__MODEL_DATA__*/null"
BANKS = {"First Horizon Bank": ("fhn", "First Horizon"), "Huntington National Bank": ("hban", "Huntington"),
         "KeyBank National Association": ("key", "KeyBank"),
         "Manufacturers and Traders Trust Company": ("mtb", "M&T")}
TROUGH, PEAK = pd.Period("2021Q4", "Q"), pd.Period("2024Q2", "Q")  # FFT turning points
SHOCK, RAMP_Q = 2.0, 4  # as in run_scenarios.py


def fit_speed(response, theta, sign):
    """Speed s minimising the squared gap between the explorer's path and the champion's (pp, k = 1..H)."""
    target = theta * sign * SHOCK * np.minimum(np.arange(1, len(response) + 1) / RAMP_Q, 1.0)

    def sse(s):
        c, path = 0.0, []
        for t in target:
            c += s * (t - c)
            path.append(c)
        return float(((np.array(path) - response) ** 2).sum())
    return min((round(s, 2) for s in np.arange(0.10, 1.001, 0.01)), key=sse)


def replay(p):
    """Champion's deposit rate from TROUGH on, iterated on actual FFT."""
    h = p.history
    q = pj.Projection(p.bank, p.model, h.loc[:TROUGH], p.params, p.y, p.x, p.lr if p.split_lambda else None)
    r = q.project(h.loc[TROUGH + 1:, p.x])
    return pd.concat([h.loc[[TROUGH], p.y], pd.Series(r["rate_pf_clean"].values, index=h.loc[TROUGH + 1:].index)])


def model_data():
    summary, estimates = bt.load_candidates()
    source = bp.load_source(pj.DEFAULTS["dependents"], pj.DEFAULTS["independents"])
    proj = pd.read_csv(bp.vfile("projection/output/scenarios/scenario_projections.csv"))
    banks = []
    for bank, (key, name) in BANKS.items():
        p = pj.Projection.champion(bank, estimates, summary, source)
        g = proj[proj["bank"] == bank]
        if set(g["model"]) != {" | ".join(p.model)} or set(g.loc[g["k"] == 0, "quarter"]) != {str(p.T)}:
            raise ValueError(f"{bank}: scenario_projections.csv is not from the current champion and data; "
                             "run projection/run_scenarios.py")
        if p.levels != [p.x]:
            raise ValueError(f"{bank}: the champion has separate up and down long-run betas; the page needs both")
        theta = p.lr[p.x]
        rate = g.pivot(index="k", columns="scenario", values="rate")
        gap = rate.sub(rate["base"], axis=0).loc[1:]
        x, actual, model = p.history[p.x], p.history[p.y], replay(p)

        def beta(y, a, b):
            return round(float((y[b] - y[a]) / (x[b] - x[a])), 3)
        banks.append({
            "id": key, "name": name, "beta": round(theta, 3),
            "speedUp": fit_speed(gap["up_ramp"].values, theta, 1),
            "speedDown": fit_speed(gap["down_ramp"].values, theta, -1),
            "cost": round(float(actual[p.T]), 2),
            "rest": round(float(g[(g["scenario"] == "base") & (g["k"] == g["k"].max())]["long_run_equilibrium"].iloc[0]), 2),
            "mUp": beta(model, TROUGH, PEAK), "mDn": beta(model, PEAK, p.T),
            "aUp": beta(actual, TROUGH, PEAK), "aDn": beta(actual, PEAK, p.T)})
    return {"asOf": str(p.T), "fedFunds": round(float(x[p.T]), 2), "vintage": bp.DATA_VINTAGE, "banks": banks}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the committed page is out of date")
    a = ap.parse_args(argv)
    template = TEMPLATE.read_text(encoding="utf-8")
    if template.count(MARK) != 1:
        raise ValueError(f"{TEMPLATE.name} must contain {MARK} exactly once")
    data = model_data()
    page = template.replace(MARK, json.dumps(data, indent=2, ensure_ascii=False))
    if a.check:
        ok = OUTPUT.exists() and OUTPUT.read_text(encoding="utf-8") == page
        print("up to date" if ok else f"{OUTPUT.name} is out of date: run python web/build_explorer.py")
        return 0 if ok else 1
    OUTPUT.write_text(page, encoding="utf-8", newline="\n")
    print(pd.DataFrame(data["banks"]).to_string(index=False), f"\nwrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""How much the feeder-head import moves per kW of each lever, measured from a run (drop B1, dev10).

The planner's import balance and the envelope hook of dev9 took -1 kW of import per kW of battery discharge, EV
curtailment or load shed. The development runs show otherwise: the feeder's loads depend on voltage, so a kW of
nominal load shed lowers the import by less than a kW. The gains are estimated by least squares on minute-to-minute
differences of the results file:

    d grid = -g_bess d(battery power, + discharge) + g_ev d(EV power) - g_dr d(load shed)
             + exogenous terms (PV, responsive base load, the two twins, uncontrolled EV) + c

Registered values (ch6_import_gains_R1.json) are fitted on CH5R17_C4_pv1_src7_w2 (Chapter 5, C4 at 222 V, fortnight
D, 7 MVA, PV x1), a run made before Chapter 6 and without any envelope. They hold for that cell only.

    python ch6_import_gains.py <results.csv> [--write]
"""
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
GAINS_FILE = os.path.join(HERE, "ch6_import_gains_R1.json")
LEVERS = ("bess_total_kw", "ev_actual_kw", "resp_dr_kw")
EXOGENOUS = ("pv_total_kw", "resp_base_kw", "sbrc_bldg_kw", "ent1_bldg_kw", "ev_uncontrolled_kw")


def fit(df):
    """Gains {bess, ev, dr} (kW of import per kW of lever, all positive) and the fit's statistics."""
    cols = [c for c in LEVERS + EXOGENOUS if c in df.columns]
    missing = [c for c in LEVERS + ("grid_kw",) if c not in df.columns]
    if missing:
        raise ValueError("columns missing: %s" % missing)
    d = df[["grid_kw"] + cols].astype(float).diff().dropna()
    X = np.column_stack([d[c].to_numpy() for c in cols] + [np.ones(len(d))])
    y = d["grid_kw"].to_numpy()
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    r = y - X @ beta
    b = dict(zip(cols + ["const"], (float(v) for v in beta)))
    gains = {"bess": -b["bess_total_kw"], "ev": b["ev_actual_kw"], "dr": -b["resp_dr_kw"]}
    stats = {"n": int(len(y)), "resid_sd_kw": float(r.std()), "r2": float(1.0 - r.var() / y.var()),
             "coefficients": b}
    return gains, stats


def load(path=None):
    reg = json.load(open(path or GAINS_FILE))
    g = reg["gains"]
    for k in ("bess", "ev", "dr"):
        if not 0.3 <= float(g[k]) <= 1.2:
            raise ValueError("gain %s = %s is outside the plausible range" % (k, g[k]))
    return {k: float(g[k]) for k in ("bess", "ev", "dr")}, reg


def pv_gain(path=None):
    """dev19 (the PV output cap): kW of feeder import per kW of PV output withheld. Taken from the same registered fit:
    minus the coefficient of pv_total_kw, which the fit carries as an exogenous term beside the three levers, rounded
    to 3 decimals as the gains are. A PV kW and a battery kW are both net injection; the fit gives 0.966 for each at
    7 MVA, PV x1."""
    reg = json.load(open(path or GAINS_FILE))
    g = round(-float(reg["stats"]["coefficients"]["pv_total_kw"]), 3)
    if not 0.3 <= g <= 1.2:
        raise ValueError("the PV gain %s is outside the plausible range" % g)
    return g


def building_gains(path=None):
    """dev20 (the HVAC lever): kW of feeder import per kW of building load at SBRC and at Enterprise 1. Taken from the
    same registered fit: the coefficients of sbrc_bldg_kw and ent1_bldg_kw (exogenous terms beside the three levers),
    rounded to 3 decimals as the gains are."""
    reg = json.load(open(path or GAINS_FILE))
    c = reg["stats"]["coefficients"]
    g = (round(float(c["sbrc_bldg_kw"]), 3), round(float(c["ent1_bldg_kw"]), 3))
    if not all(0.3 <= x <= 1.2 for x in g):
        raise ValueError("a building gain %s is outside the plausible range" % (g,))
    return g


if __name__ == "__main__":
    import pandas as pd
    path = sys.argv[1]
    g, st = fit(pd.read_csv(path))
    print(json.dumps({"gains": g, "stats": st}, indent=1))
    if "--write" in sys.argv:
        reg = {"gains": {k: round(v, 3) for k, v in g.items()}, "fitted_on": os.path.basename(path),
               "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest(), "stats": st,
               "cell": "7 MVA, PV x1", "note": "Least squares on minute differences; see the module text."}
        with open(GAINS_FILE, "w") as f:
            json.dump(reg, f, indent=1)
        print("wrote", GAINS_FILE)

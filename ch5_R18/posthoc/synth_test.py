"""Synthetic closed-loop test of recon_c3.py: drives the REAL C3Controller on a
linear plant with the measured K, writes results/ch5log CSVs with the columns
recon_c3.py reads, then the reconstruction must reproduce the logged need."""
import json
import sys

import os
from pathlib import Path as _P
sys.path.insert(0, os.environ.get("CH5_CODE", str(_P(__file__).resolve().parent.parent)))
import numpy as np
import pandas as pd

from vr_c3 import C3Config, C3Controller, PlantObservation
from vr_frontend import ConditioningConfig, FrontEndConfig

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
UNITS = {"sbrc": ("SBRC", 400), "mikecodd": ("MikeCodd", 110), "scispace": ("SciSpace", 110),
         "iaccel": ("iAccel", 110), "aiim": ("AIIM", 220), "central": ("Central", 110), "ent1": ("Ent1", 110)}
Kj = json.load(open(_P(os.environ.get("CH5_CODE", str(_P(__file__).resolve().parent.parent))) / "K_probe_src7_pv1.json"))
K = Kj["K"]
c3 = C3Controller(C3Config(enable_hvac=False), FrontEndConfig(), ConditioningConfig(), None, Kj)
rng = np.random.default_rng(1)
rows_r, rows_l = [], []
u_prev_applied = {}
T = 1200
for t in range(T):
    minute = 1440 + t
    dip = 8.0 * np.exp(-((t - 400) / 60.0) ** 2) + 30.0 * np.exp(-((t - 900) / 25.0) ** 2)
    base = {b: (227.0 - dip - 0.3 * i + rng.normal(0, 0.05)) / 250.0 for i, b in enumerate(BUSES)}
    vpre = {b: base[b] + sum(K[b][l] * u for l, u in u_prev_applied.items()) for b in BUSES}
    bg = {U: (-0.3 * kw if (t // 200) % 2 else 0.2 * kw) for _, (U, kw) in UNITS.items()}
    ev_unc = 60.0
    resp_base = 120.0
    obs = PlantObservation("summer", False, bg, {U: kw for _, (U, kw) in UNITS.items()},
                           {U: kw for _, (U, kw) in UNITS.items()}, {U: kw for _, (U, kw) in UNITS.items()},
                           ev_unc, resp_base, None, 0.0, None, 0.0, 0.0)
    dec = c3.decide(vpre, minute, obs)
    applied = {f"bess:{U}": dec.bess_target_kw[U] - bg[U] for _, (U, kw) in UNITS.items()}
    ev_kw = ev_unc * dec.ev_limit_pct / 100.0
    applied["ev"] = ev_unc - ev_kw
    c3.commit_applied(applied)
    u_now = dict(c3._u_prev)                     # what the engine will see next minute
    resp_kw = dec.resp_dr_frac * 0.30 * resp_base
    u_prev_applied = {k: v for k, v in applied.items()}
    u_prev_applied["resp_dr"] = resp_kw
    vfin = {b: base[b] + sum(K[b][l] * u for l, u in u_prev_applied.items()) for b in BUSES}
    L = dec.log
    rr = {"minute": minute, "state": dec.state, "resp_base_kw": resp_base, "tou_peak": 1}
    rr.update({f"v_{b}": vfin[b] for b in BUSES})
    rl = {"minute": minute, "severity": dec.severity, "ev_unc_kw": ev_unc, "ev_kw": ev_kw,
          "resp_dr_frac": dec.resp_dr_frac,
          "c3_need": json.dumps({b: round(v / 0.004, 4) for b, v in L.get("need_pu", {}).items()}),
          "c3_residual": json.dumps({b: round(v / 0.004, 4) for b, v in L.get("residual_need_pu", {}).items()}),
          "c3_alloc": json.dumps({f"{c['lever']}|{c['tag']}": c["alloc_kw"] for c in L.get("candidates", []) if c["alloc_kw"] > 0})}
    rl.update({f"vpre_{b}": vpre[b] for b in BUSES})
    for u, (U, kw) in UNITS.items():
        rl[f"bess_{u}_bg_kw"] = bg[U]
        rl[f"bess_{u}_pre_clip_kw"] = dec.bess_target_kw[U]
        rl[f"bess_{u}_clip_kw"] = 0.0
    rows_r.append(rr)
    rows_l.append(rl)
pd.DataFrame(rows_r).to_csv("synth_results.csv", index=False)
pd.DataFrame(rows_l).to_csv("synth_ch5log.csv", index=False)
print("states:", pd.Series([r["state"] for r in rows_r]).value_counts().to_dict())

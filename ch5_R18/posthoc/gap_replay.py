"""POST-HOC diagnostic (not part of any release; changes no verdict).
(1) gap between the voltages the supervisory front end reads (engine step 5,
    side-log vpre_*) and the final logged voltages (engine step 8, v_*);
(2) replay of the shared front end on both inputs.
Usage: python -I gap_replay.py RESULTS.csv CH5LOG.csv [max_minute]"""
import sys
import os
from pathlib import Path as _P
sys.path.insert(0, os.environ.get("CH5_CODE", str(_P(__file__).resolve().parent.parent)))
import numpy as np, pandas as pd
from vr_frontend import FrontEndConfig, SupervisoryFrontEnd

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
res_p, log_p = sys.argv[1], sys.argv[2]
mmax = int(sys.argv[3]) if len(sys.argv) > 3 else 10**9
UN = ["sbrc", "mikecodd", "scispace", "iaccel", "aiim", "central", "ent1"]
R = pd.read_csv(res_p, usecols=["minute", "state", "pv_curtail_kw", "inv_q_kvar", "hvac_dr"] + [f"v_{b}" for b in BUSES]
                + [f"bess_{u}_kw" for u in UN])
L0 = pd.read_csv(log_p, usecols=["minute"] + [f"bess_{u}_bg_kw" for u in UN])
L = pd.read_csv(log_p, usecols=["minute", "state"] + [f"vpre_{b}" for b in BUSES])
J = R.merge(L, on="minute", suffixes=("_res", "_log"))
J = J.merge(L0, on="minute")
J = J[(J.minute >= 1440) & (J.minute < mmax)].reset_index(drop=True)
print(f"rows {len(J)}  minutes {J.minute.min()}..{J.minute.max()}")
print("state columns identical (results vs side log):", bool((J.state_res == J.state_log).all()))
pre = J[[f"vpre_{b}" for b in BUSES]].to_numpy() * 250
fin = J[[f"v_{b}" for b in BUSES]].to_numpy() * 250
print(f"pre: max {np.nanmax(pre):.2f} V, min {np.nanmin(pre):.2f} V | final: max {np.nanmax(fin):.2f} V, min {np.nanmin(fin):.2f} V")
d_hi = pre.max(1) - fin.max(1); d_lo = pre.min(1) - fin.min(1)
for name, d in (("max-bus (pre - final)", d_hi), ("min-bus (pre - final)", d_lo)):
    q = np.nanpercentile(d, [1, 5, 50, 95, 99])
    print(f"{name}: p1 {q[0]:+.3f} p5 {q[1]:+.3f} p50 {q[2]:+.3f} p95 {q[3]:+.3f} p99 {q[4]:+.3f} V; max|.| {np.nanmax(np.abs(d)):.3f} V")
print("minutes pre<222 V:", int((pre.min(1) < 222).sum()), " final<222 V:", int((fin.min(1) < 222).sum()))
print("minutes pre>248 V:", int((pre.max(1) > 248).sum()), " final>248 V:", int((fin.max(1) > 248).sum()))
print("minutes with PV volt-watt curtailment > 0:", int((J.pv_curtail_kw > 1e-6).sum()))

def replay(V):
    fe = SupervisoryFrontEnd(FrontEndConfig())
    out = []
    for row in V:
        out.append(fe.step({b: float(v) / 250 for b, v in zip(BUSES, row)}).state)
    return np.array(out)
s_pre, s_fin = replay(pre), replay(fin)
logged = J.state_log.to_numpy()
agree = s_pre == logged
first_dis = np.where(~agree)[0]
print(f"replay on step-5 voltages vs logged state: {agree.mean()*100:.2f} % agree"
      + (f"; last disagreement at row {first_dis.max()} (minute {J.minute[first_dis.max()]})" if len(first_dis) else ""))
for nm, s in (("logged", logged), ("replay step-5", s_pre), ("replay final", s_fin)):
    vc = pd.Series(s).value_counts().to_dict()
    print(f"  {nm:14s}: " + ", ".join(f"{k} {v}" for k, v in sorted(vc.items())))

vw = J.pv_curtail_kw.to_numpy() > 1e-6
if vw.any():
    q = np.percentile(d_hi[vw], [5, 50, 95])
    print(f"minutes with volt-watt active: max-bus (pre - final) p5 {q[0]:+.2f} median {q[1]:+.2f} p95 {q[2]:+.2f} V;"
          f" curtailed kW there: median {np.median(J.pv_curtail_kw[vw]):.0f}, max {J.pv_curtail_kw[vw].max():.0f}")
    print(f"  corr(curtailed kW, pre-final gap) over those minutes: {np.corrcoef(J.pv_curtail_kw[vw], d_hi[vw])[0,1]:.3f}")
ov_pre, ov_fin = s_pre == "OVERVOLTAGE", s_fin == "OVERVOLTAGE"
print(f"OV minutes: replay step-5 {ov_pre.sum()}, replay final {ov_fin.sum()}, both {(ov_pre & ov_fin).sum()}; "
      f"entries into OV on step-5 replay: {int((ov_pre & ~np.roll(ov_pre, 1)).sum())}")
for nm, m in (("logged OV", logged == "OVERVOLTAGE"), ("logged UV", logged == "UNDERVOLTAGE")):
    if m.any():
        dev = sum((J[f"bess_{u}_kw"] - J[f"bess_{u}_bg_kw"]).to_numpy() for u in UN)
        print(f"{nm} ({m.sum()} min): battery dev vs schedule {dev[m].sum()/60:+.1f} kWh "
              f"(- = absorbed more), thermal off-baseline {int((J.hvac_dr.to_numpy()[m] != 0).sum())} min, "
              f"PV curtailed {J.pv_curtail_kw.to_numpy()[m].sum()/60:.1f} kWh, final vmax p50 {np.median(fin.max(1)[m]):.1f} max {fin.max(1)[m].max():.1f} V, "
              f"step-5 vmax p50 {np.median(pre.max(1)[m]):.1f} max {pre.max(1)[m].max():.1f} V")
if (logged == "NORMAL").all():
    print("NOTE: logged state is NORMAL throughout (no supervisory front end in this run); "
          "the agreement line above is not applicable - the step-5 replay is the would-be engagement.")

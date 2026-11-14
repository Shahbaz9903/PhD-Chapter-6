"""POST-HOC, EXPLORATORY diagnostic (7 Oct 2026). Not part of any release,
not part of the registered scoring; changes no verdict.

Reconstructs C3's per-bus requirement from logged data, following vr_c3.py
exactly (A3 of the controller spec):
  Vf_b   = Euler lag (a = 0.1) of the step-5 voltage vpre_b
  own_b  = sum_l K[b][l] * u_prev[l]  (u_prev = last minute's APPLIED deviations:
           batteries pre_clip - clip - bg; EV ev_unc - ev_kw; responsive DR
           frac * 0.30 * base when the previous minute was an event; thermal
           magnitude when allocated)
  eps_b  = Euler lag of own_b;  V_unc,b = Vf_b - eps_b
  gap_b  = 222 V - V_unc,b (UV);  need_b = s * gap_b  with s the LOGGED severity
The reconstruction is VALIDATED against the logged c3_need before anything is
read from it. Filters start at minute 1440 (warm-up not logged), so the first
SETTLE minutes are excluded from validation and statistics.

Usage: python -I recon_c3.py RESULTS.csv CH5LOG.csv K.json [week: 1|2]
"""
import json
import math
import sys

import numpy as np
import pandas as pd

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
UNITS = {"sbrc": "SBRC", "mikecodd": "MikeCodd", "scispace": "SciSpace",
         "iaccel": "iAccel", "aiim": "AIIM", "central": "Central", "ent1": "Ent1"}
A = 0.1
THR_UV = 222.0 / 250.0
SETTLE = 150
RESP_CAP = 0.30
WEEKS = {"1": (1440, 11520), "2": (11520, 21600)}


def jp(s, d):
    try:
        return json.loads(s) if isinstance(s, str) and s else d
    except ValueError:
        return d


def main(res_p, log_p, k_p, week="1"):
    R = pd.read_csv(res_p)
    L = pd.read_csv(log_p)
    keep = [c for c in L.columns if c not in R.columns or c == "minute"]
    J = R.merge(L[keep], on="minute", how="inner", validate="one_to_one").reset_index(drop=True)
    K = json.load(open(k_p))["K"]
    n = len(J)
    vpre = J[[f"vpre_{b}" for b in BUSES]].to_numpy()
    sev = J.severity.to_numpy()
    state = J.state.to_numpy()
    # applied deviations of each minute (what commit_applied stores)
    app = {}
    for u, U in UNITS.items():
        app[f"bess:{U}"] = (J[f"bess_{u}_pre_clip_kw"] - J[f"bess_{u}_clip_kw"] - J[f"bess_{u}_bg_kw"]).to_numpy()
    app["ev"] = (J.ev_unc_kw - J.ev_kw).to_numpy()
    resp = np.where(state != "NORMAL", J.resp_dr_frac.to_numpy() * RESP_CAP * J.resp_base_kw.to_numpy(), 0.0)
    therm = {"sbrc_hvac": np.zeros(n), "ent1_hvac": np.zeros(n)}
    for i, s in enumerate(J.c3_alloc):
        for key, kw in jp(s, {}).items():
            lev, tag = key.split("|")
            if lev in therm:
                therm[lev][i] = kw            # whole-mode magnitude, d = +1 in UV
    vf = vpre[0].copy()
    ef = np.zeros(len(BUSES))
    VUNC = np.full((n, len(BUSES)), np.nan)
    OWN = np.zeros((n, len(BUSES)))
    for i in range(n):
        if i > 0:
            vf = vf + A * (vpre[i] - vf)
            for j, b in enumerate(BUSES):
                own = 0.0
                for lev, arr in app.items():
                    k = K[b].get(lev, float("nan"))
                    if not math.isnan(k):
                        own += k * arr[i - 1]
                k = K[b].get("resp_dr", float("nan"))
                if not math.isnan(k):
                    own += k * resp[i - 1]
                for lev, arr in therm.items():
                    k = K[b].get(lev, float("nan"))
                    if not math.isnan(k):
                        own += k * arr[i - 1]
                OWN[i, j] = own
            ef = ef + A * (OWN[i] - ef)
        VUNC[i] = vf - ef
    gap = (THR_UV - VUNC) * 250.0                     # V, + = below 222 V
    need_rec = np.where((state == "UNDERVOLTAGE")[:, None] & (gap > 0), sev[:, None] * gap, 0.0)
    need_log = np.zeros_like(need_rec)
    for i, s in enumerate(J.c3_need):
        for b, v in jp(s, {}).items():
            need_log[i, BUSES.index(b)] = v
    a, b = WEEKS[week]
    W = (J.minute.to_numpy() >= max(a, J.minute.min() + SETTLE)) & (J.minute.to_numpy() < b)
    uv = W & (state == "UNDERVOLTAGE")
    err = np.abs(need_rec - need_log)[uv]
    print(f"week {week}: validation over {uv.sum()} UV minutes x 9 buses: max |need_rec - need_log| = {err.max():.4f} V;"
          f" share within 0.01 V: {np.mean(err <= 0.01)*100:.2f} %")
    vfin = J[[f"v_{bb}" for bb in BUSES]].to_numpy() * 250.0
    vmin = vfin.min(1)
    gmax = np.nanmax(np.where(gap > 0, gap, 0.0), axis=1)
    nmax = need_log.max(1)
    rmax = np.array([max(jp(s, {}).values()) if jp(s, {}) else 0.0 for s in J.c3_residual])
    def pct(x, q=(10, 50, 90)):
        return " ".join(f"p{p} {v:.2f}" for p, v in zip(q, np.percentile(x, q))) if len(x) else "n/a"
    print(f"UV minutes: s {pct(sev[uv])}")
    print(f"UV minutes: gap of uncontrolled V below 222 V, worst bus (V): {pct(gmax[uv])}")
    print(f"UV minutes: need s*gap (V): {pct(nmax[uv])};  withheld by s, (1-s)*gap (V): {pct(((1-sev)*gmax)[uv])}")
    print(f"UV minutes with gap > 0.5 V but s < 0.1: {int((uv & (gmax > 0.5) & (sev < 0.1)).sum())} of {uv.sum()}")
    low = uv & (vmin < 222)
    print(f"UV minutes with final vmin < 222 V: {low.sum()}; there: s {pct(sev[low])}; gap {pct(gmax[low])};"
          f" need {pct(nmax[low])}; residual {pct(rmax[low])}")
    tot_gap = gmax[uv].sum(); tot_need = nmax[uv].sum()
    print(f"sum over UV minutes: gap {tot_gap:.0f} V-min, need {tot_need:.0f} V-min (need/gap = {tot_need/max(tot_gap,1e-9)*100:.1f} %),"
          f" residual {rmax[uv].sum():.0f} V-min")
    # integrator ramp: minutes from each UV entry until s >= 0.5 (or exit)
    ent = np.where(W & (state == "UNDERVOLTAGE") & (np.roll(state, 1) != "UNDERVOLTAGE"))[0]
    rises = []
    for e in ent:
        j = e
        while j < n and state[j] == "UNDERVOLTAGE" and sev[j] < 0.5:
            j += 1
        rises.append((j - e, j < n and state[j] == "UNDERVOLTAGE"))
    reached = [r for r, ok in rises if ok]
    print(f"UV events: {len(ent)}; reached s >= 0.5 in {len(reached)}"
          + (f" (minutes to reach: {pct(np.array(reached))})" if reached else ""))
    # statutory blocks: timeline
    blk = J.minute.to_numpy() // 10
    vm = pd.DataFrame(vfin).groupby(blk).mean().min(axis=1)
    bad = [int(x) for x in vm.index[vm < 216] if a <= x * 10 < b]
    for x in bad:
        lo, hi = x * 10 - 30, x * 10 + 10
        sel = np.where((J.minute.to_numpy() >= lo) & (J.minute.to_numpy() < hi))[0]
        print(f"\n-- statutory UV block at minute {x*10} (day {x*10//1440}, {(x*10%1440)/60:.1f} h), block mean min {vm[x]:.1f} V")
        print(" minute  state  vmin_fin  vpre_min   s    gap   need  resid  alloc")
        for i in sel[::2]:
            al = jp(J.c3_alloc[i], {})
            als = ",".join(f"{k.split('|')[0].replace('bess:','')}:{v:.0f}" for k, v in al.items()) or "-"
            print(f" {J.minute[i]:6d} {state[i][:2]:>4s} {vmin[i]:8.1f} {vpre[i].min()*250:8.1f} {sev[i]:5.2f} {gmax[i]:5.2f} {nmax[i]:5.2f} {rmax[i]:5.2f}  {als}")


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    main(*sys.argv[1:5])

"""POST-HOC, EXPLORATORY diagnostic (7 Oct 2026). Not part of any release,
not part of the registered scoring; changes no verdict.

Question: during UNDERVOLTAGE minutes, what did a supervisory controller do,
what limited it, and where did the voltage end up?

Usage:
  python -I diag_uv.py LABEL RESULTS.csv CH5LOG.csv [LABEL RESULTS CH5LOG ...]
Writes nothing; prints one block per run and per week.

Definitions (all from logged data; nothing is re-simulated):
  UV minute       state == 'UNDERVOLTAGE' (the controller's own state)
  final vmin      min over the nine buses of the step-8 voltages v_*, x 250 V
  battery dev     sum_j (P_j - P_bg,j): + = more net injection than the
                  schedule (raises voltage in UV); kWh = kW-min / 60
  headroom        per unit, SoC-feasible discharge capability (adapter's
                  soc_capability formula, SoC of the PREVIOUS row = SoC at
                  decision time) minus max(P_bg, 0); fleet sum
  C3 columns      c3_need / c3_residual: per-bus requirement and residual in
                  V (adapter logs pu / 0.004); c3_alloc: lever|tag -> kW
"""
import json
import sys
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
UNITS = {"sbrc": (400, 600), "mikecodd": (110, 455), "scispace": (110, 455),
         "iaccel": (110, 455), "aiim": (220, 450), "central": (110, 455),
         "ent1": (110, 455)}                       # kw_rated, kwh_rated (engine)
SOC_MIN, SOC_MAX, ETA = 10.0, 95.0, 0.95
WEEKS = {"week 1": (1440, 11520), "week 2": (11520, 21600)}
HOUR_BINS = [(0, 7, "00-07"), (7, 10, "07-10"), (10, 15, "10-15"),
             (15, 17, "15-17"), (17, 22, "17-22"), (22, 24, "22-24")]


def jparse(s, default):
    if isinstance(s, str) and s:
        try:
            return json.loads(s)
        except ValueError:
            return default
    return default


def load(res_p, log_p):
    R = pd.read_csv(res_p)
    L = pd.read_csv(log_p)
    keep = [c for c in L.columns if c not in R.columns or c in ("minute",)]
    J = R.merge(L[keep], on="minute", how="inner", validate="one_to_one")
    assert (J.minute.diff().dropna() == 1).all(), "minutes not contiguous"
    return J


def headroom(J):
    tot = np.zeros(len(J))
    floor = {}
    for u, (kw, kwh) in UNITS.items():
        soc_prev = J[f"bess_{u}_soc"].shift(1).bfill().to_numpy()
        e_dis = (soc_prev - SOC_MIN - 1e-6) / 100.0 * kwh * ETA
        can = soc_prev > SOC_MIN + 0.5
        dis = np.where(can, np.clip(e_dis * 60.0, 0.0, kw), 0.0)
        bg = J[f"bess_{u}_bg_kw"].to_numpy()
        tot += np.maximum(0.0, dis - np.maximum(bg, 0.0))
        floor[u] = soc_prev <= SOC_MIN + 0.5
    return tot, floor


def block(J, label):
    out = []
    p = out.append
    uv = (J.state == "UNDERVOLTAGE").to_numpy()
    n = len(J)
    v = J[[f"v_{b}" for b in BUSES]].to_numpy() * 250.0
    vmin = v.min(axis=1)
    hod = (J.minute.to_numpy() % 1440) / 60.0
    peak = J.tou_peak.to_numpy().astype(bool)
    p(f"### {label}: {n} minutes, UV state {uv.sum()} min")
    p(f"final vmin < 222 V: {(vmin < 222).sum()} min (of which in UV state {(uv & (vmin < 222)).sum()});"
      f" < 216 V: {(vmin < 216).sum()} min")
    hb = []
    for a, b, nm in HOUR_BINS:
        m = (hod >= a) & (hod < b)
        hb.append(f"{nm}h UV {int((uv & m).sum())} / <222 {int(((vmin < 222) & m).sum())}")
    p("by hour: " + "; ".join(hb))
    p(f"UV minutes in TOU peak window: {int((uv & peak).sum())}; occupied 08-18h: {int((uv & (hod >= 8) & (hod < 18)).sum())}")
    if uv.sum() == 0:
        return out
    sev = J.severity.to_numpy()
    q = np.percentile(sev[uv], [10, 50, 90])
    p(f"severity in UV: p10 {q[0]:.2f} median {q[1]:.2f} p90 {q[2]:.2f}; share >= 0.35: {np.mean(sev[uv] >= 0.35)*100:.1f} %")

    # batteries
    P = np.stack([J[f"bess_{u}_kw"].to_numpy() for u in UNITS])
    B = np.stack([J[f"bess_{u}_bg_kw"].to_numpy() for u in UNITS])
    dev = (P - B).sum(axis=0)
    bg_fleet = B.sum(axis=0)
    p(f"battery dev vs schedule in UV: net {dev[uv].sum()/60:+.1f} kWh "
      f"(+ part {np.clip(dev[uv],0,None).sum()/60:.1f}, - part {np.clip(dev[uv],None,0).sum()/60:.1f}); "
      f"outside UV net {dev[~uv].sum()/60:+.1f} kWh")
    p(f"schedule (fleet P_bg) in UV: discharging {int((bg_fleet[uv] > 1).sum())} min, charging {int((bg_fleet[uv] < -1).sum())} min, ~0 {int((np.abs(bg_fleet[uv]) <= 1).sum())} min;"
      f" mean P_bg {bg_fleet[uv].mean():+.1f} kW")
    hr, floor = headroom(J)
    q = np.percentile(hr[uv], [10, 50, 90])
    p(f"fleet discharge headroom beyond schedule in UV (kW): p10 {q[0]:.0f} median {q[1]:.0f} p90 {q[2]:.0f};"
      f" headroom < 50 kW in {np.mean(hr[uv] < 50)*100:.1f} % of UV min")
    p("units at SoC floor in UV (% of UV min): " + ", ".join(f"{u} {np.mean(f[uv])*100:.0f}" for u, f in floor.items()))
    hr_low = uv & (vmin < 222)
    if hr_low.sum():
        q = np.percentile(hr[hr_low], [10, 50, 90])
        p(f"  same, minutes in UV with final vmin < 222 V: headroom p10 {q[0]:.0f} median {q[1]:.0f} p90 {q[2]:.0f} kW")
    # other levers
    ev_c = (J.ev_uncontrolled_kw - J.ev_actual_kw).to_numpy()
    p(f"EV curtailed in UV: {ev_c[uv].sum()/60:.1f} kWh; DR in UV: {J.resp_dr_kw.to_numpy()[uv].sum()/60:.1f} kWh;"
      f" thermal off-baseline minutes in UV: {int((J.hvac_dr.to_numpy()[uv] != 0).sum())}")

    # C3 decision columns
    if "c3_need" in J.columns:
        need = [jparse(s, {}) for s in J.c3_need]
        resid = [jparse(s, {}) for s in J.c3_residual]
        alloc = [jparse(s, {}) for s in J.c3_alloc]
        nmax = np.array([max(d.values()) if d else 0.0 for d in need])
        rmax = np.array([max(d.values()) if d else 0.0 for d in resid])
        has_need = uv & (nmax > 0)
        p(f"C3 requirement: UV minutes with any bus need {int(has_need.sum())}; "
          f"need max-bus (V) p50 {np.median(nmax[has_need]) if has_need.any() else float('nan'):.2f} "
          f"p90 {np.percentile(nmax[has_need], 90) if has_need.any() else float('nan'):.2f}")
        rr = has_need & (rmax > 0.05)
        p(f"C3 residual > 0.05 V (need NOT met by its own allocation): {int(rr.sum())} min "
          f"({rr.sum()/max(1,has_need.sum())*100:.1f} % of minutes with need)")
        # implied gap to 222 V of V_unc: need = s * gap
        with np.errstate(divide="ignore", invalid="ignore"):
            gap = np.where(sev > 1e-6, nmax / sev, np.nan)
        g = gap[has_need]
        g = g[np.isfinite(g)]
        if len(g):
            q = np.percentile(g, [10, 50, 90])
            p(f"implied gap of uncontrolled V below 222 V (need/s, max bus): p10 {q[0]:.2f} median {q[1]:.2f} p90 {q[2]:.2f} V")
        shortfall = np.clip(222.0 - vmin, 0, None)
        both = has_need & (vmin < 222)
        if both.any():
            p(f"in UV minutes with need AND final vmin < 222 V ({int(both.sum())} min): median need {np.median(nmax[both]):.2f} V,"
              f" median final shortfall {np.median(shortfall[both]):.2f} V, median residual {np.median(rmax[both]):.2f} V")
        akwh = defaultdict(float)
        amin = Counter()
        for i in np.where(uv)[0]:
            for k, kw in alloc[i].items():
                akwh[k.split("|")[0].split(":")[0] + "|" + k.split("|")[1]] += kw / 60.0
                amin[k.split("|")[1]] += 1
        p("C3 allocation in UV (kWh by lever-type|tag): " + ", ".join(f"{k} {v:.1f}" for k, v in sorted(akwh.items(), key=lambda x: -x[1])))
        p("C3 minutes with allocation by tag: " + ", ".join(f"{k} {v}" for k, v in amin.most_common()))
        none = has_need & np.array([len(a) == 0 for a in alloc])
        p(f"UV minutes with need but NO allocation: {int(none.sum())}")
        refc = Counter()
        for s in J.c3_refusals[uv]:
            for r in jparse(s, []):
                refc[(r.get("lever"), r.get("code"))] += 1
        p("refusals in UV (lever, code: count): " + (", ".join(f"{k[0]},{k[1]}: {v}" for k, v in refc.most_common()) or "none"))
        p(f"fallback minutes: {int((J.c3_fallback.to_numpy()[uv] > 0).sum())}; "
          f"unmeasured-bus need minutes: {int(sum(1 for s in J.c3_unmeasured[uv] if jparse(s, [])))}")
        exc = Counter()
        for s in J.excluded[uv] if "excluded" in J.columns else []:
            for k in jparse(s, {}):
                exc[k] += 1
        p("delivery-check exclusions active in UV (lever: minutes): " + (", ".join(f"{k}: {v}" for k, v in exc.most_common()) or "none"))
    return out


def main(argv):
    if len(argv) < 3 or len(argv) % 3:
        sys.exit(__doc__)
    for i in range(0, len(argv), 3):
        label, rp, lp = argv[i:i + 3]
        J = load(rp, lp)
        print(f"\n## {label}  ({rp.split('/')[-1]})")
        for wk, (a, b) in WEEKS.items():
            W = J[(J.minute >= a) & (J.minute < b)].reset_index(drop=True)
            if len(W):
                print("\n".join(block(W, f"{label} {wk}")))


if __name__ == "__main__":
    main(sys.argv[1:])

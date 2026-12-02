"""ch6_pvprobe.py: check P2 of the integrated C5 (dev19; CH6_RECORD.md 3au): the PV column of the voltage model.

The registered matrices have no PV lever. C5's PV cap uses, for each PV bus (11, 12 and 17), the measured column of
the battery at that bus (ch6_c5.C5Runtime._pv_columns). P2 measures the PV columns as the matrices themselves were
measured (Chapter 5 Block E, ch5_R18/build_k_probe.py): a probe run of controller C0 (Layer 1 only) with
--probe-every 5 on the smoke window, one per cell, in which the Chapter 5 adapter's probe (_probe: perturb, solve,
read the nine buses, restore, solve the base again) is followed in the same minute by the same probe of each PV bus.

The PV probe (installed at run time on ch5_adapter.Ch5Controller._probe; no Chapter 5 file is edited). In each probe
minute and for each PV bus whose available PV is at least 1 kW: the irradiance of every system at the bus is raised,
then lowered, by the same per-unit step d / (the bus's PV rating), so that the bus's PV changes by d kW (d = the
adapter's probe_kw, 50 kW), lowered no further than zero; the network is solved; the nine bus voltages are read; the
irradiance written for the minute is restored and the base solved again. dP is the solved change of the bus's PV
output (the PV systems' solved power, the same reading as the adapter's element_kw: + is injection). The inverters'
reactive power is held, as in every probe of the matrices. Rows go to the adapter's probe log with lever "pv:<bus>".

Scoring (score): the median of dV_b / dP over the probe minutes with |dP| >= 10 kW, both directions (the registered
estimator, build_k_probe.coefficients), in volts per kW, against the column C5 uses for that bus at that cell. The
pass mark is Chapter 5's Gate 4 rule: own-bus term within 5 % and every cross term within 0.05 times the own-bus
term (absolute). The same run's battery probes are reported beside it.
"""
import json
import os

import numpy as np

BUSES = ("2", "4", "10", "11", "12", "13", "14", "16", "17")
VBASE = 250.0
MIN_DP = 10.0
MIN_PV_KW = 1.0
TOL_OWN = 0.05
TOL_CROSS = 0.05
MIN_SAMPLES = 30


class PVProbe:
    """Run-time PV probe. install(cosim, adapter_module) after the engine module is loaded."""

    def __init__(self):
        self.pu_now = None             # the irradiance the engine wrote for the current minute (get_all_pu's output)
        self.pv = None                 # the engine's PVInterpolator instance
        self.n_rows = 0
        self.n_skipped = 0

    def install(self, cosim, adm):
        hk = self
        cls = cosim.PVInterpolator
        orig_pu = cls.get_all_pu

        def get_all_pu(self_pv, abs_minute):
            out = orig_pu(self_pv, abs_minute)
            hk.pv, hk.pu_now = self_pv, dict(out)
            return out
        cls.get_all_pu = get_all_pu
        orig_probe = adm.Ch5Controller._probe
        element_kw = adm.element_kw
        res = getattr(cosim, "_resolve", lambda x: x)

        def probe(self_ad, minute, dss, v_base, bess_list, ev_kw, resp_mgr, actual):
            out = orig_probe(self_ad, minute, dss, v_base, bess_list, ev_kw, resp_mgr, actual)
            hk._probe_pv(self_ad, minute, dss, v_base, lambda n: element_kw(dss, "PVSystem.%s" % n, res))
            return out
        adm.Ch5Controller._probe = probe
        return {"pv_probe": True, "min_pv_kw": MIN_PV_KW}

    def _probe_pv(self, ad, minute, dss, v_base, pv_kw):
        if self.pv is None or self.pu_now is None:
            self.n_skipped += 1
            return
        pv, pu, d = self.pv, self.pu_now, float(ad.probe_kw)
        for bus in sorted(set(pv.bus_map.values()), key=lambda b: (len(b), b)):
            names = [n for n in pv.kva_map if pv.bus_map[n] == bus]
            rating = sum(pv.kva_map[n] for n in names)
            avail = sum(pu[n] * pv.kva_map[n] for n in names)
            if avail < MIN_PV_KW or rating <= 0:
                continue
            p0 = sum(pv_kw(n) for n in names)
            for sign in (+1, -1):
                new = {n: max(0.0, pu[n] + sign * d / rating) for n in names}
                for n in names:
                    dss.update_pv_irrad(n, new[n])
                dss.solve()
                v = dss.get_voltages_pu()
                dp = sum(pv_kw(n) for n in names) - p0
                for n in names:
                    dss.update_pv_irrad(n, pu[n])
                dss.solve()                                   # re-anchor at the base, as the adapter's probe does
                row = {"minute": minute, "lever": "pv:%s" % bus, "dir": sign,
                       "dp_written_kw": sum((new[n] - pu[n]) * pv.kva_map[n] for n in names), "dp_inj_kw": dp}
                row.update({"dv_%s" % b: v.get(b, float("nan")) - v_base.get(b, float("nan")) for b in v_base})
                row.update({"v0_%s" % b: v_base.get(b) for b in v_base})
                ad.probe_rows.append(row)
                self.n_rows += 1


def medians(probe, lever):
    """{bus: (median V/kW, n)} for one lever of a probe log (pandas DataFrame), by the registered estimator."""
    g = probe[(probe["lever"] == lever) & (probe["dp_inj_kw"].abs() >= MIN_DP)]
    out = {}
    for b in BUSES:
        col = "dv_%s" % b
        if col not in g:
            continue
        c = (g[col] / g["dp_inj_kw"]).replace([np.inf, -np.inf], np.nan).dropna()
        if len(c):
            out[b] = (float(c.median()) * VBASE, int(len(c)))
    return out


def judge(meas, ref, own_bus):
    """Gate 4's rule: (pass, own-bus relative error, cross terms outside the tolerance). meas, ref: {bus: V/kW}."""
    if own_bus not in meas or own_bus not in ref or ref[own_bus] == 0:
        return False, None, None
    e = abs(meas[own_bus] / ref[own_bus] - 1.0)
    bad = [b for b in BUSES if b != own_bus and b in meas and b in ref
           and abs(meas[b] - ref[b]) > TOL_CROSS * abs(ref[own_bus])]
    missing = [b for b in BUSES if b not in meas]
    return (e <= TOL_OWN and not bad and not missing), e, bad + ["missing:" + b for b in missing]


def score(probe, k_file, cell):
    """P2 at one cell: probe (DataFrame of a probe log with PV rows), k_file (the cell's registered matrix)."""
    import ch6_kmap
    K = ch6_kmap.load(k_file)
    buses = [str(b) for b in K["buses"]]
    lev = list(K["levers"])
    Km = np.asarray(K["K"], float)
    at = {"11": ["bess:iAccel"], "12": ["bess:MikeCodd", "bess:SciSpace"], "17": ["bess:SBRC"]}
    out = {"cell": cell, "k_file": os.path.basename(k_file), "buses": {}, "pass": True}
    for bus, bl in at.items():
        ref = dict(zip(buses, Km[:, [lev.index(x) for x in bl]].mean(axis=1)))
        m = medians(probe, "pv:%s" % bus)
        n_min = min((x[1] for x in m.values()), default=0)
        meas = {b: x[0] for b, x in m.items()}
        same_run = {}
        for x in bl:
            mb = medians(probe, x)
            for b, y in mb.items():
                same_run.setdefault(b, []).append(y[0])
        same_run = {b: float(np.mean(v)) for b, v in same_run.items()}
        ok, e, bad = judge(meas, ref, bus) if n_min >= MIN_SAMPLES else (False, None, ["fewer than %d samples" % MIN_SAMPLES])
        out["buses"][bus] = {"pass": bool(ok), "samples_min": n_min, "own_rel_error": e, "outside": bad,
                             "measured_v_per_kw": meas, "column_used_v_per_kw": ref,
                             "same_run_battery_v_per_kw": same_run, "battery_levers": bl}
        out["pass"] &= bool(ok)
    return out


def measured_columns(result, buses_order):
    """pv_k for C5 ({bus: [V/kW in the matrix's bus order]}) from score()'s result, for the buses that failed P2."""
    out = {}
    for bus, r in result["buses"].items():
        if not r["pass"] and r["samples_min"] >= MIN_SAMPLES and all(b in r["measured_v_per_kw"] for b in buses_order):
            out[bus] = [float(r["measured_v_per_kw"][b]) for b in buses_order]
    return out


if __name__ == "__main__":
    import argparse
    import pandas as pd
    import ch6_kmap
    ap = argparse.ArgumentParser(description="Score P2 from PV probe logs (one per cell)")
    ap.add_argument("logs", nargs="+", help="<tag>_probelog.csv of a PV probe run (DEV_PVPROBE_src<S>_pv<P>_...)")
    ap.add_argument("--out", required=True, help="the verdict file to write (JSON); refused if it exists")
    a = ap.parse_args()
    if os.path.exists(a.out):
        raise SystemExit("%s exists; nothing is overwritten" % a.out)
    res = []
    for lp in a.logs:
        base = os.path.basename(lp)
        src = int(base.split("_src")[1].split("_")[0])
        pv = int(base.split("_pv")[1].split("_")[0])
        r = score(pd.read_csv(lp), ch6_kmap.k_file(src, pv), "%d MVA, PV x%d" % (src, pv))
        import hashlib
        r["probe_log"] = base
        r["probe_log_sha256"] = hashlib.sha256(open(lp, "rb").read()).hexdigest()
        res.append(r)
        for bus, x in r["buses"].items():
            print("%-16s PV bus %-3s %s  own-bus error %s  samples %d  outside: %s"
                  % (r["cell"], bus, "PASS" if x["pass"] else "FAIL",
                     "n/a" if x["own_rel_error"] is None else "%.1f %%" % (100 * x["own_rel_error"]),
                     x["samples_min"], x["outside"] or "none"))
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"check": "P2 (CH6_RECORD.md 3au)", "cells": res, "pass": all(r["pass"] for r in res)}, f, indent=1)
    print("P2: %s; written %s" % ("PASS" if all(r["pass"] for r in res) else "NOT PASSED", a.out))

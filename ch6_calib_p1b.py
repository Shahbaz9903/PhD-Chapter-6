"""ch6_calib_p1b.py: the calibrations of registration Part 1b Section 9, made after Part 1b is on OSF.

    python ch6_calib_p1b.py backoffs --part1b-deposited TIME   second calibration of the back-offs (Section 7)
                                                               -> ch6_backoffs_R1.json
    python ch6_calib_p1b.py gains --part1b-deposited TIME      import gains at 9 and 25 MVA -> ch6_import_gains_cells_R1.json
    python ch6_calib_p1b.py export --part1b-deposited TIME     export limit at 25 MVA, PV x9 -> ch6_envelope_export_R1.json
    python ch6_calib_p1b.py qguard --part1b-deposited TIME     inverter check at 25 MVA, PV x9 -> ch6_qguard_R1.json
    python ch6_calib_p1b.py check-gate1b                       reproduce gate 1b's registered tables with this module's
                                                               residual code, through gate 1b's forecaster and through
                                                               the decay path with tau infinite (a check of the code)

Folders: --results (the results folder; default the release's), --engine and --config (g2b_engine.py and
vr_config_week.py, read as text and checked against the Chapter 5 manifest), --out (where the file is written;
default this folder). A file is written once; a later call recomputes and must find the same values, or it stops.

Second calibration (Part 1b Section 7). Plant: the Chapter 5 run of C4 on D at 220 V, 7 MVA, PV x1
(CH5R17_C4_pv1_src7_w2_uv220; record C-55). The planner's no-action reference: the batteries idle, EV demand
uncurtailed, no load shed; the HVAC levers as realised (C5 does not move them). For each minute the no-action voltage
is reconstructed by ch6_v0fc.reconstruct with K times the realised levers less the reference and the headroom with
the batteries idle; forecasts are issued by ch6_v0fc.forecast at gate 1b's issue minutes, for the forecaster without
the anchor decay and for the one with tau = 2 h; residuals and tables are formed exactly as gate 1b forms them
(ch6_gates_1b.residuals and tables), at alpha = 0.05 by lead band and time-of-day block and at alpha = 0.01.
"""
import argparse
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
BACKOFFS_OUT = "ch6_backoffs_R1.json"
GAINS_OUT = "ch6_import_gains_cells_R1.json"
EXPORT_OUT = "ch6_envelope_export_R1.json"
QGUARD_OUT = "ch6_qguard_R1.json"
QGUARD_RUNS = {"src25_pv9": ("CH5R16_C4_pv9_src25_w2", 25, 9)}
PLANT_RUN = "CH5R17_C4_pv1_src7_w2_uv220"
GAIN_RUNS = {"src9_pv1": "CH5R17_C4_pv1_src9_w2", "src25_pv9": "CH5R16_C4_pv9_src25_w2"}
EXPORT_RUN = "CH5R16_C4_pv9_src25_w2"
FORECASTERS = {"decay_none": None, "decay_2h": 2.0}
EXPORT_ROUND_KW = 100.0


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def idle_reference(inj, levers, ev_uncontrolled):
    """Injections of the planner's no-action reference (module text), same layout as ch6_kmap.injections."""
    ref = np.array(inj, float, copy=True)
    for j, lev in enumerate(levers):
        if lev.startswith("bess:") or lev == "resp_dr":
            ref[:, j] = 0.0
        elif lev == "ev":
            ref[:, j] = -np.asarray(ev_uncontrolled, float)
    return ref


def idle_headroom(H, units, const):
    """Headroom with every battery idle; the PV units' headroom as realised."""
    import ch6_vmodel as M
    H0 = np.array(H, float, copy=True)
    for i, u in enumerate(units):
        if u["kind"] == "bess":
            H0[:, i] = M.battery_headroom(np.zeros(len(H0)), u["kva"], const["qmax_frac"])
    return H0


def residuals(v_obs, pred, H, H0, v0_hist, minute0, units, s, curve, tau_h=None, chunk=4):
    """ch6_gates_1b.residuals with the forecaster's anchor decay tau_h (None = gate 1b's forecaster). With tau_h None
    it calls gate 1b's own function; otherwise the same function with ch6_v0fc.forecast given tau_h."""
    import ch6_gates_1b as G
    import ch6_v0fc as F
    if tau_h is None:
        return G.residuals(v_obs, pred, H, H0, v0_hist, minute0, units, s, curve, chunk=chunk)
    orig = F.forecast

    def fc(v0, m0, t, last, tau_h_=None):
        return orig(v0, m0, t, last, tau_h=tau_h)
    F.forecast = fc
    try:
        return G.residuals(v_obs, pred, H, H0, v0_hist, minute0, units, s, curve, chunk=chunk)
    finally:
        F.forecast = orig


def _tables(r, alpha):
    import ch6_gates_1b as G
    t = G.tables(r[0], r[1], r[2], r[3], alpha)
    return {"beta_lo": np.asarray(t["beta_lo"], float).round(6).tolist(),
            "beta_hi": np.asarray(t["beta_hi"], float).round(6).tolist(),
            "n": np.asarray(t["n"]).tolist(), "pooled_lo": np.asarray(t["pooled"]).tolist(),
            "pooled_hi": np.asarray(t["pooled_hi"]).tolist()}


def _inputs(results, engine, config):
    import ch6_gates_vmodel as GV
    K, units, const, curve = GV.inputs(engine, config)
    model = GV.load_model(GV.MODEL_FILE)
    return K, units, const, curve, np.asarray(model["s_v_per_kvar"], float)


def backoffs(results, engine, config):
    """The second calibration (module text). Returns the record to write."""
    import ch6_gates_vmodel as GV
    import ch6_gates_logs as GL
    import ch6_tighten as T
    import ch6_v0fc as F
    import ch6_vmodel as M
    from ch6_fortnights import ALL
    K, units, const, curve, s = _inputs(results, engine, config)
    GL._meta_check(results, PLANT_RUN, "C4")
    c4 = GV.read_run(results, PLANT_RUN, K, units, const)
    ref = idle_reference(c4["inj"], K["levers"], c4["pair"]["ev_uncontrolled_kw"])
    pred = GL.predicted_change(c4["inj"], ref, K["K"])
    H0 = idle_headroom(c4["H"], units, const)
    v0 = F.reconstruct(c4["v"], pred, c4["H"], H0, units, s, curve)
    back = M.predict(v0, pred, c4["H"], H0, units, s, curve)[0]
    err = float(np.abs(back - c4["v"]).max())
    if err > 1e-6:
        raise ValueError("the reconstruction does not invert M1 on the plant run (largest difference %.2e V)" % err)
    d0 = ALL["D"]["start_min"]
    out = {"what": "registration Part 1b Section 7: second calibration of the back-offs, uncapped",
           "plant_run": PLANT_RUN, "plant_results_sha256": c4["sha"], "reference": "batteries idle, EV uncurtailed, no shed",
           "model_file_sha256": _sha(GV.MODEL_FILE), "lead_edges_h": list(T.LEAD_EDGES_H),
           "tod_edges_h": list(T.TOD_EDGES_H), "reconstruction_check_v": err}
    for key, tau in FORECASTERS.items():
        r = residuals(c4["v"], pred, c4["H"], H0, v0, d0, units, s, curve, tau_h=tau)
        out[key] = {"tau_h": tau, "issues": int(r[4]), "pairs": int(len(r[2])),
                    "alpha_0.05": _tables(r, 0.05), "alpha_0.01": _tables(r, 0.01)}
        del r
    body = json.dumps({k: out[k] for k in FORECASTERS}, sort_keys=True).encode()
    out["sha256_of_tables"] = hashlib.sha256(body).hexdigest()
    return out


def check_gate1b(results, engine, config, registered=None):
    """Gate 1b's tables recomputed through residuals() and _tables() with gate 1b's own inputs (the C1 run's levers and
    headroom): must equal ch6_backoffs_1b.json to 1e-6 V. Returns the largest difference."""
    import ch6_gates_vmodel as GV
    import ch6_gates_logs as GL
    import ch6_v0fc as F
    from ch6_fortnights import ALL
    K, units, const, curve, s = _inputs(results, engine, config)
    c1 = GV.read_run(results, GL.C1_RUN, K, units, const)
    c4 = GV.read_run(results, PLANT_RUN, K, units, const)
    pred = GL.predicted_change(c4["inj"], c1["inj"], K["K"])
    v0 = F.reconstruct(c4["v"], pred, c4["H"], c1["H"], units, s, curve)
    reg = registered or json.load(open(os.path.join(HERE, "ch6_backoffs_1b.json")))
    worst = 0.0
    for tau in (None, float("inf")):                 # gate 1b's own forecaster, then the decay path (weight exactly 1)
        r = residuals(c4["v"], pred, c4["H"], c1["H"], v0, ALL["D"]["start_min"], units, s, curve, tau_h=tau)
        for a in ("0.05", "0.01"):
            t = _tables(r, float(a))
            for side in ("beta_lo", "beta_hi"):
                worst = max(worst, float(np.abs(np.asarray(t[side]) - np.asarray(reg["alpha_" + a][side])).max()))
        del r
    return worst


def _complete(results, run):
    """The run's metadata must say complete (Chapter 5 runs at any cell)."""
    p = os.path.join(results, run + "_meta.json")
    with open(p, "r", encoding="utf-8") as f:
        st = json.load(f).get("status")
    if st != "complete":
        raise ValueError("%s is not complete (%s)" % (run, st))


def qguard(results, engine, config):
    """Part 1b Section 9 item 4: the inverter model with the PV ratings at the cell's PV scale, against the logged
    total inverter reactive power of the cell's C4 run of D (gate 1c's guard marks)."""
    import ch6_gates_vmodel as GV
    import ch6_kmap
    import ch6_vmodel as M
    out = {"what": "registration Part 1b Section 9 item 4: inverter check at PV scales other than 1",
           "marks_kvar": {"median": GV.Q_GUARD_MEDIAN, "p95": GV.Q_GUARD_P95}, "cells": {}}
    curve = M.curve_in_force(config)
    for cell, (run, src, pv) in QGUARD_RUNS.items():
        _complete(results, run)
        K = ch6_kmap.load(ch6_kmap.k_file(src, pv))
        units, const = M.inverter_units(engine, K["buses"])
        for u in units:
            if u["kind"] == "pv":
                u["kvas"] = tuple(float(k) * pv for k in u["kvas"])
        rr = GV.read_run(results, run, K, units, const)
        med, p95 = GV.q_guard(rr, units, curve)
        out["cells"][cell] = {"run": run, "results_sha256": rr["sha"], "pv_scale": pv, "median_kvar": med,
                              "p95_kvar": p95, "pass": bool(med <= GV.Q_GUARD_MEDIAN and p95 <= GV.Q_GUARD_P95)}
        print("[calib] inverter check %s on %s: median %.2f kvar, 95th percentile %.2f kvar: %s"
              % (cell, run, med, p95, "PASS" if out["cells"][cell]["pass"] else "FAIL"))
    return out


def gains(results):
    import pandas as pd
    import ch6_import_gains as IG
    out = {"what": "registration Part 1b Section 9: import gains at 9 and 25 MVA, by ch6_import_gains.fit", "cells": {}}
    for cell, run in GAIN_RUNS.items():
        _complete(results, run)
        p = os.path.join(results, run + "_results.csv")
        g, st = IG.fit(pd.read_csv(p))
        gr = {k: round(v, 3) for k, v in g.items()}
        for k, v in gr.items():
            if not 0.3 <= v <= 1.2:
                raise ValueError("gain %s = %s at %s is outside the plausible range of ch6_import_gains.load" % (k, v, cell))
        out["cells"][cell] = {"gains": gr, "fitted_on": run + "_results.csv", "sha256": _sha(p), "stats": st}
    return out


def export_limit(results):
    """Part 1b Section 9 item 3: the 95th percentile of the feeder-head export of the C4 run of D at 222 V, 25 MVA,
    PV x9, over every minute of D, rounded down to a multiple of 100 kW; a flat export limit, no import limit, no
    step-down."""
    import pandas as pd
    import ch6_envelope as EN
    from ch6_fortnights import ALL
    if os.path.isfile(os.path.join(results, EXPORT_RUN + "_meta.json")):
        _complete(results, EXPORT_RUN)
    p = os.path.join(results, EXPORT_RUN + "_results.csv")
    d = pd.read_csv(p, usecols=["minute", "grid_kw"])
    w = ALL["D"]
    d = d[(d.minute >= w["start_min"]) & (d.minute < w["end_min"])]
    if len(d) != w["end_min"] - w["start_min"] or d.minute.duplicated().any() or not np.isfinite(d.grid_kw).all():
        raise ValueError("%s does not hold every minute of D exactly once with finite values" % EXPORT_RUN)
    exp = np.maximum(0.0, -d.grid_kw.to_numpy(float))
    p95 = float(np.percentile(exp, 95.0, method="higher"))
    lim = float(np.floor(p95 / EXPORT_ROUND_KW) * EXPORT_ROUND_KW)
    params = json.loads(json.dumps(EN.PARAMS))
    params.update({"levels_kw": {"export": EN.EXPORT_NONE_KW}, "export_kw": lim,
                   "approved": "registration Part 1b Section 9 (rule); computed by ch6_calib_p1b.py"})
    params["stepdown"]["per_week"] = 0
    env = EN.Envelope("export", params)
    return {"params": params, "sha256": {"export": env.digest()}, "fitted_on": EXPORT_RUN + "_results.csv",
            "results_sha256": _sha(p), "export_p95_kw": p95, "export_limit_kw": lim,
            "note": "export runs are not made if the limit is 0 kW (Part 1b Section 9)"}


def _inputs_registered(engine, config):
    """None if g2b_engine.py and vr_config_week.py have the SHA-256 the Chapter 5 manifest registers, else a message."""
    import run_ch6
    ch5_guard, _ = run_ch6.load_ch5()
    man = ch5_guard.load_manifest()
    for path, name in ((engine, "g2b_engine.py"), (config, "vr_config_week.py")):
        want = man["inputs"][name]["sha256"]
        if not os.path.isfile(path) or _sha(path) != want:
            return "%s is not the registered %s (want SHA-256 %s...)" % (path, name, want[:12])
    return None


def _write_once(path, rec, keys):
    if os.path.isfile(path):
        old = json.load(open(path))
        if json.dumps({k: old.get(k) for k in keys}, sort_keys=True) != json.dumps({k: rec.get(k) for k in keys}, sort_keys=True):
            print("[calib] STOP: %s exists and the recomputed values differ. Nothing was written." % path)
            return 1
        print("[calib] %s exists; recomputed and equal" % path)
        return 0
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    os.replace(path + ".tmp", path)
    print("[calib] wrote %s (SHA-256 %s)" % (path, _sha(path)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="the calibrations of registration Part 1b Section 9")
    ap.add_argument("what", choices=("backoffs", "gains", "export", "qguard", "check-gate1b"))
    ap.add_argument("--part1b-deposited", default=None, help="the time the author gave for the Part 1b deposit")
    ap.add_argument("--results", default=os.path.join(os.path.dirname(HERE), "OpenDSS_CSV_Exports", "results"))
    ap.add_argument("--engine", default=os.path.join(os.path.dirname(HERE), "g2b_engine.py"))
    ap.add_argument("--config", default=os.path.join(os.path.dirname(HERE), "vr_config_week.py"))
    ap.add_argument("--out", default=HERE)
    a = ap.parse_args(argv)
    if a.what == "check-gate1b":
        w = check_gate1b(a.results, a.engine, a.config)
        print("[calib] gate 1b's tables recomputed by this module's code: largest difference %.2e V (%s)"
              % (w, "equal" if w <= 1e-6 else "NOT EQUAL"))
        return 0 if w <= 1e-6 else 1
    if not a.part1b_deposited:
        print("[calib] ABORT: the calibrations are made only after Part 1b is on OSF; give --part1b-deposited TIME")
        return 2
    if a.what == "backoffs":
        bad = _inputs_registered(a.engine, a.config)
        if bad:
            print("[calib] ABORT: %s" % bad)
            return 2
        rec = backoffs(a.results, a.engine, a.config)
        keys = list(FORECASTERS) + ["plant_results_sha256", "sha256_of_tables"]
        path = os.path.join(a.out, BACKOFFS_OUT)
    elif a.what == "qguard":
        bad = _inputs_registered(a.engine, a.config)
        if bad:
            print("[calib] ABORT: %s" % bad)
            return 2
        rec = qguard(a.results, a.engine, a.config)
        keys = ["cells"]
        path = os.path.join(a.out, QGUARD_OUT)
    elif a.what == "gains":
        rec = gains(a.results)
        keys = ["cells"]
        path = os.path.join(a.out, GAINS_OUT)
    else:
        rec = export_limit(a.results)
        keys = ["params", "sha256", "results_sha256"]
        path = os.path.join(a.out, EXPORT_OUT)
    rec["part1b_deposited_given"] = a.part1b_deposited
    return _write_once(path, rec, keys)


if __name__ == "__main__":
    sys.exit(main())

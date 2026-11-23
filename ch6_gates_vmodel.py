"""Gate 1c (third addendum to registration Part 0): the voltage model M1 with the reactive response of Layer 1.

fit_model()  fits the reactive coefficients on the C1 run and the four C4 runs of the development fortnight
             (the fitting set; these runs had been seen when the addendum was written).
gate1c()     checks the frozen model on the four C4R runs of the development fortnight, whose voltages had not
             been compared with the C1 run when the addendum was written, against the marks of Part 0.

Read only. The model itself is ch6_vmodel.py; its frozen coefficients are in ch6_vmodel_R1.json.
"""
import json
import os

import numpy as np
import pandas as pd

import ch6_kmap
import ch6_runs
import ch6_vmodel as M
from ch6_gates_logs import (C1_RUN, G1A_ACTIVE_V, G1A_MEDIAN_V, G1A_MIN_CELL, G1A_P95_V, PAIR_COLS, _as_dict, _find,
                            _meta_check, _need, _paired, _sha_file, _window, bus_stats, clamp_minutes, high, meets,
                            predicted_change)

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_FILE = os.path.join(HERE, "ch6_vmodel_R1.json")
ADDENDUM3 = os.path.join(HERE, "docs", "REGISTRATION_PART0_ADDENDUM3.md")
FIT_LABELS = ("C4_D_uv218", "C4_D_uv220", "C4_D_uv222", "C4_D_uv224")     # keys of ch6_runs.reused_names()
CHECK_TARGETS = (218, 220, 222, 224)                                       # the C4R runs of D, setting 3
Q_GUARD_MEDIAN, Q_GUARD_P95 = 1.0, 6.0     # kvar: modelled against logged inverter reactive power, per run
S_REL_TOL = 1e-6                            # refitted coefficients must equal the frozen ones to this share
Q_LOG = "inv_q_kvar"
CURTAIL = "pv_curtail_kw"                   # PV curtailed by Layer 1 (volt-watt); the model does not carry it; reported only
RUN_INPUTS = ("g2b_engine.py", "vr_config_week.py", "Innovation Campus.dss")   # recorded by every run with their hashes


def inputs(engine_path, config_path):
    """The matrix, the inverter units, the engine's constants and the curve in force."""
    K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    units, const = M.inverter_units(engine_path, K["buses"])
    return K, units, const, M.curve_in_force(config_path)


def read_run(out_dir, name, K, units, const):
    path = os.path.join(out_dir, name + "_results.csv")
    if not os.path.isfile(path):
        raise ValueError("%s has no results file" % name)
    have = set(pd.read_csv(path, nrows=0).columns)
    vcols = ["v_%s" % b for b in K["buses"]]
    pvcols = ["pv_bus%s_kw" % u["bus"] for u in units if u["kind"] == "pv" and "pv_bus%s_kw" % u["bus"] in have]
    need = list(dict.fromkeys(vcols + ch6_kmap.columns_needed(K["levers"]) + [c for c, _ in PAIR_COLS]
                              + M.columns_needed(units) + pvcols + [Q_LOG]))
    lack = [c for c in ["minute"] + need if c not in have]
    if lack:
        raise ValueError("%s lacks the column(s) %s" % (name, ", ".join(lack)))
    kwc = [u["column"] for u in units if u["kind"] == "bess"]
    soc = [c[:-3] + "_soc" for c in kwc if c[:-3] + "_soc" in have]
    extra = [c for c in (CURTAIL,) if c in have] + soc
    d = _window(pd.read_csv(path, usecols=["minute"] + need + extra), need)
    if (d["resp_dr_kw"].to_numpy(float) < 0.0).any():
        raise ValueError("resp_dr_kw of %s is negative somewhere; the sign convention of ch6_kmap does not hold" % name)
    H = M.headroom(d, units, const)
    if not np.isfinite(H).all() or (H < 0.0).any():
        raise ValueError("the headroom of %s is negative or not a number somewhere" % name)
    return {"name": name, "v": d[vcols].to_numpy(float) * 250.0, "inj": ch6_kmap.injections(d, K["levers"]), "H": H,
            "q_log": d[Q_LOG].to_numpy(float), "pair": {c: d[c].to_numpy(float) for c, _ in PAIR_COLS},
            "curtail_minutes": int((d[CURTAIL].to_numpy(float) > 1e-6).sum()) if CURTAIL in d else None,
            "clamp_minutes": (int(sum(clamp_minutes(d[c[:-4] + "_kw"], d[c]) for c in soc))
                              if len(soc) == len(kwc) and np.isfinite(d[soc].to_numpy(float)).all() else None),
            "sha": _sha_file(path)}


def q_own(run, units, curve):
    """(N,) kvar: the model's total inverter reactive power at the run's own voltages and powers."""
    return M.unit_q(run["v"], run["H"], units, curve).sum(axis=1)


def q_guard(run, units, curve):
    """(median, 95th percentile) of |modelled minus logged| total inverter reactive power, kvar. This is the
    check that the curve, the ratings and the headroom rule used here are those the simulator applied."""
    e = q_own(run, units, curve) - run["q_log"]
    return high(e, 50.0), high(e, 95.0)


def _guard_q(run, units, curve):
    med, p95 = q_guard(run, units, curve)
    if not (med <= Q_GUARD_MEDIAN and p95 <= Q_GUARD_P95):
        raise ValueError("the inverter model does not reproduce the logged reactive power of %s (median %.2f kvar, 95th "
                         "percentile %.2f kvar; allowed %.1f and %.1f): the curve or the ratings read here are not those "
                         "of the run" % (run["name"], med, p95, Q_GUARD_MEDIAN, Q_GUARD_P95))
    return med, p95


def run_inputs(out_dir, name, engine_path, config_path, matrix_path):
    """The run must have been made with the engine and the configuration that are read here, with the matrix
    used here and with Layer 1 on, by its own metadata. Returns the hash of the network file it was made with.
    Without this, a curve read from today's configuration file would say nothing about the run."""
    with open(os.path.join(out_dir, name + "_meta.json"), "r", encoding="utf-8") as f:
        m = json.load(f)
    got = m.get("inputs_sha256") or {}
    want = {"g2b_engine.py": _sha_file(engine_path), "vr_config_week.py": _sha_file(config_path)}
    for key, sha in want.items():
        if got.get(key) != sha:
            raise ValueError("%s was not made with the %s that is read here (run: %s; here: %s)"
                             % (name, key, str(got.get(key))[:16], sha[:16]))
    if (m.get("k_matrix") or {}).get("sha256") != _sha_file(matrix_path):
        raise ValueError("%s does not record the matrix file used here" % name)
    if m.get("volt_var") is not True:
        raise ValueError("%s was not made with Layer 1 (volt-var) on, by its metadata" % name)
    net = got.get(RUN_INPUTS[2])
    if not isinstance(net, str) or len(net) != 64:
        raise ValueError("%s does not record the hash of the network file" % name)
    return net


def fit_model(out_dir, engine_path, config_path, quiet=False):
    """Fit model M1 on the fitting set and return it as a dict that can be written to ch6_vmodel_R1.json.
    ValueError if a file, a pairing or the inverter model does not hold."""
    K, units, const, curve = inputs(engine_path, config_path)
    rn = ch6_runs.reused_names()
    if _find(out_dir, (C1_RUN,), ("_results.csv", "_meta.json")) is None:
        raise ValueError("the C1 run of D (%s) is not in %s" % (C1_RUN, out_dir))
    _meta_check(out_dir, C1_RUN, "C1")
    net = run_inputs(out_dir, C1_RUN, engine_path, config_path, K["path"])
    c1 = read_run(out_dir, C1_RUN, K, units, const)
    q1 = q_own(c1, units, curve)
    guards = {C1_RUN: _guard_q(c1, units, curve)}
    resid, dq, used = [], [], []
    for label in FIT_LABELS:
        name = _find(out_dir, rn[label], ("_results.csv", "_meta.json"))
        if name is None:
            raise ValueError("the fitting run %s is not in %s" % (label, out_dir))
        _meta_check(out_dir, name, "C4")
        if run_inputs(out_dir, name, engine_path, config_path, K["path"]) != net:
            raise ValueError("%s was made with another network file than %s" % (name, C1_RUN))
        r = read_run(out_dir, name, K, units, const)
        _paired(r, c1)
        guards[name] = _guard_q(r, units, curve)
        resid.append(r["v"] - c1["v"] - predicted_change(r["inj"], c1["inj"], K["K"]))
        dq.append(q_own(r, units, curve) - q1)
        used.append({"label": label, "name": name, "results_sha256": r["sha"]})
    s = M.fit_s(np.concatenate(resid), np.concatenate(dq))
    if not (np.isfinite(s).all() and (s > 0.0).all()):
        raise ValueError("a fitted reactive coefficient is not positive: %s" % np.round(s, 5).tolist())
    model = {"model": "M1", "buses": [str(b) for b in K["buses"]], "s_v_per_kvar": [float(x) for x in s],
             "curve_v": [float(x) for x in curve], "oversize": const["oversize"], "qmax_frac": const["qmax_frac"],
             "fit": {"reference": {"name": C1_RUN, "results_sha256": c1["sha"]}, "runs": used,
                     "minutes": int(sum(len(x) for x in dq)), "matrix": os.path.basename(K["path"]),
                     "matrix_sha256": _sha_file(K["path"]), "engine_sha256": _sha_file(engine_path),
                     "config_sha256": _sha_file(config_path), "network_sha256": net}}
    if not quiet:
        print("model M1 fitted on %d minutes of %d runs against %s" % (model["fit"]["minutes"], len(used), C1_RUN))
        print("   curve in force (V): %s; headroom %.0f %% of sqrt(kVA^2 - kW^2), kVA = %.2f x rating"
              % (", ".join("%.0f" % x for x in curve), 100.0 * const["qmax_frac"], const["oversize"]))
        for b, x in zip(model["buses"], s):
            print("   bus %-3s s = %.5f V per kvar" % (b, x))
        for n, (med, p95) in guards.items():
            print("   modelled against logged reactive power, %-34s median %.2f kvar, 95th percentile %.2f kvar"
                  % (n + ":", med, p95))
    return model


def load_model(path=None):
    path = path or MODEL_FILE
    with open(path, "r", encoding="utf-8") as f:
        m = json.load(f)
    if m.get("model") != "M1" or len(m.get("buses", [])) != len(m.get("s_v_per_kvar", [0])):
        raise ValueError("%s is not a model M1 file" % os.path.basename(path))
    return m


def same_model(frozen, fresh):
    """'' if the model refitted on this computer is the frozen one, otherwise what differs."""
    for key in ("model", "buses", "curve_v", "oversize", "qmax_frac"):
        if frozen.get(key) != fresh.get(key):
            return "%s differs (%s frozen, %s here)" % (key, frozen.get(key), fresh.get(key))
    a, b = np.asarray(frozen["s_v_per_kvar"], float), np.asarray(fresh["s_v_per_kvar"], float)
    if a.shape != b.shape or not np.isfinite(a).all() or not (np.abs(a - b) <= S_REL_TOL * np.abs(a)).all():
        return "the coefficients differ (%s frozen, %s here)" % (np.round(a, 6).tolist(), np.round(b, 6).tolist())
    ff, nf = frozen.get("fit", {}), fresh["fit"]
    for key in ("reference", "runs", "minutes", "matrix", "matrix_sha256", "engine_sha256", "config_sha256",
                "network_sha256"):
        if ff.get(key) != nf.get(key):
            return "the fitting set differs in %s" % key
    return ""


def check_runs(out_dir, selection):
    """[(target, file tag, schedule setting, release)] of the four C4R runs of D; ValueError if one is not there
    complete, or is not what its name says by its metadata."""
    import ch6_state
    rows = {int(r["target"]): r for r in ch6_runs.phase1()
            if r["arm"] == "C4R" and r["window"] == "D" and r["src"] == 7 and r["pv"] == 1 and r["variant"] == ""
            and r["pert"] == "" and r["name"].endswith("_uv%s" % r["target"])}
    out = []
    for t in CHECK_TARGETS:
        if t not in rows:
            raise ValueError("the run matrix has no C4R run of D at %d V" % t)
        st, tag, _ = ch6_state.latest(rows[t], out_dir, selection)
        if st != "complete":
            raise ValueError("the C4R run of D at %d V is not there complete (%s: %s)" % (t, tag, st))
        _meta_check(out_dir, tag, "C4")
        with open(os.path.join(out_dir, tag + "_meta.json"), "r", encoding="utf-8") as f:
            c = json.load(f).get("ch6") or {}
        got = (c.get("arm"), c.get("window"), c.get("target_v"), (c.get("c4r") or {}).get("installed"))
        if got != ("C4R", "D", t, True):
            raise ValueError("%s is not a C4R run of D at %d V by its metadata (%s)" % (tag, t, got))
        out.append((t, tag, (c.get("c4r") or {}).get("setting"), c.get("version")))
    if len({x[2] for x in out}) != 1:
        raise ValueError("the four C4R runs do not share one schedule setting (%s)" % [x[2] for x in out])
    return out


def pin_check_runs(out_dir):
    """{target: {name, results_sha256}} of the four C4R runs, for the model file. Only the metadata are read;
    a results file is hashed as bytes and not parsed."""
    import run_ch6
    return {str(t): {"name": tag, "results_sha256": _sha_file(os.path.join(out_dir, tag + "_results.csv"))}
            for t, tag, _, _ in check_runs(out_dir, run_ch6.read_selection(out_dir))}


def score(run, c1, K, units, s, curve):
    """Everything computed for one checked run. Error = predicted minus observed voltage, volts."""
    pred = predicted_change(run["inj"], c1["inj"], K["K"])
    active = np.abs(pred) >= G1A_ACTIVE_V
    v_hat, q_hat, q_ref = M.predict(c1["v"], pred, run["H"], c1["H"], units, s, curve)
    err = v_hat - run["v"]
    rows, rows_a = bus_stats(err), bus_stats(err, active)
    ok, ok_a = meets(rows), meets(rows_a, G1A_MIN_CELL)
    err_k = c1["v"] + pred - run["v"]                                         # the matrix alone
    err_q = c1["v"] + pred + np.asarray(s, float)[None, :] * (run["q_log"] - c1["q_log"])[:, None] - run["v"]
    err_0 = c1["v"] - run["v"]                                                # no model: the reference voltage
    v1 = float(curve[0])
    v2 = float(curve[1])
    reg = np.where(c1["v"] <= v1, 0, np.where(c1["v"] < v2, 1, 2))
    by_regime = {}
    for k, lab in enumerate(("C1 at or below %.0f V" % v1, "C1 between %.0f and %.0f V" % (v1, v2),
                             "C1 at %.0f V or above" % v2)):
        m = active & (reg == k)
        by_regime[lab] = ({"bus_minutes": int(m.sum()), "median_abs_v": high(err[m], 50.0), "p95_abs_v": high(err[m], 95.0),
                           "mean_v": float(err[m].mean())} if m.any() else {"bus_minutes": 0})
    by_size = {}
    for lo, hi_, lab in ((G1A_ACTIVE_V, 3.0, "0.25 to 3 V"), (3.0, 9.0, "3 to 9 V"), (9.0, np.inf, "9 V or more")):
        m = (np.abs(pred) >= lo) & (np.abs(pred) < hi_)
        by_size[lab] = ({"bus_minutes": int(m.sum()), "median_abs_v": high(err[m], 50.0), "p95_abs_v": high(err[m], 95.0),
                         "mean_v": float(err[m].mean())} if m.any() else {"bus_minutes": 0})
    qe = q_hat - run["q_log"]
    rows_k_a, rows_q_a = bus_stats(err_k, active), bus_stats(err_q, active)
    return {"err": err, "active": active, "rows": rows, "rows_a": rows_a, "ok": bool(ok), "ok_a": bool(ok_a),
            "rows_k": bus_stats(err_k), "rows_k_a": rows_k_a, "rows_q_a": rows_q_a, "rows_0_a": bus_stats(err_0, active),
            "logged_q_meets": bool(meets(rows_q_a, G1A_MIN_CELL)),
            "by_regime": by_regime, "by_size": by_size,
            "high_side_p95_v": float(max(np.percentile(err[:, b], 95.0, method="higher") for b in range(err.shape[1]))),
            "low_side_p5_v": float(min(np.percentile(err[:, b], 5.0, method="lower") for b in range(err.shape[1]))),
            "q_err_kvar": {"median_abs": high(qe, 50.0), "p95_abs": high(qe, 95.0), "mean": float(qe.mean())},
            "q_mean_kvar": {"reference_logged": float(c1["q_log"].mean()), "run_logged": float(run["q_log"].mean()),
                            "run_predicted": float(q_hat.mean())},
            "saturated_share": float((run["v"][:, sorted({u["bus_index"] for u in units})] <= v1).all(axis=1).mean())}


def _worst(rows):
    """[largest median, largest 95th percentile] over the buses that have a reading; None where none has."""
    out = []
    for k in (0, 1):
        x = [r[k] for r in rows if np.isfinite(r[k])]
        out.append(float(max(x)) if x else None)
    return out


def _fmt(x):
    return "none" if x is None else "%.3f" % x


def gate1c(out_dir, engine_path, config_path, deposited=False, addendum3=False, version=None, model_path=None):
    """Returns (code, detail). Code 0 PASS (the marks of Part 0 met on all minutes and on active minutes, at every
    bus, in each of the four C4R runs), 1 FAIL. A file or a model that cannot be used raises ValueError (not
    scored). Every file is read and checked before anything is computed or printed for any run, so a refusal
    never follows a result."""
    _need(deposited)
    if addendum3 is not True:
        raise PermissionError("gate 1c is scored only after the third addendum to Part 0 is on OSF")
    import run_ch6
    model_path = model_path or MODEL_FILE
    frozen = load_model(model_path)
    fresh = fit_model(out_dir, engine_path, config_path, quiet=True)
    diff = same_model(frozen, fresh)
    if diff:
        raise ValueError("the model refitted from the files here is not the frozen model of %s: %s"
                         % (os.path.basename(model_path), diff))
    K, units, const, curve = inputs(engine_path, config_path)
    s = np.asarray(frozen["s_v_per_kvar"], float)
    buses = list(K["buses"])
    pinned = frozen.get("check") or {}
    runs = check_runs(out_dir, run_ch6.read_selection(out_dir))
    c1 = read_run(out_dir, C1_RUN, K, units, const)
    data = []
    for t, tag, setting, made_by in runs:                    # every refusal comes here, before any result
        if run_inputs(out_dir, tag, engine_path, config_path, K["path"]) != frozen["fit"]["network_sha256"]:
            raise ValueError("%s was made with another network file than the fitting set" % tag)
        r = read_run(out_dir, tag, K, units, const)
        want = pinned.get(str(t)) or {}
        if want.get("name") != tag or want.get("results_sha256") != r["sha"]:
            raise ValueError("%s is not the results file named in the model file for %d V (SHA-256 here %s...)"
                             % (tag, t, r["sha"][:16]))
        _paired(r, c1)
        data.append(r)
    print("gate 1c: model M1 (%s, SHA-256 %s...), refitted here from the fitting set and equal to the frozen file"
          % (os.path.basename(model_path), _sha_file(model_path)[:16]))
    print("gate 1c: curve in force %s V; s = %s V per kvar"
          % ("/".join("%.0f" % x for x in curve), " ".join("%.4f" % x for x in s)))
    print("gate 1c: reference run %s; checked runs: the C4R runs of D at %s V, schedule setting %s"
          % (C1_RUN, ", ".join(str(t) for t, _, _, _ in runs), runs[0][2]))
    print("gate 1c: error = predicted minus observed voltage. Marks at every bus: median |error| at most %.1f V and "
          "95th percentile at most %.1f V,\n         on all minutes and on active minutes (matrix change of at least "
          "%.2f V at the bus; at least %d such minutes)." % (G1A_MEDIAN_V, G1A_P95_V, G1A_ACTIVE_V, G1A_MIN_CELL))
    detail = {"release": version, "addendum3_sha256": _sha_file(ADDENDUM3) if os.path.isfile(ADDENDUM3) else None,
              "model_file_sha256": _sha_file(model_path), "model": frozen, "reference": {"name": C1_RUN,
                                                                                         "results_sha256": c1["sha"]},
              "runs": {}}
    missed = []
    for (t, tag, setting, made_by), r in zip(runs, data):
        z = score(r, c1, K, units, s, curve)
        own = q_guard(r, units, curve)
        ok = z["ok"] and z["ok_a"]
        if not ok:
            missed.append(t)
        wk, wm = _worst(z["rows_k_a"]), _worst(z["rows_a"])
        matrix_better = bool(wk[1] is not None and wm[1] is not None and wk[1] < wm[1])
        print("\n%s (C4R at %d V, made by %s): %s" % (tag, t, made_by, "marks met" if ok else "MARKS NOT MET"))
        print("   %-5s | %21s | %30s | %21s | %21s | %21s" % ("", "all minutes, model", "active minutes, model",
                                                            "active, matrix alone", "active, logged Q", "active, no model"))
        print("   %-5s | %10s %10s | %8s %10s %10s | %10s %10s | %10s %10s | %10s %10s"
              % ("bus", "median", "p95", "minutes", "median", "p95", "median", "p95", "median", "p95", "median", "p95"))
        for i, b in enumerate(buses):
            a, c, k, q, n0 = z["rows"][i], z["rows_a"][i], z["rows_k_a"][i], z["rows_q_a"][i], z["rows_0_a"][i]
            flag = "" if meets([a]) and meets([c], G1A_MIN_CELL) else "   above the mark" if c[4] >= G1A_MIN_CELL \
                else "   too few active minutes"
            print("   %-5s | %10.3f %10.3f | %8d %10.3f %10.3f | %10.3f %10.3f | %10.3f %10.3f | %10.3f %10.3f%s"
                  % (b, a[0], a[1], c[4], c[0], c[1], k[0], k[1], q[0], q[1], n0[0], n0[1], flag))
        print("   beside the marks (no pass mark):")
        for title, table in (("by the C1 voltage of the bus", z["by_regime"]), ("by size of the matrix change", z["by_size"])):
            print("      active minutes %s (bus-minutes, median, p95, mean error V):" % title)
            for lab, v in table.items():
                print("         %-28s %8d %s" % (lab, v["bus_minutes"], "" if not v["bus_minutes"] else
                                                "%8.3f %8.3f %8.3f" % (v["median_abs_v"], v["p95_abs_v"], v["mean_v"])))
        print("      error on the two sides, worst bus: 95th percentile of (predicted minus observed) %+.3f V, 5th "
              "percentile %+.3f V" % (z["high_side_p95_v"], z["low_side_p5_v"]))
        print("      total inverter reactive power, mean kvar: C1 %.1f, this run %.1f logged and %.1f predicted; "
              "|predicted - logged| median %.2f, p95 %.2f"
              % (z["q_mean_kvar"]["reference_logged"], z["q_mean_kvar"]["run_logged"], z["q_mean_kvar"]["run_predicted"],
                 z["q_err_kvar"]["median_abs"], z["q_err_kvar"]["p95_abs"]))
        print("      inverter model at the run's own voltages against its logged reactive power: median %.2f kvar, p95 "
              "%.2f kvar; minutes with every inverter bus at or below %.0f V: %.1f %%"
              % (own[0], own[1], curve[0], 100.0 * z["saturated_share"]))
        print("      minutes with PV curtailed by Layer 1 (not in the model): C1 %s, this run %s; minutes with a battery "
              "stopped at a rail (logged power zero): C1 %s, this run %s"
              % (c1["curtail_minutes"], r["curtail_minutes"], c1["clamp_minutes"], r["clamp_minutes"]))
        if matrix_better:
            print("      NOTE: the matrix alone has a lower 95th percentile on active minutes at its worst bus than M1.")
        if not ok:
            print("      reading of the miss (third addendum): the matrix with the logged reactive power %s the marks on "
                  "active minutes, so the miss lies in %s."
                  % (("meets", "the predicted reactive power") if z["logged_q_meets"] else
                     ("also misses", "the linear part (the matrix and the coefficients s)")))
        detail["runs"][str(t)] = {
            "name": tag, "made_by": made_by, "schedule_setting": setting, "results_sha256": r["sha"], "marks_met": bool(ok),
            "all_minutes": _as_dict(buses, z["rows"]), "all_minutes_met": z["ok"],
            "active_minutes": _as_dict(buses, z["rows_a"]), "active_minutes_met": z["ok_a"],
            "matrix_alone_all_minutes": _as_dict(buses, z["rows_k"]),
            "matrix_alone_active_minutes": _as_dict(buses, z["rows_k_a"]),
            "with_logged_q_active_minutes": _as_dict(buses, z["rows_q_a"]), "with_logged_q_meets": z["logged_q_meets"],
            "no_model_active_minutes": _as_dict(buses, z["rows_0_a"]), "matrix_alone_better_at_worst_bus": matrix_better,
            "by_regime_active": z["by_regime"], "by_size_of_matrix_change": z["by_size"],
            "high_side_p95_v": z["high_side_p95_v"], "low_side_p5_v": z["low_side_p5_v"], "q_err_kvar": z["q_err_kvar"],
            "q_mean_kvar": z["q_mean_kvar"], "own_q_guard_kvar": {"median_abs": own[0], "p95_abs": own[1]},
            "saturated_share": z["saturated_share"],
            "pv_curtailed_minutes": {"reference": c1["curtail_minutes"], "run": r["curtail_minutes"]},
            "rail_clamp_minutes": {"reference": c1["clamp_minutes"], "run": r["clamp_minutes"]},
            "worst_bus": {"all": _worst(z["rows"]), "active": _worst(z["rows_a"])}}
    verdict = "PASS" if not missed else "FAIL"
    print("\ngate 1c: %s" % ("PASS, the marks are met in all four runs" if not missed else
                             "FAIL, the marks are missed at %s V" % ", ".join(str(t) for t in missed)))
    for t, _, _, _ in runs:
        w = detail["runs"][str(t)]["worst_bus"]
        print("   C4R at %s V, worst bus (median, p95): all minutes %s, %s V; active minutes %s, %s V"
              % ((t,) + tuple(_fmt(x) for x in w["all"] + w["active"])))
    print("   What follows is fixed in the third addendum. In either case the planner uses M1, and no claim that a plan "
          "keeps the voltage\n   limit rests on the model alone. After a FAIL the gate stays failed and the model's error "
          "is reported by target and bus.")
    detail.update({"registered_verdict": verdict, "missed_targets": missed,
                   "worst_bus": {str(t): detail["runs"][str(t)]["worst_bus"] for t, _, _, _ in runs}})
    return (0 if not missed else 1), detail

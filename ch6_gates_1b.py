"""Gate 1b (registration Part 0, Section 3; computation fixed in the fourth addendum to Part 0).

Part 0: "Forecast error small enough to plan with. Lower back-off at alpha = 0.05 from D. At most 2.0 V in the
0 to 1 h band and at most 5.0 V in the 4 to 24 h band, in at least three of the four time-of-day blocks. If it
fails: the planner runs with the larger back-offs as calibrated; the mechanism arm beta = 0 becomes mandatory
in every evaluation fortnight."

Runs: the C4 run of D at the selected C4 target (CH6R1_selection.json; 220 V) as the controlled plant, and the
C1 run of D, which supplies the no-action levers and headroom. Model M1 frozen in ch6_vmodel_R1.json, refitted
here and required equal. Forecaster: ch6_v0fc.py. Calibration: ch6_tighten.calibrate (registered in Part 0).

Residual of a forecast issued at t for target minute k, at bus b (volts):
    r_lo = v_obs[k,b] - M1(v0_hat_lo(k|t); K du[k], H[k], H0[k])[b]
    r_hi = v_obs[k,b] - M1(v0_hat_hi(k|t); K du[k], H[k], H0[k])[b]
where v0_hat is formed from the reconstructed no-action history of the same C4 run up to t - 1, and du, H are
the levers and headroom realised at k (what the planner would have planned, here taken as what C4 did).
Lower back-off from r_lo, upper from r_hi; lead band by k - t, time-of-day block by the clock time of k;
pooled over buses. The gate judges the lower back-off without the cap of Part 0 Section 2, because the cap
depends on the planner's level, which is fixed in Part 1b.
"""
import json
import os

import numpy as np

import ch6_kmap
import ch6_runs
import ch6_tighten as T
import ch6_v0fc as F
import ch6_vmodel as M
from ch6_fortnights import ALL
from ch6_gates_logs import C1_RUN, _find, _meta_check, _need, _paired, _sha_file, high, predicted_change
import ch6_gates_vmodel as GV
from ch6_gates_vmodel import fit_model, inputs, load_model, read_run, run_inputs, same_model

HERE = os.path.dirname(os.path.abspath(__file__))
ADDENDUM4 = os.path.join(HERE, "docs", "REGISTRATION_PART0_ADDENDUM4.md")
ALPHA, ALPHA_CONS = 0.05, 0.01
MARK_0_1H_V, MARK_4_24H_V, MIN_BLOCKS = 2.0, 5.0, 3
BAND_0_1H, BAND_4_24H = 0, 2
SELECTION_FILE = "CH6R1_selection.json"
TARGET_V, TARGET_RUN = 220, "CH5R17_C4_pv1_src7_w2_uv220"         # named in the fourth addendum
SENS_RUN = "CH5R17_C4_pv1_src7_w2"                                  # C4 at 222 V: beside the gate only


def selected_c4(out_dir):
    """(target, run name) of the selected C4 target; ValueError if the selection is missing or not one of D's runs."""
    p = os.path.join(out_dir, SELECTION_FILE)
    if not os.path.isfile(p):
        raise ValueError("%s is missing; the C4 target has not been selected" % SELECTION_FILE)
    with open(p, "r", encoding="utf-8") as f:
        t = (json.load(f).get("C4") or {}).get("target")
    names = ch6_runs.reused_names().get("C4_D_uv%s" % t)
    if not isinstance(t, int) or not names:
        raise ValueError("the selected C4 target (%s) has no run of D" % t)
    if t != TARGET_V or TARGET_RUN not in names:
        raise ValueError("the selected C4 target is %s V; the fourth addendum names %d V (%s)" % (t, TARGET_V, TARGET_RUN))
    return t, (TARGET_RUN,)


def residuals(v_obs, pred, H, H0, v0_hist, minute0, units, s, curve, issues=None, anchor=True, chunk=4):
    """All residuals of the calibration. Returns float32 arrays r_lo, r_hi (n_pairs, B) and lead_h, tod_h
    (n_pairs,), one row per (issue, target) pair in issue order, and the number of issues used.
    anchor=False drops the 15-minute offset (reported beside the gate only). chunk: issues per call of M1."""
    n, B = v_obs.shape
    last = minute0 + n - 1
    issues = F.issue_minutes(minute0, last + 1) if issues is None else issues
    out_lo, out_hi, lead, tod, used = [], [], [], [], 0
    pend = []
    none = not np.asarray(pred).any() and np.array_equal(H, H0)

    def flush():
        if not pend:
            return
        ix = np.concatenate([p[0] for p in pend])
        lo = np.concatenate([p[1] for p in pend])
        hi = np.concatenate([p[2] for p in pend])
        if none:                                        # no departure and the same headroom: M1 returns its input
            p_lo, p_hi = lo, hi
        else:
            p_lo = M.predict(lo, pred[ix], H[ix], H0[ix], units, s, curve)[0]
            p_hi = p_lo.copy()
            d = (hi != lo).any(axis=1)                  # the 2-hour steps; a 15-minute step carries one value
            if d.any():
                p_hi[d] = M.predict(hi[d], pred[ix][d], H[ix][d], H0[ix][d], units, s, curve)[0]
        out_lo.append((v_obs[ix] - p_lo).astype(np.float32))
        out_hi.append((v_obs[ix] - p_hi).astype(np.float32))
        pend.clear()

    for t in issues:
        fc = F.forecast(v0_hist, minute0, int(t), last)
        if fc is None or len(fc["k"]) == 0:
            continue
        used += 1
        lo, hi = fc["lo"], fc["hi"]
        if not anchor:
            lo, hi = lo - fc["offset"][None, :], hi - fc["offset"][None, :]
        pend.append((fc["k"] - minute0, lo, hi))
        lead.append(((fc["k"] - t) / 60.0).astype(np.float32))
        tod.append(((fc["k"] % F.DAY) / 60.0).astype(np.float32))
        if len(pend) >= chunk:
            flush()
    flush()
    if not used:
        raise ValueError("no forecast could be issued")
    return np.concatenate(out_lo), np.concatenate(out_hi), np.concatenate(lead), np.concatenate(tod), used


def tables(r_lo, r_hi, lead, tod, alpha, pool_tod=None):
    """Lower back-off from r_lo and upper from r_hi, both without caps, by ch6_tighten.calibrate (pooled over buses)."""
    B = r_lo.shape[1]
    L, D = np.repeat(lead, B), np.repeat(tod, B)
    lo = T.calibrate(r_lo.ravel(), L, D, cap_lo=np.inf, alpha=alpha, cap_hi=np.inf, pool_tod=pool_tod)
    hi = T.calibrate(r_hi.ravel(), L, D, cap_lo=np.inf, alpha=alpha, cap_hi=np.inf, pool_tod=pool_tod)
    return {"beta_lo": lo["beta_lo"], "beta_hi": hi["beta_hi"], "n": lo["n"], "pooled": lo["pooled"],
            "pooled_hi": hi["pooled"], "alpha": alpha}


def verdict(beta_lo):
    """(pass, blocks meeting both marks, blocks meeting the 0 to 1 h mark, blocks meeting the 4 to 24 h mark).
    Pass: at least three of the four time-of-day blocks meet both marks (fourth addendum)."""
    m1 = beta_lo[BAND_0_1H] <= MARK_0_1H_V
    m2 = beta_lo[BAND_4_24H] <= MARK_4_24H_V
    both = int((m1 & m2).sum())
    return both >= MIN_BLOCKS, both, int(m1.sum()), int(m2.sum())


def _abs_by_band(r, lead):
    out = []
    edges = T.LEAD_EDGES_H
    for h in range(len(edges) - 1):
        m = (lead >= edges[h]) & ((lead < edges[h + 1]) if h < len(edges) - 2 else (lead <= edges[h + 1]))
        x = np.abs(r[m]).ravel()
        out.append({"pairs": int(m.sum()), "median_abs_v": high(x, 50.0) if x.size else None,
                    "p95_abs_v": high(x, 95.0) if x.size else None, "mean_v": float(r[m].mean()) if x.size else None})
    return out


def _tab(x):
    return [[round(float(v), 6) for v in row] for row in np.asarray(x)]


def _print_table(title, tab, key):
    print("   %s" % title)
    print("      %-12s %s" % ("lead band", "".join("%14s" % lab for lab in ("00-06 h", "06-12 h", "12-18 h", "18-24 h"))))
    e = T.LEAD_EDGES_H
    for h in range(len(e) - 1):
        cells = "".join("%12.3f%s " % (tab[key][h, d], "*" if (tab["pooled"] if key == "beta_lo" else tab["pooled_hi"])[h, d]
                                       else " ") for d in range(tab[key].shape[1]))
        print("      %-12s %s" % ("%g to %g h" % (e[h], e[h + 1]), cells))


def gate1b(out_dir, engine_path, config_path, deposited=False, addendum4=False, version=None, model_path=None):
    """Returns (code, detail). 0 PASS, 1 FAIL. ValueError: not scored (nothing is printed before every file is
    read and checked)."""
    _need(deposited)
    if addendum4 is not True:
        raise PermissionError("gate 1b is scored only after the fourth addendum to Part 0 is on OSF")
    model_path = model_path or GV.MODEL_FILE
    frozen = load_model(model_path)
    diff = same_model(frozen, fit_model(out_dir, engine_path, config_path, quiet=True))
    if diff:
        raise ValueError("the model refitted from the files here is not the frozen model: %s" % diff)
    K, units, const, curve = inputs(engine_path, config_path)
    s = np.asarray(frozen["s_v_per_kvar"], float)
    target, names = selected_c4(out_dir)
    name = _find(out_dir, names, ("_results.csv", "_meta.json"))
    if name is None:
        raise ValueError("the C4 run of D at %d V is not in %s" % (target, out_dir))
    _meta_check(out_dir, name, "C4")
    if run_inputs(out_dir, name, engine_path, config_path, K["path"]) != frozen["fit"]["network_sha256"]:
        raise ValueError("%s was made with another network file than the fitting set" % name)
    c1 = read_run(out_dir, C1_RUN, K, units, const)
    c4 = read_run(out_dir, name, K, units, const)
    _paired(c4, c1)
    d0 = ALL["D"]["start_min"]
    pred = predicted_change(c4["inj"], c1["inj"], K["K"])
    v0rec = F.reconstruct(c4["v"], pred, c4["H"], c1["H"], units, s, curve)
    back = M.predict(v0rec, pred, c4["H"], c1["H"], units, s, curve)[0]
    if np.abs(back - c4["v"]).max() > 1e-6:
        raise ValueError("the reconstruction does not invert model M1 on this run (largest difference %.2e V)"
                         % np.abs(back - c4["v"]).max())

    r_lo, r_hi, lead, tod, n_issues = residuals(c4["v"], pred, c4["H"], c1["H"], v0rec, d0, units, s, curve)
    t05 = tables(r_lo, r_hi, lead, tod, ALPHA)
    t01 = tables(r_lo, r_hi, lead, tod, ALPHA_CONS)
    ok, both, a, b = verdict(t05["beta_lo"])
    # beside the gate
    abs_band = _abs_by_band(r_lo, lead)
    n_pairs, n_resid = int(len(lead)), int(r_lo.size)
    del r_lo, r_hi, lead, tod

    def beside(*args, **kw):
        x = residuals(*args, **kw)
        return tables(x[0], x[1], x[2], x[3], ALPHA)
    z = np.zeros_like(pred)
    tpure = beside(c1["v"], z, c1["H"], c1["H"], c1["v"], d0, units, s, curve)
    tnoanc = beside(c4["v"], pred, c4["H"], c1["H"], v0rec, d0, units, s, curve, anchor=False)
    tc1h = beside(c4["v"], pred, c4["H"], c1["H"], c1["v"], d0, units, s, curve)
    tsens = None
    sname = _find(out_dir, (SENS_RUN,), ("_results.csv", "_meta.json"))
    if sname is not None:
        c4s = read_run(out_dir, sname, K, units, const)
        _paired(c4s, c1)
        ps = predicted_change(c4s["inj"], c1["inj"], K["K"])
        vs = F.reconstruct(c4s["v"], ps, c4s["H"], c1["H"], units, s, curve)
        tsens = beside(c4s["v"], ps, c4s["H"], c1["H"], vs, d0, units, s, curve)
    rec_err = v0rec - c1["v"]

    print("gate 1b: model M1 (%s...), refitted here and equal to the frozen file; curve %s V"
          % (_sha_file(model_path)[:16], "/".join("%.0f" % x for x in curve)))
    print("gate 1b: controlled run %s (C4 at the selected target, %d V); no-action levers from %s" % (name, target, C1_RUN))
    print("gate 1b: %d issues every 15 minutes, %d forecast pairs, %d residuals per side (pooled over 9 buses)"
          % (n_issues, n_pairs, n_resid))
    print("gate 1b: back-offs in volts without caps; * = the cell has under 100 residuals or is pooled over time of day\n")
    _print_table("lower back-off, alpha = 0.05 (the gate)", t05, "beta_lo")
    _print_table("upper back-off, alpha = 0.05", t05, "beta_hi")
    _print_table("lower back-off, alpha = 0.01 (pooled over time of day)", t01, "beta_lo")
    _print_table("upper back-off, alpha = 0.01 (pooled over time of day)", t01, "beta_hi")
    print("\n   beside the gate (no pass mark):")
    _print_table("lower back-off, alpha = 0.05, pure forecast error (C1 run, its own history, no model)", tpure, "beta_lo")
    _print_table("lower back-off, alpha = 0.05, forecast without the 15-minute anchor", tnoanc, "beta_lo")
    _print_table("lower back-off, alpha = 0.05, history taken from the C1 run (M1's whole error at the target)", tc1h, "beta_lo")
    if tsens is not None:
        _print_table("lower back-off, alpha = 0.05, the C4 run at 222 V as the controlled plant", tsens, "beta_lo")
    print("   reconstructed no-action voltage minus the C1 voltage, all minutes and buses: median |.| %.3f V, p95 %.3f V, "
          "mean %+.3f V" % (high(rec_err, 50.0), high(rec_err, 95.0), float(rec_err.mean())))
    print("   |r_lo| by lead band (pairs x buses, median, p95, mean V):")
    for h, row in enumerate(abs_band):
        print("      %-12s %10d %8.3f %8.3f %+8.3f" % ("%g to %g h" % (T.LEAD_EDGES_H[h], T.LEAD_EDGES_H[h + 1]),
                                                     row["pairs"], row["median_abs_v"], row["p95_abs_v"], row["mean_v"]))
    print("\ngate 1b: %s. Lower back-off at alpha = 0.05: blocks meeting both marks (at most %.1f V in the 0 to 1 h band "
          "and at most %.1f V in the 4 to 24 h band): %d of 4, 3 needed. (0 to 1 h mark alone: %d of 4; 4 to 24 h mark "
          "alone: %d of 4.)" % ("PASS" if ok else "FAIL", MARK_0_1H_V, MARK_4_24H_V, both, a, b))
    print("   What follows is fixed in Part 0 and the fourth addendum: the planner uses these back-offs (capped as "
          "Part 0 Section 2 states)%s."
          % ("" if ok else "; after a FAIL the mechanism arm beta = 0 runs in every evaluation fortnight"))
    detail = {"release": version, "addendum4_sha256": _sha_file(ADDENDUM4) if os.path.isfile(ADDENDUM4) else None,
              "model_file_sha256": _sha_file(model_path), "controlled_run": {"name": name, "target": target,
                                                                            "results_sha256": c4["sha"]},
              "reference": {"name": C1_RUN, "results_sha256": c1["sha"]}, "issues": n_issues, "pairs": n_pairs,
              "registered_verdict": "PASS" if ok else "FAIL", "blocks_both": both, "blocks_0_1h": a, "blocks_4_24h": b,
              "lead_edges_h": list(T.LEAD_EDGES_H), "tod_edges_h": list(T.TOD_EDGES_H)}
    for key, tab in (("alpha_0.05", t05), ("alpha_0.01", t01), ("beside_pure_forecast_0.05", tpure),
                     ("beside_no_anchor_0.05", tnoanc), ("beside_c1_history_0.05", tc1h), ("beside_c4_222v_0.05", tsens)):
        if tab is None:
            detail[key] = None
            continue
        detail[key] = {"beta_lo": _tab(tab["beta_lo"]), "beta_hi": _tab(tab["beta_hi"]), "n": tab["n"].tolist(),
                       "pooled_lo": tab["pooled"].tolist(), "pooled_hi": tab["pooled_hi"].tolist()}
    detail["reconstruction_minus_c1"] = {"median_abs_v": high(rec_err, 50.0), "p95_abs_v": high(rec_err, 95.0),
                                         "mean_v": float(rec_err.mean())}
    detail["abs_r_lo_by_band"] = abs_band
    return (0 if ok else 1), detail

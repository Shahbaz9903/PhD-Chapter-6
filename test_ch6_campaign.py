"""Tests of the phase 2 campaign code of registration Part 1b (build dev17): C5's configuration for every run of the
matrix (ch6_c5_campaign), the run state of planner runs (ch6_state), C5's selections (ch6_select), the phase 2 gates
(ch6_gates_p2) and the calibrations (ch6_calib_p1b), on files written here. No engine is imported or run.

    python test_ch6_campaign.py
"""
import json
import os
import pickle
import shutil
import sys
import tempfile

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ch6_c5                  # noqa: E402
import ch6_c5_campaign as CC   # noqa: E402
import ch6_calib_p1b as CAL    # noqa: E402
import ch6_envelope as EN      # noqa: E402
import ch6_gates_p2 as GP      # noqa: E402
import ch6_kmap                # noqa: E402
import ch6_kpi                 # noqa: E402
import ch6_runs                # noqa: E402
import ch6_select              # noqa: E402
import ch6_state               # noqa: E402
import run_ch6                 # noqa: E402
import test_ch6_pvcap as TP    # noqa: E402

# B2 (3bt W3): the HVAC lever's inputs as campaign_c5 passes them (paths are not opened by config)
HVAC_CFG = {"surface": "Fb_Lookup_Table_v5.xlsx", "surface_sha256": "s" * 64, "profiles": "ch6_hvac_payback_R1.json",
            "profiles_sha256": "p" * 64}
import test_ch6_c5 as T5       # noqa: E402
import test_ch6_vmodel as TV   # noqa: E402
from ch6_fortnights import ALL  # noqa: E402

N = [0]


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def calib_files(tmp):
    """Calibration files of the form ch6_calib_p1b writes, with known values."""
    g = json.load(open(CC.GATE1B_FILE))
    rec = {"lead_edges_h": g["lead_edges_h"], "tod_edges_h": g["tod_edges_h"]}
    for key, add in (("decay_none", 0.0), ("decay_2h", -0.25)):
        rec[key] = {}
        for a in ("alpha_0.05", "alpha_0.01"):
            lo = (np.asarray(g[a]["beta_lo"]) + add).tolist()
            lo[0][0] = 9.0                                      # one cell above gate 1b's, to see the larger taken
            rec[key][a] = {"beta_lo": lo, "beta_hi": (np.asarray(g[a]["beta_hi"]) + add).tolist()}
    rec["sha256_of_tables"] = "x" * 64
    p = os.path.join(tmp, "ch6_backoffs_R1.json")
    json.dump(rec, open(p, "w"))
    gp = os.path.join(tmp, "ch6_import_gains_cells_R1.json")
    co = {"pv_total_kw": -0.97, "sbrc_bldg_kw": 0.75, "ent1_bldg_kw": 0.72}       # B2: the fit's other coefficients
    json.dump({"cells": {"src9_pv1": {"gains": {"bess": 0.97, "ev": 0.86, "dr": 0.79}, "sha256": "a",
                                      "stats": {"coefficients": co}},
                         "src25_pv9": {"gains": {"bess": 0.98, "ev": 0.9, "dr": 0.8}, "sha256": "b",
                                       "stats": {"coefficients": dict(co, pv_total_kw=-0.98)}}}}, open(gp, "w"))
    res = os.path.join(tmp, "res")
    os.makedirs(res)
    w = ALL["D"]
    m = np.arange(w["start_min"], w["end_min"])
    grid = 300.0 - 900.0 * np.maximum(0.0, np.sin((m % 1440 - 360) / 1440.0 * 2 * np.pi))
    pd.DataFrame({"minute": m, "grid_kw": grid}).to_csv(os.path.join(res, CAL.EXPORT_RUN + "_results.csv"), index=False)
    ex = CAL.export_limit(res)
    ep = os.path.join(tmp, "ch6_envelope_export_R1.json")
    json.dump(ex, open(ep, "w"))
    qp = os.path.join(tmp, "ch6_qguard_R1.json")
    json.dump({"cells": {"src25_pv9": {"pass": True, "median_kvar": 0.5, "p95_kvar": 3.0}}}, open(qp, "w"))
    return p, gp, ep, ex, grid, qp


def test_calib_export_and_envelope():
    tmp = tempfile.mkdtemp()
    try:
        _, _, ep, ex, grid, _ = calib_files(tmp)
        p95 = float(np.percentile(np.maximum(0.0, -grid), 95.0, method="higher"))
        ok(ex["export_limit_kw"] == np.floor(p95 / 100.0) * 100.0 and ex["export_p95_kw"] == p95,
           "export limit: the 95th percentile of export over D, rounded down to 100 kW (%s)" % ex["export_limit_kw"])
        env = EN.load("export", ep)
        ok(env.events == [] and env.days == [], "the export envelope has no step-down (per_week 0)")
        lim_i, lim_e = env.limit_at(np.array([1440, 30000, 300000]))
        ok(np.all(lim_i == EN.EXPORT_NONE_KW) and np.all(lim_e == ex["export_limit_kw"]), "no import limit; the export limit flat")
        ok(len(EN.load("flexible").events) > 0, "the registered levels keep their step-downs")
        # write once
        out = os.path.join(tmp, "w.json")
        ok(CAL._write_once(out, {"a": 1, "b": 2}, ["a"]) == 0 and CAL._write_once(out, {"a": 1, "b": 3}, ["a"]) == 0,
           "a second call with the same values confirms")
        ok(CAL._write_once(out, {"a": 2}, ["a"]) == 1 and json.load(open(out))["a"] == 1, "a second call with other values stops")
        # idle reference
        lev = ("bess:AIIM", "ev", "resp_dr", "sbrc_hvac")
        inj = np.array([[50.0, -30.0, 5.0, -100.0], [-20.0, -10.0, 0.0, -90.0]])
        ref = CAL.idle_reference(inj, lev, np.array([40.0, 12.0]))
        ok(np.array_equal(ref, np.array([[0.0, -40.0, 0.0, -100.0], [0.0, -12.0, 0.0, -90.0]])),
           "idle reference: batteries idle, EV uncurtailed, no shed, HVAC as realised")
    finally:
        shutil.rmtree(tmp)


def with_calib(fn):
    def run():
        tmp = tempfile.mkdtemp()
        saved = (CC.BACKOFFS_FILE, CC.GAINS_CELLS_FILE, CC.EXPORT_FILE, CC.QGUARD_FILE)
        try:
            files = calib_files(tmp)
            CC.BACKOFFS_FILE, CC.GAINS_CELLS_FILE, CC.EXPORT_FILE, CC.QGUARD_FILE = files[0], files[1], files[2], files[5]
            fn(tmp)
        finally:
            CC.BACKOFFS_FILE, CC.GAINS_CELLS_FILE, CC.EXPORT_FILE, CC.QGUARD_FILE = saved
            shutil.rmtree(tmp)
    run.__name__ = fn.__name__
    return run


@with_calib
def test_backoffs(tmp):
    g = json.load(open(CC.GATE1B_FILE))
    b = CC.backoffs(None, "0.05")
    ok(b["beta_lo"][0][0] == 9.0 and np.allclose(np.asarray(b["beta_lo"])[1:], np.asarray(g["alpha_0.05"]["beta_lo"])[1:]),
       "cell by cell the larger of gate 1b's and the second calibration's")
    b2 = CC.backoffs(2.0, "0.05")
    ok(np.allclose(np.asarray(b2["beta_hi"]), np.asarray(g["alpha_0.05"]["beta_hi"])),
       "a second calibration below gate 1b's leaves gate 1b's value")
    b3 = CC.backoffs(2.0, "0.01")
    ok(np.allclose(np.asarray(b3["beta_lo"])[1:], np.asarray(g["alpha_0.01"]["beta_lo"])[1:]), "alpha 0.01 from its own tables")
    z = CC.zero_backoffs()
    ok(not np.asarray(z["beta_lo"]).any() and not np.asarray(z["beta_hi"]).any(), "beta0: every back-off zero")
    saved = CC.BACKOFFS_FILE
    CC.BACKOFFS_FILE = os.path.join(tmp, "missing.json")
    try:
        CC.backoffs(None)
        ok(False, "a missing calibration file must be refused")
    except FileNotFoundError:
        ok(True, "")
    CC.BACKOFFS_FILE = saved


@with_calib
def test_config_every_run(tmp):
    ch5_guard, run_ch5 = run_ch6.load_ch5()
    model = json.load(open(os.path.join(HERE, "ch6_vmodel_R1.json")))
    pf = os.path.join(tmp, "prim_c5_hist.npz")
    np.savez(pf, x=np.zeros(1))
    sel = {"C5": {"setting": 2, "target": 220}, "C5NV": {"target": 222, "setting": 2}, "C4": {"target": 220}}
    eng = TV._write(tmp, "eng.py", TV.FAKE_ENGINE)
    made = 0
    for r in ch6_runs.matrix():
        if r["phase"] != 2 or r["arm"] not in CC.PLANNER_ARMS + CC.HOOK_ARMS:
            continue
        setting = CC.run_setting(r, sel) if r["arm"] not in CC.HOOK_ARMS else CC.SETTING_FOR_GATE_RUNS
        target = int(sel[ch6_runs.sel_key(r["arm"])]["target"]) if r["target"] == "sel" else int(r["target"])
        kw = dict(engine_path=eng, s=model["s_v_per_kvar"], curve_v=model["curve_v"], scale_s=1.0, out_dir=tmp,
                  tag="X", pert_args=ch6_runs.pert_args(r), perturbed_k=run_ch5.perturbed_k, perfect_file=pf,
                  hvac_cfg=HVAC_CFG)
        if r["variant"] == "fc_ar1":
            try:
                CC.config(r, target, setting, **kw)
                ok(False, "fc_ar1 must be refused by this build")
            except ValueError:
                ok(True, "")
            continue
        cfg, env, meta = CC.config(r, target, setting, **kw)
        made += 1
        st = dict(CC.SETTINGS[setting])
        if r["variant"] == "gates_toggled":
            st["gates"] = not st["gates"]
        w = ALL[r["window"]]
        planner = r["arm"] not in CC.HOOK_ARMS
        ok(cfg["switch_on_min"] == (w["switch_on_min"] if planner else 10 ** 9)
           and cfg["stop_min"] == (ALL["D"]["end_min"] if r["window"] == "D1W" else w["end_min"]),
           "%s: switch-on 24 h before its window (planner arms), stop at the window's end" % r["name"])
        integ = r["arm"] in CC.INTEGRATED_ARMS
        ok(("pv_cap" in cfg) == integ and ("hvac" in cfg) == (integ and r["variant"] != "hvac_off")
           and (cfg.get("pv_cap") in (None, {"mode": "plan"})) and meta["pv_cap"] == integ,
           "%s: B2, the PV cap and the HVAC lever for C5 (HVAC off in its variant)" % r["name"])
        if integ and int(r["src"]) == 25:
            pvf = json.load(open(CC.PV_COLUMNS_FILE))["cells"]["src25_pv9"]["pv_k"]
            kb = ch6_kmap.load(ch6_kmap.k_file(25, 9))["buses"]
            want_pk = {b: [pvf[b]["v_per_kw"][pvf[b]["bus_order"].index(x)] for x in kb] for b in pvf}
            ok(cfg.get("pv_k") == want_pk and all(len(v) == len(kb) for v in cfg["pv_k"].values()),
               "%s: B2, the measured PV columns by bus name in the matrix's order" % r["name"])
            ok(sorted(cfg.get("pv_k", {})) == ["11", "12", "17"] and cfg["import_gain_pv"] == 0.98
               and cfg["hvac"]["import_gain"] == [0.75, 0.72], "%s: B2, the cell's PV columns and gains" % r["name"])
        if integ and (int(r["src"]), int(r["pv"])) == (7, 1):
            ok("pv_k" not in cfg and "import_gain" not in cfg["hvac"], "%s: B2, 7 MVA columns and gains as dev22" % r["name"])
        ok(cfg["interface"] == CC.IFACE.get(r["variant"], ("I1", 1.0) if r["variant"] == "planner_alone"
                                            else CC.DEFAULT_INTERFACE)[0]
           and CC.DEFAULT_INTERFACE == ("I2", 1.0) and cfg["reference"] == "idle"
           and cfg["tier_order"] == "services_first" and cfg["simultaneous"] == "allow" and cfg["time_budget_s"] == 60.0,
           "%s: the frozen design" % r["name"])
        ok(cfg["voltage_rows"] == (r["arm"] == "C5") and (cfg["hedge"] is not None) == (r["arm"] == "C5"),
           "%s: voltage rows and hedge for C5 only" % r["name"])
        ok((cfg["gate"] is not None) == (st["gates"] and planner) and (cfg["price_gate"] is not None) == (st["gates"] and r["arm"] == "C5"),
           "%s: gates as the setting says (price gate only with tier A)" % r["name"])
        ok(cfg["offset_decay_h"] == st["decay_h"], "%s: anchor decay as the setting says" % r["name"])
        ok(cfg["target_v"] == target and cfg["import_gain"]["bess"] == {7: 0.966, 9: 0.97, 25: 0.98}[r["src"]],
           "%s: target and the cell's import gains" % r["name"])
        bl = np.asarray(cfg["backoffs"]["beta_lo"])
        if r["variant"] == "beta0":
            ok(not bl.any(), "%s: zero back-offs" % r["name"])
        else:
            want = CC.backoffs(st["decay_h"], "0.01" if r["variant"] == "alpha001" else "0.05")
            ok(np.array_equal(bl, np.asarray(want["beta_lo"])), "%s: back-offs of its forecaster" % r["name"])
        ok(cfg.get("planner_alone", False) == (r["variant"] == "planner_alone")
           and (cfg.get("horizon") == {"n_tail": 0}) == (r["variant"] == "h24_notail")
           and (cfg.get("omega") == 0.0) == (r["variant"] == "no_reserve")
           and ("perfect" in cfg) == (r["variant"] == "fc_perfect"), "%s: one change per mechanism arm" % r["name"])
        if r["pert"].startswith("ks"):
            ok(np.allclose(cfg["k_factor"], float(r["pert"][2:])), "%s: matrix scaled" % r["name"])
        elif r["pert"] == "kp0.3s1":
            raw = json.load(open(ch6_kmap.k_file(7, 1)))
            kp = run_ch5.perturbed_k(raw, 1.0, 0.3, 1)
            K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
            want_f = np.array([[kp["K"][b][l] / raw["K"][b][l] if raw["K"][b][l] else 1.0 for l in K["levers"]]
                               for b in K["buses"]])
            ok(np.array_equal(cfg["k_factor"], want_f), "%s: the per-element draw C4 receives (C4's copy over the file's)"
               % r["name"])
            ok(np.abs(cfg["k_factor"] - 1.0).max() <= 0.3 + 1e-12 and np.abs(cfg["k_factor"] - 1.0).max() > 0.1,
               "%s: factors within 30 %%" % r["name"])
        else:
            ok("k_factor" not in cfg, "%s: no matrix factor" % r["name"])
        age = {"age2": 2, "age5": 5}.get(r["pert"], 1)
        sd = {"vn0.5": 0.5, "vn1": 1.0}.get(r["pert"], 0.0)
        ok(cfg.get("v_age_min", 1) == age and cfg.get("v_noise_sd_v", 0.0) == sd
           and (cfg.get("v_noise_seed") == 2) == (sd > 0), "%s: C5's telemetry under the perturbation" % r["name"])
        if r["variant"] in CC.ENV:
            lvl = CC.ENV[r["variant"]]
            ok(env["level"] == lvl and env["margin_kw"] == 2.0 and cfg["envelope"]["level"] == lvl
               and (cfg["evening_reserve"] is not None) == (planner and lvl != "export"),
               "%s: envelope, minute hook and evening reserve" % r["name"])
        else:
            ok(env is None and cfg["envelope"] is None and cfg["evening_reserve"] is None, "%s: no envelope" % r["name"])
        base_smoke = r["window"] == "SMOKE" and r["arm"] == "C5" and r["variant"] == "smoke" and not r["pert"]
        ok(cfg["dump_at"] == (list(range(1440, 2880, 15)) if base_smoke else []),
           "%s: plan dumps for gate 6 (a) in the two base C5 smoke runs only" % r["name"])
        ok(cfg["pv_scale"] == float(r["pv"]) and (meta["setting"] is None) == (r["arm"] in CC.HOOK_ARMS),
           "%s: the run's PV scale; no setting recorded for C4E" % r["name"])
        # the runtime accepts the configuration (stand-in engine; the cell's own matrix)
        cos = T5.make_cosim()
        c = dict(cfg)
        c["engine_path"] = eng
        if "perfect" in c:
            c.pop("perfect")
        for k in ("hvac",):                                       # B2: the HVAC lever has its own tests
            c.pop(k, None)
        if "pv_cap" in c:
            cos = TP.make_cosim()                                 # B2: a stand-in with PV, for the PV cap and pv_k
        rt = ch6_c5.C5Runtime(cos, c)
        ok(rt.switch_on == cfg["switch_on_min"] and rt.interface == cfg["interface"], "%s: the runtime takes it" % r["name"])
    ok(made == sum(1 for r in ch6_runs.matrix() if r["phase"] == 2 and r["arm"] in ("C5", "C5NV", "C4E")) - 2,
       "every planner and hook run of phase 2 has a configuration (%d)" % made)
    # barred runs and refusals (Part 1b Section 9)
    r25 = ch6_runs.by_name()["CH6R1_C5_pv9_src25_D_uv222"]
    rex = ch6_runs.by_name()["CH6R1_C4E_pv9_src25_D_uv222_env_export"]
    ok(CC.barred(r25) is None and CC.barred(rex) is None, "nothing barred with a passed check and a positive limit")
    json.dump({"cells": {"src25_pv9": {"pass": False}}}, open(CC.QGUARD_FILE, "w"))
    ok(CC.barred(r25) == "the inverter check of src25_pv9 failed" and CC.barred(rex) is None,
       "a failed inverter check bars the planner runs at 25 MVA, not C4E")
    try:
        CC.config(r25, 222, 2, engine_path=eng, s=model["s_v_per_kvar"], curve_v=model["curve_v"], scale_s=1.0, out_dir=tmp, tag="X")
        ok(False, "config must refuse a 25 MVA planner run after a failed inverter check")
    except ValueError:
        ok(True, "")
    ex = json.load(open(CC.EXPORT_FILE))
    ex["export_limit_kw"] = 0.0
    json.dump(ex, open(CC.EXPORT_FILE, "w"))
    ok(CC.barred(rex) == "the export limit is 0 kW", "a zero export limit bars the export runs")
    ok(CC.run_setting(ch6_runs.by_name()["CH6R1_C5_pv1_src7_W_uv222_setting3"], {}) == 3
       and CC.run_setting(ch6_runs.by_name()["CH6R1_C5_pv1_src7_W_uv222_setting1_repeat"], {}) == 1
       and CC.run_setting(ch6_runs.by_name()["CH6R1_C5_pv1_src7_SMOKE_uv222_smoke"], {}) == 1, "settings of W and gate runs")
    try:
        CC.run_setting(ch6_runs.by_name()["CH6R1_C5_pv1_src7_D_uv220"], {})
        ok(False, "a run after the W selection needs it")
    except LookupError:
        ok(True, "")


def _fake_run(out_dir, r, target, setting, window, S=0.0, low=False, attempt=1, summary=True):
    tag = ch6_runs.file_tag(r, target, attempt)
    w = ALL[window]
    m = np.arange(w["start_min"], w["end_min"])
    d = {"minute": m, "ev_uncontrolled_kw": np.full(len(m), 60.0 * S / len(m)), "ev_actual_kw": np.zeros(len(m)),
         "resp_dr_kw": np.zeros(len(m))}
    for c in ch6_kpi.VCOLS:
        d[c] = np.full(len(m), 0.92)
    if low:
        d[ch6_kpi.VCOLS[0]][5] = 0.85
    pd.DataFrame(d).to_csv(os.path.join(out_dir, tag + "_results.csv"), index=False)
    meta = {"status": "complete", "run": tag, "twin_check": {"fmu_dead": {"SBRC": False}, "frozen_from": None},
            "ch6": {"matrix_name": r["name"], "attempt": attempt, "c5": {"setting": setting}}}
    json.dump(meta, open(os.path.join(out_dir, tag + "_meta.json"), "w"))
    if summary:
        json.dump({}, open(os.path.join(out_dir, tag + "_c5_summary.json"), "w"))
    return tag


def test_state_and_select():
    tmp = tempfile.mkdtemp()
    try:
        by = ch6_runs.by_name()
        S = {1: 120.0, 2: 60.0, 3: 90.0, 4: 60.0}
        for k in (1, 2, 3, 4):
            _fake_run(tmp, by["CH6R1_C5_pv1_src7_W_uv222_setting%d" % k], 222, k, "W", S=S[k], low=(k == 2))
        st, tag, _ = ch6_state.latest(by["CH6R1_C5_pv1_src7_W_uv222_setting3"], tmp, {})
        ok(st == "complete", "a C5 run with its record and summary is complete (%s)" % st)
        r1 = by["CH6R1_C5_pv1_src7_W_uv222_setting1_repeat"]
        _fake_run(tmp, r1, 222, 2, "W")
        ok(ch6_state.latest(r1, tmp, {})[0] == "C5 record missing or of another setting", "a record of another setting is not complete")
        r2 = by["CH6R1_C5_pv1_src7_SMOKE_uv222_smoke"]
        _fake_run(tmp, r2, 222, 1, "SMOKE", summary=False)
        ok(ch6_state.latest(r2, tmp, {})[0] == "C5 summary missing", "no C5 summary: not complete")
        ok(ch6_state.latest(by["CH6R1_C5_pv1_src7_D_uv220"], tmp, {})[0] == "needs selection", "a D run needs the kept setting")
        arm, ent = ch6_select.c5_setting(tmp, {})
        ok(arm == "C5" and ent["setting"] == 4, "C5's setting: fewest minutes below 216 V, then least S, a tie to the lower number "
                                                "(setting 2 has a minute below 216 V; 4 ties none)")
        sel = {"C5": {"setting": 4}}
        for t, s_ in zip((218, 220, 222, 224), (400.0, 50.0, 52.0, 300.0)):
            _fake_run(tmp, by["CH6R1_C5_pv1_src7_D_uv%d" % t], t, 4, "D", S=s_)
        arm, ent = ch6_select.c5_target(tmp, sel)
        ok(arm == "C5" and ent["target"] == 222 and ent["setting"] == 4, "C5's target by Part 1a's rule (%s)" % ent["target"])
        for t in (218, 220, 222, 224):
            _fake_run(tmp, by["CH6R1_C5NV_pv1_src7_D_uv%d" % t], t, 3, "D", S=100.0)
        try:
            ch6_select.c5nv_target(tmp, sel)
            ok(False, "C5-NV runs of another setting must be refused")
        except SystemExit:
            ok(True, "")
    finally:
        shutil.rmtree(tmp)


def test_gate_helpers():
    tmp = tempfile.mkdtemp()
    try:
        a = pd.DataFrame({"minute": np.arange(100), "x": np.arange(100.0), "run": "A"})
        b = a.copy()
        b["run"] = "B"
        b.loc[80, "x"] = -1.0
        pa, pb = os.path.join(tmp, "a.csv"), os.path.join(tmp, "b.csv")
        a.to_csv(pa, index=False)
        b.to_csv(pb, index=False)
        cells, diff = GP.compare_range(pa, pb, 10, 70)
        ok(cells == 120 and diff == [], "equal before the minute that differs; the run name is not compared")
        cells, diff = GP.compare_range(pa, pb, 10, 90)
        ok(len(diff) == 1 and "minute 80" in diff[0], "a differing cell is found with its minute")
        cells, diff = GP.compare_range(pa, pb, 50, 150)
        ok(any("holds 50 of its 100 minutes" in d for d in diff), "a window the files do not cover is reported")
        x = {"stages": [{"tier": "A", "value": 1.0, "seconds": 0.3}], "p": np.array([1.0, 2.0]), "seconds": 1.2, "ok": True}
        y = {"stages": [{"tier": "A", "value": 1.0, "seconds": 0.9}], "p": np.array([1.0, 2.0]), "seconds": 2.0, "ok": True}
        ok(GP._outputs_equal(x, y), "outputs equal apart from solve times")
        y["p"] = np.array([1.0, 2.0 + 1e-15])
        ok(not GP._outputs_equal(x, y), "any other difference counts, however small")
        # gate 6 (a) with a stand-in planner: timing and identity
        import ch6_planner as P

        class Fake:
            calls = [0]

            def __init__(self, static):
                self.static = static

            def solve(self, dyn):
                Fake.calls[0] += 1
                return {"p": np.array([dyn["x"]]), "seconds": 0.0, "stages": [{"tier": "A", "value": dyn["x"]}]}
        saved = (P.Planner, ch6_state.latest)
        try:
            P.Planner = Fake
            tags = {}
            for n in GP.SMOKE[:2]:
                tags[n] = n
                for t in range(1455, 1455 + 15 * 90, 15):
                    pickle.dump({"t": t, "static": {}, "dyn": {"x": float(t)}}, open(os.path.join(tmp, n + "_plan_t%d.pkl" % t), "wb"))
            ch6_state.latest = lambda r, out_dir, sel: ("complete", r["name"], 1)
            res, bad, det = GP.gate6a(tmp, {})
            ok(res == "PASS" and det["states"] == 180 and det["solves"] == 540 and Fake.calls[0] == 540
               and det["identity"] == "PASS", "gate 6 (a): 90 states per run, 3 solves each")

            class Drift(Fake):
                def solve(self, dyn):
                    Fake.calls[0] += 1
                    return {"p": np.array([dyn["x"] + Fake.calls[0]]), "seconds": 0.0}
            P.Planner = Drift
            res, bad, det = GP.gate6a(tmp, {})
            ok(res == "PASS" and det["identity"] == "FAIL" and det["identity_differences"],
               "gate 6 (a): timing is the verdict; differing repeat solves are reported as identity FAIL")
            os.remove(os.path.join(tmp, GP.SMOKE[0] + "_plan_t1455.pkl"))
            P.Planner = Fake
            res, bad, det = GP.gate6a(tmp, {})
            ok(res == "FAIL" and any("at least 90" in x for x in bad), "fewer than 90 dumped states: FAIL")
            ok(GP.scored(tmp, "6a") is None, "nothing scored yet")
            import ch6_gates
            ch6_gates.record(tmp, "6a", "NOT SCORED", {})
            ch6_gates.record(tmp, "6a", "FAIL", {"n": 1})
            ch6_gates.record(tmp, "6a", "PASS", {"n": 2})
            ok(GP.scored(tmp, "6a")["detail"] == {"n": 1}, "the first PASS or FAIL is the verdict")
        finally:
            P.Planner, ch6_state.latest = saved
    finally:
        shutil.rmtree(tmp)


def test_gate3():
    tmp = tempfile.mkdtemp()
    try:
        S = {"D": (1000.0, 1040.0), "U1": (500.0, 520.0), "U4": (2000.0, 2050.0)}
        for (parent, abl, win) in GP.HVAC_PAIRS:
            par = parent[0] if isinstance(parent, tuple) else parent
            for nm, s_ in ((par, S[win][0]), (abl, S[win][1])):
                w = ALL[win]
                m = np.arange(w["start_min"], w["end_min"])
                d = {"minute": m, "ev_uncontrolled_kw": np.full(len(m), 60.0 * s_ / len(m)), "ev_actual_kw": np.zeros(len(m)),
                     "resp_dr_kw": np.zeros(len(m))}
                for c in ch6_kpi.VCOLS:
                    d[c] = np.full(len(m), 0.92)
                pd.DataFrame(d).to_csv(os.path.join(tmp, nm + "_results.csv"), index=False)
        res, bad, det = GP.gate3(tmp, {})
        ok(res == "FAIL" and len(det["pairs"]) == 3, "gate 3: rises of 4 %, 4 % and 2.5 % are below 5 % (FAIL)")
        w = ALL["U4"]
        m = np.arange(w["start_min"], w["end_min"])
        d = pd.read_csv(os.path.join(tmp, "CH5R18_C4xH_pv1_src7_w2_jun_results.csv"))
        d["ev_uncontrolled_kw"] = 60.0 * 2200.0 / len(m)
        d.to_csv(os.path.join(tmp, "CH5R18_C4xH_pv1_src7_w2_jun_results.csv"), index=False)
        res, bad, det = GP.gate3(tmp, {})
        ok(res == "PASS", "gate 3 passes when one pair's rise exceeds 5 % of its parent's S (200 against 100 kWh)")
        os.remove(os.path.join(tmp, "CH5R17_C4xH_pv1_src7_w2_results.csv"))
        res, bad, det = GP.gate3(tmp, {})
        ok(res == "NOT SCORED", "a missing file: not scored")
    finally:
        shutil.rmtree(tmp)


def test_stages():
    p2 = ch6_runs.phase2()
    st = [ch6_runs.stage2(r) for r in p2]
    ok(st == sorted(st, key=ch6_runs.STAGES2.index) and len(p2) == 109, "phase 2: 109 runs in stage order")
    ok([st.count(s) for s in ch6_runs.PART1B_STAGES] == [16, 1, 4, 1, 4, 4],
       "before Part 2: 16 + 1 gate runs, 4 on W, the repeat, 4 + 4 on D")
    ok(all(ch6_runs.stage2(r) == "b2" for r in p2 if r["arm"] in ("OFO", "C5_OFO") or r["variant"] == "fc_ar1"), "drop B2 last")
    ok(ch6_runs.sel_key("C4E") == "C4" and ch6_runs.sel_key("C5_OFO") == "C5" and ch6_runs.sel_key("C5") == "C5", "selection keys")


if __name__ == "__main__":
    test_stages()
    test_calib_export_and_envelope()
    test_backoffs()
    test_state_and_select()
    test_gate_helpers()
    test_gate3()
    test_config_every_run()
    print("test_ch6_campaign: %d checks passed" % N[0])

"""Tests of build CH6-R1.B2's wiring and records (CH6_RECORD.md 3bt): W1 to W4 and R1 to R6. Run: python test_ch6_b2.py"""
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ch6_c5_campaign as CC   # noqa: E402
import ch6_guard               # noqa: E402
import ch6_hvac                # noqa: E402
import ch6_runs                # noqa: E402
import run_ch6                 # noqa: E402
from ch6_fortnights import ALL  # noqa: E402

N = [0]


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def test_windows():
    """W1, W2, W4: the one-week windows on D."""
    ok(run_ch6.DEV_C5["D7w1"] == ("7", "1", ["--weeks", "1"]) and run_ch6.DEV_C5["D7"] == ("7", "1", ["--weeks", "2"]),
       "D7w1 is D7 with one logged week; D7 unchanged")
    ok(run_ch6.DEV_C5["D25w1"] == ("25", "9", ["--weeks", "1"]) and run_ch6.DEV_PV_K == {"D25w1": "src25_pv9"},
       "D25w1: one week at 25 MVA, PV x9, with that cell's measured PV columns")
    pvc = json.load(open(run_ch6.PV_COLUMNS_FILE))["cells"]["src25_pv9"]
    ok(sorted(pvc["pv_k"]) == ["11", "12", "17"] and pvc["pass"] is False,
       "the 25 MVA cell has measured PV columns for buses 11, 12 and 17 (check P2 failed there)")
    w, d = ALL["D1W"], ALL["D"]
    ok(w["start_min"] == d["start_min"] == 1440 and w["end_min"] == 11520 and w["switch_on_min"] == 0
       and w["days"] == 7 and d["end_min"] == 21600 and d["days"] == 14, "D1W is the first week of D; D unchanged")
    ok(ch6_runs.driver_window("D1W") == ["--weeks", "1", "--period", "D"]
       and ch6_runs.driver_window("D") == ["--weeks", "2", "--period", "D"],
       "D1W runs in D's period (FMU stop 15 days) with one logged week")
    ok("D1W" not in run_ch6._LABEL and "D1W" not in run_ch6.periods(), "D1W adds no period to the driver")


def test_guard_environment():
    """R2: the guard's environment check."""
    req = {k: v for k, v in json.load(open(os.path.join(HERE, "ch6_environment.json"))).items() if k != "what"}
    ok(req == {"python": "3.12.9", "numpy": "2.3.0", "pandas": "2.3.2", "scipy": "1.18.1", "numpy_installer": "conda",
               "numpy_conda_record": "numpy-2.3.0-py312h3647826_0.json"}, "the PC's environment as recorded in 3bn")
    good = dict(req, numpy_pip_libs=False)
    ok(ch6_guard.env_problems(req, good) == [], "the PC's environment passes")
    pypi = dict(good, numpy_installer="pip", numpy_conda_record=None, numpy_pip_libs=True)
    bad = ch6_guard.env_problems(req, pypi)
    ok(len(bad) == 3 and any("numpy_installer" in b for b in bad) and any("numpy.libs" in b for b in bad),
       "the PyPI build of numpy 2.3.0 is refused, with the reasons: %s" % bad)
    ok(ch6_guard.env_problems(req, dict(good, numpy="2.5.5"))[0].startswith("numpy is 2.5.5"), "another numpy is refused")
    ok(ch6_guard.env_problems({"scipy": "1.18.1"}, dict(good, numpy="9")) == [], "only what the manifest fixes is checked")
    tmp = tempfile.mkdtemp()
    try:
        f = os.path.join(tmp, "a.py")
        open(f, "w").write("x = 1\n")
        man = {"release": "CH6-R1", "version": "T", "git_commit": "0" * 40, "files": {"a.py": ch6_guard.sha256(f)},
               "requires": req}
        json.dump(man, open(os.path.join(tmp, ch6_guard.MANIFEST), "w"))
        refused = False
        try:
            ch6_guard.verify(tmp, quiet=True)                   # this workspace is not the PC's environment
        except SystemExit as e:
            refused = e.code == 2
        ok(refused, "the guard refuses to start in another environment")
        ok(ch6_guard.verify(tmp, quiet=True, check_env=False)["version"] == "T", "check_env=False checks files only")
    finally:
        import shutil
        shutil.rmtree(tmp)
    have = ch6_guard.environment()
    ok(set(have) == {"python", "numpy", "pandas", "scipy", "numpy_installer", "numpy_conda_record", "numpy_pip_libs"},
       "the environment record has every field")


def test_records():
    """R1, R3, R6."""
    summ = {"hvac": {"counts": 1}, "pv_cap": {"n": 2}, "interface": "I2"}
    rec = {"hvac": {"gap_min": 240}, "pv_cap": {"mode": "plan"}, "envelope_hook": {"installed": True}}
    out = run_ch6.merge_summary(dict(summ), rec)
    ok(out["hvac"] == {"counts": 1} and out["pv_cap"] == {"n": 2} and out["install_hvac"] == {"gap_min": 240}
       and out["install_pv_cap"] == {"mode": "plan"} and out["envelope_hook"] == {"installed": True},
       "R3: the install record no longer replaces the lever counts (review M5)")
    a, b = run_ch6.reference_solve(), run_ch6.reference_solve()
    ok(a["status"] == 0 and a["objective"] == b["objective"] and a["n"] == 4000 and a["seconds"] > 0,
       "R6: the reference solve is fixed and solves (%s)" % a)
    pv = run_ch6.ch6_provenance({"version": "V", "git_commit": "c"}, {"label": "x"})
    ok(pv["planner_sha256"] == ch6_guard.sha256(os.path.join(HERE, "ch6_planner.py")) and pv["options"] == {"label": "x"}
       and set(pv["environment"]) >= {"numpy", "numpy_installer"}, "R1: version, planner hash, options, environment")
    tmp = tempfile.mkdtemp()
    try:
        m = {"run": "TAG", "started": "2026-12-17T10:00:00"}
        json.dump(m, open(os.path.join(tmp, "TAG_meta.json"), "w"))
        ok(run_ch6.amend_meta(tmp, "TAG", "2026-12-17T09:59:59", {"v": 1})
           and json.load(open(os.path.join(tmp, "TAG_meta.json")))["ch6"] == {"v": 1}, "R1: the run's own metadata amended")
        ok(not run_ch6.amend_meta(tmp, "TAG", "2026-12-17T09:59:59", {"v": 2}), "never twice")
        json.dump(dict(m, started="2026-12-01T00:00:00"), open(os.path.join(tmp, "OLD_meta.json"), "w"))
        ok(not run_ch6.amend_meta(tmp, "OLD", "2026-12-17T09:59:59", {"v": 1}), "never an older run's")
    finally:
        import shutil
        shutil.rmtree(tmp)


def test_event_estimate():
    """R5: a chosen event carries its plan-time estimate; others none."""
    ns = types.SimpleNamespace(pending=[], pending_t=0, n_ct={"plans_with_event": 0, "events_planned_now": 0},
                               types=[{"building": "SBRC", "mode": 5, "dur_min": 60},
                                      {"building": "Ent1", "mode": 2, "dur_min": 60}],
                               _est={(0, 0): {"dP_kw": -2.1, "band_kw": 0.5, "onset_min": 3.0,
                                              "payback_kwh": {"up": 2.0, "down": 0.5, "mid": 1.2}}})
    out = ch6_hvac.HVACLever.take(ns, 100, {"hvac": {"chosen": [(0, 0), (1, 4)]}})
    ev = out["hvac_events"]
    ok(ev[0]["estimate"]["dP_kw"] == -2.1 and ev[0]["estimate"]["payback_kwh"]["mid"] == 1.2 and ev[1]["estimate"] is None
       and ev[0]["start_step"] == 0 and ev[1]["start_step"] == 4, "the chosen events and their estimates")


def test_measured_pv_columns():
    """W2, W3: the measured PV columns are read by bus name into the matrix's bus order, and the runtime takes them."""
    import ch6_c5
    import ch6_kmap
    import test_ch6_pvcap as TP
    import test_ch6_vmodel as TV
    rec = json.load(open(CC.PV_COLUMNS_FILE))["cells"]["src25_pv9"]["pv_k"]
    kb = list(ch6_kmap.load(ch6_kmap.k_file(25, 9))["buses"])
    pk = CC.measured_pv_k("src25_pv9", kb)
    ok(sorted(pk) == ["11", "12", "17"] and all(
        pk[b][i] == rec[b]["v_per_kw"][rec[b]["bus_order"].index(x)] for b in pk for i, x in enumerate(kb)),
       "each value by bus name")
    rev = list(reversed(kb))
    pr = CC.measured_pv_k("src25_pv9", rev)
    ok(all(pr[b] == list(reversed(pk[b])) for b in pk), "another bus order gives the same values by name")
    ok(CC.measured_pv_k("src7_pv1", kb) is None and CC.measured_pv_k("src9_pv1", kb) is None,
       "no measured columns where check P2 passed")
    tmp = tempfile.mkdtemp()
    try:
        bad = os.path.join(tmp, "bad.json")
        json.dump({"cells": {"x": {"pv_k": {"11": {"bus_order": ["2"], "v_per_kw": [0.1]}}}}}, open(bad, "w"))
        try:
            CC.measured_pv_k("x", kb, bad)
            ok(False, "a column that does not cover the matrix's buses is refused")
        except ValueError:
            ok(True, "")
        eng = TV._write(tmp, "eng.py", TV.FAKE_ENGINE)
        cfg = {"engine_path": eng, "s": [0.0295] * 8 + [0.0351], "curve_v": list(TV.CURVE),
               "k_file": ch6_kmap.k_file(25, 9), "switch_on_min": 0, "target_v": 222.0, "stop_min": 1440,
               "time_budget_s": 30.0, "backoffs": {"lead_edges_h": [0, 1, 4, 24, 48], "tod_edges_h": [0, 6, 12, 18, 24],
                                                   "beta_lo": [[1.0] * 4] * 4, "beta_hi": [[1.0] * 4] * 4},
               "pv_cap": {"mode": "plan"}, "import_gain_pv": 0.98, "pv_k": pk}
        rt = ch6_c5.C5Runtime(TP.make_cosim(), cfg)
        ok(rt.kpv_src == {"11": "measured (pv_k)", "12": "measured (pv_k)", "17": "measured (pv_k)"}
           and all(abs(rt.Kpv[:, j] - pk[b]).max() == 0.0 for j, b in enumerate(["11", "12", "17"])
                   if [rt.units[i]["bus"] for i in rt.pv_u][j] == b),
           "the runtime uses the measured columns (%s)" % rt.kpv_src)
    finally:
        import shutil
        shutil.rmtree(tmp)


def _stand_in(tmp, res, eng, seen):
    """A stand-in for the Chapter 5 driver: binds the run-time layer on a stand-in engine and writes the metadata."""
    import datetime
    import test_ch6_pvcap as TP

    class G:
        @staticmethod
        def load_manifest():
            return {"inputs": {"Fb_Lookup_Table_v5.xlsx": {"sha256": "x"}}}

        @staticmethod
        def input_path(name, m):
            return eng if name == "g2b_engine.py" else os.path.join(tmp, name)
    r5 = types.SimpleNamespace()
    cos = TP.make_cosim()
    cos.OUTPUT_DIR = res
    r5.load_module = lambda name, path: cos
    r5.perturbed_k = lambda *a, **k: None

    def main():
        m = r5.load_module("g2b_engine", eng)
        sys.modules["g2b_engine"] = m
        seen["tou"] = m.BESSController.tou_step
        seen["argv"] = list(sys.argv)
        if "--pv-scale" in sys.argv:                    # B2.2: as the Chapter 5 driver, the engine takes the run's scale
            m.PV_SCALE = float(sys.argv[sys.argv.index("--pv-scale") + 1])
        tag = r5.run_tag()
        json.dump({"run": tag, "started": datetime.datetime.now().isoformat(timespec="seconds"), "status": "complete",
                   "twin_check": {"fmu_dead": {"a": False}, "frozen_from": None}},
                  open(os.path.join(res, tag + "_meta.json"), "w"))
        open(os.path.join(res, tag + "_results.csv"), "w").write("minute\n")
        return 0
    r5.main = main
    return G, r5


def cos_seen(seen):
    """The PV scale the stand-in engine took from the driver's arguments (1 when none was given)."""
    a = seen["argv"]
    return a[a.index("--pv-scale") + 1] if "--pv-scale" in a else 1.0


def test_runner_end_to_end():
    """The runner's B2 paths driven end to end on a stand-in driver: dev_c5 D7w1 and D25w1 (measured PV columns, the
    metadata block), and campaign_c5 for C4RE (C4R's schedule wrapped by the run-time layer; the run's state) and for
    C5 at 25 MVA (I2, the PV cap with measured columns, HVAC off in its variant)."""
    import contextlib
    import io
    import shutil
    import ch6_state
    import test_ch6_campaign as TC
    import test_ch6_vmodel as TV
    if run_ch6.R18 not in sys.path:                     # as the real load_ch5 does
        sys.path.insert(0, run_ch6.R18)
    tmp = tempfile.mkdtemp()
    saved = (run_ch6.load_ch5, ch6_guard.sha256, list(sys.argv), CC.BACKOFFS_FILE, CC.GAINS_CELLS_FILE, CC.EXPORT_FILE,
             CC.QGUARD_FILE, sys.modules.get("g2b_engine"))
    try:
        res = os.path.join(tmp, "OpenDSS_CSV_Exports", "results")
        os.makedirs(res)
        eng = TV._write(tmp, "g2b_engine.py", TV.FAKE_ENGINE)
        seen = {}
        run_ch6.load_ch5 = lambda: _stand_in(tmp, res, eng, seen)
        ch6_guard.sha256 = lambda p: "m" * 64 if p.endswith(ch6_guard.MANIFEST) else saved[1](p)
        man = {"version": "CH6-R1.B2.1", "git_commit": "a" * 40}
        with contextlib.redirect_stdout(io.StringIO()):
            for which, pvcap in (("D7w1", "plan"), ("D25w1", "plan")):
                rc = run_ch6.dev_c5(which, "t", interface="I2", pv_cap=pvcap, man=man, options={"x": 1})
                tag = "DEV_C5_%s_t" % which
                meta = json.load(open(os.path.join(res, tag + "_meta.json")))
                summ = json.load(open(os.path.join(res, tag + "_c5_summary.json")))
                ok(rc == 0 and seen["argv"][-2:] == ["--weeks", "1"] and meta["ch6"]["dev_key"] == which
                   and meta["ch6"]["version"] == "CH6-R1.B2.1" and meta["ch6"]["options"] == {"x": 1}
                   and meta["ch6"]["planner_sha256"] == run_ch6.planner_sha256()
                   and set(meta["ch6"]["reference_solve"]) == {"start", "end"}, "%s: the run and its metadata" % which)
                cols = summ["pv_cap"]["columns"]
                if which == "D25w1":
                    ok(cols == {"11": "measured (pv_k)", "12": "measured (pv_k)", "17": "measured (pv_k)"}
                       and summ["cell_stand_ins"] is not None, "D25w1: measured PV columns, stand-ins recorded")
                else:
                    ok(all(v.startswith("battery column") for v in cols.values()) and "cell_stand_ins" not in summ,
                       "D7w1: the battery columns, as dev22")
                ok(summ["interface"] == "I2" and "install_interface" in summ and "install_pv_cap" in summ,
                   "%s: the summary keeps the runtime's keys" % which)
                pv = float(run_ch6.DEV_C5[which][1])
                ok(summ["pv_scale"] == pv and float(cos_seen(seen)) == pv,
                   "%s: B2.2, the planner's PV scale is the run's (%s; engine %s)" % (which, summ["pv_scale"], pv))
            files = TC.calib_files(tmp)
            CC.BACKOFFS_FILE, CC.GAINS_CELLS_FILE, CC.EXPORT_FILE, CC.QGUARD_FILE = files[0], files[1], files[2], files[5]
            sel = {"C4R": {"setting": 2, "target": 220}, "C4": {"target": 220}, "C5": {"setting": 1, "target": 222}}
            json.dump(sel, open(os.path.join(res, run_ch6.SELECTION), "w"))
            a = types.SimpleNamespace(part1b_deposited="t", part2_deposited="t", attempt=1)
            r = dict(ch6_runs.by_name()["CH6R1_C4E_pv1_src7_D_uvsel_env_flexible"], arm="C4RE", name="TEST_C4RE")
            rc = run_ch6.campaign_c5(r, a, man)
            tag = ch6_runs.file_tag(r, 220, 1)
            meta = json.load(open(os.path.join(res, tag + "_meta.json")))
            inner = [c.cell_contents for c in (seen["tou"].__closure__ or ()) if callable(c.cell_contents)]
            ok(rc == 0 and meta["ch6"]["c4r"]["setting"] == 2 and [f.__name__ for f in inner] == ["c4r_step"],
               "C4RE: C4R's schedule is installed first and wrapped by the run-time layer")
            ok(ch6_state.latest(r, res, sel)[0] == "complete"
               and ch6_state.latest(r, res, dict(sel, C4R={"setting": 3, "target": 220}))[0].startswith("C4R schedule"),
               "C4RE: its state, with C4R's setting checked")
            r = dict(ch6_runs.by_name()["CH6R1_C5_pv9_src25_D_uv222"], variant="hvac_off", name="TEST_C5_25")
            rc = run_ch6.campaign_c5(r, a, man)
            tag = ch6_runs.file_tag(r, 222, 1)
            meta = json.load(open(os.path.join(res, tag + "_meta.json")))
            summ = json.load(open(os.path.join(res, tag + "_c5_summary.json")))
            ok(rc == 0 and summ["interface"] == "I2" and summ["hvac"] is None
               and summ["pv_cap"]["columns"] == {"11": "measured (pv_k)", "12": "measured (pv_k)", "17": "measured (pv_k)"}
               and meta["ch6"]["c5"]["pv_cap"] is True and meta["ch6"]["c5"]["hvac"] is False
               and meta["ch6"]["planner_sha256"] == run_ch6.planner_sha256() and meta["ch6"]["c4r"] is None,
               "C5 at 25 MVA: I2, the PV cap with measured columns, HVAC off in its variant")
    finally:
        (run_ch6.load_ch5, ch6_guard.sha256, sys.argv[:], CC.BACKOFFS_FILE, CC.GAINS_CELLS_FILE, CC.EXPORT_FILE,
         CC.QGUARD_FILE) = saved[:7]
        if saved[7] is None:
            sys.modules.pop("g2b_engine", None)
        else:
            sys.modules["g2b_engine"] = saved[7]
        shutil.rmtree(tmp)


def test_campaign_hook_arms():
    """W3: C4RE beside C4E."""
    ok(CC.HOOK_ARMS == ("C4E", "C4RE") and "C4RE" in ch6_runs.PLANNER_RUN_ARMS and ch6_runs.sel_key("C4RE") == "C4R",
       "C4RE is a hook arm made through the run-time layer, at C4R's selected target")
    ok(CC.DEFAULT_INTERFACE == ("I2", 1.0) and CC.INTEGRATED_ARMS == ("C5", "C5NV"),
       "I2; the integrated levers for C5 and, from B2.2, for C5-NV")


def test_c5nv_with_hvac():
    """B2.2: C5-NV (no voltage rows) with the HVAC lever plans on a simulated day: every plan has tier T. With voltage_rows False the planner keeps the stage A with its slacks bounded at 0 (ch6_planner, bounds), so
    A is 0 in every plan."""
    import contextlib
    import io
    import shutil
    import test_ch6_hvac as TH
    import test_ch6_c5 as T5
    cos = T5.make_cosim()
    adm = TH.hv_adapter_module(lambda m: (3, 1))
    rt, tmp = TH.hv_runtime(cos, 2 * 1440, switch_on=1440, voltage_rows=False)
    rec = rt.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        TH.sim_hv(cos, adm, 1440 + 11 * 60, rt)
    shutil.rmtree(tmp)
    oks = [p for p in rt.plans if p["ok"]]
    fc = [p for p in rt.plans if p["ok"] or not str(p["reason"]).startswith("no forecast")]
    ok(rec["hvac"]["types"] == 18 and len(oks) > 30 and len(oks) == len(fc),
       "C5-NV with HVAC: every re-plan with a forecast returns a plan (%d of %d)" % (len(oks), len(fc)))
    ok(all("T" in p["tiers"] and p["tiers"]["A"] == 0.0 and p["tiers"]["H1"] == 0.0 and "hvac_events" in p
           for p in oks), "C5-NV with HVAC: tier T in every plan; tiers H1 and A, with no voltage rows, are 0")


if __name__ == "__main__":
    for name, fn in sorted((k, v) for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)):
        fn()
    print("test_ch6_b2: %d checks passed" % N[0])

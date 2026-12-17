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


def test_campaign_hook_arms():
    """W3: C4RE beside C4E."""
    ok(CC.HOOK_ARMS == ("C4E", "C4RE") and "C4RE" in ch6_runs.PLANNER_RUN_ARMS and ch6_runs.sel_key("C4RE") == "C4R",
       "C4RE is a hook arm made through the run-time layer, at C4R's selected target")
    ok(CC.DEFAULT_INTERFACE == ("I2", 1.0) and CC.INTEGRATED_ARMS == ("C5",), "I2 and the integrated levers for C5")


if __name__ == "__main__":
    for name, fn in sorted((k, v) for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)):
        fn()
    print("test_ch6_b2: %d checks passed" % N[0])

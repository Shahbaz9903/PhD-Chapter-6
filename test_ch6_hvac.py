"""Tests of the HVAC lever of the integrated C5 (dev20; CH6_RECORD.md 3ay): the planner's event binaries and tier T,
the payback profiles, the event helpers and the C5 runtime (candidates, execution, floors, episodes, reconstruction).
Every number here is synthetic except the payback file's. No real engine is imported.

    python test_ch6_hvac.py
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ch6_hvac as HV            # noqa: E402
import ch6_hvac_profiles as HP   # noqa: E402
import ch6_planner as PL         # noqa: E402
sys.path.insert(0, os.path.join(HERE, "ch5_R18"))

N = [0]


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return str(e) or "raised"
    return ""


# ------------------------------------------------------------------------------------------------------- planner
def one_bus(K=24, P=100.0, E=(0.0, 1000.0), kb=0.02, **kw):
    st = {"dt": np.full(K, 0.25), "eta": 0.95, "pmax": [P], "emin": [E[0]], "emax": [E[1]], "Kb": [[kb]],
          "Kev": [0.02], "Kdr": np.zeros((1, 0)), "Kpv": np.zeros((1, 0)), "pv_buses": [], "tier_order": "services_first"}
    st.update(kw)
    return st


def dyn1(K, V0, e0=500.0, m=7.0, **kw):
    d = {"e0": [e0], "p_prev": [0.0], "p_tou": np.zeros((1, K)), "V0": np.broadcast_to(np.asarray(V0, float), (1, K)),
         "m": m, "ev_fc": np.zeros(K), "pnet": np.full(K, 1000.0), "price": np.full(K, 0.10), "rho": 1e-4,
         "omega": 0.0}
    d.update(kw)
    return d


def hvac_static(types_, S, kh=0.04, gap=240.0, G=1):
    return {"Kh": np.full((1, G), kh), "types": types_, "n_start": S, "gap_min": gap, "import_gain": [0.8] * G}


def shed_profile(K, S, s, dur_steps, dP, payback=None, band=0.0):
    """(3, K) load change of a shed starting at step s: dP for dur_steps steps, then the payback steps given."""
    L = np.zeros((3, K))
    e = min(K, s + dur_steps)
    L[0, s:e], L[1, s:e], L[2, s:e] = min(dP + band, 0.0), dP - band, dP
    for j, v in enumerate(payback or ()):
        if e + j < K:
            L[:, e + j] = v
    return L


def hvac_dyn(C, S, K, G=1):
    return {"hvac_ok": np.zeros((C, S)), "hvac_L": np.zeros((3, C, S, K)), "hvac_fix": np.zeros((3, G, K))}


def test_planner_without_candidates():
    """No "hvac" key: the tiers and the model are as before. With the key and no admitted candidate the tiers equal
    those of the plan without it and T is 0."""
    K = 24
    V0 = np.full(K, 226.0); V0[8:12] = 220.0
    st = one_bus(K=K, P=60.0)
    d = dyn1(K, V0)
    a = PL.Planner(st).solve(d)
    ok(a["ok"] and "T" not in a["tiers"] and "hvac" not in a, "no hvac key: no tier T, no hvac output")
    ok(PL.Planner(dict(st, hvac=None)).tiers == PL.TIERS, "hvac None is no hvac")
    ty = [{"g": 0, "mode": 5, "dur_min": 60, "dk": 2.0}]
    st2 = dict(st, hvac=hvac_static(ty, S=16))
    d2 = dict(d, **hvac_dyn(1, 16, K))
    b = PL.Planner(st2).solve(d2)
    ok(b["ok"] and b["tiers"]["T"] == 0.0 and not b["hvac"]["chosen"], "no admitted candidate: no event, T = 0")
    ok(all(abs(a["tiers"][k] - b["tiers"][k]) <= 1e-6 + 1e-6 * abs(a["tiers"][k]) for k in a["tiers"]),
       "and the other tiers equal the plan without the key")
    ok(PL.Planner(st2).tiers == ("H1", "H2", "A", "B", "T", "C"), "tier T before C")
    ok(PL.Planner(dict(st2, hedge=True)).tiers == ("H1", "H2", "A", "B", "AH", "T", "C"), "and after AH")


def test_planner_shed_and_payback():
    """An undervoltage the battery cannot remove (rating 20 kW against a 4 V shortfall at 0.02 V/kW) is met with an
    admitted shed (-60 kW at 0.04 V/kW lifts 2.4 V). With a payback falling in a step at the hard floor the same shed is
    not taken; with the payback in a step with margin it is."""
    K, S = 24, 16
    V0 = np.full(K, 226.0); V0[8:12] = 221.0                       # target 223 V: 2 V short over 4 steps
    st = one_bus(K=K, P=20.0, hvac=hvac_static([{"g": 0, "mode": 5, "dur_min": 60, "dk": 2.0}], S=S))
    d = dict(dyn1(K, V0), **hvac_dyn(1, S, K))
    d["hvac_ok"][0, 8] = 1.0
    d["hvac_L"][:, 0, 8, :] = shed_profile(K, S, 8, 4, -60.0, payback=[0.0])
    r = PL.Planner(st).solve(d)
    ok(r["ok"] and r["hvac"]["chosen"] == [(0, 8)], "the shed is chosen (%s)" % r["hvac"]["chosen"])
    ok(abs(r["tiers"]["T"] - 2.0) < 1e-9, "T counts 2 K for one hour")
    ok(np.allclose(r["V"][0, 8:12] - (V0[8:12] + 0.02 * r["p"][0, 8:12]), 2.4), "the shed lifts the lower rows by 2.4 V")
    u = PL.Planner(st).g_bess * r["p"].sum(axis=0) - 0.8 * r["hvac"]["mid"][0]
    ok(np.abs(r["imp"] - r["exp"] - (1000.0 - u)).max() < 1e-6, "the mid side enters the feeder-head balance with its gain")
    # payback of +200 kW in step 12, where V0 is 218.5 V: 218.5 - 8 V would break the hard row at 216 V
    V1 = V0.copy(); V1[12] = 218.5
    d1 = dict(d, V0=np.broadcast_to(V1, (1, K)), hvac_L=d["hvac_L"].copy())
    d1["hvac_L"][:, 0, 8, :] = shed_profile(K, S, 8, 4, -60.0, payback=[200.0])
    r1 = PL.Planner(st).solve(d1)
    ok(r1["ok"] and not r1["hvac"]["chosen"], "the shed is refused when its payback would break the hard row")
    d2 = dict(d, hvac_L=d["hvac_L"].copy())
    d2["hvac_L"][:, 0, 8, :] = shed_profile(K, S, 8, 4, -60.0, payback=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 20.0])
    r2 = PL.Planner(st).solve(d2)
    ok(r2["ok"] and r2["hvac"]["chosen"] == [(0, 8)], "and taken when the payback falls where there is margin")
    # the band: up side used by the lower rows (a 60 kW band leaves no dependable shed)
    d3 = dict(d, hvac_L=d["hvac_L"].copy())
    d3["hvac_L"][:, 0, 8, :] = shed_profile(K, S, 8, 4, -60.0, payback=[0.0], band=60.0)
    r3 = PL.Planner(st).solve(d3)
    ok(r3["ok"] and not r3["hvac"]["chosen"], "a shed whose band removes its dependable part is not taken")


def test_planner_exclusivity_and_T():
    """Two sheds would each help a shortfall in a different hour; within the gap only one may start. With a gap of 0
    both are taken. Between two equally effective types, T takes the smaller offset."""
    K, S = 24, 16
    V0 = np.full(K, 226.0); V0[2:4] = 221.0; V0[8:10] = 221.0
    ty = [{"g": 0, "mode": 4, "dur_min": 60, "dk": 1.0}]
    for gap, want in ((240.0, 1), (0.0, 2)):
        st = one_bus(K=K, P=5.0, hvac=hvac_static(ty, S=S, gap=gap))
        d = dict(dyn1(K, V0), **hvac_dyn(1, S, K))
        for s in (2, 8):
            d["hvac_ok"][0, s] = 1.0
            d["hvac_L"][:, 0, s, :] = shed_profile(K, S, s, 2, -60.0)
        r = PL.Planner(st).solve(d)
        ok(r["ok"] and len(r["hvac"]["chosen"]) == want, "gap %g min: %d events (%s)" % (gap, want, r["hvac"]["chosen"]))
        ch = sorted(s for _, s in r["hvac"]["chosen"])
        ok(all(b - a >= np.ceil((60 + gap) / 15) for a, b in zip(ch, ch[1:])), "no start within an earlier window")
    ty2 = [{"g": 0, "mode": 6, "dur_min": 60, "dk": 3.0}, {"g": 0, "mode": 4, "dur_min": 60, "dk": 1.0}]
    st = one_bus(K=K, P=5.0, hvac=hvac_static(ty2, S=S))
    V2 = np.full(K, 226.0); V2[8:12] = 221.0
    d = dict(dyn1(K, V2), **hvac_dyn(2, S, K))
    for c in (0, 1):
        d["hvac_ok"][c, 8] = 1.0
        d["hvac_L"][:, c, 8, :] = shed_profile(K, S, 8, 4, -60.0)
    r = PL.Planner(st).solve(d)
    ok(r["ok"] and r["hvac"]["chosen"] == [(1, 8)] and abs(r["tiers"]["T"] - 1.0) < 1e-9, "T takes 1 K over 3 K")


def test_planner_cost_only():
    """A shed that only saves energy cost (no voltage need, no service lost) is not planned: T comes before C."""
    K, S = 24, 16
    st = one_bus(K=K, P=5.0, hvac=hvac_static([{"g": 0, "mode": 4, "dur_min": 60, "dk": 1.0}], S=S))
    d = dict(dyn1(K, np.full(K, 230.0), price=np.where(np.arange(K) >= 8, 5.0, 0.1)), **hvac_dyn(1, S, K))
    d["hvac_ok"][0, 8] = 1.0
    d["hvac_L"][:, 0, 8, :] = shed_profile(K, S, 8, 4, -60.0)
    r = PL.Planner(st).solve(d)
    ok(r["ok"] and not r["hvac"]["chosen"] and r["tiers"]["T"] == 0.0, "no event for cost alone")


def test_planner_fixed_offset_and_checks():
    """The executed events' offset enters the rows like a lever; inputs are checked."""
    K, S = 24, 16
    V0 = np.full(K, 225.0)
    st = one_bus(K=K, P=5.0, hvac=hvac_static([{"g": 0, "mode": 4, "dur_min": 60, "dk": 1.0}], S=S))
    d = dict(dyn1(K, V0), **hvac_dyn(1, S, K))
    d["hvac_fix"][:, 0, 5] = 150.0                                   # a known payback of 150 kW at step 5: -6 V
    r = PL.Planner(st).solve(d)
    ok(r["ok"] and abs(r["hvac"]["mid"][0, 5] - 150.0) < 1e-5 and abs(r["tiers"]["A"] - 0.975) < 1e-4, "the offset lowers step 5 (tier A 3.9 V for 15 min)")
    ok(abs(r["V"][0, 5] - (225.0 - 6.0 + 0.02 * r["p"][0, 5])) < 1e-6, "by Kh times the up side")
    bad = dict(d, hvac_ok=np.full((1, S), 0.5))
    ok("0 or 1" in raises(ValueError, PL.Planner(st).solve, bad), "hvac_ok must be 0 or 1")
    bad = dict(d, hvac_L=d["hvac_L"].copy()); bad["hvac_L"][0, 0, 3, 3] = -5.0; bad["hvac_L"][1, 0, 3, 3] = 0.0
    ok("up side" in raises(ValueError, PL.Planner(st).solve, bad), "up must not lie below down")
    ok("15 minutes" in raises(ValueError, PL.Planner, dict(st, dt=np.full(K, 0.5))), "the start grid is 15 minutes")
    ok(raises(ValueError, PL.Planner, dict(st, hvac=dict(st["hvac"], types=[{"g": 3, "mode": 4, "dur_min": 60, "dk": 1}]))),
       "a type's building must exist")


def test_relax_fix():
    """dev21: relax-and-fix (the default) against the exact cascade: the same event on a clear case; two passes, T
    left out of pass 2 and reported as a constant; the rounding rule; no event when pass 1 stops before T."""
    K, S = 24, 16
    V0 = np.full(K, 226.0); V0[8:12] = 221.0
    ty = [{"g": 0, "mode": 5, "dur_min": 60, "dk": 2.0}]
    d = dict(dyn1(K, V0), **hvac_dyn(1, S, K))
    d["hvac_ok"][0, 8] = 1.0
    d["hvac_L"][:, 0, 8, :] = shed_profile(K, S, 8, 4, -60.0, payback=[0.0])
    rf = PL.Planner(one_bus(K=K, P=20.0, hvac=hvac_static(ty, S=S))).solve(d)
    ex = PL.Planner(one_bus(K=K, P=20.0, hvac=dict(hvac_static(ty, S=S), method="milp"))).solve(d)
    ok(rf["hvac"]["method"] == "relax_fix" and ex["hvac"]["method"] == "milp", "relax_fix is the default")
    ok(rf["hvac"]["chosen"] == ex["hvac"]["chosen"] == [(0, 8)], "the same event as the exact cascade")
    ok(all(abs(rf["tiers"][k] - ex["tiers"][k]) <= 1e-4 + 1e-6 * abs(ex["tiers"][k]) for k in ex["tiers"]),
       "and the same tiers")
    p1 = [s_["tier"] for s_ in rf["stages"] if s_.get("pass") == 1]
    p2 = [s_["tier"] for s_ in rf["stages"] if s_.get("pass") == 2]
    ok(p1 == ["B", "A", "T", "C"] and p2 == ["B", "A", "C"], "pass 1 with T, pass 2 without (%s / %s)" % (p1, p2))
    ok(abs(rf["tiers"]["T"] - 2.0) < 1e-9 and rf["hvac"]["relax_fix"]["complete"], "T reported for the fixed events")
    ok("method" in raises(ValueError, PL.Planner, one_bus(hvac=dict(hvac_static(ty, S=S), method="x"))),
       "an unknown method is refused")
    # rounding: values, order and windows
    pl = PL.Planner(one_bus(K=K, P=20.0, hvac=hvac_static([{"g": 0, "mode": 4, "dur_min": 60, "dk": 1.0},
                                                            {"g": 0, "mode": 5, "dur_min": 60, "dk": 2.0}], S=S)))
    xv = np.zeros((2, S)); xv[0, 2] = 0.7; xv[1, 3] = 0.9; xv[0, 15] = 0.5; xv[1, 10] = 0.49
    pick = pl._round_events(xv)
    ok(pick[1, 3] == 1 and pick[0, 2] == 0 and pick[0, 15] == 0 and pick[1, 10] == 0,
       "the highest first; one inside its window dropped; 0.5 kept only outside every window; below 0.5 never")
    xv = np.zeros((2, S)); xv[0, 2] = 0.6; xv[1, 2] = 0.6
    ok(pl._round_events(xv)[0, 2] == 1 and pl._round_events(xv).sum() == 1, "a tie goes to the lower type")
    # pass 1 stopped before T: no event (dev22: milp at T and the interior-point fallback both fail)
    orig, orig_lp = PL.milp, PL.linprog
    calls = []

    def stop_T(c, **k):
        calls.append(1)
        r = orig(c, **k)
        if len(calls) == 3:                                        # pass 1: B, A, then T stops
            r.status, r.success = 1, False
        return r

    def lp_fails(c, **k):
        r = orig_lp(c, **k)
        if k.get("method") == "highs-ipm":
            r.status, r.success, r.message = 4, False, "forced failure"
        return r
    PL.milp, PL.linprog = stop_T, lp_fails
    try:
        r = PL.Planner(one_bus(K=K, P=20.0, hvac=hvac_static(ty, S=S))).solve(d)
    finally:
        PL.milp, PL.linprog = orig, orig_lp
    ok(r["ok"] and not r["hvac"]["chosen"] and r["hvac"]["relax_fix"]["pass1_stopped_at"] == "T"
       and not r["hvac"]["relax_fix"]["complete"] and r["hvac"]["relax_fix"]["pass1_T_method"] is None,
       "pass 1 stopped at T: no event starts, pass 2 plans without")


def _forced(K, S, ty, d, fail_T_status=None, lp_patch=None, binaries=False):
    """dev22: solve with tier T of pass 1 forced to fail in milp (status fail_T_status) and linprog optionally patched;
    returns the plan and the options of every milp call."""
    orig, orig_lp = PL.milp, PL.linprog
    calls = []

    def spy(c, **k):
        r = orig(c, **k)
        calls.append(dict(k["options"]))
        if fail_T_status is not None and len(calls) == 3:
            r.status, r.success, r.x, r.message = fail_T_status, False, None, "forced status %d" % fail_T_status
        return r
    PL.milp = spy
    if lp_patch is not None:
        PL.linprog = lambda c, **k: lp_patch(orig_lp, c, **k)
    try:
        r = PL.Planner(one_bus(K=K, P=20.0, hvac=hvac_static(ty, S=S))).solve(d, use_binaries=binaries)
    finally:
        PL.milp, PL.linprog = orig, orig_lp
    return r, calls


def test_t_ipm_fallback():
    """dev22 (CH6_RECORD.md 3bf): tier T of pass 1 gets milp with T_CAP_S, then interior point if milp does not end
    optimal; the fallback is accepted only if optimal, feasible within IPM_ACCEPT and not above the incumbent's T value
    by more than T's tolerance; nothing changes where milp solves T; with binaries there is no cap and no fallback."""
    K, S = 24, 16
    V0 = np.full(K, 226.0); V0[8:12] = 221.0
    ty = [{"g": 0, "mode": 5, "dur_min": 60, "dk": 2.0}]
    d = dict(dyn1(K, V0), **hvac_dyn(1, S, K))
    d["hvac_ok"][0, 8] = 1.0
    d["hvac_L"][:, 0, 8, :] = shed_profile(K, S, 8, 4, -60.0, payback=[0.0])
    base, calls = _forced(K, S, ty, d)
    p1 = [s_ for s_ in base["stages"] if s_.get("pass") == 1]
    ok([s_["tier"] for s_ in p1] == ["B", "A", "T", "C"] and p1[2]["method"] == "milp" and "message" not in p1[2],
       "T solved by milp: no fallback stage, no message")
    ok(calls[2]["time_limit"] <= PL.T_CAP_S and calls[0]["time_limit"] > PL.T_CAP_S and calls[3]["time_limit"] > PL.T_CAP_S,
       "only tier T of pass 1 is capped at T_CAP_S")
    ok(base["hvac"]["relax_fix"]["pass1_T_method"] == "milp" and base["hvac"]["chosen"] == [(0, 8)], "milp's choice")
    for status in (1, 4):
        r, _ = _forced(K, S, ty, d, fail_T_status=status)
        p1 = [s_ for s_ in r["stages"] if s_.get("pass") == 1]
        ok([(s_["tier"], s_.get("method")) for s_ in p1] == [("B", None), ("A", None), ("T", "milp"), ("T", "ipm"),
                                                               ("C", None)], "milp status %d: an ipm stage follows" % status)
        ok(p1[2]["message"] == "forced status %d" % status and p1[3]["accepted"] and p1[3]["violation"] <= PL.IPM_ACCEPT,
           "the milp stage keeps its message; ipm accepted (violation %.2g)" % p1[3]["violation"])
        ok(r["hvac"]["relax_fix"]["complete"] and r["hvac"]["relax_fix"]["pass1_T_method"] == "ipm"
           and r["hvac"]["chosen"] == base["hvac"]["chosen"], "pass 1 completes by ipm, the same event")
        ok(all(abs(r["tiers"][k] - base["tiers"][k]) <= 1e-4 + 1e-6 * abs(base["tiers"][k]) for k in base["tiers"]),
           "and the same tiers")
    # not accepted: infeasible solution, or a value above the incumbent's
    def shifted(orig_lp, c, **k):
        r = orig_lp(c, **k)
        if k.get("method") == "highs-ipm" and r.x is not None:
            r.x = r.x + 1.0
        return r
    r, _ = _forced(K, S, ty, d, fail_T_status=4, lp_patch=shifted)
    st = [s_ for s_ in r["stages"] if s_.get("method") == "ipm"][0]
    ok(not st["accepted"] and st["violation"] > PL.IPM_ACCEPT and "not accepted" in st["message"]
       and not r["hvac"]["chosen"] and r["hvac"]["relax_fix"]["pass1_stopped_at"] == "T", "an infeasible ipm answer is refused")
    pl = PL.Planner(one_bus(K=K, P=20.0, hvac=hvac_static(ty, S=S)))
    A = PL.sp.csr_matrix(np.array([[1.0, 1.0]]))
    stages = []
    res = pl._t_ipm(np.array([1.0, 1.0]), A, np.array([1.0]), np.array([10.0]), np.zeros(2), np.full(2, 10.0),
                    PL.time.perf_counter() + 30.0, np.array([0.5, 0.5]), stages)
    ok(res.success and abs(res.fun - 1.0) < 1e-6 and stages[-1]["accepted"] and stages[-1]["incumbent_value"] == 1.0,
       "tiny LP: optimum 1 accepted against the incumbent's 1")

    def worse(orig_lp, c, **k):
        r = orig_lp(c, **k)
        r.x = np.array([2.0, 2.0])                                   # feasible, value 4 above the incumbent's 1
        return r
    PL.linprog = lambda c, **k: worse(_LP0, c, **k)
    try:
        stages = []
        res = pl._t_ipm(np.array([1.0, 1.0]), A, np.array([1.0]), np.array([10.0]), np.zeros(2), np.full(2, 10.0),
                        PL.time.perf_counter() + 30.0, np.array([0.5, 0.5]), stages)
    finally:
        PL.linprog = _LP0
    ok(not res.success and res.x is None and stages[-1]["violation"] == 0.0 and not stages[-1]["accepted"],
       "a feasible answer above the incumbent's value is refused")
    stages = []
    res = pl._t_ipm(np.array([1.0, 1.0]), A, np.array([1.0]), np.array([10.0]), np.zeros(2), np.full(2, 10.0),
                    PL.time.perf_counter() - 1.0, np.array([0.5, 0.5]), stages)
    ok(not res.success and stages[-1]["message"] == "no time left" and stages[-1]["method"] == "ipm", "no time left")
    # with binaries (the re-solve for simultaneous charge and discharge) T is a MIP: no cap, no fallback
    r, calls = _forced(K, S, ty, d, fail_T_status=4, binaries=True)
    ok(not any(s_.get("method") == "ipm" for s_ in r["stages"]) and calls[2]["time_limit"] > PL.T_CAP_S
       and not r["hvac"]["chosen"], "with binaries: no cap and no fallback (dev21's rule)")


_LP0 = PL.linprog


# --------------------------------------------------------------------------------------------- helpers and data
def test_helpers():
    ok(len(HV.TYPES) == 18 and [t["g"] for t in HV.TYPES].count(1) == 3, "18 types, 3 of them Enterprise 1")
    ok(HV.floor_mode("sbrc", 4, 6) == 6 and HV.floor_mode("sbrc", 5, 4) == 5 and HV.floor_mode("sbrc", 5, 3) == 5,
       "a shed floor: C4's deeper shed kept, a shallower one or the base replaced")
    ok(HV.floor_mode("sbrc", 2, 1) == 1 and HV.floor_mode("sbrc", 2, 3) == 2 and HV.floor_mode("sbrc", 2, 5) == 2,
       "a pre-cool floor: C4's deeper pre-cool kept, the base or a shed replaced")
    ok(HV.floor_mode("sbrc", 6, 1) == 6 and HV.floor_mode("ent1", 2, 1) == 2, "the opposite direction never relaxes it")
    ok(HV.in_occupied(8 * 60, 600) and not HV.in_occupied(8 * 60, 615) and not HV.in_occupied(7 * 60 + 45, 60)
       and HV.in_occupied(3 * 1440 + 17 * 60, 60), "occupied hours 08:00 to 18:00")
    ok(HV.season_of(0) == "summer" and HV.season_of(160 * 1440) == "winter" and HV.season_of(100 * 1440) == "none",
       "the adapter's seasons")
    s = HV.in_event_sides(-5.0, 2.0, 3, 60, True)
    ok(s.shape == (3, 60) and (s[:, :3] == 0).all() and (s[0, 3:] == -3.0).all() and (s[1, 3:] == -7.0).all()
       and (s[2, 3:] == -5.0).all(), "shed sides after the onset")
    s = HV.in_event_sides(-1.0, 2.0, 0, 60, True)
    ok((s[0] == 0.0).all() and (s[1] == -3.0).all(), "a band larger than the shed leaves no dependable part")
    s = HV.in_event_sides(4.0, 6.0, 0, 60, False)
    ok((s[0] == 10.0).all() and (s[1] == 0.0).all(), "pre-cool sides")
    edges = HV.step_edges(PL.horizon())
    lm = np.ones((3, 30))
    st = HV.to_steps(lm, 10, edges)
    ok(abs(st[0, 0] - 5 / 15) < 1e-12 and abs(st[0, 1] - 1.0) < 1e-12 and abs(st[0, 2] - 10 / 15) < 1e-12,
       "minutes averaged into steps")
    st = HV.to_steps(lm, 96 * 15 - 10, edges)
    ok(abs(st[0, 95] - 10 / 15) < 1e-12 and abs(st[0, 96] - 20 / 120) < 1e-12, "and into a 2-hour step")
    ok(HV.to_steps(lm, 2880, edges).sum() == 0.0, "nothing beyond the horizon")


def test_payback_file():
    data = HP.load()
    ok(len(data["cells"]) == 22 and sum(c["n"] for c in data["cells"].values()) == 81, "22 cells, 81 events")
    ok(HP.check(data) < 0.001, "every event's bins reproduce its rebound energy")
    for k, c in data["cells"].items():
        e = np.mean(c["e_rebound_kwh"])
        up, down, mid = HP.profile(data, c["building"], c["season"], c["mode"] if c["mode"] == "any" else int(c["mode"]),
                                   c["duration_min"], c["mean_dP_kw"])
        ok(abs(mid.sum() * 0.25 - e) < 0.01 and (up >= mid - 1e-12).all() and (down <= mid + 1e-12).all(),
           "%s: mean payback energy %.3f kWh, up >= mid >= down" % (k, e))
    ok(data["inputs"]["workbook"]["sha256"].startswith("114d510a") and
       data["inputs"]["traces"]["sha256"].startswith("064c8840"), "the inputs' hashes")
    a = HP.profile(data, "sbrc", "summer", 5, 60, -1.81 * 2)
    b = HP.profile(data, "sbrc", "summer", 5, 60, -1.81)
    ok(np.allclose(a[2], 2 * b[2]) and np.abs(a[2]).max() > 0.1, "scaled by the estimate")
    ok(HP.profile(data, "sbrc", "winter", 4, 60, -1.0) is None, "no cell, no profile")
    ok((HP.profile(data, "sbrc", "summer", 5, 60, +1.0)[2] == 0).all(), "a wrong-signed estimate scales to zero")
    ok(HP.profile(data, "ent1", "summer", 2, 120, -50.0) is not None, "Enterprise 1 pools its modes")


# --------------------------------------------------------------------------------------------------------- runtime
import ch6_c5                    # noqa: E402
import ch6_kmap                  # noqa: E402
import test_ch6_c5 as T5         # noqa: E402

SBRC_DP = {1: +4.0, 2: +2.0, 4: -1.0, 5: -2.0, 6: -3.0}


class FakeQ:
    def __init__(self, refused, dP=None, band=None, onset=None, code="", reason=""):
        self.refused, self.dP_kW, self.band_kW, self.onset_min, self.code, self.reason = refused, dP, band, onset, code, reason


class FakeSurface:
    """Deterministic stand-in for fb_query_v5.FbSurface: SBRC refused above 24.5 degC zone or below 1 kW of HVAC;
    Enterprise 1 refused at weekends, otherwise the released demand above the fan floor."""
    workbook_sha256 = "f" * 64

    def __init__(self):
        self.calls = []

    def query_sbrc(self, season, mode, duration_min, zone_C, ref_mean_hvac_kW=None, **k):
        self.calls.append(("sbrc", season, mode, duration_min, zone_C, ref_mean_hvac_kW))
        if zone_C > 24.5:
            return FakeQ(True, code="pool", reason="zone")
        if ref_mean_hvac_kW is not None and ref_mean_hvac_kW <= 1.0:
            return FakeQ(True, code="idle", reason="idle")
        return FakeQ(False, SBRC_DP[mode], 0.5, 3.0)

    def query_ent1(self, season, ref_mean_hvac_kW, ref_active_min_in_window, duration_min=60.0, weekend=False):
        self.calls.append(("ent1", season, ref_mean_hvac_kW, ref_active_min_in_window, duration_min, weekend))
        if weekend:
            return FakeQ(True, code="", reason="weekend")
        return FakeQ(False, -(ref_mean_hvac_kW - 3.265), 0.0647 * (ref_mean_hvac_kW - 3.265), 0.0)


class FakeFC:
    """Stand-in for ent1_forecast.AnalogReferenceForecast: records what it is told; forecasts 50 kW."""
    def __init__(self, available=True):
        self.engaged, self.seen, self.available = {}, [], available

    def observe(self, minute, p_kw, tz_c, season, weekend, engaged):
        self.seen.append(minute)
        self.engaged[minute] = engaged

    def forecast(self, minute, duration_min):
        return types.SimpleNamespace(available=self.available, ref_mean_hvac_kW=50.0, ref_active_min=float(duration_min),
                                     reason="" if self.available else "library too small")


def hv_adapter_module(c4_modes):
    """The stand-in adapter of test_ch6_c5 (c4=True) with the twins, the SBRC history and C4's HVAC modes:
    c4_modes(minute) -> (sbrc_mode, ent1_mode). The mode of the returned decision is what the plant applies."""
    mod = T5.make_adapter_module(c4=False)
    Base = mod.Ch5Controller

    class Ch5Controller(Base):
        def __init__(self):
            super().__init__()
            self.h.twin = {}
            self._sbrc_hist = []
            self.applied = {}

        def _twin(self, name, key, default=float("nan")):
            return float(self.h.twin.get(name, {}).get(key, default))

        def __call__(self, voltages, current_dr, minute, bess_list, ev, resp_mgr):
            for b in bess_list:
                b.tou_step(minute, 1.0)
            self._sbrc_hist = (self._sbrc_hist + [self._twin("SBRC", "P_HVAC_kW")])[-30:]
            sb, e1 = c4_modes(minute)
            dec = types.SimpleNamespace(ev_limit_pct=100.0, resp_dr_frac=0.0, sbrc_mode=sb, ent1_mode=e1)
            out = self._apply(dec, minute, bess_list, ev, resp_mgr, {})
            self.applied[minute] = (int(out.sbrc_mode), int(out.ent1_mode))
            return {}
    mod.Ch5Controller = Ch5Controller
    return mod


class Plant:
    """The buildings' response, written independently of ch6_hvac: under a mode off its base, the fake surface's dP
    from the onset (3 minutes for SBRC, 0 for Enterprise 1); after the episode, the measured payback of its mode and
    the nearest measured duration, scaled by that dP. One mode per episode."""
    def __init__(self, n, data, dp_scale=1.0):
        self.dL = np.zeros((2, n + 300))
        self.open = [None, None]
        self.data, self.k = data, dp_scale

    def step(self, m, modes):
        for g, (mode, base) in enumerate(zip(modes, (3, 1))):
            ep = self.open[g]
            dP = self.k * (SBRC_DP.get(mode, 0.0) if g == 0 else -(50.0 - 3.265))
            if mode != base:
                if ep is None:
                    ep = self.open[g] = {"start": m, "mode": mode}
                i = m - ep["start"]
                if i >= (3 if g == 0 else 0):
                    self.dL[g, m + 1] = dP
            elif ep is not None:
                n_ = m - ep["start"]
                dur = min((60, 120, 240), key=lambda d: (abs(d - n_), -d))
                dPe = self.k * (SBRC_DP[ep["mode"]] if g == 0 else -(50.0 - 3.265))
                prof = HP.profile(self.data, ("sbrc", "ent1")[g], "summer", ep["mode"], dur, dPe)
                self.dL[g, m + 1:m + 241] += np.repeat(prof[2], 15)
                self.open[g] = None


def sim_hv(cos, adm, minutes, rt=None, plant=None, zone=lambda g, m: 22.5, check=None):
    K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    lev = list(K["levers"])
    Kh = np.asarray(K["K"])[:, [lev.index("sbrc_hvac"), lev.index("ent1_hvac")]]
    bats = [cos.BESSController(b["name"], b["bus"], b["kw_rated"], b["kwh_rated"]) for b in cos.BESS_CONFIGS]
    cols = [lev.index("bess:" + b.name[5:]) for b in bats]
    ad = adm.Ch5Controller()
    pv = cos.PVInterpolator()
    ev, resp = T5.EV(), T5.Resp()
    grid = {"kw": 900.0}
    ad.h.dss = types.SimpleNamespace(get_total_power_kw=lambda: grid["kw"])
    gi = (0.769, 0.738)
    p_prev = np.zeros(len(bats))
    vs = []
    for m in range(minutes):
        pv.get_all_kw(m)
        dl = plant.dL[:, m] if plant is not None else np.zeros(2)
        ad.h.twin = {"SBRC": {"T_zone_C": zone(0, m), "P_HVAC_kW": 8.0 + dl[0]},
                     "Ent1": {"T_zone_C": zone(1, m), "P_HVAC_kW": 50.0 + dl[1]}}
        grid["kw"] = 900.0 + gi[0] * dl[0] + gi[1] * dl[1] - 0.966 * float(p_prev.sum())
        if check is not None:
            check(m, rt, ad)
        ad(None, 0.0, m, bats, ev, resp)
        if plant is not None:
            plant.step(m, ad.applied[m])
        p = np.array([b.cmd_kw for b in bats])
        for b in bats:
            if b.cmd_kw >= 0:
                b.soc_pct -= 100 * b.cmd_kw / 60.0 / b.eta / b.kwh_rated
            else:
                b.soc_pct += 100 * -b.cmd_kw / 60.0 * b.eta / b.kwh_rated
        hod = (m % 1440) / 60.0
        v = 225.0 - 4.0 * np.cos((hod - 15.0) * np.pi / 12.0) + K["K"][:, cols] @ p - Kh @ dl
        ad.h.final_v = {str(bb): float(x) / 250.0 for bb, x in zip(K["buses"], v)}
        vs.append(v)
        p_prev = p
    return ad, np.array(vs)


def hv_runtime(cos, stop, surface=None, fc=None, switch_on=10 ** 6, **extra):
    hv = {"surface_obj": surface or FakeSurface(), "fc_obj": fc or FakeFC(), "surface_sha256": "f" * 64,
          "import_gain": [0.769, 0.738]}
    return T5.runtime(cos, switch_on, stop, s=[0.0] * 9, hvac=hv, **extra)


def force(rt, t, type_index):
    """An event of the plan's current step, as take() leaves it (used at a minute without a re-plan)."""
    rt.hv.pending, rt.hv.pending_t = [type_index], t


def test_runtime_off_and_records():
    """hvac None or absent: identical runs (planner on, corrector acting). With hvac on, the planner has tier T and
    the plans record their candidates."""
    runs = []
    for extra in ({}, {"hvac": None}):
        cos, adm = T5.make_cosim(), T5.make_adapter_module(c4=True)
        rt, tmp = T5.runtime(cos, 0, 2 * 1440, s=[0.0] * 9, **extra)
        rt.install(adm)
        with contextlib.redirect_stdout(io.StringIO()):
            cmds, _ = T5.simulate(cos, adm, 2, rt)
        shutil.rmtree(tmp)
        runs.append((cmds, [{k: v for k, v in p.items() if "seconds" not in k} for p in rt.plans], rt.h["v0"].copy()))
    ok(np.array_equal(runs[0][0], runs[1][0]) and runs[0][1] == runs[1][1]
       and np.array_equal(runs[0][2], runs[1][2], equal_nan=True), "hvac None: bit for bit the run without the key")
    cos = T5.make_cosim()
    adm = hv_adapter_module(lambda m: (3, 1))
    rt, tmp = hv_runtime(cos, 2 * 1440, switch_on=1440)
    rec = rt.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        sim_hv(cos, adm, 1440 + 11 * 60, rt)
    shutil.rmtree(tmp)
    oks = [p for p in rt.plans if p["ok"]]
    ok(rec["hvac"]["types"] == 18 and rt._static_rec["hvac"]["n_start"] == 96, "installed with 18 types")
    ok(len(oks) > 30 and all("T" in p["tiers"] and "hvac_events" in p for p in oks), "plans with tier T and events")
    offered = [p["hvac_candidates"].get("offered", 0) for p in oks]
    ok(max(offered) >= 30, "candidates offered for Tuesday from Monday's record (largest %d)" % max(offered))
    ok(any(p["hvac_candidates"].get("reference", 0) > 0 for p in oks),
       "Monday's own starts have no same-day-type reference (Sunday before it)")
    s = rt.summary()["hvac"]
    ok(s["counts"]["queries"] > 0 and s["counts"]["cache_hits"] > s["counts"]["queries"], "queries are cached")


def test_stage_detail_and_pass1_dumps():
    """dev22: every plan record keeps stage_detail and stage_seconds; a re-plan whose pass 1 is incomplete writes its
    exact inputs (kind pass1, with the .pkl), at most pass1_dump_max per run; one that falls back to interior point is
    counted and writes nothing."""
    orig, orig_lp = PL.milp, PL.linprog
    state = {"n": 0, "lp": True}

    def spy(c, **k):
        r = orig(c, **k)
        if k["options"]["time_limit"] <= PL.T_CAP_S and not np.any(k["integrality"]):
            state["n"] += 1                                            # tier T of pass 1
            r.status, r.success, r.x, r.message = 4, False, None, "forced"
        return r

    def lp(c, **k):
        r = orig_lp(c, **k)
        if k.get("method") == "highs-ipm" and not state["lp"]:
            r.status, r.success, r.message = 4, False, "forced"
        return r
    out = {}
    for name, lp_ok in (("ipm", True), ("none", False)):
        state["lp"] = lp_ok
        cos = T5.make_cosim()
        adm = hv_adapter_module(lambda m: (3, 1))
        rt, tmp = hv_runtime(cos, 2 * 1440, switch_on=1440, pass1_dump_max=2, fail_prefix="X")
        rt.install(adm)
        rt.cfg["fail_dir"] = tmp
        PL.milp, PL.linprog = spy, lp
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                sim_hv(cos, adm, 1440 + 3 * 60, rt)
        finally:
            PL.milp, PL.linprog = orig, orig_lp
        out[name] = (rt.plans, sorted(os.listdir(tmp)), rt.summary())
        shutil.rmtree(tmp)
    plans, files, summ = out["ipm"]
    oks = [p for p in plans if p["ok"]]
    ok(oks and all(len(p["stage_detail"]) == len(p["stages"]) == len(p["stage_seconds"]) for p in oks),
       "stage_detail and stage_seconds per stage")
    ok(all([x[3] for x in p["stage_detail"] if x[0] == "T" and x[1] == 1] == ["milp", "ipm"] for p in oks),
       "tier T of pass 1: milp, then ipm")
    ok(all(any(x[4] == "forced" for x in p["stage_detail"]) for p in oks), "the failed stage keeps its message")
    ok(summ["hvac"]["counts"].get("pass1_T_ipm") == len(oks) and not any(f.startswith("X_pass1") for f in files)
       and "pass1_dumps" not in summ["counts"], "ipm accepted: counted, no pass-1 dump (%d plans)" % len(oks))
    plans, files, summ = out["none"]
    p1 = [f for f in files if f.startswith("X_pass1_t")]
    ok(len(p1) == 6 and sum(f.endswith(".pkl") for f in p1) == 2 and summ["counts"]["pass1_dumps"] == 2,
       "pass 1 incomplete: two dumps (pkl, npz, json each), capped by pass1_dump_max (%s)" % p1)
    ok(summ["hvac"]["counts"].get("pass1_incomplete", 0) >= 3, "every incomplete pass 1 is counted")


def test_execution_floors_and_forecaster():
    """A forced SBRC event (mode 5, 60 min) at 10:07 on day 1: re-queried and executed; for 60 decisions the mode is
    5, or C4's 6 where C4 is deeper; C4's mode 4 and the base are replaced; after it C4's modes stand. The same event
    is refused at a zone of 25 degC. An Enterprise 1 event marks the forecaster's observations engaged."""
    t0 = 1440 + 10 * 60 + 7

    def c4m(m):
        if t0 + 10 <= m < t0 + 20:
            return 6, 1
        if t0 + 30 <= m < t0 + 40:
            return 4, 1
        if t0 + 70 <= m < t0 + 75:
            return 4, 1
        return 3, 1
    c5 = [i for i, t in enumerate(HV.TYPES) if t["g"] == 0 and t["mode"] == 5 and t["dur_min"] == 60][0]
    for zone, executed in ((22.5, True), (25.0, False)):
        cos, adm = T5.make_cosim(), hv_adapter_module(c4m)
        rt, tmp = hv_runtime(cos, 2 * 1440)
        rt.install(adm)
        hit = lambda m, rt_, ad: force(rt_, m, c5) if m == t0 else None
        with contextlib.redirect_stdout(io.StringIO()):
            ad, _ = sim_hv(cos, adm, t0 + 400, rt, zone=lambda g, m: zone, check=hit)
        shutil.rmtree(tmp)
        rows = [r for r in rt.hv.rows if r["kind"] == "exec"]
        ok(len(rows) == 1 and (rows[0]["code"] == "ok") == executed, "execution %s at zone %g" % (executed, zone))
        got = [ad.applied[m][0] for m in range(t0 - 2, t0 + 80)]
        if executed:
            want = [3, 3] + [6 if 10 <= i < 20 else 5 for i in range(60)] + [3] * 10 + [4] * 5 + [3] * 5
            ok(got == want, "the floor: plan's mode, C4's deeper mode kept, nothing relaxed")
            ok(rt.hv.n_ct["floor_minutes"] == 50 and rt.hv.n_ct["exec_ok"] == 1, "counts")
            eps = [r for r in rt.hv.rows if r["kind"] == "episode"]
            ok(len(eps) == 2 and eps[0]["plan"] and eps[0]["start"] == t0 and eps[0]["end"] == t0 + 60
               and not eps[1]["plan"], "a plan episode of 60 decisions, then C4's own")
            ok(rt.hv.block_until[0] == t0 + 75 + 240, "no new start before C4's episode's end plus 240 minutes")
        else:
            ok(got == [c4m(m)[0] for m in range(t0 - 2, t0 + 80)], "refused: C4's modes stand")
            ok(rows[0]["state"]["zone"] == 25.0, "the measured zone recorded")
    ce = [i for i, t in enumerate(HV.TYPES) if t["g"] == 1 and t["dur_min"] == 60][0]
    fc = FakeFC()
    cos, adm = T5.make_cosim(), hv_adapter_module(lambda m: (3, 1))
    rt, tmp = hv_runtime(cos, 2 * 1440, fc=fc)
    rt.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        ad, _ = sim_hv(cos, adm, t0 + 100, rt, check=lambda m, rt_, a: force(rt_, m, ce) if m == t0 else None)
    shutil.rmtree(tmp)
    ok([ad.applied[m][1] for m in (t0 - 1, t0, t0 + 59, t0 + 60)] == [1, 2, 2, 1], "Enterprise 1 held for 60 decisions")
    ok(fc.seen == list(range(t0 + 100)) and not fc.engaged[t0] and fc.engaged[t0 + 1] and fc.engaged[t0 + 60]
       and not fc.engaged[t0 + 61], "the forecaster is told which observations follow a held decision")
    fc2 = FakeFC(available=False)
    cos, adm = T5.make_cosim(), hv_adapter_module(lambda m: (3, 1))
    rt, tmp = hv_runtime(cos, 2 * 1440, fc=fc2)
    rt.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        ad, _ = sim_hv(cos, adm, t0 + 5, rt, check=lambda m, rt_, a: force(rt_, m, ce) if m == t0 else None)
    shutil.rmtree(tmp)
    ok(ad.applied[t0][1] == 1 and rt.hv.rows[0]["code"] == "forecast", "no forecast at execution: not applied")


def test_reconstruction_and_reference():
    """With the plant following the prediction, the reconstructed no-action voltage and import of a run with HVAC
    events (a forced SBRC event, a C4 SBRC episode and a forced Enterprise 1 event) equal those of the same run
    without events; with the plant at 1.5 times the prediction they differ by the matrix times the error. The
    reference of a later candidate skips the window an episode touched."""
    data = HP.load()
    t0 = 1440 + 10 * 60 + 7
    c5 = [i for i, t in enumerate(HV.TYPES) if t["g"] == 0 and t["mode"] == 5 and t["dur_min"] == 60][0]
    ce = [i for i, t in enumerate(HV.TYPES) if t["g"] == 1 and t["dur_min"] == 120][0]

    def events(m, rt_, ad):
        if m == t0:
            force(rt_, m, c5)
        if m == t0 + 30:
            force(rt_, m, ce)
    c4m = lambda m: (4, 1) if 2 * 1440 + 13 * 60 <= m < 2 * 1440 + 13 * 60 + 45 else (3, 1)
    out = {}
    for name, scale, ev_, mm in (("none", 1.0, None, lambda m: (3, 1)), ("events", 1.0, events, c4m),
                                 ("off", 1.5, events, c4m)):
        cos, adm = T5.make_cosim(), hv_adapter_module(mm)
        rt, tmp = hv_runtime(cos, 4 * 1440)
        rt.install(adm)
        plant = Plant(4 * 1440, data, dp_scale=scale)
        with contextlib.redirect_stdout(io.StringIO()):
            ad, vs = sim_hv(cos, adm, 3 * 1440, rt, plant=plant, check=ev_)
        shutil.rmtree(tmp)
        out[name] = (rt, vs, plant)
    r0, r1, r2 = out["none"][0], out["events"][0], out["off"][0]
    n = 3 * 1440 - 1
    ok(np.abs(out["events"][1] - out["none"][1]).max() > 1.0, "the events move the plant's voltage")
    ok(r1.hv.n_ct["episodes_plan"] == 2 and r1.hv.n_ct["episodes_c4"] == 1, "two plan episodes and C4's")
    d = np.nanmax(np.abs(r1.h["v0"][:n] - r0.h["v0"][:n]))
    ok(np.isfinite(r1.h["v0"][:n]).all() and d < 1e-9, "the reconstructed no-action voltage is unchanged (%.1e V)" % d)
    d = np.nanmax(np.abs(r1.h["noact_imp"][1:n] - r0.h["noact_imp"][1:n]))
    ok(d < 1e-9, "and so is the no-action import (%.1e kW)" % d)
    K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    lev = list(K["levers"])
    Kh = np.asarray(K["K"])[:, [lev.index("sbrc_hvac"), lev.index("ent1_hvac")]]
    err = out["off"][2].dL[:, :n] - r2.hv.dL[2, :, :n]                # plant less prediction
    want = r0.h["v0"][:n] - (Kh @ err).T
    ok(np.abs(err).max() > 0.5 and np.nanmax(np.abs(r2.h["v0"][:n] - want)) < 1e-9,
       "a prediction error enters the no-action voltage as the matrix times the error")
    # the reference on day 3 (Wednesday): the plan event of day 1 touched 10:08 to 15:07, C4's episode of day 2 13:01
    # to 17:45; day 0 is a Sunday
    edges = HV.step_edges(PL.horizon())
    t = 3 * 1440 + 8 * 60
    c4i = [i for i, ty in enumerate(HV.TYPES) if ty["g"] == 0 and ty["mode"] == 4 and ty["dur_min"] == 60][0]
    rt = r1
    ok(rt.hv._reference(0, 3 * 1440 + 8 * 60, 60, t) == 2 * 1440 + 8 * 60, "a clean window the day before")
    ok(rt.hv._reference(0, 3 * 1440 + 16 * 60, 60, t) == 1440 + 16 * 60, "a touched window is skipped for the day before")
    ok(rt.hv._reference(0, 3 * 1440 + 13 * 60, 60, t) is None, "none clean (days 1 and 2 touched, day 0 a Sunday)")
    rt.hv.block_until = [-10 ** 9, -10 ** 9]
    dyn, info = rt.hv.plan_inputs(None, t, edges)
    ok(dyn["hvac_ok"][c4i, 0] == 1.0 and dyn["hvac_ok"][c4i, (13 * 60 - 8 * 60) // 15] == 0.0
       and dyn["hvac_ok"][c4i, (16 * 60 - 8 * 60) // 15] == 1.0 and info["hvac_candidates"]["reference"] > 0,
       "candidates follow the reference rule")
    L = dyn["hvac_L"][:, c4i, 0, :]
    ok(abs(L[2, 0] - (-1.0 * 11 / 15)) < 1e-9 and abs(L[2, 1] + 1.0) < 1e-9 and (L[0] >= L[2] - 1e-12).all()
       and (L[1] <= L[2] + 1e-12).all(), "the candidate's steps: effect from the next minute, onset 3, the estimate, up >= mid >= down")


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("%-40s ok" % name)
    print("test_ch6_hvac: %d checks passed" % N[0])


if __name__ == "__main__":
    main()

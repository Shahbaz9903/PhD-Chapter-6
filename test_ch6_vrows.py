"""Tests of the planner's voltage rows with the reactive response of Layer 1 (ch6_vrows.py, form L2, and its use
in ch6_planner.py).

    python test_ch6_vrows.py

Model M1 (ch6_vmodel.py) is the reference: the L2 bounds must bracket it, and a plan that meets the planner's
rows must keep M1's voltage within them. Synthetic data only; the units come from the stand-in engine of
test_ch6_vmodel.py and the matrix is the registered one.
"""
import os
import shutil
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ch6_kmap                 # noqa: E402
import ch6_planner as P         # noqa: E402
import ch6_vmodel as M          # noqa: E402
import ch6_vrows as L           # noqa: E402
import test_ch6_vmodel as TV    # noqa: E402

N = [0]
CURVE = TV.CURVE


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def setup():
    tmp = tempfile.mkdtemp()
    eng = TV._write(tmp, "eng.py", TV.FAKE_ENGINE)
    K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    units, const = M.inverter_units(eng, K["buses"])
    shutil.rmtree(tmp)
    pmax = {b[0]: b[2] for b in TV.BATS}
    s = np.array([0.0295, 0.0296, 0.0297, 0.0295, 0.0295, 0.0297, 0.0295, 0.0299, 0.0351])
    return K, units, const, pmax, s


def test_pieces():
    K, units, const, pmax, s = setup()
    ok(np.allclose(L.vv_slope(np.array([219.0, 220.0, 221.0, 227.9, 228.0, 235.0, 241.0, 249.9, 250.0, 255.0]), CURVE),
                   [0, 0, -1 / 8, -1 / 8, 0, 0, -0.1, -0.1, 0, 0]), "slope of the curve, zero at the breakpoints")
    hz, kap = L.battery_chord(units, const, pmax)
    for i, u in enumerate([u for u in units if u["kind"] == "bess"]):
        p = np.linspace(-pmax[u["name"]], pmax[u["name"]], 201)
        H = M.battery_headroom(p, u["kva"], 0.3)
        ok((hz[i] - kap[i] * np.abs(p) <= H + 1e-9).all() and abs(hz[i] - H[100]) < 1e-12
           and abs(hz[i] - kap[i] * pmax[u["name"]] - H[-1]) < 1e-9, "the chord of %s lies under the headroom, equal at 0 and pmax" % u["name"])
    ok(L.upper_form(np.array([[230.0, 239.9], [230.0, 240.0]]), CURVE).tolist() == [False, True], "upper form by the no-action voltage")
    rng = np.random.default_rng(2)
    n = 4000
    v0 = 214.0 + 32.0 * rng.random((n, 1)) + rng.normal(0, 0.6, (n, 9))      # every regime, mixed near breakpoints
    H0 = np.abs(rng.normal(45.0, 25.0, (n, 10)))
    w = rng.normal(0.0, 4.0, (n, 9)) * (rng.random((n, 1)) < 0.8)
    jb = [i for i, u in enumerate(units) if u["kind"] == "bess"]
    pm = np.array([pmax[units[i]["name"]] for i in jb])
    absp = rng.random((n, len(jb))) * pm
    H = H0.copy()
    H[:, jb] = M.battery_headroom(absp, np.array([units[i]["kva"] for i in jb]), 0.3)
    H0[:, jb] = M.battery_headroom(rng.random((n, len(jb))) * pm, np.array([units[i]["kva"] for i in jb]), 0.3)
    vm1 = M.predict(v0, w, H, H0, units, s, CURVE)[0]
    lo, up = L.l2_bounds(v0, w, H0, units, s, CURVE, absp, const, pmax, H_pv=H0)
    ok((lo <= vm1 + 1e-6).all(), "the lower bound never lies above M1 (largest %.2e V)" % (lo - vm1).max())
    ok((up >= vm1 - 1e-6).all(), "the upper bound never lies below M1 (largest %.2e V)" % (vm1 - up).max())
    for fa in (True, False):
        _, up2 = L.l2_bounds(v0, w, H0, units, s, CURVE, absp, const, pmax, H_pv=H0, form_abs=fa)
        ok((up2 >= vm1 - 1e-6).all(), "either upper form is valid everywhere (form abs = %s)" % fa)
    # exactness where it is claimed: every inverter bus below V2, battery powers as at no action
    ex = (v0.max(axis=1) < 219.0)
    H0b = H0[ex].copy()
    H0b[:, jb] = M.battery_headroom(0.0, np.array([units[i]["kva"] for i in jb]), 0.3)
    lo0, _ = L.l2_bounds(v0[ex], w[ex] * 0.0, H0b, units, s, CURVE, absp[ex] * 0.0, const, pmax, H_pv=H0b)
    ok(ex.sum() > 20, "cases with every bus below V2: %d" % ex.sum())
    vm0 = M.predict(v0[ex], w[ex] * 0.0, H0b, H0b, units, s, CURVE)[0]
    ok(np.allclose(lo0, vm0, atol=1e-6), "exact with no change at full injection (largest %.1e V)" % np.abs(lo0 - vm0).max())
    # L1 (the tangent) is exact inside one segment for a small change with the same headroom
    reg = (v0.min(axis=1) > 221.0) & (v0.max(axis=1) < 227.0)
    dw = np.full((reg.sum(), 9), 0.05)
    H0z = H0[reg].copy()
    H0z[:, jb] = M.battery_headroom(0.0, np.array([units[i]["kva"] for i in jb]), 0.3)
    vt = L.predict(v0[reg], dw, H0z, units, s, CURVE, np.zeros((reg.sum(), len(jb))), const, pmax)
    vm = M.predict(v0[reg], dw, H0z, H0z, units, s, CURVE)[0]
    ok(np.abs(vt - vm).max() < 1e-6, "the tangent form is exact inside the regulating segment (largest %.1e V)" % np.abs(vt - vm).max())


def planner_case(V0, steps=12, beta=1.0, m=5.0, rx=True, simultaneous="binaries"):
    K, units, const, pmax, s = setup()
    lev = list(K["levers"])
    bats = [u for u in units if u["kind"] == "bess"]
    order = ["bess:" + u["name"][5:] for u in bats]
    Kb = K["K"][:, [lev.index(x) for x in order]]
    hz, kap = L.battery_chord(units, const, pmax)
    pm = np.array([pmax[u["name"]] for u in bats])
    Hz = np.zeros(len(units)); Hmin = np.zeros(len(units))
    jb = [i for i, u in enumerate(units) if u["kind"] == "bess"]
    Hz[jb] = hz; Hmin[jb] = hz - kap * pm
    static = {"dt": np.full(steps, 0.25), "eta": 0.95, "pmax": pm, "emin": 0.1 * 455 * np.ones(7), "emax": 0.95 * 455 * np.ones(7),
              "Kb": Kb, "Kev": K["K"][:, lev.index("ev")], "Kdr": K["K"][:, [lev.index("resp_dr")]], "Kpv": np.zeros((9, 0)),
              "pv_buses": [8], "simultaneous": simultaneous}
    if rx:
        static["reactive"] = {"s": s, "unit_bus": [u["bus_index"] for u in units], "bat_unit": jb, "curve": CURVE,
                              "Hz": Hz, "Hmin": Hmin, "kappa": kap}
    pl = P.Planner(static)
    p_tou = np.zeros((7, steps))
    H_pv = np.full((3, steps), 20.0)
    H0 = np.zeros((steps, len(units)))
    H0[:, jb] = M.battery_headroom(p_tou.T, np.array([u["kva"] for u in bats]), 0.3)
    H0[:, [i for i in range(len(units)) if i not in jb]] = H_pv.T
    Q0 = (H0 * M.vv_fraction(V0.T[:, [u["bus_index"] for u in units]], CURVE)).sum(axis=1)
    dyn = {"e0": 0.5 * 455 * np.ones(7), "p_tou": p_tou, "V0": V0, "beta_lo": beta, "beta_hi": 1.0, "m": m,
           "ev_fc": np.full(steps, 50.0), "load_fc": np.full((1, steps), 400.0), "pnet": np.full(steps, 1500.0),
           "price": np.full(steps, 0.2), "reserve": np.zeros(7), "omega": 0.0, "rho": 0.0,
           "Q0": Q0, "H_pv": H_pv, "form_abs": L.upper_form(V0.T, CURVE)}
    return pl, dyn, units, const, pmax, s, Kb, K, H0, bats


def m1_of_plan(out, dyn, units, s, Kb, K, H0, bats):
    lev = list(K["levers"])
    w = (Kb @ (out["p"] - dyn["p_tou"]) + K["K"][:, [lev.index("ev")]] @ out["cev"][None, :]
         + K["K"][:, [lev.index("resp_dr")]] @ out["r"]).T
    H = H0.copy()
    jb = [i for i, u in enumerate(units) if u["kind"] == "bess"]
    H[:, jb] = M.battery_headroom(out["p"].T, np.array([u["kva"] for u in bats]), 0.3)
    return M.predict(dyn["V0"].T, w, H, H0, units, s, CURVE)[0].T


def test_planner_rows():
    rng = np.random.default_rng(5)
    for case, base in (("low, inverters at full injection", 214.0), ("in the regulating band", 219.5), ("mixed", 217.0)):
        V0 = base + np.linspace(0, 3, 12)[None, :] + rng.normal(0, 0.4, (9, 12))
        pl, dyn, units, const, pmax, s, Kb, K, H0, bats = planner_case(V0)
        out = pl.solve(dyn)
        ok(out["ok"] and not out["relaxed_hard_rows"], "%s: solved with the hard rows met" % case)
        vm1 = m1_of_plan(out, dyn, units, s, Kb, K, H0, bats)
        ok((vm1 >= P.V_LO + 1.0 - 1e-5).all(), "%s: M1's voltage of the plan meets 216 + beta (lowest %.3f V)" % (case, vm1.min()))
        ok((vm1 >= P.V_LO + 5.0 - 1e-5 - 0.0).all() or out["tiers"]["A"] > 0, "%s: the target row is met or its shortfall is priced" % case)
        lin = dyn["V0"] + Kb @ (out["p"] - dyn["p_tou"])
        pl0, dyn0, *_ = planner_case(V0, rx=False)
        out0 = pl0.solve(dyn0)
        ok(out0["ok"], "%s: the matrix-only planner solves too" % case)
        vm0 = m1_of_plan(out0, dyn0, units, s, Kb, K, H0, bats)
        if base >= 219.0:
            ok(vm0.min() < P.V_LO + 5.0 - 0.05, "%s: the matrix alone overstates what discharging buys; its plan leaves M1 "
               "below the target row (lowest %.3f V)" % (case, vm0.min()))
    # upper side: a high no-action voltage, absorption band
    V0 = 247.0 + rng.normal(0, 0.3, (9, 12))
    pl, dyn, units, const, pmax, s, Kb, K, H0, bats = planner_case(V0, m=5.0, simultaneous="allow")
    dyn["beta_hi"] = 2.0
    out = pl.solve(dyn)
    ok(out["ok"], "high voltage: solved")
    vm1 = m1_of_plan(out, dyn, units, s, Kb, K, H0, bats)
    ok(out["relaxed_hard_rows"] or (vm1 <= P.V_HI - 2.0 + 1e-5).all(), "high voltage: M1's voltage of the plan meets 253 - beta_hi")
    ok(dyn["form_abs"].all(), "high voltage: the absorption form is used")


if __name__ == "__main__":
    test_pieces()
    test_planner_rows()
    print("test_ch6_vrows: %d checks passed" % N[0])

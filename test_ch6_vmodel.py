"""Tests of voltage model M1 (ch6_vmodel.py) and of gate 1c (ch6_gates_vmodel.py).

    python test_ch6_vmodel.py

The file-level tests use a synthetic plant written here from the rules in the simulator's text (per-inverter
volt-var with damping, carried from minute to minute, per-system PV headroom), not through ch6_vmodel, so the
model is tested against something it did not produce. No real run is read. Two checks use the real engine
and scenario configuration as text when they are found with their registered hashes (beside the release
folder, as on the PC, or in CH6_ENGINE / CH6_CONFIG); without them those checks are reported as SKIPPED.
"""
import ast
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ch6_gates_logs as G                      # noqa: E402
import ch6_gates_vmodel as V                    # noqa: E402
import ch6_kmap                                 # noqa: E402
import ch6_runs                                 # noqa: E402
import ch6_vmodel as M                          # noqa: E402
from ch6_fortnights import ALL                    # noqa: E402

D0, D1 = ALL["D"]["start_min"], ALL["D"]["end_min"]
ENGINE_SHA = "698c6d741e7841053724d708adde705246d0af5619d558c7dc6bcd161104fb8b"
CONFIG_SHA = "b5f385161f538daab8c10fd21863e1daaec1a4c07e4ce968df3b00ab7fd0cd5c"
CURVE = (220.0, 228.0, 240.0, 250.0)
N = [0]


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def raises(exc, fn, *a, **k):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fn(*a, **k)
    except exc as e:
        return str(e) or "raised"
    return ""


def _real(name, sha, env):
    for p in (os.path.join(os.path.dirname(HERE), name), os.environ.get(env, ""),
              "/mnt/user-data/uploads/Downloads/" + name, "/home/claude/" + name):
        if p and os.path.isfile(p) and hashlib.sha256(open(p, "rb").read()).hexdigest() == sha:
            return p
    return None


# --------------------------------------------------------------------------------------------- stand-in input files
BATS = (("BESS_SBRC", "17", 400.0), ("BESS_MikeCodd", "12", 110.0), ("BESS_SciSpace", "12", 110.0),
        ("BESS_iAccel", "11", 110.0), ("BESS_AIIM", "10", 220.0), ("BESS_Central", "13", 110.0), ("BESS_Ent1", "14", 110.0))
PVS = (("A", "17", 110.0), ("B", "17", 12.0), ("C", "17", 18.0), ("D", "11", 20.0), ("E", "17", 7.5), ("F", "12", 60.0),
       ("G", "12", 30.0), ("H", "17", 10.4))
FAKE_ENGINE = ("INVERTER_OVERSIZE = 1.20\nVV_QMAX_FRAC = 0.30\nVV_V1, VV_V2, VV_V3, VV_V4 = 0.828, 0.88, 0.96, 1.032\n"
               "BESS_CONFIGS = [\n" + "".join('    {"name": "%s", "bus": "%s", "kw_rated": %r, "kwh_rated": 455.0},\n' % b
                                               for b in BATS) + "]\n"
               "PV_SYSTEMS = [\n" + "".join('    ("%s", "%s", %r, "x.csv"),\n' % p for p in PVS) + "]\n")
FAKE_CONFIG = '''BASE_V_LN = 250.0
def volts_to_pu(v_ln):
    return v_ln / BASE_V_LN
def apply(cosim, pv_scale=None):
    cosim.PV_SCALE = 1.0
    cosim.VV_V1 = volts_to_pu(%s)
    cosim.VV_V2 = volts_to_pu(228.0)
    cosim.VV_V3 = volts_to_pu(240.0)
    cosim.VV_V4 = volts_to_pu(250.0)
    cosim.VW_V_START = volts_to_pu(246.0)
'''


def _write(folder, name, text):
    p = os.path.join(folder, name)
    if os.path.exists(p):
        os.remove(p)                               # never write through a hard link into another folder
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


# --------------------------------------------------------------------------------------------- pure functions
def test_pure():
    tmp = tempfile.mkdtemp()
    try:
        cfg = _write(tmp, "cfg.py", FAKE_CONFIG % "220.0")
        ok(M.curve_in_force(cfg) == CURVE, "the curve is read from apply() in volts")
        bad = {"a breakpoint set twice": FAKE_CONFIG % "220.0" + "    cosim.VV_V2 = volts_to_pu(229.0)\n",
               "a breakpoint not a number": (FAKE_CONFIG % "220.0").replace("volts_to_pu(228.0)", "volts_to_pu(X)"),
               "a breakpoint set without volts_to_pu": (FAKE_CONFIG % "220.0").replace("volts_to_pu(228.0)", "0.912"),
               "a breakpoint set through another function": (FAKE_CONFIG % "220.0").replace("volts_to_pu(228.0)", "pu_of(228.0)"),
               "a breakpoint with two arguments": (FAKE_CONFIG % "220.0").replace("volts_to_pu(228.0)", "volts_to_pu(228.0, 1)"),
               "a breakpoint missing": (FAKE_CONFIG % "220.0").replace("    cosim.VV_V3 = volts_to_pu(240.0)\n", ""),
               "a breakpoint set outside apply()": (FAKE_CONFIG % "220.0").replace("    cosim.VV_V4 = volts_to_pu(250.0)\n", "")
               + "class cosim: pass\ncosim.VV_V4 = volts_to_pu(250.0)\n",
               "a breakpoint set under a condition": (FAKE_CONFIG % "220.0").replace(
                   "    cosim.VV_V4 = volts_to_pu(250.0)\n", "    if pv_scale:\n        cosim.VV_V4 = volts_to_pu(250.0)\n"),
               "breakpoints not rising": FAKE_CONFIG % "230.0",
               "the headroom share set by the configuration": FAKE_CONFIG % "220.0" + "    cosim.VV_QMAX_FRAC = 0.5\n",
               "the oversize set by the configuration": FAKE_CONFIG % "220.0" + "    cosim.INVERTER_OVERSIZE = 1.1\n",
               "a breakpoint set through another name": (FAKE_CONFIG % "220.0").replace("cosim.VV_V1 =", "other.VV_V1 ="),
               "no apply()": (FAKE_CONFIG % "220.0").replace("def apply(", "def apply2(")}
        for what, text in bad.items():
            ok(raises(ValueError, M.curve_in_force, _write(tmp, "bad.py", text)), "refused: " + what)
        ok(M.curve_in_force(_write(tmp, "c2.py", FAKE_CONFIG % "207")) == (207.0, 228.0, 240.0, 250.0), "an integer breakpoint")

        # the curve, against a direct transcription of the engine's rule
        def frac(v):
            v1, v2, v3, v4 = CURVE
            if v <= v1:
                return 1.0
            if v < v2:
                return (v2 - v) / (v2 - v1)
            if v <= v3:
                return 0.0
            if v < v4:
                return -(v - v3) / (v4 - v3)
            return -1.0
        vs = np.array([200.0, 219.999, 220.0, 220.001, 222.0, 224.0, 227.999, 228.0, 234.0, 240.0, 240.001, 245.0, 249.999,
                       250.0, 260.0])
        got = M.vv_fraction(vs, CURVE)
        ok(np.allclose(got, [frac(v) for v in vs], atol=1e-15), "the curve at and around each breakpoint")
        ok(got[4] == 0.75 and got[5] == 0.5 and got[11] == -0.5, "linear between the breakpoints")
        ok(M.vv_fraction(np.full((2, 3), 224.0), CURVE).shape == (2, 3), "array shape kept")
        ok(raises(ValueError, M.vv_fraction, 220.0, (220.0, 220.0, 240.0, 250.0)), "equal breakpoints refused")
        ok(raises(ValueError, M.vv_fraction, 220.0, (220.0, 228.0, 240.0)), "three breakpoints refused")

        # units from the engine's text
        eng = _write(tmp, "eng.py", FAKE_ENGINE)
        buses = ch6_kmap.BUSES
        units, const = M.inverter_units(eng, buses)
        ok(const == {"oversize": 1.2, "qmax_frac": 0.3}, "the two inverter constants")
        bess = [u for u in units if u["kind"] == "bess"]
        pv = {u["bus"]: u for u in units if u["kind"] == "pv"}
        ok([u["name"] for u in bess] == [b[0] for b in BATS] and len(units) == 10, "seven batteries and three PV buses")
        ok(all(abs(u["kva"] - 1.2 * b[2]) < 1e-12 and u["bus"] == b[1] and buses[u["bus_index"]] == b[1]
               for u, b in zip(bess, BATS)), "battery kVA is 1.2 times the rating, at the battery's bus")
        ok(bess[1]["column"] == "bess_mikecodd_kw" and bess[4]["column"] == "bess_aiim_kw", "battery columns")
        ok(pv["17"]["kvas"] == (110.0, 12.0, 18.0, 7.5, 10.4) and pv["12"]["kvas"] == (60.0, 30.0) and pv["11"]["kvas"] == (20.0,),
           "PV ratings grouped by bus")
        ok(all(buses[u["bus_index"]] == u["bus"] for u in units), "bus index of every unit")
        ok(raises(ValueError, M.inverter_units, _write(tmp, "e2.py", FAKE_ENGINE.replace('("D", "11"', '("D", "99"')), buses),
           "a PV system at an unmonitored bus is refused")
        ok("cannot be placed" in raises(ValueError, M.inverter_units, _write(tmp, "e3.py", FAKE_ENGINE.replace('"bus": "10"', '"bus": "99"')),
                                        buses), "a battery at an unmonitored bus is refused, with the reason")
        ok("not monitored" in raises(ValueError, M.inverter_units, _write(tmp, "e6.py", FAKE_ENGINE.replace('("F", "12"', '("F", "3"')), buses),
           "a PV system at an unmonitored bus is refused, with the reason")
        ok(raises(ValueError, M.inverter_units, _write(tmp, "e4.py", FAKE_ENGINE.replace("VV_QMAX_FRAC = 0.30", "VV_QMAX_FRAC = 0.0")),
                  buses), "a zero headroom share is refused")
        ok(raises(ValueError, M.inverter_units, _write(tmp, "e5.py", FAKE_ENGINE.replace("INVERTER_OVERSIZE = 1.20\n", "")), buses),
           "a missing constant is refused")

        # headroom
        ok(abs(float(M.battery_headroom(0.0, 480.0, 0.3)) - 144.0) < 1e-12, "battery headroom at rest")
        ok(abs(float(M.battery_headroom(-400.0, 480.0, 0.3)) - 0.3 * np.sqrt(480.0 ** 2 - 400.0 ** 2)) < 1e-12,
           "battery headroom while charging at rated power (sign of the power does not matter)")
        ok(float(M.battery_headroom(500.0, 480.0, 0.3)) == 0.0, "no headroom beyond the kVA rating")
        one = M.pv_headroom(np.array([0.5, 1.0, 1.001, 10.0, 20.0, 24.0, 30.0]), (20.0,), 1.2, 0.3)
        want = [0.0, 0.0] + [0.3 * np.sqrt(max(0.0, 24.0 ** 2 - p ** 2)) for p in (1.001, 10.0, 20.0, 24.0, 30.0)]
        ok(np.allclose(one, want, atol=1e-12), "one PV system: none at or below 1 kW, then 30 % of sqrt(kVA^2 - kW^2)")
        g = 0.5
        two = float(M.pv_headroom(np.array([g * 90.0]), (60.0, 30.0), 1.2, 0.3)[0])
        ok(abs(two - 0.3 * (np.sqrt(72.0 ** 2 - 30.0 ** 2) + np.sqrt(36.0 ** 2 - 15.0 ** 2))) < 1e-12,
           "two PV systems at one common share: the sum of the two systems' headroom")
        small = M.pv_headroom(np.array([90.0 * 1.0 / 30.0 * 0.99, 90.0 * 1.0 / 30.0 * 1.01]), (60.0, 30.0), 1.2, 0.3)
        ok(abs(small[0] - 0.3 * 60.0 * np.sqrt(1.44 - (0.99 / 30.0) ** 2)) < 1e-9 and small[1] > small[0] + 10.0,
           "a small system joins only once its own output passes 1 kW")
        df = pd.DataFrame({"pv_total_kw": [100.0, 50.0], "pv_bus17_kw": [60.0, 30.0], "pv_bus12_kw": [30.0, 15.0]})
        out = M.pv_bus_output(df, units)
        ok(np.allclose(out["11"], [10.0, 5.0]) and np.allclose(out["17"], [60.0, 30.0]) and np.allclose(out["12"], [30.0, 15.0]),
           "PV output per bus; the bus without its own column takes the rest")
        ok(raises(ValueError, M.pv_bus_output, df[["pv_total_kw", "pv_bus17_kw"]], units), "two PV buses without a column refused")
        for u in bess:
            df[u["column"]] = [0.0, -u["kva"] / 2.4]
        H = M.headroom(df, units, const)
        ok(H.shape == (2, 10) and abs(H[0, 0] - 144.0) < 1e-12 and abs(H[1, 0] - 0.3 * np.sqrt(480.0 ** 2 - 200.0 ** 2)) < 1e-9,
           "headroom table: one column per unit, in unit order")
        ok(abs(H[0, 7] - 0.3 * np.sqrt(24.0 ** 2 - 10.0 ** 2)) < 1e-9, "PV column of bus 11 follows the batteries")
        ok(set(M.columns_needed(units)) == {u["column"] for u in bess} | {"pv_total_kw"}, "columns the model needs")

        # the fixed point
        rng = np.random.default_rng(5)
        n = 400
        Hs = np.abs(rng.normal(40.0, 20.0, (n, 10)))
        Hs[:20] = 0.0                                                    # minutes without any headroom
        base = 214.0 + 16.0 * rng.random((n, 9)) + np.linspace(0, 1, 9)[None, :]
        s = 0.02 + 0.02 * rng.random(9)
        qref = rng.normal(100.0, 50.0, n)
        v, q = M.solve(base, Hs, units, s, qref, CURVE)
        idx = [u["bus_index"] for u in units]
        ok(np.abs(q - (Hs * M.vv_fraction(v[:, idx], CURVE)).sum(1)).max() < 1e-8, "the reactive power is the inverters' own at the solved voltage")
        ok(np.abs(v - (base + s[None, :] * (q - qref)[:, None])).max() < 1e-12, "the voltage is the base plus s times the change")
        ok(np.abs(q[:20]).max() == 0.0, "no headroom, no reactive power")
        qd = np.zeros(n)                                                  # an independent damped iteration to the same point
        for _ in range(4000):
            vd = base + s[None, :] * (qd - qref)[:, None]
            qd = qd + 0.05 * ((Hs * M.vv_fraction(vd[:, idx], CURVE)).sum(1) - qd)
        ok(np.abs(qd - q).max() < 1e-6, "bisection and a damped iteration reach the same point")
        vlo, qlo = M.solve(np.full((3, 9), 150.0), Hs[30:33], units, s, np.zeros(3), CURVE)
        ok(np.allclose(qlo, Hs[30:33].sum(1)), "far below the curve every unit injects its whole headroom")
        vhi, qhi = M.solve(np.full((3, 9), 300.0), Hs[30:33], units, s, np.zeros(3), CURVE)
        ok(np.allclose(qhi, -Hs[30:33].sum(1)), "far above the curve every unit absorbs its whole headroom")
        vdb, qdb = M.solve(np.full((3, 9), 234.0), Hs[30:33], units, s, np.zeros(3), CURVE)
        ok(np.abs(qdb).max() < 1e-9 and np.abs(vdb - 234.0).max() < 1e-9, "inside the dead band nothing moves")
        sneg = s.copy()
        sneg[idx[0]] = -0.01
        ok(raises(ValueError, M.solve, base, Hs, units, sneg, qref, CURVE), "a negative coefficient at an inverter bus is refused")
        ok(raises(ValueError, M.solve, base, -Hs, units, s, qref, CURVE), "negative headroom is refused")
        bn = base.copy()
        bn[0, 0] = np.nan
        ok(raises(ValueError, M.solve, bn, Hs, units, s, qref, CURVE), "a missing base voltage is refused")
        # loop attenuation: in the regulating range a base change dv moves the voltage by dv / (1 + s H / 8)
        Hc = np.full((1, 10), 30.0)
        s1 = np.full(9, 0.03)
        b0 = np.full((1, 9), 224.0)
        v0, q0 = M.solve(b0, Hc, units, s1, np.zeros(1), CURVE)
        v1_, q1_ = M.solve(b0 + 1.0, Hc, units, s1, np.zeros(1), CURVE)
        ok(abs((v1_ - v0)[0, 0] - 1.0 / (1.0 + 0.03 * 300.0 / 8.0)) < 1e-9, "closed-loop gain 1 / (1 + s H / (V2 - V1))")

        # predict: no departure gives the reference back; fit recovers a slope
        vref = 221.0 + 6.0 * rng.random((n, 9))
        vh, qh, qr = M.predict(vref, np.zeros((n, 9)), Hs, Hs, units, s, CURVE)
        ok(np.abs(vh - vref).max() < 1e-9 and np.abs(qh - qr).max() < 1e-7, "equal levers and headroom: the reference run is returned")
        ok(np.allclose(qr, (Hs * M.vv_fraction(vref[:, idx], CURVE)).sum(1)), "the reference reactive power is the model's own")
        vh2, qh2, _ = M.predict(vref, np.full((n, 9), 2.0), Hs, Hs, units, s, CURVE)
        ok((vh2 >= vref - 1e-9).all() and (vh2 <= vref + 2.0 + 1e-9).all() and (qh2 <= qr + 1e-9).all(),
           "a rise of the base raises the voltage by no more than the rise, and reactive power does not rise")
        vh3, qh3, _ = M.predict(vref, np.zeros((n, 9)), 0.5 * Hs, Hs, units, s, CURVE)
        ok((vh3 <= vref + 1e-9).all() and (vh3[20:] < vref[20:]).any(), "less headroom while injecting lowers the voltage")
        dq = rng.normal(0, 30.0, n)
        st = np.linspace(0.02, 0.04, 9)
        ok(np.allclose(M.fit_s(dq[:, None] * st[None, :], dq), st), "the fit returns an exact slope")
        noisy = dq[:, None] * st[None, :] + rng.normal(0, 0.05, (n, 9))
        want = (noisy * dq[:, None]).sum(0) / (dq ** 2).sum()
        ok(np.allclose(M.fit_s(noisy, dq), want) and M.fit_s(noisy, dq).shape == (9,), "least squares through the origin, per bus")
        ok(raises(ValueError, M.fit_s, noisy, np.zeros(n)), "no change in reactive power: no fit")
    finally:
        shutil.rmtree(tmp)


def test_real_files():
    eng, cfg = _real("g2b_engine.py", ENGINE_SHA, "CH6_ENGINE"), _real("vr_config_week.py", CONFIG_SHA, "CH6_CONFIG")
    if cfg is None:
        print("SKIPPED: vr_config_week.py with the registered hash was not found (curve in force of the real file)")
    else:
        ok(M.curve_in_force(cfg) == CURVE, "the registered configuration sets 220, 228, 240 and 250 V")
    if eng is None:
        print("SKIPPED: g2b_engine.py with the registered hash was not found (units and curve of the real engine)")
        return
    units, const = M.inverter_units(eng, ch6_kmap.BUSES)
    ok(const == {"oversize": 1.2, "qmax_frac": 0.3} and len(units) == 10, "the real engine: constants and ten units")
    ok([(u["name"], u["bus"], round(u["kva"] / 1.2, 6)) for u in units if u["kind"] == "bess"] == [tuple(b) for b in BATS],
       "the real engine's batteries are those of the tests")
    ok({u["bus"]: u["kvas"] for u in units if u["kind"] == "pv"} == {"17": (110.0, 12.0, 18.0, 7.5, 10.4), "12": (60.0, 30.0),
                                                                    "11": (20.0,)}, "the real engine's PV systems by bus")
    # the engine's own _vv_fraction, taken from its text and run with the curve in force
    tree = ast.parse(open(eng, "r", encoding="utf-8").read())
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_vv_fraction"]
    ns = {"VV_V1": 220.0, "VV_V2": 228.0, "VV_V3": 240.0, "VV_V4": 250.0}
    exec(compile(ast.Module(body=fn, type_ignores=[]), eng, "exec"), ns)
    vs = np.concatenate([np.linspace(200.0, 260.0, 1201), np.array(CURVE)])
    ok(np.abs(M.vv_fraction(vs, CURVE) - np.array([ns["_vv_fraction"](float(v)) for v in vs])).max() < 1e-15,
       "the model's curve is the engine's _vv_fraction")


# --------------------------------------------------------------------------------------------- a synthetic plant
RUNS = [("C1", None)] + [("C4", t) for t in (218, 220, 222, 224)] + [("C4R", t) for t in (218, 220, 222, 224)]


def plant(seed=11, k_err=0.04):
    """Nine runs of the development fortnight on one synthetic feeder, simulated together minute by minute.
    Rules taken from the simulator's text: each inverter (seven batteries, eight PV systems) moves 30 % of the
    way to its volt-var target per pass, passes repeat until no bus moves by 0.025 V or 20 are done, reactive
    power carries to the next minute; headroom is 30 % of sqrt(kVA^2 - kW^2) per inverter with kVA 1.2 times
    the rating; a PV inverter gives none at or below 1 kW. The true lever sensitivities differ from the
    measured matrix by up to k_err, and the reactive sensitivities differ by inverter."""
    rng = np.random.default_rng(seed)
    K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    buses, levers = list(K["buses"]), list(K["levers"])
    B, L, R = len(buses), len(levers), len(RUNS)
    n = D1 - D0
    minute = np.arange(D0, D1)
    hod = (minute % 1440) / 60.0
    Kt = K["K"] * (1.0 + rng.uniform(-k_err, k_err, K["K"].shape))
    inv_bus = np.array([buses.index(b[1]) for b in BATS] + [buses.index(p[1]) for p in PVS])
    inv_kva = np.array([1.2 * b[2] for b in BATS] + [1.2 * p[2] for p in PVS])
    s_true = np.full(B, 0.030)
    s_true[buses.index("17")] = 0.035
    X = s_true[:, None] * (1.0 + rng.uniform(-0.06, 0.06, (1, len(inv_bus))))
    X[inv_bus, np.arange(len(inv_bus))] *= 1.10                          # an inverter moves its own bus a little more
    rated = np.array([b[2] for b in BATS])
    lev_b = [levers.index("bess:" + b[0][5:]) for b in BATS]
    # uncontrolled quantities, the same in every run
    resp_base = 600.0 + 250.0 * np.clip(np.sin((hod - 7.0) * np.pi / 14.0), 0, None) + rng.normal(0, 8.0, n)
    ev_unc = np.where((hod > 8.0) & (hod < 19.0), 150.0, 20.0) * (0.6 + 0.4 * rng.random(n))
    sun = np.clip(np.sin((hod - 6.0) * np.pi / 13.0), 0, None) * (0.55 + 0.45 * np.repeat(rng.random(n // 30 + 1), 30)[:n])
    pv_sys = sun[:, None] * np.array([p[2] for p in PVS])[None, :] * rng.uniform(0.9, 1.0, (1, len(PVS)))
    bld = {"sbrc": 110.0 + 50.0 * np.clip(np.sin((hod - 8.0) * np.pi / 11.0), 0, None),
           "ent1": 90.0 + 40.0 * np.clip(np.sin((hod - 8.0) * np.pi / 11.0), 0, None)}
    v_un = 239.0 - 0.021 * resp_base[:, None] - 0.018 * ev_unc[:, None] + np.linspace(0.3, -0.5, B)[None, :] \
        - 4.5 * np.cos((hod[:, None] - 19.0) * np.pi / 12.0) - 2.0 * np.sin(2 * np.pi * minute[:, None] / 3000.0)
    tou = np.where(hod < 6.0, -0.30, np.where((hod >= 16.0) & (hod < 21.0), 0.40, 0.0))        # C1 and C4
    rule = np.where((hod >= 10.0) & (hod < 15.0), -0.40, np.where((hod >= 17.0) & (hod < 22.0), 0.50, 0.0))   # C4R
    sched = np.stack([rule if k == "C4R" else tou for k, _ in RUNS], 1)[:, :, None] * rated[None, None, :]      # (n, R, 7)
    target = np.array([np.nan if t is None else t + 1.0 for _, t in RUNS])
    q = np.zeros((R, len(inv_bus)))
    act = np.zeros(R)
    v_prev = np.full((R, B), 226.0)
    out = {c: np.zeros((n, R)) for c in ("inv_q", "ev_act", "shed", "sbrc", "ent1")}
    v_log, kw_log = np.zeros((n, R, B)), np.zeros((n, R, len(BATS)))
    for i in range(n):
        want = np.clip(np.nan_to_num(target - v_prev.min(axis=1), nan=0.0), 0.0, None)        # volts short of the level
        act = 0.6 * act + 0.4 * want
        act = np.where(act < 0.01, 0.0, act)                 # no vanishing commands: a power is zero or well above 1 W
        kw = np.clip(sched[i] + np.minimum(0.30, 0.06 * act)[:, None] * rated[None, :], -rated, rated)
        ev = ev_unc[i] * (1.0 - np.minimum(0.9, 0.15 * act))
        shed = np.minimum(0.30, 0.05 * act) * resp_base[i]
        sb, en = bld["sbrc"][i] - np.minimum(25.0, 5.0 * act), bld["ent1"][i] - np.minimum(20.0, 4.0 * act)
        inj = np.zeros((R, L))
        inj[:, lev_b] = kw
        inj[:, levers.index("ev")] = -ev
        inj[:, levers.index("resp_dr")] = shed
        inj[:, levers.index("sbrc_hvac")] = -sb
        inj[:, levers.index("ent1_hvac")] = -en
        p_inv = np.concatenate([np.abs(kw), np.repeat(pv_sys[i][None, :], R, 0)], axis=1)
        head = 0.30 * np.sqrt(np.maximum(0.0, inv_kva[None, :] ** 2 - p_inv ** 2))
        head[:, len(BATS):] *= (p_inv[:, len(BATS):] > 1.0)
        v_open = v_un[i][None, :] + inj @ Kt.T
        v = v_open + q @ X.T
        for _ in range(20):
            f = np.where(v <= 220.0, 1.0, np.where(v < 228.0, (228.0 - v) / 8.0, np.where(v <= 240.0, 0.0,
                         np.where(v < 250.0, -(v - 240.0) / 10.0, -1.0))))
            q = q + 0.30 * (head * f[:, inv_bus] - q)
            v_new = v_open + q @ X.T
            done = np.abs(v_new - v).max() < 0.025
            v = v_new
            if done:
                break
        v_prev = v
        v_log[i], kw_log[i] = v, kw
        out["inv_q"][i], out["ev_act"][i], out["shed"][i], out["sbrc"][i], out["ent1"][i] = q.sum(axis=1), ev, shed, sb, en
    tables = []
    for r in range(R):
        d = {"minute": minute.astype(float), "ev_uncontrolled_kw": ev_unc, "resp_base_kw": resp_base,
             "pv_total_kw": pv_sys.sum(axis=1),
             "pv_bus17_kw": pv_sys[:, [j for j, p in enumerate(PVS) if p[1] == "17"]].sum(axis=1),
             "pv_bus12_kw": pv_sys[:, [j for j, p in enumerate(PVS) if p[1] == "12"]].sum(axis=1),
             "inv_q_kvar": out["inv_q"][:, r], "ev_actual_kw": out["ev_act"][:, r], "resp_dr_kw": out["shed"][:, r],
             "sbrc_bldg_kw": out["sbrc"][:, r], "ent1_bldg_kw": out["ent1"][:, r]}
        for j, b in enumerate(BATS):
            d["bess_%s_kw" % b[0][5:].lower()] = kw_log[:, r, j]
            d["bess_%s_soc" % b[0][5:].lower()] = 50.0 - np.cumsum(kw_log[:, r, j]) / (60.0 * 455.0) * 100.0 / 40.0
        for j, b in enumerate(buses):
            d["v_%s" % b] = v_log[:, r, j] / 250.0
        tables.append(pd.DataFrame(d))
    return tables, {"K": K, "s_true": s_true}


def clone(src, dst):
    """A copy of a folder of test files by hard links where the file system allows them (fast). A file that is to
    be changed in the copy must be removed first (fresh), or the original would change with it."""
    os.makedirs(dst)
    for f in os.listdir(src):
        try:
            os.link(os.path.join(src, f), os.path.join(dst, f))
        except OSError:
            shutil.copy2(os.path.join(src, f), os.path.join(dst, f))


def fresh(path):
    if os.path.exists(path):
        os.remove(path)
    return path


def c4r_name(t):
    return "CH6R1_C4R_pv1_src7_D_uv%d" % t


NET_SHA = "ab" * 32


def put(folder, name, df, kind, target=None, setting=3):
    df.to_csv(os.path.join(folder, name + "_results.csv"), index=False)
    m = {"status": "complete", "controller": "C4" if kind == "C4R" else kind, "source": {"label": "7"}, "pv_scale": 1.0,
         "ev_seed": 42, "release": "TEST", "twin_check": {"fmu_dead": {"sbrc": False, "ent1": False}, "frozen_from": None},
         "volt_var": True, "k_matrix": {"sha256": G._sha_file(ch6_kmap.k_file(7, 1))},
         "inputs_sha256": {"g2b_engine.py": G._sha_file(os.path.join(folder, "eng.py")),
                           "vr_config_week.py": G._sha_file(os.path.join(folder, "cfg.py")), "Innovation Campus.dss": NET_SHA}}
    if kind == "C4R":
        m["ch6"] = {"version": "TEST-A1", "matrix_name": name, "arm": "C4R", "window": "D", "target_v": target, "attempt": 1,
                    "c4r": {"installed": True, "setting": setting}}
    with open(os.path.join(folder, name + "_meta.json"), "w") as f:
        json.dump(m, f)


def world(folder, tables):
    """Write the nine runs, the selection file and the stand-in engine and configuration into a folder."""
    rn = ch6_runs.reused_names()
    names, mem = {}, {}
    eng, cfg = _write(folder, "eng.py", FAKE_ENGINE), _write(folder, "cfg.py", FAKE_CONFIG % "220.0")
    for (kind, t), df in zip(RUNS, tables):
        name = G.C1_RUN if kind == "C1" else rn["C4_D_uv%d" % t][0] if kind == "C4" else c4r_name(t)
        put(folder, name, df, kind, t)
        names[(kind, t)] = name
        mem[name] = df
    with open(os.path.join(folder, "CH6R1_selection.json"), "w") as f:
        json.dump({"C4": {"target": 220}, "C4R": {"target": 220, "setting": 3}}, f)
    return names, mem, eng, cfg


def pinned(folder, model, path):
    """Write the model with the four C4R files of a folder pinned as they are there (the tests change those files)."""
    m = json.loads(json.dumps(model))
    m["check"] = {}
    for t in V.CHECK_TARGETS:
        f = os.path.join(folder, c4r_name(t) + "_results.csv")
        m["check"][str(t)] = {"name": c4r_name(t), "results_sha256": G._sha_file(f) if os.path.isfile(f) else "0" * 64}
    with open(path, "w") as fh:
        json.dump(m, fh, indent=1, sort_keys=True)
    return path


def gate(folder, eng, cfg, model, repin=False, **kw):
    """Score a folder. repin: pin the folder's own C4R files first (for folders in which the tests changed them)."""
    if repin:
        model = pinned(folder, json.load(open(model)), os.path.join(folder, "model_repinned.json"))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code, detail = V.gate1c(folder, eng, cfg, deposited=True, addendum3=True, version="TEST", model_path=model, **kw)
    return code, detail, buf.getvalue()


def test_gate1c():
    tables, truth = plant()
    K = truth["K"]
    buses = list(K["buses"])
    tmp = tempfile.mkdtemp()
    try:
        res = os.path.join(tmp, "results")
        os.makedirs(res)
        names, mem, eng, cfg = world(res, tables)
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            model = V.fit_model(res, eng, cfg)
        text = buf.getvalue()
        ok("check" not in model, "the fit itself names no check run")
        model["check"] = V.pin_check_runs(res)
        ok(model["check"] == {str(t): {"name": c4r_name(t), "results_sha256": G._sha_file(os.path.join(res, c4r_name(t) + "_results.csv"))}
                              for t in V.CHECK_TARGETS}, "the four check runs are pinned by name and file hash")
        mp = os.path.join(tmp, "model.json")
        with open(mp, "w") as f:
            json.dump(model, f, indent=1, sort_keys=True)
        s = np.array(model["s_v_per_kvar"])
        ok(model["model"] == "M1" and model["buses"] == buses and model["curve_v"] == list(CURVE)
           and model["oversize"] == 1.2 and model["qmax_frac"] == 0.3, "the model file names the model, buses, curve and constants")
        ok(np.abs(s / truth["s_true"] - 1.0).max() < 0.15, "fitted coefficients within 15 %% of the plant's (%s)" % np.round(s, 4))
        ok(s[buses.index("17")] > s[buses.index("2")] * 1.1, "the bus with the larger reactive sensitivity is found")
        ok(model["fit"]["minutes"] == 4 * (D1 - D0) and [r["label"] for r in model["fit"]["runs"]] == list(V.FIT_LABELS)
           and model["fit"]["reference"]["name"] == G.C1_RUN, "fitted on the four C4 runs against C1, all minutes")
        ok(all(r["results_sha256"] == G._sha_file(os.path.join(res, r["name"] + "_results.csv")) for r in model["fit"]["runs"])
           and model["fit"]["engine_sha256"] == G._sha_file(eng) and model["fit"]["config_sha256"] == G._sha_file(cfg)
           and model["fit"]["matrix_sha256"] == G._sha_file(K["path"]), "the model file carries the hashes of what it was fitted on")
        ok("C4R" not in json.dumps(model["fit"]) and "C4R" not in text and model["fit"]["network_sha256"] == NET_SHA,
           "the fit names no C4R run, and carries the network file's hash")
        ok(text.count("modelled against logged reactive power") == 5, "the inverter guard is printed for the five fitting runs")

        # the fit itself, recomputed here from the tables
        units, const = M.inverter_units(eng, buses)
        idx = [u["bus_index"] for u in units]

        def arrays(df):
            v = df[["v_%s" % b for b in buses]].to_numpy(float) * 250.0
            inj = np.zeros((len(df), len(K["levers"])))
            for j, lv in enumerate(K["levers"]):
                inj[:, j] = (df["bess_%s_kw" % lv[5:].lower()] if lv.startswith("bess:") else -df["ev_actual_kw"] if lv == "ev"
                             else df["resp_dr_kw"] if lv == "resp_dr" else -df[lv[:4] + "_bldg_kw"]).to_numpy(float)
            pvb = {"17": df["pv_bus17_kw"].to_numpy(float), "12": df["pv_bus12_kw"].to_numpy(float)}
            pvb["11"] = df["pv_total_kw"].to_numpy(float) - pvb["17"] - pvb["12"]
            H = []
            for u in units:
                if u["kind"] == "bess":
                    H.append(0.3 * np.sqrt(np.maximum(0.0, u["kva"] ** 2 - df[u["column"]].to_numpy(float) ** 2)))
                else:
                    g = pvb[u["bus"]] / sum(u["kvas"])
                    H.append(sum(np.where(g * k > 1.0, 0.3 * k * np.sqrt(np.maximum(0.0, 1.44 - g ** 2)), 0.0) for k in u["kvas"]))
            return v, inj, np.stack(H, 1)

        def fr(v):
            return np.where(v <= 220.0, 1.0, np.where(v < 228.0, (228.0 - v) / 8.0, np.where(v <= 240.0, 0.0,
                            np.where(v < 250.0, -(v - 240.0) / 10.0, -1.0))))
        v1, inj1, H1 = arrays(tables[0])
        q1 = (H1 * fr(v1[:, idx])).sum(1)
        num, den = np.zeros(9), 0.0
        for k in range(1, 5):
            v4, inj4, H4 = arrays(tables[k])
            dq = (H4 * fr(v4[:, idx])).sum(1) - q1
            num += ((v4 - v1 - (inj4 - inj1) @ K["K"].T) * dq[:, None]).sum(0)
            den += float(dq @ dq)
        ok(np.abs(s - num / den).max() < 1e-12, "the coefficients are the pooled least-squares slopes, recomputed here")
        e_q = (H1 * fr(v1[:, idx])).sum(1) - tables[0]["inv_q_kvar"].to_numpy(float)
        ok(np.percentile(np.abs(e_q), 95) < V.Q_GUARD_P95 and np.median(np.abs(e_q)) < V.Q_GUARD_MEDIAN,
           "the grouped PV headroom reproduces the plant's per-system reactive power within the guard")

        # ---- the gate on the faithful plant
        ok(raises(PermissionError, V.gate1c, res, eng, cfg, deposited=False, addendum3=True, model_path=mp), "Part 0 must be deposited")
        ok(raises(PermissionError, V.gate1c, res, eng, cfg, deposited=True, addendum3=False, model_path=mp),
           "the third addendum must be deposited")
        ok(raises(PermissionError, V.gate1c, res, eng, cfg, deposited=True, addendum3="yes", model_path=mp), "the flag must be True itself")
        code, det, text = gate(res, eng, cfg, mp)
        text0 = text
        ok(code == 0 and det["registered_verdict"] == "PASS" and det["missed_targets"] == [], "the faithful plant passes")
        ok(sorted(det["runs"]) == ["218", "220", "222", "224"] and all(det["runs"][t]["name"] == c4r_name(int(t)) for t in det["runs"]),
           "the four C4R runs are the ones checked")
        ok(all(det["runs"][t]["marks_met"] and det["runs"][t]["all_minutes_met"] and det["runs"][t]["active_minutes_met"]
               for t in det["runs"]), "marks met per run, on both readings")
        ok(max(v["p95_abs_v"] for t in det["runs"] for v in det["runs"][t]["matrix_alone_active_minutes"].values()) > 1.5,
           "in this plant the matrix alone misses the mark, so the reactive term is what is tested")
        ok(det["model"] == model and det["model_file_sha256"] == G._sha_file(mp) and det["release"] == "TEST"
           and det["reference"]["name"] == G.C1_RUN, "the record names the model file, the release and the reference run")
        ok(all(det["runs"][t]["results_sha256"] == G._sha_file(os.path.join(res, c4r_name(int(t)) + "_results.csv"))
               and det["runs"][t]["schedule_setting"] == 3 and det["runs"][t]["made_by"] == "TEST-A1" for t in det["runs"]),
           "the record carries each run's hash, schedule setting and release")
        json.dumps(det)
        ok("gate 1c: PASS" in text and text.count("marks met") >= 4 and "MARKS NOT MET" not in text, "printed verdict")

        # the numbers of one run, recomputed here with a damped iteration instead of the model's bisection
        k = [i for i, r in enumerate(RUNS) if r == ("C4R", 220)][0]
        vr, injr, Hr = arrays(tables[k])
        pred = (injr - inj1) @ K["K"].T
        qh = q1.copy()
        for _ in range(3000):
            vh = v1 + pred + s[None, :] * (qh - q1)[:, None]
            qh = qh + 0.05 * ((Hr * fr(vh[:, idx])).sum(1) - qh)
        err = v1 + pred + s[None, :] * (qh - q1)[:, None] - vr
        act = np.abs(pred) >= 0.25
        d220 = det["runs"]["220"]
        for j, b in enumerate(buses):
            a = np.abs(err[:, j])
            ok(abs(d220["all_minutes"][b]["median_abs_v"] - np.percentile(a, 50, method="higher")) < 1e-6
               and abs(d220["all_minutes"][b]["p95_abs_v"] - np.percentile(a, 95, method="higher")) < 1e-6
               and abs(d220["all_minutes"][b]["mean_v"] - err[:, j].mean()) < 1e-6 and d220["all_minutes"][b]["minutes"] == D1 - D0,
               "bus %s, all minutes: median, 95th percentile and mean of predicted minus observed" % b)
            aa = np.abs(err[act[:, j], j])
            ok(d220["active_minutes"][b]["minutes"] == int(act[:, j].sum())
               and abs(d220["active_minutes"][b]["p95_abs_v"] - np.percentile(aa, 95, method="higher")) < 1e-6
               and abs(d220["active_minutes"][b]["median_abs_v"] - np.percentile(aa, 50, method="higher")) < 1e-6,
               "bus %s, active minutes: a matrix change of at least 0.25 V at that bus" % b)
            ek = np.abs((v1 + pred - vr)[act[:, j], j])
            ok(abs(d220["matrix_alone_active_minutes"][b]["p95_abs_v"] - np.percentile(ek, 95, method="higher")) < 1e-9,
               "bus %s: the matrix alone, for comparison" % b)
            eq = np.abs((v1 + pred + s[j] * (tables[k]["inv_q_kvar"].to_numpy(float) - tables[0]["inv_q_kvar"].to_numpy(float))[:, None]
                         * np.ones((1, 9)) - vr)[act[:, j], j])
            ok(abs(d220["with_logged_q_active_minutes"][b]["p95_abs_v"] - np.percentile(eq, 95, method="higher")) < 1e-9,
               "bus %s: with the logged reactive power of both runs, for comparison" % b)
        ok(abs(d220["high_side_p95_v"] - max(np.percentile(err[:, j], 95, method="higher") for j in range(9))) < 1e-6
           and abs(d220["low_side_p5_v"] - min(np.percentile(err[:, j], 5, method="lower") for j in range(9))) < 1e-6,
           "the two sides of the signed error, worst bus")
        qe = qh - tables[k]["inv_q_kvar"].to_numpy(float)
        ok(abs(d220["q_err_kvar"]["p95_abs"] - np.percentile(np.abs(qe), 95, method="higher")) < 1e-4
           and abs(d220["q_mean_kvar"]["run_predicted"] - qh.mean()) < 1e-5
           and abs(d220["q_mean_kvar"]["run_logged"] - tables[k]["inv_q_kvar"].mean()) < 1e-9, "predicted against logged reactive power")
        reg = np.where(v1 <= 220.0, 0, np.where(v1 < 228.0, 1, 2))
        labs = list(d220["by_regime_active"])
        ok(labs == ["C1 at or below 220 V", "C1 between 220 and 228 V", "C1 at 228 V or above"], "regimes named by the curve in force")
        for r_, lab in enumerate(labs):
            m = act & (reg == r_)
            got = d220["by_regime_active"][lab]
            ok(got["bus_minutes"] == int(m.sum()) and (not m.any() or (abs(got["mean_v"] - err[m].mean()) < 1e-6 and abs(
                got["p95_abs_v"] - np.percentile(np.abs(err[m]), 95, method="higher")) < 1e-6)), "by regime of the C1 voltage: " + lab)
        sat = (vr[:, sorted(set(idx))] <= 220.0).all(axis=1).mean()
        ok(abs(d220["saturated_share"] - sat) < 1e-12, "share of minutes with every inverter bus at or below V1")
        ok(sum(v["bus_minutes"] for v in d220["by_regime_active"].values()) == int(act.sum()), "the regimes cover the active minutes")
        ok(d220["by_regime_active"][labs[0]]["bus_minutes"] > 500 and d220["by_regime_active"][labs[1]]["bus_minutes"] > 5000,
           "the plant visits the saturated range and the regulating range")

        # ---- a plant the model does not describe: a shift of bus 17 in two of the C4R runs
        bad = os.path.join(tmp, "bad")
        clone(res, bad)
        for t in (220, 224):
            df = mem[c4r_name(t)].copy()
            df["v_17"] = df["v_17"] + 2.0 / 250.0
            df.to_csv(fresh(os.path.join(bad, c4r_name(t) + "_results.csv")), index=False)
        ok("is not the results file named in the model file" in raises(ValueError, V.gate1c, bad, eng, cfg, deposited=True,
                                                                       addendum3=True, model_path=mp),
           "a C4R results file other than the pinned one is refused")
        code, det2, text = gate(bad, eng, cfg, mp, repin=True)
        ok(code == 1 and det2["registered_verdict"] == "FAIL" and det2["missed_targets"] == [220, 224], "a miss is a FAIL and names the targets")
        ok(det2["runs"]["218"]["marks_met"] and not det2["runs"]["220"]["marks_met"] and det2["runs"]["222"]["marks_met"],
           "marks are kept per run")
        ok("FAIL, the marks are missed at 220, 224 V" in text and text.count("MARKS NOT MET") == 2 and "above the mark" in text, "printed FAIL")
        ok(abs(det2["runs"]["220"]["all_minutes"]["17"]["mean_v"] - (det["runs"]["220"]["all_minutes"]["17"]["mean_v"] - 2.0)) < 1e-9,
           "the error is predicted minus observed: a higher observed voltage lowers it")

        # a miss on active minutes alone, and a miss of the median alone
        only = os.path.join(tmp, "only")
        clone(res, only)
        p = fresh(os.path.join(only, c4r_name(218) + "_results.csv"))
        df = mem[c4r_name(218)].copy()
        vr8, inj8, _ = arrays(df)
        a8 = np.flatnonzero(np.abs((inj8 - inj1) @ K["K"].T)[:, buses.index("4")] >= 0.25)
        sel = a8[:int(0.045 * len(df))]                                   # under 5 % of all minutes, over 5 % of the active ones
        ok(len(sel) > 0.06 * len(a8) and len(sel) < 0.05 * len(df), "the shifted minutes: %d of %d active" % (len(sel), len(a8)))
        df.loc[df.index[sel], "v_4"] = df["v_4"].to_numpy()[sel] + 2.5 / 250.0
        df.to_csv(p, index=False)
        code, det3, _ = gate(only, eng, cfg, mp, repin=True)
        ok(code == 1 and det3["missed_targets"] == [218] and det3["runs"]["218"]["all_minutes_met"]
           and not det3["runs"]["218"]["active_minutes_met"], "a miss on active minutes alone fails the run")
        # a miss on all minutes alone: an error in the minutes that are not active
        rest = os.path.join(tmp, "rest")
        clone(res, rest)
        df = mem[c4r_name(218)].copy()
        quiet = np.flatnonzero(np.abs((inj8 - inj1) @ K["K"].T)[:, buses.index("4")] < 0.25)
        ok(len(quiet) > 0.08 * len(df), "the run has minutes that are not active at bus 4 (%d)" % len(quiet))
        df.loc[df.index[quiet], "v_4"] = df["v_4"].to_numpy()[quiet] + 2.5 / 250.0
        df.to_csv(fresh(os.path.join(rest, c4r_name(218) + "_results.csv")), index=False)
        code, det9, _ = gate(rest, eng, cfg, mp, repin=True)
        ok(code == 1 and det9["missed_targets"] == [218] and not det9["runs"]["218"]["all_minutes_met"]
           and det9["runs"]["218"]["active_minutes_met"], "a miss on all minutes alone fails the run")
        med = os.path.join(tmp, "med")
        clone(res, med)
        p = fresh(os.path.join(med, c4r_name(222) + "_results.csv"))
        df = mem[c4r_name(222)].copy()
        df["v_10"] = df["v_10"] + 0.9 / 250.0
        df.to_csv(p, index=False)
        code, det4, _ = gate(med, eng, cfg, mp, repin=True)
        ok(code == 1 and det4["missed_targets"] == [222] and det4["runs"]["222"]["all_minutes"]["10"]["median_abs_v"] > 0.5
           and det4["runs"]["222"]["all_minutes"]["10"]["p95_abs_v"] <= 1.5, "a miss of the median alone fails the run")

        # a bus with fewer than 100 active minutes has no reading on active minutes, and that is a miss
        few = os.path.join(tmp, "few")
        clone(res, few)
        df = mem[G.C1_RUN].copy()                                       # a "C4R" run that is the C1 run but for 60 minutes
        df.loc[df.index[5000:5060], "bess_central_kw"] = df["bess_central_kw"].to_numpy()[5000:5060] + 30.0
        df.to_csv(fresh(os.path.join(few, c4r_name(224) + "_results.csv")), index=False)
        code, det6, text6 = gate(few, eng, cfg, mp, repin=True)
        d6 = det6["runs"]["224"]
        ok(max(v["minutes"] for v in d6["active_minutes"].values()) == 60 and d6["all_minutes_met"]
           and all(v["p95_abs_v"] <= 1.5 and v["median_abs_v"] <= 0.5 for v in d6["active_minutes"].values()),
           "the run has 60 active minutes, all within the marks")
        ok(code == 1 and det6["missed_targets"] == [224] and not d6["active_minutes_met"] and "too few active minutes" in text6,
           "fewer than 100 active minutes at a bus is a miss on active minutes")

        # ---- what is reported beside the marks
        d220 = det["runs"]["220"]
        e0 = v1 - vr
        for j, b in enumerate(buses):
            a0 = np.abs(e0[act[:, j], j])
            ok(abs(d220["no_model_active_minutes"][b]["p95_abs_v"] - np.percentile(a0, 95, method="higher")) < 1e-9
               and abs(d220["no_model_active_minutes"][b]["median_abs_v"] - np.percentile(a0, 50, method="higher")) < 1e-9,
               "bus %s: no model at all (the reference voltage), for comparison" % b)
        ap = np.abs(pred)
        for lab, lo_, hi_ in (("0.25 to 3 V", 0.25, 3.0), ("3 to 9 V", 3.0, 9.0), ("9 V or more", 9.0, np.inf)):
            m = (ap >= lo_) & (ap < hi_)
            got = d220["by_size_of_matrix_change"][lab]
            ok(got["bus_minutes"] == int(m.sum()) and (not m.any() or abs(got["p95_abs_v"] - np.percentile(np.abs(err[m]), 95, method="higher")) < 1e-6),
               "by size of the matrix change: " + lab)
        ok(sum(v["bus_minutes"] for v in d220["by_size_of_matrix_change"].values()) == int(act.sum()), "the sizes cover the active minutes")
        ok(all(det["runs"][t]["with_logged_q_meets"] and not det["runs"][t]["matrix_alone_better_at_worst_bus"]
               and det["runs"][t]["rail_clamp_minutes"] == {"reference": 0, "run": 0}
               and det["runs"][t]["pv_curtailed_minutes"] == {"reference": None, "run": None} for t in det["runs"]),
           "faithful plant: the logged reactive power also meets the marks, M1 beats the matrix, no clamp, no curtailment column")
        ok("reading of the miss" not in text0 and "NOTE: the matrix alone" not in text0, "no reading of a miss is printed after a pass")
        ok("the matrix with the logged reactive power also misses" in text and "the linear part" in text and text.count("reading of the miss") == 2,
           "a shifted voltage is read as a miss of the linear part")
        ok(not det2["runs"]["220"]["with_logged_q_meets"], "and recorded so")
        # a run in which 80 kvar more was injected than any inverter rule gives: the logged reactive power explains it
        qw = os.path.join(tmp, "qw")
        clone(res, qw)
        df = mem[c4r_name(222)].copy()
        df["inv_q_kvar"] = df["inv_q_kvar"] + 80.0
        for j, b in enumerate(buses):
            df["v_%s" % b] = df["v_%s" % b] + s[j] * 80.0 / 250.0
        df["pv_curtail_kw"] = np.where(np.arange(len(df)) < 7, 1.0, 0.0)
        kwc, socc = "bess_aiim_kw", "bess_aiim_soc"
        sc = df[socc].to_numpy().copy()
        sc[9000:] += 0.5                                              # the state of charge moves in a minute of zero logged power
        df[socc] = sc
        df.loc[df.index[9000], kwc] = 0.0
        df.to_csv(fresh(os.path.join(qw, c4r_name(222) + "_results.csv")), index=False)
        code, det7, text7 = gate(qw, eng, cfg, mp, repin=True)
        d7 = det7["runs"]["222"]
        ok(code == 1 and det7["missed_targets"] == [222] and d7["with_logged_q_meets"] and not d7["marks_met"]
           and "meets the marks on active minutes, so the miss lies in the predicted reactive power" in text7,
           "a miss that the logged reactive power explains is read as a miss of the predicted reactive power")
        ok(d7["pv_curtailed_minutes"] == {"reference": None, "run": 7} and d7["rail_clamp_minutes"]["run"] == 1
           and abs(d7["q_err_kvar"]["mean"] - (det["runs"]["222"]["q_err_kvar"]["mean"] - 80.0)) < 0.5,
           "curtailed minutes and rail-clamp minutes of the run are counted; predicted minus logged reactive power")
        # a run that the matrix alone describes exactly
        mb = os.path.join(tmp, "mb")
        clone(res, mb)
        df = mem[c4r_name(224)].copy()
        v8, inj8, _ = arrays(df)
        exact = v1 + (inj8 - inj1) @ K["K"].T
        for j, b in enumerate(buses):
            df["v_%s" % b] = exact[:, j] / 250.0
        df.to_csv(fresh(os.path.join(mb, c4r_name(224) + "_results.csv")), index=False)
        code, det8, text8 = gate(mb, eng, cfg, mp, repin=True)
        ok(det8["runs"]["224"]["matrix_alone_better_at_worst_bus"] and "NOTE: the matrix alone" in text8
           and max(v["p95_abs_v"] for v in det8["runs"]["224"]["matrix_alone_active_minutes"].values()) < 1e-9
           and not det8["runs"]["222"]["matrix_alone_better_at_worst_bus"], "a run in which the matrix alone is better is flagged")

        # ---- not scored
        def case(what, edit, model_path=mp, cfg_text=None, eng_text=None, expect=ValueError, repin=True, rehash=True):
            """rehash: when the engine or the configuration is replaced, the runs' metadata are made to name the
            new file, as if the runs had been made with it; so the refusal tested is not the hash of the file."""
            d = os.path.join(tmp, "case")
            if os.path.isdir(d):
                shutil.rmtree(d)
            clone(res, d)
            c = _write(d, "cfg.py", cfg_text) if cfg_text else os.path.join(d, "cfg.py")
            e = _write(d, "eng.py", eng_text) if eng_text else os.path.join(d, "eng.py")
            if rehash and (cfg_text or eng_text):
                for f in [f for f in os.listdir(d) if f.endswith("_meta.json")]:
                    x = json.load(open(os.path.join(d, f)))
                    x["inputs_sha256"].update({"g2b_engine.py": G._sha_file(e), "vr_config_week.py": G._sha_file(c)})
                    json.dump(x, open(fresh(os.path.join(d, f)), "w"))
            if edit:
                edit(d)
            mfile = pinned(d, json.load(open(model_path)), os.path.join(d, "model_case.json")) if repin else model_path
            buf, msg = io.StringIO(), ""
            try:
                with contextlib.redirect_stdout(buf):
                    V.gate1c(d, e, c, deposited=True, addendum3=True, model_path=mfile)
            except expect as err:
                msg = str(err) or "raised"
            ok(msg, "not scored: " + what)
            ok("marks" not in buf.getvalue() and "median" not in buf.getvalue(), "nothing of a result is printed before the refusal: " + what)
            return msg

        def csv_edit(name, fn):
            def go(d):
                fn(mem[name].copy()).to_csv(fresh(os.path.join(d, name + "_results.csv")), index=False)
            return go

        def meta_edit(name, fn):
            def go(d):
                p_ = os.path.join(d, name + "_meta.json")
                x = json.load(open(p_))
                fn(x)
                json.dump(x, open(fresh(p_), "w"))
            return go

        def setcol(c, v, rows=slice(None)):
            def fn(x):
                x.loc[x.index[rows], c] = v
                return x
            return fn
        c4 = names[("C4", 220)]
        m2 = dict(model, s_v_per_kvar=[x * (1.0 + 1e-4) for x in model["s_v_per_kvar"]])
        mp2 = os.path.join(tmp, "m2.json")
        json.dump(m2, open(mp2, "w"))
        ok("coefficients differ" in case("frozen coefficients that are not the refit", None, model_path=mp2), "and says so")
        m3 = dict(model, curve_v=[207.0, 220.0, 240.0, 250.0])
        json.dump(m3, open(mp2, "w"))
        ok("curve_v differs" in case("a frozen curve that is not the curve in force", None, model_path=mp2), "and says so")
        m4 = json.loads(json.dumps(model))
        m4["fit"]["runs"][0]["results_sha256"] = "0" * 64
        json.dump(m4, open(mp2, "w"))
        ok("fitting set differs in runs" in case("a fitting run that is another file", None, model_path=mp2), "and says so")
        for key, val in (("engine_sha256", "0" * 64), ("config_sha256", "0" * 64), ("matrix_sha256", "0" * 64),
                         ("minutes", 4 * (D1 - D0) - 1), ("matrix", "K_other.json"), ("network_sha256", "0" * 64),
                         ("reference", {"name": G.C1_RUN, "results_sha256": "0" * 64})):
            m4 = json.loads(json.dumps(model))
            m4["fit"][key] = val
            json.dump(m4, open(mp2, "w"))
            ok("fitting set differs in " + key in case("a frozen model fitted with another " + key, None, model_path=mp2), "and says so")
        for key, val in (("oversize", 1.25), ("qmax_frac", 0.31), ("buses", buses[::-1]), ("model", "M2")):
            json.dump(dict(model, **{key: val}), open(mp2, "w"))
            case("a frozen model with another " + key, None, model_path=mp2)
        json.dump(dict(model, s_v_per_kvar=model["s_v_per_kvar"][:8]), open(mp2, "w"))
        case("a frozen model with a coefficient missing", None, model_path=mp2)
        json.dump({"model": "M0"}, open(mp2, "w"))
        case("a file that is not a model M1 file", None, model_path=mp2)
        ok("coefficients differ" in case("a fitting run whose values changed", csv_edit(c4, lambda x: x.assign(v_2=x["v_2"] + 0.5 / 250.0))),
           "a changed fitting file changes the refit")
        ok("does not reproduce the logged reactive power" in case(
            "the engine's default curve instead of the curve in force", None, cfg_text=(FAKE_CONFIG % "220.0")
            .replace("volts_to_pu(220.0)", "volts_to_pu(207.0)").replace("volts_to_pu(228.0)", "volts_to_pu(220.0)")), "and says so")
        ok("does not reproduce the logged reactive power" in case(
            "another headroom share in the engine", None, eng_text=FAKE_ENGINE.replace("VV_QMAX_FRAC = 0.30", "VV_QMAX_FRAC = 0.45")),
           "the inverter guard catches a wrong constant")
        ok("does not reproduce the logged reactive power" in case(
            "another battery rating in the engine", None, eng_text=FAKE_ENGINE.replace('"kw_rated": 400.0', '"kw_rated": 250.0')),
           "the inverter guard catches a wrong rating")
        ok("does not reproduce the logged reactive power of " + G.C1_RUN in case(
            "a C1 run whose logged reactive power is not the inverter model's", csv_edit(G.C1_RUN, lambda x: x.assign(inv_q_kvar=x["inv_q_kvar"] + 9.0))),
           "the guard is applied to the reference run")
        ok("does not reproduce the logged reactive power of " + c4 in case(
            "a fitting run whose logged reactive power is not the inverter model's", csv_edit(c4, lambda x: x.assign(inv_q_kvar=x["inv_q_kvar"] + 9.0))),
           "the guard is applied to each fitting run")
        ok("does not reproduce" in case("a fitting run whose reactive log is off in a twentieth of the minutes",
                                        csv_edit(c4, lambda x: x.assign(inv_q_kvar=x["inv_q_kvar"] + 30.0 * (np.arange(len(x)) % 14 == 0)))),
           "the 95th percentile of the guard acts on its own")
        ok("does not reproduce" in case("a fitting run whose reactive log is off by 2 kvar throughout",
                                        csv_edit(c4, lambda x: x.assign(inv_q_kvar=x["inv_q_kvar"] + 2.0))), "the median of the guard acts on its own")
        case("a configuration without the curve", None, cfg_text="def apply(cosim):\n    pass\n")
        ok("was not made with the vr_config_week.py" in case(
            "a configuration file that is not the one the runs were made with", None, rehash=False,
            cfg_text=(FAKE_CONFIG % "220.0").replace("volts_to_pu(228.0)", "volts_to_pu(227.0)")), "refused by its hash before anything is fitted")
        ok("was not made with the g2b_engine.py" in case("an engine file that is not the one the runs were made with", None, rehash=False,
                                                        eng_text=FAKE_ENGINE + "X = 1\n"), "refused by its hash")
        case("the C1 run missing", lambda d: os.remove(os.path.join(d, G.C1_RUN + "_results.csv")))
        case("a fitting run missing", lambda d: os.remove(os.path.join(d, c4 + "_meta.json")))
        case("a fitting run that is not complete", meta_edit(c4, lambda x: x.update(status="aborted")))
        case("a fitting run of another controller", meta_edit(c4, lambda x: x.update(controller="C3")))
        case("a fitting run at another PV scale", meta_edit(c4, lambda x: x.update(pv_scale=3.0)))
        ok("differs between" in case("a fitting run not paired with C1", csv_edit(c4, setcol("ev_uncontrolled_kw", 7.0, slice(5, 6)))),
           "the pairing of a fitting run is checked, not only its hash")
        case("a C1 run that is not complete", meta_edit(G.C1_RUN, lambda x: x.update(status="aborted")))
        case("a C1 run of another controller", meta_edit(G.C1_RUN, lambda x: x.update(controller="C0")))
        ok("lacks the column(s) v_13, inv_q_kvar" in case("a fitting run without two columns",
                                                         csv_edit(c4, lambda x: x.drop(columns=["v_13", "inv_q_kvar"]))), "names the missing columns")
        ok("does not reproduce" in case("a fitting run whose reactive log is off by 2 kvar in six minutes of ten",
                                        csv_edit(c4, lambda x: x.assign(inv_q_kvar=x["inv_q_kvar"] + 2.0 * (np.arange(len(x)) % 10 < 6)))),
           "the guard's first figure is the median")
        r = c4r_name(218)                                    # the first run scored, so a refusal comes early
        ok("not there complete" in case("a C4R run missing", lambda d: [os.remove(os.path.join(d, r + s_)) for s_ in ("_results.csv", "_meta.json")]),
           "and says so")
        case("a C4R run that did not complete", meta_edit(r, lambda x: x.update(status="aborted")))
        case("a C4R run with a failed twin", meta_edit(r, lambda x: x["twin_check"].update(frozen_from=100)))
        case("a C4R run of another schedule setting", meta_edit(r, lambda x: x["ch6"]["c4r"].update(setting=2)))
        case("a C4R run whose record names another arm", meta_edit(r, lambda x: x["ch6"].update(arm="C4")))
        case("a C4R run whose record names another target", meta_edit(r, lambda x: x["ch6"].update(target_v=220)))
        case("the last C4R run not paired with C1 (EV)", csv_edit(c4r_name(224), setcol("ev_uncontrolled_kw", 1.0, slice(9, 10))))
        case("the last C4R run with a missing voltage", csv_edit(c4r_name(224), setcol("v_17", np.nan, slice(9, 10))))
        case("a C4R run whose record names another window", meta_edit(r, lambda x: x["ch6"].update(window="W")))
        case("a C4R run without the schedule installed", meta_edit(r, lambda x: x["ch6"]["c4r"].update(installed=False)))
        case("a C4R run at another source", meta_edit(r, lambda x: x.update(source={"label": "9"})))
        case("a C4R run with another EV seed", meta_edit(r, lambda x: x.update(ev_seed=43)))
        ok("differs between" in case("a C4R run not paired with C1 (PV)", csv_edit(r, setcol("pv_total_kw", 1.0, slice(700, 701)))), "says so")
        case("a C4R run not paired with C1 (responsive load)", csv_edit(r, setcol("resp_base_kw", 1.0, slice(9, 10))))
        case("a C4R run lacking a minute", csv_edit(r, lambda x: x.iloc[1:]))
        case("a C4R run with a minute twice", csv_edit(r, lambda x: pd.concat([x, x.iloc[:1]])))
        for col in ("v_13", "bess_aiim_kw", "inv_q_kvar", "pv_bus12_kw", "ent1_bldg_kw", "resp_dr_kw"):
            case("a C4R run without the column " + col, csv_edit(r, lambda x, col=col: x.drop(columns=[col])))
            case("a C4R run with a missing value in " + col, csv_edit(r, setcol(col, np.nan, slice(40, 41))))
        case("a C4R run with a negative shed", csv_edit(r, setcol("resp_dr_kw", -1.0, slice(3, 4))))
        case("no selection file", lambda d: os.remove(os.path.join(d, "CH6R1_selection.json")))
        for who, nm in (("the C1 run", G.C1_RUN), ("a fitting run", c4), ("a C4R run", c4r_name(224))):
            ok("was not made with the g2b_engine.py" in case(who + " made with another engine file",
                                                            meta_edit(nm, lambda x: x["inputs_sha256"].update({"g2b_engine.py": "1" * 64}))), "says so")
            ok("was not made with the vr_config_week.py" in case(who + " made with another configuration (another curve may have been in force)",
                                                                 meta_edit(nm, lambda x: x["inputs_sha256"].update({"vr_config_week.py": "1" * 64}))), "says so")
            ok("matrix" in case(who + " that records another matrix file", meta_edit(nm, lambda x: x["k_matrix"].update(sha256="1" * 64))), "says so")
            ok("Layer 1" in case(who + " made without Layer 1", meta_edit(nm, lambda x: x.update(volt_var=False))), "says so")
            ok("network file" in case(who + " made with another network file",
                                      meta_edit(nm, lambda x: x["inputs_sha256"].update({"Innovation Campus.dss": "cd" * 32}))), "says so")
            case(who + " without a record of its input files", meta_edit(nm, lambda x: x.pop("inputs_sha256")))
            ok("does not record the hash of the network file" in case(
                who + " without a record of the network file", meta_edit(nm, lambda x: x["inputs_sha256"].pop("Innovation Campus.dss"))), "says so")
        ok("is not the results file named in the model file for 224 V" in case(
            "a C4R results file that is not the pinned file", csv_edit(c4r_name(224), setcol("v_2", 0.9, slice(3, 4))), repin=False), "says so")
        nopin = os.path.join(tmp, "nopin.json")
        json.dump({k: v for k, v in model.items() if k != "check"}, open(nopin, "w"))
        case("a model file that pins no check run", None, model_path=nopin, repin=False)
        wrongname = json.loads(json.dumps(model))
        wrongname["check"]["218"]["name"] = c4r_name(218) + "_a2"
        json.dump(wrongname, open(nopin, "w"))
        case("a model file that pins another run name", None, model_path=nopin, repin=False)

        def later_attempt(d):
            shutil.copy(os.path.join(d, r + "_results.csv"), os.path.join(d, r + "_a2_results.csv"))
        case("a later attempt beside the complete run", later_attempt)
        # files beyond the window are allowed: only the minutes of D are used
        more = os.path.join(tmp, "more")
        clone(res, more)
        for nm in (G.C1_RUN, c4r_name(224)):
            x = mem[nm]
            tail = x.iloc[:30].copy()
            tail["minute"] = np.arange(D1, D1 + 30, dtype=float)
            tail["v_2"] = 1.5
            pd.concat([tail, x]).to_csv(fresh(os.path.join(more, nm + "_results.csv")), index=False)
        m5 = json.loads(json.dumps(model))
        m5["fit"]["reference"]["results_sha256"] = G._sha_file(os.path.join(more, G.C1_RUN + "_results.csv"))
        json.dump(m5, open(mp2, "w"))
        code, det5, _ = gate(more, eng, cfg, mp2, repin=True)
        ok(code == 0 and det5["runs"]["224"]["all_minutes"] == det["runs"]["224"]["all_minutes"],
           "rows outside the fortnight, in any order, do not enter")
        ok(V.same_model(model, model) == "" and V.same_model(model, dict(model, buses=buses[::-1])) != ""
           and V.same_model(model, dict(model, qmax_frac=0.31)) != "" and V.same_model(model, dict(model, model="M2")) != "",
           "the frozen model must equal the refit in every field")
        tiny = dict(model, s_v_per_kvar=[x * (1.0 + 1e-9) for x in model["s_v_per_kvar"]])
        ok(V.same_model(model, tiny) == "", "a difference at rounding level is not a difference")
    finally:
        shutil.rmtree(tmp)


def test_release_files():
    """The frozen model of this release, and the command line."""
    m = V.load_model()
    ok(m["model"] == "M1" and m["buses"] == list(ch6_kmap.BUSES) and m["curve_v"] == list(CURVE)
       and m["oversize"] == 1.2 and m["qmax_frac"] == 0.3, "the release's model file: model, buses, curve in force, constants")
    s = np.array(m["s_v_per_kvar"])
    ok(s.shape == (9,) and (s > 0.02).all() and (s < 0.05).all(), "nine positive coefficients of the stated size")
    ok(m["fit"]["engine_sha256"] == ENGINE_SHA and m["fit"]["config_sha256"] == CONFIG_SHA
       and m["fit"]["matrix_sha256"] == G._sha_file(ch6_kmap.k_file(7, 1)), "fitted with the registered engine, configuration and matrix")
    rn = ch6_runs.reused_names()
    ok([r["label"] for r in m["fit"]["runs"]] == list(V.FIT_LABELS) and all(r["name"] in rn[r["label"]] for r in m["fit"]["runs"])
       and m["fit"]["reference"]["name"] == G.C1_RUN and m["fit"]["minutes"] == 4 * (D1 - D0),
       "fitted on the C1 run and the four C4 runs of D")
    ok("C4R" not in json.dumps(m["fit"]), "no C4R run entered the fit")
    ok(sorted(m["check"]) == ["218", "220", "222", "224"] and all(v["name"] == c4r_name(int(t)) and len(v["results_sha256"]) == 64
                                                                 for t, v in m["check"].items()), "the four check runs are pinned")
    ok(m["fit"]["network_sha256"].startswith("af6f39fb9d093305"), "the registered network file")
    import ch6_gates
    import ch6_guard
    import run_ch6
    saved = (ch6_guard.verify, sys.argv, run_ch6.INPUT_ROOT, run_ch6.load_ch5, V.MODEL_FILE)
    tmp = tempfile.mkdtemp()
    try:
        ch6_guard.verify = lambda: {"version": "TEST"}
        run_ch6.INPUT_ROOT = tmp
        for args in (["1c"], ["1c", "--part0-deposited"], ["1c", "--addendum3-deposited"],
                     ["1c", "--part0-deposited", "--addendum2-deposited"], ["1a", "--part0-deposited", "--addendum3-deposited"],
                     ["2", "--part0-deposited", "--addendum3-deposited"]):
            sys.argv = ["ch6_gates.py"] + args
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ch6_gates.main()
            ok(rc == 2 and "PASS" not in buf.getvalue() and "FAIL" not in buf.getvalue(), "command line refused: %s" % " ".join(args))
        ok("1c --part0-deposited --addendum3-deposited" in ch6_gates.__doc__, "the command is in the usage text")
        # the whole path: scored and recorded; refused and recorded
        import ch6_state
        tables, _ = plant()
        root = os.path.join(tmp, "root")
        res = os.path.join(root, "OpenDSS_CSV_Exports", "results")
        os.makedirs(res)
        names, mem, eng, cfg = world(res, tables)
        with contextlib.redirect_stdout(io.StringIO()):
            model = V.fit_model(res, eng, cfg)
        model["check"] = V.pin_check_runs(res)
        V.MODEL_FILE = os.path.join(tmp, "model.json")
        json.dump(model, open(V.MODEL_FILE, "w"))

        class _Guard:
            @staticmethod
            def input_path(name, m_):
                return {"g2b_engine.py": eng, "vr_config_week.py": cfg}[name]

            @staticmethod
            def load_manifest():
                return {}
        run_ch6.load_ch5 = lambda: (_Guard, None)
        run_ch6.INPUT_ROOT = root
        sys.argv = ["ch6_gates.py", "1c", "--part0-deposited", "--addendum3-deposited"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ch6_gates.main()
        rec = json.load(open(os.path.join(res, "CH6R1_gates.json")))
        ok(rc == 0 and len(rec) == 1 and rec[0]["gate"] == "1c" and rec[0]["result"] == "PASS" and rec[0]["detail"]["release"] == "TEST"
           and rec[0]["detail"]["model"]["check"] == model["check"] and "gate 1c: recorded in" in buf.getvalue(),
           "command line: gate 1c scored and recorded with the model and the pinned files")
        ok(ch6_state.gates_passed(res, ("7a",)) is False, "a gate 1c entry does not count for another gate")
        os.remove(os.path.join(res, c4r_name(224) + "_results.csv"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ch6_gates.main()
        rec = json.load(open(os.path.join(res, "CH6R1_gates.json")))
        ok(rc == 2 and len(rec) == 2 and rec[1]["gate"] == "1c" and rec[1]["result"] == "NOT SCORED" and "224" in rec[1]["detail"]["reason"]
           and "gate 1c: NOT SCORED" in buf.getvalue() and "the attempt is recorded" in buf.getvalue() and "marks met" not in buf.getvalue(),
           "command line: an attempt that cannot be scored is recorded with its reason, and prints no result")
        sys.argv = ["ch6_gates.py", "1c", "--part0-deposited"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ch6_gates.main()
        ok(rc == 2 and len(json.load(open(os.path.join(res, "CH6R1_gates.json")))) == 2 and "--addendum3-deposited" in buf.getvalue(),
           "without the second statement nothing is read and nothing is recorded")
    finally:
        ch6_guard.verify, sys.argv, run_ch6.INPUT_ROOT, run_ch6.load_ch5, V.MODEL_FILE = saved
        shutil.rmtree(tmp)


if __name__ == "__main__":
    test_pure()
    test_real_files()
    test_gate1c()
    test_release_files()
    print("test_ch6_vmodel: %d checks passed" % N[0])

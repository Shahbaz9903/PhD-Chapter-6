"""Tests of gates 2 and 4 (ch6_gates_logs.py) on synthetic logs. No real log is read."""
import io
import contextlib
import os
import shutil
import sys
import tempfile

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ch6_gates_logs as G
import ch6_runs
from ch6_fortnights import ALL

N = [0]
D0, D1 = ALL["D"]["start_min"], ALL["D"]["end_min"]


def ok(cond, what):
    N[0] += 1
    if not cond:
        raise AssertionError(what)


def simulate(kw, kwh, eta, soc0):
    """The engine's update_soc without rails: state of charge at the end of each minute."""
    soc = np.empty(len(kw))
    s = soc0
    for i, p in enumerate(kw):
        e = p / 60.0
        s = s - 100 * (e / eta) / kwh if p > 0 else s + 100 * (-e * eta) / kwh
        soc[i] = s
    return soc


def test_pure():
    # gate 2
    a = np.arange(10.0)
    ok(G.ev_identity({"x": a, "y": a.copy(), "z": a.copy()}) == (0.0, True), "identical series pass")
    b = a.copy(); b[7] += 1e-12
    w, p = G.ev_identity({"x": a, "y": a.copy(), "z": b})
    ok(p is False and 0 < w < 1e-11, "the smallest difference fails")
    c = a.copy(); c[3] -= 0.25
    ok(G.ev_identity({"x": a, "y": c}) == (0.25, False) and G.ev_identity({"x": c, "y": a}) == (0.25, False),
       "a difference of either sign fails")
    nan = a.copy(); nan[2] = np.nan
    inf = a.copy(); inf[2] = np.inf
    for bad in ({"x": a}, {"x": a, "y": a[:-1]}, {"x": a, "y": nan}, {"x": nan, "y": a}, {"x": inf, "y": inf}):
        try:
            G.ev_identity(bad); ok(False, "must refuse")
        except ValueError:
            ok(True, "")
    # the planner's equation
    ok(np.allclose(G.stored_change_kwh([60.0, -60.0, 0.0]), [-1 / 0.95, 0.95, 0.0]), "stored change per minute")
    ok(np.allclose(G.stored_change_kwh([60.0], 15.0), [-15 / 0.95]), "stored change per 15 minutes")
    # gate 4: a battery that follows the engine's equation at 0.95 has no error
    rng = np.random.default_rng(3)
    n = D1 - D0
    kw = np.repeat(rng.uniform(-40, 40, n // 30), 30)
    kw[np.abs(kw) < 5] = 0.0
    soc = simulate(kw, 1000.0, 0.95, 50.0)
    e = G.open_loop_errors(kw, soc, 1000.0)
    ok(len(e) == 1248 and np.max(np.abs(e)) < 1e-9, "1,248 starts, zero error for the engine's own equation")
    # constant charging with a true efficiency of 0.90: the 0.95 model overstates by 20*24*0.05 kWh a day
    kwc = np.full(n, -20.0)
    e = G.open_loop_errors(kwc, simulate(kwc, 1000.0, 0.90, 0.0), 1000.0)
    ok(np.allclose(e, 2.4) and G.p95(e) > G.PASS_PCT, "2.4 % of capacity after 24 hours: above the pass mark")
    kwc = np.full(n, -10.0)
    e = G.open_loop_errors(kwc, simulate(kwc, 1000.0, 0.90, 0.0), 1000.0)
    ok(np.allclose(e, 1.2) and G.p95(e) <= G.PASS_PCT, "1.2 %: within the pass mark")
    kwd = np.full(n, 10.0)
    e = G.open_loop_errors(kwd, simulate(kwd, 1000.0, 0.90, 500.0), 1000.0)
    ok(np.allclose(e, 100 * (240 / 0.90 - 240 / 0.95) / 1000.0), "discharge error has the right sign and size")
    # an error placed in one minute is seen only by the starts whose 24 hours contain it
    soc2 = simulate(kw, 1000.0, 0.95, 50.0); soc2[5000:] += 1.0
    e = G.open_loop_errors(kw, soc2, 1000.0)
    starts = np.arange(15, n - 1440 + 1, 15)
    inside = (starts <= 5000) & (starts + 1440 - 1 >= 5000)
    ok(np.allclose(e[inside], -1.0) and np.allclose(e[~inside], 0.0, atol=1e-9), "start and end alignment")
    # 15-minute averaging loses the loss of charging and discharging within a step
    alt = np.tile(np.r_[np.full(7, 30.0), np.full(8, -30.0)], n // 15)
    s = simulate(alt, 1000.0, 0.95, 50.0)
    e1, e15 = G.open_loop_errors(alt, s, 1000.0), G.open_loop_errors(alt, s, 1000.0, planner_steps=True)
    ok(np.max(np.abs(e1)) < 1e-9 and np.all(e15 > 0.5), "the planner-step variant shows the averaging error")
    ok(np.max(np.abs(G.open_loop_errors(kwc, simulate(kwc, 1000.0, 0.95, 0.0), 1000.0, planner_steps=True))) < 1e-9,
       "no averaging error for constant power")
    ok(G.p95(np.r_[np.zeros(95), np.full(5, -3.0)]) == 3.0 and G.p95(np.r_[np.zeros(96), np.full(4, 3.0)]) == 0.0,
       "p95 of absolute values, observed value on the high side")
    # clamp minutes: state of charge moved although the logged power is zero
    kwz = np.zeros(100); kwz[10:20] = 30.0
    sz = simulate(kwz, 1000.0, 0.95, 50.0)
    ok(G.clamp_minutes(kwz, sz) == 0, "no clamp minute in a consistent log")
    sz2 = sz.copy(); sz2[40:] -= 0.5; sz2[70:] -= 0.5
    ok(G.clamp_minutes(kwz, sz2) == 2, "two clamp minutes counted")
    for fn, args in ((G.gate2, ("x",)), (G.gate4, ("x", "y")), (G.gate2, ("x", "yes")), (G.gate4, ("x", "y", 1))):
        try:
            fn(*args); ok(False, "must refuse without deposited=True")
        except PermissionError:
            ok(True, "")
    # corridor windows
    kw3, bg3 = np.zeros(1000), np.zeros(1000)
    kw3[100:160] = 60.0; bg3[100:160] = 20.0                        # 40 kWh beyond the schedule in one hour
    kw3[500:560] = -30.0                                            # 30 kWh the other way
    w = G.beyond_schedule_windows(kw3, bg3)
    ok(len(w) == 1000 - 240 + 1 and abs(w.max() - 40.0) < 1e-9 and abs(w[400] - 30.0) < 1e-9 and w[700] == 0.0,
       "energy beyond the schedule per 4-hour window, either sign")
    kw4 = np.zeros(1000); kw4[100:130] = 60.0; kw4[130:160] = -60.0
    ok(G.beyond_schedule_windows(kw4, np.zeros(1000))[50] < 1e-9, "the window energy is net, not gross")


FAKE_ENGINE = '''
BESS_CONFIGS = [
    {"name": "BESS_A", "bus": "1", "kw_rated": 100.0, "kwh_rated": 1000.0, "eta": 0.95, "soc_init_pct": 50.0,
     "soc_min_pct": 10.0, "soc_max_pct": 95.0, "has_pv": False},
    {"name": "BESS_B", "bus": "2", "kw_rated": 100.0, "kwh_rated": 500.0, "eta": 0.95, "soc_init_pct": 50.0,
     "soc_min_pct": 10.0, "soc_max_pct": 95.0, "has_pv": True},
]
raise RuntimeError("the engine's top level must not be executed")
'''


def _run(fn, *a):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*a, deposited=True) if fn in (G.gate2, G.gate4) else fn(*a)
    return rc, buf.getvalue()


def test_files():
    tmp = tempfile.mkdtemp()
    try:
        eng = os.path.join(tmp, "g2b_engine.py")
        with open(eng, "w") as f:
            f.write(FAKE_ENGINE)
        from ch6_engine_read import battery_configs
        ok([c["kwh_rated"] for c in battery_configs(eng)] == [1000.0, 500.0], "capacities read without running the engine")
        rn = ch6_runs.reused_names()
        m = np.arange(D0 - 60, D1 + 60)                              # the files hold more than D
        rng = np.random.default_rng(5)
        ev = rng.uniform(0, 50, len(m))

        def results(name, eta_true=0.95, ev_=ev, kw_scale=1.0):
            kw = kw_scale * np.repeat(rng.uniform(-30, 30, len(m) // 30), 30)
            d = {"minute": m, "ev_uncontrolled_kw": ev_,
                 "bess_a_kw": kw, "bess_a_soc": simulate(kw, 1000.0, eta_true, 50.0),
                 "bess_b_kw": kw / 2, "bess_b_soc": simulate(kw / 2, 500.0, 0.95, 50.0)}
            pd.DataFrame(d).to_csv(os.path.join(tmp, name + "_results.csv"), index=False)
            return kw

        ok(_run(G.gate2, tmp)[0] == 2, "gate 2 is not scored without its runs")
        results(rn["C4_D_uv222"][0]); results(rn["C4_D_uv220"][0])
        ok(_run(G.gate2, tmp)[0] == 2, "gate 2 is not scored without the C1 run")
        results(G.C1_RUN)
        rc, out = _run(G.gate2, tmp)
        ok(rc == 0 and "gate 2: PASS" in out and "largest absolute difference 0 kW" in out, "gate 2 passes")
        ev2 = ev.copy(); ev2[100] += 0.5                              # minute D0 + 40, inside D
        results(rn["C4_D_uv220"][0], ev_=ev2)
        ok(_run(G.gate2, tmp)[0] == 1, "gate 2 fails on one differing minute")
        ev3 = ev.copy(); ev3[10] += 0.5                               # before D: not part of the gate
        results(rn["C4_D_uv220"][0], ev_=ev3)
        ok(_run(G.gate2, tmp)[0] == 0, "minutes outside D are not compared")
        # gate 4
        rc, out = _run(G.gate4, tmp, eng)
        ok(rc == 3 and "PASS" in out and "NOT COMPUTED" in out,
           "gate 4 meets its mark; code 3 because the half-width waits for the four side logs")
        kws = {}
        for t in ch6_runs.TARGETS:
            n = rn["C4_D_uv%d" % t][0]
            kws[t] = results(n)
            bg = kws[t].copy()
            if t == 224:
                bg[(m >= D0 + 600) & (m < D0 + 660)] -= 50.0          # one hour, 50 kWh beyond, battery A
            pd.DataFrame({"minute": m, "bess_a_bg_kw": bg, "bess_b_bg_kw": kws[t] / 2}).to_csv(
                os.path.join(tmp, n + "_ch5log.csv"), index=False)
        rc, out = _run(G.gate4, tmp, eng)
        line_a = [l for l in out.splitlines() if l.startswith("BESS_A")][-1].split()
        line_b = [l for l in out.splitlines() if l.startswith("BESS_B")][-1].split()
        ok(rc == 0 and "corridor half-width (no pass mark)" in out and float(line_b[1]) == 0.0, "half-width printed; none at B")
        # at 224 V 299 of the 19,921 windows hold the hour (1.5 %), so the per-run p95 is 0 and the pooled p95 is 0
        ok(float(line_a[1]) == 0.0 and line_a[-1] == "0.00", "a rare excursion is below the 95th percentile")
        n = rn["C4_D_uv224"][0]
        bg = kws[224].copy(); bg[(m >= D0) & ((m - D0) % 240 < 60)] -= 50.0   # every 4-hour block: always 50 kWh
        pd.DataFrame({"minute": m, "bess_a_bg_kw": bg, "bess_b_bg_kw": kws[224] / 2}).to_csv(
            os.path.join(tmp, n + "_ch5log.csv"), index=False)
        rc, out = _run(G.gate4, tmp, eng)
        line_a = [l for l in out.splitlines() if l.startswith("BESS_A")][-1].split()
        ok(abs(float(line_a[-1]) - 50.0) < 0.01 and abs(float(line_a[1]) - 50.0) < 0.01 and abs(float(line_a[2]) - 5.0) < 0.01,
           "pooled half-width in kWh and % of capacity (a quarter of the windows hold 50 kWh)")
        # pooled over the four targets: with the excursions in two of four runs, half of all windows hold 50 kWh
        n218 = rn["C4_D_uv218"][0]
        bg = kws[218].copy(); bg[(m >= D0) & ((m - D0) % 240 < 60)] -= 50.0
        pd.DataFrame({"minute": m, "bess_a_bg_kw": bg, "bess_b_bg_kw": kws[218] / 2}).to_csv(
            os.path.join(tmp, n218 + "_ch5log.csv"), index=False)
        rc, out = _run(G.gate4, tmp, eng)
        line_a = [l for l in out.splitlines() if l.startswith("BESS_A")][-1].split()
        ok(rc == 0 and line_a[-4:] == ["50.00,", "0.00,", "0.00,", "50.00"] and "pooled over %s, " % n218 in out,
           "per-target values in order; all four runs pooled")
        # the percentile is an observed value: 1 window in 10 at 100 kWh, the rest 0, read at 95 % gives 100 or 0, never between
        ok(float(np.percentile(np.r_[np.zeros(94), np.full(6, 100.0)], 95.0, method="higher")) == 100.0, "")
        # results and side log come from one run: an R16 side log alone must not be paired with R17 results
        r17, r16 = rn["C4_D_uv222"]
        os.rename(os.path.join(tmp, r17 + "_ch5log.csv"), os.path.join(tmp, r16 + "_ch5log.csv"))
        rc, out = _run(G.gate4, tmp, eng)
        ok(rc == 3 and "NOT COMPUTED" in out, "a side log of another run is not used")
        os.rename(os.path.join(tmp, r16 + "_ch5log.csv"), os.path.join(tmp, r17 + "_ch5log.csv"))
        # the R16 name is accepted when the R17 run is absent
        for s in ("_results.csv", "_ch5log.csv"):
            os.rename(os.path.join(tmp, r17 + s), os.path.join(tmp, r16 + s))
        rc, out = _run(G.gate4, tmp, eng)
        ok(rc == 0 and "gate 4: run %s," % r16 in out, "the R16 run of the same case is accepted")
        for s in ("_results.csv", "_ch5log.csv"):
            os.rename(os.path.join(tmp, r16 + s), os.path.join(tmp, r17 + s))
        # the pass mark is on the one-minute error, not on the 15-minute variant, and 2.0 % exactly passes
        alt = np.tile(np.r_[np.full(7, 90.0), np.full(8, -90.0)], len(m) // 15)
        d = {"minute": m, "ev_uncontrolled_kw": ev, "bess_a_kw": alt, "bess_a_soc": simulate(alt, 1000.0, 0.95, 50.0),
             "bess_b_kw": alt * 0, "bess_b_soc": np.full(len(m), 50.0)}
        pd.DataFrame(d).to_csv(os.path.join(tmp, r17 + "_results.csv"), index=False)
        rc, out = _run(G.gate4, tmp, eng)
        la = [l for l in out.splitlines() if l.startswith("BESS_A")][0].split()
        ok(rc == 0 and float(la[3]) < 1e-6 and float(la[5]) > G.PASS_PCT, "one-minute error decides; the 15-minute error is only shown")
        saved_p95 = G.p95
        try:
            G.p95 = lambda x: G.PASS_PCT
            ok(_run(G.gate4, tmp, eng)[0] == 0, "an error equal to the pass mark passes")
            G.p95 = lambda x: G.PASS_PCT + 1e-9
            ok(_run(G.gate4, tmp, eng)[0] == 1, "an error just above the pass mark fails")
        finally:
            G.p95 = saved_p95
        # a battery whose true efficiency is 0.80 fails the pass mark
        results(rn["C4_D_uv222"][0], eta_true=0.80, kw_scale=3.0)
        rc, out = _run(G.gate4, tmp, eng)
        ok(rc == 1 and "FAIL" in out, "gate 4 fails when the model is wrong")
        # an incomplete file is refused
        df = pd.read_csv(os.path.join(tmp, rn["C4_D_uv222"][0] + "_results.csv"))
        for broken in (df[df["minute"] != D0 + 5],
                       pd.concat([df[df["minute"] != D0 + 5], df[df["minute"] == D0 + 6]]),      # a duplicate fills the gap
                       df.assign(minute=np.where(df["minute"] == D0 + 5, D0 + 5.5, df["minute"]))):
            broken.to_csv(os.path.join(tmp, rn["C4_D_uv222"][0] + "_results.csv"), index=False)
            try:
                _run(G.gate4, tmp, eng); ok(False, "must refuse")
            except ValueError:
                ok(True, "")
        with open(eng, "w") as f:
            f.write("BESS_CONFIGS = []\n")
        try:
            _run(G.gate4, tmp, eng); ok(False, "an engine without batteries must be refused")
        except ValueError:
            ok(True, "")
        # the command line refuses to score without the author's statement
        import ch6_gates
        import ch6_guard
        import run_ch6
        saved, argv, root = ch6_guard.verify, list(sys.argv), run_ch6.INPUT_ROOT
        try:
            ch6_guard.verify = lambda *a, **k: {"version": "TEST"}
            run_ch6.INPUT_ROOT = tmp                                  # never the real results folder
            os.makedirs(os.path.join(tmp, "OpenDSS_CSV_Exports", "results"))
            sys.argv = ["ch6_gates.py", "2", "--part0-deposited"]
            rc, out = _run(ch6_gates.main)
            ok(rc == 2 and "gate 2: NOT SCORED" in out, "with the statement, the gate runs (and finds no runs here)")
            shutil.copy(os.path.join(tmp, G.C1_RUN + "_results.csv"), os.path.join(tmp, "OpenDSS_CSV_Exports", "results"))
            for nm in (rn["C4_D_uv222"][0], rn["C4_D_uv220"][0]):
                pd.DataFrame({"minute": [1.0], "ev_uncontrolled_kw": [0.0]}).to_csv(
                    os.path.join(tmp, "OpenDSS_CSV_Exports", "results", nm + "_results.csv"), index=False)
            rc, out = _run(ch6_gates.main)
            ok(rc == 2 and "NOT SCORED, the file does not hold every minute" in out, "an unusable file is not a failed gate")
            for g in ("2", "4"):
                sys.argv = ["ch6_gates.py", g]
                rc, out = _run(ch6_gates.main)
                ok(rc == 2 and "NOT SCORED" in out and "--part0-deposited" in out, "gate %s needs the statement" % g)
            sys.argv = ["ch6_gates.py", "2", "--something"]
            ok(_run(ch6_gates.main)[0] == 2, "unknown arguments are refused")
        finally:
            ch6_guard.verify, sys.argv, run_ch6.INPUT_ROOT = saved, argv, root
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    test_pure()
    test_files()
    print("test_ch6_gatelogs: %d checks passed" % N[0])

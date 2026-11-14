"""test_equivalence.py - Prove the ported front end + C2 dispatcher equals the
original conference controller (vr_controller.py) minute by minute.

Both controllers are driven with identical synthetic voltage traces (an
overvoltage week fragment, an undervoltage fragment with a direct OV->UV
switch, noise, and NaN buses) against identical stub plants using the
conference's self_consumption background rule. Every minute the test
compares: state, severity, worst bus, hvac level, EV limit, DR fraction and
each battery's command. Any difference fails the test.

Usage (from the release folder): python test_equivalence.py
The original is the registered input vr_controller.py (the controller run for
the conference paper), located and hash-verified by ch5_guard.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
ch5_guard.require(__file__, inputs=("vr_controller.py",))
from vr_frontend import FrontEndConfig, ConditioningConfig  # noqa: E402
from vr_c2 import C2Controller, LadderConfig  # noqa: E402


# ------------------------------------------------------------- stub plant
class StubBat:
    def __init__(self, name, bus, kw_rated):
        self.name, self.bus, self.kw_rated = name, bus, kw_rated
        self.cmd_kw = 0.0
        self.mode = "idle"

    def self_consumption_step(self, dt):          # deterministic stand-in
        self.cmd_kw = 0.25 * self.kw_rated * np.sin(dt)   # any fixed value
        self.mode = "self"

    def tou_step(self, minute, dt_min=1.0):      # engine signature (R2)
        raise AssertionError("equivalence test exercises self_consumption only")

    def set_voltage_discharge(self, kw):
        self.cmd_kw, self.mode = float(kw), "vdis"

    def set_voltage_charge(self, kw):
        self.cmd_kw, self.mode = -float(kw), "vchg"

    def set_idle(self):
        self.cmd_kw, self.mode = 0.0, "idle"


class StubEV:
    def __init__(self):
        self.limit = 100.0

    def set_limit(self, pct):
        self.limit = float(pct)


class StubResp:
    def __init__(self):
        self.dr = 0.0

    def set_dr(self, f):
        self.dr = float(f)


def make_cosim_stub():
    m = types.SimpleNamespace()
    m.V_LIMIT_LOWER = 216.0 / 250.0
    m.V_LIMIT_UPPER = 253.0 / 250.0
    m.V_OP_UPPER = 244.0 / 250.0
    m.V_OP_LOWER = 225.0 / 250.0
    m.PU_BASE_V_LN = 250.0
    m.PRECOOL_DR, m.NO_DR, m.STANDARD_DR, m.AGGRESSIVE_DR = -1, 0, 1, 2
    m.CAMPUS_OCC_START_H, m.CAMPUS_OCC_END_H = 8, 18
    m.T_COMFORT_HIGH, m.T_COMFORT_LOW = 26.0, 21.0
    m.TIMESTEP_MIN = 1
    return m


def install_zone_modules(sbrc_t, ent1_t):
    """The original reads zone temperature from sys.modules; emulate it."""
    for name, t in (("Simulation_function", sbrc_t),
                    ("Simulation_function_E1", ent1_t)):
        mod = types.ModuleType(name)
        mod.state = {"Zone_average": t}
        sys.modules[name] = mod


def voltage_trace(n, seed=7):
    """Synthetic worst-case week fragment in pu on the 250 V base."""
    rng = np.random.default_rng(seed)
    buses = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
    base = {b: 0.96 for b in buses}
    trace = []
    for t in range(n):
        v = dict(base)
        # daytime PV ramp -> overvoltage at 17, spreading
        h = (t % 1440) / 60.0
        pv = max(0.0, np.sin((h - 6) / 12 * np.pi)) if 6 <= h <= 18 else 0.0
        v["17"] += 0.06 * pv + 0.004 * rng.standard_normal()
        v["16"] += 0.03 * pv + 0.003 * rng.standard_normal()
        v["12"] += 0.02 * pv
        # evening burst -> undervoltage at 14 and 17
        if 22 <= h or h < 0.5:
            v["14"] -= 0.11 + 0.003 * rng.standard_normal()
            v["17"] -= 0.09
        # a sharp OV->UV switch window (direct transition path)
        if 1500 <= t < 1560:
            v["17"] = 1.01
        if 1560 <= t < 1700:
            v["14"] = 0.87
        # NaN bus occasionally
        if t % 97 == 0:
            v["4"] = float("nan")
        trace.append(v)
    return trace


def run(controller, trace, bats, ev, resp):
    out = []
    for t, v in enumerate(trace):
        r = controller(v, 0, t, bats, ev, resp)
        out.append((r["state"], round(r.get("severity", 0.0), 12),
                    r["worst_bus"], r["hvac_dr"], round(ev.limit, 9),
                    round(resp.dr, 9), tuple(round(b.cmd_kw, 9) for b in bats)))
    return out


def main():
    orig_path = ch5_guard.input_path("vr_controller.py")
    spec = importlib.util.spec_from_file_location("vr_controller_orig", orig_path)
    orig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(orig)

    install_zone_modules(23.4, 24.1)
    cos = make_cosim_stub()
    trace = voltage_trace(3 * 1440)

    def fleet():
        return [StubBat("BESS_SBRC", "17", 400), StubBat("BESS_MikeCodd", "12", 110),
                StubBat("BESS_AIIM", "10", 220), StubBat("BESS_Ent1", "14", 110)]

    # original
    o = orig.VoltageRegulationController(cos, supervisory=True)
    A = run(o, trace, fleet(), StubEV(), StubResp())

    # port, conference background rule
    zt = lambda: [23.4, 24.1]
    p = C2Controller(LadderConfig(background_rule="self_consumption"),
                     FrontEndConfig(), ConditioningConfig(), zone_temps=zt)
    B = run(p, trace, fleet(), StubEV(), StubResp())

    diffs = [(t, a, b) for t, (a, b) in enumerate(zip(A, B)) if a != b]
    states = {s for s, *_ in A}
    print(f"minutes compared: {len(A)}  | states visited by original: {sorted(states)}")
    print(f"HVAC engagements original {o.n_hvac_calls} port {p.n_hvac_calls}")
    if diffs:
        t, a, b = diffs[0]
        print(f"FIRST DIFFERENCE at minute {t}:\n  original {a}\n  port     {b}")
        print(f"EQUIVALENCE: FAIL ({len(diffs)} differing minutes)")
        return 1
    print("EQUIVALENCE: PASS - port identical to vr_controller.py at every minute")
    return 0


if __name__ == "__main__":
    sys.exit(main())

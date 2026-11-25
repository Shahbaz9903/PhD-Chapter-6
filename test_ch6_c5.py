"""Tests of the C5 run-time layer (ch6_c5.py) on a stand-in engine and adapter written here. No real engine is
imported. The stand-in plant: voltages = a daily profile + the registered matrix times the battery powers.

    python test_ch6_c5.py
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ch6_c5                  # noqa: E402
import ch6_kmap                # noqa: E402
import test_ch6_vmodel as TV   # noqa: E402

N = [0]


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def make_cosim():
    cos = types.SimpleNamespace()

    class BESSController:
        def __init__(self, name, bus, kw_rated, kwh_rated):
            self.name, self.bus, self.kw_rated, self.kwh_rated = name, bus, kw_rated, kwh_rated
            self.soc_pct, self.soc_min_pct, self.soc_max_pct, self.eta = 50.0, 10.0, 95.0, 0.95
            self._chg_resume, self._dis_resume = 90.0, 15.0
            self.sc_ramp_kw = max(1.0, 0.1 * kw_rated)
            self._prev_cmd, self._chg_lock, self._dis_lock, self.cmd_kw, self.mode = 0.0, False, False, 0.0, "IDLE"
            self._net_f = 0.0
            self.calls = 0

        def tou_step(self, minute, dt_min=1.0):           # a schedule with internal state: filter, ramp, latch
            self.calls += 1
            self._net_f += 0.3 * (np.sin(minute / 97.0) * self.kw_rated - self._net_f)
            hod = (minute % 1440) / 60.0
            target = -0.4 * self.kw_rated if hod < 6 else (0.5 * self.kw_rated if 17 <= hod < 21 else 0.1 * self._net_f)
            if self.soc_pct >= self.soc_max_pct - 0.5: self._chg_lock = True
            if self.soc_pct <= self._chg_resume: self._chg_lock = False
            if self.soc_pct <= self.soc_min_pct + 0.5: self._dis_lock = True
            if self.soc_pct >= self._dis_resume: self._dis_lock = False
            if target < 0 and self._chg_lock: target = 0.0
            if target > 0 and self._dis_lock: target = 0.0
            step = self.sc_ramp_kw * dt_min
            self.cmd_kw = self._prev_cmd + max(-step, min(step, target - self._prev_cmd))
            self._prev_cmd = self.cmd_kw
            self.mode = "TOU"

    class PVInterpolator:
        def get_all_kw(self, m):
            g = max(0.0, np.sin(((m % 1440) / 60.0 - 6.0) * np.pi / 13.0))
            return {p[0]: g * p[2] for p in TV.PVS}

    cos.BESSController = BESSController
    cos.PVInterpolator = PVInterpolator
    cos.PV_SYSTEMS = [(p[0], p[1], p[2], "x.csv") for p in TV.PVS]
    cos.BESS_CONFIGS = [{"name": b[0], "bus": b[1], "kw_rated": b[2], "kwh_rated": 455.0, "soc_min_pct": 10.0,
                         "soc_max_pct": 95.0} for b in TV.BATS]
    cos.VV_V1, cos.VV_V2, cos.VV_V3, cos.VV_V4 = (x / 250.0 for x in TV.CURVE)
    cos.TOU_PEAK_C, cos.TOU_OFFPEAK_C = 12.503, 10.403
    cos.is_tou_peak = lambda m: (((m // 1440) + 6) % 7 <= 4) and 7 <= (m % 1440) / 60.0 < 22
    return cos


def make_adapter_module():
    mod = types.SimpleNamespace()

    class Ch5Controller:
        def __init__(self):
            self.h = types.SimpleNamespace(final_v=None, dss=types.SimpleNamespace(get_total_power_kw=lambda: 900.0))

        def __call__(self, voltages, current_dr, minute, bess_list, ev, resp_mgr):
            for b in bess_list:
                b.tou_step(minute, 1.0)
            return {}

    mod.Ch5Controller = Ch5Controller
    return mod


class EV:
    actual_kw = 0.0

    def get_uncontrolled_power(self, m):
        return 100.0 if 17 * 60 <= m % 1440 < 19 * 60 else 0.0


class Resp:
    def total_curtailed_kW(self):
        return 0.0

    def total_base_kW(self):
        return 600.0


def simulate(cos, adm, days, rt=None, check=None):
    """The stand-in minute loop: PV, controller call, SoC update, voltages after the step."""
    K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    lev = list(K["levers"])
    bats = [cos.BESSController(b["name"], b["bus"], b["kw_rated"], b["kwh_rated"]) for b in cos.BESS_CONFIGS]
    cols = [lev.index("bess:" + b.name[5:]) for b in bats]
    ad = adm.Ch5Controller()
    pv = cos.PVInterpolator()
    ev, resp = EV(), Resp()
    cmds = []
    for m in range(days * 1440):
        pv.get_all_kw(m)
        if check is not None:
            check(m, rt)
        ad(None, 0.0, m, bats, ev, resp)
        p = np.array([b.cmd_kw for b in bats])
        for b in bats:
            if b.cmd_kw >= 0:
                b.soc_pct -= 100 * b.cmd_kw / 60.0 / b.eta / b.kwh_rated
            else:
                b.soc_pct += 100 * -b.cmd_kw / 60.0 * b.eta / b.kwh_rated
        hod = (m % 1440) / 60.0
        v = 225.0 - 4.0 * np.cos((hod - 15.0) * np.pi / 12.0) + K["K"][:, cols] @ p
        ad.h.final_v = {str(bb): float(x) / 250.0 for bb, x in zip(K["buses"], v)}
        cmds.append(p)
    return np.array(cmds), bats


def runtime(cos, switch_on, stop):
    tmp = tempfile.mkdtemp()
    eng = TV._write(tmp, "eng.py", TV.FAKE_ENGINE)
    cfg = {"engine_path": eng, "s": [0.0295] * 8 + [0.0351], "curve_v": list(TV.CURVE), "k_file": ch6_kmap.k_file(7, 1),
           "switch_on_min": switch_on, "target_v": 222.0, "stop_min": stop, "time_budget_s": 30.0,
           "backoffs": {"lead_edges_h": [0, 1, 4, 24, 48], "tod_edges_h": [0, 6, 12, 18, 24],
                        "beta_lo": [[1.0] * 4] * 4, "beta_hi": [[1.0] * 4] * 4}}
    rt = ch6_c5.C5Runtime(cos, cfg)
    return rt, tmp


def test_identity_before_switch_on():
    cosA, admA = make_cosim(), make_adapter_module()
    ref, batsA = simulate(cosA, admA, 2)
    cosB, admB = make_cosim(), make_adapter_module()
    rt, tmp = runtime(cosB, switch_on=10 ** 6, stop=2 * 1440)
    rec = rt.install(admB)
    got, batsB = simulate(cosB, admB, 2, rt)
    shutil.rmtree(tmp)
    ok(rec["installed"] and rt.curve_engine == TV.CURVE and rt.disabled is None, "installed; the curve in force is read and matches")
    ok(np.array_equal(ref, got), "before switch-on every battery command equals the plain run's, bit for bit")
    ok(all(a.calls == b.calls for a, b in zip(batsA, batsB)), "and the engine's schedule is called once per minute, as without C5")
    ok(np.array_equal(rt.h["p_tou"][:2880], ref), "the no-action reference equals the schedule before switch-on")
    ok(len(rt.plans) == 0 and rt.plan is None, "no plan before switch-on")


def test_planning():
    cos, adm = make_cosim(), make_adapter_module()
    rt, tmp = runtime(cos, switch_on=0, stop=3 * 1440)
    rt.install(adm)
    seen = {}
    orig = rt._replan

    def replan(t, by):                                   # the state of the history when a plan is made
        if t >= 1455:
            seen[t] = (np.isfinite(rt.h["v0"][t - 1]).all(), np.isnan(rt.h["v0"][t:]).all(), np.isnan(rt.h["v"][t:]).all(),
                       np.isnan(rt.h["p"][t:]).all())
        return orig(t, by)
    rt._replan = replan
    with contextlib.redirect_stdout(io.StringIO()):
        cmds, bats = simulate(cos, adm, 3, rt)
    shutil.rmtree(tmp)
    oks = [p for p in rt.plans if p["ok"]]
    ok(all(all(x) for x in seen.values()) and len(seen) > 100,
       "at each issue the history holds minute t - 1 and nothing from t on")
    ok(len(rt.plans) == 3 * 96 and len(oks) == 2 * 96 - 1, "a re-plan every 15 minutes; %d of %d solved" % (len(oks), len(rt.plans)))
    first_ok = min(p["t"] for p in oks)
    ok(first_ok == 1455, "the first plan is issued once a day of history and the anchor exist (minute %d)" % first_ok)
    ok(all(p["reason"] == "no forecast of the no-action voltage" for p in rt.plans if p["t"] < 1455),
       "before that the reason is recorded and the schedule falls back to TOU")
    ok(rt.n_fallback_minutes >= 1455, "fallback minutes are counted (%d)" % rt.n_fallback_minutes)
    # after a plan, the command moves toward the plan's first-step power within the ramp limit
    for p in oks[10:20]:
        t = p["t"]
        for j, b in enumerate(bats):
            target = p["p_now"][j]
            prev = cmds[t - 1, j]
            step = max(1.0, 0.1 * b.kw_rated)
            want = prev + max(-step, min(step, max(-b.kw_rated, min(b.kw_rated, target)) - prev))
            if not (b.soc_pct >= 94.5 or b.soc_pct <= 10.5):
                ok(abs(cmds[t, j] - want) < 1e-6 or abs(cmds[t, j]) < 1e-9, "minute %d, %s: ramp toward the plan" % (t, b.name))
    ok(np.isfinite(rt.h["v0"][1440:3 * 1440 - 1]).all(), "the no-action voltage is reconstructed every minute")
    s = rt.summary()
    ok(s["replans"] == len(rt.plans) and s["replans_ok"] == len(oks) and s["solve_seconds_median"] > 0, "summary")
    tmpf = tempfile.mkdtemp()
    rt.write(os.path.join(tmpf, "p.jsonl"))
    ok(sum(1 for _ in open(os.path.join(tmpf, "p.jsonl"))) == len(rt.plans), "one line per re-plan")
    shutil.rmtree(tmpf)


def test_wrong_curve():
    cos, adm = make_cosim(), make_adapter_module()
    cos.VV_V1, cos.VV_V2 = 207.0 / 250.0, 220.0 / 250.0
    rt, tmp = runtime(cos, switch_on=0, stop=1440)
    rt.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        cmds, bats = simulate(cos, adm, 1, rt)
    shutil.rmtree(tmp)
    ok(rt.disabled and "curve in force" in rt.disabled and all(not p["ok"] for p in rt.plans) and len(rt.plans) == 96,
       "a curve in force other than the model's disables the planner; every re-plan records why")


if __name__ == "__main__":
    test_identity_before_switch_on()
    test_planning()
    test_wrong_curve()
    print("test_ch6_c5: %d checks passed" % N[0])

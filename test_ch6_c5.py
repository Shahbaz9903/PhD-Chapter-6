"""Tests of the C5 run-time layer (ch6_c5.py) on a stand-in engine and adapter written here. No real engine is
imported. The stand-in plant: voltages = a daily profile + the registered matrix times the battery powers.

    python test_ch6_c5.py
"""
import contextlib
import json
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


def make_adapter_module(c4=False):
    """c4: a stand-in corrector that pushes every battery away from its schedule (discharge on even days, charge on
    odd days) within the capability the module's soc_capability gives, clips the total command to it, as the
    adapter does at injection, and applies an EV limit and a DR state through _apply."""
    mod = types.SimpleNamespace()

    def soc_capability(b, dt_min):
        h = dt_min / 60.0
        dis = max(0.0, min(b.kw_rated, (b.soc_pct - b.soc_min_pct - 1e-6) / 100.0 * b.kwh_rated * b.eta / h))
        chg = max(0.0, min(b.kw_rated, (b.soc_max_pct - b.soc_pct - 1e-6) / 100.0 * b.kwh_rated / b.eta / h))
        return dis, chg

    class Ch5Controller:
        def __init__(self):
            self.h = types.SimpleNamespace(final_v=None, dss=types.SimpleNamespace(get_total_power_kw=lambda: 900.0))
            self.decs = []

        def __call__(self, voltages, current_dr, minute, bess_list, ev, resp_mgr):
            for b in bess_list:
                b.tou_step(minute, 1.0)
            if c4:
                sign = 1.0 if (minute // 1440) % 2 == 0 else -1.0
                for b in bess_list:
                    dis, chg = mod.soc_capability(b, 1.0)          # looked up at call time, as in the adapter
                    b.cmd_kw = float(np.clip(b.cmd_kw + sign * 0.6 * b.kw_rated, -chg, dis))
                    dis, chg = mod.soc_capability(b, 1.0)
                    b.cmd_kw = float(np.clip(b.cmd_kw, -chg, dis))
                hod = (minute % 1440) / 60.0
                dec = types.SimpleNamespace(ev_limit_pct=60.0 if 18 <= hod < 18.5 else 100.0,
                                            resp_dr_frac=0.5 if 18 <= hod < 18.25 else 0.0)
                self._apply(dec, minute, bess_list, ev, resp_mgr, {})
            return {}

        def _apply(self, dec, minute, bess_list, ev, resp_mgr, bg):
            ev.set_limit(dec.ev_limit_pct)
            resp_mgr.set_dr(dec.resp_dr_frac)
            self.decs.append((minute, ev.power_limit_pct, resp_mgr.dr))
            return dec

    mod.soc_capability = soc_capability
    mod.Ch5Controller = Ch5Controller
    return mod


class EV:
    actual_kw = 0.0
    power_limit_pct = 100.0

    def set_limit(self, pct):
        self.power_limit_pct = float(np.clip(pct, 0.0, 100.0))

    def get_uncontrolled_power(self, m):
        return 100.0 if 17 * 60 <= m % 1440 < 19 * 60 else 0.0


class Resp:
    dr = 0.0

    def set_dr(self, x):
        self.dr = float(np.clip(x, 0.0, 1.0))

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
    soc = []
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
        soc.append([b.soc_pct for b in bats])
    simulate.soc = np.array(soc)
    simulate.ad = ad
    return np.array(cmds), bats


def runtime(cos, switch_on, stop, **extra):
    tmp = tempfile.mkdtemp()
    eng = TV._write(tmp, "eng.py", TV.FAKE_ENGINE)
    cfg = {"engine_path": eng, "s": [0.0295] * 8 + [0.0351], "curve_v": list(TV.CURVE), "k_file": ch6_kmap.k_file(7, 1),
           "switch_on_min": switch_on, "target_v": 222.0, "stop_min": stop, "time_budget_s": 30.0,
           "backoffs": {"lead_edges_h": [0, 1, 4, 24, 48], "tod_edges_h": [0, 6, 12, 18, 24],
                        "beta_lo": [[1.0] * 4] * 4, "beta_hi": [[1.0] * 4] * 4}}
    cfg.update(extra)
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


def test_no_plan_identity_all_interfaces():
    """With the planner never on, every interface leaves the corrector's run bit for bit as without C5."""
    cosA, admA = make_cosim(), make_adapter_module(c4=True)
    ref, _ = simulate(cosA, admA, 2)
    ref_dec = list(simulate.ad.decs)
    for itf in ("I1", "I2", "I3", "I3F"):
        cosB, admB = make_cosim(), make_adapter_module(c4=True)
        rt, tmp = runtime(cosB, switch_on=10 ** 6, stop=2 * 1440, interface=itf)
        rt.install(admB)
        got, _ = simulate(cosB, admB, 2, rt)
        shutil.rmtree(tmp)
        ok(np.array_equal(ref, got) and simulate.ad.decs == ref_dec, "%s before switch-on: commands, EV limits and DR "
           "states equal the plain run's, bit for bit" % itf)


def test_corridor():
    cos, adm = make_cosim(), make_adapter_module(c4=True)
    rt, tmp = runtime(cos, switch_on=0, stop=4 * 1440, interface="I3")
    rec = rt.install(adm)
    trace = []

    def check(m, rt_):                                    # before the controller acts at minute m
        trace.append((m, rt_.plan is not None))
    ens, caps = {}, []
    orig_cap = rt._capability

    def cap(b, dt, c):
        j = rt.bat_names.index(b.name)
        m = rt.cur_minute
        out = orig_cap(b, dt, c)
        caps.append(out)
        held = rt.plan is not None and not rt.override_now and rt.e_nom_t[j] == m
        if held:
            ens.setdefault((m, j), rt.e_nom[j])
        else:
            ens[(m, j)] = None
        return out
    rt._capability = cap
    with contextlib.redirect_stdout(io.StringIO()):
        cmds, bats = simulate(cos, adm, 4, rt, check=check)
    shutil.rmtree(tmp)
    kwh = np.array([b.kwh_rated for b in bats])
    E = simulate.soc / 100.0 * kwh[None, :]
    w = np.array(rec["corridor_half_width_kwh"])
    ok(np.allclose(w, 0.1 * 0.84 * kwh), "half-width = 10 %% of the usable energy (%s kWh)" % np.round(w, 1))
    held = [(m, j, en) for (m, j), en in ens.items() if en is not None]
    ok(len(held) > 10000 and all(c[0] >= 0 and c[1] >= 0 for c in caps), "the corridor never commands: every "
       "capability it returns is at or above zero (%d battery-minutes held)" % len(held))
    bad = [(m, j) for m, j, en in held if (E[m, j] < en - w[j] - 1e-6 and cmds[m, j] > 1e-9)
           or (E[m, j] > en + w[j] + 1e-6 and cmds[m, j] < -1e-9)]
    ok(not bad, "a battery below its corridor is never discharged further, and one above it never charged further "
       "(%d exceptions)" % len(bad))
    inside = sum(1 for m, j, en in held if abs(E[m, j] - en) <= w[j] + 1e-6)
    ok(inside > 0.5 * len(held), "most held battery-minutes end inside the corridor (%d of %d)" % (inside, len(held)))
    s = rt.summary()
    ok(s["counts"]["corridor_binding_battery_minutes"] > 100, "the stand-in corrector is held by the corridor "
       "(%d battery-minutes)" % s["counts"]["corridor_binding_battery_minutes"])
    ok(abs(rt.planner.emin - (rt.emin0 + w)).max() < 1e-9 and abs(rt.planner.emax - (rt.emax0 - w)).max() < 1e-9,
       "the planner's energy limits are tightened by the half-width")
    # nominal carried across plans: a plan issued at t starts from the previous plan's nominal unless re-anchored
    oks = [p for p in rt.plans if p["ok"]]
    ok(all("reanchored" in p for p in oks), "each plan records the batteries whose nominal was reset")
    # without the corridor the same corrector leaves the band
    cos2, adm2 = make_cosim(), make_adapter_module(c4=True)
    rt2, tmp2 = runtime(cos2, switch_on=0, stop=4 * 1440, interface="I1")
    rt2.install(adm2)
    with contextlib.redirect_stdout(io.StringIO()):
        simulate(cos2, adm2, 4, rt2)
    shutil.rmtree(tmp2)
    E2 = simulate.soc / 100.0 * kwh[None, :]
    spread = np.abs(E2[1500:] - E[1500:]).max()
    ok(spread > w.max(), "under I1 the same corrector moves the batteries further than the corridor allows (%.0f kWh)"
       % spread)


def test_nominal_is_schedule():
    cos, adm = make_cosim(), make_adapter_module(c4=False)
    rt, tmp = runtime(cos, switch_on=0, stop=3 * 1440, interface="I3")
    rt.install(adm)
    gaps = []

    def check(m, rt_):
        if m > 0 and rt_.plan is not None and (rt_.e_nom_t == m - 1).all():
            gaps.append(np.abs(rt_.e_nom - simulate_soc_now(rt_)).max())
    bats_ref = {}

    def simulate_soc_now(rt_):
        return np.array([b.soc_pct / 100.0 * b.kwh_rated for b in bats_ref["b"]])
    orig = rt._battery_step

    def bstep(b, minute, dt, o):
        bats_ref.setdefault("all", {})[b.name] = b
        bats_ref["b"] = [bats_ref["all"][n] for n in rt.bat_names if n in bats_ref["all"]]
        return orig(b, minute, dt, o)
    rt._battery_step = bstep
    with contextlib.redirect_stdout(io.StringIO()):
        simulate(cos, adm, 3, rt, check=check)
    shutil.rmtree(tmp)
    ok(len(gaps) > 1000 and max(gaps) < 1e-6, "with no corrector the nominal energy equals the measured energy "
       "(%d minutes, largest gap %.2e kWh)" % (len(gaps), max(gaps) if gaps else -1))


def test_override():
    cos, adm = make_cosim(), make_adapter_module(c4=True)
    bk = {"lead_edges_h": [0, 1, 4, 24, 48], "tod_edges_h": [0, 6, 12, 18, 24],
          "beta_lo": [[9.0] * 4] * 4, "beta_hi": [[1.0] * 4] * 4}      # capped at m = 7 V: threshold 223 V
    rt, tmp = runtime(cos, switch_on=0, stop=3 * 1440, interface="I3", backoffs=bk)
    rt.install(adm)
    seen = []
    orig_cap = rt._capability

    def cap(b, dt, c):
        out = orig_cap(b, dt, c)
        if rt.override_now:
            seen.append(out == c)
        return out
    rt._capability = cap
    with contextlib.redirect_stdout(io.StringIO()):
        simulate(cos, adm, 3, rt)
    shutil.rmtree(tmp)
    n = rt.summary()["counts"]["override_minutes"]
    ok(n > 0 and len(seen) > 0 and all(seen), "in override minutes (%d) the corrector has the engine's capability" % n)
    vmin = np.nanmin(rt.h["v"], axis=1)
    ok(np.nanmin(vmin) < 223.0, "the stand-in's voltages do fall below the override threshold")


def test_floors():
    cos, adm = make_cosim(), make_adapter_module(c4=True)
    rt, tmp = runtime(cos, switch_on=0, stop=1440, interface="I2")
    rt.install(adm)
    shutil.rmtree(tmp)
    ad, ev, resp = adm.Ch5Controller(), EV(), Resp()
    rt.plan = {"t": 0, "p_now": np.zeros(len(rt.bat_names)), "ev_frac_now": 0.5, "dr_now": 0.4, "blo_now": 0.0,
               "bhi_now": 0.0}
    rt.cur_minute = 5
    dec = types.SimpleNamespace(ev_limit_pct=80.0, resp_dr_frac=0.1)
    ad._apply(dec, 5, [], ev, resp, {})
    ok(ev.power_limit_pct == 50.0 and abs(resp.dr - 0.4) < 1e-12, "a plan deeper than C4 sets the floors: EV 50 %, DR 0.4")
    dec = types.SimpleNamespace(ev_limit_pct=30.0, resp_dr_frac=0.7)
    ad._apply(dec, 6, [], ev, resp, {})
    ok(ev.power_limit_pct == 30.0 and abs(resp.dr - 0.7) < 1e-12, "C4 deeper than the plan keeps its own decision")
    rt.plan = None
    dec = types.SimpleNamespace(ev_limit_pct=90.0, resp_dr_frac=0.0)
    ad._apply(dec, 7, [], ev, resp, {})
    ok(ev.power_limit_pct == 90.0 and resp.dr == 0.0, "with no plan C4's decision stands")
    ok(rt.n["ev_floor_minutes"] == 1 and rt.n["dr_floor_minutes"] == 1 and abs(rt.e_floor["dr_kwh"] - 0.3 * 0.3 * 600 / 60) < 1e-9,
       "floor minutes and the energy the floors added are counted")
    # a whole run with I2 and I3F solves and records the plan's EV and shed of the current step
    for itf in ("I2", "I3F"):
        cos2, adm2 = make_cosim(), make_adapter_module(c4=True)
        rt2, tmp2 = runtime(cos2, switch_on=0, stop=2 * 1440 + 60, interface=itf, target_v=226.0)
        rt2.install(adm2)
        with contextlib.redirect_stdout(io.StringIO()):
            simulate(cos2, adm2, 2, rt2)
        shutil.rmtree(tmp2)
        oks = [p for p in rt2.plans if p["ok"]]
        ok(len(oks) > 50 and all(0.0 <= p["ev_frac_now"] <= 0.8 and 0.0 <= p["dr_now"] <= 1.0 for p in oks),
           "%s: %d plans, each with the current step's EV fraction and DR state in range" % (itf, len(oks)))


def test_reference():
    for refn in ("idle", "tou"):
        cos, adm = make_cosim(), make_adapter_module(c4=True)
        rt, tmp = runtime(cos, switch_on=0, stop=1440, reference=refn)
        rec = rt.install(adm)
        with contextlib.redirect_stdout(io.StringIO()):
            simulate(cos, adm, 1, rt)
        shutil.rmtree(tmp)
        pr, pt = rt.h["p_ref"][:1440], rt.h["p_tou"][:1440]
        want = np.zeros_like(pt) if refn == "idle" else pt
        ok(rec["reference"] == refn and np.isfinite(pr).all() and np.array_equal(pr, want),
           "reference %s: the no-action battery power is %s" % (refn, "zero" if refn == "idle" else "the TOU schedule"))
    try:
        runtime(make_cosim(), 0, 1440, reference="other"); ok(False, "an unknown reference is refused")
    except ValueError:
        ok(True, "")


def test_bad_interface():
    cos = make_cosim()
    try:
        runtime(cos, 0, 1440, interface="I4")
    except ValueError:
        ok(True, "an unknown interface is refused")
    else:
        ok(False, "an unknown interface is refused")


def test_failure_dump():
    """dev10: a failed or stopped solve writes its inputs to fail_dir; without fail_dir nothing is written."""
    cos = make_cosim()
    out_dir = tempfile.mkdtemp()
    rt, tmp = runtime(cos, 0, 1440, fail_dir=out_dir, fail_prefix="TEST")
    try:
        dyn = {"V0": np.full((3, 4), 221.0), "pnet": np.arange(4.0), "m": 7.0, "label": "x", "flag": True}
        out = {"ok": True, "stopped_at": "C", "stages": [("H1", 0), ("C", 1)]}
        rt._dump_failure(1234, dyn, out)
        z = np.load(os.path.join(out_dir, "TEST_fail_t1234.npz"))
        js = json.load(open(os.path.join(out_dir, "TEST_fail_t1234.json")))
        ok(np.allclose(z["V0"], 221.0) and np.allclose(z["pnet"], np.arange(4.0)) and "label" not in z.files,
           "the numeric inputs are written: %s" % z.files)
        ok(js["t"] == 1234 and js["stopped_at"] == "C" and js["scalars"]["m"] == 7.0 and "label" in js["other_keys"],
           "the stop and the scalars are written")
        ok(rt.n["failure_dumps"] == 1, "the dump is counted")
        import pickle
        pk = pickle.load(open(os.path.join(out_dir, "TEST_fail_t1234.pkl"), "rb"))
        ok(pk["t"] == 1234 and set(pk["dyn"]) == set(dyn) and pk["dyn"]["label"] == "x"
           and np.allclose(pk["dyn"]["V0"], 221.0) and "static" in pk,
           "B2 (3bt R4): a failure also writes the exact inputs, static and dynamic (.pkl)")
        rt2, tmp2 = runtime(cos, 0, 1440)
        rt2._dump_failure(5, dyn, out)
        ok(rt2.n.get("failure_dumps", 0) == 0 and sorted(os.listdir(out_dir)) == ["TEST_fail_t1234.json",
                                                                                 "TEST_fail_t1234.npz",
                                                                                 "TEST_fail_t1234.pkl"],
           "without fail_dir nothing is written")
        shutil.rmtree(tmp2)
        rt3, tmp3 = runtime(cos, 0, 1440, fail_dir=os.path.join(out_dir, "missing", "deeper"))
        with contextlib.redirect_stdout(io.StringIO()):
            rt3._dump_failure(6, dyn, out)
        ok(rt3.n.get("failure_dump_errors") == 1, "a dump that cannot be written is counted and does not stop the run")
        shutil.rmtree(tmp3)
    finally:
        shutil.rmtree(tmp)
        shutil.rmtree(out_dir)


def test_trajectories():
    """dev12: with plan_trajectories the whole horizon of every solved plan is kept and written; the commands and the
    plan records are bit for bit those of a run without it."""
    runs = {}
    for flag in (False, True):
        cos, adm = make_cosim(), make_adapter_module()
        rt, tmp = runtime(cos, switch_on=0, stop=2 * 1440, plan_trajectories=flag)
        rt.install(adm)
        with contextlib.redirect_stdout(io.StringIO()):
            cmds, bats = simulate(cos, adm, 2, rt)
        shutil.rmtree(tmp)
        runs[flag] = (cmds, rt)
    (c0, r0), (c1, r1) = runs[False], runs[True]
    ok(np.array_equal(c0, c1), "the battery commands are bit for bit the same with and without trajectories")
    strip = lambda ps: [{k: v for k, v in p.items() if "seconds" not in k} for p in ps]   # dev22: stage_seconds too
    ok(json.dumps(strip(r0.plans), default=float) == json.dumps(strip(r1.plans), default=float),
       "and so are the plan records (solve times aside)")
    oks = [p for p in r1.plans if p["ok"]]
    ok(r0.traj is None and len(r1.traj) == len(oks) > 50, "one trajectory per solved plan (%d), none without the option" % len(r1.traj))
    K_, J_ = 108, len(oks[0]["p_now"])
    good = True
    for p, tr in zip(oks, r1.traj):
        P_, E_ = np.array(tr["p"]), np.array(tr["e"])
        good &= tr["t"] == p["t"] and P_.shape == (J_, K_) and E_.shape == (J_, K_)
        good &= np.allclose(P_[:, 0], p["p_now"], atol=0.006) and np.allclose(E_[:, -1], p["e_end"], atol=0.06)
        good &= all(len(tr[k]) == K_ for k in ("cev", "r", "imp", "V0_min", "Vc_min", "Vc_bus", "sT_max", "A_T", "A_P", "price"))
        good &= abs(min(tr["V0_min"][0], 1e9) - p["V0_now_min"]) < 0.0006
        good &= abs(sum(tr["A_T"]) + sum(tr["A_P"]) - p["tiers"]["A"]) <= 1e-3 * max(1.0, abs(p["tiers"]["A"]))
    ok(good, "each trajectory: first step = p_now, last energy = e_end, K steps per series, V0 and tier A agree")
    # the plan meets its own target rows: at the bus of the lowest certified voltage the slack makes up the rest
    tgt = 216.0 + r1.m
    gap = min(min(v + st - tgt for v, st in zip(tr["Vc_min"], tr["sT_max"])) for tr in r1.traj)
    ok(gap >= -1e-4, "certified voltage plus the target slack reaches 216 + m in every step of every plan (worst %+.2e V)" % gap)
    # where every lever of the first step raises the voltage (no charging), the certified voltage is at most the matrix part
    sel = [(tr, p) for tr, p in zip(r1.traj, oks) if min(p["p_now"]) >= 0]
    ok(len(sel) > 0 and all(tr["Vc_min"][0] <= p["v_matrix_now_min"] + 1e-3 for tr, p in sel),
       "with no battery charging in the first step, the certified voltage lies at or below the matrix part, to the "
       "record's rounding of 0.001 V (%d plans)" % len(sel))
    tmpf = tempfile.mkdtemp()
    ok(r1.write_traj(os.path.join(tmpf, "t.jsonl")) and sum(1 for _ in open(os.path.join(tmpf, "t.jsonl"))) == len(r1.traj)
       and not r0.write_traj(os.path.join(tmpf, "u.jsonl")) and not os.path.exists(os.path.join(tmpf, "u.jsonl")),
       "write_traj writes one line per plan, and nothing without the option")
    ok(r1.summary()["plan_trajectories"] is True and r0.summary()["plan_trajectories"] is False, "the summary says which")
    shutil.rmtree(tmpf)


def test_hedge():
    """dev13: the hedged target tier and the plan dumps. The first plan meets the same inputs with and without the
    hedge, so its tiers A and B agree; every plan with the hedge reports AH; beta_hedge is zero for the first hour of
    steps and the back-off after it; the listed minute's inputs are written."""
    runs = {}
    for flag in (False, True):
        cos, adm = make_cosim(), make_adapter_module()
        tmpd = tempfile.mkdtemp()
        extra = dict(plan_trajectories=True, fail_dir=tmpd, fail_prefix="T")
        if flag:
            extra.update(hedge={"min_lead_h": 1.0}, dump_at=[1440 + 600])
        rt, tmp = runtime(cos, switch_on=0, stop=2 * 1440, **extra)
        rt.install(adm)
        with contextlib.redirect_stdout(io.StringIO()):
            simulate(cos, adm, 2, rt)
        runs[flag] = (rt, tmpd, sorted(os.listdir(tmpd)))
        shutil.rmtree(tmp)
    (r0, d0, f0), (r1, d1, f1) = runs[False], runs[True]
    ok0 = [p for p in r0.plans if p["ok"]]; ok1 = [p for p in r1.plans if p["ok"]]
    ok(len(ok1) == len(ok0) > 50 and all("AH" in p["tiers"] for p in ok1) and not any("AH" in p["tiers"] for p in ok0),
       "every plan reports tier AH with the hedge (%d plans), none without" % len(ok1))
    a0, a1 = ok0[0]["tiers"], ok1[0]["tiers"]
    ok(ok0[0]["t"] == ok1[0]["t"] and abs(a0["A"] - a1["A"]) <= 1e-4 and abs(a0["B"] - a1["B"]) <= 1e-3,
       "the first plan (same inputs) keeps tiers A and B with the hedge (%s against %s)" % (a1, a0))
    good = True
    for tr, p in zip(r1.traj, ok1):
        bh = np.array(tr["beta_hedge"])
        good &= (bh[:4] == 0).all() and np.allclose(bh[4:], 1.0) and abs(sum(tr["A_H"]) - p["tiers"]["AH"]) <= 1e-3 * max(1.0, p["tiers"]["AH"])
    ok(good, "beta_hedge is 0 in the first hour and the back-off (1 V here) after it; A_H by step sums to tier AH")
    ok(all(p["tiers"]["AH"] >= p["tiers"]["A"] - 1e-4 for p in ok1), "the hedged shortfall is never below the target shortfall")
    want = {"T_plan_t%d.npz" % (1440 + 600), "T_plan_t%d.json" % (1440 + 600)}
    ok(want <= set(f1) and not any("_plan_t" in f for f in f0) and r1.summary()["counts"].get("plan_dumps") == 1,
       "the listed minute's inputs are written (%s), nothing without the option" % sorted(want & set(f1)))
    z = np.load(os.path.join(d1, "T_plan_t%d.npz" % (1440 + 600)))
    ok("beta_hedge" in z.files and "V0" in z.files and z["V0"].shape[1] == 108, "the dump holds the planner's arrays")
    ok(r1.summary()["hedge"] == {"min_lead_h": 1.0} and r0.summary()["hedge"] is None, "the summary says which")
    for dd in (d0, d1):
        shutil.rmtree(dd)
    cos, adm = make_cosim(), make_adapter_module()
    rt2, tmp2 = runtime(cos, switch_on=0, stop=2 * 1440, offset_decay_h=2.0)
    rt2.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        simulate(cos, adm, 2, rt2)
    shutil.rmtree(tmp2)
    pl2 = [p for p in rt2.plans if p["ok"]]
    ok(len(pl2) > 0 and rt2.summary()["offset_decay_h"] == 2.0 and r1.summary()["offset_decay_h"] is None,
       "dev14: the anchor decay runs and the summary says which (%d plans)" % len(pl2))
    for bad in ({"hedge": {"min_lead_h": -1.0}}, {"hedge": {"min_lead_h": 1.0}, "voltage_rows": False}, {"offset_decay_h": -1.0}):
        try:
            runtime(make_cosim(), switch_on=0, stop=1440, **bad)
            ok(False, "should refuse %s" % bad)
        except ValueError as e:
            ok("hedge" in str(e) or "offset_decay_h" in str(e), "refused: %s" % e)


def make_gate_adapter_module():
    """A stand-in corrector for the gate (dev15): after the schedule step it reads each battery's capability through
    _observe, as the adapter's C4 path does, and from 09:00 to 12:00 commands discharge at the whole capability it read
    (otherwise the schedule, within that capability); then the SoC clip at injection uses soc_capability outside
    _observe, as the adapter does."""
    mod = make_adapter_module()

    class Ch5Controller(mod.Ch5Controller):
        def __call__(self, voltages, current_dr, minute, bess_list, ev, resp_mgr):
            for b in bess_list:
                b.tou_step(minute, 1.0)
            self.bg = {b.name: b.cmd_kw for b in bess_list}
            self.seen = self._observe(minute, bess_list)
            push = 9.0 <= (minute % 1440) / 60.0 < 12.0
            for b in bess_list:
                d_, c_ = self.seen[b.name]
                b.cmd_kw = float(d_) if push else float(np.clip(b.cmd_kw, -c_, d_))
                dis, chg = mod.soc_capability(b, 1.0)
                self.clip_cap = getattr(self, "clip_cap", {})
                self.clip_cap[b.name] = (dis, chg)
                b.cmd_kw = float(np.clip(b.cmd_kw, -chg, dis))
            return {}

        def _observe(self, minute, bess_list):
            return {b.name: mod.soc_capability(b, 1.0) for b in bess_list}

    mod.Ch5Controller = Ch5Controller
    return mod


def test_gate():
    """dev15: the effectiveness gate. Off by default; with it, the logged gain ratios equal an independent M1
    computation at the recorded operating point, a battery is gated only after n_on consecutive minutes below the
    ratio and opens at the first minute above it, C4's reading of a gated battery's discharge capability is the
    largest of its schedule command, zero and its previous command less one ramp step, and the SoC clip at injection
    keeps the engine's capability."""
    import ch6_vmodel as M
    cos, adm = make_cosim(), make_gate_adapter_module()
    rt0, tmp0 = runtime(cos, switch_on=0, stop=2 * 1440)
    rt0.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        cmd0, _ = simulate(cos, adm, 2, rt0)
    shutil.rmtree(tmp0)
    s0 = rt0.summary()
    ok(s0["gate"] is None and s0["gate_counts"] is None and rt0.write_gate(os.devnull) is False,
       "without the option there is no gate, no count and no gate file")
    ok(s0["price_gate"] is None and all("mu_e0" not in p for p in rt0.plans),
       "without the price gate there is no price gate and the plan records carry no prices")
    cos, adm = make_cosim(), make_gate_adapter_module()
    rt, tmp = runtime(cos, switch_on=0, stop=2 * 1440, gate={"ratio": 0.9, "n_on": 3})
    rt.install(adm)
    rec = {"lim": [], "obs": [], "clip": [], "pts": {}}
    J = len(rt.bat_names)

    orig_call = adm.Ch5Controller.__call__

    def call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr):
        out = orig_call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr)
        if minute >= 2:                                      # the operating point the gate read at this minute
            t1 = minute - 1
            rec["pts"][minute] = {k: np.array(rt.h[k][t1], float, copy=True) for k in ("v", "p", "p_ref", "v0", "pv_bus")}
            rec["pts"][minute].update({"ev": float(rt.h["ev_unc"][t1] - rt.h["ev_act"][t1]), "shed": float(rt.h["shed"][t1])})
        on = rt.g_on.copy()
        lim = [max(0.0, rt.sched_now[j], rt.g_prev_cmd[j] - 0.10 * b.kw_rated) if on[j] else np.nan
               for j, b in enumerate(bess_list)]
        rec["lim"].append((minute, on, np.array(lim), np.array([self_ad.seen[b.name][0] for b in bess_list]),
                           np.array([self_ad.clip_cap[b.name][0] for b in bess_list])))
        return out
    adm.Ch5Controller.__call__ = call
    with contextlib.redirect_stdout(io.StringIO()):
        cmd1, bats = simulate(cos, adm, 2, rt)
    tmpd = tempfile.mkdtemp()
    gpath = os.path.join(tmpd, "g.jsonl")
    wrote = rt.write_gate(gpath)
    log = [json.loads(l) for l in open(gpath)]
    shutil.rmtree(tmpd); shutil.rmtree(tmp)
    s1 = rt.summary()
    ok(wrote and len(log) > 1000 and s1["gate"] == {"ratio": 0.9, "n_on": 3, "step_kw": 5.0} and s1["gate_ramp_frac"] == 0.10,
       "the gate file has a line per tested minute (%d); the summary gives the settings and the ramp (0.10 without C4)" % len(log))
    # independent M1 gains at the recorded operating point, battery by battery
    worst = 0.0
    for row in log[::97]:
        pt = rec["pts"][row["t"]]
        b = rt.buses.index(row["bus"])
        ok(b == int(np.argmin(pt["v"])), "the tested bus is the lowest recorded bus (minute %d)" % row["t"])
        for j in range(J):
            def vm(pj):
                pp = pt["p"].copy(); pp[j] = pj
                w = rt._w((pp - pt["p_ref"])[None, :], np.array([pt["ev"]]), np.array([pt["shed"]]))
                H = rt._headroom(pp[None, :], pt["pv_bus"][None, :]); H0 = rt._headroom(pt["p_ref"][None, :], pt["pv_bus"][None, :])
                return M.predict(pt["v0"][None, :], w, H, H0, rt.units, rt.s, rt.curve)[0][0, b]
            st = 5.0 if pt["p"][j] + 5.0 <= rt._pmax()[j] else -5.0
            gj = (vm(pt["p"][j] + st) - vm(pt["p"][j])) / st
            kj = rt.K["K"][b, rt.kb_cols[j]]
            worst = max(worst, abs(gj / kj - row["ratio"][j]))
    ok(worst < 1e-3, "the logged ratios equal M1 gains computed one battery at a time (largest difference %.1e, "
       "the log rounds to 4 decimals)" % worst)
    # hysteresis: gated at t only after n_on consecutive minutes below the ratio, open at the first minute above
    run = np.zeros(J, int); bad = 0; gated = 0
    for row in log:
        r = np.array([np.nan if x is None else x for x in row["ratio"]])
        run = np.where(r < 0.9, run + 1, 0)
        bad += int(((run >= 3) != np.array(row["on"], bool)).sum())
        gated += int(sum(row["on"]))
    ok(bad == 0 and gated > 100, "gated exactly after 3 consecutive minutes below 0.9 and open at once otherwise "
       "(%d gated battery-minutes, %d mismatches)" % (gated, bad))
    # C4's reading and the clip at injection
    bad_lim = bad_free = bad_clip = binding = 0
    for minute, on, lim, seen, clipcap in rec["lim"]:
        for j in range(J):
            if on[j]:
                bad_lim += int(seen[j] > lim[j] + 1e-9)
                binding += int(seen[j] < clipcap[j] - 1e-9)
            else:
                bad_free += int(abs(seen[j] - clipcap[j]) > 1e-9)
    ok(bad_lim == 0 and binding > 50, "a gated battery's discharge capability as C4 reads it is at most the larger of "
       "its schedule, zero and its previous command less one ramp step (%d minutes where that is below the engine's "
       "capability)" % binding)
    ok(bad_free == 0, "an open battery's capability as C4 reads it is the engine's, and the clip at injection always "
       "keeps the engine's capability (%d exceptions)" % bad_free)
    cnt = s1["gate_counts"]
    ok(sum(c["gated_minutes"] for c in cnt.values()) == gated and sum(c["closings"] for c in cnt.values()) > 0
       and sum(c["limit_binding_minutes"] for c in cnt.values()) == binding,
       "the counts agree with the log (gated minutes, closings, binding minutes)")
    ok(sum(c["exceeded_minutes"] for c in cnt.values()) == 0, "no command exceeded its limit")
    d1 = np.abs(cmd1 - cmd0).max()
    ok(d1 > 1.0, "the gate changes the stand-in's commands (largest difference %.1f kW)" % d1)
    for bad_cfg in ({"ratio": 0.0}, {"ratio": 1.0}, {"ratio": 0.2, "n_on": 0}, {"ratio": 0.2, "step_kw": 0.0}):
        try:
            runtime(make_cosim(), switch_on=0, stop=1440, gate=bad_cfg)
            ok(False, "should refuse %s" % bad_cfg)
        except ValueError as e:
            ok("gate" in str(e), "refused: %s" % e)
    rt3, tmp3 = runtime(make_cosim(), switch_on=0, stop=1440, gate={"ratio": 0.2})
    try:
        rt3.install(make_adapter_module())
        ok(False, "should refuse an adapter without _observe")
    except ValueError as e:
        ok("_observe" in str(e), "refused: %s" % e)
    shutil.rmtree(tmp3)


def test_price_gate():
    """dev16: the shadow-price gate, with the effectiveness gate also on. The plans carry prices that linprog
    reproduces; the logged values equal an independent M1 computation at the recorded operating point; the logged
    price is the plan in force's; a battery is price-gated exactly after n_on consecutive minutes with its value below
    ratio x price; C4's reading of a battery gated by either test is within the limit, and the engine's otherwise."""
    import ch6_vmodel as M
    cos, adm = make_cosim(), make_gate_adapter_module()
    rt, tmp = runtime(cos, switch_on=0, stop=2 * 1440, gate={"ratio": 0.9, "n_on": 3},
                      price_gate={"ratio": 1.0, "n_on": 3})
    rt.install(adm)
    rec = {"lim": [], "pts": {}}
    J = len(rt.bat_names)
    orig_call = adm.Ch5Controller.__call__

    def call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr):
        out = orig_call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr)
        if minute >= 2:
            t1 = minute - 1
            rec["pts"][minute] = {k: np.array(rt.h[k][t1], float, copy=True) for k in ("v", "p", "p_ref", "v0", "pv_bus")}
            rec["pts"][minute].update({"ev": float(rt.h["ev_unc"][t1] - rt.h["ev_act"][t1]), "shed": float(rt.h["shed"][t1])})
        on = rt.g_on.copy()
        lim = [max(0.0, rt.sched_now[j], rt.g_prev_cmd[j] - 0.10 * b.kw_rated) if on[j] else np.nan
               for j, b in enumerate(bess_list)]
        rec["lim"].append((minute, on, rt.ge_on.copy(), rt.gp_on.copy(), np.array(lim),
                           np.array([self_ad.seen[b.name][0] for b in bess_list]),
                           np.array([self_ad.clip_cap[b.name][0] for b in bess_list])))
        return out
    adm.Ch5Controller.__call__ = call
    with contextlib.redirect_stdout(io.StringIO()):
        cmd, bats = simulate(cos, adm, 2, rt)
    shutil.rmtree(tmp)
    log, s1 = rt.g_log, rt.summary()
    okp = [p for p in rt.plans if p.get("ok")]
    ok(s1["price_gate"] == {"ratio": 1.0, "n_on": 3, "v_need": 224.0} and len(okp) > 50
       and all(p["mu_e0"] is not None and len(p["mu_e0"]) == J and min(p["mu_e0"]) >= 0.0 for p in okp)
       and s1["prices_missing_plans"] == 0, "every solved plan carries %d prices, none negative" % J)
    ok(all(p["mu_check"]["status"] == 0 and abs(p["mu_check"]["lp_value"] - p["mu_check"]["tier_value"])
           <= 1e-6 + 1e-6 * abs(p["mu_check"]["tier_value"]) for p in okp),
       "linprog reproduces tier A in every plan")
    ok(sum(1 for p in okp if max(p["mu_e0"]) > 0) > 5, "some plans price stored energy above zero (%d)"
       % sum(1 for p in okp if max(p["mu_e0"]) > 0))
    by_t = {p["t"]: p for p in rt.plans}
    bad_mu = 0
    for row in log:
        pl = by_t.get(row["t"] - row["t"] % 15)
        want = None if pl is None or not pl.get("ok") else pl["mu_e0"]
        if want is None or row["mu"] is None or max(abs(a_ - b_) for a_, b_ in zip(row["mu"], want)) > 1e-5:
            bad_mu += 1
    ok(bad_mu == 0, "the logged price is the plan in force's (%d exceptions)" % bad_mu)
    worst = 0.0
    for row in log[::89]:
        pt = rec["pts"][row["t"]]
        need = np.flatnonzero(pt["v"] < 224.0)
        for j in range(J):
            def vm(pj):
                pp = pt["p"].copy(); pp[j] = pj
                w = rt._w((pp - pt["p_ref"])[None, :], np.array([pt["ev"]]), np.array([pt["shed"]]))
                H = rt._headroom(pp[None, :], pt["pv_bus"][None, :]); H0 = rt._headroom(pt["p_ref"][None, :], pt["pv_bus"][None, :])
                return M.predict(pt["v0"][None, :], w, H, H0, rt.units, rt.s, rt.curve)[0][0]
            st = 5.0 if pt["p"][j] + 5.0 <= rt._pmax()[j] else -5.0
            val = 0.95 * ((vm(pt["p"][j] + st) - vm(pt["p"][j]))[need] / st).sum()
            worst = max(worst, abs(val - row["value"][j]))
    ok(worst < 1e-4, "the logged values equal 0.95 times the sum of M1 gains over the buses below 224 V, computed one "
       "battery at a time (largest difference %.1e V h per kWh)" % worst)
    run = np.zeros(J, int); bad = gated = 0
    for row in log:
        mu, val = np.array(row["mu"]), np.array(row["value"])
        run = np.where((mu > 0) & (val < 1.0 * mu), run + 1, 0)
        bad += int(((run >= 3) != np.array(row["onp"], bool)).sum())
        gated += int(sum(row["onp"]))
    ok(bad <= 2 * J and gated > 50, "price-gated after 3 consecutive minutes with the value below the price and open at "
       "once (%d gated battery-minutes, %d mismatches from the log's rounding)" % (gated, bad))
    bad_lim = bad_free = bad_or = binding = 0
    for minute, on, ge, gp, lim, seen, clipcap in rec["lim"]:
        bad_or += int((on != (ge | gp)).sum())
        for j in range(J):
            if on[j]:
                bad_lim += int(seen[j] > lim[j] + 1e-9)
                binding += int(seen[j] < clipcap[j] - 1e-9)
            else:
                bad_free += int(abs(seen[j] - clipcap[j]) > 1e-9)
    ok(bad_or == 0, "a battery is gated when either test holds")
    ok(bad_lim == 0 and bad_free == 0 and binding > 50, "C4 reads the limit for a gated battery and the engine's capability "
       "otherwise; the clip at injection keeps the engine's (%d binding minutes)" % binding)
    cnt = s1["gate_counts"]
    ok(sum(c["price_gated_minutes"] for c in cnt.values()) == gated and sum(c["price_closings"] for c in cnt.values()) > 0,
       "the price counts agree with the log")
    for bad_cfg in ({"ratio": 0.0}, {"ratio": 1.0, "n_on": 0}):
        try:
            runtime(make_cosim(), switch_on=0, stop=1440, price_gate=bad_cfg)
            ok(False, "should refuse %s" % bad_cfg)
        except ValueError as e:
            ok("price_gate" in str(e), "refused: %s" % e)


if __name__ == "__main__":
    test_identity_before_switch_on()
    test_planning()
    test_wrong_curve()
    test_no_plan_identity_all_interfaces()
    test_corridor()
    test_nominal_is_schedule()
    test_override()
    test_floors()
    test_reference()
    test_bad_interface()
    test_failure_dump()
    test_trajectories()
    test_hedge()
    test_gate()
    test_price_gate()
    print("test_ch6_c5: %d checks passed" % N[0])

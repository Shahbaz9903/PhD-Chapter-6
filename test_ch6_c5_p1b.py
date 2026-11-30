"""Tests of the campaign options of ch6_c5.py added for registration Part 1b (build dev17), on the stand-in engine and
adapter of test_ch6_c5.py: the 24-hour horizon, the history record and the perfect forecast, the planner-alone arm,
telemetry age and noise, the matrix factor, and a closed-loop leakage test (gate 5). No real engine is imported.

    python test_ch6_c5_p1b.py
"""
import contextlib
import dataclasses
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
import test_ch6_c5 as T5       # noqa: E402

N = [0]


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def simulate_p(cos, adm, days, rt=None, t_star=None, dv=3.0, ev_factor=2.0, check=None):
    """test_ch6_c5.simulate with the plant perturbed from minute t_star on: every voltage dv higher and the
    uncontrolled EV demand ev_factor times larger (only minutes >= t_star change)."""
    K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    lev = list(K["levers"])
    bats = [cos.BESSController(b["name"], b["bus"], b["kw_rated"], b["kwh_rated"]) for b in cos.BESS_CONFIGS]
    cols = [lev.index("bess:" + b.name[5:]) for b in bats]
    ad = adm.Ch5Controller()
    pv = cos.PVInterpolator()

    class EVp(T5.EV):
        def get_uncontrolled_power(self, m):
            x = T5.EV.get_uncontrolled_power(self, m)
            return x * ev_factor if (t_star is not None and m >= t_star) else x
    ev, resp = EVp(), T5.Resp()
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
        if t_star is not None and m >= t_star:
            v = v + dv
        ad.h.final_v = {str(bb): float(x) / 250.0 for bb, x in zip(K["buses"], v)}
        cmds.append(p)
    simulate_p.ev = ev
    simulate_p.ad = ad
    return np.array(cmds), bats


def _plan_at(rt, t):
    p = next(x for x in rt.plans if x["t"] == t)
    return {k: v for k, v in p.items() if "seconds" not in k}


def test_leakage_closed_loop():
    """Gate 5: perturbing every input from minute t on changes no forecast and no plan issued at t."""
    t_star = 2 * 1440 + 600                                   # a re-plan minute on the third day
    runs = []
    for pert in (None, t_star):
        cos, adm = T5.make_cosim(), T5.make_adapter_module()
        rt, tmp = T5.runtime(cos, switch_on=0, stop=3 * 1440, offset_decay_h=2.0)
        rt.install(adm)
        quiet(simulate_p, cos, adm, 3, rt, t_star=pert)
        shutil.rmtree(tmp)
        runs.append(rt)
    a, b = runs
    ok(_plan_at(a, t_star)["ok"] and _plan_at(a, t_star) == _plan_at(b, t_star),
       "the plan issued at the first perturbed minute is identical, field for field")
    ok(all(_plan_at(a, p["t"]) == _plan_at(b, p["t"]) for p in a.plans if p["t"] <= t_star),
       "and so is every plan issued before it")
    later = [p["t"] for p in a.plans if t_star < p["t"] <= t_star + 60 and p["ok"]]
    ok(any(_plan_at(a, t) != _plan_at(b, t) for t in later), "the perturbation does reach the plans issued after it")


def test_horizon24():
    cos, adm = T5.make_cosim(), T5.make_adapter_module()
    rt, tmp = T5.runtime(cos, switch_on=0, stop=2 * 1440, horizon={"n_tail": 0}, offset_decay_h=2.0)
    rt.install(adm)
    quiet(T5.simulate, cos, adm, 2, rt)
    shutil.rmtree(tmp)
    oks = [p for p in rt.plans if p["ok"]]
    ok(rt.horizon_min == 1440 and len(oks) > 80, "24-hour horizon: %d plans solved" % len(oks))
    dt = np.asarray(rt._static_rec["dt"])
    ok(len(dt) == 96 and np.allclose(dt, 0.25), "96 steps of 15 minutes, no tail")
    ok(rt.summary()["horizon_min"] == 1440, "the summary states the horizon")
    try:
        T5.runtime(T5.make_cosim(), switch_on=0, stop=1440, horizon={"n_tail": 6})
        ok(False, "a tail of 6 steps must be refused")
    except ValueError:
        ok(True, "")


def test_history_and_perfect():
    cos, adm = T5.make_cosim(), T5.make_adapter_module()
    rt, tmp = T5.runtime(cos, switch_on=0, stop=3 * 1440)
    rt.install(adm)
    quiet(T5.simulate, cos, adm, 3, rt)
    path = os.path.join(tmp, "rec_c5_hist.npz")
    rt.write_hist(path)
    with np.load(path) as z:
        same = all(np.array_equal(z[k], rt.h[k], equal_nan=True) for k in ("v0", "ev_unc", "base", "pv_bus", "noact_imp"))
        buses = [str(x) for x in z["buses"]]
    ok(same and buses == rt.buses, "the history record holds the forecast inputs and the bus order")
    # a second run reads it as its perfect forecast
    cos2, adm2 = T5.make_cosim(), T5.make_adapter_module()
    rt2, tmp2 = T5.runtime(cos2, switch_on=0, stop=3 * 1440, perfect={"file": path})
    rt2.install(adm2)
    quiet(T5.simulate, cos2, adm2, 3, rt2)
    oks = [p for p in rt2.plans if p["ok"]]
    last = int(np.flatnonzero(np.isfinite(rt.h["v0"]).all(axis=1)).max())     # the record's last finite minute
    inside = [p for p in oks if p["t"] + 14 <= last]
    ok(len(inside) > 100 and all(p.get("perfect_minutes", 0) > 0 for p in inside),
       "every solved plan whose first step lies inside the record used it")
    ok(all(p.get("perfect_minutes", 0) == 0 for p in oks if p["t"] + 14 > last),
       "a plan whose first step reaches past the record takes the no-action voltage from the registered forecast")
    late = [p for p in oks if p["t"] > 3 * 1440 - 2880]
    ok(all(p["perfect_minutes"] < 108 for p in late), "steps past the record's end use the registered forecast")
    # the stepping of the record: mean on a 15-minute step, minimum and maximum on a 2-hour step
    t = 1500
    k, st, tail = rt2._steps(t)
    K_ = int(st.max()) + 1
    B = len(rt2.buses)
    V0, V0h = np.zeros((B, K_)), np.zeros((B, K_))
    z1 = np.zeros(K_)
    zp = np.zeros((K_, rt2.perfect["pv_bus"].shape[1]))
    out = rt2._perfect(k, st, tail, V0, V0h, z1, z1, zp, z1)
    rec = rt2.perfect["v0"]
    i15 = 3
    m15 = k[st == i15]
    ok(np.allclose(out[0][:, i15], rec[m15].mean(axis=0)) and np.allclose(out[1][:, i15], rec[m15].mean(axis=0)),
       "a 15-minute step takes the record's mean")
    i2 = 100
    m2 = k[st == i2]
    if np.isfinite(rec[m2]).all():
        ok(np.allclose(out[0][:, i2], rec[m2].min(axis=0)) and np.allclose(out[1][:, i2], rec[m2].max(axis=0)),
           "a 2-hour step takes the record's minimum and maximum")
    ok(np.allclose(out[2][i15], rt2.perfect["ev_unc"][m15].mean()), "EV demand from the record, mean over the step")
    bad = os.path.join(tmp, "bad.npz")
    np.savez(bad, v0=rec, ev_unc=rt.h["ev_unc"], base=rt.h["base"], pv_bus=rt.h["pv_bus"], noact_imp=rt.h["noact_imp"],
             buses=np.array(list(reversed(rt.buses))))
    try:
        T5.runtime(T5.make_cosim(), switch_on=0, stop=1440, perfect={"file": bad})
        ok(False, "a record with another bus order must be refused")
    except ValueError:
        ok(True, "")
    shutil.rmtree(tmp)
    shutil.rmtree(tmp2)


@dataclasses.dataclass
class Dec:
    bess_target_kw: dict
    ev_limit_pct: float
    resp_dr_frac: float
    sbrc_mode: int
    ent1_mode: int


def make_dec_adapter_module():
    """A stand-in corrector that decides through a dataclass and applies it in _apply, as the adapter does: battery
    targets 0.3 of rating above the schedule, an EV limit of 60 %, a demand-response state of 0.5, HVAC modes 2 and 0."""
    mod = types.SimpleNamespace(UNIT_OF={})

    def soc_capability(b, dt_min):
        return b.kw_rated, b.kw_rated

    class Ch5Controller:
        def __init__(self):
            self.h = types.SimpleNamespace(final_v=None, dss=types.SimpleNamespace(get_total_power_kw=lambda: 900.0))
            self.decs = []

        def __call__(self, voltages, current_dr, minute, bess_list, ev, resp_mgr):
            for b in bess_list:
                b.tou_step(minute, 1.0)
                mod.UNIT_OF.setdefault(b.name, b.name[5:])
            bg = {b.name: b.cmd_kw for b in bess_list}
            dec = Dec({mod.UNIT_OF[b.name]: bg[b.name] + 0.3 * b.kw_rated for b in bess_list}, 60.0, 0.5, 2, 0)
            self._apply(dec, minute, bess_list, ev, resp_mgr, bg)
            return {}

        def _apply(self, dec, minute, bess_list, ev, resp_mgr, bg):
            for b in bess_list:
                tg = dec.bess_target_kw[mod.UNIT_OF[b.name]]
                if abs(tg - bg[b.name]) > 1e-9:
                    b.cmd_kw = float(tg)
            ev.set_limit(dec.ev_limit_pct)
            resp_mgr.set_dr(dec.resp_dr_frac)
            self.decs.append((minute, dec, {b.name: b.cmd_kw for b in bess_list}, dict(bg)))
            return dec

    mod.soc_capability = soc_capability
    mod.Ch5Controller = Ch5Controller
    return mod


def test_planner_alone():
    cos, adm = T5.make_cosim(), make_dec_adapter_module()
    on = 1440
    rt, tmp = T5.runtime(cos, switch_on=on, stop=2 * 1440, planner_alone=True)
    rt.install(adm)
    quiet(T5.simulate, cos, adm, 2, rt)
    shutil.rmtree(tmp)
    decs = T5.simulate.ad.decs
    before = [d for d in decs if d[0] < on]
    after = [d for d in decs if d[0] >= on]
    ok(all(d[1].ev_limit_pct == 60.0 and d[1].sbrc_mode == 2 and all(abs(d[2][n] - d[3][n] - 0.3 * b["kw_rated"]) < 1e-9
                                                                      for n, b in zip(d[2], cos.BESS_CONFIGS))
           for d in before), "before switch-on C4's decision is applied as it decides")
    ok(all(all(abs(d[2][n] - d[3][n]) < 1e-12 for n in d[2]) and d[1].sbrc_mode == 3 and d[1].ent1_mode == 1
           for d in after), "from switch-on the batteries follow the schedule and both buildings stay in their base mode")
    pl = {p["t"]: p for p in rt.plans}
    good = True
    for m, dec, _, _ in after:
        p = pl.get(m - m % 15)
        if p is not None and p.get("ok"):
            good &= abs(dec.ev_limit_pct - 100.0 * (1.0 - p["ev_frac_now"])) < 1e-9 and abs(dec.resp_dr_frac - p["dr_now"]) < 1e-12
        else:
            good &= dec.ev_limit_pct == 100.0 and dec.resp_dr_frac == 0.0
    ok(good, "the EV limit and the demand-response state are the plan's (100 % and 0 with no plan)")
    ok(rt.n["planner_alone_minutes"] == len(after), "minutes counted")
    try:
        T5.runtime(T5.make_cosim(), switch_on=0, stop=1440, planner_alone=True, interface="I3")
        ok(False, "planner_alone with another interface must be refused")
    except ValueError:
        ok(True, "")


def test_telemetry_and_matrix():
    # age 5: the voltages recorded for t - 1 are those the plant showed at t - 5
    cos, adm = T5.make_cosim(), T5.make_adapter_module()
    rt, tmp = T5.runtime(cos, switch_on=10 ** 6, stop=1440, v_age_min=5)
    rt.install(adm)
    finals = {}
    orig_call = adm.Ch5Controller.__call__

    def call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr):
        if self_ad.h.final_v is not None:
            finals[minute - 1] = np.array([250.0 * self_ad.h.final_v[b] for b in rt.buses])
        return orig_call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr)
    adm.Ch5Controller.__call__ = call
    quiet(T5.simulate, cos, adm, 1, rt)
    shutil.rmtree(tmp)
    ok(all(np.array_equal(rt.h["v"][t], finals[t - 4]) for t in range(10, 1400)),
       "age 5: the voltages recorded for minute t - 1 are the plant's of minute t - 5")
    ok(all(np.array_equal(rt.h["v"][t], finals[t]) for t in range(0, 4)), "the newest available until five minutes have passed")
    # noise: C5's own stream, seed 2
    cosA, admA = T5.make_cosim(), T5.make_adapter_module()
    rtA, tA = T5.runtime(cosA, switch_on=10 ** 6, stop=1440)
    rtA.install(admA)
    quiet(T5.simulate, cosA, admA, 1, rtA)
    cosB, admB = T5.make_cosim(), T5.make_adapter_module()
    rtB, tB = T5.runtime(cosB, switch_on=10 ** 6, stop=1440, v_noise_sd_v=1.0, v_noise_seed=2)
    rtB.install(admB)
    quiet(T5.simulate, cosB, admB, 1, rtB)
    shutil.rmtree(tA)
    shutil.rmtree(tB)
    g = np.random.default_rng(2)
    want = np.array([g.normal(0.0, 1.0, size=len(rtA.buses)) for _ in range(1439)])
    ok(np.allclose(rtB.h["v"][:1439] - rtA.h["v"][:1439], want, atol=1e-9),
       "noise: one draw per bus and minute from default_rng(2), added to what the plant showed")
    # matrix factor
    base = ch6_kmap.load(ch6_kmap.k_file(7, 1))["K"]
    f = np.full(base.shape, 0.7)
    f[0, 0] = 1.3
    rtk, tk = T5.runtime(T5.make_cosim(), switch_on=10 ** 6, stop=1440, k_factor=f)
    shutil.rmtree(tk)
    ok(np.allclose(rtk.K["K"], base * f), "the matrix factor multiplies C5's copy element by element")
    for badf in (np.ones((2, 2)), np.full(base.shape, np.nan)):
        try:
            T5.runtime(T5.make_cosim(), switch_on=10 ** 6, stop=1440, k_factor=badf)
            ok(False, "a malformed matrix factor must be refused")
        except ValueError:
            ok(True, "")


def test_pv_scale():
    """dev18: the PV inverters' ratings follow the run's PV scale, and a scale in force that differs disables C5."""
    r1, t1 = T5.runtime(T5.make_cosim(), switch_on=10 ** 6, stop=1440)
    r9, t9 = T5.runtime(T5.make_cosim(), switch_on=10 ** 6, stop=1440, pv_scale=9.0)
    shutil.rmtree(t1)
    shutil.rmtree(t9)
    pv1 = [u["kvas"] for u in r1.units if u["kind"] == "pv"]
    pv9 = [u["kvas"] for u in r9.units if u["kind"] == "pv"]
    ok(pv1 and all(np.allclose(np.asarray(b), 9.0 * np.asarray(a)) for a, b in zip(pv1, pv9)), "PV ratings times 9")
    ok([u["kva"] for u in r1.units if u["kind"] == "bess"] == [u["kva"] for u in r9.units if u["kind"] == "bess"],
       "battery ratings unchanged")
    for scale_engine, want in ((9.0, None), (1.0, "PV scale")):
        cos, adm = T5.make_cosim(), T5.make_adapter_module()
        cos.PV_SCALE = scale_engine
        rt, tmp = T5.runtime(cos, switch_on=0, stop=1440, pv_scale=9.0)
        rt.install(adm)
        quiet(T5.simulate, cos, adm, 1, rt)
        shutil.rmtree(tmp)
        ok((rt.disabled is None) if want is None else (want in str(rt.disabled)),
           "engine scale %g against the model's 9: %s" % (scale_engine, rt.disabled))
    ok(rt.summary()["pv_scale"] == 9.0 and rt.summary()["pv_scale_engine"] == 1.0, "summary states both scales")


def test_defaults_unchanged():
    """With every dev17 option off, a run is as before: same commands and same plans as with the keys absent."""
    runs = []
    for extra in ({}, {"horizon": {"n_tail": 12}, "v_age_min": 1, "v_noise_sd_v": 0.0, "planner_alone": False}):
        cos, adm = T5.make_cosim(), T5.make_adapter_module(c4=True)
        rt, tmp = T5.runtime(cos, switch_on=0, stop=2 * 1440, **extra)
        rt.install(adm)
        cmds, _ = quiet(T5.simulate, cos, adm, 2, rt)
        shutil.rmtree(tmp)
        runs.append((cmds, [{k: v for k, v in p.items() if "seconds" not in k} for p in rt.plans]))
    ok(np.array_equal(runs[0][0], runs[1][0]) and runs[0][1] == runs[1][1], "commands and plans identical")


if __name__ == "__main__":
    test_pv_scale()
    test_defaults_unchanged()
    test_leakage_closed_loop()
    test_horizon24()
    test_history_and_perfect()
    test_planner_alone()
    test_telemetry_and_matrix()
    print("test_ch6_c5_p1b: %d checks passed" % N[0])

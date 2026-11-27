"""Tests of the DNSP envelope (ch6_envelope.py): generator, knowledge, minute hook and compliance, and the
envelope in the C5 run-time layer on the stand-in plant of test_ch6_c5.py. No real engine is imported.

    python test_ch6_envelope.py
"""
import contextlib
import copy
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
import ch6_envelope as EN      # noqa: E402

N = [0]


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def test_generator():
    for lv, level in (("flexible", 1200.0), ("tight", 950.0)):
        e = EN.load(lv)
        ok(e.level == level and e.firm == 700.0, "%s: level %.0f kW, firm 700 kW" % (lv, level))
        days = e.days
        ok(all(1 + 7 * w <= d <= 5 + 7 * w for w, d in enumerate(days)), "%s: one step-down in each week, Monday to "
           "Friday (day 0 = Sunday 1 Jan 2023)" % lv)
        ok(len(days) == 52, "%s: 52 weeks fit in the year (%d)" % (lv, len(days)))
        s, en = e.events[0]
        ok(s == days[0] * 1440 + 17 * 60 and en == days[0] * 1440 + 20 * 60, "%s: 17:00 to 20:00" % lv)
        i0 = s // 5
        want = [level, level - (level - 700) / 3, level - 2 * (level - 700) / 3, 700.0, 700.0]
        ok(np.allclose(e.imp[i0 - 1:i0 + 4], want), "%s: the ramp over three 5-minute intervals" % lv)
        ok(np.allclose(e.imp[i0 + 3:en // 5], 700.0) and e.imp[en // 5] == level, "%s: firm to 20:00, then the level" % lv)
        other = np.ones(len(e.imp), bool)
        for s_, e_ in e.events:
            other[s_ // 5:e_ // 5] = False
        ok(np.all(e.imp[other] == level) and np.all(e.exp == EN.EXPORT_NONE_KW), "%s: the level everywhere else; no export "
           "limit" % lv)
    ok(EN.stepdown_days()[:2] == [4, 9], "the two step-downs of D: Thursday 5 and Tuesday 10 January")
    reg = json.load(open(EN.ENVELOPE_FILE))
    bad = copy.deepcopy(reg["params"])
    bad["firm_kw"] = 650.0
    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "e.json")
    json.dump({"params": bad, "sha256": reg["sha256"]}, open(p, "w"))
    try:
        EN.load("flexible", p)
        ok(False, "a changed parameter is refused")
    except ValueError:
        ok(True, "")
    shutil.rmtree(tmp)


def test_known():
    e = EN.load("flexible")
    s, en = e.events[0]
    fut = np.arange(s - 120, en + 60)
    imp, _ = e.known(s - 1, fut)
    ok(np.all(imp == 1200.0), "one minute before the step-down nothing of it is known")
    imp, _ = e.known(s, fut)
    tru, _ = e.limit_at(fut)
    inside = (fut >= s) & (fut < en)
    ok(np.allclose(imp[inside], tru[inside]) and np.all(imp[~inside] == 1200.0),
       "from its first minute the step-down is known to its end, and only it")
    imp, _ = e.known(en, fut)
    ok(np.all(imp == 1200.0), "after it, the level again")


# ---------------------------------------------------------------- the minute hook on a stand-in adapter
class Bat:
    def __init__(self, name, kw, kwh, soc):
        self.name, self.kw_rated, self.kwh_rated, self.soc_pct = name, kw, kwh, soc
        self.soc_min_pct, self.soc_max_pct, self.eta = 10.0, 95.0, 0.95
        self.cmd_kw, self.mode = 0.0, "IDLE"

    @property
    def can_discharge(self):
        return self.soc_pct > self.soc_min_pct + 0.5

    @property
    def can_charge(self):
        return self.soc_pct < self.soc_max_pct - 0.5

    def set_idle(self):
        self.cmd_kw, self.mode = 0.0, "IDLE"

    def set_voltage_discharge(self, kw):
        kw = max(0.0, min(float(kw), self.kw_rated))
        self.cmd_kw, self.mode = (kw, "VLT_DISCH") if self.can_discharge else (0.0, "IDLE_SOCLO")

    def set_voltage_charge(self, kw):
        kw = max(0.0, min(float(kw), self.kw_rated))
        self.cmd_kw, self.mode = (-kw, "VLT_CHRG") if self.can_charge else (0.0, "IDLE_SOCHI")


class EVs:
    def __init__(self, unc):
        self.unc, self.power_limit_pct, self.actual_kw = unc, 100.0, unc

    def get_uncontrolled_power(self, m):
        return self.unc

    def set_limit(self, pct):
        self.power_limit_pct = float(np.clip(pct, 0.0, 100.0))


class Resp:
    def __init__(self, base):
        self.base, self.dr = base, 0.0

    def total_base_kW(self):
        return self.base

    def total_curtailed_kW(self):
        return self.dr * 0.3 * self.base

    def set_dr(self, x):
        self.dr = float(np.clip(x, 0.0, 1.0))


def adapter(grid_pre, c4_cmd):
    mod = types.SimpleNamespace()

    def soc_capability(b, dt):
        h = dt / 60.0
        dis = max(0.0, min(b.kw_rated, (b.soc_pct - b.soc_min_pct) / 100.0 * b.kwh_rated * b.eta / h))
        chg = max(0.0, min(b.kw_rated, (b.soc_max_pct - b.soc_pct) / 100.0 * b.kwh_rated / b.eta / h))
        return dis, chg

    class Ch5Controller:
        def __init__(self):
            self.h = types.SimpleNamespace(dss=types.SimpleNamespace(get_total_power_kw=lambda: grid_pre[0]))

        def __call__(self, voltages, current_dr, minute, bess_list, ev, resp_mgr):
            dec = types.SimpleNamespace(cmd=c4_cmd, ev_limit_pct=100.0, resp_dr_frac=0.0)
            self._apply(dec, minute, bess_list, ev, resp_mgr, {})
            for b in bess_list:                                    # the SoC clip at injection
                dis, chg = mod.soc_capability(b, 1.0)
                b.cmd_kw = float(np.clip(b.cmd_kw, -chg, dis))
            return {}

        def _apply(self, dec, minute, bess_list, ev, resp_mgr, bg):
            for b, c in zip(bess_list, dec.cmd):
                b.cmd_kw = c
            ev.set_limit(dec.ev_limit_pct)
            resp_mgr.set_dr(dec.resp_dr_frac)
            return dec

    mod.soc_capability = soc_capability
    mod.Ch5Controller = Ch5Controller
    return mod


def one_minute(grid, c4_cmd, socs=(60.0, 60.0), ev_unc=100.0, base=600.0, minute=None, level="flexible",
               prev=(0.0, 0.0), gains=None, margin=0.0):
    env = EN.load(level)
    m = 1440 + 600 if minute is None else minute              # Monday 2 Jan 10:00: the level in force
    g = [grid]
    adm = adapter(g, list(c4_cmd))
    hk = EN.EnvelopeHook(types.SimpleNamespace(RESP_DR_FRACTION=0.3), env, gains=gains, margin_kw=margin)
    hk.install(adm)
    bats = [Bat("BESS_A", 200.0, 400.0, socs[0]), Bat("BESS_B", 100.0, 400.0, socs[1])]
    hk.p_written = {"BESS_A": prev[0], "BESS_B": prev[1]}
    ev, rs = EVs(ev_unc), Resp(base)
    ad = adm.Ch5Controller()
    ad(None, 0.0, m, bats, ev, rs)
    g = gains or {"bess": 1.0, "ev": 1.0, "dr": 1.0}
    P = (grid - g["bess"] * sum(b.cmd_kw - p for b, p in zip(bats, prev)) + g["ev"] * (ev.unc * ev.power_limit_pct / 100 - ev_unc)
         - g["dr"] * rs.dr * 0.3 * base)
    return bats, ev, rs, hk, P


def test_hook():
    bats, ev, rs, hk, P = one_minute(1100.0, (0.0, 0.0))
    ok(all(b.cmd_kw == 0.0 for b in bats) and ev.power_limit_pct == 100.0 and rs.dr == 0.0 and hk.n["minutes_acting"] == 0,
       "below the limit nothing changes")
    bats, ev, rs, hk, P = one_minute(1350.0, (0.0, 0.0))
    ok(abs(sum(b.cmd_kw for b in bats) - 150.0) < 1e-9 and ev.power_limit_pct == 100.0 and rs.dr == 0.0 and abs(P - 1200) < 1e-9,
       "150 kW over: the batteries discharge 150 kW between them, EV and load untouched (estimate %.1f kW)" % P)
    ok(abs(bats[0].cmd_kw / bats[1].cmd_kw - 2.0) < 1e-9, "shared in proportion to each battery's room")
    bats, ev, rs, hk, P = one_minute(1350.0, (-200.0, -100.0), prev=(-200.0, -100.0))
    ok(abs(sum(b.cmd_kw for b in bats) - (-150.0)) < 1e-9 and abs(P - 1200) < 1e-9, "while charging: the charging is cut")
    bats, ev, rs, hk, P = one_minute(1600.0, (0.0, 0.0))
    ok(abs(sum(b.cmd_kw for b in bats) - 300.0) < 1e-9 and abs(ev.power_limit_pct - 20.0) < 1e-9 and abs(P - 1200) < 1e-6,
       "400 kW over: the batteries at rated (300 kW), then the EV limit to its floor (80 kW), then the load: %.1f kW" % P)
    ok(abs(rs.dr - 20.0 / 180.0) < 1e-9, "the load shed covers the last 20 kW")
    bats, ev, rs, hk, P = one_minute(2000.0, (0.0, 0.0))
    ok(hk.n["minutes_short"] == 1 and abs(hk.n["short_kwh"] * 60 - (800 - 300 - 80 - 180)) < 1e-6 and rs.dr == 1.0,
       "beyond every lever the shortfall is counted (%.1f kW)" % (hk.n["short_kwh"] * 60))
    bats, ev, rs, hk, P = one_minute(1350.0, (0.0, 0.0), socs=(10.2, 60.0))
    ok(abs(bats[1].cmd_kw - 100.0) < 1e-9 and bats[0].cmd_kw < 10.0, "a battery near its rail gives what its "
       "capability allows")
    bats, ev, rs, hk, P = one_minute(1350.0, (0.0, 0.0), prev=(50.0, 0.0))
    ok(abs(P - 1200) < 1e-9 and abs(sum(b.cmd_kw for b in bats) - 200.0) < 1e-9,
       "the estimate counts the change from last minute's battery power")
    env = EN.load("flexible")
    s, _ = env.events[0]
    bats, ev, rs, hk, P = one_minute(1000.0, (0.0, 0.0), minute=s + 20)
    ok(abs(P - 700.0) < 1e-9, "in the step-down the firm level holds")


def test_hook_gains_margin():
    """dev10: each lever's kW is its import kW divided by its gain, and the hook aims a margin below the limit."""
    G = {"bess": 0.966, "ev": 0.851, "dr": 0.78}
    bats, ev, rs, hk, P = one_minute(1350.0, (0.0, 0.0), gains=G, margin=2.0)
    ok(abs(sum(b.cmd_kw for b in bats) - 152.0 / 0.966) < 1e-9 and abs(P - 1198.0) < 1e-9 and ev.power_limit_pct == 100.0,
       "152 kW of import over the aim: %.3f kW of battery (estimate %.3f kW)" % (sum(b.cmd_kw for b in bats), P))
    bats, ev, rs, hk, P = one_minute(1600.0, (0.0, 0.0), gains=G, margin=2.0)
    left = 1600.0 - 1198.0 - 300.0 * 0.966 - 80.0 * 0.851
    ok(abs(sum(b.cmd_kw for b in bats) - 300.0) < 1e-9 and abs(ev.power_limit_pct - 20.0) < 1e-9
       and abs(rs.dr * 180.0 - left / 0.78) < 1e-9 and abs(P - 1198.0) < 1e-6,
       "batteries at rated, EV to its floor, then %.3f kW of load shed (estimate %.3f kW)" % (rs.dr * 180.0, P))
    r = hk.log[-1]
    ok(abs(r["bess_kw"] - 300.0) < 1e-9 and abs(r["ev_kw"] - 80.0) < 1e-9 and abs(r["dr_kw"] - left / 0.78) < 1e-9
       and abs(r["short"]) < 1e-9 and r["P_pre"] == 1600.0 and r["lim"] == 1200.0, "the minute's log line: %s" % r)
    tmp = tempfile.mkdtemp()
    try:
        path = os.path.join(tmp, "hook.jsonl")
        hk.write_log(path)
        lines = [json.loads(x) for x in open(path)]
        ok(len(lines) == 1 and lines[0]["t"] == r["t"] and abs(lines[0]["dr_kw"] - r["dr_kw"]) < 1e-12,
           "the log is written one line per acting minute")
    finally:
        shutil.rmtree(tmp)
    bats, ev, rs, hk, P = one_minute(1199.0, (0.0, 0.0), gains=G, margin=2.0)
    ok(abs(sum(b.cmd_kw for b in bats) - 1.0 / 0.966) < 1e-9 and hk.n["minutes_acting"] == 1,
       "inside the margin the hook acts (1 kW above the aim)")
    bats, ev, rs, hk, P = one_minute(1350.0, (0.0, 0.0))
    ok(abs(sum(b.cmd_kw for b in bats) - 150.0) < 1e-9 and hk.margin == 0.0 and (hk.gb, hk.ge, hk.gd) == (1.0, 1.0, 1.0),
       "without gains and margin the hook is the dev9 hook")
    env = EN.load("flexible")
    for bad in ({"gains": {"bess": 0.0}}, {"gains": {"ev": 2.0}}, {"margin_kw": -1.0}):
        try:
            EN.EnvelopeHook(types.SimpleNamespace(), env, **bad)
            ok(False, "refused: %s" % bad)
        except ValueError:
            ok(True, "")


def test_gains_fit():
    """ch6_import_gains.fit recovers known gains from synthetic minute data; load refuses implausible values."""
    import pandas as pd
    import ch6_import_gains as IG
    rng = np.random.default_rng(7)
    n = 5000
    df = pd.DataFrame({c: np.cumsum(rng.normal(0, 20, n)) for c in IG.LEVERS + IG.EXOGENOUS})
    df["grid_kw"] = (900.0 - 0.95 * df["bess_total_kw"] + 0.85 * df["ev_actual_kw"] - 0.78 * df["resp_dr_kw"]
                     - 0.97 * df["pv_total_kw"] + 1.02 * df["resp_base_kw"] + 0.99 * df["sbrc_bldg_kw"]
                     + 0.99 * df["ent1_bldg_kw"] + 0.0 * df["ev_uncontrolled_kw"] + np.cumsum(rng.normal(0, 0.3, n)))
    g, st = IG.fit(df)
    ok(abs(g["bess"] - 0.95) < 0.005 and abs(g["ev"] - 0.85) < 0.005 and abs(g["dr"] - 0.78) < 0.005,
       "gains recovered: %s" % g)
    ok(abs(st["resid_sd_kw"] - 0.3) < 0.03 and st["n"] == n - 1, "residual sd %.3f kW of 0.3" % st["resid_sd_kw"])
    try:
        IG.fit(df.drop(columns=["resp_dr_kw"]))
        ok(False, "a missing lever column is refused")
    except ValueError:
        ok(True, "")
    tmp = tempfile.mkdtemp()
    try:
        bad = os.path.join(tmp, "g.json")
        json.dump({"gains": {"bess": 0.97, "ev": 0.1, "dr": 0.8}}, open(bad, "w"))
        try:
            IG.load(bad)
            ok(False, "an implausible gain is refused")
        except ValueError:
            ok(True, "")
    finally:
        shutil.rmtree(tmp)
    g_, reg = IG.load()
    ok(set(g_) == {"bess", "ev", "dr"} and all(0.3 <= v <= 1.2 for v in g_.values()) and len(reg["sha256"]) == 64,
       "the registered gains load: %s" % g_)


def test_compliance():
    env = EN.load("flexible")
    s, en = env.events[0]
    m = np.arange(s - 60, en + 60)
    lim, _ = env.limit_at(m)
    g = lim - 5.0
    g[(m >= s) & (m < s + 12)] = lim[(m >= s) & (m < s + 12)] + 30.0
    c = EN.compliance(m, g, env)
    ok(c["minutes_over_import"] == 12 and abs(c["kwh_over_import"] - 12 * 30 / 60) < 1e-9, "minutes and energy over")
    ok(c["stepdowns"][0]["minutes_to_comply"] == 12 and c["intervals_over_strict"] == 3 and c["intervals_over_practical"] == 3,
       "time to comply after the step-down (12 min) and intervals over")
    g[(m >= en - 3) & (m < en)] = 800.0
    c = EN.compliance(m, g, env)
    ok(c["stepdowns"][0]["minutes_to_comply"] is None, "over at its last minute: not complied")


def test_c5_with_envelope():
    """The planner gets the envelope known at each re-plan: the level before a step-down, its values from its start."""
    import test_ch6_c5 as T
    reg = json.load(open(EN.ENVELOPE_FILE))
    par = copy.deepcopy(reg["params"])
    for seed in range(1, 200):                                 # a draw whose first step-down falls on Monday 2 Jan
        par["stepdown"]["seed"] = seed
        if EN.stepdown_days(par)[0] == 1:
            break
    env = EN.Envelope("flexible", par)
    ok(env.days[0] == 1, "a test envelope with its first step-down on day 1")
    cos, adm = T.make_cosim(), T.make_adapter_module(c4=True)
    rt, tmp = T.runtime(cos, switch_on=0, stop=2 * 1440, envelope=env)
    rec = rt.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        T.simulate(cos, adm, 2, rt)
    shutil.rmtree(tmp)
    s, en = env.events[0]
    oks = [p for p in rt.plans if p["ok"]]
    ok(rt.planner.envelope and len(oks) > 30, "the planner is built with its envelope rows (%d plans)" % len(oks))
    before = [p for p in oks if p["t"] < s]
    during = [p for p in oks if s <= p["t"] < en]
    ok(all(p["imp_env_now_kw"] == 1200.0 for p in before), "before the step-down every plan sees the level")
    want = {p["t"]: float(env.known(p["t"], np.arange(p["t"], p["t"] + 15))[0].min()) for p in during}
    ok(len(during) == 12 and all(abs(p["imp_env_now_kw"] - want[p["t"]]) < 1e-9 for p in during) and
       during[0]["imp_env_now_kw"] == 700.0, "from 17:00 each plan sees the step-down's tightest value in its step")
    ok(all(p["imp_plan_now_kw"] <= p["imp_env_now_kw"] + 1e-6 or p["relaxed"] for p in oks),
       "every plan keeps its first step's import within the envelope, or records that it could not")


def test_evening_reserve():
    """dev11: the requirement of each step that ends inside a weekday window is the storage energy needed to hold the
    forecast no-action import at the firm level less the margin for the rest of the window; none at weekends."""
    import test_ch6_c5 as T
    import ch6_planner as PL
    import ch6_v0fc as F
    cos = T.make_cosim()
    env = EN.load("flexible")
    try:
        T.runtime(cos, switch_on=0, stop=1440, evening_reserve={"omega_factor": 1.5})
        ok(False, "the evening reserve without an envelope is refused")
    except ValueError:
        ok(True, "")
    rt, tmp = T.runtime(cos, switch_on=0, stop=8 * 1440, envelope=env,
                        evening_reserve={"omega_factor": 1.5, "margin_kw": 2.0})
    shutil.rmtree(tmp)
    t = 2 * 1440 + 16 * 60                                       # Tue 3 Jan, 16:00
    k, st, tail = rt._steps(t)
    K_ = int(st.max()) + 1
    dt = np.where(np.arange(K_) < F.N15, 0.25, 2.0)
    rt.planner = PL.Planner(rt._static(dt))
    rt.h["noact_imp"][:t] = 900.0
    req, cost, info = rt._evening(t, k, st, dt, np.full(K_, 900.0))
    pl = rt.planner
    room = float((pl.emax - pl.emin).sum())
    rows = np.flatnonzero(cost > 0)
    ok(list(rows) == list(range(3, 15)), "rows at the steps ending 17:00 to 19:45: %s" % list(rows))
    want0 = min(room, (900.0 - 698.0) * 3.0 / 0.95)
    want_last = min(room, (900.0 - 698.0) * 0.25 / 0.95)
    ok(abs(req[3] - pl.emin.sum() - want0) < 1e-6 and abs(req[14] - pl.emin.sum() - want_last) < 1e-6,
       "requirement at 17:00 %.1f kWh (want %.1f) and at 19:45 %.1f kWh (want %.1f)"
       % (req[3] - pl.emin.sum(), want0, req[14] - pl.emin.sum(), want_last))
    ok(abs(cost.sum() - 1.5 * 0.12503) < 1e-12 and (req[cost == 0] == 0).all(),
       "a shortfall held through the window costs 1.5 peak prices per kWh; no requirement elsewhere")
    ok(info["eve_rows"] == 12 and abs(info["eve_req_max_kwh"] - want0) < 1e-6, "the plan record carries the rows")
    rt.h["noact_imp"][:] = np.nan
    req_n, cost_n, _ = rt._evening(t, k, st, dt, np.full(K_, 750.0))
    ok(abs(req_n[3] - pl.emin.sum() - min(room, 52.0 * 3.0 / 0.95)) < 1e-6, "a missing forecast minute takes its step's mean")
    rt.h["noact_imp"][:] = 900.0
    t_sat = 6 * 1440 + 16 * 60                                   # Sat 7 Jan, 16:00: the next window is Monday's
    k, st, tail = rt._steps(t_sat)
    req_s, cost_s, info_s = rt._evening(t_sat, k, st, dt, np.full(K_, 900.0))
    ok(info_s["eve_rows"] == 0 and not req_s.any(), "no rows over a weekend inside the 24-hour part")
    rt.h["noact_imp"][:] = 650.0
    k, st, tail = rt._steps(t)
    req_l, cost_l, _ = rt._evening(t, k, st, dt, np.full(K_, 650.0))
    ok(np.allclose(req_l[cost_l > 0], pl.emin.sum()) and (cost_l > 0).sum() == 12,
       "a forecast below the firm level needs no stored energy")


def test_c5_evening_reserve_run():
    """dev11, two simulated days: the plans of the weekday window carry the rows, solve, and report any shortfall."""
    import test_ch6_c5 as T
    env = EN.load("flexible")
    cos, adm = T.make_cosim(), T.make_adapter_module(c4=True)
    rt, tmp = T.runtime(cos, switch_on=0, stop=2 * 1440, envelope=env,
                        evening_reserve={"omega_factor": 1.5, "margin_kw": 2.0})
    rt.install(adm)
    with contextlib.redirect_stdout(io.StringIO()):
        T.simulate(cos, adm, 2, rt)
    shutil.rmtree(tmp)
    oks = [p for p in rt.plans if p["ok"]]
    win = [p for p in oks if 1440 + 16 * 60 <= p["t"] < 1440 + 20 * 60]      # Mon 2 Jan, 16:00 to 20:00
    ok(rt.planner.evening and len(win) == 16, "the planner has the evening rows; %d plans in 16:00 to 20:00" % len(win))
    ok(all(p["eve_rows"] > 0 and "eve_short_max_kwh" in p and p["eve_short_max_kwh"] >= 0 for p in win),
       "each of them carries rows and reports its shortfall (max %.1f kWh)" % max(p["eve_short_max_kwh"] for p in win))
    ok(all(p["eve_rows"] == 0 for p in oks if p["t"] >= 1440 + 20 * 60 and p["t"] < 2 * 1440 - 4 * 60),
       "after the window and before the next day's window enters the horizon, no rows")
    ok(len(oks) == len([p for p in rt.plans if p.get("reason") != "no forecast of the no-action voltage"]),
       "every plan with a forecast solved")


def test_noact_import():
    """The no-action import of minute t removes the commands the pre-solve of t holds: those of minute t - 1."""
    import test_ch6_c5 as T
    cos = T.make_cosim()
    rt, tmp = T.runtime(cos, switch_on=0, stop=1440)
    shutil.rmtree(tmp)
    h, t, J = rt.h, 100, len(rt.bat_names)
    h["v"][t] = 225.0
    h["pv_bus"][t] = 0.0
    h["p_ref"][t] = 0.0
    h["p"][t - 1] = np.linspace(10.0, 70.0, J)                  # written after the call of t - 1: in the pre-solve of t
    h["p"][t] = 500.0                                           # this minute's own commands: not in that pre-solve
    h["grid"][t] = 900.0
    h["ev_unc"][t], h["ev_act"][t - 1], h["ev_act"][t] = 120.0, 40.0, 0.0
    h["shed"][t - 1], h["shed"][t] = 25.0, 99.0
    rt._reconstruct(t)
    want = 900.0 + h["p"][t - 1].sum() + (120.0 - 40.0) + 25.0
    ok(abs(h["noact_imp"][t] - want) < 1e-9, "no-action import %.1f kW (want %.1f)" % (h["noact_imp"][t], want))


if __name__ == "__main__":
    test_generator()
    test_known()
    test_hook()
    test_hook_gains_margin()
    test_gains_fit()
    test_evening_reserve()
    test_c5_evening_reserve_run()
    test_compliance()
    test_noact_import()
    test_c5_with_envelope()
    print("test_ch6_envelope: %d checks passed" % N[0])

"""Tests of the PV output cap (dev19): the hook (ch6_pvcap.py), the PV lever in C5 and the planner, the quantities of
ch6_kpi.g2b, the PV probe and the scorers of checks P1 and P2. No real engine is imported.

    python test_ch6_pvcap.py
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
import ch6_c5                  # noqa: E402
import ch6_kmap                # noqa: E402
import ch6_kpi                 # noqa: E402
import ch6_planner as P        # noqa: E402
import ch6_pvcap               # noqa: E402
import ch6_pvprobe             # noqa: E402
import test_ch6_c5 as T5       # noqa: E402
import test_ch6_vmodel as TV   # noqa: E402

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


def _g(m):
    return max(0.0, np.sin(((m % 1440) / 60.0 - 6.0) * np.pi / 13.0))


def make_pv_class(scale=1.0):
    class PVInterpolator:                          # the engine's interface: two methods computed from the arrays
        def __init__(self):
            self.kva_map = {p[0]: p[2] * scale for p in TV.PVS}
            self.bus_map = {p[0]: p[1] for p in TV.PVS}

        def get_all_pu(self, m):
            return {n: _g(m) * (0.9 if n in ("A", "F") else 1.0) for n in self.kva_map}

        def get_all_kw(self, m):
            return {n: _g(m) * (0.9 if n in ("A", "F") else 1.0) * self.kva_map[n] for n in self.kva_map}
    return PVInterpolator


def make_cosim():
    cos = T5.make_cosim()
    cos.PVInterpolator = make_pv_class()
    return cos


# ----------------------------------------------------------------------------------------------------------- hook
def test_hook():
    cos = make_cosim()
    plain = make_pv_class()()                     # a class of its own: the hook replaces the methods of cos's class
    want_pu, want_kw = plain.get_all_pu(720), plain.get_all_kw(720)
    hk = ch6_pvcap.PVCap(cos, "plan")
    rec = hk.install()
    ok(rec["pv_buses"] == ["11", "12", "17"] and rec["pv_cap_mode"] == "plan", "buses 11, 12, 17 in the engine's order")
    pv = cos.PVInterpolator()
    ok(pv.get_all_pu(720) == want_pu and pv.get_all_kw(720) == want_kw and not hk.rows,
       "no cap: the engine's own values, bit for bit, and no row")
    ok(hk.avail_kw == want_kw and hk.deliv_kw == want_kw, "available and delivered recorded")
    avail17 = sum(want_kw[n] for n in want_kw if pv.bus_map[n] == "17")
    hk.set_caps({"17": 0.5 * avail17, "12": 1e6})
    pu, kw = pv.get_all_pu(721), pv.get_all_kw(721)
    a_pu, a_kw = plain.get_all_pu(721), plain.get_all_kw(721)
    a17 = sum(a_kw[n] for n in a_kw if pv.bus_map[n] == "17")
    d17 = sum(kw[n] for n in kw if pv.bus_map[n] == "17")
    ok(abs(d17 - 0.5 * avail17) < 1e-9, "bus 17 delivers its cap (%.6f against %.6f)" % (d17, 0.5 * avail17))
    x = 0.5 * avail17 / a17
    ok(all(abs(kw[n] - a_kw[n] * x) < 1e-12 and abs(pu[n] - a_pu[n] * x) < 1e-15 for n in kw if pv.bus_map[n] == "17"),
       "every system at the bus scaled by the same factor, power and irradiance alike")
    ok(all(kw[n] == a_kw[n] and pu[n] == a_pu[n] for n in kw if pv.bus_map[n] != "17"),
       "other buses, and a cap above the available power, leave the engine's values bit for bit")
    r = hk.rows[-1]
    ok(r["minute"] == 721 and abs(r["deliv"]["17"] - 0.5 * avail17) < 1e-5 and r["cap"]["12"] == 1e6
       and abs(hk.removed_kwh["17"] - (a17 - 0.5 * avail17) / 60.0) < 1e-12 and hk.removed_kwh["12"] == 0.0,
       "the row and the energy removed")
    ok(hk.binding_minutes["17"] == 1 and hk.capped_minutes["12"] == 1 and hk.binding_minutes["12"] == 0, "counts")
    hk.set_caps({"17": -5.0})
    pv.get_all_pu(722)
    ok(abs(sum(pv.get_all_kw(722)[n] for n in kw if pv.bus_map[n] == "17")) < 1e-12, "a cap below zero is zero")
    ok(raises(ValueError, hk.set_caps, {"13": 1.0}) and raises(ValueError, hk.set_caps, {"17": float("nan")}),
       "a bus without PV or a cap that is not finite is refused")
    hk.set_caps(None)
    ok(pv.get_all_kw(723) == plain.get_all_kw(723), "caps cleared")
    ok(raises(ValueError, hk.install), "installed once")
    # identity: every minute capped at the available power, never scaled
    cos2 = make_cosim()
    hi = ch6_pvcap.PVCap(cos2, "identity")
    hi.install()
    pv2 = cos2.PVInterpolator()
    same = all(pv2.get_all_pu(m) == plain.get_all_pu(m) and pv2.get_all_kw(m) == plain.get_all_kw(m)
               for m in range(0, 1440, 7))
    ok(same and len(hi.rows) == len(range(0, 1440, 7)) and sum(hi.binding_minutes.values()) == 0
       and hi.removed_kwh_window(0, 1440) == 0.0, "identity: bit for bit, a row each minute, nothing removed")
    ok(raises(ValueError, hi.set_caps, {"17": 1.0}), "identity takes no caps from the controller")
    # test mode: half the rating from 10:00 to 14:00 of every day
    cos3 = make_cosim()
    ht = ch6_pvcap.PVCap(cos3, "test", window_h=(10.0, 14.0), frac=0.5)
    ht.install()
    pv3 = cos3.PVInterpolator()
    for m in range(1440 + 540, 1440 + 900):
        pv3.get_all_pu(m)
        kw3 = pv3.get_all_kw(m)
        b17 = sum(kw3[n] for n in kw3 if pv3.bus_map[n] == "17")
        a17 = sum(plain.get_all_kw(m)[n] for n in kw3 if pv3.bus_map[n] == "17")
        rating = sum(pv3.kva_map[n] for n in kw3 if pv3.bus_map[n] == "17")
        h = (m % 1440) / 60.0
        want = min(a17, 0.5 * rating) if 10.0 <= h < 14.0 else a17
        if abs(b17 - want) > 1e-9:
            raise AssertionError("test mode at minute %d: %.6f against %.6f" % (m, b17, want))
    ok(all(1440 + 600 <= r["minute"] < 1440 + 840 for r in ht.rows) and len(ht.rows) == 240,
       "test mode: capped at half the rating in the window only, one row per window minute")
    ok(raises(ValueError, ch6_pvcap.PVCap, cos3, "test") and raises(ValueError, ch6_pvcap.PVCap, cos3, "other"),
       "test mode needs its window; unknown modes refused")
    tmp = tempfile.mkdtemp()
    ht.write(os.path.join(tmp, "x.jsonl"))
    back = [json.loads(line) for line in open(os.path.join(tmp, "x.jsonl"))]
    shutil.rmtree(tmp)
    ok(back == ht.rows, "rows written one per line")


# ----------------------------------------------------------------------------------------------------------- planner
def test_planner_pv_gain():
    """The feeder-head balance carries g_pv per kW of PV curtailed; with the envelope's export limit the planner
    curtails PV (the only lever) to meet it."""
    K = 4
    st = {"dt": np.full(K, 0.25), "pmax": [0.0], "emin": [0.0], "emax": [10.0], "Kb": [[0.01]], "Kev": [0.0],
          "Kdr": [[0.0]], "Kpv": [[0.01]], "voltage_rows": False, "envelope": True, "simultaneous": "allow",
          "import_gain": {"pv": 0.9}}
    pl = P.Planner(st)
    dyn = {"e0": [5.0], "p_prev": [0.0], "p_tou": np.zeros((1, K)), "V0": np.full((1, K), 230.0), "m": 4.0,
           "beta_lo": 0.0, "beta_hi": 0.0, "ev_fc": np.zeros(K), "load_fc": np.zeros((1, K)), "pv_fc": np.full((1, K), 100.0),
           "pnet": np.full(K, -80.0), "price": np.full(K, 0.1), "reserve": [0.0], "omega": 0.0, "rho": 0.0,
           "imp_env": np.full(K, 1e4), "exp_env": np.full(K, 50.0)}
    out = pl.solve(dyn)
    cpv = np.asarray(out["cpv"]).reshape(-1)
    net = np.asarray(out["imp"]) - np.asarray(out["exp"])
    ok(out["ok"] and np.allclose(net, -80.0 + 0.9 * cpv, atol=1e-6), "imp - exp = pnet + g_pv cpv")
    ok(np.allclose(cpv, 30.0 / 0.9, atol=1e-4), "export held at 50 kW by curtailing 33.3 kW of PV (%s)" % cpv)
    st0 = dict(st, Kpv=np.zeros((1, 0)))
    st0.pop("import_gain")
    pl0 = P.Planner(st0)
    d0 = dict(dyn, pv_fc=np.zeros((0, K)))
    ok(pl0.P == 0 and pl0.g_pv == 1.0 and pl0.solve(d0)["ok"], "without PV columns the planner is as before")


# ----------------------------------------------------------------------------------------------------------- C5
def pv_cols(Kd):
    """The PV columns C5 builds: the battery column at each PV bus (mean at bus 12), volts per kW."""
    lev = list(Kd["levers"])
    Km = np.asarray(Kd["K"], float)
    return {"11": Km[:, lev.index("bess:iAccel")], "17": Km[:, lev.index("bess:SBRC")],
            "12": Km[:, [lev.index("bess:MikeCodd"), lev.index("bess:SciSpace")]].mean(axis=1)}


def sim_pv(cos, adm, minutes, rt=None, base=None, g_pv=0.966, soc0=None):
    """The stand-in minute loop with PV in the plant: PV read (step 3), controller, SoC update, then the voltages:
    base(hod) + the batteries' columns times their power + the PV columns times (delivered - available) PV."""
    Kd = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    lev = list(Kd["levers"])
    cols = pv_cols(Kd)
    bats = [cos.BESSController(b["name"], b["bus"], b["kw_rated"], b["kwh_rated"]) for b in cos.BESS_CONFIGS]
    if soc0 is not None:
        for b in bats:
            b.soc_pct = soc0
    bc = [lev.index("bess:" + b.name[5:]) for b in bats]
    ad = adm.Ch5Controller()
    pv = cos.PVInterpolator()
    plain = make_pv_class()()
    ev, resp = T5.EV(), T5.Resp()
    grid = {"kw": 900.0}
    ad.h.dss = types.SimpleNamespace(get_total_power_kw=lambda: grid["kw"])
    base = base or (lambda hod: 225.0 - 4.0 * np.cos((hod - 15.0) * np.pi / 12.0))
    cmds, vs, deliv = [], [], []
    p_prev = np.zeros(len(bats))
    for m in range(minutes):
        pv.get_all_pu(m)
        kw = pv.get_all_kw(m)
        av = plain.get_all_kw(m)
        d_bus = {b: sum(kw[n] for n in kw if pv.bus_map[n] == b) for b in ("11", "12", "17")}
        a_bus = {b: sum(av[n] for n in av if pv.bus_map[n] == b) for b in ("11", "12", "17")}
        grid["kw"] = 900.0 - g_pv * sum(d_bus.values()) - 0.966 * float(p_prev.sum())      # the pre-solve of minute m
        ad(None, 0.0, m, bats, ev, resp)
        p = np.array([b.cmd_kw for b in bats])
        for b in bats:
            if b.cmd_kw >= 0:
                b.soc_pct -= 100 * b.cmd_kw / 60.0 / b.eta / b.kwh_rated
            else:
                b.soc_pct += 100 * -b.cmd_kw / 60.0 * b.eta / b.kwh_rated
        hod = (m % 1440) / 60.0
        v = base(hod) + Kd["K"][:, bc] @ p + sum(cols[b] * (d_bus[b] - a_bus[b]) for b in cols)
        ad.h.final_v = {str(bb): float(x) / 250.0 for bb, x in zip(Kd["buses"], v)}
        cmds.append(p)
        vs.append(v)
        deliv.append([d_bus[b] for b in ("11", "12", "17")])
        p_prev = p
    return np.array(cmds), np.array(vs), np.array(deliv)


def runtime(cos, switch_on, stop, **extra):
    extra.setdefault("s", [0.0] * 9)                       # a plant without reactive response: M1 is the matrix alone
    return T5.runtime(cos, switch_on, stop, **extra)


def test_identity_and_defaults():
    """The hook in mode identity, and pv_cap None, change nothing: commands, plans and the reconstructed no-action
    voltage are bit for bit those of a run without the key, with the planner on and the corrector acting."""
    runs = []
    for extra in ({}, {"pv_cap": None}, {"pv_cap": {"mode": "identity"}}):
        cos, adm = make_cosim(), T5.make_adapter_module(c4=True)
        rt, tmp = runtime(cos, switch_on=0, stop=2 * 1440, **extra)
        rec = rt.install(adm)
        with contextlib.redirect_stdout(io.StringIO()):
            cmds, vs, dl = sim_pv(cos, adm, 1440 + 840, rt)
        shutil.rmtree(tmp)
        runs.append((cmds, [{k: v for k, v in p.items() if "seconds" not in k} for p in rt.plans], rt.h["v0"].copy(),
                     rt.h["noact_imp"].copy(), rec, rt))
    a, b, c = runs
    ok(len([p for p in a[1] if p["ok"]]) > 40, "the planner solved on the second day (%d plans)" % len(a[1]))
    for x, name in ((b, "pv_cap None"), (c, "identity")):
        ok(np.array_equal(a[0], x[0]) and a[1] == x[1], "%s: commands and plans bit for bit" % name)
        ok(np.array_equal(a[2], x[2], equal_nan=True) and np.array_equal(a[3], x[3], equal_nan=True),
           "%s: the no-action voltage and import bit for bit" % name)
    ok(c[4]["pv_cap"]["pv_cap_mode"] == "identity" and not c[4]["pv_lever"] and a[4]["pv_cap"] is None,
       "installation records")
    s = c[5].summary()["pv_cap"]
    ok(s["removed_kwh"] == 0.0 and s["rows"] == 1440 + 840 and not s["lever"], "identity: nothing removed, a row a minute")
    ok(c[5]._static_rec["Kpv"].shape == (9, 0) and "pv" not in c[5]._static_rec["import_gain"],
       "identity: the planner has no PV columns")


def test_reconstruction_with_cap():
    """With caps applied (mode test) and the planner off, the reconstructed no-action voltage and no-action import are
    those of the run without the cap: the withheld PV is removed exactly when the plant's PV columns are C5's."""
    out = []
    for extra in ({}, {"pv_cap": {"mode": "test", "window_h": [10.0, 14.0], "frac": 0.3}, "import_gain_pv": 0.966}):
        cos, adm = make_cosim(), T5.make_adapter_module()
        rt, tmp = runtime(cos, switch_on=10 ** 6, stop=2 * 1440, **extra)
        rt.install(adm)
        with contextlib.redirect_stdout(io.StringIO()):
            cmds, vs, dl = sim_pv(cos, adm, 2 * 1440, rt)
        shutil.rmtree(tmp)
        out.append((cmds, vs, dl, rt))
    (c0, v0_, d0, r0), (c1, v1_, d1, r1) = out
    win = [m for m in range(2 * 1440) if 10.0 <= (m % 1440) / 60.0 < 14.0]
    ok(np.array_equal(c0, c1), "the batteries' schedule is the same (the planner is off)")
    ok((d1[win].sum(axis=1) < d0[win].sum(axis=1) - 1.0).all() and np.array_equal(np.delete(d1, win, 0), np.delete(d0, win, 0)),
       "the cap withholds PV in the window only")
    ok((v1_[win].min(axis=1) < v0_[win].min(axis=1) - 0.1).all(), "and the plant's voltage is lower there")
    ok(np.array_equal(r0.h["pv_bus"], r1.h["pv_bus"], equal_nan=True), "the available PV recorded is the same")
    ok(np.nanmax(np.abs(r1.h["pv_del"][win] - d1[win])) < 1e-9, "the delivered PV recorded is the plant's")
    a, b = r0.h["v0"][:2 * 1440 - 1], r1.h["v0"][:2 * 1440 - 1]
    ok(np.isfinite(a).all() and np.nanmax(np.abs(a - b)) < 1e-9,
       "the reconstructed no-action voltage is unchanged by the cap (max difference %.2e V)" % np.nanmax(np.abs(a - b)))
    a, b = r0.h["noact_imp"][1:2 * 1440 - 1], r1.h["noact_imp"][1:2 * 1440 - 1]
    ok(np.isfinite(a).all() and np.nanmax(np.abs(a - b)) < 1e-9, "and so is the no-action import")


def test_plan_caps():
    """An overvoltage beyond what the batteries can absorb (a 7 V rise is met by charging alone and no PV is cut; at
    22 V the hard rows cannot be met and tier H1 also curtails PV): the plan curtails PV, C5 sets the caps, the hook
    applies them from the next minute, and the plant's PV stays at or below them."""
    base = lambda hod: 247.0 + 22.0 * max(0.0, np.sin((hod - 6.0) * np.pi / 13.0))
    cos, adm = make_cosim(), T5.make_adapter_module()
    rt, tmp = runtime(cos, switch_on=0, stop=2 * 1440, pv_cap={"mode": "plan"}, import_gain_pv=0.966)
    rec = rt.install(adm)
    sets = {}
    orig = rt.pvcap.set_caps

    def set_caps(caps):
        sets[rt.cur_minute] = dict(caps or {})
        return orig(caps)
    rt.pvcap.set_caps = set_caps
    with contextlib.redirect_stdout(io.StringIO()):
        cmds, vs, dl = sim_pv(cos, adm, 1440 + 900, rt, base=base, soc0=94.4)
    shutil.rmtree(tmp)
    ok(rec["pv_lever"] and rec["pv_columns"]["12"] == "battery column: BESS_MikeCodd, BESS_SciSpace",
       "the PV lever with the battery columns")
    ok(rt._static_rec["Kpv"].shape == (9, 3) and rt._static_rec["import_gain"]["pv"] == 0.966, "the planner's PV columns")
    oks = [p for p in rt.plans if p["ok"]]
    capped = [p for p in oks if p.get("pv_caps_kw")]
    ok(len(capped) >= 4, "plans with a PV cap at midday (%d of %d)" % (len(capped), len(oks)))
    for p in capped:
        for bus, c in p["pv_caps_kw"].items():
            i = ["11", "12", "17"].index(bus)
            ok(abs(c - max(0.0, p["pv_fc_now_kw"][i] - p["pv_cut_now_kw"][i])) < 1e-9 and p["pv_cut_now_kw"][i] >= 0.5,
               "the cap is the forecast available PV less the curtailment")
    # the caps of a plan are set in each minute it is in force and act from the next minute
    for p in capped:
        t = p["t"]
        ok(sets.get(t) == p["pv_caps_kw"] and sets.get(t + 14) == p["pv_caps_kw"], "caps set from minute %d" % t)
        for bus, c in p["pv_caps_kw"].items():
            i = ["11", "12", "17"].index(bus)
            for m in range(t + 1, t + 15):
                if sets.get(m - 1, {}).get(bus) == c and dl[m, i] > c + 1e-6:
                    raise AssertionError("minute %d bus %s: %.3f kW above the cap %.3f" % (m, bus, dl[m, i], c))
    hb = rt.pvcap.summary()
    ok(hb["removed_kwh"] > 1.0 and sum(hb["binding_minutes_by_bus"].values()) > 30,
       "the cap bound and removed %.1f kWh" % hb["removed_kwh"])
    ok(all(not sets.get(m) for m in range(0, 1455)), "no cap before the first plan")
    s = rt.summary()
    ok(s["pv_cap"]["lever"] and s["planned_pv_cut_now_kwh"] > 0.0 and s["pv_cap"]["counts"]["cap_set_minutes"] > 0, "summary")
    # C4-only configuration refuses nothing, but plan mode without the planner sets no cap
    cos2, adm2 = make_cosim(), T5.make_adapter_module()
    rt2, tmp2 = runtime(cos2, switch_on=10 ** 6, stop=1440, pv_cap={"mode": "plan"})
    rt2.install(adm2)
    with contextlib.redirect_stdout(io.StringIO()):
        sim_pv(cos2, adm2, 900, rt2, base=base)
    shutil.rmtree(tmp2)
    ok(rt2.pvcap.summary()["removed_kwh"] == 0.0, "no plan, no cap")


def test_config_errors():
    cos = make_cosim()
    ok(raises(ValueError, runtime, cos, 0, 1440, pv_cap={"mode": "x"}), "an unknown mode is refused")
    ok(raises(ValueError, runtime, cos, 0, 1440, pv_cap={"mode": "plan"}, import_gain_pv=0.0), "a PV gain of zero")
    ok(raises(ValueError, runtime, cos, 0, 1440, pv_cap={"mode": "plan"}, pv_k={"17": [1.0] * 8}), "a short PV column")
    rt, tmp = runtime(cos, 0, 1440, pv_cap={"mode": "plan"}, pv_k={"17": [0.02] * 9})
    shutil.rmtree(tmp)
    ok(rt.kpv_src["17"] == "measured (pv_k)" and np.allclose(rt.Kpv[:, 2], 0.02) and rt.kpv_src["11"].startswith("battery"),
       "pv_k replaces the column of the bus it names")
    Kd = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    kf = np.full(np.shape(Kd["K"]), 1.0)
    kf[:, list(Kd["levers"]).index("bess:SBRC")] = 1.1
    rt2, tmp2 = runtime(cos, 0, 1440, pv_cap={"mode": "plan"}, k_factor=kf)
    shutil.rmtree(tmp2)
    ok(np.allclose(rt2.Kpv[:, 2], 1.1 * pv_cols(Kd)["17"]) and np.allclose(rt2.Kpv[:, 0], pv_cols(Kd)["11"]),
       "the PV columns come from C5's copy of the matrix, after k_factor")


# ----------------------------------------------------------------------------------------------------------- quantities
def test_kpi_g2b():
    import pandas as pd
    m = np.arange(1440, 2 * 1440)
    hod = (m % 1440) / 60.0
    t = np.where((hod >= 12) & (hod < 13), 27.0, 24.0)
    t[(hod >= 7) & (hod < 7.5)] = 15.0                              # outside occupied hours: not counted
    te = np.full(len(m), 22.0)
    te[(hod >= 9) & (hod < 9.5)] = 20.0
    te[(hod >= 10) & (hod < 10.25)] = np.nan
    df = pd.DataFrame({"minute": m, "sbrc_t_zone": t, "ent1_t_zone": te, "pv_curtail_kw": np.full(len(m), 6.0)})
    rows = [{"minute": 1440 + 700, "avail": {"11": 5.0, "12": 10.0, "17": 30.0}, "deliv": {"11": 5.0, "12": 4.0, "17": 30.0}},
            {"minute": 10, "avail": {"11": 5.0, "12": 10.0, "17": 30.0}, "deliv": {"11": 0.0, "12": 0.0, "17": 0.0}}]
    q = ch6_kpi.g2b(df, 1440, 2 * 1440, pvcap_rows=rows)
    ok(q["occupied_minutes"] == 600, "occupied 08:00 to 18:00")
    ok(abs(q["comfort_SBRC"]["degree_hours"] - 1.0) < 1e-12 and q["comfort_SBRC"]["minutes_outside"] == 60,
       "SBRC: 1 K for an hour inside occupied hours = 1 K h; the cold half hour at 07:00 is not counted")
    ok(abs(q["comfort_Ent1"]["degree_hours"] - 0.5) < 1e-12 and q["comfort_Ent1"]["minutes_missing"] == 15,
       "Ent1: 1 K below for half an hour; missing minutes counted and left out")
    ok(abs(q["pv_removed_voltwatt_kwh"] - 6.0 * 24) < 1e-9 and abs(q["pv_removed_cap_kwh"] - 6.0 / 60.0) < 1e-12,
       "PV removed by the volt-watt and, in the window only, by the cap")
    ok(ch6_kpi.g2b(df, 1440, 2 * 1440)["pv_removed_cap_kwh"] is None, "no hook: None")
    ok(raises(ValueError, ch6_kpi.g2b, df.iloc[:-1], 1440, 2 * 1440), "an incomplete window is refused")
    eng = TV._real("g2b_engine.py", TV.ENGINE_SHA, "CH6_ENGINE")
    if eng:
        import ch6_engine_read
        c = ch6_engine_read.constants(eng, list(ch6_kpi.COMFORT))
        ok(c == ch6_kpi.COMFORT, "the comfort band and hours are the engine's (%s)" % c)
    else:
        print("   (engine not found: the comfort constants are not compared with its text)")


# ----------------------------------------------------------------------------------------------------------- probe
class FakeDSS:
    """A linear network: V_b = 1.0 + sum over PV buses of k[b, bus] * (solved PV at bus) / 250, in pu. The solved
    power of a system is its irradiance times its rating, capped at 1.2 times the rating."""

    def __init__(self, pv, kcols):
        self.pv, self.k, self.irr = pv, kcols, {}
        self.solves = 0

    def update_pv_irrad(self, n, pu):
        self.irr[n] = pu

    def p(self, n):
        return min(self.irr.get(n, 0.0) * self.pv.kva_map[n], 1.2 * self.pv.kva_map[n])

    def solve(self):
        self.solves += 1

    def get_voltages_pu(self):
        v = {}
        for i, b in enumerate(ch6_pvprobe.BUSES):
            v[b] = 1.0 + sum(self.k[bus][i] * sum(self.p(n) for n in self.pv.kva_map if self.pv.bus_map[n] == bus)
                             for bus in self.k) / 250.0
        return v


def test_pv_probe():
    Kd = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    cols = pv_cols(Kd)
    true = {"11": cols["11"], "12": cols["12"] * 1.02, "17": cols["17"] * 0.80}        # bus 17's column 20 % lower
    cos = make_cosim()
    adm = types.SimpleNamespace()

    class Ch5Controller:
        probe_kw = 50.0

        def __init__(self):
            self.probe_rows = []

        def _probe(self, minute, dss, v_base, bess_list, ev_kw, resp_mgr, actual):
            self.probe_rows.append({"minute": minute, "lever": "bess:iAccel", "dir": 1, "dp_inj_kw": 50.0,
                                    **{"dv_%s" % b: cols["11"][i] * 50.0 / 250.0 for i, b in enumerate(ch6_pvprobe.BUSES)}})
    adm.Ch5Controller = Ch5Controller
    adm.element_kw = lambda dss, element, res: dss.p(element.split(".", 1)[1])
    pr = ch6_pvprobe.PVProbe()
    pr.install(cos, adm)
    pv = cos.PVInterpolator()
    ad = adm.Ch5Controller()
    dss = FakeDSS(pv, true)
    for m in (1440 + 360, 1440 + 600, 1440 + 720, 1440 + 800, 1440 + 1300):
        pu = pv.get_all_pu(m)
        for n, x in pu.items():
            dss.update_pv_irrad(n, x)
        before = dict(dss.irr)
        vb = dss.get_voltages_pu()
        ad._probe(m, dss, vb, [], 0.0, None, {})
        ok(dss.irr == before, "minute %d: the irradiance written for the minute is restored" % m)
    pvr = [r for r in ad.probe_rows if r["lever"].startswith("pv:")]
    ok(len(pvr) > 0 and not any(r["minute"] == 1440 + 1300 for r in pvr), "no PV probe at night")
    import pandas as pd
    df = pd.DataFrame(ad.probe_rows)
    for bus in ("11", "12", "17"):
        med = ch6_pvprobe.medians(df, "pv:%s" % bus)
        ok(all(abs(med[b][0] - true[bus][i]) < 1e-9 for i, b in enumerate(ch6_pvprobe.BUSES) if b in med) and len(med) == 9,
           "bus %s: the probe recovers the network's PV column" % bus)
    # judging: Gate 4's rule
    ref = dict(zip(ch6_pvprobe.BUSES, cols["17"]))
    ok(ch6_pvprobe.judge(dict(ref), ref, "17")[0], "a column equal to the reference passes")
    bad = dict(zip(ch6_pvprobe.BUSES, cols["17"] * 0.80))
    passed, e, outside = ch6_pvprobe.judge(bad, ref, "17")
    ok(not passed and abs(e - 0.20) < 1e-9, "20 % low on the own bus fails")
    near = dict(ref)
    near["17"] = ref["17"] * 1.049
    near["16"] = ref["16"] + 0.049 * ref["17"]
    ok(ch6_pvprobe.judge(near, ref, "17")[0], "within 5 % own and 0.05 x own cross passes")
    near["16"] = ref["16"] + 0.051 * ref["17"]
    ok(not ch6_pvprobe.judge(near, ref, "17")[0], "a cross term beyond 0.05 x own fails")
    # score on a synthetic log with enough samples: 11 and 12 pass, 17 fails, and its measured column is offered
    rows = []
    for k in range(40):
        for bus in ("11", "12", "17"):
            dp = -20.0 - k
            rows.append({"minute": k, "lever": "pv:%s" % bus, "dir": -1, "dp_inj_kw": dp,
                         **{"dv_%s" % b: true[bus][i] * dp / 250.0 for i, b in enumerate(ch6_pvprobe.BUSES)}})
    res = ch6_pvprobe.score(pd.DataFrame(rows), ch6_kmap.k_file(7, 1), "7 MVA, PV x1")
    ok(res["buses"]["11"]["pass"] and res["buses"]["12"]["pass"] and not res["buses"]["17"]["pass"] and not res["pass"],
       "score: bus 17 fails at 20 %, the others pass")
    pk = ch6_pvprobe.measured_columns(res, list(ch6_pvprobe.BUSES))
    ok(list(pk) == ["17"] and np.allclose(pk["17"], true["17"]), "the measured column of the failed bus")
    few = ch6_pvprobe.score(pd.DataFrame(rows[:30]), ch6_kmap.k_file(7, 1), "7 MVA, PV x1")
    ok(not few["pass"] and "fewer than" in str(few["buses"]["11"]["outside"]), "too few samples is not a pass")


# ----------------------------------------------------------------------------------------------------------- P1 scorer
def test_p1_scorer():
    import pandas as pd
    import ch6_p1
    tmp = tempfile.mkdtemp()
    try:
        m = np.arange(0, 2 * 1440)
        plain = make_pv_class()()
        av = [plain.get_all_kw(x) for x in m]
        bus = {n: p[1] for n, p in zip([p[0] for p in TV.PVS], TV.PVS)}
        a = {b: np.array([sum(v for n, v in d.items() if bus[n] == b) for d in av]) for b in ("11", "12", "17")}
        rating = {b: sum(p[2] for p in TV.PVS if p[1] == b) for b in ("11", "12", "17")}
        win = (m % 1440 >= 600) & (m % 1440 < 840)
        dl = {b: np.where(win, np.minimum(a[b], 0.5 * rating[b]), a[b]) for b in a}

        def results(d):
            return pd.DataFrame({"minute": m, "pv_bus17_kw": d["17"], "pv_bus12_kw": d["12"],
                                 "pv_total_kw": d["11"] + d["12"] + d["17"]})
        T = ch6_p1.TAGS
        results(a).to_csv(os.path.join(tmp, T["R"] + "_results.csv"), index=False)
        results(a).to_csv(os.path.join(tmp, T["I"] + "_results.csv"), index=False)
        results(dl).to_csv(os.path.join(tmp, T["T"] + "_results.csv"), index=False)
        for k in ("R", "I"):
            with open(os.path.join(tmp, T[k] + "_c5_plans.jsonl"), "w") as f:
                f.write(json.dumps({"t": 0, "ok": True, "seconds": 0.1 if k == "R" else 0.2}) + "\n")
        with open(os.path.join(tmp, T["T"] + "_pvcap.jsonl"), "w") as f:
            for i in np.flatnonzero(win):
                f.write(json.dumps({"minute": int(m[i]), "avail": {b: float(a[b][i]) for b in a},
                                    "deliv": {b: float(dl[b][i]) for b in a},
                                    "cap": {b: 0.5 * rating[b] for b in a}}) + "\n")
        side = {"minute": m[1440:]}
        for b in a:
            side["final_pv_bus%s_solved_kw" % b] = np.concatenate([[np.nan], dl[b][1440:-1] * 0.97])
        pd.DataFrame(side).to_csv(os.path.join(tmp, T["T"] + "_ch5log.csv"), index=False)
        ra, rb = ch6_p1.p1a(tmp), ch6_p1.p1b(tmp)
        ok(ra["pass"] and rb["pass"], "P1 passes on consistent files (%s)" % json.dumps(rb))
        ok(rb["b3"]["bus_minutes_binding"] > 100 and abs(rb["b3"]["solved_over_delivered_p05_p50_p95"][1] - 0.97) < 1e-9,
           "b3 pairs the side log's previous-minute reading with the hook's row")
        side["final_pv_bus17_solved_kw"] = np.concatenate([[np.nan], dl["17"][1440:-1] * 1.02])
        pd.DataFrame(side).to_csv(os.path.join(tmp, T["T"] + "_ch5log.csv"), index=False)
        ok(not ch6_p1.p1b(tmp)["b3"]["pass"], "solved PV 2 % above the cap fails b3")
        results(a).to_csv(os.path.join(tmp, T["T"] + "_results.csv"), index=False)
        ok(not ch6_p1.p1b(tmp)["b2"]["pass"], "an engine log that ignores the cap fails b2")
        d2 = dict(a)
        d2["17"] = a["17"] + 1e-9
        results(d2).to_csv(os.path.join(tmp, T["I"] + "_results.csv"), index=False)
        ok(not ch6_p1.p1a(tmp)["pass"], "any byte of difference fails P1 (a)")
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    test_hook()
    test_planner_pv_gain()
    test_config_errors()
    test_kpi_g2b()
    test_pv_probe()
    test_p1_scorer()
    test_reconstruction_with_cap()
    test_identity_and_defaults()
    test_plan_caps()
    print("test_ch6_pvcap: %d checks passed" % N[0])

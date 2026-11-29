"""Tests of ch6_planner and ch6_tighten on synthetic instances with known answers.
Every number here is synthetic. Run: python test_ch6_planner.py [--timing]"""
import itertools, sys, time
import numpy as np
import ch6_planner as PL, ch6_tighten as TG

n_ok = 0
def ok(cond, msg):
    global n_ok
    assert cond, msg
    n_ok += 1
close = lambda a, b, tol=1e-4: abs(a - b) <= tol

def one_bus(K=8, dt=0.25, P=100.0, E=(0.0, 1000.0), kb=0.02, kev=0.02, **kw):
    st = {"dt": np.full(K, dt), "eta": 0.95, "pmax": [P], "emin": [E[0]], "emax": [E[1]], "Kb": [[kb]], "Kev": [kev],
          "Kdr": np.zeros((1, 0)), "Kpv": np.zeros((1, 0)), "pv_buses": []}
    st.update(kw)
    return st

def dyn1(K, V0, e0=500.0, m=7.0, ev=200.0, **kw):
    d = {"e0": [e0], "p_prev": [0.0], "p_tou": np.zeros((1, K)), "V0": np.broadcast_to(np.asarray(V0, float), (1, K)),
         "m": m, "ev_fc": np.full(K, ev), "pnet": np.full(K, 1000.0), "price": np.full(K, 0.10), "rho": 1e-4, "omega": 0.0}
    d.update(kw)
    return d

def invariants(pl, st, d, r, tag):
    """Recompute every row and tier from the inputs and the returned levers, independently of the model matrices."""
    dt, eta = np.asarray(st["dt"], float), st.get("eta", 0.95)
    K = len(dt); pmax = np.asarray(st["pmax"], float)
    e0 = np.asarray(d["e0"], float); ptou = np.asarray(d["p_tou"], float)
    e_prev = np.concatenate([e0[:, None], r["e"][:, :-1]], axis=1)
    ok(np.abs(r["e"] - e_prev - dt * (eta * r["pc"] - r["pd"] / eta)).max() < 1e-6, tag + ": energy balance")
    ok(np.abs(r["p"] - (r["pd"] - r["pc"])).max() < 1e-12, tag + ": p = pd - pc")
    ok((r["pc"] > -1e-9).all() and (r["pd"] > -1e-9).all() and (r["pc"] <= pmax[:, None] + 1e-7).all() and (r["pd"] <= pmax[:, None] + 1e-7).all(), tag + ": power limits")
    ok((r["e"] >= np.minimum(st["emin"], e0)[:, None] - 1e-6).all() and (r["e"] <= np.maximum(st["emax"], e0)[:, None] + 1e-6).all(), tag + ": energy limits")
    load = np.broadcast_to(np.asarray(d.get("load_fc", 0.0), float), r["r"].shape)
    pv = np.broadcast_to(np.asarray(d.get("pv_fc", 0.0), float), r["cpv"].shape)
    ok((r["cev"] <= 0.8 * np.asarray(d["ev_fc"]) + 1e-7).all() and (r["cev"] > -1e-9).all(), tag + ": EV limit 80 %")
    ok((r["r"] <= 0.3 * load + 1e-7).all() and (r["r"] > -1e-9).all() and (r["cpv"] <= pv + 1e-7).all() and (r["cpv"] > -1e-9).all(), tag + ": load 30 % and PV limits")
    u = (pl.g_bess * (r["p"] - ptou).sum(axis=0) + pl.g_ev * r["cev"] + pl.g_dr * r["r"].sum(axis=0)
         - r["cpv"].sum(axis=0))                                        # import gains (dev10); 1.0 by default
    ok(np.abs(r["imp"] - r["exp"] - (np.asarray(d["pnet"]) - u)).max() < 1e-6 and (r["imp"] > -1e-9).all() and (r["exp"] > -1e-9).all(), tag + ": feeder-head balance")
    if "imp_env" in d:
        if not r["relaxed_hard_rows"]:
            ok((r["imp"] - r["exp"] <= np.asarray(d["imp_env"]) + 1e-6).all() and (r["exp"] - r["imp"] <= np.asarray(d["exp_env"]) + 1e-6).all(), tag + ": envelope")
    if pl.voltage_rows:
        Kb, Kev = np.atleast_2d(np.asarray(st["Kb"], float)), np.asarray(st["Kev"], float).reshape(-1)
        B = Kb.shape[0]
        lever = Kb @ (r["p"] - ptou) + Kev[:, None] * r["cev"][None, :] + np.asarray(st["Kdr"], float).reshape(B, -1) @ r["r"] - np.asarray(st["Kpv"], float).reshape(B, -1) @ r["cpv"]
        V0 = np.broadcast_to(np.asarray(d["V0"], float), (B, K)); V0h = np.broadcast_to(np.asarray(d.get("V0_hi", d["V0"]), float), (B, K))
        ok(np.abs(r["V"] - (V0 + lever)).max() < 1e-9 and np.abs(r["V_hi"] - (V0h + lever)).max() < 1e-9, tag + ": V recomputed from the sensitivities")
        b_lo = np.broadcast_to(np.asarray(d.get("beta_lo", 0.0), float), (B, K)); b_hi = np.broadcast_to(np.asarray(d.get("beta_hi", 0.0), float), (B, K))
        a_phys = (dt * np.maximum(0.0, 216.0 + d["m"] - (V0 + lever))).sum() + (dt * np.maximum(0.0, (V0h + lever)[pl.pv_buses] - 245.5)).sum()
        ok(close(a_phys, r["tiers"]["A"], 1e-4), tag + ": tier A recomputed")
        h_phys = (dt * (np.maximum(0.0, 216.0 + b_lo - (V0 + lever)) + np.maximum(0.0, (V0h + lever) - (253.0 - b_hi)))).sum()
        ok(close(h_phys, r["tiers"]["H1"], 1e-4), tag + ": tier H1 recomputed")
        if not r["relaxed_hard_rows"]:
            ok(h_phys < 1e-5, tag + ": hard rows hold with both back-offs")
    ok(close((dt * (r["cev"] + r["r"].sum(axis=0) + r["cpv"].sum(axis=0))).sum(), r["tiers"]["B"], 1e-6), tag + ": tier B recomputed")
    price = np.broadcast_to(np.asarray(d["price"], float), (K,))
    dp = np.diff(np.concatenate([np.broadcast_to(np.asarray(d.get("p_prev", 0.0), float), e0.shape)[:, None], r["p"]], axis=1), axis=1)
    resv = np.broadcast_to(np.asarray(d.get("reserve", 0.0), float), e0.shape)
    c_phys = (dt * (price * r["imp"] - d.get("price_exp", 0.0) * r["exp"])).sum() + d.get("omega", 0.0) * np.maximum(0.0, resv - r["e"][:, -1]).sum() + d.get("rho", 0.0) * np.abs(dp).sum()
    ok(abs(c_phys - r["tiers"]["C"]) <= 1e-6 * max(1.0, abs(c_phys)), tag + ": tier C recomputed (%.6f vs %.6f)" % (c_phys, r["tiers"]["C"]))
    ok(r["simultaneous_steps"] == 0, tag + ": no simultaneous charge and discharge")

# --- T1 quiet system: nothing to do, the plan is the TOU schedule
#     (the reserve keeps stored energy from being sold: without it tier C would empty the battery)
st = one_bus(); pl = PL.Planner(st); d = dyn1(8, 230.0, reserve=[500.0], omega=1.0)
r = pl.solve(d)
ok(r["ok"] and not r["relaxed_hard_rows"] and not r["binaries_used"], "T1 solves on the fast path")
ok(np.abs(r["p"]).max() < 1e-7 and r["tiers"]["A"] < 1e-6 and r["tiers"]["B"] < 1e-6, "T1 no action: %s" % r["tiers"])
ok([s["tier"] for s in r["stages"]] == ["A", "B", "C"], "T1 three stages")
invariants(pl, st, d, r, "T1")

# --- T2 analytic: a 1-hour dip of 2 V at the start; the battery has energy for half of it
#     2 V needs 100 kW; 100 kW for 1 h costs 105.263 kWh from storage; 52.632 kWh covers 0.5 h;
#     the other 0.5 h needs 100 kW of EV curtailment = 50 kWh (tier A stays 0).
V0 = np.r_[np.full(4, 221.0), np.full(4, 230.0)]
st = one_bus(E=(0.0, 1000.0)); pl = PL.Planner(st); d = dyn1(8, V0, e0=100.0 * 0.5 / 0.95)
r = pl.solve(d)
ok(r["ok"] and close(r["tiers"]["A"], 0.0) and close(r["tiers"]["B"], 50.0, 1e-3), "T2 tier A zero, 50 kWh curtailed: %s" % r.get("tiers"))
ok(close(r["e"][0, 3], 0.0, 1e-3), "T2 battery empty at the end of the dip")
invariants(pl, st, d, r, "T2")

# --- T3 look-ahead: the same dip five hours ahead with an empty battery: charge first, curtail nothing
V0 = np.r_[np.full(20, 230.0), np.full(4, 221.0), np.full(8, 230.0)]
st = one_bus(K=32); pl = PL.Planner(st); d = dyn1(32, V0, e0=0.0)
r = pl.solve(d)
ok(r["ok"] and close(r["tiers"]["A"], 0.0) and close(r["tiers"]["B"], 0.0), "T3 no curtailment with look-ahead")
ok(r["e"][0, 19] >= 100.0 / 0.95 - 1e-3 and (r["p"][0, 20:24] > 100.0 - 1e-4).all(), "T3 energy stored before the dip and spent in it")
ok((r["V"] >= 223.0 - 1e-6).all(), "T3 charging never pulls the voltage below the target")
invariants(pl, st, d, r, "T3")
#     without look-ahead (horizon ends before the dip) the first plan would not charge
r_short = PL.Planner(one_bus(K=8)).solve(dyn1(8, 230.0, e0=0.0))
ok(np.abs(r_short["p"]).max() < 1e-7, "T3 a horizon that cannot see the dip does not charge")

# --- T4 strict order: tier A cannot reach zero (EV limit 0.8 x 100 = 80 kW, battery empty and no time to charge)
V0 = np.full(4, 221.0)
st = one_bus(K=4, E=(0.0, 1000.0)); pl = PL.Planner(st); d = dyn1(4, V0, e0=0.0, ev=100.0)
r = pl.solve(d)
ok(r["ok"] and close(r["tiers"]["A"], (2.0 - 0.02 * 80.0) * 1.0, 1e-5) and close(r["tiers"]["B"], 80.0, 1e-3), "T4 shortfall 0.4 V for 1 h, all 80 kW used: %s" % r["tiers"])
invariants(pl, st, d, r, "T4")

# --- T5 hard rows cannot be met: 209 V with levers worth at most 3.6 V; H1 = (7 - 3.6) V x 1 h... per bus
V0 = np.full(4, 209.0)
st = one_bus(K=4); pl = PL.Planner(st); d = dyn1(4, V0, e0=0.0, ev=100.0)
r = pl.solve(d)
ok(r["ok"] and r["relaxed_hard_rows"] and close(r["tiers"]["H1"], (216.0 - 209.0 - 1.6) * 1.0, 1e-4), "T5 minimum hard violation: %s" % r["tiers"])
ok([s["tier"] for s in r["stages"]] == ["A", "H1", "A", "B", "C"], "T5 stage order %s" % [s["tier"] for s in r["stages"]])

# --- T6 brute force on a tiny instance (2 steps of 1 h, one battery, EV), independent of the model
st = one_bus(K=2, dt=1.0, P=50.0, E=(0.0, 200.0)); pl = PL.Planner(st)
for V0, e0, ev in (([221.0, 222.0], 40.0, 50.0), ([222.5, 220.0], 20.0, 100.0), ([224.0, 221.0], 0.0, 60.0), ([219.0, 219.0], 200.0, 0.0)):
    d = dyn1(2, V0, e0=e0, ev=ev, rho=0.0, price=np.zeros(2))
    r = pl.solve(d)
    best = None
    grid_p, grid_c = np.arange(-50.0, 50.01, 2.5), np.arange(0.0, 0.8 * ev + 1e-9, 2.5)
    for p0, p1 in itertools.product(grid_p, grid_p):
        e1 = e0 - (p0 / 0.95 if p0 > 0 else 0.95 * p0); e2 = e1 - (p1 / 0.95 if p1 > 0 else 0.95 * p1)
        if min(e1, e2) < -1e-9 or max(e1, e2) > max(200.0, e0) + 1e-9:
            continue
        for c0, c1 in itertools.product(grid_c, grid_c):
            v = (V0[0] + 0.02 * (p0 + c0), V0[1] + 0.02 * (p1 + c1))
            if min(v) < 216.0:
                continue
            key = (round(sum(max(0.0, 223.0 - x) for x in v), 9), c0 + c1)
            if best is None or key < best:
                best = key
    ok(r["ok"] and r["tiers"]["A"] <= best[0] + 1e-4, "T6 tier A not worse than the grid optimum %s vs %s" % (r["tiers"], best))
    ok(best[0] - r["tiers"]["A"] <= 0.02 * 2.5 * 2 + 1e-6, "T6 tier A within grid resolution")
    if close(r["tiers"]["A"], best[0], 1e-4):
        ok(r["tiers"]["B"] <= best[1] + 1e-4 and best[1] - r["tiers"]["B"] <= 5.0 + 1e-6, "T6 tier B agrees with the grid %s vs %s" % (r["tiers"], best))
    invariants(pl, st, d, r, "T6")

# --- T7 full battery under a PV overvoltage: the relaxed LP burns energy by charging and discharging at once;
#     the check catches it and the binaries remove it
st = one_bus(K=4, P=100.0, E=(0.0, 100.0), Kpv=[[0.02]], pv_buses=[0]); pl = PL.Planner(st)
d = dyn1(4, 247.0, e0=100.0, ev=0.0, pv_fc=np.full((1, 4), 300.0))
r = pl.solve(d)
ok(r["ok"] and r["binaries_used"] and r.get("simultaneous_steps_relaxed", 0) > 0, "T7 binaries were needed and used")
#     holding 245.5 V needs 75 kW less injection for 1 h. Curtailment alone is 75 kWh; cycling the battery
#     through its losses absorbs a little more (record item D-1), so tier B is at most 75 and not far below it
ok(close(r["tiers"]["A"], 0.0) and 65.0 < r["tiers"]["B"] <= 75.0 + 1e-3, "T7 tier B: %s" % r["tiers"])
invariants(pl, st, d, r, "T7")

# --- T8 envelope: import capped below the no-action import; the battery covers it, then the cap is infeasible
st = one_bus(K=4, envelope=True); pl = PL.Planner(st)
d = dyn1(4, 230.0, e0=500.0, ev=0.0, imp_env=np.full(4, 950.0), exp_env=np.full(4, 0.0))
r = pl.solve(d)
ok(r["ok"] and not r["relaxed_hard_rows"] and (r["imp"] <= 950.0 + 1e-6).all() and (r["p"] >= 50.0 - 1e-5).all(), "T8 battery holds the import envelope")
d = dyn1(4, 230.0, e0=500.0, ev=0.0, imp_env=np.full(4, 800.0), exp_env=np.full(4, 0.0))
r = pl.solve(d)
ok(r["ok"] and r["relaxed_hard_rows"] and close(r["tiers"]["H2"], 100.0 * 1.0, 1e-4), "T8 envelope short by 100 kW for 1 h: %s" % r["tiers"])

# --- T9 C5-NV: no voltage rows, so the dip is ignored and nothing is curtailed
st = one_bus(K=8, voltage_rows=False); pl = PL.Planner(st); d = dyn1(8, 0.0, e0=0.0); d.pop("V0"); d.pop("m")
r = pl.solve(d)
ok(r["ok"] and close(r["tiers"]["B"], 0.0) and [s["tier"] for s in r["stages"]] == ["B", "C"], "T9 no voltage tier")

# --- T10 tier C: reserve and tariff. Cheap first half, dear second half, reserve 50 kWh at the end
K = 8; price = np.r_[np.full(4, 0.05), np.full(4, 0.30)]
st = one_bus(K=K, dt=1.0, P=50.0, E=(0.0, 200.0)); pl = PL.Planner(st)
d = dyn1(K, 230.0, e0=0.0, ev=0.0, price=price, rho=0.0, omega=10.0, reserve=[50.0])
r = pl.solve(d)
ok(r["ok"] and r["e"][0, -1] >= 50.0 - 1e-5 and r["sig"][0] < 1e-6, "T10 reserve met")
ok(r["p"][0, :4].sum() < -1e-3 and r["p"][0, 4:].sum() > 1e-3, "T10 charges when cheap and discharges when dear")
invariants(pl, st, d, r, "T10")

# --- T13 load shed is the only lever: 1 V short needs 50 kW; the 30 % limit binds at 45 kW
st = one_bus(K=4, P=0.0, Kdr=[[0.02]]); pl = PL.Planner(st)
d = dyn1(4, 222.0, e0=0.0, ev=0.0, load_fc=np.full((1, 4), 200.0)); r = pl.solve(d)
ok(r["ok"] and close(r["tiers"]["A"], 0.0) and close(r["tiers"]["B"], 50.0, 1e-3) and close(r["r"].max(), 50.0, 1e-3), "T13 50 kW of load shed lifts 1 V: %s" % r["tiers"])
invariants(pl, st, d, r, "T13")
d = dyn1(4, 222.0, e0=0.0, ev=0.0, load_fc=np.full((1, 4), 150.0)); r = pl.solve(d)
ok(r["ok"] and close(r["tiers"]["A"], 0.1, 1e-4) and close(r["tiers"]["B"], 45.0, 1e-3), "T13 the 30 %% limit binds: %s" % r["tiers"])

# --- T14 lower back-off: hard row at 216.5 V, EV can lift 216.2 V by 0.16 V only, so 0.14 V x 1 h stays outside
st = one_bus(K=4, P=0.0); pl = PL.Planner(st)
d = dyn1(4, 216.2, e0=0.0, ev=10.0, m=1.0, beta_lo=0.5); r = pl.solve(d)
ok(r["ok"] and r["relaxed_hard_rows"] and close(r["tiers"]["H1"], 0.14, 1e-4), "T14 back-off raises the hard row: %s" % r["tiers"])
invariants(pl, st, d, r, "T14")
r = pl.solve(dyn1(4, 216.2, e0=0.0, ev=10.0, m=1.0, beta_lo=0.0))
ok(r["ok"] and not r["relaxed_hard_rows"], "T14 without the back-off the hard row is met")

# --- T15 upper hard row uses V0_hi and the upper back-off: 252.8 V against 253 - 0.5 needs 15 kW of PV curtailed
st = one_bus(K=4, P=0.0, Kpv=[[0.02]], pv_buses=[]); pl = PL.Planner(st)
d = dyn1(4, 250.0, e0=0.0, ev=0.0, V0_hi=252.8, beta_hi=0.5, pv_fc=np.full((1, 4), 100.0)); r = pl.solve(d)
ok(r["ok"] and not r["relaxed_hard_rows"] and close(r["cpv"].min(), 15.0, 1e-4) and close(r["tiers"]["B"], 15.0, 1e-3), "T15 15 kW curtailed in every step: %s" % r["tiers"])
invariants(pl, st, d, r, "T15")
d = dyn1(4, 250.0, e0=0.0, ev=0.0, V0_hi=252.8, beta_hi=0.5, pv_fc=np.full((1, 4), 5.0)); r = pl.solve(d)
ok(r["ok"] and r["relaxed_hard_rows"] and close(r["tiers"]["H1"], 0.2, 1e-4) and close(r["cpv"].min(), 5.0, 5e-3), "T15 PV limit binds; 0.2 V x 1 h outside: %s" % r["tiers"])
#     PV-bus target: 247 V, at most 50 kW to curtail (1 V), so 0.5 V x 1 h stays above 245.5 V
st = one_bus(K=4, P=0.0, Kpv=[[0.02]], pv_buses=[0]); pl = PL.Planner(st)
d = dyn1(4, 247.0, e0=0.0, ev=0.0, pv_fc=np.full((1, 4), 50.0)); r = pl.solve(d)
ok(r["ok"] and close(r["tiers"]["A"], 0.5, 1e-4) and close(r["tiers"]["B"], 50.0, 1e-3), "T15 PV-bus target shortfall: %s" % r["tiers"])
invariants(pl, st, d, r, "T15b")

# --- T16 export: the campus exports 100 kW; export is paid less than import costs; envelopes on both sides
st = one_bus(K=4, dt=1.0, P=50.0, E=(0.0, 400.0), envelope=True); pl = PL.Planner(st)
d = dyn1(4, 230.0, e0=0.0, ev=0.0, pnet=np.full(4, -100.0), price_exp=0.05, imp_env=np.zeros(4), exp_env=np.full(4, 200.0), p_prev=[20.0], rho=0.01)
r = pl.solve(d)
ok(r["ok"] and not r["relaxed_hard_rows"] and close(r["exp"].min(), 100.0, 1e-5) and np.abs(r["p"]).max() < 1e-6, "T16 exporting inside the envelope, battery idle: %s" % r["tiers"])
invariants(pl, st, d, r, "T16")
d["exp_env"] = np.full(4, 60.0); r = pl.solve(d)
ok(r["ok"] and not r["relaxed_hard_rows"] and (r["exp"] <= 60.0 + 1e-6).all() and (r["p"] <= -40.0 + 1e-5).all(), "T16 the export envelope makes the battery charge 40 kW")
invariants(pl, st, d, r, "T16b")

# --- T17 measured energy just outside the effective limits is accepted; far outside is refused
st = one_bus(K=4, E=(100.0, 400.0)); pl = PL.Planner(st)
r = pl.solve(dyn1(4, 230.0, e0=97.0)); ok(r["ok"] and r["e"].min() >= 97.0 - 1e-6, "T17 within 1 % of capacity")
for e0 in (20.0, 405.0):
    try:
        pl.solve(dyn1(4, 230.0, e0=e0)); ok(False, "T17 should refuse e0 = %s" % e0)
    except ValueError:
        ok(True, "")

# --- T18 the time budget covers the whole re-plan
st, d = None, None
pl = PL.Planner(one_bus(K=4, P=100.0, E=(0.0, 100.0), Kpv=[[0.02]], pv_buses=[0]))
dd = dyn1(4, 247.0, e0=100.0, ev=0.0, pv_fc=np.full((1, 4), 300.0))
t0 = time.perf_counter(); r = pl.solve(dd, time_budget=0.02)
ok(not r["ok"] or time.perf_counter() - t0 < 1.0, "T18 a tiny budget fails cleanly")
for bad in (0.0, -1.0, float("nan")):
    try:
        pl.solve(dd, time_budget=bad); ok(False, "T18 should refuse")
    except ValueError:
        ok(True, "")

# --- T11 input checks
for bad in ({"e0": [np.nan]}, {"ev_fc": -np.ones(8)}, {"m": 40.0}, {"p_tou": np.full((1, 8), 500.0)}, {"price_exp": 0.2}, {"beta_lo": 8.0}):
    dd = dyn1(8, 230.0); dd.update(bad)
    try:
        PL.Planner(one_bus()).solve(dd); ok(False, "should refuse %s" % list(bad))
    except ValueError:
        ok(True, "")

# --- T12 campus-size synthetic instance: 9 buses, 7 batteries, 12 loads, 3 PV groups, 108 steps
def campus(seed, stress):
    rng = np.random.default_rng(seed)
    dt = PL.horizon(); K = len(dt); B, J, G, P = 9, 7, 12, 3
    pmax = np.array([400.0, 150, 150, 150, 220, 50, 50]); cap = np.array([600.0, 500, 500, 400, 600, 400, 325])
    common = 0.012
    st = {"dt": dt, "pmax": pmax, "emin": 0.105 * cap, "emax": 0.95 * cap,
          "Kb": common + rng.uniform(0.0, 0.016, (B, J)), "Kev": common + rng.uniform(0.0, 0.016, B),
          "Kdr": common + rng.uniform(0.0, 0.016, (B, G)), "Kpv": common + rng.uniform(0.0, 0.016, (B, P)), "pv_buses": [3, 4, 8]}
    t = np.concatenate([[0.0], np.cumsum(dt)[:-1]])
    hod = np.mod(8.0 + t, 24.0)
    dip = stress * np.exp(-0.5 * ((hod - 19.0) / 1.5) ** 2)
    V0 = 226.0 - dip[None, :] - rng.uniform(0.0, 1.5, (B, 1)) + rng.normal(0.0, 0.2, (B, K))
    tou = np.zeros((J, K)); tou[:, (hod >= 7) & (hod < 22)] = 0.05 * pmax[:, None]
    d = {"e0": 0.5 * cap, "p_prev": tou[:, 0], "p_tou": tou, "V0": V0, "V0_hi": V0 + 0.3, "beta_lo": 0.5, "beta_hi": 0.5, "m": 7.0,
         "ev_fc": np.where((hod >= 9) & (hod < 21), 180.0, 20.0), "load_fc": rng.uniform(20.0, 60.0, (G, K)),
         "pv_fc": np.maximum(0.0, 90.0 * np.sin((hod - 6.0) / 12.0 * np.pi))[None, :] * np.ones((P, 1)),
         "pnet": rng.uniform(900.0, 1500.0, K), "price": np.where((hod >= 7) & (hod < 22), 0.12503, 0.10403),
         "reserve": 0.3 * cap, "omega": 1.0, "rho": 1e-4}
    return st, d
for seed, stress in ((1, 4.0), (2, 9.0), (3, 13.0)):
    st, d = campus(seed, stress); pl = PL.Planner(st)
    r = pl.solve(d)
    ok(r["ok"], "T12 seed %d solves" % seed)
    invariants(pl, st, d, r, "T12 seed %d" % seed)
    r2 = PL.Planner(st).solve(d)
    ok(all(np.array_equal(r[k], r2[k]) for k in ("p", "e", "cev", "r", "cpv", "V")) and r["tiers"] == r2["tiers"], "T12 seed %d repeat solve is bit-identical" % seed)
    if "--timing" in sys.argv:
        print("   campus seed %d stress %.0f V: %.2f s, vars %d rows %d, tiers %s, relaxed %s, binaries %s" % (
            seed, stress, r["seconds"], r["n_vars"], r["n_rows"], {k: round(v, 3) for k, v in r["tiers"].items()}, r["relaxed_hard_rows"], r["binaries_used"]))

# --- tightening
rng = np.random.default_rng(7)
N = 40000
lead = rng.uniform(0.0, 48.0, N); tod = rng.uniform(0.0, 24.0, N)
sd = np.where(lead < 1, 0.2, np.where(lead < 4, 0.5, np.where(lead < 24, 1.0, 2.0)))
res = rng.normal(0.0, 1.0, N) * sd
tab = TG.calibrate(res, lead, tod, cap_lo=7.0)
ok(tab["beta_lo"].shape == (4, 4) and (np.diff(tab["beta_lo"].mean(axis=1)) > 0).all(), "back-off grows with lead time")
ok(np.abs(tab["beta_lo"][2] - 1.645).max() < 0.25, "5 %% quantile of a unit normal recovered: %s" % tab["beta_lo"][2])
hb = TG._band(lead, TG.LEAD_EDGES_H); db = TG._band(tod, TG.TOD_EDGES_H)
lo_share, hi_share = TG.exceedance(res, tab["beta_lo"][hb, db], tab["beta_hi"][hb, db])
ok(lo_share <= 0.05 + 1e-12 and hi_share <= 0.05 + 1e-12 and lo_share > 0.04, "in-sample exceedance at or just under alpha: %.4f %.4f" % (lo_share, hi_share))
capd = TG.calibrate(res, lead, tod, cap_lo=1.0)
ok(capd["beta_lo"].max() == 1.0 and capd["beta_hi"].max() <= 7.5, "caps applied")
pooled = TG.calibrate(res, lead, tod, cap_lo=7.0, alpha=0.01, pool_tod=True)
ok(pooled["pooled"].all() and (pooled["beta_lo"] == pooled["beta_lo"][:, :1]).all() and (pooled["beta_lo"] >= tab["beta_lo"].min(axis=1, keepdims=True)).all(), "alpha 0.01 pooled over time of day and larger")
ok(TG.calibrate(res[:5000], lead[:5000], tod[:5000], cap_lo=7.0, min_n=60)["pooled"][0].all(), "thin cells fall back to the lead band")
blo, bhi = TG.lookup(tab, 17.0, PL.horizon())
ok(len(blo) == 108 and blo[0] == tab["beta_lo"][0, 2] and blo[3] == tab["beta_lo"][0, 2], "lookup: first hour, lead band 0, block 12 to 18")
ok(blo[4] == tab["beta_lo"][1, 3], "lookup: 18:00 is lead band 1, block 18 to 24")
ok(blo[96] == max(tab["beta_lo"][3, 2], tab["beta_lo"][3, 3]), "lookup: a 2-hour tail step takes the larger of the blocks it touches")
ok(blo[-1] == tab["beta_lo"][3, 2] and bhi[0] == tab["beta_hi"][0, 2], "lookup: last step and upper side")
r3 = np.r_[np.linspace(-3.0, 9.0, 1000)]            # asymmetric residuals: lower 5 % near -2.4, upper 95 % near 8.4
t3 = TG.calibrate(r3, np.full(1000, 0.5), np.full(1000, 3.0), cap_lo=7.0, min_n=1000, lead_edges=(0.0, 1.0), tod_edges=(0.0, 24.0))
ok(abs(t3["beta_lo"][0, 0] - 2.4) < 0.02 and t3["beta_hi"][0, 0] == 7.5, "lower side from the lower tail; upper side capped at 7.5 V, not at cap_lo")
t4 = TG.calibrate(r3 - 8.0, np.full(1000, 0.5), np.full(1000, 3.0), cap_lo=7.0, min_n=1000, lead_edges=(0.0, 1.0), tod_edges=(0.0, 24.0))
ok(t4["beta_lo"][0, 0] == 7.0 and abs(t4["beta_hi"][0, 0] - 0.4) < 0.02, "lower cap; a mostly negative residual gives a small upper back-off")
t5 = TG.calibrate(r3 + 4.0, np.full(1000, 0.5), np.full(1000, 3.0), cap_lo=7.0, min_n=1000, lead_edges=(0.0, 1.0), tod_edges=(0.0, 24.0))
ok(t5["beta_lo"][0, 0] == 0.0, "a residual that is never negative needs no lower back-off")
hb2 = TG._band([0.0, 0.99, 1.0, 3.99, 4.0, 23.99, 24.0, 48.0], TG.LEAD_EDGES_H); db2 = TG._band([0.0, 5.99, 6.0, 11.99, 12.0, 18.0, 23.99], TG.TOD_EDGES_H)
ok(list(hb2) == [0, 0, 1, 1, 2, 2, 3, 3] and list(db2) == [0, 0, 1, 1, 2, 3, 3], "band edges")
u = {"beta_lo": np.arange(16.0).reshape(4, 4), "beta_hi": 20.0 - np.arange(16.0).reshape(4, 4), "lead_edges": TG.LEAD_EDGES_H, "tod_edges": TG.TOD_EDGES_H}
l2, h2 = TG.lookup(u, 5.9, PL.horizon())
ok(l2[0] == 1.0 and h2[0] == 20.0 and l2[3] == 1.0 and l2[4] == 5.0, "lookup off the grid: a step that crosses 06:00 takes the larger cell on each side")
ok(TG.calibrate(res, lead, tod, cap_lo=7.0, alpha=0.01)["pooled"].all(), "alpha 0.01 pools over time of day by default")
ok(TG.exceedance([-2.0, 0.0, 3.0, 0.5], 1.0, 2.0) == (0.25, 0.25), "exceedance counts each side")
for bad in (lambda: TG.calibrate(np.r_[res[:999], np.nan], lead[:1000], tod[:1000], cap_lo=7.0), lambda: TG.calibrate(res, np.where(lead > 47, np.nan, lead), tod, cap_lo=7.0),
            lambda: TG.lookup(u, 0.0, np.full(50, 1.0)), lambda: TG.exceedance([], 1.0, 1.0)):
    try:
        bad(); ok(False, "should refuse")
    except ValueError:
        ok(True, "")
try:
    TG.calibrate(res[:50], lead[:50], tod[:50], cap_lo=7.0); ok(False, "should refuse thin data")
except ValueError:
    ok(True, "")
# tier order: services first cuts only as far as the hard rows need
for order, want in (("target_first", 100.0), ("services_first", 0.0)):
    st = one_bus(tier_order=order)
    pl = PL.Planner(st)
    r = pl.solve(dyn1(8, 221.0, e0=0.0, ev=200.0))
    ok(r["ok"] and abs(r["cev"].max() - want) < 1e-3 and r["tier_order"] == order,
       "%s: EV curtailed %.1f kW for a target 2 V above a voltage that meets the hard rows" % (order, r["cev"].max()))
    if order == "services_first":
        ok(abs(r["tiers"]["A"] - 2.0 * 8 * 0.25) < 1e-3, "services_first leaves the target shortfall (2 V over 2 h)")
r = PL.Planner(one_bus(tier_order="services_first")).solve(dyn1(8, 214.0, e0=0.0, ev=200.0))
ok(r["ok"] and abs(r["cev"].max() - 100.0) < 1e-3, "services_first still cuts what the hard rows need (2 V below 216 V)")
try:
    PL.Planner(one_bus(tier_order="other")); ok(False, "an unknown order is refused")
except ValueError:
    ok(True, "")
# import gains (dev10): a kW of battery discharge removes g_b kW of import, so the envelope takes 50 / g_b kW
st = one_bus(K=4, envelope=True, import_gain={"bess": 0.8, "ev": 1.0, "dr": 1.0}); pl = PL.Planner(st)
d = dyn1(4, 230.0, e0=500.0, ev=0.0, imp_env=np.full(4, 950.0), exp_env=np.full(4, 0.0))
r = pl.solve(d)
ok(r["ok"] and not r["relaxed_hard_rows"] and (r["p"] >= 62.5 - 1e-5).all() and (r["imp"] <= 950.0 + 1e-6).all(),
   "gain 0.8: the battery discharges 62.5 kW to remove 50 kW of import (min %.3f kW)" % r["p"].min())
invariants(pl, st, d, r, "gains")
for bad in ({"bess": 0.0}, {"ev": 1.6}):
    try:
        PL.Planner(one_bus(import_gain=bad)); ok(False, "gains outside (0, 1.5] are refused")
    except ValueError:
        ok(True, "")
# fallback (dev10): tier C fails; the plan of the tiers already solved is returned and the stop is reported
st = one_bus(); pl = PL.Planner(st); d = dyn1(8, 221.0, e0=0.0, ev=200.0)
r0 = pl.solve(d)
real_milp, calls = PL.milp, []
def failing_milp(c, *a_, **k_):
    calls.append(1)
    res = real_milp(c, *a_, **k_)
    if len(calls) == len(r0["stages"]):                                  # the last tier, C
        res.success, res.status = False, 1
    return res
PL.milp = failing_milp
try:
    r = pl.solve(d)
finally:
    PL.milp = real_milp
ok(r["ok"] and r["stopped_at"] == "C" and r["stages"][-1]["tier"] == "C" and not r["stages"][-1]["ok"],
   "a failed tier C leaves the plan of tiers A and B: %s" % [(s_["tier"], s_["status"]) for s_ in r["stages"]])
ok(close(r["tiers"]["A"], r0["tiers"]["A"], 1e-5) and close(r["tiers"]["B"], r0["tiers"]["B"], 1e-3),
   "the fallback plan keeps tiers A and B at their optimum (%s; the full cascade's B carries its lock tolerance)"
   % r["tiers"])
ok(r0["stopped_at"] is None, "a full cascade reports no stop")
calls.clear()
def failing_first(c, *a_, **k_):
    calls.append(1)
    res = real_milp(c, *a_, **k_)
    if len(calls) == 1:
        res.success, res.status = False, 1
    return res
PL.milp = failing_first
try:
    r = pl.solve(d)
finally:
    PL.milp = real_milp
ok(not r["ok"] and r["stopped_at"] is None, "a failure of the first tier still fails the solve")
# evening reserve (dev11): stored energy kept through a window unless its shortfall is cheaper than the energy's use
st = one_bus(K=8, evening_reserve=True); pl = PL.Planner(st)
base = dict(e0=500.0, ev=0.0, price=np.full(8, 0.10), rho=0.0)
r0 = PL.Planner(one_bus(K=8)).solve(dyn1(8, 230.0, **base))
ok(r0["ok"] and r0["e"][0, -1] < 300.0, "without the reserve the flat price sells the energy (%.1f kWh left)" % r0["e"][0, -1])
req = np.r_[np.zeros(4), np.full(4, 480.0)]
cost = np.r_[np.zeros(4), np.full(4, 1.0 * 0.25 / 1.0)]
r = pl.solve(dyn1(8, 230.0, eve_req=req, eve_cost=cost, **base))
ok(r["ok"] and (r["e"][0, 4:] >= 480.0 - 1e-6).all() and r["sev"].max() < 1e-6,
   "priced above the energy's value, the reserve holds 480 kWh through steps 4 to 7 (min %.2f)" % r["e"][0, 4:].min())
ok(abs(r["e"][0, 3] - 480.0) < 1e-6 or r["e"][0, 3] >= 480.0, "the energy above the reserve may still be sold before")
invariants(pl, st, dyn1(8, 230.0, eve_req=req, eve_cost=cost, **base), r, "evening")
r2 = pl.solve(dyn1(8, 230.0, eve_req=req, eve_cost=np.r_[np.zeros(4), np.full(4, 1e-3)], **base))
ok(r2["ok"] and r2["sev"].max() > 1.0 and np.allclose(r2["sev"][4:], np.maximum(0.0, 480.0 - r2["e"][0, 4:]), atol=1e-6),
   "priced below the energy's value, the shortfall is taken and reported (%.1f kWh)" % r2["sev"].max())
r3 = pl.solve(dyn1(8, 230.0, **base))
ok(r3["ok"] and abs(r3["tiers"]["C"] - r0["tiers"]["C"]) < 1e-6, "with no requirement the rows change nothing")
try:
    pl.solve(dyn1(8, 230.0, eve_req=np.full(8, 2000.0), eve_cost=cost, **base)); ok(False, "a requirement above emax is refused")
except ValueError:
    ok(True, "")
# hedged target tier (dev13): tiers A and B keep their optima; AH then holds energy for a hedged later need
for order in ("services_first", "target_first"):
    hb = np.r_[np.zeros(4), np.full(4, 3.0)]                    # hedge only on the last hour
    kw = dict(e0=60.0, ev=0.0, price=np.r_[np.full(4, 0.125), np.full(4, 0.10)], rho=0.0)
    r0 = PL.Planner(one_bus(K=8, tier_order=order)).solve(dyn1(8, 224.0, **kw))
    plh = PL.Planner(one_bus(K=8, tier_order=order, hedge=True))
    rh = plh.solve(dyn1(8, 224.0, beta_hedge=np.broadcast_to(hb, (1, 8)), **kw))
    ok(r0["ok"] and rh["ok"] and "AH" not in r0["tiers"] and "AH" in rh["tiers"], "%s: AH appears only with the hedge" % order)
    want = ["B", "A", "AH", "C"] if order == "services_first" else ["A", "B", "AH", "C"]
    ok([s_["tier"] for s_ in rh["stages"]] == want, "%s: stage order %s" % (order, [s_["tier"] for s_ in rh["stages"]]))
    ok(close(r0["tiers"]["A"], rh["tiers"]["A"], 1e-6) and close(r0["tiers"]["B"], rh["tiers"]["B"], 1e-6),
       "%s: the hedge leaves tiers A and B at their optima" % order)
    ok(r0["pd"][0, :4].sum() * 0.25 > 50.0 and rh["pd"][0, :4].sum() * 0.25 < 1e-3,
       "%s: without the hedge the dearer hours take the energy (%.1f kWh); with it none is sold there (%.4f kWh)"
       % (order, r0["pd"][0, :4].sum() * 0.25, rh["pd"][0, :4].sum() * 0.25))
    v0h = 224.0 + 0.02 * r0["p"][0]                             # the no-hedge plan's voltage, hedged shortfall recomputed
    ah0 = (0.25 * np.maximum(0.0, 216.0 + 7.0 + hb - v0h)).sum()
    ahh = (0.25 * np.maximum(0.0, 216.0 + 7.0 + hb - rh["V"][0])).sum()
    ok(close(ahh, rh["tiers"]["AH"], 1e-5) and ahh < ah0 - 0.1 and close(rh["sH"].sum() * 0.25, ahh, 1e-5),
       "%s: AH recomputed (%.4f V h) and below the no-hedge plan's hedged shortfall (%.4f V h)" % (order, ahh, ah0))
    ok(rh["tiers"]["C"] >= r0["tiers"]["C"] - 1e-9, "%s: the hedge costs, never saves (C %.4f against %.4f)" % (order, rh["tiers"]["C"], r0["tiers"]["C"]))
# beta_hedge = 0: the hedged rows repeat the target rows; AH equals A and cost is unchanged
st, d = campus(2, 9.0)
r0 = PL.Planner(st).solve(d)
st_h = dict(st, hedge=True); pl_h = PL.Planner(st_h)
r1 = pl_h.solve(dict(d, beta_hedge=0.0))
ok(r1["ok"] and close(r1["tiers"]["AH"], r1["tiers"]["A"], 1e-4) and close(r1["tiers"]["C"], r0["tiers"]["C"], 1e-6 * max(1.0, abs(r0["tiers"]["C"]))),
   "beta_hedge 0: AH = A (%.4f, %.4f) and C unchanged" % (r1["tiers"]["AH"], r1["tiers"]["A"]))
# campus with a lead-shaped hedge: every invariant still holds and AH is recomputed from the levers
bh = np.r_[np.zeros(4), np.full(len(PL.horizon()) - 4, 2.5)]
dh = dict(d, beta_hedge=np.broadcast_to(bh, (9, len(bh))))
r2 = pl_h.solve(dh)
ok(r2["ok"], "campus with the hedge solves")
invariants(pl_h, st_h, dh, r2, "campus hedge")
dtc = PL.horizon()
ah2 = (dtc * np.maximum(0.0, 216.0 + 7.0 + bh[None, :] - r2["V"])).sum()
ah0 = (dtc * np.maximum(0.0, 216.0 + 7.0 + bh[None, :] - r0["V"])).sum()
ok(close(ah2, r2["tiers"]["AH"], 1e-4) and ah2 <= ah0 + 1e-6, "campus: AH recomputed (%.3f V h), at or below the no-hedge plan's (%.3f)" % (ah2, ah0))
ok(close(r2["tiers"]["A"], r0["tiers"]["A"], 1e-4) and close(r2["tiers"]["B"], r0["tiers"]["B"], 1e-3), "campus: A and B unchanged by the hedge")
for bad, why in (({}, "missing beta_hedge"), ({"beta_hedge": 25.0}, "hedged target above 245.5 V"), ({"beta_hedge": -1.0}, "negative beta_hedge")):
    try:
        pl_h.solve(dict(d, **bad)); ok(False, "should refuse: " + why)
    except ValueError:
        ok(True, "")
try:
    PL.Planner(one_bus(hedge=True, voltage_rows=False)); ok(False, "hedge without voltage rows is refused")
except ValueError:
    ok(True, "")
# shadow prices of stored energy (dev16): the plan is unchanged; each price equals the fall of tier A per kWh more
# stored at the start, read by re-solving with e0 raised (a finite difference, which holds while the basis holds)
for seed, stress in ((2, 9.0), (5, 9.0), (2, 6.0)):
    st, d = campus(seed, stress)
    st = dict(st, hedge=True, tier_order="services_first"); d = dict(d, beta_hedge=np.zeros((9, len(PL.horizon()))))
    r0 = PL.Planner(st).solve(d)
    st_p = dict(st, shadow_prices=True); pl_p = PL.Planner(st_p)
    rp = pl_p.solve(d)
    ok(r0["mu_e0"] is None and rp["ok"] and rp["mu_e0"] is not None and len(rp["mu_e0"]) == len(d["e0"]),
       "campus %d/%.0f: prices only with the option, one per battery" % (seed, stress))
    ok(np.array_equal(np.asarray(r0["p"]), np.asarray(rp["p"])) and r0["tiers"] == rp["tiers"],
       "campus %d/%.0f: the plan is the same with and without prices" % (seed, stress))
    chk = rp["mu_check"]
    ok(chk["status"] == 0 and close(chk["lp_value"], chk["tier_value"], 1e-6 + 1e-6 * abs(chk["tier_value"])),
       "campus %d/%.0f: linprog reproduces tier A (%.6f, %.6f)" % (seed, stress, chk["lp_value"], chk["tier_value"]))
    A0 = rp["tiers"]["A"]
    e0 = np.asarray(d["e0"], float)
    worst, tested = 0.0, 0
    for j in range(len(e0)):
        mu = rp["mu_e0"][j]
        if e0[j] + 2.0 > np.asarray(st["emax"], float)[j]:
            continue
        diffs = []
        for de in (0.5, 1.0):
            e1 = e0.copy(); e1[j] += de
            r1 = pl_p.solve(dict(d, e0=e1))
            diffs.append((A0 - r1["tiers"]["A"]) / de)
        if abs(diffs[0] - diffs[1]) > 1e-4:                       # the basis changed within 1 kWh: not comparable
            continue
        tested += 1
        worst = max(worst, abs(diffs[0] - mu))
    ok(tested >= 1 and worst < 1e-4, "campus %d/%.0f: prices equal the fall of tier A per kWh of e0 (%d batteries, "
       "largest difference %.1e V h per kWh)" % (seed, stress, tested, worst))
    ok(all(m_ >= 0.0 for m_ in rp["mu_e0"]), "campus %d/%.0f: prices are not negative" % (seed, stress))
try:
    PL.Planner(one_bus(shadow_prices=True, voltage_rows=False)); ok(False, "prices without voltage rows are refused")
except ValueError:
    ok(True, "")
print("test_ch6_planner: %d checks passed" % n_ok)

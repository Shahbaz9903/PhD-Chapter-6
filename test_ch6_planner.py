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
    """Recompute every row and tier from the returned arrays, independently of the model matrices."""
    dt, eta = np.asarray(st["dt"], float), st.get("eta", 0.95)
    e_prev = np.concatenate([np.asarray(d["e0"], float)[:, None], r["e"][:, :-1]], axis=1)
    ok(np.abs(r["e"] - e_prev - dt * (eta * r["pc"] - r["pd"] / eta)).max() < 1e-6, tag + ": energy balance")
    ok((r["pc"] > -1e-9).all() and (r["pd"] > -1e-9).all() and (r["pc"] <= np.asarray(st["pmax"])[:, None] + 1e-7).all()
       and (r["pd"] <= np.asarray(st["pmax"])[:, None] + 1e-7).all(), tag + ": power limits")
    ok((r["e"] >= np.minimum(st["emin"], d["e0"])[:, None] - 1e-6).all() and (r["e"] <= np.maximum(st["emax"], d["e0"])[:, None] + 1e-6).all(), tag + ": energy limits")
    ok((r["cev"] <= 0.8 * np.asarray(d["ev_fc"]) + 1e-7).all() and (r["cev"] > -1e-9).all(), tag + ": EV limit")
    u = (r["p"] - d["p_tou"]).sum(axis=0) + r["cev"] + r["r"].sum(axis=0) - r["cpv"].sum(axis=0)
    ok(np.abs(r["imp"] - r["exp"] - (np.asarray(d["pnet"]) - u)).max() < 1e-6, tag + ": feeder-head balance")
    if pl.voltage_rows:
        b_lo = np.broadcast_to(np.asarray(d.get("beta_lo", 0.0), float), r["V"].shape)
        sT = np.maximum(0.0, 216.0 + d["m"] - r["V"])
        ok(close((dt * sT).sum() + (dt * np.maximum(0.0, r["V_hi"][pl.pv_buses] - 245.5)).sum(), r["tiers"]["A"], 1e-4), tag + ": tier A recomputed")
        if not r["relaxed_hard_rows"]:
            ok((r["V"] >= 216.0 + b_lo - 1e-6).all() and (r["V_hi"] <= 253.0 + 1e-6).all(), tag + ": hard rows")
    ok(close((dt * (r["cev"] + r["r"].sum(axis=0) + r["cpv"].sum(axis=0))).sum(), r["tiers"]["B"], 1e-6), tag + ": tier B recomputed")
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
for V0, e0, ev in (([221.0, 222.0], 40.0, 50.0), ([222.5, 220.0], 20.0, 100.0), ([224.0, 221.0], 0.0, 60.0), ([219.0, 219.0], 500.0, 0.0)):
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

# --- T11 input checks
for bad in ({"e0": [np.nan]}, {"ev_fc": -np.ones(8)}, {"m": 40.0}, {"p_tou": np.full((1, 8), 500.0)}):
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
try:
    TG.calibrate(res[:50], lead[:50], tod[:50], cap_lo=7.0); ok(False, "should refuse thin data")
except ValueError:
    ok(True, "")
print("test_ch6_planner: %d checks passed" % n_ok)

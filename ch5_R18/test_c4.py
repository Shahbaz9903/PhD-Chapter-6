"""test_c4.py - Synthetic tests of C4 and C4-OPT (vr_c4.py), release R14
(R15: C11; R16: C7 with three cost classes, C12 to C15).

The tests use a linear plant built from the measured 7 MVA, PV x1 matrix:
    V_b(t) = base_b(t) + sum_l K_bl inj_l(t)
The controller is driven exactly as the adapter drives it: it sees the
previous minute's final voltages, is called after the TOU schedule has set
bg(t), and receives commit_applied() with the deviations actually applied.
Thermal levers are disabled here (enable_hvac=False); they are exercised
end-to-end in test_adapter_mock.py against the real surface.

Tests
  C1 Requirement sizing: with no action, r_uv equals (222 + 1) V minus the
     measured voltage at every bus.
  C1b Requirement every minute of a closed-loop run with battery, EV and DR
     action and a moving TOU schedule: r_uv equals 223 V minus V_unc, with
     V_unc recomputed independently from the plant's previous voltage, the
     shaped schedule, the previous applied battery power and the previous EV
     and DR cuts.
  C2 Closed loop: a 6 V sag is held at or above 223 V (within 0.15 V) once
     C4 has responded. The requirement does not withdraw itself: the
     residual stays within the allocation tolerance (0.05 V) while the sag
     lasts.
  C3 Feed-forward: a fleet charging step of 1,170 kW is shaped. Every
     minute's drop is at least the 5 % floor ramp and at most the scheduled
     step, and the shaped schedule completes within 20 minutes. At the step
     minute C4 holds 223 V without engaging a lever (the shaped schedule is
     its background). C4xF holds it by engaging: its requirement already
     contains the scheduled change, and suspension is the cheapest lever.
     When the floor ramp outruns the voltage headroom, C4 then engages and
     suspends part of the shaped charging, so voltage has priority over the
     schedule. Both stay at or above 223 V throughout. Feed-forward and
     allocation overlap; the ablation measures by how much.
  C3c Ramp-feasible allocation: in every engaged minute of C3b, each battery
     command equals its shaped schedule plus its allocation (the command
     conditioner's 10 %/min ramp never clips it). Before the ramp caps were
     added, C3b failed at 222.79 V because the greedy moved suspension
     between units faster than the ramp allows.
  C4 PV recovery: curtailment at bus 17 raises a PV requirement. C4 charges
     batteries (direction -1), SBRC first by volts per kW. Undervoltage at
     another bus takes precedence.
  C5 Release: after the requirement ends, HOLD lasts exactly 5 minutes.
     Batteries then return at no more than 10 % of rating per minute, then
     follow the schedule exactly.
  C6 Ablations: C4xF follows the TOU schedule unshaped; C4xP never raises a
     PV requirement; C4xZ sizes r_uv as C3: in every minute, r_uv equals
     severity x (C3 action threshold - C3's filtered uncontrolled voltage)
     when the front end is in UNDERVOLTAGE, and is empty otherwise. C4xS
     (pv_restore False) omits the curtailment restore term.
  C9 State of charge (review finding 1): when a discharging battery reaches
     its floor (discharge headroom 0, TOU command ramping down), the shaped
     schedule never exceeds the headroom, the requirement at the latch minute
     equals the true gap, and C4 is not worse than C4xF.
  C10 HOLD (review finding 4): held allocations never take a battery beyond
     its SoC headroom or rating, and a held suspension does not become active
     discharge when the schedule changes sign.
  C11 Enterprise 1 in winter (R15 review), with the real F_b surface: the
     surface prices winter Enterprise 1 sheds at 120 minutes only. With
     ent1_duration_retry False (C3's behaviour) the lever is refused for
     duration; with it True it is offered, priced at 120 minutes, with the
     surface's own magnitude. In summer the flag changes nothing.
  C7 C4-OPT: on a single-bus instance the MILP equals the analytic optimum
     (fill levers in order of cost per volt). On 200 random multi-bus
     instances, asked for the coverage the greedy actually achieved, it is
     feasible and never costlier (the greedy's allocation is feasible for
     that problem). The greedy stops within 0.05 V of a requirement, so
     the comparison uses its achieved coverage.
  C8 Determinism: two identical closed-loop runs give identical commands.
  C12 (R16) Storage before service curtailment, one minute at bus 17: with
     an SBRC battery able to cover the need and the EV chargers available,
     C4 and C4-OPT take the battery and leave the chargers, although the EV
     sensitivity there is higher (0.032 against 0.028 V/kW). C4xM (one class)
     takes the chargers first. When the battery cannot cover the need, the
     chargers make up the rest.
  C13 (R16) Closed loop, 120-minute sag of 5 V with every battery able to
     discharge: C4 and C4xM both hold 223 V (0.15 V tolerance) after
     responding; C4 cuts at least 80 % less EV and responsive-load energy
     than C4xM and uses no service lever once the batteries have ramped
     (the last 60 minutes of the sag).
  C14 (R16) Cost classes and weights: under service_last the EV and
     responsive-load candidates are class 2 and every other candidate keeps
     C3's class; with service_last False (C4xM) every candidate has C3's
     class. cost_service / cost_other exceeds the largest ratio of a
     class-2 to a class-1 sensitivity at any bus of every registered
     7, 15 and 25 MVA matrix, and the most expensive volt from a class-2
     lever costs less than the slack penalty.
  C15 (R16) Determinism of the new order: the C12 instance gives the same
     allocation twice, greedy and MILP.
  C16 (R16, independent review) Depletion taper, closed loop with a battery
     energy model (SBRC the only battery able to discharge, 60 kWh; EV fleet
     250 kW; no responsive load; sag at bus 17). With an 11.8 V sag, C4
     without the taper falls more than 2 V below C4xM when SBRC empties
     (the failure the taper removes); with the taper C4 and C4-OPT stay
     within 0.5 V of C4xM and never below 216 V. With an 8 V sag, C4 holds
     223 V (0.15 V tolerance) and cuts less EV energy than C4xM. One
     minute with 100 kW of scheduled discharge and 20 kWh left: the extra
     discharge is limited to 60 x 20 / 8 - 100 = 50 kW (the taper counts the
     schedule; it does not cap the schedule itself), and C4xM is not tapered.
  C17 (R16, independent review) Thermal levers stay in class 1 with the real
     surface (summer, occupied, sustained undervoltage, SBRC zone 21.5 degC so
     that both buildings are offered): every SBRC and Enterprise 1 candidate
     is class 1 and EV and responsive load are class 2. C4-OPT prices an
     HVAC mode at cost_other: on a need at the mode's own bus that the mode
     alone can meet, it takes the mode, not the EV chargers, and its
     objective equals the class-1 price of what it took.
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    ch5_guard.require(__file__, inputs=("Fb_Lookup_Table_v4.xlsx",))

from vr_c3 import C3Config, PlantObservation, Candidate  # noqa: E402
from vr_c4 import C4Controller, C4Config, PU_PER_V  # noqa: E402
from vr_frontend import FrontEndConfig, ConditioningConfig  # noqa: E402

KDOC = json.loads((HERE / "K_probe_src7_pv1.json").read_text())
K = KDOC["K"]
BUSES = list(KDOC["buses"])
UNITS = {"SBRC": 400.0, "MikeCodd": 110.0, "SciSpace": 110.0, "iAccel": 110.0,
         "AIIM": 220.0, "Central": 110.0, "Ent1": 110.0}
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def make(**kw):
    c3kw = {"enable_hvac": False}
    c4 = C4Config(**kw)
    return C4Controller(C3Config(**c3kw), c4, FrontEndConfig(), ConditioningConfig(), None, KDOC)


class Plant:
    """Linear plant + the adapter's calling sequence."""

    def __init__(self, ctl, base_fn, bg_fn, ev_kw=40.0, resp_base=600.0, curt_fn=None):
        self.c, self.base_fn, self.bg_fn = ctl, base_fn, bg_fn
        self.ev_kw, self.resp_base = ev_kw, resp_base
        self.curt_fn = curt_fn or (lambda t: {})
        self.v_prev = None
        self.rows = []

    def inj_v(self, t, P, ev_cut, resp_cut):
        v = {}
        for b in BUSES:
            x = self.base_fn(t, b)
            for u, p in P.items():
                x += K[b][f"bess:{u}"] * p
            x += K[b]["ev"] * ev_cut                      # injection +ev_cut (load reduced)
            x += K[b]["resp_dr"] * resp_cut
            v[b] = x
        return v

    def step(self, t):
        bg = self.bg_fn(t)
        v_meas = self.v_prev if self.v_prev is not None else self.inj_v(t, bg, 0.0, 0.0)
        obs = PlantObservation("summer", False, dict(bg), dict(UNITS), dict(UNITS), dict(UNITS),
                               self.ev_kw, self.resp_base, None, 0.0, None, 0.0, 0.0)
        dec = self.c.decide(v_meas, t, obs, self.curt_fn(t))
        P = dict(dec.bess_target_kw)
        ev_cut = self.ev_kw * (1.0 - dec.ev_limit_pct / 100.0)
        resp_cut = dec.resp_dr_frac * 0.30 * self.resp_base
        applied = {f"bess:{u}": P[u] - bg[u] for u in UNITS}
        applied["ev"] = ev_cut
        self.c.commit_applied(applied)
        v = self.inj_v(t, P, ev_cut, resp_cut)
        self.v_prev = v
        self.rows.append({"t": t, "dec": dec, "P": P, "bg": bg, "v": v, "vmin": min(v.values()) / PU_PER_V,
                          "s": dict(dec.log.get("s_kw", {})), "state": dec.state,
                          "ev_cut": ev_cut, "resp_cut": resp_cut})
        return dec


def flat(level_v):
    return lambda t, b: level_v * PU_PER_V


def test_sizing():
    c = make()
    v = {b: (220.0 - 0.1 * i) * PU_PER_V for i, b in enumerate(BUSES)}
    bg = {u: 0.0 for u in UNITS}
    obs = PlantObservation("summer", False, bg, dict(UNITS), dict(UNITS), dict(UNITS), 0.0, 0.0,
                           None, 0.0, None, 0.0, 0.0)
    dec = c.decide(v, 100, obs, {})
    r = dec.log["r_uv_pu"]
    err = max(abs(r[b] - (223.0 * PU_PER_V - v[b])) for b in BUSES)
    check("C1 requirement = 223 V - measured, every bus", err < 1e-12 and dec.direction == 1,
          f"max error {err / PU_PER_V:.2e} V")


def test_sizing_loop():
    sag = lambda t, b: (225.0 - 3.0 * math.sin(t / 12.0) ** 2 - (2.5 if 40 <= t < 90 else 0.0)) * PU_PER_V
    bg_fn = lambda t: {u: (-0.4 * r if (t // 25) % 2 else 0.3 * r) for u, r in UNITS.items()}
    p = Plant(make(), sag, bg_fn)
    worst, n, prev = 0.0, 0, None
    for t in range(140):
        dec = p.step(t)
        r = p.rows[-1]
        if prev is not None:
            s = r["s"]
            for b in BUSES:
                vunc = prev["v"][b] + sum(K[b][f"bess:{u}"] * (s[u] - prev["P"][u]) for u in UNITS) \
                    - K[b]["ev"] * prev["ev_cut"] - K[b]["resp_dr"] * prev["resp_cut"]
                want = max(0.0, 223.0 * PU_PER_V - vunc)
                got = dec.log["r_uv_pu"].get(b, 0.0)
                worst = max(worst, abs(got - want))
                n += 1
        prev = r
    acted = sum(1 for r in p.rows if r["state"] == "UNDERVOLTAGE")
    check("C1b requirement every minute = 223 V - V_unc (independent recomputation)",
          worst < 1e-12 and acted > 10 and n > 1000, f"{n} bus-minutes, max error {worst / PU_PER_V:.1e} V; "
          f"{acted} UNDERVOLTAGE minutes")


def test_closed_loop():
    sag = lambda t, b: (226.0 - (6.0 if 50 <= t < 200 else 0.0)) * PU_PER_V
    p = Plant(make(), sag, lambda t: {u: 0.0 for u in UNITS})
    for t in range(300):
        p.step(t)
    during = [r for r in p.rows if 60 <= r["t"] < 200]
    vmin = min(r["vmin"] for r in during)
    resid = max(max(r["dec"].log.get("residual_need_pu", {0: 0}).values() or [0]) for r in during)
    check("C2 closed loop holds >= 223 V during a 6 V sag; no self-withdrawal",
          vmin >= 223.0 - 0.15 and resid <= 0.05 * PU_PER_V + 1e-12,
          f"lowest {vmin:.3f} V, max residual {resid / PU_PER_V:.3f} V")


def test_feedforward():
    step_t = 30
    bg_fn = lambda t: {u: (-r if t >= step_t else 0.0) for u, r in UNITS.items()}
    p = Plant(make(), flat(226.0), bg_fn)
    for t in range(80):
        p.step(t)
    s_tot = [sum(r["s"].values()) for r in p.rows]
    drops = [s_tot[i - 1] - s_tot[i] for i in range(step_t, 80)]
    fleet = sum(UNITS.values())
    floor = 0.05 * fleet
    done = next((i for i in range(step_t, 80) if abs(s_tot[i] + fleet) < 1e-6), None)
    ok_floor = all(d >= floor - 1e-6 or abs(s_tot[step_t + k] + fleet) < 1e-6 for k, d in enumerate(drops))
    ok_cap = all(d <= fleet + 1e-6 for d in drops)
    check("C3 feed-forward: step shaped, floor ramp kept, completes within 20 min",
          ok_floor and ok_cap and done is not None and done - step_t <= 20,
          f"completed after {None if done is None else done - step_t} min; first-minute drop {drops[0]:.0f} kW")
    pv = make(feedforward=False)
    q = Plant(pv, flat(226.0), bg_fn)
    for t in range(80):
        q.step(t)
    first_ff = p.rows[step_t]["vmin"]
    first_xf = q.rows[step_t]["vmin"]
    st_ff, st_xf = p.rows[step_t]["state"], q.rows[step_t]["state"]
    lo_ff = min(r["vmin"] for r in p.rows[step_t:])
    lo_xf = min(r["vmin"] for r in q.rows[step_t:])
    check("C3b step held by shaping (C4 not engaged at the step) and by allocation (C4xF engaged)",
          lo_ff >= 223.0 - 0.05 and lo_xf >= 223.0 - 0.05 and st_ff == "NORMAL" and st_xf == "UNDERVOLTAGE",
          f"step minute: C4 {first_ff:.2f} V {st_ff}, C4xF {first_xf:.2f} V {st_xf}; "
          f"lowest after: {lo_ff:.2f} / {lo_xf:.2f} V")
    worst = 0.0
    for r in p.rows[step_t:]:
        if r["state"] != "UNDERVOLTAGE":
            continue
        al = {}
        for cc in r["dec"].log.get("candidates", []):
            al[cc["lever"]] = al.get(cc["lever"], 0.0) + cc["alloc_kw"]
        for u in UNITS:
            worst = max(worst, abs(r["s"][u] + al.get(f"bess:{u}", 0.0) - r["P"][u]))
    check("C3c ramp-feasible allocation: command = shaped schedule + allocation in every engaged minute",
          worst <= 1e-2, f"largest gap {worst:.4f} kW (allocations are logged to 1e-3 kW)")


def test_pv():
    hi = lambda t, b: (247.5 if b in ("17", "16") else 240.0) * PU_PER_V
    curt = lambda t: {"17": 120.0}
    p = Plant(make(), hi, lambda t: {u: 0.0 for u in UNITS}, curt_fn=curt)
    for t in range(40):
        p.step(t)
    r = p.rows[-1]
    d = r["dec"].direction
    sbrc = r["P"]["SBRC"]
    check("C4 PV recovery: charging engaged (direction -1), SBRC charges", d == -1 and sbrc < -1.0,
          f"state {r['state']}, SBRC {sbrc:.1f} kW, r_pv {max(r['dec'].log['r_pv_pu'].values()) / PU_PER_V:.2f} V")
    both = lambda t, b: (247.5 if b == "17" else (219.0 if b == "10" else 235.0)) * PU_PER_V
    q = Plant(make(), both, lambda t: {u: 0.0 for u in UNITS}, curt_fn=curt)
    dec = q.step(0)
    check("C4b undervoltage takes precedence over PV recovery", dec.direction == 1, f"state {dec.state}")
    x = Plant(make(pv_recovery=False), hi, lambda t: {u: 0.0 for u in UNITS}, curt_fn=curt)
    for t in range(10):
        x.step(t)
    check("C6b C4xP never raises a PV requirement",
          all(not r["dec"].log.get("r_pv_pu") and r["dec"].direction == 0 for r in x.rows), "")
    a = make(); s_ = make(pv_restore=False)
    v0 = {b: (245.8 if b == "17" else 240.0) * PU_PER_V for b in BUSES}
    zero = {u: 0.0 for u in UNITS}
    o = PlantObservation("summer", False, zero, dict(UNITS), dict(UNITS), dict(UNITS), 0.0, 0.0,
                         None, 0.0, None, 0.0, 0.0)
    ra = a.decide(v0, 0, o, {"17": 120.0}).log["r_pv_pu"]["17"]
    rs = s_.decide(v0, 0, o, {"17": 120.0}).log["r_pv_pu"]["17"]
    want_a = 245.8 * PU_PER_V + K["17"]["bess:SBRC"] * 120.0 - 245.5 * PU_PER_V
    want_s = 0.3 * PU_PER_V
    check("C6d C4xS (pv_restore False) omits the restore term; C4 adds K x curtailment",
          abs(ra - want_a) < 1e-12 and abs(rs - want_s) < 1e-12,
          f"r_pv at bus 17: C4 {ra / PU_PER_V:.3f} V, C4xS {rs / PU_PER_V:.3f} V")


def test_release():
    sag = lambda t, b: (226.0 - (6.0 if 20 <= t < 60 else 0.0)) * PU_PER_V
    p = Plant(make(), sag, lambda t: {u: 0.0 for u in UNITS}, ev_kw=0.0, resp_base=0.0)
    for t in range(120):
        p.step(t)
    states = [r["state"] for r in p.rows]
    last_uv = max(i for i, s in enumerate(states) if s == "UNDERVOLTAGE")
    holds = [i for i in range(last_uv + 1, len(states)) if states[i] == "HOLD"]
    ok_hold = len(holds) == 5 and holds == list(range(last_uv + 1, last_uv + 6))
    ramps = []
    for i in range(last_uv + 6, len(states)):
        for u, r in UNITS.items():
            ramps.append(abs(p.rows[i]["P"][u] - p.rows[i - 1]["P"][u]) / r)
    end_ok = all(abs(p.rows[-1]["P"][u] - p.rows[-1]["bg"][u]) < 1e-9 for u in UNITS)
    used = max(abs(p.rows[last_uv]["P"][u]) for u in UNITS)
    check("C5 release: 5 min HOLD, return <= 10 %/min, then follows schedule",
          ok_hold and used > 50.0 and max(ramps) <= 0.10 + 1e-9 and max(ramps) > 0.05 and end_ok,
          f"hold minutes {len(holds)}, max return ramp {max(ramps) * 100:.1f} %/min")


def test_ablation_sizing():
    sag = lambda t, b: (226.0 - (5.0 if t >= 20 else 0.0)) * PU_PER_V
    p = Plant(make(full_sizing=False), sag, lambda t: {u: 0.0 for u in UNITS})
    for t in range(60):
        p.step(t)
    ok, n_uv, worst = True, 0, 0.0
    ctl = p.c
    thr = ctl.fe.cfg.v_act_lo
    for r in p.rows:
        L = r["dec"].log
        if "v_unc_c3" not in L:
            ok = False
            continue
        uv_state = ctl.fe is not None and L.get("severity_c3", 0.0) > 0 and bool(L["r_uv_pu"])
        if L["r_uv_pu"]:
            n_uv += 1
            for b, x in L["r_uv_pu"].items():
                want = L["severity_c3"] * max(0.0, thr - L["v_unc_c3"][b])
                worst = max(worst, abs(x - want))
        ok &= (not L["r_uv_pu"]) or uv_state
    ok &= n_uv > 5 and worst < 1e-12
    full = Plant(make(), sag, lambda t: {u: 0.0 for u in UNITS})
    for t in range(60):
        full.step(t)
    lo_z = min(r["vmin"] for r in p.rows[25:])
    lo_f = min(r["vmin"] for r in full.rows[25:])
    check("C6 C4xZ sizes as C3 (r_uv = severity x gap of C3's filtered estimate) and holds lower voltages than C4",
          ok and lo_z < lo_f - 0.5,
          f"{n_uv} minutes with r_uv, max error {worst / PU_PER_V:.1e} V; lowest bus after the sag: "
          f"C4xZ {lo_z:.2f} V, C4 {lo_f:.2f} V")
    q = Plant(make(feedforward=False), flat(226.0), lambda t: {u: (-r if t >= 5 else 0.0) for u, r in UNITS.items()})
    for t in range(10):
        q.step(t)
    check("C6c C4xF follows the TOU schedule unshaped",
          all(abs(sum(r["s"].values()) - sum(r["bg"].values())) < 1e-9 for r in q.rows), "")


def soc_latch_run(ff):
    """SBRC discharging 150 kW; at t=30 its SoC reaches the floor (discharge
    headroom 0) and the TOU command ramps down at 80 kW/min. The plant applies
    the adapter's SoC clip and reports applied - bg, as the adapter does."""
    c = make(feedforward=ff)
    base = {b: 224.0 * PU_PER_V - K[b]["bess:SBRC"] * 150.0 for b in BUSES}
    tou, v_prev, rows = 150.0, None, []
    for t in range(80):
        if t >= 30:
            tou = max(0.0, tou - 80.0)
        bg = {u: 0.0 for u in UNITS}
        bg["SBRC"] = tou
        dis, chg = dict(UNITS), dict(UNITS)
        if t >= 30:
            dis["SBRC"] = 0.0
        obs = PlantObservation("summer", False, bg, dict(UNITS), dis, chg, 0.0, 0.0, None, 0.0, None, 0.0, 0.0)
        vin = v_prev or {b: base[b] + K[b]["bess:SBRC"] * 150.0 for b in BUSES}
        dec = c.decide(vin, t, obs, {})
        applied = {u: min(max(dec.bess_target_kw[u], -chg[u]), dis[u]) for u in UNITS}
        c.commit_applied({f"bess:{u}": applied[u] - bg[u] for u in UNITS} | {"ev": 0.0})
        v = {b: base[b] + sum(K[b][f"bess:{u}"] * applied[u] for u in UNITS) for b in BUSES}
        true_gap = max(0.0, max(223.0 * PU_PER_V - (base[b] + sum(K[b][f"bess:{u}"] * min(max(dec.log["s_kw"][u], -chg[u]), dis[u])
                                                                  for u in UNITS)) for b in BUSES)) if t == 30 else None
        rows.append({"t": t, "s": dec.log["s_kw"]["SBRC"], "dis": dis["SBRC"], "r": max(dec.log["r_uv_pu"].values()),
                     "gap": true_gap, "vmin": min(v.values()) / PU_PER_V})
        v_prev = v
    return rows


def test_soc():
    a, f = soc_latch_run(True), soc_latch_run(False)
    s_ok = all(r["s"] <= r["dis"] + 1e-9 for r in a + f)
    r30 = a[30]
    below = lambda rows: sum(r["vmin"] < 222.95 for r in rows[30:])
    check("C9 SoC floor: shaped schedule within headroom; requirement = true gap at the latch; C4 not worse than C4xF",
          s_ok and abs(r30["r"] - r30["gap"]) < 1e-12 and below(a) <= below(f),
          f"r_uv at the latch {r30['r'] / PU_PER_V:.3f} V (true gap {r30['gap'] / PU_PER_V:.3f} V); minutes < 222.95 V: "
          f"C4 {below(a)}, C4xF {below(f)}")


def test_hold():
    c = make()
    zero = {u: 0.0 for u in UNITS}
    sag = {b: (221.0 - 0.0) * PU_PER_V for b in BUSES}
    # engage while MikeCodd charges 100 kW by schedule (suspension available), then release
    bg0 = dict(zero, MikeCodd=-100.0)
    obs = lambda bg, dis: PlantObservation("summer", False, bg, dict(UNITS), dis, dict(UNITS), 0.0, 0.0,
                                           None, 0.0, None, 0.0, 0.0)
    for t in range(15):
        dec = c.decide(sag, t, obs(bg0, dict(UNITS)), {})
        c.commit_applied({f"bess:{u}": dec.bess_target_kw[u] - bg0[u] for u in UNITS} | {"ev": 0.0})
    held = dict(c._last[1])
    ok, worst, n_hold = True, -1e9, 0
    dis = dict(UNITS, MikeCodd=105.0)
    for k in range(6):                                # requirement gone; schedule turns to +100 kW discharge
        bg = dict(zero, MikeCodd=-100.0 + 40.0 * (k + 1))
        dec = c.decide({b: 244.0 * PU_PER_V for b in BUSES}, 15 + k, obs(bg, dis), {})
        n_hold += dec.state == "HOLD"
        tgt = dec.bess_target_kw["MikeCodd"]
        worst = max(worst, tgt - min(dis["MikeCodd"], UNITS["MikeCodd"]))
        if dec.state == "HOLD":
            s_now = dec.log["s_kw"]["MikeCodd"]
            sus = [cc for cc in dec.log["candidates"] if cc["lever"] == "bess:MikeCodd" and cc["tag"] == "suspend"]
            ok &= all(cc["alloc_kw"] <= max(0.0, -s_now) + 1e-9 for cc in sus)
        c.commit_applied({f"bess:{u}": dec.bess_target_kw[u] - bg[u] for u in UNITS} | {"ev": 0.0})
    check("C10 HOLD stays within SoC headroom and rating; held suspension never becomes discharge",
          ok and worst <= 1e-9 and n_hold == 5 and any(k[0] == "bess:MikeCodd" for k in held),
          f"HOLD minutes {n_hold}; MikeCodd held {{{', '.join(f'{k[1]}: {v:.0f}' for k, v in held.items() if k[0] == 'bess:MikeCodd')}}} kW; "
          f"largest excess over capability {max(worst, 0.0):.3f} kW")


def test_ent1_winter():
    from types import SimpleNamespace
    from fb_query import FbSurface
    surf = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", ch5_guard.load_manifest()))

    def mk(flag):
        return C4Controller(C3Config(), C4Config(ent1_duration_retry=flag), FrontEndConfig(),
                            ConditioningConfig(), surf, KDOC)
    fe_like = SimpleNamespace(uv_sustained=True, ov_sustained=False)
    zero = {u: 0.0 for u in UNITS}

    def ob(season):
        return PlantObservation(season, False, zero, dict(UNITS), dict(UNITS), dict(UNITS), 0.0, 0.0,
                                21.0, 8.0, 21.0, 80.0, 30.0)
    win_min, sum_min = 170 * 1440 + 600, 23 * 1440 + 600          # Tue 20 Jun / Tue 24 Jan, 10:00
    ent1 = lambda cands: [c for c in cands if c.lever == "ent1_hvac"]
    c_off, r_off = mk(False)._candidates(+1, fe_like, ob("winter"), win_min)
    c_on, r_on = mk(True)._candidates(+1, fe_like, ob("winter"), win_min)
    q = surf.query_ent1("winter", 80.0, 30.0, duration_min=120.0, weekend=False)
    off_ok = not ent1(c_off) and any(r["lever"] == "ent1_hvac" and "not sampled" in r["reason"] for r in r_off)
    on_ok = (len(ent1(c_on)) == 1 and ent1(c_on)[0].price_dur == 120.0
             and abs(ent1(c_on)[0].magnitude_kw + q.dP_kW) < 1e-9
             and not any(r["lever"] == "ent1_hvac" for r in r_on))
    s_off, _ = mk(False)._candidates(+1, fe_like, ob("summer"), sum_min)
    s_on, _ = mk(True)._candidates(+1, fe_like, ob("summer"), sum_min)
    key = lambda cs: [(c.lever, c.tag, round(c.magnitude_kw, 9), c.price_dur) for c in cs]
    summer_same = key(s_off) == key(s_on) and bool(ent1(s_on))
    check("C11 Enterprise 1 in winter: refused without the retry, offered at 120 min with it; summer unchanged",
          off_ok and on_ok and summer_same,
          f"winter without retry: Ent1 candidates {len(ent1(c_off))}; with retry (kW, priced minutes): "
          f"{[(round(c.magnitude_kw, 1), c.price_dur) for c in ent1(c_on)]}; summer identical {summer_same}")


def greedy_and_opt(c, d, need, cands):
    a = copy.deepcopy(cands)
    b = copy.deepcopy(cands)
    ng, no = dict(need), dict(need)
    c._allocate(d, ng, a, {k: math.inf for k in need}, {})
    log = {}
    ok = c._allocate_opt(d, no, b, log)
    return a, ng, b, no, ok, log


def cost(c, cands):
    tot = 0.0
    for cc in cands:
        if cc.allocated_kw <= 0:
            continue
        tot += unit_cost(c, cc.cost_class) * cc.allocated_kw
    return tot


def unit_cost(c, cl):
    """R16: C4-OPT cost per kW by cost class."""
    return {0: c.c4.cost_suspend, 1: c.c4.cost_other, 2: c.c4.cost_service}[cl]


def test_opt():
    c = make()
    # single bus 10: analytic optimum fills levers in increasing cost-per-volt order
    levers = [("bess:AIIM", "active", 1, 50.0), ("bess:SBRC", "active", 1, 100.0),
              ("bess:Central", "suspend", 0, 40.0), ("resp_dr", "resp", 2, 80.0)]
    cands = [Candidate(l, t, cl, m, 0.0, 0.0, 0.0, 0.0) for l, t, cl, m in levers]
    need = {"10": 6.0 * PU_PER_V}          # R16: large enough to reach the class-2 lever
    b = copy.deepcopy(cands)
    nr = dict(need)
    ok = c._allocate_opt(+1, nr, b, {})
    order = sorted(levers, key=lambda x: unit_cost(c, x[2]) / K["10"][x[0]])
    rem, ana = need["10"], 0.0
    for l, t, cl, m in order:
        kk = K["10"][l]
        x = min(m, rem / kk)
        ana += unit_cost(c, cl) * x
        rem -= kk * x
        if rem <= 1e-15:
            break
    got = cost(c, b)
    check("C7 C4-OPT single bus equals the analytic optimum", ok and abs(got - ana) <= 1e-4 * max(1.0, ana),
          f"MILP {got:.4f}, analytic {ana:.4f}")
    rng = np.random.default_rng(7)
    worse, infeas, resid_bad, n = 0, 0, 0, 200
    pool = [f"bess:{u}" for u in UNITS] + ["ev", "resp_dr"]
    for _ in range(n):
        cands = []
        for lev in pool:
            if rng.random() < 0.7:
                tag = "suspend" if (lev.startswith("bess") and rng.random() < 0.4) else \
                      ("ev" if lev == "ev" else "resp" if lev == "resp_dr" else "active")
                cl = 0 if tag == "suspend" else (2 if lev in ("ev", "resp_dr") else 1)   # R16 classes
                cands.append(Candidate(lev, tag, cl, float(rng.uniform(5, 200)), 0.0, 0.0, 0.0, 0.0))
        need = {b: float(rng.uniform(0, 3)) * PU_PER_V for b in rng.choice(BUSES, size=3, replace=False)}
        a, ng, bb, no, ok, log = greedy_and_opt(c, +1, need, cands)
        if not ok:
            infeas += 1
            continue
        # same coverage as the greedy achieved: its allocation is feasible for
        # this problem, so the optimum can never cost more
        got = {k: need[k] - ng[k] for k in need}
        b2, n2 = copy.deepcopy(cands), dict(got)
        ok2 = c._allocate_opt(+1, n2, b2, {})
        if not ok2:
            infeas += 1
            continue
        if max(n2.values()) > 1e-6 * PU_PER_V:
            resid_bad += 1
        if cost(c, b2) > cost(c, a) * (1 + 1e-6) + 1e-6:
            worse += 1
    check("C7b C4-OPT on 200 random instances: solved; at the greedy's own coverage never costlier, never short",
          infeas == 0 and worse == 0 and resid_bad == 0,
          f"solver failures {infeas}, costlier {worse}, short {resid_bad}")


def obs_full(ev_kw=150.0, resp_base=600.0, bg=None, dis=None):
    bg = bg or {u: 0.0 for u in UNITS}
    dis = dis or dict(UNITS)
    return PlantObservation("summer", False, bg, dict(UNITS), dis, dict(UNITS), ev_kw, resp_base,
                            None, 0.0, None, 0.0, 0.0)


def one_minute(service_last, optimal, need_v, sbrc_kw):
    """Candidates as _candidates builds them (only SBRC can discharge), then
    one allocation at bus 17. Returns {lever: kW}."""
    c = make(service_last=service_last, optimal=optimal)
    dis = {u: 0.0 for u in UNITS}
    dis["SBRC"] = sbrc_kw
    obs = obs_full(dis=dis)
    fe = type("FE", (), {"uv_sustained": True, "ov_sustained": False})()
    cands, _ = c._candidates(+1, fe, obs, 600)
    need = {"17": need_v * PU_PER_V}
    if optimal:
        c._allocate_opt(+1, need, cands, {})
    else:
        c._allocate(+1, need, cands, {"17": math.inf}, {})
    out = {}
    for cc in cands:
        out[cc.lever] = out.get(cc.lever, 0.0) + cc.allocated_kw
    return out, cands, need


def test_service_order():
    res = {}
    for name, sl, opt in (("C4", True, False), ("C4OPT", True, True), ("C4xM", False, False)):
        res[name] = one_minute(sl, opt, 2.0, 300.0)
    kev, ksb = K["17"]["ev"], K["17"]["bess:SBRC"]
    ok_new = all(res[n][0].get("ev", 0.0) < 1e-6 and res[n][0].get("resp_dr", 0.0) < 1e-6
                 and res[n][0].get("bess:SBRC", 0.0) > 0 for n in ("C4", "C4OPT"))
    ok_old = res["C4xM"][0].get("ev", 0.0) > 1.0
    short, ok_short = {}, True
    for n, sl, opt in (("C4", True, False), ("C4OPT", True, True)):
        got, cands, _ = one_minute(sl, opt, 2.0, 30.0)
        dep = sum(cc.dependable_kw for cc in cands if cc.lever == "bess:SBRC")   # 30 kW less the 2 % band
        short[n] = got
        ok_short &= (abs(got.get("bess:SBRC", 0.0) - dep) < 1e-6 and
                     got.get("ev", 0.0) + got.get("resp_dr", 0.0) > 1.0)
    check("C12 storage before service curtailment at bus 17 (C4, C4-OPT); C4xM keeps the one-class order",
          ok_new and ok_old and ok_short and kev > ksb,
          f"K ev {kev * 250:.4f} vs SBRC {ksb * 250:.4f} V/kW; C4 {fmt(res['C4'][0])}; "
          f"C4-OPT {fmt(res['C4OPT'][0])}; C4xM {fmt(res['C4xM'][0])}; battery short (30 kW): "
          f"C4 {fmt(short['C4'])}, C4-OPT {fmt(short['C4OPT'])}")


def fmt(d):
    return "{" + ", ".join(f"{k} {v:.1f}" for k, v in sorted(d.items()) if v > 1e-6) + "}"


def test_service_loop():
    sag = lambda t, b: (226.0 - (5.0 if 30 <= t < 150 else 0.0)) * PU_PER_V
    out = {}
    for name, sl in (("C4", True), ("C4xM", False)):
        p = Plant(make(service_last=sl), sag, lambda t: {u: 0.0 for u in UNITS}, ev_kw=150.0)
        for t in range(220):
            p.step(t)
        during = [r for r in p.rows if 45 <= r["t"] < 150]
        late = [r for r in p.rows if 90 <= r["t"] < 150]
        out[name] = {"vmin": min(r["vmin"] for r in during),
                     "service_kwh": sum(r["ev_cut"] + r["resp_cut"] for r in p.rows) / 60.0,
                     "late_service_kw": max(r["ev_cut"] + r["resp_cut"] for r in late)}
    a, b = out["C4"], out["C4xM"]
    ok = (a["vmin"] >= 223.0 - 0.15 and b["vmin"] >= 223.0 - 0.15 and b["service_kwh"] > 0
          and a["service_kwh"] <= 0.2 * b["service_kwh"] and a["late_service_kw"] < 1e-6)
    check("C13 closed loop: both hold 223 V; C4 cuts >= 80 % less EV and load than C4xM, none once batteries ramped",
          ok, f"lowest C4 {a['vmin']:.3f} V, C4xM {b['vmin']:.3f} V; EV + load cut C4 {a['service_kwh']:.2f} kWh, "
          f"C4xM {b['service_kwh']:.2f} kWh; C4 largest cut in the last 60 min {a['late_service_kw']:.2f} kW")


def test_classes_and_weights():
    from vr_c3 import C3Controller
    fe = type("FE", (), {"uv_sustained": True, "ov_sustained": False})()
    obs = obs_full(bg={u: (-50.0 if u in ("AIIM", "Central") else 0.0) for u in UNITS})
    c3 = C3Controller(C3Config(enable_hvac=False), FrontEndConfig(), ConditioningConfig(), None, KDOC)
    ref = {(cc.lever, cc.tag): cc.cost_class for cc in c3._candidates(+1, fe, obs, 600)[0]}
    got = {}
    for sl in (True, False):
        cands, _ = make(service_last=sl)._candidates(+1, fe, obs, 600)
        got[sl] = {(cc.lever, cc.tag): cc.cost_class for cc in cands}
    want_new = {k: (2 if k[0] in ("ev", "resp_dr") else v) for k, v in ref.items()}
    ok_cls = got[True] == want_new and got[False] == ref and 0 in ref.values()
    c = make()
    worst_ratio, worst_cell, worst_volt = 0.0, None, 0.0
    files = sorted(HERE.glob("K_probe_src*_pv*.json"))
    used = [f for f in files if "srcstiff" not in f.name]
    for f in used:
        kk = json.loads(f.read_text())["K"]
        for b, row in kk.items():
            c2 = [v for lv, v in row.items() if lv in ("ev", "resp_dr") and v == v]
            c1 = [v for lv, v in row.items() if (lv.startswith("bess:") or lv.endswith("_hvac")) and v == v]
            if c2 and c1:
                r = max(c2) / min(c1)
                if r > worst_ratio:
                    worst_ratio, worst_cell = r, f"{f.stem} bus {b}"
                worst_volt = max(worst_volt, c.c4.cost_service / (min(c2) / PU_PER_V))
    ratio = c.c4.cost_service / c.c4.cost_other
    ok_w = len(used) >= 9 and worst_ratio < ratio and worst_volt < c.c4.slack_penalty_per_v
    check("C14 R16 cost classes (EV and load class 2; C4xM = C3's classes); weights keep the order, below the slack",
          ok_cls and ok_w,
          f"classes ok {ok_cls}; {len(used)} matrices (stiff cells not used: C3/C4 never run there); largest "
          f"sensitivity ratio {worst_ratio:.2f} ({worst_cell}) < {ratio:.0f}; dearest class-2 volt "
          f"{worst_volt:.0f} < slack {c.c4.slack_penalty_per_v:.0f}")


def test_service_determinism():
    a = [one_minute(True, o, 2.5, 300.0)[0] for o in (False, True)]
    b = [one_minute(True, o, 2.5, 300.0)[0] for o in (False, True)]
    check("C15 the new order is deterministic (greedy and MILP)", a == b, "")


class SocPlant(Plant):
    """Plant with a battery energy model (R16 test C16). E: kWh above the
    floor; discharge capability min(rating, 60 E), as the adapter's
    soc_capability; the SoC clip applies at injection."""

    def __init__(self, ctl, base_fn, energy_kwh, ev_kw, resp_base, avail):
        super().__init__(ctl, base_fn, lambda t: {u: 0.0 for u in UNITS}, ev_kw=ev_kw, resp_base=resp_base)
        self.E, self.avail = dict(energy_kwh), set(avail)

    def step(self, t):
        bg = self.bg_fn(t)
        v_meas = self.v_prev if self.v_prev is not None else self.inj_v(t, bg, 0.0, 0.0)
        dis = {u: (min(UNITS[u], self.E[u] * 60.0) if u in self.avail else 0.0) for u in UNITS}
        obs = PlantObservation("summer", False, dict(bg), dict(UNITS), dis, dict(UNITS),
                               self.ev_kw, self.resp_base, None, 0.0, None, 0.0, 0.0)
        en = {u: (self.E[u] if u in self.avail else 0.0) for u in UNITS}
        dec = self.c.decide(v_meas, t, obs, {}, en)
        P = {u: min(dec.bess_target_kw[u], dis[u]) for u in UNITS}
        for u in UNITS:
            self.E[u] = max(0.0, self.E[u] - max(P[u], 0.0) / 60.0)
        ev_cut = self.ev_kw * (1.0 - dec.ev_limit_pct / 100.0)
        resp_cut = dec.resp_dr_frac * 0.30 * self.resp_base
        applied = {f"bess:{u}": P[u] - bg[u] for u in UNITS}
        applied["ev"] = ev_cut
        applied["resp_dr"] = resp_cut
        self.c.commit_applied(applied)
        v = self.inj_v(t, P, ev_cut, resp_cut)
        self.v_prev = v
        self.rows.append({"t": t, "vmin": min(v.values()) / PU_PER_V, "ev_cut": ev_cut, "E": self.E["SBRC"]})
        return dec


def soc_case(depth, **kw):
    sag = lambda t, b: (226.0 - (depth if (20 <= t < 180 and b == "17") else 0.0)) * PU_PER_V
    p = SocPlant(make(**kw), sag, {u: 60.0 for u in UNITS}, 250.0, 0.0, {"SBRC"})
    for t in range(200):
        p.step(t)
    after = [r for r in p.rows if r["t"] >= 30]
    return {"vmin": min(r["vmin"] for r in after), "n216": sum(r["vmin"] < 216.0 for r in after),
            "ev_kwh": sum(r["ev_cut"] for r in p.rows) / 60.0,
            "hold": min(r["vmin"] for r in p.rows if 30 <= r["t"] < 180)}


def test_depletion_taper():
    a = {n: soc_case(11.8, **kw) for n, kw in (("C4", {}), ("C4OPT", {"optimal": True}),
                                               ("C4 no taper", {"depletion_taper_min": 0.0}),
                                               ("C4xM", {"service_last": False}))}
    b = {n: soc_case(8.0, **kw) for n, kw in (("C4", {}), ("C4xM", {"service_last": False}))}
    ref = a["C4xM"]["vmin"]
    unit = {}
    for n, sl in (("C4", True), ("C4xM", False)):
        cc = Candidate("bess:SBRC", "active", 1, 300.0, 6.0, 0.0, 0.0, 0.0)
        make(service_last=sl)._taper(+1, {"SBRC": 100.0}, [cc], {"SBRC": 20.0}, {})
        unit[n] = cc.dependable_kw
    ok = (a["C4 no taper"]["vmin"] < ref - 2.0
          and all(a[n]["vmin"] >= ref - 0.5 and a[n]["n216"] == 0 for n in ("C4", "C4OPT"))
          and b["C4"]["hold"] >= 223.0 - 0.15 and b["C4"]["ev_kwh"] < b["C4xM"]["ev_kwh"]
          and abs(unit["C4"] - 50.0) < 1e-9 and abs(unit["C4xM"] - 294.0) < 1e-9)
    check("C16 depletion taper: no voltage cliff when a battery empties under storage first",
          ok, f"11.8 V sag, lowest: C4 {a['C4']['vmin']:.2f}, C4-OPT {a['C4OPT']['vmin']:.2f}, C4 without taper "
          f"{a['C4 no taper']['vmin']:.2f} ({a['C4 no taper']['n216']} min < 216 V), C4xM {ref:.2f} V; 8 V sag: C4 "
          f"lowest {b['C4']['hold']:.2f} V, EV cut C4 {b['C4']['ev_kwh']:.1f} vs C4xM {b['C4xM']['ev_kwh']:.1f} kWh; "
          f"one minute (100 kW scheduled, 20 kWh left): extra discharge C4 {unit['C4']:.1f}, C4xM {unit['C4xM']:.1f} kW")


def test_thermal_class():
    from types import SimpleNamespace
    from fb_query import FbSurface
    surf = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", ch5_guard.load_manifest()))
    c = C4Controller(C3Config(), C4Config(), FrontEndConfig(), ConditioningConfig(), surf, KDOC)
    fe_like = SimpleNamespace(uv_sustained=True, ov_sustained=False)
    zero = {u: 0.0 for u in UNITS}
    obs = PlantObservation("summer", False, zero, dict(UNITS), dict(UNITS), dict(UNITS), 150.0, 600.0,
                           21.5, 8.0, 23.0, 80.0, 30.0)
    cands, _ = c._candidates(+1, fe_like, obs, 23 * 1440 + 600)        # Tue 24 Jan 2023, 10:00
    therm = [cc for cc in cands if cc.lever.endswith("_hvac")]
    cls_ok = ({cc.lever for cc in therm} == {"sbrc_hvac", "ent1_hvac"} and all(cc.cost_class == 1 for cc in therm)
              and all(cc.cost_class == 2 for cc in cands if cc.lever in ("ev", "resp_dr"))
              and any(cc.lever == "ev" for cc in cands))
    opt_ok, detail = False, "no HVAC mode offered"
    if therm:
        m = max(therm, key=lambda cc: cc.dependable_kw)
        bus = max(BUSES, key=lambda b: K[b][m.lever])                 # where the mode acts most
        sel = [copy.deepcopy(m)] + [copy.deepcopy(cc) for cc in cands if cc.lever == "ev"]
        need_v = 0.5 * K[bus][m.lever] * m.dependable_kw / PU_PER_V
        log = {}
        ok = c._allocate_opt(+1, {bus: need_v * PU_PER_V}, sel, log)
        took_mode = sel[0].allocated_kw > 0
        ev_kw = sum(cc.allocated_kw for cc in sel[1:])
        price = c.c4.cost_other * sel[0].magnitude_kw * took_mode + c.c4.cost_service * ev_kw
        opt_ok = ok and took_mode and ev_kw < 1e-6 and abs(log["opt"]["objective"] - price) < 1e-6
        detail = (f"{m.lever} {m.tag} {m.magnitude_kw:.1f} kW for {need_v:.2f} V at bus {bus}: mode taken {took_mode}, "
                  f"EV {ev_kw:.2f} kW, objective {log.get('opt', {}).get('objective')} vs class-1 price {price:.3f}")
    check("C17 thermal levers stay class 1 (real surface); C4-OPT prices an HVAC mode at cost_other",
          cls_ok and opt_ok, f"classes ok {cls_ok} ({[(cc.lever, cc.tag, cc.cost_class) for cc in therm]}); {detail}")


def test_determinism():
    sag = lambda t, b: (225.0 - 4.0 * math.sin(t / 15.0) ** 2) * PU_PER_V
    bg_fn = lambda t: {u: (-0.5 * r if (t // 40) % 2 else 0.2 * r) for u, r in UNITS.items()}
    runs = []
    for _ in range(2):
        p = Plant(make(), sag, bg_fn)
        for t in range(150):
            p.step(t)
        runs.append([(r["state"], tuple(sorted(r["P"].items()))) for r in p.rows])
    check("C8 determinism: identical commands in two runs", runs[0] == runs[1], "")


def main():
    for f in (test_sizing, test_sizing_loop, test_closed_loop, test_feedforward, test_pv, test_release,
              test_ablation_sizing, test_soc, test_hold, test_ent1_winter, test_opt, test_determinism,
              test_service_order, test_service_loop, test_classes_and_weights, test_service_determinism,
              test_depletion_taper, test_thermal_class):
        f()
    n_ok = sum(ok for _, ok in RESULTS)
    print("=" * 74)
    print(f"C4 synthetic tests: {n_ok}/{len(RESULTS)} passed")
    return 0 if n_ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())

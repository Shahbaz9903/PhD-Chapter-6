"""C5 at run time: the planner above C4 inside the Chapter 5 co-simulation (drop B1, interface I1, power tracking).

What it does, minute by minute, in one simulation process (g2b_engine.py is not edited; methods are replaced
at run time, as ch6_c4r.py does):

  1. Before C4 acts at minute t it records what the plant showed at t - 1 (bus voltages after the volt-var
     loop, battery commands and state of charge, EV demand and the EV power delivered, load shed, PV per bus,
     feeder-head power) and reconstructs the no-action voltage of t - 1 by inverting model M1 (ch6_v0fc.py).
  2. From the switch-on minute, every 15 minutes, it forecasts the next 48 hours (ch6_v0fc.forecast for the
     no-action voltage, same-day-type persistence for the rest) and solves the plan (ch6_planner.Planner with
     the reactive rows of ch6_vrows.py and the back-offs of gate 1b).
  3. The battery schedule that C4 corrects (BESSController.tou_step) becomes the plan's battery power for the
     current step, with the engine's rail latch and ramp limit (interface I1). Before switch-on, and whenever no
     valid plan exists, it is the engine's TOU schedule itself.
  4. The TOU schedule is also computed every minute from the measured state on shadow copies of the schedule's
     own state (ramp and latches), as the no-action reference: p_tou.

Before switch-on the engine's tou_step is called exactly once per battery and minute on the real state, so a C5
run equals a C4 run up to switch-on (gate 7b).

EV and load shedding are not commanded by the plan under interface I1: C4 keeps them, as in Chapter 5.
"""
import json
import time

import numpy as np

import ch6_kmap
import ch6_planner as P
import ch6_v0fc as F
import ch6_vmodel as M
import ch6_vrows as L

STEP_MIN = 15
TAIL_STEP_MIN = 120
BASE_V = 250.0
SHADOW_FIELDS = ("_prev_cmd", "_chg_lock", "_dis_lock", "cmd_kw", "mode")
E_MARGIN_PCT = 0.5                                   # the engine stops a battery 0.5 point inside each rail


def lead_tod_tables(table):
    """Back-off tables as recorded by gate 1b: dict with lead_edges_h, tod_edges_h, beta_lo, beta_hi (V)."""
    return (np.asarray(table["lead_edges_h"], float), np.asarray(table["tod_edges_h"], float),
            np.asarray(table["beta_lo"], float), np.asarray(table["beta_hi"], float))


class C5Runtime:
    """One per simulation process. cfg keys:
      engine_path, s (B,) V/kvar, curve_v (4,), k_file, switch_on_min, target_v, backoffs (dict as in gate 1b),
      voltage_rows (False for C5-NV), time_budget_s, stop_min, scale_s (optional factor on s for another cell)."""

    def __init__(self, cosim, cfg):
        self.cosim = cosim
        self.cfg = dict(cfg)
        self.K = ch6_kmap.load(cfg["k_file"])
        self.buses = [str(b) for b in self.K["buses"]]
        self.levers = list(self.K["levers"])
        self.units, self.const = M.inverter_units(cfg["engine_path"], self.buses)
        self.curve = tuple(float(x) for x in cfg["curve_v"])
        self.s = np.asarray(cfg["s"], float) * float(cfg.get("scale_s", 1.0))
        self.bats = [u for u in self.units if u["kind"] == "bess"]
        self.bat_names = [u["name"] for u in self.bats]
        self.jb = [i for i, u in enumerate(self.units) if u["kind"] == "bess"]
        self.pv_u = [i for i, u in enumerate(self.units) if u["kind"] == "pv"]
        self.kb_cols = [self.levers.index("bess:" + n[len("BESS_"):]) for n in self.bat_names]
        self.i_ev, self.i_dr = self.levers.index("ev"), self.levers.index("resp_dr")
        self.switch_on = int(cfg["switch_on_min"])
        self.m = float(cfg["target_v"]) + 1.0 - P.V_LO          # C4 holds its target plus 1 V
        self.lead_e, self.tod_e, self.blo, self.bhi = lead_tod_tables(cfg["backoffs"])
        n = int(cfg["stop_min"]) + 1
        B, J = len(self.buses), len(self.bats)
        nan = np.nan
        self.h = {"v": np.full((n, B), nan), "p": np.full((n, J), nan), "p_tou": np.full((n, J), nan),
                  "ev_unc": np.full(n, nan), "ev_act": np.full(n, nan), "shed": np.full(n, nan),
                  "base": np.full(n, nan), "grid": np.full(n, nan), "v0": np.full((n, B), nan),
                  "pv_bus": np.full((n, len(self.pv_u)), nan), "noact_imp": np.full(n, nan)}
        self.pv_last = None
        self.shadow = {}
        self.plan = None
        self.plans = []
        self.planner = None
        self.n_fallback_minutes = 0
        self.first_minute = None
        self.disabled = None
        self.curve_engine = None

    # ------------------------------------------------------------------ installation
    def install(self, adapter_module):
        cos, rt = self.cosim, self
        orig_tou = cos.BESSController.tou_step
        orig_call = adapter_module.Ch5Controller.__call__
        orig_pv = cos.PVInterpolator.get_all_kw

        def pv_kw(self_pv, abs_minute):
            out = orig_pv(self_pv, abs_minute)
            rt.pv_last = dict(out)
            return out

        def tou_step(self_b, minute, dt_min=1.0):
            rt._battery_step(self_b, minute, dt_min, orig_tou)

        def call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr):
            rt._before(self_ad, voltages, minute, bess_list, ev, resp_mgr)
            return orig_call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr)

        cos.PVInterpolator.get_all_kw = pv_kw
        cos.BESSController.tou_step = tou_step
        adapter_module.Ch5Controller.__call__ = call
        return {"installed": True, "interface": "I1_track", "switch_on_min": self.switch_on, "m": self.m,
                "voltage_rows": bool(self.cfg.get("voltage_rows", True))}

    # ------------------------------------------------------------------ battery schedule
    def _battery_step(self, b, minute, dt_min, orig_tou):
        j = self.bat_names.index(b.name)
        active = minute >= self.switch_on and self.plan is not None
        if minute < self.switch_on:
            orig_tou(b, minute, dt_min)                              # the engine's schedule, once, on the real state
            self.shadow[b.name] = {f: getattr(b, f) for f in SHADOW_FIELDS}
            self.h["p_tou"][minute, j] = b.cmd_kw
            return
        real = {f: getattr(b, f) for f in SHADOW_FIELDS}
        sh = self.shadow.get(b.name, real)
        for f in SHADOW_FIELDS:                                      # the TOU schedule on its own state
            setattr(b, f, sh[f])
        orig_tou(b, minute, dt_min)                                   # also advances the shared signal filters once
        self.shadow[b.name] = {f: getattr(b, f) for f in SHADOW_FIELDS}
        p_tou = b.cmd_kw
        self.h["p_tou"][minute, j] = p_tou
        for f in SHADOW_FIELDS:
            setattr(b, f, real[f])
        if active:
            target = float(self.plan["p_now"][j])
        else:
            target = p_tou
            if j == 0:
                self.n_fallback_minutes += 1
        soc = b.soc_pct                                               # rail latch and ramp, as the engine's schedule
        if soc >= b.soc_max_pct - 0.5: b._chg_lock = True
        if soc <= b._chg_resume:       b._chg_lock = False
        if soc <= b.soc_min_pct + 0.5: b._dis_lock = True
        if soc >= b._dis_resume:       b._dis_lock = False
        if target < 0 and b._chg_lock: target = 0.0
        if target > 0 and b._dis_lock: target = 0.0
        target = max(-b.kw_rated, min(b.kw_rated, target))
        step = b.sc_ramp_kw * dt_min
        b.cmd_kw = b._prev_cmd + max(-step, min(step, target - b._prev_cmd))
        b._prev_cmd = b.cmd_kw
        b.mode = "TOU_CHRG" if b.cmd_kw < -1.0 else "TOU_DISCH" if b.cmd_kw > 1.0 else "TOU_IDLE"

    # ------------------------------------------------------------------ observation and planning
    def _before(self, ad, voltages, minute, bess_list, ev, resp_mgr):
        if self.first_minute is None:
            self.first_minute = minute
            # the scenario configuration sets the curve after the engine is loaded: read it at the first minute
            cv = tuple(BASE_V * float(getattr(self.cosim, k)) for k in ("VV_V1", "VV_V2", "VV_V3", "VV_V4"))
            self.curve_engine = cv
            if max(abs(a - b) for a, b in zip(cv, self.curve)) > 1e-6:
                self.disabled = "the curve in force (%s V) is not the model's (%s V)" % (cv, self.curve)
        by = {b.name: b for b in bess_list}
        t1 = minute - 1
        if t1 >= 0:
            fv = ad.h.final_v
            if fv is not None:
                self.h["v"][t1] = [BASE_V * float(fv.get(b, np.nan)) for b in self.buses]
            self.h["p"][t1] = [by[n].cmd_kw for n in self.bat_names]
            self.h["ev_act"][t1] = float(ev.actual_kw)
            self.h["shed"][t1] = float(resp_mgr.total_curtailed_kW())
            self._reconstruct(t1)
        self.h["ev_unc"][minute] = float(ev.get_uncontrolled_power(minute))
        self.h["base"][minute] = float(resp_mgr.total_base_kW())
        if self.pv_last is not None:
            self.h["pv_bus"][minute] = self._pv_by_bus(self.pv_last)
        dss = getattr(ad.h, "dss", None)
        if dss is not None:
            self.h["grid"][minute] = float(dss.get_total_power_kw())
        if minute >= self.switch_on and minute % STEP_MIN == 0:
            if self.disabled:
                self.plans.append({"t": int(minute), "ok": False, "reason": self.disabled})
                self.plan = None
            else:
                self._replan(minute, by)
        elif self.plan is not None and minute >= self.plan["t"] + STEP_MIN:
            self.plan = None                                           # a plan is used for its first step only

    def _pv_by_bus(self, pv_kw_now):
        out = []
        for i in self.pv_u:
            bus = self.units[i]["bus"]
            out.append(sum(v for n, v in pv_kw_now.items() if self._pv_bus_of(n) == bus))
        return out

    def _pv_bus_of(self, name):
        if not hasattr(self, "_pvmap"):
            self._pvmap = {row[0]: str(row[1]) for row in self.cosim.PV_SYSTEMS}
        return self._pvmap.get(name)

    def _headroom(self, p_bat, pv_bus):
        H = np.zeros((len(p_bat), len(self.units)))
        for k, j in enumerate(self.jb):
            H[:, j] = M.battery_headroom(p_bat[:, k], self.units[j]["kva"], self.const["qmax_frac"])
        for k, i in enumerate(self.pv_u):
            H[:, i] = M.pv_headroom(pv_bus[:, k], self.units[i]["kvas"], self.const["oversize"], self.const["qmax_frac"])
        return H

    def _w(self, dp, dev, shed):
        """K du (rows, B) from battery departures (rows, J), EV curtailed (rows,) and shed (rows,)."""
        Km = self.K["K"]
        return dp @ Km[:, self.kb_cols].T + dev[:, None] * Km[:, self.i_ev][None, :] + shed[:, None] * Km[:, self.i_dr][None, :]

    def _reconstruct(self, t):
        h = self.h
        if not (np.isfinite(h["v"][t]).all() and np.isfinite(h["p"][t]).all() and np.isfinite(h["p_tou"][t]).all()
                and np.isfinite(h["pv_bus"][t]).all()):
            return
        p, pt = h["p"][t][None, :], h["p_tou"][t][None, :]
        dev = np.array([h["ev_unc"][t] - h["ev_act"][t]])
        shed = np.array([h["shed"][t]])
        w = self._w(p - pt, dev, shed)
        pvb = h["pv_bus"][t][None, :]
        H, H0 = self._headroom(p, pvb), self._headroom(pt, pvb)
        h["v0"][t] = F.reconstruct(h["v"][t][None, :], w, H, H0, self.units, self.s, self.curve)[0]
        if np.isfinite(h["grid"][t]):
            h["noact_imp"][t] = h["grid"][t] + float((p - pt).sum()) + dev[0] + shed[0]

    def _persist(self, x, t, k):
        """Same-day-type persistence of history x (minutes from 0) for target minutes k, issued at t."""
        r = F.ref_minutes(k, t, 0)
        out = np.full((len(k),) + x.shape[1:], np.nan)
        ok = r >= 0
        out[ok] = x[r[ok]]
        return out

    def _steps(self, t):
        k = np.arange(t, t + F.HORIZON_MIN)
        st, tail = F.steps_of(k - t)
        return k, st, tail

    def _agg(self, vals, st, how="mean"):
        K = int(st.max()) + 1
        out = np.zeros((K,) + vals.shape[1:])
        for i in range(K):
            m = st == i
            out[i] = getattr(np, "nan" + how)(vals[m], axis=0)
        return out

    def _replan(self, t, by):
        h = self.h
        rec = {"t": int(t), "ok": False, "reason": None}
        fc = F.forecast(h["v0"][:t], 0, t, t + F.HORIZON_MIN - 1)
        if fc is None or len(fc["k"]) < F.HORIZON_MIN or not np.isfinite(fc["lo"]).all():
            rec["reason"] = "no forecast of the no-action voltage"
            self.plans.append(rec)
            self.plan = None
            return
        k, st, tail = self._steps(t)
        Ksteps = int(st.max()) + 1
        V0 = self._agg(fc["lo"], st, "min").T                      # (B, K): a 15-minute step is constant anyway
        V0_hi = self._agg(fc["hi"], st, "max").T
        p_tou = self._agg(self._persist(h["p_tou"], t, k), st).T
        ev_fc = self._agg(self._persist(h["ev_unc"], t, k), st)
        base = self._agg(self._persist(h["base"], t, k), st)
        pvb = self._agg(self._persist(h["pv_bus"], t, k), st)
        imp = self._agg(self._persist(h["noact_imp"], t, k), st)
        lead_h = (k - t) / 60.0
        tod_h = (k % F.DAY) / 60.0
        li = np.clip(np.searchsorted(self.lead_e, lead_h, side="right") - 1, 0, len(self.lead_e) - 2)
        di = np.clip(np.searchsorted(self.tod_e, tod_h, side="right") - 1, 0, len(self.tod_e) - 2)
        blo = self._agg(self.blo[li, di], st, "max")
        bhi = self._agg(self.bhi[li, di], st, "max")
        blo = np.minimum(blo, self.m)
        bhi = np.minimum(bhi, P.V_HI - P.V_PV)
        if not all(np.isfinite(a).all() for a in (V0, V0_hi, p_tou, ev_fc, base, pvb, imp)):
            rec["reason"] = "a forecast is missing (history too short)"
            self.plans.append(rec)
            self.plan = None
            return
        H0 = self._headroom(p_tou.T, pvb)
        fv_lo = M.vv_fraction(V0.T[:, [u["bus_index"] for u in self.units]], self.curve)
        fv_hi = M.vv_fraction(V0_hi.T[:, [u["bus_index"] for u in self.units]], self.curve)
        Q0, Q0_hi = (H0 * fv_lo).sum(axis=1), (H0 * fv_hi).sum(axis=1)
        dt = np.where(np.arange(Ksteps) < F.N15, STEP_MIN / 60.0, TAIL_STEP_MIN / 60.0)
        if self.planner is None:
            self.planner = P.Planner(self._static(dt))
        bats = [by[n] for n in self.bat_names]
        price = np.array([self._price(int(t + 60 * (lead_h[st == i][0]))) for i in range(Ksteps)])
        e0 = np.array([b.soc_pct / 100.0 * b.kwh_rated for b in bats])
        e0c = np.clip(e0, self.planner.emin, self.planner.emax)         # a state just past a rail is planned from it
        rec["e0_clipped_kwh"] = float(np.abs(e0c - e0).max())
        dyn = {"e0": e0c,
               "p_prev": np.array([b.cmd_kw for b in bats]), "p_tou": np.clip(p_tou, -self._pmax()[:, None], self._pmax()[:, None]),
               "V0": V0, "V0_hi": np.maximum(V0_hi, V0), "beta_lo": blo.T if blo.ndim > 1 else np.broadcast_to(blo, (len(self.buses), Ksteps)),
               "beta_hi": bhi.T if bhi.ndim > 1 else np.broadcast_to(bhi, (len(self.buses), Ksteps)), "m": self.m,
               "ev_fc": np.maximum(ev_fc, 0.0), "load_fc": np.maximum(base, 0.0)[None, :], "pnet": imp,
               "price": price, "reserve": self._tou_reserve(e0c, p_tou, dt),
               "omega": float(self.cfg.get("omega", self.cosim.TOU_PEAK_C / 100.0)), "rho": 0.0,
               "Q0": Q0, "Q0_hi": Q0_hi, "H_pv": np.maximum(H0[:, self.pv_u].T, 0.0),
               "form_abs": L.upper_form(V0_hi.T, self.curve)}
        if dyn["beta_lo"].shape != (len(self.buses), Ksteps):
            dyn["beta_lo"] = np.broadcast_to(np.asarray(blo).reshape(1, -1), (len(self.buses), Ksteps))
            dyn["beta_hi"] = np.broadcast_to(np.asarray(bhi).reshape(1, -1), (len(self.buses), Ksteps))
        t0 = time.perf_counter()
        try:
            out = self.planner.solve(dyn, time_budget=float(self.cfg.get("time_budget_s", 60.0)))
        except ValueError as e:
            rec["reason"] = "planner refused its inputs: %s" % e
            self.plans.append(rec)
            self.plan = None
            return
        rec.update({"ok": bool(out["ok"]), "seconds": time.perf_counter() - t0, "relaxed": out.get("relaxed_hard_rows"),
                    "stages": [(s_["tier"], s_["status"]) for s_ in out["stages"]],
                    "simultaneous_steps": out.get("simultaneous_steps")})
        if not out["ok"]:
            rec["reason"] = "the solve failed"
            self.plans.append(rec)
            self.plan = None
            return
        rec.update({"p_now": [float(x) for x in out["p"][:, 0]], "e_end": [float(x) for x in out["e"][:, -1]],
                    "V0_now_min": float(V0[:, 0].min()), "beta_lo_now": float(np.asarray(dyn["beta_lo"])[:, 0].max()),
                    "tiers": out.get("tiers")})
        self.plans.append(rec)
        self.plan = {"t": int(t), "p_now": out["p"][:, 0].copy()}

    def _tou_reserve(self, e0, p_tou, dt):
        """Terminal reserve: the energy each battery would hold at the end of the horizon under the forecast TOU
        schedule from its present state (the no-action reference), within the planner's limits. A plan may end
        below it only by paying omega per kWh in tier C."""
        if not self.cfg.get("reserve_tou", True):
            return np.zeros(len(e0))
        e = e0.copy()
        eta = 0.95
        for k in range(p_tou.shape[1]):
            p = p_tou[:, k]
            e = e - np.where(p > 0, p / eta, p * eta) * dt[k]
            e = np.clip(e, self.planner.emin, self.planner.emax)
        return e

    def _pmax(self):
        return np.array([u["kva"] / self.const["oversize"] for u in self.bats])

    def _price(self, minute):
        c = self.cosim
        return (c.TOU_PEAK_C if c.is_tou_peak(minute) else c.TOU_OFFPEAK_C) / 100.0

    def _static(self, dt):
        Km = self.K["K"]
        cfgs = {c["name"]: c for c in self.cosim.BESS_CONFIGS}
        kwh = np.array([float(cfgs[n]["kwh_rated"]) for n in self.bat_names])
        smin = np.array([float(cfgs[n].get("soc_min_pct", 10.0)) for n in self.bat_names])
        smax = np.array([float(cfgs[n].get("soc_max_pct", 95.0)) for n in self.bat_names])
        pmax = self._pmax()
        hz, kap = L.battery_chord(self.units, self.const, {n: pmax[i] for i, n in enumerate(self.bat_names)})
        Hz, Hmin = np.zeros(len(self.units)), np.zeros(len(self.units))
        Hz[self.jb] = hz
        Hmin[self.jb] = hz - kap * pmax
        st = {"dt": dt, "eta": 0.95, "pmax": pmax, "emin": (smin + E_MARGIN_PCT) / 100.0 * kwh,
              "emax": (smax - E_MARGIN_PCT) / 100.0 * kwh, "Kb": Km[:, self.kb_cols], "Kev": Km[:, self.i_ev],
              "Kdr": Km[:, [self.i_dr]], "Kpv": np.zeros((len(self.buses), 0)),
              "pv_buses": [self.buses.index(b) for b in sorted({self.units[i]["bus"] for i in self.pv_u})],
              "voltage_rows": bool(self.cfg.get("voltage_rows", True)),
              "simultaneous": str(self.cfg.get("simultaneous", "allow"))}
        if st["voltage_rows"]:
            st["reactive"] = {"s": self.s, "unit_bus": [u["bus_index"] for u in self.units], "bat_unit": self.jb,
                              "curve": self.curve, "Hz": Hz, "Hmin": Hmin, "kappa": kap}
        return st

    # ------------------------------------------------------------------ record
    def summary(self):
        ok = [p for p in self.plans if p["ok"]]
        secs = np.array([p["seconds"] for p in ok]) if ok else np.array([np.nan])
        return {"replans": len(self.plans), "replans_ok": len(ok),
                "replans_failed": len(self.plans) - len(ok),
                "reasons": sorted({p["reason"] for p in self.plans if p["reason"]}),
                "solve_seconds_median": float(np.nanmedian(secs)), "solve_seconds_max": float(np.nanmax(secs)),
                "fallback_minutes_after_switch_on": int(self.n_fallback_minutes),
                "relaxed_hard_rows": int(sum(1 for p in ok if p.get("relaxed"))),
                "replans_with_e0_clipped": int(sum(1 for p in self.plans if p.get("e0_clipped_kwh", 0.0) > 1e-9)),
                "plans_with_simultaneous_steps": int(sum(1 for p in ok if p.get("simultaneous_steps"))),
                "curve_in_force_v": self.curve_engine, "disabled": self.disabled}

    def write(self, path):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for p in self.plans:
                f.write(json.dumps(p, default=float) + "\n")

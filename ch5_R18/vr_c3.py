"""vr_c3.py - Comparator C3: the surface-informed coordinated dispatcher.

Shares SupervisoryFrontEnd and CommandConditioner with C2 (identical front
end, proposal decision 4). What differs is only the step from severity to
command. Implemented decisions (30 Sep 2026):
  1  per-bus requirement (one severity s from the worst bus, one requirement
     per violating bus);
  2  eligibility floor: a lever serves a bus only if |K| x dependable >= 0.1 V;
  3  requirement sized against the UNCONTROLLED voltage:
       V_unc_b = F[V_b] - F[sum_j K[b][j] u_j(t-1)]
     with F the conference first-order lag applied to both terms, so the
     action does not withdraw itself when it succeeds;
  6  buses without any measured lever (2, 4 until Block E) are logged, never
     dispatched blind.
Merit order (lexicographic): onset feasibility (filter) -> cost class
(0 = suspend own background command / EV deferral within floor; 1 = costed)
-> volts per kW at the bus -> payback ratio -> comfort proxy (|setpoint step|
in K; the surface stores no comfort column).  Allocation walks the order and
takes min(dependable, residual need / |K|), where dependable = magnitude -
band (lower edge).  Thermal modes are discrete: within a building the
smallest sufficient mode is chosen, else the largest; one mode per building.
Fallback: a bus left with residual need after all eligible levers, where an
eligible thermal lever was REFUSED by the surface, engages the conference
thermal rule (state-blind) for that lever and is flagged.

The core is engine-agnostic: decide(voltages, minute, obs) -> Decision.
ch5_adapter.py binds it to g2b_engine.run_cosim.

R2 changes (1 Oct 2026):
  * storage 'active' magnitude measured from the BACKGROUND command, not
    from zero (R1 could target above rating when TOU was already
    discharging; the engine clamps silently and the own-effect estimate of
    decision 3 inherited the error);
  * EV limiting is COSTED (cost class 1) by default: in this engine curtailed
    EV energy is never recharged (EVFleetModel.compute_power has no
    deferral). Option ev_cost_class=0 reproduces R1 (proposal option b);
  * decision 5, delivery check: report_delivery() compares delivered with
    commanded per lever; a lever below 50 % for 15 consecutive minutes is
    excluded until the state machine returns to NORMAL;
  * commit_applied(): the adapter reports the injection actually applied
    (after SoC clipping); decision 3's own-effect estimate uses it;
  * dates outside the two characterised seasons: thermal levers refused
    with reason 'season not characterised'.
R2 decisions of 2 Oct 2026 (author):
  * EV limiting costed (confirmed);
  * A: the fallback obeys the 0.1 V floor - a refused lever qualifies only if
    its state-independent dependable effect (fb_query.mode_median_dependable;
    zero for an idle plant) clears V_FLOOR_PU at the bus in need;
  * B: thermal levers priced at the 60-minute surface row where possible;
    only a DURATION refusal triggers a second query at 120 minutes. The
    duration used is logged per candidate and per refusal.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from vr_frontend import (FrontEndConfig, SupervisoryFrontEnd,
                         ConditioningConfig, CommandConditioner, FrontEndOut)

PU_PER_V = 1.0 / 250.0
V_FLOOR_PU = 0.1 * PU_PER_V           # decision 2: 0.1 V eligibility floor
RESP_CAP = 0.30                       # Ch.4 S4.4.1 responsive cap

# setpoint step from the Chapter 3 baseline (mode 3 = 23/21 C), kelvin
SBRC_MODE_STEP_K = {1: -2.0, 2: -1.0, 4: +1.0, 5: +2.0, 6: +3.0}
SBRC_BASELINE_MODE = 3
ENT1_BASELINE_MODE = 1
ENT1_SHED_MODE = 2                    # 25 C; depth not differentiated (Ch.4)


@dataclass
class PlantObservation:
    """Everything the dispatcher needs beyond the bus voltages."""
    season: str                                  # 'summer' | 'winter'
    weekend: bool
    bess_bg_kw: Dict[str, float]                 # unit -> background command (+ = discharge)
    bess_rated_kw: Dict[str, float]
    bess_dis_headroom_kw: Dict[str, float]       # SoC-feasible discharge CAPABILITY (0..rated), absolute
    bess_chg_headroom_kw: Dict[str, float]       # SoC-feasible charge CAPABILITY (0..rated), absolute
    ev_kw: float                                 # current uncontrolled EV draw
    resp_base_kw: float                          # fleet responsive baseline
    sbrc_zone_C: Optional[float]
    sbrc_hvac_kw: float
    ent1_zone_C: Optional[float]
    ent1_hvac_kw: float
    ent1_active_min_30: float                    # plant-minutes staged in last 30 min


@dataclass
class C3Config:
    enable_hvac: bool = True
    occ_start_h: float = 8.0
    occ_end_h: float = 18.0
    t_comfort_hi: float = 26.0
    t_comfort_lo: float = 21.0
    ev_floor_pct: float = 20.0
    thermal_min_hold_min: int = 10
    thermal_max_hold_min: int = 240
    thermal_cooldown_min: int = 60
    ent1_max_calls_per_day: int = 1
    ent1_min_gap_min: int = 240
    ent1_band_frac: float = 0.30        # DESIGN CHOICE, flagged: surface gives
                                        # a duty-conditioned magnitude only
    thermal_price_duration_min: float = 60.0      # decision B: 60 where possible,
    thermal_price_duration_alt_min: float = 120.0 # else 120 (duration refusals only)
    # ablations
    no_locational: bool = False         # C3a
    no_band: bool = False               # C3b
    no_refusal: bool = False            # C3c (fb_query allow_extrapolation)
    ladder_order: bool = False          # C3d
    s_hvac_fallback: float = 0.35       # conference thermal gate (fallback)
    s_broadcast_fallback: float = 0.80
    ev_cost_class: int = 1              # decision: (a) costed. 0 = R1 / option (b)
    delivery_ratio_min: float = 0.50    # decision 5
    delivery_strikes: int = 15          # decision 5 (consecutive minutes)
    delivery_min_cmd_kw: float = 5.0    # below this a ratio is not meaningful


@dataclass
class Candidate:
    lever: str            # K column key, e.g. 'bess:SBRC', 'resp_dr', 'sbrc_hvac'
    tag: str              # 'suspend' | 'active' | 'ev' | 'resp' | 'mode4' ...
    cost_class: int
    magnitude_kw: float   # net-injection-equivalent, in the acting direction
    band_kw: float
    onset_min: float
    payback_r: float
    comfort_k: float
    group: Optional[str] = None       # mutual-exclusion group ('sbrc', 'ent1')
    mode: Optional[int] = None
    allocated_kw: float = 0.0
    price_dur: Optional[float] = None # surface event length used (decision B)

    @property
    def dependable_kw(self) -> float:
        return max(0.0, self.magnitude_kw - self.band_kw)


@dataclass
class Decision:
    state: str
    severity: float
    direction: int                          # +1 raise voltage, -1 lower, 0 none
    bess_target_kw: Dict[str, float]        # absolute, after ramp
    ev_limit_pct: float
    resp_dr_frac: float
    sbrc_mode: int
    ent1_mode: int
    log: dict = field(default_factory=dict)


class C3Controller:
    supervisory = True

    def __init__(self, cfg: C3Config, fe_cfg: FrontEndConfig,
                 cond_cfg: ConditioningConfig, surface, k_matrix: dict):
        self.cfg = cfg
        self.fe = SupervisoryFrontEnd(fe_cfg)
        self.cond = CommandConditioner(cond_cfg)
        self.surface = surface
        self.buses = list(k_matrix["buses"])
        self.K = {b: dict(k_matrix["K"][b]) for b in self.buses}
        if cfg.no_locational:                                   # C3a
            own = [k_matrix["K"][b][f"bess:{u}"] for u, b in
                   (("SBRC", "17"), ("MikeCodd", "12"), ("SciSpace", "12"),
                    ("iAccel", "11"), ("AIIM", "10"), ("Central", "13"),
                    ("Ent1", "14"))]
            kbar = float(np.mean(own))
            for b in self.buses:
                for key in list(self.K[b]):
                    if not math.isnan(self.K[b][key]):
                        self.K[b][key] = kbar
        # per-bus filters and own-effect filters (same Euler lag as the front end)
        self._a = 1.0 / max(1.0, fe_cfg.v_tau_min)
        self._vf: Dict[str, Optional[float]] = {b: None for b in self.buses}
        self._ef: Dict[str, float] = {b: 0.0 for b in self.buses}
        self._vunc_prev: Dict[str, Optional[float]] = {b: None for b in self.buses}
        self._u_prev: Dict[str, float] = {}        # lever -> net injection kW
        # thermal state
        self._sbrc_mode = SBRC_BASELINE_MODE
        self._sbrc_since = None
        self._sbrc_cooldown_until = -1
        self._ent1_mode = ENT1_BASELINE_MODE
        self._ent1_since = None
        self._ent1_calls_day = (-1, 0)
        self._ent1_last_call = -10**9
        self.n_hvac_calls = 0
        self.n_fallback_min = 0
        # decision 5 delivery check
        self._strikes: Dict[str, int] = {}
        self._excluded: Dict[str, int] = {}       # lever -> minute excluded
        self.delivery_events: list = []
        self.last_fe = None

    # ------------------------------------------------------------ helpers
    def _occupied(self, minute):
        h = (minute % 1440) / 60.0
        return self.cfg.occ_start_h <= h < self.cfg.occ_end_h

    def _k(self, bus: str, lever: str) -> float:
        return self.K.get(bus, {}).get(lever, float("nan"))

    def _update_filters(self, fe: FrontEndOut):
        """Per-bus filtered voltage and filtered own effect, then V_unc."""
        vunc = {}
        for b in self.buses:
            v = fe.finite.get(b)
            if v is None:
                continue
            self._vf[b] = v if self._vf[b] is None else self._vf[b] + self._a * (v - self._vf[b])
            own = 0.0
            for lever, u in self._u_prev.items():
                k = self._k(b, lever)
                if not math.isnan(k):
                    own += k * u
            self._ef[b] += self._a * (own - self._ef[b])
            vunc[b] = self._vf[b] - self._ef[b]
        return vunc

    # ------------------------------------------------------- candidates
    def _candidates(self, d: int, fe: FrontEndOut, obs: PlantObservation,
                    minute: int) -> tuple[List[Candidate], List[dict]]:
        c = self.cfg
        cands, refusals = [], []
        # storage
        for u, rated in obs.bess_rated_kw.items():
            pbg = obs.bess_bg_kw.get(u, 0.0)
            suspend = max(0.0, -d * pbg)                   # oppose direction d
            if suspend > 0:
                cands.append(Candidate(f"bess:{u}", "suspend", 0, suspend, 0.0,
                                       0.0, 0.0, 0.0))
            # headroom beyond the background command, in direction d (R2 fix)
            if d > 0:
                active = obs.bess_dis_headroom_kw.get(u, 0.0) - max(pbg, 0.0)
            else:
                active = obs.bess_chg_headroom_kw.get(u, 0.0) - max(-pbg, 0.0)
            active = max(0.0, active)
            if f"bess:{u}" in self._excluded:
                active = 0.0
            if active > 0:
                cands.append(Candidate(f"bess:{u}", "active", 1, active,
                                       0.02 * active, 0.0, 0.0, 0.0))
        if d > 0:
            ev = obs.ev_kw * (1.0 - c.ev_floor_pct / 100.0)
            if ev > 0 and "ev" not in self._excluded:
                cands.append(Candidate("ev", "ev", c.ev_cost_class, ev, 0.0,
                                       0.0, 0.0, 0.0))
            resp = RESP_CAP * obs.resp_base_kw
            if resp > 0 and "resp_dr" not in self._excluded:
                cands.append(Candidate("resp_dr", "resp", 1, resp, 0.0, 0.0,
                                       0.0, 0.0))
        # thermal gates identical in spirit to C2: occupancy, persistence, comfort
        sustained = fe.uv_sustained if d > 0 else fe.ov_sustained
        gates = c.enable_hvac and self._occupied(minute) and sustained
        season_ok = obs.season in ("summer", "winter")
        if gates and not season_ok:
            refusals.append({"lever": "sbrc_hvac", "mode": None,
                             "reason": f"season not characterised ({obs.season})"})
        if (gates and season_ok and obs.sbrc_zone_C is not None
                and "sbrc_hvac" not in self._excluded
                and minute >= self._sbrc_cooldown_until):
            comfort_ok = (obs.sbrc_zone_C < c.t_comfort_hi) if d > 0 else \
                         (obs.sbrc_zone_C > c.t_comfort_lo)
            modes = (4, 5, 6) if d > 0 else (1, 2)
            for m in modes if comfort_ok else ():
                dur = c.thermal_price_duration_min
                q = self.surface.query_sbrc(
                    obs.season, m, dur, obs.sbrc_zone_C,
                    ref_mean_hvac_kW=obs.sbrc_hvac_kw,
                    allow_extrapolation=c.no_refusal)
                if q.refused and q.code == "duration":          # decision B
                    dur = c.thermal_price_duration_alt_min
                    q = self.surface.query_sbrc(
                        obs.season, m, dur, obs.sbrc_zone_C,
                        ref_mean_hvac_kW=obs.sbrc_hvac_kw,
                        allow_extrapolation=c.no_refusal)
                if q.refused:
                    fbdep = (0.0 if q.code == "idle" else
                             self.surface.mode_median_dependable(obs.season, m, dur))
                    refusals.append({"lever": "sbrc_hvac", "mode": m,
                                     "reason": q.reason, "code": q.code,
                                     "price_dur": dur, "fb_dependable_kw": fbdep})
                    continue
                mag = -d * q.dP_kW
                if mag <= 0:
                    continue
                cands.append(Candidate("sbrc_hvac", f"mode{m}", 1, mag,
                                       0.0 if c.no_band else q.band_kW,
                                       q.onset_min or 0.0, q.payback_r or 0.0,
                                       abs(SBRC_MODE_STEP_K[m]), group="sbrc",
                                       mode=m, price_dur=dur))
        if (gates and season_ok and d > 0 and obs.ent1_zone_C is not None
                and "ent1_hvac" not in self._excluded
                and obs.ent1_zone_C < c.t_comfort_hi and self._ent1_allowed(minute)):
            q = self.surface.query_ent1(obs.season, obs.ent1_hvac_kw,
                                        obs.ent1_active_min_30, weekend=obs.weekend)
            if q.refused:
                refusals.append({"lever": "ent1_hvac", "mode": ENT1_SHED_MODE,
                                 "reason": q.reason, "code": q.code, "price_dur": None,
                                 "fb_dependable_kw": 0.0 if q.code == "idle" else
                                 (1.0 - c.ent1_band_frac) * max(obs.ent1_hvac_kw - 3.265, 0.0)})
            else:
                mag = -q.dP_kW
                if mag > 0:
                    cands.append(Candidate("ent1_hvac", f"mode{ENT1_SHED_MODE}", 1,
                                           mag, 0.0 if c.no_band else c.ent1_band_frac * mag,
                                           q.onset_min or 0.0, q.payback_r or 0.0,
                                           2.0, group="ent1", mode=ENT1_SHED_MODE))
        return cands, refusals

    def _ent1_allowed(self, minute) -> bool:
        day = minute // 1440
        d0, n = self._ent1_calls_day
        n_today = n if d0 == day else 0
        if self._ent1_mode != ENT1_BASELINE_MODE:
            return True                       # already engaged: may continue
        return (n_today < self.cfg.ent1_max_calls_per_day
                and minute - self._ent1_last_call >= self.cfg.ent1_min_gap_min)

    # -------------------------------------------------------- allocation
    @staticmethod
    def _ladder_rank(cand: Candidate, d: int) -> int:
        """Conference ladder order (C3d ablation): UV: EV, BESS, HVAC, DR;
        OV: BESS, HVAC."""
        if d > 0:
            order = {"ev": 0, "suspend": 1, "active": 1, "resp": 3}
            return order.get(cand.tag, 2)
        return {"suspend": 0, "active": 0}.get(cand.tag, 1)

    def _allocate(self, d: int, need: Dict[str, float], cands: List[Candidate],
                  budgets: Dict[str, float], log: dict):
        cap = {i: c.dependable_kw for i, c in enumerate(cands)}
        taken_groups = set()
        excluded = []
        for b in sorted(need, key=lambda x: -need[x]):
            if need[b] <= 0:
                continue
            elig = []
            for i, c in enumerate(cands):
                k = self._k(b, c.lever)
                if math.isnan(k):
                    continue
                if k * c.dependable_kw < V_FLOOR_PU:           # decision 2
                    excluded.append((b, c.lever, c.tag, "below 0.1 V floor"))
                    continue
                if cap[i] <= 0:
                    continue
                if c.onset_min > budgets.get(b, math.inf):
                    excluded.append((b, c.lever, c.tag, "onset beyond budget"))
                    continue
                elig.append((i, c, k))
            if self.cfg.ladder_order:
                elig.sort(key=lambda t: (self._ladder_rank(t[1], d), -t[2]))
            else:
                elig.sort(key=lambda t: (t[1].cost_class, -t[2], t[1].payback_r,
                                         t[1].comfort_k))
            for i, c, k in elig:
                if need[b] <= V_FLOOR_PU * 0.5 or cap[i] <= 0:
                    continue
                if c.group:
                    if c.group in taken_groups:
                        continue
                    # discrete mode: smallest sufficient within the group, else largest
                    grp = [(j, cc, kk) for j, cc, kk in elig
                           if cc.group == c.group and cap[j] > 0]
                    suff = [t for t in grp if t[2] * cap[t[0]] >= need[b]]
                    j, cc, kk = (min(suff, key=lambda t: cap[t[0]]) if suff
                                 else max(grp, key=lambda t: cap[t[0]]))
                    amount = cap[j]
                    cc.allocated_kw = cc.magnitude_kw     # the whole mode
                    cap[j] = 0.0
                    taken_groups.add(c.group)
                    for bb in need:
                        kb = self._k(bb, cc.lever)
                        if not math.isnan(kb):
                            need[bb] -= kb * amount
                    continue
                amount = min(cap[i], need[b] / k)
                c.allocated_kw += amount
                cap[i] -= amount
                for bb in need:
                    kb = self._k(bb, c.lever)
                    if not math.isnan(kb):
                        need[bb] -= kb * amount
        log["excluded"] = excluded

    # ---------------------------------------------------------------- main
    def decide(self, voltages: Dict[str, float], minute: int,
               obs: PlantObservation) -> Decision:
        c = self.cfg
        fe = self.fe.step(voltages)
        self.last_fe = fe
        log = {"minute": minute}
        if fe.no_data:
            return self._background(fe, obs, 0, log)
        vunc = self._update_filters(fe)
        if fe.state == "NORMAL":
            return self._background(fe, obs, 0, log)

        d = +1 if fe.state == "UNDERVOLTAGE" else -1
        s = fe.severity
        thr = self.fe.cfg.v_act_lo if d > 0 else self.fe.cfg.v_act_hi
        vstat = self.fe.cfg.v_stat_lo if d > 0 else self.fe.cfg.v_stat_hi
        need, budgets, unmeasured = {}, {}, []
        for b, vu in vunc.items():
            gap = (thr - vu) if d > 0 else (vu - thr)
            if gap <= 0:
                continue
            req = s * gap
            if all(math.isnan(self._k(b, l)) for l in self.K[b]):
                unmeasured.append((b, req))              # decision 6
                continue
            need[b] = req
            prev = self._vunc_prev.get(b)
            rate = (vu - prev) if prev is not None else 0.0
            worsening = (rate < 0) if d > 0 else (rate > 0)
            dist = (vu - vstat) if d > 0 else (vstat - vu)
            # Onset budget: minutes before the uncontrolled voltage reaches the
            # statutory limit at the current filtered rate. It exists to
            # exclude levers too slow to PREVENT a breach; once the limit is
            # already crossed (dist <= 0) nothing is excluded on onset - the
            # merit order then puts the fastest adequate lever first.
            if worsening and abs(rate) > 1e-9 and dist > 0:
                budgets[b] = dist / abs(rate)
            else:
                budgets[b] = math.inf
        for b, vu in vunc.items():
            self._vunc_prev[b] = vu
        log.update({"state": fe.state, "severity": s, "direction": d,
                    "v_filtered": {b: self._vf[b] for b in vunc},
                    "v_uncontrolled": dict(vunc), "own_effect": {b: self._ef[b] for b in vunc},
                    "need_pu": dict(need), "onset_budget_min": dict(budgets),
                    "unmeasured_bus_need": unmeasured})

        cands, refusals = self._candidates(d, fe, obs, minute)
        need0 = dict(need)
        self._allocate(d, need, cands, budgets, log)

        # fallback: residual need at a bus where an eligible thermal lever was refused
        # decision A (2 Oct 2026): a refused lever may hand over to the
        # state-blind conference rule only if its state-independent dependable
        # effect clears the same 0.1 V floor as every other lever (decision 2).
        fallback = []
        for b in need0:
            if need[b] > V_FLOOR_PU:
                for r in refusals:
                    k = self._k(b, r["lever"])
                    if (not math.isnan(k) and s >= c.s_hvac_fallback
                            and k * r.get("fb_dependable_kw", 0.0) >= V_FLOOR_PU):
                        fallback.append({"bus": b, **r})
        thermal_fb = {r["lever"] for r in fallback}
        if fallback:
            self.n_fallback_min += 1

        # ---- commands ----
        u_now: Dict[str, float] = {}
        bess_target = {}
        for u, rated in obs.bess_rated_kw.items():
            pbg = obs.bess_bg_kw.get(u, 0.0)
            alloc = sum(cc.allocated_kw for cc in cands if cc.lever == f"bess:{u}")
            target = pbg + d * alloc
            if alloc > 0:
                cmd = self.cond.ramped_bess(u, rated, target)
            else:
                cmd = pbg
                self.cond.note_background(u, pbg)
            bess_target[u] = cmd
            u_now[f"bess:{u}"] = cmd - pbg
        ev_alloc = sum(cc.allocated_kw for cc in cands if cc.lever == "ev")
        ev_pct = (100.0 * (1.0 - ev_alloc / obs.ev_kw)) if obs.ev_kw > 0 else 100.0
        ev_pct = self.cond.ramped_ev(ev_pct)
        u_now["ev"] = obs.ev_kw * (1.0 - ev_pct / 100.0) if d > 0 else 0.0
        resp_alloc = sum(cc.allocated_kw for cc in cands if cc.lever == "resp_dr")
        resp_frac = (resp_alloc / (RESP_CAP * obs.resp_base_kw)) if obs.resp_base_kw > 0 else 0.0
        resp_frac = float(np.clip(resp_frac, 0.0, 1.0))
        u_now["resp_dr"] = resp_frac * RESP_CAP * obs.resp_base_kw

        sbrc_sel = [cc for cc in cands if cc.lever == "sbrc_hvac" and cc.allocated_kw > 0]
        sbrc_mode = self._thermal_hold("sbrc", sbrc_sel[0].mode if sbrc_sel else None,
                                       minute, SBRC_BASELINE_MODE)
        if sbrc_mode == SBRC_BASELINE_MODE and "sbrc_hvac" in thermal_fb:
            lvl = (5 if s >= c.s_broadcast_fallback else 4) if d > 0 else 2
            sbrc_mode = self._thermal_hold("sbrc", lvl, minute, SBRC_BASELINE_MODE)
        u_now["sbrc_hvac"] = (sbrc_sel[0].magnitude_kw * d) if sbrc_sel else 0.0
        ent1_sel = [cc for cc in cands if cc.lever == "ent1_hvac" and cc.allocated_kw > 0]
        ent1_mode = self._ent1_hold(ENT1_SHED_MODE if ent1_sel else None, minute)
        u_now["ent1_hvac"] = ent1_sel[0].magnitude_kw if ent1_sel else 0.0
        self._u_prev = u_now
        if sbrc_sel or ent1_sel:
            self.n_hvac_calls += 1

        log["excluded_levers"] = dict(self._excluded)
        log.update({
            "candidates": [{"lever": cc.lever, "tag": cc.tag, "cost": cc.cost_class,
                            "mag_kw": round(cc.magnitude_kw, 3), "band_kw": round(cc.band_kw, 3),
                            "alloc_kw": round(cc.allocated_kw, 3), "dur": cc.price_dur}
                           for cc in cands],
            "refusals": refusals, "fallback": fallback,
            "residual_need_pu": dict(need),
            "predicted_dV_pu": {b: sum(self._k(b, l) * u for l, u in u_now.items()
                                       if not math.isnan(self._k(b, l)))
                                for b in vunc},
        })
        return Decision(fe.state, s, d, bess_target, ev_pct, resp_frac,
                        sbrc_mode, ent1_mode, log)

    # ----------------------------------------------------- adapter hooks
    def commit_applied(self, applied_u: Dict[str, float]):
        """Adapter reports the net injection deviations actually applied
        this minute (after SoC clipping). Electrical levers only; thermal
        levers keep their predicted magnitude (no in-minute measurement)."""
        for lever, u in applied_u.items():
            self._u_prev[lever] = float(u)

    def report_delivery(self, minute: int, commanded: Dict[str, float],
                        delivered: Dict[str, float]):
        """Decision 5. commanded/delivered: lever -> kW of net-injection
        deviation. A lever whose delivered/commanded ratio stays below
        delivery_ratio_min for delivery_strikes consecutive minutes (while
        |commanded| >= delivery_min_cmd_kw) is excluded until NORMAL."""
        c = self.cfg
        for lever, cmd in commanded.items():
            if abs(cmd) < c.delivery_min_cmd_kw or lever in self._excluded:
                self._strikes[lever] = 0
                continue
            ratio = delivered.get(lever, 0.0) / cmd
            if ratio < c.delivery_ratio_min:
                self._strikes[lever] = self._strikes.get(lever, 0) + 1
                if self._strikes[lever] >= c.delivery_strikes:
                    self._excluded[lever] = minute
                    self._u_prev.pop(lever, None)
                    self.delivery_events.append(
                        {"minute": minute, "lever": lever, "ratio": ratio,
                         "commanded_kw": cmd, "delivered_kw": delivered.get(lever, 0.0)})
            else:
                self._strikes[lever] = 0

    def _background(self, fe, obs, d, log):
        if fe.state == "NORMAL" and self._excluded:
            self._excluded.clear()                  # decision 5: reset at NORMAL
            self._strikes.clear()
        for u, pbg in obs.bess_bg_kw.items():
            self.cond.note_background(u, pbg)
        ev_pct = self.cond.ramped_ev(100.0)
        self._u_prev = {}
        sbrc = self._thermal_hold("sbrc", None, log["minute"], SBRC_BASELINE_MODE)
        ent1 = self._ent1_hold(None, log["minute"])
        log.update({"state": fe.state, "severity": fe.severity, "direction": 0})
        return Decision(fe.state, fe.severity, 0, dict(obs.bess_bg_kw), ev_pct, 0.0,
                        sbrc, ent1, log)

    def _thermal_hold(self, which, wanted_mode, minute, baseline):
        c = self.cfg
        cur, since = self._sbrc_mode, self._sbrc_since
        if wanted_mode is not None and wanted_mode != baseline:
            if cur == baseline:
                cur, since = wanted_mode, minute
            elif since is not None and minute - since >= c.thermal_max_hold_min:
                cur, since = baseline, None
                self._sbrc_cooldown_until = minute + c.thermal_cooldown_min
            elif wanted_mode != cur and since is not None and minute - since >= c.thermal_min_hold_min:
                cur, since = wanted_mode, minute
        else:
            if cur != baseline and since is not None and minute - since >= c.thermal_min_hold_min:
                cur, since = baseline, None
        self._sbrc_mode, self._sbrc_since = cur, since
        return cur

    def _ent1_hold(self, wanted_mode, minute):
        c = self.cfg
        day = minute // 1440
        if wanted_mode is not None:
            if self._ent1_mode == ENT1_BASELINE_MODE:
                d0, n = self._ent1_calls_day
                self._ent1_calls_day = (day, (n if d0 == day else 0) + 1)
                self._ent1_mode, self._ent1_since = wanted_mode, minute
                self._ent1_last_call = minute
            elif minute - self._ent1_since >= c.thermal_max_hold_min:
                self._ent1_mode, self._ent1_since = ENT1_BASELINE_MODE, None
        else:
            if self._ent1_mode != ENT1_BASELINE_MODE and \
                    minute - self._ent1_since >= c.thermal_min_hold_min:
                self._ent1_mode, self._ent1_since = ENT1_BASELINE_MODE, None
        return self._ent1_mode


def load_k(path) -> dict:
    return json.loads(open(path).read())

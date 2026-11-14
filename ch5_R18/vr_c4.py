"""vr_c4.py - C4, the grid-to-building (G2B) controller (release R14; design
approved by the author on 7 Oct 2026, doc "G2B controller paper plan").

C4 keeps C3's core unchanged and inherits it by subclassing (vr_c3.py is not
edited):
- the measured sensitivity matrix K;
- the Chapter 4 flexibility surface with structured refusal;
- the candidate levers and their gates (occupancy, persistence, comfort,
  season, cooldown, Enterprise 1 call limits);
- thermal holds, the delivery check and command conditioning.

Four changes, each traced to the post-hoc diagnosis (POSTHOC_DIAGNOSIS.md):

1. SENSING after Layer 1. The adapter passes the previous minute's FINAL bus
   voltages, i.e. a one-minute telemetry delay. C4 itself only receives
   "v_meas".
2. SCHEDULE FEED-FORWARD. Each building battery's TOU command bg_j(t) is
   shaped into s_j(t). A change that lowers voltage is limited so that the
   predicted lowest voltage stays at or above 222 V + m_uv, but never slower
   than a floor ramp (ff_floor_frac x rating per minute). The schedule
   therefore always completes.
3. REQUIREMENT SIZED TO THE FULL GAP, with no filter. For every bus b:
       V_unc_b(t) = V_b(t-1) + sum_j K_bj (s_j(t) - P_j(t-1))
                    - sum_{l not battery} K_bl u_l(t-1)
       r_uv_b = max(0, (222 + m_uv)/250 - V_unc_b)                 [pu]
4. PV CURTAILMENT RECOVERY. At the PV buses (11, 12, 17):
       r_pv_b = max(0, V_unc_b + sum_p K_b,col(p) curt_p(t-1) - (246 - m_pv)/250)
   - curt_p is the PV power Layer 1 volt-watt curtailed at PV bus p in the
     previous minute.
   - col(p) is the co-located battery column (bus 11 -> iAccel, 12 -> MikeCodd,
     17 -> SBRC), used as the PV injection sensitivity.
   - Refinement of the approved wording: r_pv is evaluated every minute, not
     only after a curtailed minute. Because V_unc removes C4's own absorption,
     the requirement holds while C4's charging is what keeps the inverters out
     of volt-watt, instead of releasing and letting curtailment return.

Undervoltage takes precedence: when any r_uv is positive, C4 acts only on r_uv.

Independent review of R14 (7 Oct 2026), fixes before release:
- the shaped schedule s is limited to what each battery can deliver this
  minute (SoC headroom and rating), so V_unc never counts a discharge or
  charge the battery cannot give;
- HOLD limits each held allocation to what its tag means at that minute;
- C4xS omits the curtailment restore term (pv_restore=False);
- C4xZ's own-effect filter measures C4's action relative to s;
- C4-OPT excludes levers whose onset exceeds every bus's onset budget, and
  prices every cost-class-0 lever as suspension, as the greedy ranks them.

R16 (author's decision, 10 Oct 2026, after the smoke runs on the real
network): STORAGE BEFORE SERVICE CURTAILMENT (service_last). EV limiting and
responsive-load reduction become cost class 2. Battery action and the thermal
levers (held within the comfort band, with payback) stay in class 1, and
suspension of a building's own opposing schedule stays class 0. Both
allocators therefore use a building's stored energy before they cut a
service. With one class (R14, R15), the greedy ranked levers by volts per kW
alone: at bus 17 the EV chargers (0.032 V/kW) came before the SBRC battery
(0.028 V/kW) on the same bus, and on 2 Jan 2023 (7 MVA, PV x1) C4 curtailed
86 kWh of EV charging in one hour while that battery, 92.2 to 86.5 % charged,
gave 6 kWh beyond its schedule (C4_SMOKE_REVIEW.md). The engine does not
carry curtailed EV energy forward, so that energy is not delivered. C3 is
unchanged; the ablation C4xM restores the one-class order.
R16 implementation detail, DEPLETION TAPER (independent review of R16):
with storage first, a battery can carry the whole requirement until it is
empty, and its discharge capability then falls from its rating to zero
within a minute, while the EV limit can move only 10 % per minute. In the
review's synthetic case (11.8 V sag at bus 17, SBRC alone with 60 kWh, EV
fleet 250 kW, no responsive load) the voltage then fell to 215.8 V; with the
one-class order it stayed above 220.6 V. So, with service_last, a battery's
extra discharge x_j (the allocation on top of its shaped schedule s_j) is
limited so that the two together stay within what its remaining energy can
sustain for depletion_taper_min minutes (8, the time the EV limit needs to
ramp from 100 % to its 20 % floor):
    x_j <= max(0, 60 E_j / T_taper - max(s_j, 0))   [kW; E_j in kWh]
The extra discharge then fades over a tail that decays with time constant
T_taper while class 2 ramps in. The schedule itself is not capped: a battery
whose own schedule exceeds 60 E_j / T_taper runs at its schedule until it
is empty, as in R15 and in every controller (second R16 review: over 156
synthetic cases with scheduled discharge, C4 was at worst 0.72 V below C4xM
and never below 216 V; the taper was never more than 0.02 V worse than no
taper). E_j comes from the adapter (bess_energy_kwh); without it there is no
taper. C4xM has no taper.

R15 (author's decision, 8 Oct 2026): decision B (price a thermal lever at the
60-minute surface row where possible, at 120 minutes only after a duration
refusal) is applied to Enterprise 1 as well as SBRC (ent1_duration_retry).
The Chapter 4 surface has winter Enterprise 1 rows at 120 minutes only, so
without the retry the lever is refused in every winter minute. C3 retries
for SBRC only and is unchanged. In summer the retry never triggers.

Allocation:
- C4 allocates greedily, as C3 (cost class, then volts per kW), with the
  R16 cost classes above.
- C4-OPT (optimal=True) solves the same per-minute problem exactly as a MILP
  (scipy.optimize.milp):
      min  sum c_i x_i + sum c mu_i z_i + M sum sigma_b
      s.t. sum_i K_b,i x_i + sum_i K_b,i dep_i z_i + sigma_b >= r_b
           0 <= x_i <= dep_i; at most one thermal mode per building; z binary
  - c = cost_suspend (0.001) per kW for class 0 (suspending a building's own
    schedule), cost_other (1) for class 1 and cost_service (20) for class 2.
    R16: a class-1 lever is cheaper per volt at a bus than a class-2 lever
    whenever cost_service / cost_other exceeds the ratio of their
    sensitivities there. The largest such ratio in the registered matrices
    (7, 15 and 25 MVA cells) is 8.2 (25 MVA), so 20 keeps the class order
    for continuous levers at any number of buses: every sensitivity is
    positive, so replacing d kW of a class-2 lever by 8.2 d kW of a class-1
    lever with spare capacity keeps every bus covered and costs less (test
    C14; R16 review: no exception in 900 random instances). Departures from
    the greedy's order come from elsewhere: a thermal mode is taken whole,
    so a small requirement can cost less with a few kW of a class-2 lever
    than with a whole mode; and the greedy's 0.1 V eligibility floor is not
    imposed on the optimum. The most expensive volt from a class-2 lever
    stays well below the slack penalty (test C14).
  - Physical contributions are used at every bus; the greedy's 0.1 V
    eligibility floor is a heuristic and is not imposed on the optimum.
  - The slack sigma (penalty M per volt) keeps the problem feasible when the
    levers are short.
  - Rows are written in volts (K x 250) for numerical conditioning.
- Ramp-feasible candidates (R14 implementation detail): before either
  allocator runs, each battery's candidates are limited to what the command
  conditioner's ramp (10 % of rating per minute) can reach this minute, and
  the EV candidate to its 10 %/min ramp. Without this the greedy can move
  suspension between units faster than the ramp allows, and the realised
  voltage falls short of the requirement (test C3b, 222.79 V against 223 V).
  C3 has the same property; it is not changed. The greedy's 0.1 V
  eligibility floor is tested on each lever's full capability, not on its
  ramp-capped part (C4._allocate; otherwise a battery whose one-minute ramp
  is worth less than 0.1 V could never start). R16: "full" means after the
  depletion taper, so a nearly empty battery leaves the greedy's choice.

Release: when no requirement remains, the last allocation is held for
release_hold_min minutes. Batteries then return to the shaped schedule at
return_ramp_frac x rating per minute, avoiding the ladder's one-step return
(POSTHOC D15). Once returned, they follow s exactly.

Not inherited from C3: the thermal fallback to the conference rule. It needs
the front-end severity, which C4 does not use.

Ablations (paper ablation ladder; set by the driver):

| Ablation | How it is set |
|---|---|
| C4xS | sensing before Layer 1 (driver: --sensing pre; pv_restore=False, because the step-5 voltage already contains the uncurtailed PV, engine step 3) |
| C4xF | feedforward=False (s = bg) |
| C4xZ | full_sizing=False: C3's sizing for undervoltage (severity x gap on the 10-minute filtered uncontrolled voltage, no margin, front-end UNDERVOLTAGE state); the PV requirement is unchanged |
| C4xP | pv_recovery=False |
| C4xM | service_last=False: the one-class order of R14 and R15 (EV limiting and responsive load in class 1 with the batteries); R16 |
"""
from __future__ import annotations

import collections
import dataclasses
import math
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Dict, Optional

import numpy as np

from vr_c3 import (C3Controller, Candidate, Decision, PlantObservation,  # noqa: F401
                   RESP_CAP, SBRC_BASELINE_MODE, ENT1_SHED_MODE,
                   V_FLOOR_PU)

PU_PER_V = 1.0 / 250.0
PV_BUS_COLUMN = {"11": "bess:iAccel", "12": "bess:MikeCodd", "17": "bess:SBRC"}
NON_BATTERY = ("ev", "resp_dr", "sbrc_hvac", "ent1_hvac")
SERVICE_LEVERS = ("ev", "resp_dr")       # R16: cost class 2 when service_last


@dataclass
class C4Config:
    m_uv_v: float = 1.0               # margin above the 222 V action threshold
    m_pv_v: float = 0.5               # margin below the 246 V volt-watt start
    v_uv_v: float = 222.0
    v_vw_v: float = 246.0
    v_stat_lo_v: float = 216.0
    v_stat_hi_v: float = 253.0
    ff_floor_frac: float = 0.05       # floor ramp of a voltage-lowering schedule change
    release_hold_min: int = 5
    return_ramp_frac: float = 0.10    # equals ConditioningConfig.bess_ramp_frac
    cost_suspend: float = 0.001
    cost_other: float = 1.0
    slack_penalty_per_v: float = 1.0e5  # per volt of unmet requirement (C4-OPT); covering 1 V costs ~35-85
    sustain_win_min: int = 20
    sustain_frac: float = 0.5
    rate_tau_min: float = 10.0        # filter used ONLY for onset-rate estimates
    floor_v: float = 0.05             # a requirement below this is none (C3: half the 0.1 V floor)
    feedforward: bool = True
    full_sizing: bool = True
    pv_recovery: bool = True
    optimal: bool = False
    pv_restore: bool = True           # add back last minute's curtailment (post sensing); False for C4xS
    ent1_duration_retry: bool = True   # R15 (author, 8 Oct 2026): decision B for Enterprise 1 too (see _candidates)
    service_last: bool = True         # R16 (author, 10 Oct 2026): EV limiting and responsive load in cost class 2
    cost_service: float = 20.0        # R16: C4-OPT cost per kW of a class-2 lever (see module docstring)
    depletion_taper_min: float = 8.0  # R16: depletion taper (module docstring); only with service_last; 0 = off


class C4Controller(C3Controller):
    """Engine-agnostic: decide(v_meas, minute, obs, curt_by_bus) -> Decision."""

    def __init__(self, c3cfg, c4cfg: C4Config, fe_cfg, cond_cfg, surface, k_matrix: dict):
        super().__init__(c3cfg, fe_cfg, cond_cfg, surface, k_matrix)
        self.c4 = c4cfg
        self._s_prev: Optional[Dict[str, float]] = None
        self._bg_prev: Optional[Dict[str, float]] = None
        self._zero_run = 10 ** 9
        self._last = None                         # (d, alloc per lever-tag, ev_pct, resp_frac)
        self._returning: Dict[str, bool] = {}
        w = int(c4cfg.sustain_win_min)
        self._hist = {+1: collections.deque(maxlen=w), -1: collections.deque(maxlen=w)}
        self._rf: Dict[str, Optional[float]] = {b: None for b in self.buses}
        self._rf_prev: Dict[str, Optional[float]] = {b: None for b in self.buses}
        self.n_opt_fail = 0
        self.n_ff_minutes = 0
        self.ff_deferred_kwh = 0.0
        self.last_fe = None

    # ------------------------------------------------------------ helpers
    def _measured(self, b):
        return not all(math.isnan(self._k(b, l)) for l in self.K[b])

    def _kz(self, b, lever):
        k = self._k(b, lever)
        return 0.0 if math.isnan(k) else k

    def _others(self, b):
        return sum(self._kz(b, l) * self._u_prev.get(l, 0.0) for l in NON_BATTERY)

    def _p_prev(self, bg):
        if self._bg_prev is None:
            return dict(bg)
        return {u: self._bg_prev[u] + self._u_prev.get(f"bess:{u}", 0.0) for u in bg}

    def _shape(self, v, bg, rated, p_prev, lo, hi):
        """Schedule feed-forward. Returns (s, alpha, lowering kW requested, kW allowed).

        R14 review fix: the schedule and the previous shaped value are first
        limited to what each battery can deliver this minute ([lo, hi] =
        [-charge headroom, discharge headroom], SoC and rating). Otherwise s
        could keep a discharge the battery can no longer give (e.g. after the
        TOU discharge latch), the adapter's SoC clip would remove it, and
        V_unc would count an injection that never happens."""
        c = self.c4
        bge = {u: float(np.clip(bg[u], lo[u], hi[u])) for u in bg}
        if not c.feedforward or self._s_prev is None:
            return bge, 1.0, 0.0, 0.0
        T = (c.v_uv_v + c.m_uv_v) * PU_PER_V
        sp = {u: float(np.clip(self._s_prev[u], lo[u], hi[u])) for u in bg}
        rise = {u: max(0.0, bge[u] - sp[u]) for u in bg}
        drop = {u: max(0.0, sp[u] - bge[u]) for u in bg}
        alpha = 1.0
        for b in self.buses:
            if b not in v or not self._measured(b):
                continue
            base = v[b] + sum(self._kz(b, f"bess:{u}") * (sp[u] + rise[u] - p_prev[u])
                              for u in bg) - self._others(b)
            L = sum(self._kz(b, f"bess:{u}") * drop[u] for u in bg)
            if L > 1e-12:
                alpha = min(alpha, max(0.0, base - T) / L)
        alpha = float(np.clip(alpha, 0.0, 1.0))
        s, req, allowed = {}, 0.0, 0.0
        for u in bg:
            step = 0.0
            if drop[u] > 0:
                step = min(drop[u], max(alpha * drop[u], c.ff_floor_frac * rated[u]))
            s[u] = sp[u] + rise[u] - step
            req += drop[u]
            allowed += step
        return s, alpha, req, allowed

    def _taper(self, d, s, cands, energy, log):
        """R16 depletion taper (module docstring). Limits each battery's extra
        discharge so that s_j plus it stays within 60 E_j / T_taper kW."""
        c = self.c4
        tapered = {}
        if c.service_last and c.depletion_taper_min > 0 and d > 0 and energy:
            for cc in cands:
                if not (cc.lever.startswith("bess:") and cc.tag == "active"):
                    continue
                u = cc.lever.split(":", 1)[1]
                e = energy.get(u)
                if e is None:
                    continue
                lim = max(0.0, 60.0 * max(0.0, e) / c.depletion_taper_min - max(s.get(u, 0.0), 0.0))
                if cc.dependable_kw > lim + 1e-9:
                    tapered[u] = round(cc.dependable_kw - lim, 3)
                    cc.magnitude_kw = lim + cc.band_kw
        log["taper_kw"] = tapered

    def _sustained(self, d):
        h = self._hist[d]
        return sum(h) >= self.c4.sustain_frac * self.c4.sustain_win_min

    def _ramp_caps(self, d, s, rated, ev_kw, cands, log):
        """Limit battery and EV candidates to what the command ramp can deliver
        this minute (R14 implementation detail, test C3b).

        C3's candidates ignore the ramp limits of the command conditioner, so
        an allocation can promise kW that ramped_bess / ramped_ev then withhold
        and the realised voltage falls short of the requirement. For battery u
        in direction d the reachable command is prev_u + d x step_u, so the
        allocation on top of s_u is at most d x (prev_u + d x step_u - s_u).
        The room is given to the unit's suspension first (the greedy and the
        MILP take it first, being cheapest) and then to its active capacity.
        The EV limit moves by at most ev_ramp_pct per minute and never below
        ev_min_pct. Thermal and DR commands have no ramp limit.
        """
        cc_cfg = self.cond.cfg
        capped = {}
        room = {}
        for u, r in rated.items():
            prev = self.cond.prev_bess_cmd.get(u, s[u])
            step = cc_cfg.bess_ramp_frac * r
            room[u] = max(0.0, d * (prev + d * step - s[u]))
        for cc in cands:
            cc.full_dep_kw = cc.dependable_kw          # for the eligibility floor (_allocate)
        order = sorted(range(len(cands)), key=lambda i: (cands[i].cost_class, i))
        for i in order:
            cc = cands[i]
            if cc.lever.startswith("bess:"):
                u = cc.lever.split(":", 1)[1]
                dep = cc.dependable_kw
                take = min(dep, room.get(u, 0.0))
                if take < dep - 1e-9:
                    capped[f"{cc.lever}:{cc.tag}"] = round(dep - take, 3)
                    cc.magnitude_kw = take + cc.band_kw
                room[u] = room.get(u, 0.0) - take
            elif cc.lever == "ev" and d > 0 and ev_kw > 0:
                pct_lo = max(cc_cfg.ev_min_pct, self.cond.prev_ev_pct - cc_cfg.ev_ramp_pct)
                lim = max(0.0, ev_kw * (1.0 - pct_lo / 100.0))
                if cc.dependable_kw > lim + 1e-9:
                    capped["ev"] = round(cc.dependable_kw - lim, 3)
                    cc.magnitude_kw = lim + cc.band_kw
        log["ramp_capped_kw"] = capped

    # --------------------------------------------------------- decision
    def decide(self, v_meas: Dict[str, float], minute: int, obs: PlantObservation,
               curt_by_bus: Optional[Dict[str, float]] = None,
               bess_energy_kwh: Optional[Dict[str, float]] = None) -> Decision:
        """bess_energy_kwh (R16): energy each battery can still deliver above its
        discharge floor, for the depletion taper; None disables the taper."""
        c = self.c4
        curt_by_bus = curt_by_bus or {}
        v = {b: x for b, x in v_meas.items() if x is not None and np.isfinite(x)}
        bg = dict(obs.bess_bg_kw)
        rated = dict(obs.bess_rated_kw)
        log = {"minute": minute}
        if not v:
            dec = self._background(SimpleNamespace(state="NO_DATA", severity=0.0), obs, 0, log)
            self._bg_prev, self._s_prev = bg, dict(bg)
            return dec
        p_prev = self._p_prev(bg)
        lo = {u: -max(0.0, obs.bess_chg_headroom_kw.get(u, 0.0)) for u in bg}
        hi = {u: max(0.0, obs.bess_dis_headroom_kw.get(u, 0.0)) for u in bg}
        s, alpha, ff_req, ff_allowed = self._shape(v, bg, rated, p_prev, lo, hi)
        if ff_req > ff_allowed + 1e-9:
            self.n_ff_minutes += 1
        self.ff_deferred_kwh += max(0.0, ff_req - ff_allowed) / 60.0

        # uncontrolled estimate (unfiltered)
        vunc = {}
        for b in self.buses:
            if b not in v or not self._measured(b):
                continue
            vunc[b] = v[b] + sum(self._kz(b, f"bess:{u}") * (s[u] - p_prev[u]) for u in s) \
                - self._others(b)
        # rate filter (onset budgets only)
        a = 1.0 / max(1.0, c.rate_tau_min)
        for b, x in vunc.items():
            self._rf_prev[b] = self._rf[b]
            self._rf[b] = x if self._rf[b] is None else self._rf[b] + a * (x - self._rf[b])

        T_uv = (c.v_uv_v + c.m_uv_v) * PU_PER_V
        r_uv: Dict[str, float] = {}
        sev = 0.0
        if c.full_sizing:
            r_uv = {b: max(0.0, T_uv - x) for b, x in vunc.items()}
        else:                                               # C4xZ: C3's sizing
            fe = self.fe.step(v)
            self.last_fe = fe
            # R14 review fix: C3's own-effect filter must see C4's action relative to
            # the shaped schedule s (the allocation is added on top of s), not
            # relative to the TOU schedule; otherwise the feed-forward deferral
            # s - bg would be credited as the controller's own support.
            saved = self._u_prev
            if self._s_prev is not None and self._bg_prev is not None:
                self._u_prev = dict(saved)
                for u in self._s_prev:
                    key = f"bess:{u}"
                    self._u_prev[key] = saved.get(key, 0.0) - (self._s_prev[u] - self._bg_prev[u])
            try:
                vunc_f = self._update_filters(fe)
            finally:
                self._u_prev = saved
            sev = fe.severity
            log["v_unc_c3"] = dict(vunc_f)
            if fe.state == "UNDERVOLTAGE":
                thr = self.fe.cfg.v_act_lo
                r_uv = {b: sev * max(0.0, thr - x) for b, x in vunc_f.items() if self._measured(b)}
        r_pv: Dict[str, float] = {}
        if c.pv_recovery:
            T_pv = (c.v_vw_v - c.m_pv_v) * PU_PER_V
            for b in PV_BUS_COLUMN:
                if b not in vunc:
                    continue
                restore = (sum(self._kz(b, PV_BUS_COLUMN[p]) * kw for p, kw in curt_by_bus.items()
                               if p in PV_BUS_COLUMN) if c.pv_restore else 0.0)
                r_pv[b] = max(0.0, vunc[b] + restore - T_pv)
        floor = c.floor_v * PU_PER_V
        uv_any = any(x > floor for x in r_uv.values())
        pv_any = any(x > floor for x in r_pv.values())
        d = +1 if uv_any else (-1 if pv_any else 0)
        self._hist[+1].append(1 if uv_any else 0)
        self._hist[-1].append(1 if pv_any else 0)
        unmeasured = [b for b in v if b not in vunc]
        log.update({"v_unc": dict(vunc), "r_uv_pu": dict(r_uv), "r_pv_pu": dict(r_pv),
                    "ff_alpha": alpha, "ff_req_kw": ff_req, "ff_allowed_kw": ff_allowed,
                    "s_kw": dict(s), "curt_kw": dict(curt_by_bus), "unmeasured": unmeasured,
                    "severity_c3": sev})

        if d == 0:
            self._zero_run += 1
            if self._last is not None and self._zero_run <= c.release_hold_min:
                dec = self._hold(s, obs, minute, log)
            else:
                self._last = None
                dec = self._release(s, obs, minute, log)
            self._bg_prev, self._s_prev = bg, s
            return dec

        self._zero_run = 0
        need = dict(r_uv if d > 0 else r_pv)
        # onset budgets from the filtered rate (as C3, decision 'onset feasibility')
        vstat = (c.v_stat_lo_v if d > 0 else c.v_stat_hi_v) * PU_PER_V
        budgets = {}
        for b in need:
            prev, now = self._rf_prev.get(b), self._rf.get(b)
            rate = (now - prev) if (prev is not None and now is not None) else 0.0
            worsening = (rate < 0) if d > 0 else (rate > 0)
            dist = ((vunc[b] - vstat) if d > 0 else (vstat - vunc[b])) if b in vunc else 0.0
            budgets[b] = dist / abs(rate) if (worsening and abs(rate) > 1e-9 and dist > 0) else math.inf
        obs_s = dataclasses.replace(obs, bess_bg_kw=dict(s))
        fe_like = SimpleNamespace(uv_sustained=self._sustained(+1), ov_sustained=self._sustained(-1))
        cands, refusals = self._candidates(d, fe_like, obs_s, minute)
        self._taper(d, s, cands, bess_energy_kwh, log)
        self._ramp_caps(d, s, rated, obs.ev_kw, cands, log)
        need0 = dict(need)
        if c.optimal:
            ok = self._allocate_opt(d, need, cands, log, budgets)
            if not ok:
                self.n_opt_fail += 1
                for cc in cands:
                    cc.allocated_kw = 0.0
                need = dict(need0)
                self._allocate(d, need, cands, budgets, log)
        else:
            self._allocate(d, need, cands, budgets, log)
        dec = self._commands(d, s, obs, minute, cands, log)
        log.update({"need_pu": need0, "residual_need_pu": dict(need), "refusals": refusals,
                    "candidates": [{"lever": cc.lever, "tag": cc.tag, "cost": cc.cost_class,
                                    "mag_kw": round(cc.magnitude_kw, 3), "band_kw": round(cc.band_kw, 3),
                                    "alloc_kw": round(cc.allocated_kw, 3), "dur": cc.price_dur}
                                   for cc in cands]})
        self._last = (d, {(cc.lever, cc.tag): cc.allocated_kw for cc in cands if cc.allocated_kw > 0},
                      dec.ev_limit_pct, dec.resp_dr_frac)
        self._bg_prev, self._s_prev = bg, s
        return dec

    def _allocate(self, d, need, cands, budgets, log):
        """C3's greedy allocation (vr_c3.C3Controller._allocate, copied without
        change except one line). The 0.1 V eligibility floor (C3 decision 2)
        is tested on the lever's FULL capability (full_dep_kw, set before the
        ramp caps and, R16, after the depletion taper); the amount allocated
        is limited by the ramp-capped
        capability. Testing the floor on the ramp-capped amount would exclude
        every battery whose one-minute ramp (10 % of rating) is worth less than
        0.1 V at the worst bus, so it could never start ramping (found in the
        R14 integration test N4: SBRC excluded at bus 10 for this reason)."""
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
                if k * getattr(c, "full_dep_kw", c.dependable_kw) < V_FLOOR_PU:   # decision 2 (R14: full capability)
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

    def _candidates(self, d, fe, obs, minute):
        """C3's candidates, plus (only with ent1_duration_retry) decision B for
        Enterprise 1. Decision B prices a thermal lever at the 60-minute
        surface row where possible and at 120 minutes only after a duration
        refusal. C3 implements the retry for SBRC only. The Chapter 4 surface
        has winter Enterprise 1 rows at 120 minutes only, so without the
        retry the Enterprise 1 shed is refused in every winter minute, while
        in summer (60-minute rows exist) the retry never triggers. The retry
        uses C3's own gates: it runs only where C3 queried Enterprise 1 and
        was refused for duration."""
        cands, refusals = super()._candidates(d, fe, obs, minute)
        if self.c4.ent1_duration_retry:
            self._ent1_retry(obs, cands, refusals)
        if self.c4.service_last:                       # R16: storage before service curtailment
            for cc in cands:
                if cc.lever in SERVICE_LEVERS:
                    cc.cost_class = 2
        return cands, refusals

    def _ent1_retry(self, obs, cands, refusals):
        """R15 Enterprise 1 retry (see _candidates); mutates cands and refusals."""
        c = self.cfg
        for i, rf in enumerate(refusals):
            if rf.get("lever") != "ent1_hvac" or "not sampled" not in str(rf.get("reason", "")):
                continue
            dur = c.thermal_price_duration_alt_min
            q = self.surface.query_ent1(obs.season, obs.ent1_hvac_kw, obs.ent1_active_min_30,
                                        duration_min=dur, weekend=obs.weekend)
            if q.refused:
                refusals[i] = dict(rf, reason=f"{rf['reason']}; retried at {dur:.0f} min: {q.reason}",
                                   price_dur=dur)
                break
            refusals.pop(i)
            mag = -q.dP_kW
            if mag > 0:
                cands.append(Candidate("ent1_hvac", f"mode{ENT1_SHED_MODE}", 1,
                                       mag, 0.0 if c.no_band else c.ent1_band_frac * mag,
                                       q.onset_min or 0.0, q.payback_r or 0.0,
                                       2.0, group="ent1", mode=ENT1_SHED_MODE, price_dur=dur))
            break

    # ----------------------------------------------------- command build
    def _commands(self, d, s, obs, minute, cands, log, state=None) -> Decision:
        """Compose commands from allocations (C3's composition, background = s)."""
        u_now: Dict[str, float] = {}
        target = {}
        for u, rated in obs.bess_rated_kw.items():
            pbg = s[u]
            alloc = sum(cc.allocated_kw for cc in cands if cc.lever == f"bess:{u}")
            if alloc > 0:
                cmd = self.cond.ramped_bess(u, rated, pbg + d * alloc)
                self._returning[u] = True
            elif self._returning.get(u):
                cmd = self._ramp_back(u, rated, pbg)
            else:
                cmd = pbg
                self.cond.note_background(u, pbg)
            target[u] = cmd
            u_now[f"bess:{u}"] = cmd - obs.bess_bg_kw.get(u, 0.0)
        ev_alloc = sum(cc.allocated_kw for cc in cands if cc.lever == "ev")
        ev_pct = (100.0 * (1.0 - ev_alloc / obs.ev_kw)) if (obs.ev_kw > 0 and d > 0) else 100.0
        ev_pct = self.cond.ramped_ev(ev_pct)
        u_now["ev"] = obs.ev_kw * (1.0 - ev_pct / 100.0)
        resp_alloc = sum(cc.allocated_kw for cc in cands if cc.lever == "resp_dr")
        resp_frac = (resp_alloc / (RESP_CAP * obs.resp_base_kw)) if (obs.resp_base_kw > 0 and d > 0) else 0.0
        resp_frac = float(np.clip(resp_frac, 0.0, 1.0))
        u_now["resp_dr"] = resp_frac * RESP_CAP * obs.resp_base_kw
        sbrc_sel = [cc for cc in cands if cc.lever == "sbrc_hvac" and cc.allocated_kw > 0]
        sbrc_mode = self._thermal_hold("sbrc", sbrc_sel[0].mode if sbrc_sel else None,
                                       minute, SBRC_BASELINE_MODE)
        u_now["sbrc_hvac"] = (sbrc_sel[0].magnitude_kw * d) if sbrc_sel else 0.0
        ent1_sel = [cc for cc in cands if cc.lever == "ent1_hvac" and cc.allocated_kw > 0]
        ent1_mode = self._ent1_hold(ENT1_SHED_MODE if ent1_sel else None, minute)
        u_now["ent1_hvac"] = ent1_sel[0].magnitude_kw if ent1_sel else 0.0
        self._u_prev = u_now
        if sbrc_sel or ent1_sel:
            self.n_hvac_calls += 1
        if state is None:
            state = "UNDERVOLTAGE" if d > 0 else "PV_RECOVERY"
        rmax = max([*log.get("r_uv_pu", {}).values(), *log.get("r_pv_pu", {}).values(), 0.0])
        sev = float(np.clip(rmax / (6.0 * PU_PER_V), 0.0, 1.0))
        log["excluded_levers"] = dict(self._excluded)
        log.update({"state": state, "direction": d})
        return Decision(state, sev, d, target, ev_pct, resp_frac, sbrc_mode, ent1_mode, log)

    def _ramp_back(self, u, rated, pbg):
        prev = self.cond.prev_bess_cmd.get(u, pbg)
        step = self.c4.return_ramp_frac * rated
        cmd = float(np.clip(pbg, prev - step, prev + step))
        self.cond.prev_bess_cmd[u] = cmd
        if abs(cmd - pbg) <= 1e-9:
            self._returning[u] = False
        return cmd

    def _hold(self, s, obs, minute, log) -> Decision:
        d, alloc, _ev, _resp = self._last
        cands = []
        for (lever, tag), kw in alloc.items():
            cc = Candidate(lever, tag, 0, kw, 0.0, 0.0, 0.0, 0.0)
            cc.allocated_kw = kw
            if lever.startswith("bess:"):
                # R14 review fix: limit each held allocation to what its tag means
                # NOW, as _candidates would: suspension at most the part of s that
                # opposes d; active at most the headroom beyond s in direction d.
                # The sum then stays within SoC headroom and rating.
                u = lever.split(":", 1)[1]
                if tag == "suspend":
                    lim = max(0.0, -d * s[u])
                elif d > 0:
                    lim = max(0.0, obs.bess_dis_headroom_kw.get(u, 0.0) - max(s[u], 0.0))
                else:
                    lim = max(0.0, obs.bess_chg_headroom_kw.get(u, 0.0) - max(-s[u], 0.0))
                cc.allocated_kw = min(kw, lim)
            if lever.endswith("_hvac"):
                cc.mode = int(tag.replace("mode", "")) if tag.startswith("mode") else None
                cc.group = "sbrc" if lever == "sbrc_hvac" else "ent1"
            cands.append(cc)
        log.update({"need_pu": {}, "residual_need_pu": {}, "refusals": [],
                    "candidates": [{"lever": cc.lever, "tag": cc.tag, "alloc_kw": round(cc.allocated_kw, 3)}
                                   for cc in cands]})
        return self._commands(d, s, obs, minute, cands, log, state="HOLD")

    def _release(self, s, obs, minute, log) -> Decision:
        if self._excluded:
            self._excluded.clear()                         # decision 5: reset when nothing is needed
            self._strikes.clear()
        target = {}
        for u, rated in obs.bess_rated_kw.items():
            if self._returning.get(u):
                target[u] = self._ramp_back(u, rated, s[u])
            else:
                target[u] = s[u]
                self.cond.note_background(u, s[u])
        ev_pct = self.cond.ramped_ev(100.0)
        self._u_prev = {"resp_dr": 0.0, "sbrc_hvac": 0.0, "ent1_hvac": 0.0}
        sbrc = self._thermal_hold("sbrc", None, minute, SBRC_BASELINE_MODE)
        ent1 = self._ent1_hold(None, minute)
        state = "RETURN" if any(self._returning.values()) else "NORMAL"
        log.update({"state": state, "direction": 0, "need_pu": {}, "residual_need_pu": {},
                    "refusals": [], "candidates": [], "excluded_levers": {}})
        return Decision(state, 0.0, 0, target, ev_pct, 0.0, sbrc, ent1, log)

    # ---------------------------------------------------- C4-OPT (MILP)
    def _allocate_opt(self, d, need, cands, log, budgets=None) -> bool:
        """Exact per-minute allocation. Mutates cand.allocated_kw and need
        (residual). Returns False if the solver fails (caller falls back).
        Same lever set as the greedy: a lever whose onset exceeds the onset
        budget of every bus with a requirement is excluded (R14 review fix);
        the greedy's 0.1 V eligibility floor is not imposed (module docstring).
        Cost per kW by cost class: cost_suspend (0), cost_other (1),
        cost_service (2, R16)."""
        from scipy.optimize import milp, LinearConstraint, Bounds
        c = self.c4
        budgets = budgets or {}
        buses = [b for b in need if need[b] > 0]
        if not buses:
            log["opt"] = {"status": "no need"}
            return True
        idx_x, idx_z = [], []
        for i, cc in enumerate(cands):
            if cc.dependable_kw <= 0:
                continue
            if all(cc.onset_min > budgets.get(b, math.inf) for b in buses):
                continue
            (idx_z if cc.group else idx_x).append(i)
        nx, nz, ns = len(idx_x), len(idx_z), len(buses)
        n = nx + nz + ns
        cost = np.zeros(n)
        lb, ub = np.zeros(n), np.zeros(n)
        integ = np.zeros(n)
        unit_cost = {0: c.cost_suspend, 1: c.cost_other, 2: c.cost_service}
        for k, i in enumerate(idx_x):
            cc = cands[i]
            cost[k] = unit_cost[cc.cost_class]
            ub[k] = cc.dependable_kw
        for k, i in enumerate(idx_z):
            cost[nx + k] = unit_cost[cands[i].cost_class] * cands[i].magnitude_kw
            ub[nx + k] = 1.0
            integ[nx + k] = 1
        for k in range(ns):
            cost[nx + nz + k] = c.slack_penalty_per_v
            ub[nx + nz + k] = np.inf
        V = 1.0 / PU_PER_V                         # rows in volts
        A_rows, lo_rows, hi_rows = [], [], []
        for k, b in enumerate(buses):
            row = np.zeros(n)
            for j, i in enumerate(idx_x):
                row[j] = V * self._kz(b, cands[i].lever)
            for j, i in enumerate(idx_z):
                row[nx + j] = V * self._kz(b, cands[i].lever) * cands[i].dependable_kw
            row[nx + nz + k] = 1.0
            A_rows.append(row)
            lo_rows.append(V * need[b])
            hi_rows.append(np.inf)
        for grp in sorted({cands[i].group for i in idx_z}):
            row = np.zeros(n)
            for j, i in enumerate(idx_z):
                if cands[i].group == grp:
                    row[nx + j] = 1.0
            A_rows.append(row)
            lo_rows.append(-np.inf)
            hi_rows.append(1.0)
        try:
            res = milp(c=cost, constraints=LinearConstraint(np.array(A_rows), lo_rows, hi_rows),
                       integrality=integ, bounds=Bounds(lb, ub),
                       options={"disp": False, "time_limit": 10.0})
        except Exception as e:                                       # pragma: no cover
            log["opt"] = {"status": f"error {type(e).__name__}"}
            return False
        if res.x is None or not res.success:
            log["opt"] = {"status": str(res.message)}
            return False
        x = res.x
        for j, i in enumerate(idx_x):
            cands[i].allocated_kw = float(max(0.0, x[j])) if x[j] > 1e-9 else 0.0
        for j, i in enumerate(idx_z):
            if x[nx + j] > 0.5:
                cands[i].allocated_kw = cands[i].magnitude_kw
        for b in list(need):
            got = sum(self._kz(b, cands[i].lever) * cands[i].allocated_kw for i in idx_x)
            got += sum(self._kz(b, cands[i].lever) * cands[i].dependable_kw
                       for i in idx_z if cands[i].allocated_kw > 0)
            need[b] = max(0.0, need[b] - got)
        log["opt"] = {"status": "optimal", "objective": float(res.fun),
                      "slack_v": float(sum(x[nx + nz:]))}
        return True

    def summary(self) -> dict:
        return {"config": dataclasses.asdict(self.c4), "opt_failures": self.n_opt_fail,
                "ff_limited_minutes": self.n_ff_minutes,
                "ff_deferred_kwh": round(self.ff_deferred_kwh, 6)}

"""vr_frontend.py - The supervisory front end shared by C2 and C3.

This is a line-for-line port of steps 1, 3 and 4 of
VoltageRegulationController.__call__ in the conference file vr_controller.py
(observe -> first-order lag -> excursion history -> state machine with
hysteresis and dwell -> PI severity). Every constant is the conference value.
Nothing here is allowed to differ between the two controllers: the
equivalence test (test_equivalence.py) drives this port and the original
file with identical inputs and requires identical state, severity and
commands at every minute.

Inherited behaviours preserved deliberately (see proposal decision 4):
  * the integrator is NOT reset on a direct OVERVOLTAGE <-> UNDERVOLTAGE
    transition (it carries over);
  * the post-clip "anti-windup" line is inert (min(integ, I_MAX) after an
    I_MAX clip);
  * the excursion history uses UNFILTERED worst-bus voltage; the state
    machine uses the FILTERED one.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np


@dataclass
class FrontEndConfig:
    """Conference constants (vr_controller.py, class attributes)."""
    pu_base_v_ln: float = 250.0
    v_stat_lo: float = 216.0 / 250.0          # cosim.V_LIMIT_LOWER
    v_stat_hi: float = 253.0 / 250.0          # cosim.V_LIMIT_UPPER
    v_act_hi_v: float = 248.0
    v_act_lo_v: float = 222.0
    hyst_pu: float = 0.008                    # 2 V
    min_dwell_min: int = 15
    sustain_win_min: int = 20
    sustain_frac: float = 0.5
    v_tau_min: float = 10.0                   # Euler: a = 1/tau
    kp: float = 0.4
    ki: float = 0.08
    i_max: float = 1.5
    i_decay: float = 0.05

    @property
    def v_act_hi(self) -> float:
        return self.v_act_hi_v / self.pu_base_v_ln

    @property
    def v_act_lo(self) -> float:
        return self.v_act_lo_v / self.pu_base_v_ln


@dataclass
class FrontEndOut:
    state: str
    severity: float
    worst_bus: str
    worst_v: float
    hi_bus: str
    lo_bus: str
    v_hi: float
    v_lo: float
    vhi_f: float
    vlo_f: float
    ov_excess: float
    uv_excess: float
    ov_sustained: bool
    uv_sustained: bool
    finite: Dict[str, float] = field(default_factory=dict)
    no_data: bool = False


class SupervisoryFrontEnd:
    def __init__(self, cfg: FrontEndConfig):
        self.cfg = cfg
        self.state = "NORMAL"
        self._dwell = 0
        self._vhi_f: Optional[float] = None
        self._vlo_f: Optional[float] = None
        self._integ = 0.0
        self._ov_hist: list = []
        self._uv_hist: list = []
        self.n_ov_minutes = 0
        self.n_uv_minutes = 0

    def step(self, voltages: Dict[str, float]) -> FrontEndOut:
        c = self.cfg
        # 1) Observe (verbatim)
        finite = {b: v for b, v in voltages.items()
                  if v is not None and np.isfinite(v)}
        if not finite:
            return FrontEndOut("NO_DATA", 0.0, "N/A", float("nan"), "N/A",
                               "N/A", float("nan"), float("nan"),
                               float("nan"), float("nan"), 0.0, 0.0,
                               False, False, {}, no_data=True)
        hi_bus = max(finite, key=finite.get)
        lo_bus = min(finite, key=finite.get)
        v_hi, v_lo = finite[hi_bus], finite[lo_bus]

        a = 1.0 / max(1.0, c.v_tau_min)
        self._vhi_f = v_hi if self._vhi_f is None else \
            self._vhi_f + a * (v_hi - self._vhi_f)
        self._vlo_f = v_lo if self._vlo_f is None else \
            self._vlo_f + a * (v_lo - self._vlo_f)
        vhi_f, vlo_f = self._vhi_f, self._vlo_f

        ov_excess = vhi_f - c.v_act_hi
        uv_excess = c.v_act_lo - vlo_f

        w = int(c.sustain_win_min)
        self._ov_hist.append(1 if v_hi > c.v_act_hi else 0)
        self._uv_hist.append(1 if v_lo < c.v_act_lo else 0)
        self._ov_hist = self._ov_hist[-w:]
        self._uv_hist = self._uv_hist[-w:]
        if v_hi > c.v_stat_hi:
            self.n_ov_minutes += 1
        if v_lo < c.v_stat_lo:
            self.n_uv_minutes += 1

        # 3) State machine (verbatim)
        prev_state = self.state
        if prev_state == "NORMAL":
            if ov_excess > 0 and ov_excess >= uv_excess:
                self.state = "OVERVOLTAGE"
            elif uv_excess > 0:
                self.state = "UNDERVOLTAGE"
        elif prev_state == "OVERVOLTAGE":
            if vhi_f < c.v_act_hi - c.hyst_pu and self._dwell >= c.min_dwell_min:
                self.state = "UNDERVOLTAGE" if uv_excess > 0 else "NORMAL"
        elif prev_state == "UNDERVOLTAGE":
            if vlo_f > c.v_act_lo + c.hyst_pu and self._dwell >= c.min_dwell_min:
                self.state = "OVERVOLTAGE" if ov_excess > 0 else "NORMAL"
        self._dwell = self._dwell + 1 if self.state == prev_state else 0

        # 4) Severity (verbatim)
        if self.state == "OVERVOLTAGE":
            span = max(1e-6, c.v_stat_hi - c.v_act_hi)
            err = ov_excess / span
            worst_bus, worst_v = hi_bus, v_hi
        elif self.state == "UNDERVOLTAGE":
            span = max(1e-6, c.v_act_lo - c.v_stat_lo)
            err = uv_excess / span
            worst_bus, worst_v = lo_bus, v_lo
        else:
            err = 0.0
            worst_bus, worst_v = ((hi_bus, v_hi) if ov_excess >= uv_excess
                                  else (lo_bus, v_lo))
        if self.state == "NORMAL":
            self._integ = max(0.0, self._integ - c.i_decay)
        else:
            self._integ = float(np.clip(self._integ + c.ki * err, 0.0, c.i_max))
        sev = float(np.clip(c.kp * err + self._integ, 0.0, 1.0))
        if sev >= 1.0:
            self._integ = min(self._integ, c.i_max)     # inert, kept verbatim

        return FrontEndOut(self.state, sev, worst_bus, worst_v, hi_bus, lo_bus,
                           v_hi, v_lo, vhi_f, vlo_f, ov_excess, uv_excess,
                           sum(self._ov_hist) >= c.sustain_frac * c.sustain_win_min,
                           sum(self._uv_hist) >= c.sustain_frac * c.sustain_win_min,
                           finite)


# ---------------------------------------------------------------------------
# Command conditioning shared by both dispatchers (verbatim constants)
# ---------------------------------------------------------------------------
@dataclass
class ConditioningConfig:
    bess_ramp_frac: float = 0.10
    ev_ramp_pct: float = 10.0
    ev_min_pct: float = 20.0


class CommandConditioner:
    """Ramp limits on storage and EV commands, as in vr_controller.py."""

    def __init__(self, cfg: ConditioningConfig):
        self.cfg = cfg
        self.prev_bess_cmd: Dict[str, float] = {}
        self.prev_ev_pct = 100.0

    def ramped_bess(self, name: str, kw_rated: float, target_kw: float) -> float:
        prev = self.prev_bess_cmd.get(name, 0.0)
        step = self.cfg.bess_ramp_frac * kw_rated
        cmd = float(np.clip(target_kw, prev - step, prev + step))
        self.prev_bess_cmd[name] = cmd
        return cmd

    def ramped_ev(self, target_pct: float) -> float:
        pct = float(np.clip(target_pct, self.prev_ev_pct - self.cfg.ev_ramp_pct,
                            self.prev_ev_pct + self.cfg.ev_ramp_pct))
        pct = float(np.clip(pct, self.cfg.ev_min_pct, 100.0))
        self.prev_ev_pct = pct
        return pct

    def note_background(self, name: str, cmd_kw: float):
        """After a background (TOU) step the ramp must start from the fleet's
        own command, exactly as the conference did with self_consumption."""
        self.prev_bess_cmd[name] = cmd_kw

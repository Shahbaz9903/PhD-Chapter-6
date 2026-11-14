"""vr_c2.py - Comparator C2: the conference supervisory ladder, verbatim,
built on the shared front end.

Differences from vr_controller.py are exactly the two documented in the
proposal (Section 2, reconciliation) and nothing else:
  1. background fleet rule is selectable:
       'tou_shadow' (thesis runs, R2): the ADAPTER calls
           BESSController.tou_step(minute, dt) for every unit once per minute
           BEFORE C2 runs, so the TOU rule's private state advances every
           minute whatever C2 does; C2 adopts that command in NORMAL and
           overrides it during events (ramp starts from it, as in the
           conference pattern);
       'self_consumption' (the conference runs; verbatim, called in NORMAL
           only; used by the equivalence test).
     R1 shipped a 'tou' option calling tou_step(dt) - wrong signature
     (tou_step(minute, dt_min)); it is removed in R2.
  2. the HVAC output is still a DR LEVEL (PRECOOL/NO/STANDARD/AGGRESSIVE);
     the level-to-mode map lives in the engine adapter, where the thesis
     runs use the relative map {PRECOOL: 2, NO: 3, STANDARD: 4, AGGRESSIVE: 5}
     for SBRC (proposal decision 5).

Signature kept compatible with cosim.run_cosim:
    controller(voltages, current_dr, minute, bess_list, ev, resp_mgr) -> dict
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from vr_frontend import (FrontEndConfig, SupervisoryFrontEnd,
                         ConditioningConfig, CommandConditioner)


@dataclass
class LadderConfig:
    s_bess: float = 0.00
    s_hvac: float = 0.35
    s_broadcast: float = 0.80
    remote_gain: float = 0.5
    precool_dr: int = -1
    no_dr: int = 0
    standard_dr: int = 1
    aggressive_dr: int = 2
    occ_start_h: float = 8.0
    occ_end_h: float = 18.0
    t_comfort_hi: float = 26.0
    t_comfort_lo: float = 21.0
    timestep_min: float = 1.0
    background_rule: str = "tou_shadow"  # 'tou_shadow' | 'self_consumption'
    enable_hvac: bool = True


class C2Controller:
    supervisory = True

    def __init__(self, lad: LadderConfig, fe_cfg: FrontEndConfig,
                 cond_cfg: ConditioningConfig,
                 zone_temps: Callable[[], list] = lambda: []):
        """zone_temps(): returns the current zone temperatures of the twins
        (None entries allowed), replacing the conference's sys.modules read
        so the controller is testable without FMUs."""
        self.lad = lad
        self.fe = SupervisoryFrontEnd(fe_cfg)
        self.cond = CommandConditioner(cond_cfg)
        self.zone_temps = zone_temps
        self.n_hvac_calls = 0
        self.last = None

    # -- helpers (verbatim semantics) ---------------------------------------
    def _occupied(self, minute):
        h = (minute % 1440) / 60.0
        return self.lad.occ_start_h <= h < self.lad.occ_end_h

    def _comfort_allows_shed(self):
        for t in self.zone_temps():
            if t is not None and t >= self.lad.t_comfort_hi:
                return False
        return True

    def _comfort_allows_precool(self):
        for t in self.zone_temps():
            if t is not None and t <= self.lad.t_comfort_lo:
                return False
        return True

    def _apply_bess(self, bat, target_kw):
        cmd = self.cond.ramped_bess(bat.name, bat.kw_rated, target_kw)
        if cmd > 1e-3:
            bat.set_voltage_discharge(cmd)
        elif cmd < -1e-3:
            bat.set_voltage_charge(-cmd)
        else:
            bat.set_idle()

    def _background(self, bat):
        rule = self.lad.background_rule
        if rule == "self_consumption":
            bat.self_consumption_step(self.lad.timestep_min)
        elif rule != "tou_shadow":
            raise ValueError(f"unknown background_rule {rule!r}")
        # tou_shadow: bat.cmd_kw already holds this minute's TOU command,
        # set by the adapter via tou_step(minute, dt) before this call.
        self.cond.note_background(bat.name, bat.cmd_kw)

    # -- main ----------------------------------------------------------------
    def __call__(self, voltages, current_dr, minute, bess_list, ev, resp_mgr):
        fe = self.fe.step(voltages)
        L = self.lad
        if fe.no_data:
            return {"state": "NO_DATA", "worst_v": np.nan,
                    "worst_bus": "N/A", "hvac_dr": L.no_dr}
        sev = fe.severity
        hvac_dr = L.no_dr

        if fe.state == "NORMAL":
            for bat in bess_list:
                self._background(bat)
            ev.set_limit(self.cond.ramped_ev(100.0))
            resp_mgr.set_dr(0.0)

        elif fe.state == "OVERVOLTAGE":
            for bat in bess_list:
                v_local = fe.finite.get(bat.bus, fe.v_hi)
                gain = 1.0 if v_local > self.fe.cfg.v_act_hi else L.remote_gain
                self._apply_bess(bat, -sev * gain * bat.kw_rated)
            ev.set_limit(self.cond.ramped_ev(100.0))
            resp_mgr.set_dr(0.0)
            if (L.enable_hvac and sev >= L.s_hvac and fe.ov_sustained
                    and self._occupied(minute) and self._comfort_allows_precool()):
                hvac_dr = L.precool_dr
                self.n_hvac_calls += 1

        else:  # UNDERVOLTAGE
            ev.set_limit(self.cond.ramped_ev(100.0 * (1.0 - sev)))
            for bat in bess_list:
                v_local = fe.finite.get(bat.bus, fe.v_lo)
                gain = 1.0 if v_local < self.fe.cfg.v_act_lo else L.remote_gain
                self._apply_bess(bat, +sev * gain * bat.kw_rated)
            if (L.enable_hvac and sev >= L.s_hvac and fe.uv_sustained
                    and self._occupied(minute) and self._comfort_allows_shed()):
                hvac_dr = (L.aggressive_dr if sev >= L.s_broadcast
                           else L.standard_dr)
                self.n_hvac_calls += 1
            if sev >= L.s_broadcast:
                span = max(1e-6, 1.0 - L.s_broadcast)
                resp_mgr.set_dr(float(np.clip((sev - L.s_broadcast) / span,
                                              0.0, 1.0)))
            else:
                resp_mgr.set_dr(0.0)

        self.last = fe
        return {"state": fe.state, "worst_v": fe.worst_v,
                "worst_bus": fe.worst_bus, "hvac_dr": hvac_dr,
                "severity": sev}

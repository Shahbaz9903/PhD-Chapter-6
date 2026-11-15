"""C4R: the rule-based battery schedule that replaces the TOU schedule under C4 (proposal v2, Section 6).

The engine's TOU schedule is BESSController.tou_step, called once a minute for every battery by the
Chapter 5 adapter. C4R installs another method in its place at run time (g2b_engine.py is not edited);
C4 then reads the battery's scheduled command exactly as before. The step below repeats the engine's
tou_step line for line (filter, dead band, rail latch, ramp limit) with three changes:

  1. SPREAD. Off-peak grid top-up is sized to finish at the next 07:00 instead of running at rated
     power from 22:00: power = energy still needed / hours left (at least MIN_HOURS), up to rated.
  2. FLOOR. During the peak window, scheduled discharge stops once the energy the battery can still
     deliver is at or below its floor, so that energy is kept for the corrector's voltage action
     (which is not bound by the floor). The off-peak top-up level is raised to cover the floor.
  3. CEILING. At the PV-bus batteries, no scheduled charging before CEILING_UNTIL_H while the state
     of charge is at or above the ceiling, so that room is kept for midday PV.

With spread off, a floor of zero and a ceiling at or above the upper rail the step equals the
engine's tou_step exactly (test_ch6_dropa.py checks this against the engine's own class).

The registered candidates (ch6_c4r_settings.json, author's decision of 15 Nov 2026) use two further
parameters instead of the proposal's evening floor in kWh: floor_soc (one floor for every battery, as a
state of charge: the reserve kept for the corrector) and topup_pct (the off-peak grid top-up level,
50 % in the engine, at most 90 % here).
The schedule's ramp limit still applies, so a discharge stopped at the floor ramps down over a few
minutes: at rated discharge the state of charge ends up to 3.5 points below the floor at the 400 kW,
600 kWh battery, 2.6 points at the 220 kW, 450 kWh battery and 1.3 points at the 110 kW batteries.
"""
import json
import os
from dataclasses import dataclass

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = "ch6_c4r_settings.json"
MIN_HOURS = 0.25
TOPUP_END_H = 7.0
CEILING_UNTIL_H = 13.0


@dataclass(frozen=True)
class C4RParams:
    floor_kwh: dict                 # engine battery name -> deliverable kWh kept during the peak window
    ceiling_pct: float              # PV-bus batteries: no scheduled charging at or above this before 13:00
    spread: bool = True
    floor_soc: float = None         # optional: one floor for every battery as a state of charge [%];
                                    # replaces floor_kwh when given
    topup_pct: float = None         # optional: off-peak grid top-up level [%] instead of the engine's 50 %


def floor_soc_pct(b, floor_kwh):
    """State of charge at which the battery can still deliver floor_kwh at its terminals before the
    engine stops discharge (rail + 0.5 point), limited to 5.5 points under the upper rail."""
    if floor_kwh <= 0.0:
        return None
    s = b.soc_min_pct + 0.5 + 100.0 * floor_kwh / (b.kwh_rated * b.eta)
    return min(s, b.soc_max_pct - 5.5)


def hours_to_topup_end(minute):
    hod = (minute % 1440) / 60.0
    rem = (TOPUP_END_H - hod) % 24.0
    return 24.0 if rem == 0.0 else rem


def make_step(cosim, params):
    is_peak = cosim.is_tou_peak
    base_level = float(cosim.OFFPEAK_SOC_TARGET if params.topup_pct is None else params.topup_pct)

    def c4r_step(self, minute, dt_min=1.0):
        a = min(1.0, dt_min / max(self.sc_tau_min, dt_min))
        self._net_f += a * (self.local_net_kw - self._net_f)
        self._camp_f += a * (self.campus_excess_kw - self._camp_f)
        TOL = max(2.0, 0.05 * self.kw_rated)
        if params.floor_soc is not None:
            fsoc = min(float(params.floor_soc), self.soc_max_pct - 5.5)
        else:
            fsoc = floor_soc_pct(self, float(params.floor_kwh.get(self.name, 0.0)))
        level = base_level if fsoc is None else min(max(base_level, fsoc + 0.5), self.soc_max_pct - 5.0)

        peak = is_peak(minute)
        if peak:
            if self.has_pv and self._net_f < -TOL:
                target = -min(self.kw_rated, -self._net_f)
            elif self._net_f > TOL:
                target = min(self.kw_rated, self._net_f)
                if fsoc is not None and self.soc_pct <= fsoc:
                    target = 0.0                                   # FLOOR
            else:
                target = 0.0
        else:
            if self.has_pv and self._net_f < -TOL:
                target = -min(self.kw_rated, -self._net_f)
            elif self._camp_f > TOL:
                target = -self.kw_rated
            elif self.soc_pct < level - 0.5:
                target = -self.kw_rated
                if params.spread:                                  # SPREAD
                    need_kwh = (level - self.soc_pct) / 100.0 * self.kwh_rated / self.eta
                    target = -min(self.kw_rated, need_kwh / max(hours_to_topup_end(minute), MIN_HOURS))
            else:
                target = 0.0
        if (self.has_pv and target < 0 and (minute % 1440) / 60.0 < CEILING_UNTIL_H
                and self.soc_pct >= params.ceiling_pct):
            target = 0.0                                           # CEILING

        soc = self.soc_pct
        if soc >= self.soc_max_pct - 0.5: self._chg_lock = True
        if soc <= self._chg_resume:       self._chg_lock = False
        if soc <= self.soc_min_pct + 0.5: self._dis_lock = True
        if soc >= self._dis_resume:       self._dis_lock = False
        if target < 0 and self._chg_lock: target = 0.0
        if target > 0 and self._dis_lock: target = 0.0

        step = self.sc_ramp_kw * dt_min
        self.cmd_kw = self._prev_cmd + max(-step, min(step, target - self._prev_cmd))
        self._prev_cmd = self.cmd_kw
        self.mode = ("TOU_CHRG" if self.cmd_kw < -1.0 else
                     "TOU_DISCH" if self.cmd_kw > 1.0 else "TOU_IDLE")
    return c4r_step


def install(cosim, params):
    """Replace the engine's TOU schedule by the C4R schedule for this process."""
    names = {c["name"] for c in cosim.BESS_CONFIGS}
    if set(params.floor_kwh) != names:
        raise ValueError("C4R floors must name every battery exactly: %s" % sorted(names ^ set(params.floor_kwh)))
    cosim.BESSController.tou_step = make_step(cosim, params)
    return {"installed": True, "floor_kwh": dict(params.floor_kwh), "ceiling_pct": params.ceiling_pct,
            "spread": params.spread, "floor_soc": params.floor_soc, "topup_pct": params.topup_pct}


def load_settings(path=None):
    with open(path or os.path.join(HERE, SETTINGS_FILE), "r", encoding="utf-8") as f:
        return json.load(f)


def params_for(cell, setting, settings=None):
    """C4RParams of a registered candidate setting ('1'..'4') in a cell ('src7_pv1', ...)."""
    s = settings or load_settings()
    cand = s["candidates"][str(setting)]
    f0 = s["f0"][cell]["f0_kwh"]
    unit_to_name = s["unit_to_battery"]
    floors = {unit_to_name[u]: float(cand.get("floor_mult", 0.0)) * float(v) for u, v in f0.items()}
    if ("floor_mult" in cand) == ("floor_soc" in cand):
        raise ValueError("a C4R candidate gives exactly one of floor_mult and floor_soc")
    for k in ("floor_soc", "topup_pct"):
        if cand.get(k) is not None and not (10.0 <= float(cand[k]) <= 90.0):
            raise ValueError("%s must lie between 10 and 90" % k)     # 90 = 5 points under the upper rail, where
                                                                      # the engine's charge latch releases
    fs, tp = cand.get("floor_soc"), cand.get("topup_pct")
    if fs is not None and float(fs) > float(cand["ceiling_pct"]) - 5.0:
        raise ValueError("floor_soc must lie at least 5 points under the ceiling")
    if fs is not None and float(fs) > (50.0 if tp is None else float(tp)) - 5.0:
        raise ValueError("floor_soc must lie at least 5 points under the top-up level")
    return C4RParams(floor_kwh=floors, ceiling_pct=float(cand["ceiling_pct"]), spread=True,
                     floor_soc=None if cand.get("floor_soc") is None else float(cand["floor_soc"]),
                     topup_pct=None if cand.get("topup_pct") is None else float(cand["topup_pct"]))

"""ch5_adapter.py - Binds the Chapter 5 controllers to g2b_engine.run_cosim
WITHOUT modifying the engine (g2b_engine.py stays the hash-registered file).

Engine minute loop (g2b_engine.run_cosim, audited 1 Oct 2026):
  1 step twins with modes from current_dr (previous minute's result)
  2 write twin loads   3 write PV irradiance   4 resp_mgr.step (old DR)
  5 pre-dispatch solve, voltages           5b _set_bess_signals
  6 controller(voltages, current_dr, minute, bess_list, ev, resp_mgr)
  7 write EV, storage kW, resp_mgr.step (new DR)
  7b inverter fixed point (volt_var) or zero kvar
  8 final solve, get_total_power_kw, get_losses_kw   9 update_soc   10 log

Hooks installed by install() - each is a pure pass-through unless stated:
  H1 OpenDSSWrapper.__init__ : keeps the instance (needed for the
     post-dispatch solve and element reads) and sets Vsource pu after the
     engine's own weak-grid edit, exactly as run_week_summer.py does.
  H2 FMUDualBuilding.step    : records each twin's output for this minute.
  H3 OpenDSSWrapper.get_losses_kw : called by the engine exactly once per
     minute, immediately after the final solve (step 8). Reads solved PV and
     storage element powers into the side log (read-only element access).
  H3 (R14, capture_final=True only) also reads the final bus voltages
     with the engine's own get_voltages_pu, after get_losses_kw has
     returned. No solve runs between the engine's step-8 read and this one,
     so the values are the engine's logged v_* of the same minute.
  H4 (R14, capture_final=True only) _apply_inverter_control: pass-through;
     afterwards records, per PV bus, the power Layer 1 volt-watt curtailed
     (sum of pv_kw_now x vw over the bus's PV systems with vw > 1e-4, the
     engine's own expression). The engine calls the function once per
     fixed-point iteration, so the record is the last iteration's, which is
     the state the engine logs as pv_curtail_kw.
     Without capture_final neither addition is installed, so pre-sensing runs
     follow the R11 code path exactly.
  Mode tables: the engine maps one integer per minute through
     DR_LEVEL_TO_MODE and DR_LEVEL_TO_MODE_ENT1. The adapter installs a
     bijective code table so the two twins can receive different modes.
     Baseline (SBRC 3, Ent1 1) is code 0, so 'hvac_dr != 0' still means
     'any building away from baseline'.

Sensing (R14): 'pre' passes the step-5 voltages to the supervisory core
  (R11 behaviour). 'post' passes the previous minute's FINAL voltages (H3),
  i.e. after Layer 1, with a one-minute telemetry delay; on the first
  simulated minute, which has no previous final state, the step-5 voltages
  are used and the minute is counted (n_sensing_fallback). C4 also receives
  the previous minute's curtailment per PV bus (H4).

R17 (robustness block R and validation block FV; every default reproduces R16):
  v_age_min (post sensing only): the supervisory core reads the final
     voltages, and C4 the curtailment per PV bus, of minute t - v_age_min.
     1 (default) is the R14 to R16 path exactly. For larger ages the first
     v_age_min minutes of the run (lead-in) use the step-5 voltages and an
     empty curtailment record, counted in n_sensing_fallback.
  v_noise_sd_v: independent Gaussian noise (standard deviation in volts,
     converted to pu on the 250 V base) added to every bus voltage the
     supervisory core reads, after the age is applied; one draw per bus per
     minute in sorted bus order from numpy default_rng(v_noise_seed), so a
     run is reproducible. 0 (default) draws nothing. The engine's network,
     its logged bus voltages (v_*) and the dispatch-accuracy log are not
     affected; the worst bus and voltage the controller returns to the engine
     (logged as worst_bus and worst_v) are what it read, noise included.
  C1P: C1 plus a registered schedule of HVAC events (fv_schedule.py); the
     mode for engine row t + 1 is returned at minute t.
  When the age or the noise is not default, the side log records what the
  core read (vin_<bus>) also for pre sensing.

Features (all ON for thesis runs; all OFF only for Gate 2a):
  post_dispatch_solve: one extra solve after the controller, before step 7,
     with the identical writes step 7 will repeat (idempotent); gives the
     delivered dV of this minute's electrical commands (decision 5,
     dispatch-accuracy metric). Perturbs only the solver's starting guess.
  soc_clip: clips each unit's command at injection so one minute's energy
     cannot cross a SoC rail (update_soc otherwise zeroes the LOGGED command
     after the network has absorbed it). Matters for SBRC (1.17 % SoC per
     full-power minute) and AIIM (0.86 %).
"""
from __future__ import annotations

import collections
import json
import math
from dataclasses import dataclass, asdict
from typing import Dict, Optional

import numpy as np

from vr_c3 import PlantObservation

UNIT_OF = {"BESS_SBRC": "SBRC", "BESS_MikeCodd": "MikeCodd",
           "BESS_SciSpace": "SciSpace", "BESS_iAccel": "iAccel",
           "BESS_AIIM": "AIIM", "BESS_Central": "Central", "BESS_Ent1": "Ent1"}
SBRC_MODES = (1, 2, 3, 4, 5, 6)
ENT1_MODES = (0, 1, 2)
SBRC_BASE, ENT1_BASE = 3, 1
# C2: conference DR level -> modes. SBRC relative steps on the Chapter 3
# baseline (proposal decision 5); Ent1 = vr_config_week.DR_LEVEL_TO_MODE_ENT1.
C2_LEVEL_TO_SBRC = {-1: 2, 0: 3, 1: 4, 2: 5}
C2_LEVEL_TO_ENT1 = {-1: 1, 0: 1, 1: 2, 2: 0}
ENT1_FAN_FLOOR_KW = 3.265


def mode_code(sbrc: int, ent1: int) -> int:
    if (sbrc, ent1) == (SBRC_BASE, ENT1_BASE):
        return 0
    return 1000 + 10 * int(sbrc) + int(ent1)


def install_mode_tables(cosim):
    sb, e1 = {0: SBRC_BASE}, {0: ENT1_BASE}
    for s in SBRC_MODES:
        for e in ENT1_MODES:
            c = mode_code(s, e)
            sb[c], e1[c] = s, e
    cosim.DR_LEVEL_TO_MODE = sb
    cosim.DR_LEVEL_TO_MODE_SBRC = dict(sb)
    cosim.DR_LEVEL_TO_MODE_ENT1 = e1
    cosim.DR_BASELINE_MODE = SBRC_BASE
    cosim.ENT1_BASELINE_MODE = ENT1_BASE


@dataclass
class Features:
    post_dispatch_solve: bool = True
    soc_clip: bool = True

    @classmethod
    def parse(cls, s: str) -> "Features":
        """off   : neither feature (Gate 2a)
           solve : post-dispatch solve only (Gate 2b-i: transparency, no SoC
                   divergence possible)
           on    : both (all thesis runs)"""
        table = {"on": (True, True), "solve": (True, False), "off": (False, False)}
        if s not in table:
            raise ValueError("features must be 'on', 'solve' or 'off'")
        return cls(*table[s])


def install_source_override(cosim, keep_as_built: bool):
    """For the as-built (stiff) scenario: suppress ONLY the Vsource edit inside
    OpenDSSWrapper._apply_weak_grid, so PV scaling and inverter oversizing are
    applied exactly as in every other scenario and the network keeps the
    source defined by the .dss file (no MVAsc given -> OpenDSS default).
    Returns a dict that records how many source edits were suppressed."""
    rec = {"suppressed": 0, "passed": 0}
    if not keep_as_built:
        return rec
    orig_apply = cosim.OpenDSSWrapper._apply_weak_grid
    orig_cmd = cosim.OpenDSSWrapper.cmd

    def apply(self_):
        self_._ch5_in_weak = True
        try:
            orig_apply(self_)
        finally:
            self_._ch5_in_weak = False

    def cmd(self_, txt):
        if getattr(self_, "_ch5_in_weak", False) and \
                txt.strip().lower().startswith("edit vsource.source"):
            rec["suppressed"] += 1
            return None
        if getattr(self_, "_ch5_in_weak", False):
            rec["passed"] += 1
        return orig_cmd(self_, txt)
    cosim.OpenDSSWrapper._apply_weak_grid = apply
    cosim.OpenDSSWrapper.cmd = cmd
    return rec


RESP_REF_MINUTES = 8760 * 60      # one full year: the fixed jitter horizon
FMU_DECLARED_DAYS = 15            # fixed declared FMU stop: longest campaign window


def install_horizon_fixes(cosim, fmu_days: int = FMU_DECLARED_DAYS,
                          resp_ref_minutes: int = RESP_REF_MINUTES) -> dict:
    """Make every run's plant inputs independent of the run length (R8; author
    approval 4 Oct 2026). Gate W (R7) found two engine defects, corrected here
    without editing g2b_engine.py:
    1. ResponsiveBuildingManager._load_shape_csv normalises the 3 % load jitter
       by its standard deviation over the whole run horizon, and its smoothing
       filter zero-pads the end of the horizon (load slump in the last ~30
       min). Fix: call the engine's OWN loader with a fixed one-year horizon,
       then keep the run's minutes. Every minute's value is then the same for
       any run length.
    2. _fmu_init_stop_s declares the FMU stop time as the run length, and the
       twins evolve slightly differently with different declarations. Fix: one
       fixed declared stop (fmu_days whole days, as EnergyPlus requires) for
       every run; runs longer than that are refused.
    Returns the record written to the run metadata."""
    rec = {"resp_jitter_reference_minutes": int(resp_ref_minutes),
           "fmu_declared_stop_days": int(fmu_days), "resp_shapes_fixed": 0,
           "fmu_declared_stop_s": []}
    mgr = cosim.ResponsiveBuildingManager
    if not hasattr(mgr, "_load_shape_csv"):
        rec["resp_loader"] = "absent (test double); nothing to fix"
    elif not getattr(mgr._load_shape_csv, "_ch5_horizon_fixed", False):
        orig = mgr._load_shape_csv

        def load_fixed(self, fname):
            n_run = self.n_minutes
            self.n_minutes = int(resp_ref_minutes)
            try:
                shape = orig(self, fname)
            finally:
                self.n_minutes = n_run
            rec["resp_shapes_fixed"] += 1
            return np.asarray(shape)[:n_run]
        load_fixed._ch5_horizon_fixed = True
        mgr._load_shape_csv = load_fixed

    def fixed_stop(start_min, stop_min):
        if stop_min - start_min > fmu_days * 1440:
            raise ValueError(f"run of {(stop_min - start_min) / 1440:.1f} d exceeds the fixed "
                             f"declared FMU stop of {fmu_days} d")
        s = start_min * 60.0 + fmu_days * cosim.SECONDS_PER_DAY
        rec["fmu_declared_stop_s"].append(s)
        return s
    cosim._fmu_init_stop_s = fixed_stop
    return rec


def read_source(dss_wrap) -> dict:
    """Source parameters actually in force after compile and edits (provenance)."""
    out = {}
    for prop in ("MVAsc3", "MVAsc1", "X1R1", "X0R0", "pu", "basekv"):
        try:
            out[prop] = str(dss_wrap.dss.text(f"? Vsource.Source.{prop}")).strip()
        except Exception as e:                                     # pragma: no cover
            out[prop] = f"unreadable ({type(e).__name__})"
    return out


class Hooks:
    """H1-H3. One instance per process."""

    def __init__(self):
        self.dss = None
        self.source: dict = {}
        self.twin: Dict[str, dict] = {}
        self.final_reads: Dict[str, float] = {}
        self.capture_final = False
        self.final_v: Optional[Dict[str, float]] = None   # previous minute's, at controller time
        self.curt_by_bus: Dict[str, float] = {}             # previous minute's, at controller time
        self.curt_total_kw = 0.0

    def install(self, cosim, source_pu: float, capture_final: bool = False):
        hooks = self
        self.capture_final = bool(capture_final)
        orig_init = cosim.OpenDSSWrapper.__init__

        def init(self_, *a, **kw):                                    # H1
            orig_init(self_, *a, **kw)
            if abs(source_pu - 1.0) > 1e-9:
                # R17: values with more than 4 decimals (9 MVA: 0.97375) are given in
                # full; every earlier cell keeps the R14 to R16 command text exactly
                txt = f"{source_pu:.4f}" if abs(round(source_pu, 4) - source_pu) < 1e-12 else repr(float(source_pu))
                self_.cmd(f"Vsource.Source.pu={txt}")
                print(f"[DSS] Feeder-head voltage set to {source_pu:.2f} pu")
            hooks.dss = self_
            hooks.source = read_source(self_)
        cosim.OpenDSSWrapper.__init__ = init

        orig_step = cosim.FMUDualBuilding.step

        def step(self_, *a, **kw):                                    # H2
            out = orig_step(self_, *a, **kw)
            hooks.twin[self_.name] = dict(out)
            return out
        cosim.FMUDualBuilding.step = step

        orig_losses = cosim.OpenDSSWrapper.get_losses_kw
        resolve = getattr(cosim, "_resolve", lambda x: x)

        def losses(self_):                                            # H3
            val = orig_losses(self_)
            reads = {}
            by_bus: Dict[str, float] = {}
            for name, bus, _kva, _f in cosim.PV_SYSTEMS:
                kw = self_.get_pv_kw(name)
                if np.isfinite(kw):
                    by_bus[bus] = by_bus.get(bus, 0.0) + kw
            for bus, kw in sorted(by_bus.items()):
                reads[f"pv_bus{bus}_solved_kw"] = kw
            for cfg in cosim.BESS_CONFIGS:
                reads[f"{cfg['name'].lower()}_actual_kw"] = element_kw(
                    self_, f"Storage.{cfg['name']}", resolve)
            hooks.final_reads = reads
            if hooks.capture_final:                                   # H3, R14
                hooks.final_v = dict(self_.get_voltages_pu())
            return val
        cosim.OpenDSSWrapper.get_losses_kw = losses

        if self.capture_final:                                        # H4, R14
            orig_inv = cosim._apply_inverter_control

            def inverter(dss_wrap, pv, bess_list, voltages, pv_kw_now, pv_pu):
                out = orig_inv(dss_wrap, pv, bess_list, voltages, pv_kw_now, pv_pu)
                by_bus: Dict[str, float] = {}
                for n in pv.kva_map:
                    vw = pv._vw_prev[n]
                    if vw > 1e-4:
                        bus = pv.bus_map[n]
                        by_bus[bus] = by_bus.get(bus, 0.0) + pv_kw_now.get(n, 0.0) * vw
                hooks.curt_by_bus = by_bus
                hooks.curt_total_kw = float(out[1])
                return out
            cosim._apply_inverter_control = inverter


def element_kw(dss_wrap, element: str, resolve) -> float:
    """Solved active power OUT of an element's terminal 1 (+ = injection),
    using the same convention as OpenDSSWrapper.get_pv_kw."""
    try:
        dss_wrap.dss.circuit.set_active_element(element)
        p = list(resolve(dss_wrap.dss.cktelement.powers))
        return -sum(p[0:6:2])
    except Exception:
        return float("nan")


def soc_capability(b, dt_min: float) -> tuple[float, float]:
    """(max discharge kW, max charge kW) such that one step cannot cross a
    rail, honouring the engine's own can_discharge/can_charge guards. A
    1e-6 %-point margin keeps update_soc from landing exactly on the rail
    (where it would zero the logged command)."""
    h = dt_min / 60.0
    e_dis = (b.soc_pct - b.soc_min_pct - 1e-6) / 100.0 * b.kwh_rated * b.eta
    e_chg = (b.soc_max_pct - b.soc_pct - 1e-6) / 100.0 * b.kwh_rated / b.eta
    dis = 0.0 if not b.can_discharge else max(0.0, min(b.kw_rated, e_dis / h))
    chg = 0.0 if not b.can_charge else max(0.0, min(b.kw_rated, e_chg / h))
    return dis, chg


def bess_energy_kwh(b) -> float:
    """R16 (C4 depletion taper): energy a battery can still deliver at its
    terminals before the engine stops discharge (can_discharge needs SoC above
    the floor + 0.5 %-point), in kWh."""
    if not b.can_discharge:
        return 0.0
    return max(0.0, (b.soc_pct - b.soc_min_pct - 0.5 - 1e-6) / 100.0 * b.kwh_rated * b.eta)


class Ch5Controller:
    """Callable passed to run_cosim. kind in C0, C1, C2, C2P, C3 and C4 (incl.
    ablations)."""
    supervisory = True

    def __init__(self, kind: str, cosim, hooks: Hooks, features: Features,
                 core=None, k_matrix: Optional[dict] = None,
                 log_from_min: int = 0, sensing: str = "pre",
                 v_age_min: int = 1, v_noise_sd_v: float = 0.0, v_noise_seed: int = 1,
                 fv_schedule=None):
        if sensing not in ("pre", "post"):
            raise ValueError("sensing must be 'pre' or 'post'")
        if (sensing == "post" or kind.startswith("C4")) and not hooks.capture_final:
            raise ValueError(f"{kind} with sensing '{sensing}' needs Hooks.install(..., capture_final=True)")
        # R17 options (defaults reproduce R16)
        if int(v_age_min) != v_age_min or v_age_min < 1:
            raise ValueError("v_age_min must be a whole number of minutes >= 1")
        if v_age_min > 1 and sensing != "post":
            raise ValueError("a telemetry age above 1 minute needs post sensing")
        if v_noise_sd_v < 0:
            raise ValueError("v_noise_sd_v must be >= 0")
        if (v_age_min > 1 or v_noise_sd_v > 0) and (kind in ("C0", "C1", "C1P") or core is None):
            raise ValueError(f"telemetry age and noise apply to supervisory controllers, not {kind}")
        if (kind == "C1P") != (fv_schedule is not None):
            raise ValueError("an FV schedule is given with kind C1P, and only with it")
        self.kind, self.cosim, self.h, self.f = kind, cosim, hooks, features
        self.sensing = sensing
        self.v_age_min = int(v_age_min)
        self.v_noise_sd_pu = float(v_noise_sd_v) / 250.0
        self._rng = np.random.default_rng(int(v_noise_seed)) if v_noise_sd_v > 0 else None
        self._tel_hist = collections.deque(maxlen=self.v_age_min)  # (final_v, curt_by_bus), oldest first
        self._tel_curt: Optional[Dict[str, float]] = None           # delayed curtailment (age > 1)
        self.fv = fv_schedule
        self.n_sensing_fallback = 0
        self.decide_ms: list = []                     # C4 kinds: wall time of decide(), all minutes
        self.core, self.K = core, k_matrix
        self.log_from = log_from_min
        self.dt = float(cosim.TIMESTEP_MIN)
        self.rows: list = []
        self._prev_inj: Optional[Dict[str, float]] = None   # last applied injections
        self._sbrc_hist = collections.deque(maxlen=30)
        self._ent1_act = collections.deque(maxlen=30)
        self._thermal_ref: Dict[str, tuple] = {}     # lever -> (engaged minute, ref kW, pred kW, onset)
        self.n_clip_min = 0                            # battery-minutes, all minutes
        self.n_clip_min_logged = 0
        self.first_clip_minute: Optional[int] = None
        self.e_clipped_kwh = 0.0
        self.clip_kwh_by_unit: Dict[str, float] = {}
        self.n_hvac_calls = 0
        # R6: warm-up transparency - controller state minutes per phase, and
        # every unit's SoC at the start of the first logged minute
        self.state_minutes = {"warmup": {}, "logged": {}}
        self.mode_minutes = {"warmup": {}, "logged": {}}
        self.soc_at_log_start: Dict[str, float] = {}
        self.probe_every = 0                           # set by the driver (Block E)
        self.probe_kw = 50.0
        self.probe_rows: list = []

    # ------------------------------------------------------------ helpers
    def _twin(self, name, key, default=float("nan")):
        out = self.h.twin.get(name)
        if not out:
            return default
        v = out.get(key, default)
        return float(v) if v is not None else default

    @staticmethod
    def _season(minute: int) -> str:
        day = minute // 1440                       # day 0 = 1 Jan 2023
        if day < 59 or day >= 334:
            return "summer"
        if 151 <= day < 243:
            return "winter"
        return "none"

    @staticmethod
    def _weekend(minute: int) -> bool:
        return ((minute // 1440) + 6) % 7 >= 5     # engine is_tou_peak formula

    # ---------------------------------------------------------------- call
    def __call__(self, voltages, current_dr, minute, bess_list, ev, resp_mgr):
        cos = self.cosim
        sbrc_kw = self._twin("SBRC", "P_HVAC_kW")
        ent1_kw = self._twin("Ent1", "P_HVAC_kW")
        self._sbrc_hist.append(sbrc_kw)
        self._ent1_act.append(1 if (np.isfinite(ent1_kw)
                                    and ent1_kw > ENT1_FAN_FLOOR_KW + 0.05) else 0)

        if minute == self.log_from and not self.soc_at_log_start:
            self.soc_at_log_start = {b.name: float(b.soc_pct) for b in bess_list}

        # 1) background TOU shadow, every minute, every unit (all comparators)
        for b in bess_list:
            b.tou_step(minute, self.dt)
        bg = {b.name: b.cmd_kw for b in bess_list}

        # 1b) what the supervisory core reads (R14; R17 age and noise)
        v_in = voltages
        if self.sensing == "post":
            if self.v_age_min == 1:                         # R14 to R16 path
                if self.h.final_v is None:
                    self.n_sensing_fallback += 1
                else:
                    v_in = dict(self.h.final_v)
            else:                                           # R17: older telemetry
                if self.h.final_v is not None:
                    self._tel_hist.append((dict(self.h.final_v), dict(self.h.curt_by_bus)))
                if len(self._tel_hist) < self.v_age_min:
                    self.n_sensing_fallback += 1
                    self._tel_curt = {}
                else:
                    v_in = dict(self._tel_hist[0][0])
                    self._tel_curt = dict(self._tel_hist[0][1])
        if self._rng is not None:                           # R17: measurement noise
            buses = sorted(v_in)
            z = self._rng.normal(0.0, self.v_noise_sd_pu, size=len(buses))
            v_in = {b: (v_in[b] + float(dz) if v_in[b] is not None and np.isfinite(v_in[b])
                        else v_in[b]) for b, dz in zip(buses, z)}

        # 2) dispatch
        rec = {"minute": minute, "kind": self.kind}
        if self.sensing == "post" or self._rng is not None:
            rec.update({f"vin_{bus}": v for bus, v in v_in.items()})
        if self.kind in ("C0", "C1", "C1P"):
            ev.set_limit(100.0)
            resp_mgr.set_dr(0.0)
            code, state, worst_v, worst_bus = 0, "NORMAL", float("nan"), "N/A"
            sev = 0.0
            if self.kind == "C1P":                          # R17 block FV
                sb, e1, names = self.fv.modes_for_row(minute + 1)
                code = mode_code(sb, e1)
                if code != 0:
                    self.n_hvac_calls += 1
                rec.update({"fv_event_next_row": names, "sbrc_mode": sb, "ent1_mode": e1})
        elif self.kind in ("C2", "C2P"):
            r = self.core(v_in, current_dr, minute, bess_list, ev, resp_mgr)
            lvl = int(r.get("hvac_dr", 0))
            code = mode_code(C2_LEVEL_TO_SBRC[lvl], C2_LEVEL_TO_ENT1[lvl])
            state, worst_v, worst_bus = r["state"], r["worst_v"], r["worst_bus"]
            sev = float(r.get("severity", 0.0))
            if lvl != 0:
                self.n_hvac_calls += 1
        elif self.kind.startswith("C4"):
            curt = dict(self.h.curt_by_bus) if self.v_age_min == 1 else dict(self._tel_curt)
            rec.update({f"curt_in_bus{b}_kw": kw for b, kw in sorted(curt.items())})
            dec = self._c4(v_in, minute, bess_list, ev, resp_mgr, bg, curt)
            code = mode_code(dec.sbrc_mode, dec.ent1_mode)
            state, sev = dec.state, dec.severity
            lf = getattr(self.core, "last_fe", None)        # C4xZ only
            if lf is not None:
                worst_bus, worst_v = lf.worst_bus, lf.worst_v
            else:
                fin = {b: x for b, x in v_in.items() if x is not None and np.isfinite(x)}
                worst_bus = min(fin, key=fin.get) if fin else "N/A"
                worst_v = fin[worst_bus] if fin else float("nan")
            if code != 0:
                self.n_hvac_calls += 1
            rec.update(self._c3_log(dec))
            rec.update(self._c4_log(dec))
        else:
            dec = self._c3(v_in, minute, bess_list, ev, resp_mgr, bg)
            code = mode_code(dec.sbrc_mode, dec.ent1_mode)
            state, sev = dec.state, dec.severity
            lf = getattr(self.core, "last_fe", None)
            worst_bus = lf.worst_bus if lf is not None else "N/A"
            worst_v = lf.worst_v if lf is not None else float("nan")
            if code != 0:
                self.n_hvac_calls += 1
            rec.update(self._c3_log(dec))

        # 3) SoC clip at injection
        for b in bess_list:
            pre = b.cmd_kw
            if self.f.soc_clip:
                dis, chg = soc_capability(b, self.dt)
                b.cmd_kw = float(np.clip(b.cmd_kw, -chg, dis))
                if abs(b.cmd_kw) < 1e-3 and abs(pre) >= 1e-3:
                    b.mode = "IDLE_SOCCLIP"
            clip = pre - b.cmd_kw
            if abs(clip) > 1e-9:
                self.n_clip_min += 1
                self.n_clip_min_logged += int(minute >= self.log_from)
                if self.first_clip_minute is None:
                    self.first_clip_minute = minute
                e = abs(clip) * self.dt / 60.0
                self.e_clipped_kwh += e
                self.clip_kwh_by_unit[b.name] = self.clip_kwh_by_unit.get(b.name, 0.0) + e
            rec[f"{b.name.lower()}_bg_kw"] = bg[b.name]
            rec[f"{b.name.lower()}_pre_clip_kw"] = pre
            rec[f"{b.name.lower()}_clip_kw"] = clip

        # 4) electrical injections applied this minute
        ev_kw = ev.compute_power(minute)                   # pure (audited)
        ev_unc = ev.get_uncontrolled_power(minute)
        resp_cmd_before = resp_mgr.total_commanded_kW()    # from step 4 write
        inj = {f"bess:{UNIT_OF[b.name]}": b.cmd_kw for b in bess_list}
        inj["ev"] = -ev_kw
        # resp: injection change = reduction in commanded responsive load
        # (resp_mgr totals are refreshed by the step-7 write; computed below)

        # 5) post-dispatch solve
        dss = self.h.dss
        if self.f.post_dispatch_solve and dss is not None:
            dss.update_load_kw(cos.EV_LOAD_NAME, ev_kw, pf=cos.EV_PF)
            for b in bess_list:
                dss.update_storage_kw(b.name, b.cmd_kw)
            resp_mgr.step(minute)                          # idempotent write (audited)
            dss.solve()
            v_post = dss.get_voltages_pu()
            resp_cmd_after = resp_mgr.total_commanded_kW()
            inj["resp_dr"] = resp_cmd_before - resp_cmd_after   # + = load reduced
            actual = {b.name: element_kw(dss, f"Storage.{b.name}",
                                         getattr(cos, "_resolve", lambda x: x))
                      for b in bess_list}
            for bus, v in voltages.items():
                rec[f"vpre_{bus}"] = v
                rec[f"vpost_{bus}"] = v_post.get(bus, float("nan"))
                rec[f"dv_meas_{bus}"] = v_post.get(bus, float("nan")) - v
                rec[f"dv_pred_{bus}"] = self._predict_dv(bus, inj)
            if self.kind == "C3RLS":
                # the prediction above used the correction C3-RLS decided with;
                # only now does it learn from this minute's measurement
                rec["rls_theta"] = self.core.theta
                du = self._deltas(inj)
                if du is not None:
                    self.core.observe(minute, {bus: rec[f"dv_meas_{bus}"] for bus in voltages}, du)
                rec["rls_x_kw"] = self.core.last["x_kw"]
                rec["rls_updated"] = self.core.last["updated"]
            for b in bess_list:
                rec[f"{b.name.lower()}_postsolve_kw"] = actual[b.name]
            if (self.probe_every and minute >= self.log_from
                    and (minute - self.log_from) % self.probe_every == 0):
                self._probe(minute, dss, v_post, bess_list, ev_kw, resp_mgr, actual)
        else:
            inj["resp_dr"] = 0.0
            actual = {}

        # 6) C3 bookkeeping: applied deviations and delivery check
        if self.kind not in ("C0", "C1", "C2", "C2P") and self.core is not None:
            applied, commanded, delivered = {}, {}, {}
            for b in bess_list:
                lev = f"bess:{UNIT_OF[b.name]}"
                applied[lev] = b.cmd_kw - bg[b.name]
                commanded[lev] = applied[lev]
                if b.name in actual and np.isfinite(actual[b.name]):
                    delivered[lev] = actual[b.name] - bg[b.name]
                else:
                    delivered[lev] = applied[lev]
            applied["ev"] = ev_unc - ev_kw
            commanded["ev"] = delivered["ev"] = applied["ev"]
            self.core.commit_applied(applied)
            commanded.update(self._thermal_commanded(minute))
            delivered.update(self._thermal_delivered(minute))
            self.core.report_delivery(minute, commanded, delivered)
            rec["excluded"] = json.dumps(dict(self.core._excluded))

        self._prev_inj = dict(inj)
        rec.update({"state": state, "severity": sev, "mode_code": code,
                    "ev_limit_pct": ev.power_limit_pct, "ev_unc_kw": ev_unc,
                    "ev_kw": ev_kw})
        rec.update({f"final_{k}": v for k, v in self.h.final_reads.items()})
        phase = "logged" if minute >= self.log_from else "warmup"
        sm = self.state_minutes[phase]
        sm[state] = sm.get(state, 0) + 1
        mm = self.mode_minutes[phase]
        mm[str(code)] = mm.get(str(code), 0) + 1
        if minute >= self.log_from:
            self.rows.append(rec)
        return {"state": state, "worst_v": worst_v, "worst_bus": worst_bus,
                "hvac_dr": code}

    # -------------------------------------------------- Block E probing
    def _probe(self, minute, dss, v_base, bess_list, ev_kw, resp_mgr, actual):
        """Perturb-solve-restore, RE-ANCHORED: every perturbation is solved
        starting from the freshly re-solved base operating point (restore,
        then solve the base again), so no probe inherits the previous probe's
        solution as the solver's starting guess. Each lever gets +probe_kw and,
        where physically meaningful, -probe_kw; all nine buses are read; exact
        pre-probe values are restored before the engine continues. The network
        is algebraic (snapshot solve), so the finite difference is the
        sensitivity at this operating point. dV in pu; dP in kW of NET
        INJECTION (load +x kW = injection -x kW); storage dP is the element's
        solved power change, loads use the written change (the basis on which
        controllers command)."""
        cos = self.cosim
        res = getattr(cos, "_resolve", lambda x: x)
        d = self.probe_kw

        def measure(lever, sign, apply, restore, dp_written, dp_inj_fn):
            apply()
            dss.solve()
            v = dss.get_voltages_pu()
            dp = dp_inj_fn()
            restore()
            dss.solve()                                   # re-anchor at the base
            row = {"minute": minute, "lever": lever, "dir": sign,
                   "dp_written_kw": dp_written, "dp_inj_kw": dp}
            row.update({f"dv_{b}": v.get(b, float("nan")) - v_base.get(b, float("nan"))
                        for b in v_base})
            row.update({f"v0_{b}": v_base.get(b) for b in v_base})
            self.probe_rows.append(row)

        # storage units: dP = the element's solved power change
        for b in bess_list:
            p_ref = actual.get(b.name, b.cmd_kw)
            for sign in (+1, -1):
                measure(f"bess:{UNIT_OF[b.name]}", sign,
                        lambda b=b, s=sign: dss.update_storage_kw(b.name, b.cmd_kw + s * d),
                        lambda b=b: dss.update_storage_kw(b.name, b.cmd_kw),
                        sign * d,
                        lambda b=b, p_ref=p_ref: element_kw(dss, f"Storage.{b.name}", res) - p_ref)
        # EV charger (Model=1, pf EV_PF), written exactly as the engine writes it
        for sign in (+1, -1):
            if sign < 0 and ev_kw < d:
                continue
            measure("ev", sign,
                    lambda s=sign: dss.update_load_kw(cos.EV_LOAD_NAME, ev_kw + s * d, pf=cos.EV_PF),
                    lambda: dss.update_load_kw(cos.EV_LOAD_NAME, ev_kw, pf=cos.EV_PF),
                    sign * d, lambda s=sign: -s * d)
        # building loads (Model=2), written with the engine's update_load_kw default pf
        for lever, key, name in (("sbrc_hvac", "SBRC", cos.SBRC_LOAD_NAME),
                                 ("ent1_hvac", "Ent1", cos.ENT1_LOAD_NAME)):
            p0 = self._twin(key, "P_total_kW")
            if not np.isfinite(p0):
                continue
            for sign in (+1, -1):
                if sign < 0 and p0 < d:
                    continue
                measure(lever, sign,
                        lambda name=name, p0=p0, s=sign: dss.update_load_kw(name, p0 + s * d),
                        lambda name=name, p0=p0: dss.update_load_kw(name, p0),
                        sign * d, lambda s=sign: -s * d)
        # responsive fleet: a DR fraction giving ~probe_kw of curtailment
        base = resp_mgr.total_base_kW()
        if base > 0:
            saved = [bb.dr_state for bb in resp_mgr.buildings.values()]
            f = min(1.0, d / (0.30 * base))
            before = resp_mgr.total_commanded_kW()
            cut = {}

            def apply_dr():
                resp_mgr.set_dr(f)
                resp_mgr.step(minute)
                cut["kw"] = before - resp_mgr.total_commanded_kW()

            def restore_dr():
                for bb, s in zip(resp_mgr.buildings.values(), saved):
                    bb.dr_state = s
                resp_mgr.step(minute)
            measure("resp_dr", +1, apply_dr, restore_dr, d, lambda: cut["kw"])

    def write_probe_log(self, path):
        import pandas as pd
        pd.DataFrame(self.probe_rows).to_csv(path, index=False)

    # ------------------------------------------------------------ C3 path
    def _c3(self, voltages, minute, bess_list, ev, resp_mgr, bg):
        obs = self._observe(minute, bess_list, ev, resp_mgr, bg)
        dec = self.core.decide(voltages, minute, obs)
        return self._apply(dec, minute, bess_list, ev, resp_mgr, bg)

    def _c4(self, voltages, minute, bess_list, ev, resp_mgr, bg, curt_by_bus):
        import time as _time
        obs = self._observe(minute, bess_list, ev, resp_mgr, bg)
        t0 = _time.perf_counter()
        energy = {UNIT_OF[b.name]: bess_energy_kwh(b) for b in bess_list}       # R16
        dec = self.core.decide(voltages, minute, obs, curt_by_bus, energy)
        self.decide_ms.append(1000.0 * (_time.perf_counter() - t0))
        return self._apply(dec, minute, bess_list, ev, resp_mgr, bg)

    def decide_timing(self) -> dict:
        x = np.asarray(self.decide_ms, dtype=float)
        if not len(x):
            return {}
        return {"minutes": int(len(x)), "mean_ms": round(float(x.mean()), 3),
                "p99_ms": round(float(np.percentile(x, 99)), 3), "max_ms": round(float(x.max()), 3),
                "total_s": round(float(x.sum()) / 1000.0, 3)}

    def _observe(self, minute, bess_list, ev, resp_mgr, bg):
        rated, dis, chg = {}, {}, {}
        for b in bess_list:
            u = UNIT_OF[b.name]
            rated[u] = b.kw_rated
            dis[u], chg[u] = soc_capability(b, self.dt)
        hist = [x for x in self._sbrc_hist if np.isfinite(x)]
        obs = PlantObservation(
            season=self._season(minute), weekend=self._weekend(minute),
            bess_bg_kw={UNIT_OF[n]: v for n, v in bg.items()},
            bess_rated_kw=rated, bess_dis_headroom_kw=dis, bess_chg_headroom_kw=chg,
            ev_kw=ev.get_uncontrolled_power(minute),
            resp_base_kw=resp_mgr.total_base_kW(),
            sbrc_zone_C=self._finite(self._twin("SBRC", "T_zone_C")),
            sbrc_hvac_kw=float(np.mean(hist)) if hist else 0.0,
            ent1_zone_C=self._finite(self._twin("Ent1", "T_zone_C")),
            ent1_hvac_kw=self._finite(self._twin("Ent1", "P_HVAC_kW"), 0.0),
            ent1_active_min_30=float(sum(self._ent1_act)))
        return obs

    def _apply(self, dec, minute, bess_list, ev, resp_mgr, bg):
        for b in bess_list:
            target = dec.bess_target_kw[UNIT_OF[b.name]]
            if abs(target - bg[b.name]) <= 1e-9:
                continue                                   # TOU command stands
            if target > 1e-3:
                b.set_voltage_discharge(target)
            elif target < -1e-3:
                b.set_voltage_charge(-target)
            else:
                b.set_idle()
        ev.set_limit(dec.ev_limit_pct)
        resp_mgr.set_dr(dec.resp_dr_frac)
        self._track_thermal(minute, dec)
        self._last_dec = dec
        return dec

    @staticmethod
    def _finite(x, default=None):
        return float(x) if x is not None and np.isfinite(x) else default

    def _track_thermal(self, minute, dec):
        """Record each building's HVAC power at engagement (mean of the last
        10 minutes, all under the previous mode) for the delivery check."""
        for lever, mode, base, key in (("sbrc_hvac", dec.sbrc_mode, 3, "SBRC"),
                                       ("ent1_hvac", dec.ent1_mode, 1, "Ent1")):
            if mode != base and lever not in self._thermal_ref:
                ref = (float(np.nanmean(list(self._sbrc_hist)[-10:])) if key == "SBRC"
                       else self._twin("Ent1", "P_HVAC_kW", float("nan")))
                onset = 3 if key == "SBRC" else 0          # Ch.4 median onsets
                self._thermal_ref[lever] = (minute, ref, onset, key)
            elif mode == base:
                self._thermal_ref.pop(lever, None)

    def _thermal_commanded(self, minute):
        """Signed net-injection the controller is counting on (+ = shed)."""
        out = {}
        for lever, (m0, _ref, onset, _key) in self._thermal_ref.items():
            if minute >= m0 + 1 + onset:                  # mode applies at t+1
                out[lever] = float(self.core._u_prev.get(lever, 0.0))
        return out

    def _thermal_delivered(self, minute):
        """Within-run proxy, net-injection convention: delivered = HVAC at
        engagement - HVAC now (shed: positive; pre-cool: negative). Not a
        counterfactual - thermal attribution stays with the paired C0 run."""
        out = {}
        for lever, (m0, ref, onset, key) in self._thermal_ref.items():
            now = self._twin(key, "P_HVAC_kW", float("nan"))
            if minute >= m0 + 1 + onset and np.isfinite(now) and np.isfinite(ref):
                out[lever] = ref - now
        return out

    def _deltas(self, inj):
        """This minute's change per electrical lever, exactly as _predict_dv
        uses it (resp_dr is already a within-minute change). None on the first
        minute."""
        if self._prev_inj is None:
            return None
        return {lever: (u if lever == "resp_dr" else u - self._prev_inj.get(lever, u))
                for lever, u in inj.items()}

    def _predict_dv(self, bus, inj):
        """Predicted voltage change at `bus` between the pre-dispatch and the
        post-dispatch solve: K x (this minute's injections - last minute's),
        electrical levers only (thermal changes are already in V_pre).
        NaN on the first minute and at buses with any unmeasured term."""
        if not self.K or self._prev_inj is None:
            return float("nan")
        row = (self.core.K.get(bus) if self.kind == "C3RLS"     # current learned matrix
               else self.K["K"].get(bus))
        if row is None:
            return float("nan")
        tot = 0.0
        for lever, u in inj.items():
            du = u if lever == "resp_dr" else u - self._prev_inj.get(lever, u)
            k = row.get(lever, float("nan"))
            if np.isfinite(k):
                tot += k * du
            elif abs(du) > 1e-9:
                return float("nan")
        return tot

    def _c3_log(self, dec):
        L = dec.log
        return {
            "c3_need": json.dumps({b: round(v / 0.004, 4) for b, v in L.get("need_pu", {}).items()}),
            "c3_residual": json.dumps({b: round(v / 0.004, 4) for b, v in L.get("residual_need_pu", {}).items()}),
            "c3_alloc": json.dumps({f"{c['lever']}|{c['tag']}": c["alloc_kw"]
                                    for c in L.get("candidates", []) if c["alloc_kw"] > 0}),
            "c3_n_refusals": len(L.get("refusals", [])),
            "c3_refusals": json.dumps(L.get("refusals", [])),
            "c3_fallback": len(L.get("fallback", [])),
            "c3_unmeasured": json.dumps(L.get("unmeasured_bus_need", [])),
            "sbrc_mode": dec.sbrc_mode, "ent1_mode": dec.ent1_mode,
            "resp_dr_frac": dec.resp_dr_frac,
        }

    def _c4_log(self, dec):
        """C4 columns (volts where the controller works in pu; base 250 V)."""
        L = dec.log
        V = 250.0
        vunc = L.get("v_unc", {})
        rnd = lambda d, f=1.0, n=4: json.dumps({k: round(v * f, n) for k, v in d.items()})
        opt = L.get("opt", {})
        return {
            "c4_direction": dec.direction,
            "c4_vunc_min_v": (min(vunc.values()) * V) if vunc else float("nan"),
            "c4_vunc_v": rnd(vunc, V),
            "c4_r_uv_v": rnd(L.get("r_uv_pu", {}), V),
            "c4_r_pv_v": rnd(L.get("r_pv_pu", {}), V),
            "c4_ff_alpha": L.get("ff_alpha", float("nan")),
            "c4_ff_req_kw": L.get("ff_req_kw", float("nan")),
            "c4_ff_allowed_kw": L.get("ff_allowed_kw", float("nan")),
            "c4_s_kw": rnd(L.get("s_kw", {}), 1.0, 3),
            "c4_ramp_capped_kw": json.dumps(L.get("ramp_capped_kw", {})),
            "c4_taper_kw": json.dumps(L.get("taper_kw", {})),                # R16
            "c4_severity_c3": L.get("severity_c3", 0.0),
            "c4_opt_status": opt.get("status", ""),
            "c4_opt_objective": opt.get("objective", float("nan")),
            "c4_opt_slack_v": opt.get("slack_v", float("nan")),
        }

    def write_side_log(self, path):
        import pandas as pd
        pd.DataFrame(self.rows).to_csv(path, index=False)

"""C5 at run time: the planner above C4 inside the Chapter 5 co-simulation (drop B1).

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
     own state (ramp and latches): p_tou. It is the fallback schedule and the basis of the terminal reserve.

No-action reference (cfg "reference"). "tou" (dev4 to dev7, and proposal v2): the batteries on the TOU schedule.
"idle" (default from dev8): the batteries idle. The TOU schedule depends on the state of charge (it grid-charges
at rated power off-peak below 50 %), and the plan changes the state of charge, so under "tou" the reference of
today is not the reference of the history it is forecast from: in DEV_C5_D7_I3F the history held rated TOU
charging at 05:15 (state of charge 10 to 21 %), today's TOU held none (60 to 73 %), the anchor moved the forecast
up by the difference and the plan's 1,000 kW of charging was taken as no departure (CH6_RECORD.md 3r). With
"idle" the reference does not depend on the plan.

Before switch-on the engine's tou_step is called exactly once per battery and minute on the real state, so a C5
run equals a C4 run up to switch-on (gate 7b).

Interfaces (cfg "interface"; the plan, the corrector and everything else are the same in each):

  I1   power tracking: the plan's battery power is C4's battery schedule (step 3). EV and load shedding stay C4's.
  I2   I1 plus floors: the plan's EV curtailment and load shed of the current step are floors that C4 may deepen
       but not relax. They are applied after C4's decision, in the adapter's _apply: the EV limit becomes the lower
       of C4's and the plan's, the demand-response state the higher of C4's and the plan's.
  I3   I1 plus a state-of-charge corridor (tube): C4 may not move a battery's energy beyond +/- w of a nominal
       trajectory. The nominal energy is the energy the battery would hold under the plan's schedule alone: it
       is advanced every minute by the schedule's command of that minute (the plan's power after the engine's
       ramp limit and rail latch, the engine's SoC update), so the measured energy minus the nominal is the
       energy C4's corrections have moved. It is carried from one plan to the next, and the planner starts from
       it rather than from the measured energy while the measured energy lies inside the corridor; otherwise,
       or after a minute with no plan, that battery's nominal is reset to the measured energy (counted). The planner's energy limits are tightened by w on each side, so the
       measured energy stays within the engine's limits whenever the nominal stays within the planner's
       (constraint tightening as in tube MPC). The corridor acts through the adapter's soc_capability, which C4
       uses both for its decisions (its battery capability) and for its SoC clip at injection. The corridor only
       restricts: its bounds are never below zero, so it never makes a battery charge or discharge. At the edge
       C4 may still hold a battery idle against the schedule (the energy then leaves the corridor by at most the
       schedule's own movement; the battery is reset at the next plan). Dev8: signed bounds (dev7) forced night
       charging into an undervoltage and were removed (CH6_RECORD.md 3r). Override: in a minute whose previous-minute voltages show the lowest bus
       below 216 V + beta_lo, the highest bus above 253 V - beta_hi, or a PV bus above 245.5 V (beta of the plan's
       current step), the corridor is lifted and C4 has the engine's capability alone.
  I3F  I3 with the floors of I2.

  Half-width: w_j = corridor_frac x width_mult x (usable energy of battery j between the planner's limits).
  corridor_frac = 0.10 is a design value fixed without outcome data; width_mult 0, 1 or 2 is the registered
  width sensitivity. With width_mult 0 the corridor is an SoC reference.

  PV curtailment is not passed to C4: C4 has no PV actuator (PV is curtailed only by the inverters' volt-watt
  response) and the registered matrix has no PV lever, so without the PV cap below the planner's PV curtailment
  variables stay at zero.

With no plan (before switch-on, or a failed solve) every interface leaves C4's decisions and capabilities as the
engine and adapter give them, so a C5 run equals a C4 run up to switch-on (gate 7b).

Plan trajectories (cfg "plan_trajectories", dev12; default off): every solved plan's whole horizon is kept and written
by write_traj, one line per plan: t; p and e (J x K: kW net discharge, kWh at the end of each step); cev and r (K: kW
EV curtailed, kW shed summed over the groups); imp (K: kW import less export); V0_min (K: the lowest forecast no-action
voltage over the buses); Vc_min and Vc_bus (K: the lowest voltage the lower rows can certify for the plan's levers,
ch6_vrows.l2_bounds, and the index of its bus in the matrix's bus order; the plan's own q_lo is only one feasible
value and may lie below it where the rows do not bind); sT_max (K: the largest target shortfall over the buses, V); A_T
and A_P (K: the step's tier A volt-hours from the target rows and from the PV-bus rows); price (K); sig and reserve
(J: terminal reserve shortfall and requirement, kWh); sev and eve_req (K, with the evening reserve). Steps 0 to 95
last 15 minutes and 96 to 107 two hours. Recording changes nothing the controller does. With the hedge, A_H (K) adds
the step's volt-hours below the hedged target.

Hedged target tier (cfg "hedge", dev13; default off): the planner's tier AH (ch6_planner) with beta_hedge equal to the
lower back-off of the hard rows (gate 1b, alpha 0.05, by lead and time of day, capped at m) in every step that starts
at least "min_lead_h" hours after the re-plan, and zero before. Near-term shortfalls are left to C4, which corrects on
measurement; the hedge only decides what energy is kept for later.

Anchor decay (cfg "offset_decay_h", dev14; default none): the no-action forecast weights its anchor offset by
exp(-lead / offset_decay_h) (ch6_v0fc.forecast); none keeps the offset undiminished at every lead.

Plan dumps (cfg "dump_at", dev13; default none): the planner's inputs at the listed minutes are written as for a failed
solve (_dump_failure), for re-solving offline. Writing them changes nothing the controller does.

Stage detail and pass-1 dumps (dev22, CH6_RECORD.md 3bf). Each plan record keeps "stage_detail": per stage its tier,
pass, status, method (tier T of pass 1: "milp" or "ipm") and HiGHS's message when the stage did not end optimal; and
"stage_seconds", each stage's time. A re-plan whose pass 1 of relax-and-fix did not complete (no event taken) writes its exact inputs (kind
"pass1": .npz, .json and .pkl, as a plan dump), at most cfg "pass1_dump_max" (25) per run. Neither changes anything
the controller does.

Effectiveness gate (cfg "gate", dev15; default off; CH6_RECORD.md 3ak, finding F-7). C4 allocates by the static matrix,
which leaves out the PV inverters' volt-var response; at bus 10 SBRC's battery moves the plant's voltage by 13 to 15 %
of the matrix gain. Each minute from switch-on with a plan in force, at the operating point of minute t - 1 (the
voltages, battery commands, EV and shed recorded for it and the no-action voltage reconstructed for it), C5 computes
each battery's M1 gain at the lowest bus: the change of M1's voltage there for a step of "step_kw" of that battery
alone (downwards when the battery is within the step of its power limit), divided by the step. A battery whose gain
is below "ratio" times its matrix gain at that bus for "n_on" consecutive minutes is gated until the test fails
(the gate opens in the first minute it fails). For a gated battery the discharge capability C4 reads (the adapter's
_observe) is limited to the largest of its schedule command for the minute (the plan's power after the ramp and rail
latch of step 3), zero, and its command of minute t - 1 less C4's ramp step (C4's bess_ramp_frac of its rating), so
C4 cannot discharge it above the plan, and one above the plan when the gate closes returns at C4's own ramp. The
charge capability, the adapter's SoC clip at injection, the EV and the load shed are not touched; C4 may still
suspend a scheduled charge. Counted per battery: gated minutes, gate closings, minutes the limit was below the
capability, and minutes the battery's command exceeded the limit. write_gate writes one line per minute in which the
test was made: t, the lowest bus, each battery's gain ratio and gate state.

Shadow-price gate (cfg "price_gate", dev16; default off; CH6_RECORD.md 3an). The planner returns, with each plan,
each battery's price of stored energy mu_j (tier A volt-hours per kWh kept at the start of the plan; ch6_planner,
static "shadow_prices"). In each minute in which the plan in force carries prices, at the same operating point as
the effectiveness gate, battery j's value of discharging now is eta times the sum, over the buses below "v_need"
(224 V), of its M1 gain there (tier A sums the shortfall over buses). A battery whose value is below "ratio" times its
price (price above zero) for "n_on" consecutive minutes is gated until the test fails, with the same discharge limit
as the effectiveness gate; with both options on, a battery is gated if either test holds. The gate file then also
holds each battery's value, price and price-gate state, and the plan records hold the prices.

Campaign options (dev17, registration Part 1b; each off by default, and with all of them off a run is as before):
  "horizon" {"n_tail": 12 or 0}: the 48-hour horizon (96 steps of 15 minutes and 12 of 2 hours), or 24 hours of 96
       steps of 15 minutes with no tail (mechanism arm h24_notail). The terminal reserve applies at the horizon's end.
  "perfect" {"file": path}: the perfect forecast (mechanism arm fc_perfect). The file is the history record of
       another run (write_hist); the no-action voltage, EV demand, responsive-load base, PV per bus and the no-action
       import of each target minute are taken from it where it holds a finite value, and from the registered forecast
       where it does not (past the record's end). The no-action voltage is stepped as the registered forecast is (a
       15-minute step takes the mean, a 2-hour step the minimum and the maximum). The TOU reference stays persistence.
  "planner_alone" True (mechanism arm planner_alone): from the switch-on minute C4's decision is replaced, in the
       adapter's _apply, by one that takes no action of its own: battery targets equal to the schedule (the plan's
       power after the engine's ramp and latch, or the TOU schedule with no plan), the EV limit and the demand-response
       state that the plan's EV curtailment and shed of the current step imply (100 % and 0 with no plan), and both
       buildings in their base HVAC mode. The adapter's SoC clip at injection still applies.
  "pv_scale" (dev18): the run's PV scale; the PV inverters' ratings are multiplied by it, and a scale in force that
       differs at the first minute disables the planner, as a wrong curve does.
  "k_factor" (B, L) array: multiplies C5's copy of the matrix element by element (the robustness block's matrix
       perturbations, built by ch6_c5_campaign from the factors C4's copy receives). Used by the reconstruction, the
       planner's rows and the gates alike.
  "v_age_min" a >= 1: C5 records as the voltages of minute t - 1 those the plant showed at minute t - a (the newest
       available while fewer than a minutes have passed). "v_noise_sd_v" sd > 0 with "v_noise_seed": Gaussian noise of
       that standard deviation (V) is added to every voltage C5 records, one draw per bus and minute in C5's bus order
       from numpy default_rng(seed), a stream of C5's own.
write_hist writes the history record (the reconstructed no-action voltage and the other forecast inputs, by minute).

PV output cap (cfg "pv_cap", dev19; default off; docs/C5_INTEGRATED_DESIGN.md Section 2.3, CH6_RECORD.md 3au). The hook
of ch6_pvcap.py is installed before C5's own PV reader, so C5 records, per PV bus and minute, the available PV (the
engine's profile: "pv_bus", the forecast's input and the no-action reference) and the PV the plant was given
("pv_del", capped, before the volt-watt). cfg pv_cap {"mode": "plan" | "identity" | "test", "min_kw" (0.5),
"window_h", "frac" (test)}; with mode "plan" the PV cap is a planner lever:
  - the planner's PV columns Kpv (one per PV bus, 11, 12 and 17) are the measured column of the battery at that bus
    (the mean of MikeCodd and SciSpace at bus 12), unless cfg "pv_k" gives a measured PV column; a PV kW and a battery
    kW are both net injection at the bus. Checked by P2 before any planner run uses it;
  - the curtailment cpv of each PV bus is bounded by its forecast available PV (same-day-type persistence, the mean
    over the step), costs energy in tier B beside EV and shed, and enters the feeder-head balance with cfg
    "import_gain_pv" (ch6_import_gains.pv_gain: 0.966 at 7 MVA, PV x1);
  - the PV units' reactive headroom in the planner stays that of the uncapped forecast (the lowest headroom: a cap
    only raises it); a limit of the model, as the volt-watt is (M1 has no volt-watt);
  - hand-over: for every PV bus whose current-step curtailment is at least min_kw, the cap is the forecast available
    PV less the curtailment (kW). C5 sets it in each minute the plan is in force, and the hook applies it from the
    next minute's PV read (the engine reads PV before the controller acts). With no plan there is no cap.
With any mode the cap's withheld PV (available less delivered) is a lever in the reconstruction of the no-action
voltage and in the gates' operating point (minus Kpv times the withheld kW), the plant's PV headroom is taken at the
delivered power and the no-action headroom at the available power, and the no-action import removes the withheld PV
times the PV gain. Where the cap does not bind, the withheld PV is exactly zero and every number is as without the
hook (mode "identity" checks this on the plant: P1 (a)).

HVAC events (cfg "hvac", dev20; default off; CH6_RECORD.md 3ay, 3az; ch6_hvac.py). cfg hvac {"surface": the path of
Fb_Lookup_Table_v5.xlsx, "surface_sha256", "profiles" (default ch6_hvac_payback_R1.json), "profiles_sha256",
"gap_min" (240), "import_gain" (default ch6_import_gains.building_gains()), "method" ("relax_fix", dev21; "milp" the
exact cascade of dev20)}. With it:
  - C5 records each minute the twins' zone temperature and HVAC power and feeds its own analog forecaster of
    Enterprise 1's reference demand (ch6_hvac.HVACLever.observe);
  - every re-plan offers the planner the HVAC events the version-5 surface admits at the forecast state (the latest
    clean same-day-type reference window), each with its in-event change and measured payback on three sides, and the
    known change of executed episodes (ch6_planner static "hvac", tier T);
  - an event of the plan's current step is executed after C4's decision in that minute if the surface admits it again
    at the measured state; for its duration the building's mode is the plan's unless C4's is deeper in the same
    direction (wrapper on the adapter's _apply, installed last);
  - every episode off a building's base mode (the plan's or C4's) has a predicted load change; its mid side is removed
    from the reconstructed no-action voltage, the gates' operating point and the no-action import (net injection is
    minus the load change, with the matrix columns sbrc_hvac and ent1_hvac and the building import gains).
Without the key every command, plan and record is as in dev19.
"""
import collections
import dataclasses
import json
import os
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
INTERFACES = ("I1", "I2", "I3", "I3F")
CORRIDOR_FRAC = 0.10


def lead_tod_tables(table):
    """Back-off tables as recorded by gate 1b: dict with lead_edges_h, tod_edges_h, beta_lo, beta_hi (V)."""
    return (np.asarray(table["lead_edges_h"], float), np.asarray(table["tod_edges_h"], float),
            np.asarray(table["beta_lo"], float), np.asarray(table["beta_hi"], float))


class C5Runtime:
    """One per simulation process. cfg keys:
      engine_path, s (B,) V/kvar, curve_v (4,), k_file, switch_on_min, target_v, backoffs (dict as in gate 1b),
      voltage_rows (False for C5-NV), time_budget_s, stop_min, scale_s (optional factor on s for another cell),
      interface (I1, I2, I3, I3F; default I1), width_mult (default 1.0), corridor_frac (default 0.10),
      tube_tighten (default True)."""

    def __init__(self, cosim, cfg):
        self.cosim = cosim
        self.cfg = dict(cfg)
        self.K = ch6_kmap.load(cfg["k_file"])
        self.buses = [str(b) for b in self.K["buses"]]
        self.levers = list(self.K["levers"])
        self.units, self.const = M.inverter_units(cfg["engine_path"], self.buses)
        # dev18: the engine multiplies each PV system's kVA by its PV scale (inverter_units does not); the run's scale is
        # given here and checked against the engine's at the first minute (the configuration sets it after loading)
        self.pv_scale = float(cfg.get("pv_scale", 1.0))
        if not self.pv_scale > 0.0:
            raise ValueError("pv_scale must be positive")
        if self.pv_scale != 1.0:
            for u in self.units:
                if u["kind"] == "pv":
                    u["kvas"] = tuple(float(k) * self.pv_scale for k in u["kvas"])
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
                  "p_ref": np.full((n, J), nan),
                  "ev_unc": np.full(n, nan), "ev_act": np.full(n, nan), "shed": np.full(n, nan),
                  "base": np.full(n, nan), "grid": np.full(n, nan), "v0": np.full((n, B), nan),
                  "pv_bus": np.full((n, len(self.pv_u)), nan), "noact_imp": np.full(n, nan)}
        self.pv_last = None
        # PV output cap (dev19; module text): "pv_bus" holds the AVAILABLE PV per PV bus (the forecast's input and the
        # no-action reference), "pv_del" what the plant was given after the cap (before the volt-watt)
        self.h["pv_del"] = self.h["pv_bus"] if not cfg.get("pv_cap") else np.full((n, len(self.pv_u)), nan)
        self.pvcap_cfg = dict(cfg["pv_cap"]) if cfg.get("pv_cap") else None
        self.pvcap = None
        self.pv_lever = self.pvcap_cfg is not None and self.pvcap_cfg.get("mode") == "plan"
        if self.pvcap_cfg is not None:
            import ch6_pvcap
            if self.pvcap_cfg.get("mode") not in ch6_pvcap.MODES:
                raise ValueError("pv_cap: mode must be one of %s" % (ch6_pvcap.MODES,))
            self.pv_min_kw = float(self.pvcap_cfg.get("min_kw", 0.5))
            if not self.pv_min_kw >= 0.0:
                raise ValueError("pv_cap: min_kw must be >= 0")
            self.g_pv = float(cfg.get("import_gain_pv", 1.0))
            if not 0.0 < self.g_pv <= 1.5:
                raise ValueError("import_gain_pv must lie in (0, 1.5]")
        self.n_pv = {"cap_set_minutes": 0}
        self.shadow = {}
        self.plan = None
        self.plans = []
        self.planner = None
        self.n_fallback_minutes = 0
        self.first_minute = None
        self.disabled = None
        self.curve_engine = None
        self.env = None
        if cfg.get("envelope"):
            import ch6_envelope as EN
            ev_ = cfg["envelope"]
            self.env = ev_ if isinstance(ev_, EN.Envelope) else EN.load(str(ev_.get("level", "flexible")), ev_.get("file"))
        ig = cfg.get("import_gain") or {}
        self.g_imp = tuple(float(ig.get(k, 1.0)) for k in ("bess", "ev", "dr"))
        # evening reserve (dev11): with an envelope, hold through the published step-down window (weekdays) the
        # energy the batteries would need to keep the forecast no-action import at the firm level less the margin
        self.eve = cfg.get("evening_reserve")
        if self.eve is not None:
            if self.env is None:
                raise ValueError("the evening reserve needs an envelope")
            sd = self.env.params["stepdown"]
            if sd.get("weekdays") != "Mon-Fri":
                raise ValueError("the evening reserve is written for a Mon-Fri step-down window")
            self.eve = {"omega_factor": float(self.eve.get("omega_factor", 1.5)),
                        "margin_kw": float(self.eve.get("margin_kw", 0.0)),
                        "start_min": int(round(60 * float(sd["start_h"]))), "end_min": int(round(60 * float(sd["end_h"])))}
            if not (self.eve["omega_factor"] > 0 and 0 <= self.eve["margin_kw"] < self.env.firm
                    and 0 <= self.eve["start_min"] < self.eve["end_min"] <= F.DAY):
                raise ValueError("evening reserve: omega_factor > 0, 0 <= margin < firm level, a window within the day")
        self.traj = [] if cfg.get("plan_trajectories") else None
        self.hedge = cfg.get("hedge")
        if self.hedge is not None:
            self.hedge = {"min_lead_h": float(self.hedge.get("min_lead_h", 1.0))}
            if not (self.hedge["min_lead_h"] >= 0.0) or not cfg.get("voltage_rows", True):
                raise ValueError("hedge: min_lead_h must be non-negative, and the voltage rows must be on")
        self.dump_at = set(int(x) for x in (cfg.get("dump_at") or []))
        self.offset_decay_h = cfg.get("offset_decay_h")
        if self.offset_decay_h is not None:
            self.offset_decay_h = float(self.offset_decay_h)
            if not self.offset_decay_h >= 0.0:
                raise ValueError("offset_decay_h must be non-negative")
        self.gate = cfg.get("gate")
        if self.gate is not None:
            self.gate = {"ratio": float(self.gate.get("ratio", 0.15)), "n_on": int(self.gate.get("n_on", 5)),
                         "step_kw": float(self.gate.get("step_kw", 5.0))}
            if not (0.0 < self.gate["ratio"] < 1.0 and self.gate["n_on"] >= 1 and self.gate["step_kw"] > 0.0):
                raise ValueError("gate: 0 < ratio < 1, n_on >= 1 and step_kw > 0")
        J0 = len(self.bat_names)
        self.g_run = np.zeros(J0, int)                    # consecutive minutes with the gain ratio below the gate's
        self.g_on = np.zeros(J0, bool)                    # gated in the current minute
        self.g_lim = np.full(J0, np.nan)                  # the discharge limit C4 was given in the current minute
        self.g_prev_cmd = np.full(J0, np.nan)             # command of minute t - 1
        self.sched_now = np.full(J0, np.nan)              # the schedule command of the current minute
        self.g_ramp_frac = None
        self.g_log = [] if self.gate is not None else None
        self.g_count = {n: {"gated_minutes": 0, "closings": 0, "limit_binding_minutes": 0, "exceeded_minutes": 0}
                        for n in self.bat_names}
        self.price_gate = cfg.get("price_gate")
        if self.price_gate is not None:
            self.price_gate = {"ratio": float(self.price_gate.get("ratio", 1.0)), "n_on": int(self.price_gate.get("n_on", 5)),
                               "v_need": float(self.price_gate.get("v_need", 224.0))}
            if not (self.price_gate["ratio"] > 0.0 and self.price_gate["n_on"] >= 1):
                raise ValueError("price_gate: ratio > 0 and n_on >= 1")
        self.gating = self.gate is not None or self.price_gate is not None
        self.gate_step_kw = self.gate["step_kw"] if self.gate is not None else 5.0
        self.gp_run = np.zeros(J0, int)                   # consecutive minutes with the value below the price
        self.mu = None                                    # prices of the plan in force
        if self.gating and self.g_log is None:
            self.g_log = []
        for n in self.bat_names:
            self.g_count[n].update({"price_gated_minutes": 0, "price_closings": 0})
        self.gp_on = np.zeros(J0, bool)                   # price-gated in the current minute
        self.ge_on = np.zeros(J0, bool)                   # gated by the effectiveness test in the current minute
        self.eta = 0.95                                   # battery efficiency, as in the planner's static (_static)
        self.in_observe = False
        self.reference = str(cfg.get("reference", "idle"))
        if self.reference not in ("idle", "tou"):
            raise ValueError("reference must be 'idle' or 'tou'")
        self.interface = str(cfg.get("interface", "I1"))
        if self.interface not in INTERFACES:
            raise ValueError("interface %r is not one of %s" % (self.interface, INTERFACES))
        self.floors = self.interface in ("I2", "I3F")
        self.corridor = self.interface in ("I3", "I3F")
        cfgs = {c["name"]: c for c in cosim.BESS_CONFIGS}
        kwh = np.array([float(cfgs[nm]["kwh_rated"]) for nm in self.bat_names])
        smin = np.array([float(cfgs[nm].get("soc_min_pct", 10.0)) for nm in self.bat_names])
        smax = np.array([float(cfgs[nm].get("soc_max_pct", 95.0)) for nm in self.bat_names])
        self.emin0, self.emax0 = (smin + E_MARGIN_PCT) / 100.0 * kwh, (smax - E_MARGIN_PCT) / 100.0 * kwh
        wm = float(cfg.get("width_mult", 1.0))
        if wm < 0:
            raise ValueError("width_mult must be >= 0")
        self.w = float(cfg.get("corridor_frac", CORRIDOR_FRAC)) * wm * (self.emax0 - self.emin0)
        if self.corridor and np.any(2.0 * self.w >= self.emax0 - self.emin0):
            raise ValueError("the corridor is as wide as the battery's usable energy")
        self.tighten = self.corridor and bool(cfg.get("tube_tighten", True))
        self.dr_frac = float(getattr(cosim, "RESP_DR_FRACTION", P.DR_MAX_FRAC))
        self.pv_bus_idx = sorted({self.units[i]["bus_index"] for i in self.pv_u})
        self.e_nom = np.full(len(self.bat_names), np.nan)  # nominal energy after minute e_nom_t (I3, I3F)
        self.e_nom_t = np.full(len(self.bat_names), -10)
        self.rail_lo = smin / 100.0 * kwh
        self.rail_hi = smax / 100.0 * kwh
        self.cur_minute = None
        self.override_now = False
        self.n = {"override_minutes": 0, "corridor_binding_battery_minutes": 0, "reanchors": 0,
                  "ev_floor_minutes": 0, "dr_floor_minutes": 0,
                  "corridor_outside_battery_minutes": 0}
        self.e_floor = {"ev_kwh": 0.0, "dr_kwh": 0.0}
        self._bind_seen = set()
        # campaign options (dev17; module text)
        hz = cfg.get("horizon") or {}
        self.n_tail = int(hz.get("n_tail", F.N_TAIL))
        if self.n_tail not in (F.N_TAIL, 0):
            raise ValueError("horizon: n_tail must be %d (48 hours) or 0 (24 hours, no tail)" % F.N_TAIL)
        self.horizon_min = F.STEP15 * F.N15 + F.STEP_TAIL * self.n_tail
        self.perfect = None
        pf = cfg.get("perfect")
        if pf:
            with np.load(pf["file"]) as z:
                self.perfect = {k: np.asarray(z[k], float) for k in ("v0", "ev_unc", "base", "pv_bus", "noact_imp")}
                if [str(x) for x in z["buses"]] != self.buses:
                    raise ValueError("perfect forecast: the record's buses are not this run's")
            if self.perfect["pv_bus"].shape[1] != len(self.pv_u):
                raise ValueError("perfect forecast: the record's PV buses are not this run's")
        self.planner_alone = bool(cfg.get("planner_alone", False))
        if self.planner_alone and self.interface != "I1":
            raise ValueError("planner_alone is defined for interface I1")
        self.n["planner_alone_minutes"] = 0
        kf = cfg.get("k_factor")
        if kf is not None:
            kf = np.asarray(kf, float)
            if kf.shape != np.shape(self.K["K"]) or not np.isfinite(kf).all():
                raise ValueError("k_factor must be a finite array of the matrix's shape")
            self.K = dict(self.K)
            self.K["K"] = np.asarray(self.K["K"], float) * kf
        self.v_age = int(cfg.get("v_age_min", 1))
        if self.v_age < 1:
            raise ValueError("v_age_min must be at least 1")
        self._tel = collections.deque(maxlen=self.v_age)
        self.v_noise_sd = float(cfg.get("v_noise_sd_v", 0.0))
        if self.v_noise_sd < 0:
            raise ValueError("v_noise_sd_v must be >= 0")
        self._rng = np.random.default_rng(int(cfg.get("v_noise_seed", 2))) if self.v_noise_sd > 0 else None
        if self.pvcap_cfg is not None:                    # after k_factor: the PV columns come from C5's copy of the matrix
            self.Kpv, self.kpv_src = self._pv_columns(cfg.get("pv_k"))
        self.hv = None
        self._ad = None
        if cfg.get("hvac"):                               # dev20 (module text); after k_factor, as the PV columns
            import ch6_hvac
            import ch6_import_gains
            hc = dict(cfg["hvac"]) if isinstance(cfg["hvac"], dict) else {}
            gb = hc.get("import_gain") or ch6_import_gains.building_gains()
            self.hv = ch6_hvac.HVACLever(hc, self.K, int(cfg["stop_min"]) + 1, gb)

    # ------------------------------------------------------------------ installation
    def install(self, adapter_module):
        cos, rt = self.cosim, self
        pv_rec = None
        if self.pvcap_cfg is not None:                     # installed first: C5's reader below sees the capped power
            import ch6_pvcap
            pc = self.pvcap_cfg
            self.pvcap = ch6_pvcap.PVCap(cos, pc["mode"], window_h=pc.get("window_h"), frac=pc.get("frac"))
            pv_rec = self.pvcap.install()
            if [self.units[i]["bus"] for i in self.pv_u] != [b for b in self.pvcap.buses]:
                raise ValueError("the PV buses of the model (%s) are not the engine's (%s)"
                                 % ([self.units[i]["bus"] for i in self.pv_u], self.pvcap.buses))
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
        if self.corridor or self.gating:
            orig_cap = adapter_module.soc_capability

            def soc_capability(b, dt_min):
                return rt._capability(b, dt_min, orig_cap(b, dt_min))
            adapter_module.soc_capability = soc_capability
        if self.gating:
            if not hasattr(adapter_module.Ch5Controller, "_observe"):
                raise ValueError("the gate needs the adapter's _observe (C4's reading of the battery capability)")
            orig_obs = adapter_module.Ch5Controller._observe

            def observe(self_ad, *a, **k):
                rt.in_observe = True
                try:
                    return orig_obs(self_ad, *a, **k)
                finally:
                    rt.in_observe = False
            adapter_module.Ch5Controller._observe = observe
        if self.floors:
            orig_apply = adapter_module.Ch5Controller._apply

            def apply(self_ad, dec, minute, bess_list, ev, resp_mgr, bg):
                out = orig_apply(self_ad, dec, minute, bess_list, ev, resp_mgr, bg)
                rt._floors(dec, minute, ev, resp_mgr)
                return out
            adapter_module.Ch5Controller._apply = apply
        if self.planner_alone:
            orig_apply2 = adapter_module.Ch5Controller._apply
            unit_of = adapter_module.UNIT_OF

            def apply_alone(self_ad, dec, minute, bess_list, ev, resp_mgr, bg):
                if minute >= rt.switch_on:
                    dec = rt._alone(dec, bess_list, bg, unit_of)
                return orig_apply2(self_ad, dec, minute, bess_list, ev, resp_mgr, bg)
            adapter_module.Ch5Controller._apply = apply_alone
        if self.hv is not None:                            # dev20: installed last, so it sees the decision as applied
            orig_apply3 = adapter_module.Ch5Controller._apply

            def apply_hvac(self_ad, dec, minute, bess_list, ev, resp_mgr, bg):
                out = orig_apply3(self_ad, dec, minute, bess_list, ev, resp_mgr, bg)
                return rt.hv.apply(self_ad, dec if out is None else out, minute)
            adapter_module.Ch5Controller._apply = apply_hvac
        return {"installed": True, "interface": self.interface, "reference": self.reference, "pv_cap": pv_rec,
                "pv_lever": self.pv_lever, "pv_columns": getattr(self, "kpv_src", None),
                "tier_order": str(self.cfg.get("tier_order", "services_first")), "switch_on_min": self.switch_on, "m": self.m,
                "hvac": None if self.hv is None else {"gap_min": self.hv.gap, "import_gain": self.hv.gi,
                                                      "types": len(self.hv.types)},
                "voltage_rows": bool(self.cfg.get("voltage_rows", True)), "corridor_half_width_kwh":
                [float(x) for x in self.w] if self.corridor else None, "tube_tighten": self.tighten,
                "dr_fraction": self.dr_frac}

    # ------------------------------------------------------------------ interfaces I2 and I3
    def _advance_nominal(self, j, b, minute, cmd, dt_min):
        """Nominal energy of battery j after minute `minute` under the schedule's command cmd (engine SoC update)."""
        if self.e_nom_t[j] != minute - 1 or not np.isfinite(self.e_nom[j]):
            return
        h = dt_min / 60.0
        e = self.e_nom[j] - (cmd * h / b.eta if cmd > 0 else cmd * h * b.eta)
        self.e_nom[j] = min(max(e, self.rail_lo[j]), self.rail_hi[j])
        self.e_nom_t[j] = minute

    def _capability(self, b, dt_min, cap):
        """C4's battery capability (max discharge kW, max charge kW): the corridor (I3, I3F), then the effectiveness
        gate (dev15) where C4 reads it. Never below zero: both restrict and never command."""
        if self.corridor:
            cap = self._corridor_cap(b, dt_min, cap)
        if self.gating and self.in_observe:
            cap = self._gate_cap(b, cap)
        return cap

    def _gate_cap(self, b, cap):
        minute = self.cur_minute
        j = self.bat_names.index(b.name)
        if minute is None or not self.g_on[j]:
            return cap
        lim = max(0.0, float(self.sched_now[j]), float(self.g_prev_cmd[j]) - self.g_ramp_frac * float(b.kw_rated))
        dis = min(float(cap[0]), lim)
        self.g_lim[j] = dis
        if dis < float(cap[0]) - 1e-9:
            self.g_count[b.name]["limit_binding_minutes"] += 1
        return dis, cap[1]

    def _gate_update(self, ad, t1):
        """dev15, dev16: decide which batteries are gated in the current minute, from the operating point of minute
        t1: the effectiveness test (gain at the lowest bus against the matrix) and the price test (value of
        discharging now against the plan's price of stored energy)."""
        h, J = self.h, len(self.bat_names)
        for j, n in enumerate(self.bat_names):                     # the previous minute: did a command exceed its limit?
            if np.isfinite(self.g_lim[j]) and t1 >= 0 and np.isfinite(h["p"][t1, j]) and h["p"][t1, j] > self.g_lim[j] + 1e-3:
                self.g_count[n]["exceeded_minutes"] += 1
        self.g_lim[:] = np.nan
        was, wasp = self.ge_on.copy(), self.gp_on.copy()
        self.g_on[:] = False
        self.ge_on[:] = False
        self.gp_on[:] = False
        if self.g_ramp_frac is None:
            cond = getattr(getattr(ad, "core", None), "cond", None)
            self.g_ramp_frac = float(cond.cfg.bess_ramp_frac) if cond is not None else 0.10
        if (self.plan is None or self.cur_minute < self.switch_on or self.override_now or t1 < 0
                or not (np.isfinite(h["v0"][t1]).all() and np.isfinite(h["v"][t1]).all() and np.isfinite(h["p"][t1]).all()
                        and np.isfinite(h["pv_bus"][t1]).all() and np.isfinite(h["pv_del"][t1]).all()
                        and np.isfinite(h["ev_act"][t1]) and np.isfinite(h["shed"][t1]))):
            self.g_run[:] = 0
            self.gp_run[:] = 0
            return
        p, pt = h["p"][t1], h["p_ref"][t1]
        self.g_prev_cmd[:] = p
        v_now = h["v"][t1]
        b_low = int(np.argmin(v_now))
        step = self.gate_step_kw
        dp = np.where(p + step <= self._pmax(), step, -step)
        P2 = np.repeat(p[None, :], J + 1, axis=0)
        P2[np.arange(1, J + 1), np.arange(J)] += dp
        n = J + 1
        dev = np.full(n, h["ev_unc"][t1] - h["ev_act"][t1])
        shed = np.full(n, h["shed"][t1])
        pvb = np.repeat(h["pv_bus"][t1][None, :], n, axis=0)
        wv = self._w(P2 - pt[None, :], dev, shed)
        pvd = pvb
        if self.pvcap is not None:                       # dev19: at the operating point, with the cap's withheld PV
            pvd = np.repeat(h["pv_del"][t1][None, :], n, axis=0)
            wv = wv - (pvb - pvd) @ self.Kpv.T
        if self.hv is not None:                          # dev20: and with the predicted HVAC change
            wv = wv - (self.hv.w_mid(t1) @ self.hv.Kh.T)[None, :]
        H, H0 = self._headroom(P2, pvd), self._headroom(np.repeat(pt[None, :], n, axis=0), pvb)
        V = M.predict(np.repeat(h["v0"][t1][None, :], n, axis=0), wv, H, H0,
                      self.units, self.s, self.curve)[0]
        Gall = (V[1:, :] - V[0, :][None, :]) / dp[:, None]          # (J, B): each battery's M1 gain at every bus
        rec = {"t": int(self.cur_minute), "bus": self.buses[b_low]}
        if self.gate is not None:
            g = Gall[:, b_low]
            k = self.K["K"][b_low, self.kb_cols]
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = np.where(k > 0, g / k, np.nan)
            low = (k > 0) & (g < self.gate["ratio"] * k)
            self.g_run = np.where(low, self.g_run + 1, 0)
            self.ge_on = self.g_run >= self.gate["n_on"]
            rec["ratio"] = [None if not np.isfinite(x) else round(float(x), 4) for x in ratio]
            rec["on"] = [int(x) for x in self.ge_on]
        if self.price_gate is not None:
            need = v_now < self.price_gate["v_need"]
            val = self.eta * Gall[:, need].sum(axis=1)
            if self.mu is None:
                self.gp_run[:] = 0
            else:
                lowp = (self.mu > 0.0) & (val < self.price_gate["ratio"] * self.mu)
                self.gp_run = np.where(lowp, self.gp_run + 1, 0)
                self.gp_on = self.gp_run >= self.price_gate["n_on"]
            rec["value"] = [round(float(x), 5) for x in val]
            rec["mu"] = None if self.mu is None else [round(float(x), 5) for x in self.mu]
            rec["onp"] = [int(x) for x in self.gp_on]
        for j, nm in enumerate(self.bat_names):
            if self.ge_on[j]:
                self.g_count[nm]["gated_minutes"] += 1
                if not was[j]:
                    self.g_count[nm]["closings"] += 1
            if self.gp_on[j]:
                self.g_count[nm]["price_gated_minutes"] += 1
                if not wasp[j]:
                    self.g_count[nm]["price_closings"] += 1
        self.g_on = self.ge_on | self.gp_on
        self.g_log.append(rec)

    def _corridor_cap(self, b, dt_min, cap):
        """C4's battery capability within the corridor, unless overridden."""
        minute = self.cur_minute
        if minute is None or minute < self.switch_on or self.override_now or self.plan is None:
            return cap
        j = self.bat_names.index(b.name)
        if self.e_nom_t[j] != minute:
            return cap
        en = self.e_nom[j]
        e = b.soc_pct / 100.0 * b.kwh_rated
        h = dt_min / 60.0
        lo, hi = en - self.w[j], en + self.w[j]                     # the corridor after this minute
        dis_c = max(0.0, (e - lo) * b.eta / h)
        chg_c = max(0.0, (hi - e) / (b.eta * h))
        dis, chg = min(cap[0], dis_c), min(cap[1], chg_c)
        if e < lo - 1e-6 or e > hi + 1e-6:
            self.n["corridor_outside_battery_minutes"] += 1
        if (dis < cap[0] - 1e-9 or chg < cap[1] - 1e-9) and (minute, j) not in self._bind_seen:
            self._bind_seen.add((minute, j))
            self.n["corridor_binding_battery_minutes"] += 1
        return dis, chg

    def _floors(self, dec, minute, ev, resp_mgr):
        """Interface I2: the plan's EV curtailment and load shed for the current step as floors on C4's."""
        pl = self.plan
        if pl is None or minute < self.switch_on:
            return
        cap = 100.0 * (1.0 - pl["ev_frac_now"])
        c4 = float(ev.power_limit_pct)
        if cap < c4 - 1e-9:
            ev.set_limit(cap)
            self.n["ev_floor_minutes"] += 1
            self.e_floor["ev_kwh"] += float(ev.get_uncontrolled_power(minute)) * (c4 - cap) / 100.0 / 60.0
        c4d = float(dec.resp_dr_frac)
        if pl["dr_now"] > c4d + 1e-9:
            resp_mgr.set_dr(pl["dr_now"])
            self.n["dr_floor_minutes"] += 1
            self.e_floor["dr_kwh"] += (pl["dr_now"] - c4d) * self.dr_frac * float(resp_mgr.total_base_kW()) / 60.0

    def _alone(self, dec, bess_list, bg, unit_of):
        """planner_alone (module text): C4's decision replaced by one that takes no action of its own."""
        pl = self.plan
        ev_pct = 100.0 * (1.0 - pl["ev_frac_now"]) if pl is not None else 100.0
        dr = float(pl["dr_now"]) if pl is not None else 0.0
        self.n["planner_alone_minutes"] += 1
        return dataclasses.replace(dec, bess_target_kw={unit_of[b.name]: float(bg[b.name]) for b in bess_list},
                                   ev_limit_pct=float(ev_pct), resp_dr_frac=dr, sbrc_mode=3, ent1_mode=1)

    # ------------------------------------------------------------------ battery schedule
    def _battery_step(self, b, minute, dt_min, orig_tou):
        j = self.bat_names.index(b.name)
        active = minute >= self.switch_on and self.plan is not None
        if minute < self.switch_on:
            orig_tou(b, minute, dt_min)                              # the engine's schedule, once, on the real state
            self.shadow[b.name] = {f: getattr(b, f) for f in SHADOW_FIELDS}
            self.h["p_tou"][minute, j] = b.cmd_kw
            self.h["p_ref"][minute, j] = b.cmd_kw if self.reference == "tou" else 0.0
            return
        real = {f: getattr(b, f) for f in SHADOW_FIELDS}
        sh = self.shadow.get(b.name, real)
        for f in SHADOW_FIELDS:                                      # the TOU schedule on its own state
            setattr(b, f, sh[f])
        orig_tou(b, minute, dt_min)                                   # also advances the shared signal filters once
        self.shadow[b.name] = {f: getattr(b, f) for f in SHADOW_FIELDS}
        p_tou = b.cmd_kw
        self.h["p_tou"][minute, j] = p_tou
        self.h["p_ref"][minute, j] = p_tou if self.reference == "tou" else 0.0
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
        if self.corridor and active:
            self._advance_nominal(j, b, minute, b.cmd_kw, dt_min)
        self.sched_now[j] = b.cmd_kw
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
            ps = float(getattr(self.cosim, "PV_SCALE", 1.0))
            self.pv_scale_engine = ps
            if abs(ps - self.pv_scale) > 1e-9 and not self.disabled:
                self.disabled = "the PV scale in force (%g) is not the model's (%g)" % (ps, self.pv_scale)
        by = {b.name: b for b in bess_list}
        self.cur_minute = minute
        if self.hv is not None:                                        # dev20: the twins' outputs of this minute
            self._ad = ad
            self.hv.observe(ad, minute)
        t1 = minute - 1
        if t1 >= 0:
            fv = ad.h.final_v
            if fv is not None:
                v = np.array([BASE_V * float(fv.get(b, np.nan)) for b in self.buses])
                if self.v_age > 1:                                     # telemetry age (dev17; module text)
                    self._tel.append(v)
                    v = self._tel[0] if len(self._tel) == self.v_age else v
                if self._rng is not None:                              # voltage noise, C5's own stream
                    v = v + self._rng.normal(0.0, self.v_noise_sd, size=len(v))
                self.h["v"][t1] = v
            self.h["p"][t1] = [by[n].cmd_kw for n in self.bat_names]
            self.h["ev_act"][t1] = float(ev.actual_kw)
            self.h["shed"][t1] = float(resp_mgr.total_curtailed_kW())
            self._reconstruct(t1)
        self.h["ev_unc"][minute] = float(ev.get_uncontrolled_power(minute))
        self.h["base"][minute] = float(resp_mgr.total_base_kW())
        if self.pv_last is not None:
            if self.pvcap is not None:                            # available (the engine's own) and delivered (capped)
                self.h["pv_bus"][minute] = self._pv_by_bus(self.pvcap.avail_kw)
                self.h["pv_del"][minute] = self._pv_by_bus(self.pv_last)
            else:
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
        if self.pv_lever:                                              # in force from the next minute's PV read
            caps = self.plan.get("pv_caps", {}) if self.plan is not None else {}
            self.pvcap.set_caps(caps)
            if caps:
                self.n_pv["cap_set_minutes"] += 1
        self.override_now = False
        if self.corridor and self.plan is not None and t1 >= 0 and np.isfinite(self.h["v"][t1]).all():
            v = self.h["v"][t1]
            pl = self.plan
            if (v.min() < P.V_LO + pl["blo_now"] or v.max() > P.V_HI - pl["bhi_now"]
                    or (self.pv_bus_idx and v[self.pv_bus_idx].max() > P.V_PV)):
                self.override_now = True
                self.n["override_minutes"] += 1
        if self.gating:
            self._gate_update(ad, t1)

    def _pv_columns(self, pv_k):
        """(B, P) volts per kW of net injection for the PV units (dev19). Default: each PV bus takes the measured column
        of the battery at that bus (the mean where several share it), an assumption checked by P2 (CH6_RECORD.md 3au);
        pv_k {bus: [B values in the matrix's bus order]} replaces it for the buses it names (measured PV columns)."""
        Km = np.asarray(self.K["K"], float)
        cols, src = [], {}
        pv_k = {str(b): v for b, v in (pv_k or {}).items()}
        for i in self.pv_u:
            bus = self.units[i]["bus"]
            if bus in pv_k:
                c = np.asarray(pv_k[bus], float).reshape(-1)
                if c.shape != (len(self.buses),) or not np.isfinite(c).all():
                    raise ValueError("pv_k: bus %s needs %d finite values" % (bus, len(self.buses)))
                src[bus] = "measured (pv_k)"
            else:
                js = [k for k, j in enumerate(self.jb) if self.units[j]["bus"] == bus]
                if not js:
                    raise ValueError("no battery at PV bus %s: give its column in pv_k" % bus)
                c = Km[:, [self.kb_cols[k] for k in js]].mean(axis=1)
                src[bus] = "battery column: " + ", ".join(self.bat_names[k] for k in js)
            cols.append(c)
        return np.column_stack(cols), src

    def _pv_removed(self, t):
        """kW per PV unit removed by the cap in minute t (zero, exactly, without the hook or with a cap that does not
        bind)."""
        return self.h["pv_bus"][t] - self.h["pv_del"][t]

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
        if not (np.isfinite(h["v"][t]).all() and np.isfinite(h["p"][t]).all() and np.isfinite(h["p_ref"][t]).all()
                and np.isfinite(h["pv_bus"][t]).all()):
            return
        p, pt = h["p"][t][None, :], h["p_ref"][t][None, :]
        dev = np.array([h["ev_unc"][t] - h["ev_act"][t]])
        shed = np.array([h["shed"][t]])
        w = self._w(p - pt, dev, shed)
        pvb = h["pv_bus"][t][None, :]
        pvd = pvb
        if self.pvcap is not None:                       # dev19: the cap's withheld PV is a lever like the others
            if not np.isfinite(h["pv_del"][t]).all():
                return
            pvd = h["pv_del"][t][None, :]
            w = w - (pvb - pvd) @ self.Kpv.T
        if self.hv is not None:                          # dev20: the predicted HVAC change is a lever like the others
            w = w - (self.hv.w_mid(t) @ self.hv.Kh.T)[None, :]
        H, H0 = self._headroom(p, pvd), self._headroom(pt, pvb)
        h["v0"][t] = F.reconstruct(h["v"][t][None, :], w, H, H0, self.units, self.s, self.curve)[0]
        # The feeder-head power read at minute t is the engine's pre-solve: minute t's loads and PV with the battery,
        # EV and demand-response commands of minute t - 1 (written after the controller call of t - 1). The no-action
        # import of minute t removes those commands (dev7 and earlier used minute t's own commands: a one-minute lag).
        if t >= 1 and np.isfinite(h["grid"][t]) and np.isfinite(h["p"][t - 1]).all() and np.isfinite(h["ev_act"][t - 1]) \
                and np.isfinite(h["shed"][t - 1]):
            gb, ge, gd = self.g_imp
            h["noact_imp"][t] = (h["grid"][t] + gb * float(h["p"][t - 1].sum() - pt.sum())
                                 + ge * (h["ev_unc"][t] - h["ev_act"][t - 1]) + gd * h["shed"][t - 1])
            if self.pvcap is not None:                   # dev19: minute t's pre-solve already holds minute t's cap
                rem = self._pv_removed(t)
                if np.isfinite(rem).all():
                    h["noact_imp"][t] = h["noact_imp"][t] - self.g_pv * float(rem.sum())
                else:
                    h["noact_imp"][t] = np.nan
            if self.hv is not None:                      # dev20: minute t's pre-solve holds minute t's building loads
                h["noact_imp"][t] = h["noact_imp"][t] - float(np.dot(self.hv.gi, self.hv.w_mid(t)))

    def _persist(self, x, t, k):
        """Same-day-type persistence of history x (minutes from 0) for target minutes k, issued at t."""
        r = F.ref_minutes(k, t, 0)
        out = np.full((len(k),) + x.shape[1:], np.nan)
        ok = r >= 0
        out[ok] = x[r[ok]]
        return out

    def _steps(self, t):
        k = np.arange(t, t + self.horizon_min)
        st, tail = F.steps_of(k - t)
        return k, st, tail

    def _perfect(self, k, st, tail, V0, V0_hi, ev_fc, base, pvb, imp):
        """fc_perfect: the recorded series at the target minutes k where finite; the registered forecast elsewhere."""
        R = self.perfect
        n = len(R["ev_unc"])
        kk = k[k < n]
        v = np.full((len(k), len(self.buses)), np.nan)
        v[:len(kk)] = R["v0"][kk]
        lo = np.full((int(st.max()) + 1, len(self.buses)), np.nan)
        hi = lo.copy()
        for i in np.unique(st):
            m = st == i
            if np.isfinite(v[m]).all():
                if tail[m][0]:
                    lo[i], hi[i] = v[m].min(axis=0), v[m].max(axis=0)
                else:
                    lo[i] = hi[i] = v[m].mean(axis=0)
        okv = np.isfinite(lo).all(axis=1)
        V0, V0_hi = V0.copy(), V0_hi.copy()
        V0[:, okv], V0_hi[:, okv] = lo[okv].T, hi[okv].T
        out = []
        for key, cur in (("ev_unc", ev_fc), ("base", base), ("pv_bus", pvb), ("noact_imp", imp)):
            x = np.full((len(k),) + R[key].shape[1:], np.nan)
            x[:len(kk)] = R[key][kk]
            a = np.asarray(cur, float).copy()
            for i in np.unique(st):
                m = st == i
                if np.isfinite(x[m]).all():
                    a[i] = x[m].mean(axis=0)
            out.append(a)
        return (V0, V0_hi) + tuple(out) + (int(okv.sum()),)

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
        if self.hv is not None:
            self.hv.pending = []                                      # an event starts only from this re-plan
        fc = F.forecast(h["v0"][:t], 0, t, t + self.horizon_min - 1, tau_h=self.offset_decay_h)
        if fc is None or len(fc["k"]) < self.horizon_min or not np.isfinite(fc["lo"]).all():
            rec["reason"] = "no forecast of the no-action voltage"
            self.plans.append(rec)
            self.plan = None
            return
        k, st, tail = self._steps(t)
        Ksteps = int(st.max()) + 1
        V0 = self._agg(fc["lo"], st, "min").T                      # (B, K): a 15-minute step is constant anyway
        V0_hi = self._agg(fc["hi"], st, "max").T
        p_tou = self._agg(self._persist(h["p_tou"], t, k), st).T
        p_ref = self._agg(self._persist(h["p_ref"], t, k), st).T
        ev_fc = self._agg(self._persist(h["ev_unc"], t, k), st)
        base = self._agg(self._persist(h["base"], t, k), st)
        pvb = self._agg(self._persist(h["pv_bus"], t, k), st)
        imp = self._agg(self._persist(h["noact_imp"], t, k), st)
        if self.perfect is not None:                              # fc_perfect (dev17; module text)
            V0, V0_hi, ev_fc, base, pvb, imp, rec["perfect_minutes"] = self._perfect(
                k, st, tail, V0, V0_hi, ev_fc, base, pvb, imp)
        lead_h = (k - t) / 60.0
        tod_h = (k % F.DAY) / 60.0
        li = np.clip(np.searchsorted(self.lead_e, lead_h, side="right") - 1, 0, len(self.lead_e) - 2)
        di = np.clip(np.searchsorted(self.tod_e, tod_h, side="right") - 1, 0, len(self.tod_e) - 2)
        blo = self._agg(self.blo[li, di], st, "max")
        bhi = self._agg(self.bhi[li, di], st, "max")
        blo = np.minimum(blo, self.m)
        bhi = np.minimum(bhi, P.V_HI - P.V_PV)
        if not all(np.isfinite(a).all() for a in (V0, V0_hi, p_tou, p_ref, ev_fc, base, pvb, imp)):
            rec["reason"] = "a forecast is missing (history too short)"
            self.plans.append(rec)
            self.plan = None
            return
        H0 = self._headroom(p_ref.T, pvb)
        fv_lo = M.vv_fraction(V0.T[:, [u["bus_index"] for u in self.units]], self.curve)
        fv_hi = M.vv_fraction(V0_hi.T[:, [u["bus_index"] for u in self.units]], self.curve)
        Q0, Q0_hi = (H0 * fv_lo).sum(axis=1), (H0 * fv_hi).sum(axis=1)
        dt = np.where(np.arange(Ksteps) < F.N15, STEP_MIN / 60.0, TAIL_STEP_MIN / 60.0)
        if self.planner is None:
            self._static_rec = self._static(dt)
            self.planner = P.Planner(self._static_rec)
        bats = [by[n] for n in self.bat_names]
        price = np.array([self._price(int(t + 60 * (lead_h[st == i][0]))) for i in range(Ksteps)])
        e0 = np.array([b.soc_pct / 100.0 * b.kwh_rated for b in bats])
        if self.corridor:
            cont = (self.e_nom_t == t - 1) & np.isfinite(self.e_nom)   # carried without a break to minute t - 1
            out_ = ~cont | (np.abs(e0 - self.e_nom) > self.w + 1e-6)
            rec["reanchored"] = [self.bat_names[j] for j in np.flatnonzero(out_)]
            self.n["reanchors"] += int(out_.sum())
            self.e_nom = np.where(out_, e0, self.e_nom)
            self.e_nom_t[:] = t - 1
            e0 = self.e_nom.copy()
        e0c = np.clip(e0, self.planner.emin, self.planner.emax)         # a state just past a rail is planned from it
        rec["e0_clipped_kwh"] = float(np.abs(e0c - e0).max())
        dyn = {"e0": e0c,
               "p_prev": np.array([b.cmd_kw for b in bats]), "p_tou": np.clip(p_ref, -self._pmax()[:, None], self._pmax()[:, None]),
               "V0": V0, "V0_hi": np.maximum(V0_hi, V0), "beta_lo": blo.T if blo.ndim > 1 else np.broadcast_to(blo, (len(self.buses), Ksteps)),
               "beta_hi": bhi.T if bhi.ndim > 1 else np.broadcast_to(bhi, (len(self.buses), Ksteps)), "m": self.m,
               "ev_fc": np.maximum(ev_fc, 0.0), "load_fc": np.maximum(base, 0.0)[None, :], "pnet": imp,
               "price": price, "reserve": self._tou_reserve(e0c, p_tou, dt),
               "omega": float(self.cfg.get("omega", self.cosim.TOU_PEAK_C / 100.0)), "rho": 0.0,
               "Q0": Q0, "Q0_hi": Q0_hi, "H_pv": np.maximum(H0[:, self.pv_u].T, 0.0),
               "form_abs": L.upper_form(V0_hi.T, self.curve)}
        if self.pv_lever:                                     # dev19: the forecast available PV bounds the curtailment
            dyn["pv_fc"] = np.maximum(np.asarray(pvb, float).T, 0.0)
        if self.env is not None:                                  # the tightest known 5-minute value in each step
            ki, ke = self.env.known(t, k)
            dyn["imp_env"] = self._agg(ki, st, "min")
            dyn["exp_env"] = self._agg(ke, st, "min")
            rec["imp_env_now_kw"] = float(dyn["imp_env"][0])
        if self.eve is not None:
            req, cost, info = self._evening(t, k, st, dt, imp)
            dyn["eve_req"], dyn["eve_cost"] = req, cost
            rec.update(info)
        if dyn["beta_lo"].shape != (len(self.buses), Ksteps):
            dyn["beta_lo"] = np.broadcast_to(np.asarray(blo).reshape(1, -1), (len(self.buses), Ksteps))
            dyn["beta_hi"] = np.broadcast_to(np.asarray(bhi).reshape(1, -1), (len(self.buses), Ksteps))
        if self.hedge is not None:
            lead0 = np.array([lead_h[st == i][0] for i in range(Ksteps)])
            bh = np.where(lead0 >= self.hedge["min_lead_h"] - 1e-9, np.asarray(blo, float).reshape(-1), 0.0)
            dyn["beta_hedge"] = np.broadcast_to(bh[None, :], (len(self.buses), Ksteps))
            rec["beta_hedge_max"] = float(bh.max())
        if self.hv is not None:                                   # dev20: the HVAC candidates and executed episodes
            import ch6_hvac
            th = time.perf_counter()
            hd_, info_ = self.hv.plan_inputs(self._ad, t, ch6_hvac.step_edges(dt))
            dyn.update(hd_)
            rec.update(info_)
            rec["hvac_seconds"] = time.perf_counter() - th
        t0 = time.perf_counter()
        try:
            out = self.planner.solve(dyn, time_budget=float(self.cfg.get("time_budget_s", 60.0)))
        except ValueError as e:
            rec["reason"] = "planner refused its inputs: %s" % e
            self.plans.append(rec)
            self.plan = None
            return
        rec.update({"ok": bool(out["ok"]), "seconds": time.perf_counter() - t0, "relaxed": out.get("relaxed_hard_rows"),
                    "stages": [(s_["tier"], s_["status"]) for s_ in out["stages"]], "stopped_at": out.get("stopped_at"),
                    "simultaneous_steps": out.get("simultaneous_steps"),
                    "stage_detail": [[s_["tier"], s_.get("pass"), s_["status"], s_.get("method"), s_.get("message")]
                                     for s_ in out["stages"]],                                          # dev22
                    "stage_seconds": [round(float(s_["seconds"]), 3) for s_ in out["stages"]]})
        if not out["ok"] or out.get("stopped_at"):
            self._dump_failure(t, dyn, out)
        if not out["ok"]:
            rec["reason"] = "the solve failed"
            self.plans.append(rec)
            self.plan = None
            return
        rec.update({"p_now": [float(x) for x in out["p"][:, 0]], "e_end": [float(x) for x in out["e"][:, -1]],
                    "p_ref_now_kw": float(p_ref[:, 0].sum()), "p_tou_fc_now_kw": float(p_tou[:, 0].sum()),
                    "V0_now": [float(x) for x in V0[:, 0]],
                    "v_matrix_now_min": float(np.min(out["V"][:, 0])) if out.get("V") is not None else None,
                    "V0_now_min": float(V0[:, 0].min()), "beta_lo_now": float(np.asarray(dyn["beta_lo"])[:, 0].max()),
                    "tiers": out.get("tiers"), "relaxed": bool(out.get("relaxed_hard_rows")),
                    "pnet_now_kw": float(imp[0]),
                    "imp_plan_now_kw": float(np.asarray(out["imp"])[0] - np.asarray(out["exp"])[0])
                    if out.get("imp") is not None else None})
        ev0, ld0 = float(dyn["ev_fc"][0]), float(dyn["load_fc"][0, 0])
        cev0 = float(out["cev"][0]) if np.size(out["cev"]) else 0.0
        r0 = float(np.asarray(out["r"]).reshape(-1, Ksteps)[:, 0].sum()) if np.size(out["r"]) else 0.0
        ev_frac = min(P.EV_MAX_FRAC, max(0.0, cev0 / ev0)) if ev0 > 1e-9 else 0.0
        dr_now = min(1.0, max(0.0, r0 / (self.dr_frac * ld0))) if ld0 > 1e-9 else 0.0
        rec.update({"ev_cut_now_kw": cev0, "shed_now_kw": r0, "ev_frac_now": ev_frac, "dr_now": dr_now})
        pv_caps = {}
        if self.pv_lever:                 # dev19: a cap on each PV bus whose current-step curtailment reaches min_kw
            cpv0 = np.asarray(out["cpv"], float).reshape(len(self.pv_u), Ksteps)[:, 0]
            for i, u in enumerate(self.pv_u):
                if cpv0[i] >= self.pv_min_kw:
                    pv_caps[self.units[u]["bus"]] = max(0.0, float(dyn["pv_fc"][i, 0] - cpv0[i]))
            rec.update({"pv_cut_now_kw": [float(x) for x in cpv0], "pv_fc_now_kw": [float(x) for x in dyn["pv_fc"][:, 0]],
                        "pv_caps_kw": pv_caps})
        if self.eve is not None and out.get("sev") is not None:
            rec["eve_short_max_kwh"] = float(np.max(out["sev"]))
        if self.hv is not None:
            rec.update(self.hv.take(t, out))
            rf = (out.get("hvac") or {}).get("relax_fix")              # dev22: an incomplete pass 1 writes its inputs
            if rf is not None and not rf.get("complete") and \
                    self.n.get("pass1_dumps", 0) < int(self.cfg.get("pass1_dump_max", 25)):
                self._dump_failure(t, dyn, out, kind="pass1")
        if self.traj is not None:
            self.traj.append(self._trajectory(t, dyn, out, V0, dt, H0))
        if t in self.dump_at:
            self._dump_failure(t, dyn, out, kind="plan")
        if self.price_gate is not None:
            mu = out.get("mu_e0")
            self.mu = None if mu is None else np.asarray(mu, float)
            rec["mu_e0"] = None if mu is None else [round(float(x), 6) for x in mu]
            rec["mu_check"] = out.get("mu_check")
        self.plans.append(rec)
        self.plan = {"t": int(t), "p_now": out["p"][:, 0].copy(), "ev_frac_now": ev_frac, "dr_now": dr_now,
                     "pv_caps": pv_caps,
                     "blo_now": float(np.asarray(dyn["beta_lo"])[:, 0].max()),
                     "bhi_now": float(np.asarray(dyn["beta_hi"])[:, 0].max())}


    def _trajectory(self, t, dyn, out, V0, dt, H0):
        """The whole horizon of one solved plan (dev12; see the module text). Reads the solution only."""
        def r_(x, nd):
            return np.round(np.asarray(x, float), nd).tolist()
        Ksteps = len(dt)
        V = np.asarray(out["V"], float) if out.get("V") is not None else None
        if V is not None and out.get("q_lo") is not None:
            pm = self._pmax()
            Vc = L.l2_bounds(np.asarray(V0, float).T, (V - np.asarray(V0, float)).T, H0, self.units, self.s, self.curve,
                             np.abs(np.asarray(out["p"], float)).T, self.const,
                             {n: pm[i] for i, n in enumerate(self.bat_names)})[0].T
        else:
            Vc = V
        sT = np.asarray(out["sT"], float).reshape(-1, Ksteps) if np.size(out["sT"]) else np.zeros((1, Ksteps))
        sP = np.asarray(out["sP"], float).reshape(-1, Ksteps) if np.size(out["sP"]) else np.zeros((1, Ksteps))
        rec = {"t": int(t), "p": r_(out["p"], 2), "e": r_(out["e"], 1), "cev": r_(out["cev"], 2),
               "r": r_(np.asarray(out["r"], float).reshape(-1, Ksteps).sum(axis=0) if np.size(out["r"]) else np.zeros(Ksteps), 2),
               "imp": r_(np.asarray(out["imp"], float) - np.asarray(out["exp"], float), 1),
               "V0_min": r_(np.asarray(V0, float).min(axis=0), 3),
               "Vc_min": r_(Vc.min(axis=0), 3) if Vc is not None else None,
               "Vc_bus": [int(x) for x in np.argmin(Vc, axis=0)] if Vc is not None else None,
               "sT_max": r_(sT.max(axis=0), 3), "A_T": r_((sT * dt[None, :]).sum(axis=0), 4),
               "A_P": r_((sP * dt[None, :]).sum(axis=0), 4), "price": r_(dyn["price"], 5),
               "sig": r_(out["sig"], 2), "reserve": r_(dyn["reserve"], 2)}
        if out.get("sev") is not None:
            rec["sev"] = r_(out["sev"], 2)
            rec["eve_req"] = r_(dyn.get("eve_req"), 2) if dyn.get("eve_req") is not None else None
        if self.pv_lever:
            rec["cpv"] = r_(np.asarray(out["cpv"], float).reshape(-1, Ksteps), 2)
        if out.get("sH") is not None:
            rec["A_H"] = r_((np.asarray(out["sH"], float).reshape(-1, Ksteps) * dt[None, :]).sum(axis=0), 4)
            rec["beta_hedge"] = r_(np.asarray(dyn["beta_hedge"], float)[0], 3)
        return rec

    def _evening(self, t, k, st, dt, imp_step):
        """Evening reserve rows for one re-plan (dev11). Window: weekdays (day 0 = Sun 1 Jan 2023), start_min to
        end_min, as published with the envelope; the step-down day is not known. In each window minute m the
        batteries would have to cover d_m = min(max(0, f_m - (firm - margin)), g_b sum pmax) kW of import, f being
        the forecast no-action import. For a step of the 15-minute part of the horizon that ends at minute x inside a
        window, the planner keeps sum_j e[j,k] >= sum emin + min(sum (emax - emin), sum_{m in [x, window end)} d_m /
        60 / (g_b eta)); the shortfall costs omega_factor * peak price per kWh, weighted by dt / window length so that
        a shortfall held through the whole window costs that price once. Steps in the 2-hour tail carry no row."""
        e_ = self.eve
        pl = self.planner
        gb = self.g_imp[0]
        f = self._persist(self.h["noact_imp"], t, k)
        f = np.where(np.isfinite(f), f, imp_step[st])               # a missing minute takes its step's mean
        day, tod = k // F.DAY, k % F.DAY
        dow = day % 7
        inwin = (dow >= 1) & (dow <= 5) & (tod >= e_["start_min"]) & (tod < e_["end_min"])
        dcap = gb * float(pl.pmax.sum())
        d = np.where(inwin, np.clip(f - (self.env.firm - e_["margin_kw"]), 0.0, dcap), 0.0)
        e_need = d / 60.0 / (gb * pl.eta)                           # kWh drawn from storage per minute
        K_ = len(dt)
        req, cost = np.zeros(K_), np.zeros(K_)
        span_h = (e_["end_min"] - e_["start_min"]) / 60.0
        room = float((pl.emax - pl.emin).sum())
        omega = e_["omega_factor"] * self.cosim.TOU_PEAK_C / 100.0
        for i in range(min(K_, F.N15)):
            x = int(k[st == i].max()) + 1                          # the minute at the end of step i
            dx, tx = x // F.DAY, x % F.DAY
            if not (1 <= dx % 7 <= 5 and e_["start_min"] <= tx < e_["end_min"]):
                continue
            we = dx * F.DAY + e_["end_min"]
            sel = (k >= x) & (k < we)
            req[i] = float(pl.emin.sum()) + min(room, float(e_need[sel].sum()))
            cost[i] = omega * dt[i] / span_h
        info = {"eve_rows": int((cost > 0).sum()),
                "eve_req_max_kwh": float(req.max() - pl.emin.sum()) if (cost > 0).any() else 0.0}
        return req, cost, info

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

    def _dump_failure(self, t, dyn, out, kind="fail"):
        """dev10: the inputs of a failed or stopped solve, for diagnosis after the run (cfg "fail_dir").
        dev13: kind "plan" writes a solved plan's inputs at a listed minute (cfg "dump_at") under the name _plan_t.
        B2 (3bt R4): a failure or stop also writes the exact inputs (static record and dynamic inputs, .pkl), from
        which the planner rebuilds the solver's arrays as it built them in the run (shown by diagnosis D-C, 3bl)."""
        d_ = self.cfg.get("fail_dir")
        if not d_:
            return
        try:
            arrs = {k: np.asarray(v) for k, v in dyn.items() if np.asarray(v).dtype.kind in "fiub"}
            base = os.path.join(d_, "%s_%s_t%d" % (self.cfg.get("fail_prefix", "C5"), kind, int(t)))
            np.savez_compressed(base + ".npz", **arrs)
            if kind in ("plan", "pass1", "fail"):        # dev17, gate 6 (a); B2 (3bt R4, review M6): a failure or stop too
                import pickle
                with open(base + ".pkl", "wb") as f:
                    pickle.dump({"t": int(t), "static": getattr(self, "_static_rec", None), "dyn": dict(dyn)}, f,
                                protocol=4)
            with open(base + ".json", "w") as f:
                json.dump({"t": int(t), "stages": out.get("stages"), "stopped_at": out.get("stopped_at"),
                           "scalars": {k: v for k, v in dyn.items() if not hasattr(v, "__len__")},
                           "other_keys": sorted(k for k in dyn if k not in arrs)}, f, default=str, indent=1)
            key = {"fail": "failure_dumps", "pass1": "pass1_dumps"}.get(kind, "plan_dumps")
            self.n[key] = self.n.get(key, 0) + 1
        except Exception as e:                                   # diagnosis must never stop the run
            self.n["failure_dump_errors"] = self.n.get("failure_dump_errors", 0) + 1
            print("[C5] could not write the failed solve's inputs: %s" % e)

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
        tw = self.w if self.tighten else 0.0
        st = {"dt": dt, "eta": 0.95, "pmax": pmax, "emin": (smin + E_MARGIN_PCT) / 100.0 * kwh + tw,
              "emax": (smax - E_MARGIN_PCT) / 100.0 * kwh - tw, "Kb": Km[:, self.kb_cols], "Kev": Km[:, self.i_ev],
              "Kdr": Km[:, [self.i_dr]], "Kpv": self.Kpv if self.pv_lever else np.zeros((len(self.buses), 0)),
              "pv_buses": [self.buses.index(b) for b in sorted({self.units[i]["bus"] for i in self.pv_u})],
              "voltage_rows": bool(self.cfg.get("voltage_rows", True)),
              "simultaneous": str(self.cfg.get("simultaneous", "allow")),
              "tier_order": str(self.cfg.get("tier_order", "services_first")),
              "envelope": self.env is not None, "evening_reserve": self.eve is not None,
              "hedge": self.hedge is not None, "shadow_prices": self.price_gate is not None,
              "import_gain": dict(zip(("bess", "ev", "dr"), self.g_imp))}
        if self.pv_lever:
            st["import_gain"]["pv"] = self.g_pv
        if self.hv is not None:
            st["hvac"] = self.hv.static()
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
                "curve_in_force_v": self.curve_engine, "disabled": self.disabled,
                "interface": self.interface, "counts": dict(self.n),
                "floor_energy_kwh": {k: float(v) for k, v in self.e_floor.items()},
                "planned_ev_cut_now_kwh": float(sum(p.get("ev_cut_now_kw", 0.0) for p in ok) * STEP_MIN / 60.0),
                "planned_shed_now_kwh": float(sum(p.get("shed_now_kw", 0.0) for p in ok) * STEP_MIN / 60.0),
                "plan_trajectories": self.traj is not None, "hedge": self.hedge,
                "offset_decay_h": self.offset_decay_h, "gate": self.gate, "price_gate": self.price_gate,
                "gate_ramp_frac": self.g_ramp_frac, "gate_counts": self.g_count if self.gating else None,
                "prices_missing_plans": sum(1 for p in self.plans if p.get("ok") and "mu_e0" in p and p["mu_e0"] is None),
                "horizon_min": self.horizon_min, "perfect_forecast": self.perfect is not None,
                "pv_scale": self.pv_scale, "pv_scale_engine": getattr(self, "pv_scale_engine", None),
                "replans_with_forecast": sum(1 for p in self.plans if p.get("ok") or not str(p.get("reason") or "").startswith(
                    ("no forecast", "a forecast is missing"))),
                "share_with_forecast_solved": self._share_solved(),
                "planner_alone": self.planner_alone, "k_factor": self.cfg.get("k_factor") is not None,
                "v_age_min": self.v_age, "v_noise_sd_v": self.v_noise_sd,
                "v_noise_seed": int(self.cfg.get("v_noise_seed", 2)) if self.v_noise_sd > 0 else None,
                "omega": float(self.cfg["omega"]) if "omega" in self.cfg else None,
                "hvac": None if self.hv is None else self.hv.summary(),
                "pv_cap": None if self.pvcap is None else dict(self.pvcap.summary(), lever=self.pv_lever,
                                                                 columns=self.kpv_src, import_gain_pv=self.g_pv,
                                                                 min_kw=self.pv_min_kw, counts=dict(self.n_pv)),
                "planned_pv_cut_now_kwh": float(sum(sum(p.get("pv_cut_now_kw", [])) for p in ok) * STEP_MIN / 60.0)}

    def _share_solved(self):
        """Share of the re-plans issued with a forecast (from the first one) that returned a plan."""
        nofc = ("no forecast", "a forecast is missing")
        i0 = next((i for i, p in enumerate(self.plans) if p.get("ok") or not str(p.get("reason") or "").startswith(nofc)), None)
        if i0 is None:
            return None
        rest = self.plans[i0:]
        return float(sum(1 for p in rest if p.get("ok")) / len(rest))

    def write(self, path):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for p in self.plans:
                f.write(json.dumps(p, default=float) + "\n")

    def write_hist(self, path):
        """History record (dev17): the series fc_perfect reads, by minute from 0, with the bus order."""
        np.savez_compressed(path, v0=self.h["v0"], ev_unc=self.h["ev_unc"], base=self.h["base"],
                            pv_bus=self.h["pv_bus"], noact_imp=self.h["noact_imp"], buses=np.array(self.buses))

    def write_hvac(self, path):
        """dev20: the HVAC lever's execution queries and episodes, one JSON line each (nothing without the option)."""
        if self.hv is not None:
            self.hv.write(path)

    def write_traj(self, path):
        """dev12: the plan trajectories, one line per solved plan (nothing is written when they were not kept)."""
        if self.traj is None:
            return False
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for p in self.traj:
                f.write(json.dumps(p, default=float) + "\n")
        return True

    def write_gate(self, path):
        """dev15: one line per minute in which the gate's test was made (nothing is written without the gate)."""
        if self.g_log is None:
            return False
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for p in self.g_log:
                f.write(json.dumps(p) + "\n")
        return True

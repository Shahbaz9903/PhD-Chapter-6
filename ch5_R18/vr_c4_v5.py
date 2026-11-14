"""vr_c4_v5.py - C4 and C4-OPT with version 5 of the Chapter 4 surface and a
forecast of Enterprise 1's reference demand (release R18, block V5).

What changes from C4 (vr_c4.py, unchanged and inherited):
- The surface object is F_b version 5 (fb_query_v5.py with
  Fb_Lookup_Table_v5.xlsx; the driver loads it). Version 5 answers the
  Enterprise 1 setback with the expected mean reference HVAC power over the
  window and refuses outside the season's sampled range of that quantity
  (rule R1). Its other two rules do not reach C4: R2 (band of the Enterprise
  1 estimate) because C4 applies its own band, C3Config.ent1_band_frac, as in
  every release; R3 (SBRC winter holds above 120 minutes refused) because C4
  prices SBRC at 60 minutes, and at 120 minutes only after a duration refusal.
- Every Enterprise 1 query is fed by the analog forecast of ent1_forecast.py:
  ref_mean_hvac_kW and ref_active_min_in_window over the priced window
  (60 minutes; 120 for the duration retry of R15). No query ever receives the
  live HVAC power. When there is no forecast, the lever is refused with code
  "forecast", and the refusal is logged like any other.
- While Enterprise 1 is held in setback, C3 re-queries the lever every
  minute (vr_c3.C3Controller._ent1_allowed lets an engaged lever continue).
  A fresh forecast at those minutes would describe a plant forced to the fan
  floor, not the reference. So the re-queries are fed the forecast that
  priced the engagement, for as long as the priced window lasts (60 minutes,
  or 120 when the duration retry priced it). Once the window has elapsed the
  lever is refused (code "forecast", "priced window elapsed") and C3's hold
  logic releases it. C4 (version 4, live power) instead released when the
  live power reached the fan floor and the idle screen refused.
Nothing else changes: candidates, gates, costs, allocation (greedy or MILP),
hold limits, the delivery check and the commands are C4's.

Observation record. decide() records, before anything else, the observation
of this minute: Enterprise 1 HVAC power and zone temperature (obs), season,
weekend, and whether Enterprise 1 was held in its setback mode by the
previous decision (the mode in force when the twin produced this
observation). The forecaster excludes these minutes, and the recovery after
them, from its library.
"""
from __future__ import annotations

import csv
import dataclasses
from pathlib import Path

import numpy as np

from vr_c3 import ENT1_BASELINE_MODE, ENT1_SHED_MODE
from vr_c4 import C4Controller
from ent1_forecast import AnalogReferenceForecast, Forecast, ForecastConfig


class C4RefController(C4Controller):
    """C4 (or C4-OPT, by c4cfg.optimal) with forecast-fed Enterprise 1 queries."""

    def __init__(self, c3cfg, c4cfg, fe_cfg, cond_cfg, surface, k_matrix: dict,
                 fc_cfg: ForecastConfig = ForecastConfig()):
        super().__init__(c3cfg, c4cfg, fe_cfg, cond_cfg, surface, k_matrix)
        if type(surface).__module__.split(".")[-1] != "fb_query_v5":
            raise ValueError("C4RefController needs the version-5 surface (fb_query_v5.FbSurface)")
        self.fc = AnalogReferenceForecast(fc_cfg)
        self._minute = None
        self._live_kw = float("nan")
        self._fed = None                 # (D, Forecast) of the last forecast fed to an answered query path
        self._eng = None                 # (engagement minute, D, Forecast) while Enterprise 1 is held
        self.fc_rows: list = []
        self.engagements: list = []
        self.n_fc_queries = 0
        self.n_fc_unavailable = 0

    # ------------------------------------------------------------ record
    def decide(self, v_meas, minute, obs, curt_by_bus=None, bess_energy_kwh=None):
        engaged = self._ent1_mode != ENT1_BASELINE_MODE
        self.fc.observe(minute, obs.ent1_hvac_kw, obs.ent1_zone_C, obs.season, obs.weekend, engaged)
        self._minute = int(minute)
        self._live_kw = float(obs.ent1_hvac_kw)
        self._fed = None
        dec = super().decide(v_meas, minute, obs, curt_by_bus, bess_energy_kwh)
        now = self._ent1_mode != ENT1_BASELINE_MODE
        if now and not engaged:                       # engaged at this decision
            if self._fed is not None:
                D, f = self._fed
                self._eng = (int(minute), int(D), f)
                self.engagements.append({"minute": int(minute), "duration_min": int(D),
                                         "ref_mean_hvac_kw": f.ref_mean_hvac_kW})
            else:                                      # cannot happen: no answered forecast, no candidate
                self._eng = None
        elif not now:
            if engaged and self._eng is not None:
                self.engagements[-1]["released_minute"] = int(minute)
            self._eng = None
        return dec

    # -------------------------------------------------------- candidates
    def _ent1_gates(self, d, fe, obs, minute) -> bool:
        """C3's Enterprise 1 gate (vr_c3.C3Controller._candidates), read only."""
        c = self.cfg
        sustained = fe.uv_sustained if d > 0 else fe.ov_sustained
        gates = c.enable_hvac and self._occupied(minute) and sustained
        season_ok = obs.season in ("summer", "winter")
        return bool(gates and season_ok and d > 0 and obs.ent1_zone_C is not None
                    and "ent1_hvac" not in self._excluded
                    and obs.ent1_zone_C < c.t_comfort_hi and self._ent1_allowed(minute))

    def _log_fc(self, minute, D, f, used, held=False):
        self.fc_rows.append({"minute": int(minute), "duration_min": int(D), "available": int(f.available),
                             "ref_mean_hvac_kw": f.ref_mean_hvac_kW, "ref_active_min": f.ref_active_min,
                             "n_library": f.n_library, "spread_kw": f.spread_kW,
                             "kth_distance": f.kth_distance, "live_hvac_kw": self._live_kw,
                             "used": int(used), "held": int(held), "reason": f.reason})

    def _forecast_for(self, minute, D):
        """(Forecast, held). While engaged within the priced window: the
        forecast that priced the engagement (held = True); after it: none."""
        if self._eng is not None and self._ent1_mode != ENT1_BASELINE_MODE:
            e, De, fe_ = self._eng
            if minute - e < De:
                return fe_, True
            return Forecast(False, int(D), reason=f"priced window of {De} min elapsed"), True
        return self.fc.forecast(minute, int(D)), False

    def _candidates(self, d, fe, obs, minute):
        if not self._ent1_gates(d, fe, obs, minute):
            # C3 would not query Enterprise 1; make sure no query can happen
            hidden = dataclasses.replace(obs, ent1_zone_C=None)
            return super()._candidates(d, fe, hidden, minute)
        self.n_fc_queries += 1
        D = int(self.cfg.thermal_price_duration_min)
        f, held = self._forecast_for(minute, D)
        if not f.available:
            self.n_fc_unavailable += 1
            self._log_fc(minute, D, f, False, held)
            hidden = dataclasses.replace(obs, ent1_zone_C=None)
            cands, refusals = super()._candidates(d, fe, hidden, minute)
            refusals.append({"lever": "ent1_hvac", "mode": ENT1_SHED_MODE,
                             "reason": f"no reference-demand forecast: {f.reason}", "code": "forecast",
                             "price_dur": self.cfg.thermal_price_duration_min, "fb_dependable_kw": 0.0})
            return cands, refusals
        self._log_fc(minute, D, f, True, held)
        self._fed = (D, f)
        fed = dataclasses.replace(obs, ent1_hvac_kw=f.ref_mean_hvac_kW, ent1_active_min_30=f.ref_active_min)
        return super()._candidates(d, fe, fed, minute)

    def _ent1_retry(self, obs, cands, refusals):
        """C4's duration retry (R15) with the forecast for the retry window."""
        if not any(rf.get("lever") == "ent1_hvac" and "not sampled" in str(rf.get("reason", ""))
                   for rf in refusals):
            return
        D = int(self.cfg.thermal_price_duration_alt_min)
        f, held = self._forecast_for(self._minute, D)
        if not f.available:
            self._log_fc(self._minute, D, f, False, held)
            for i, rf in enumerate(refusals):
                if rf.get("lever") == "ent1_hvac" and "not sampled" in str(rf.get("reason", "")):
                    refusals[i] = dict(rf, reason=f"{rf['reason']}; retried at {D} min: no reference-demand "
                                                  f"forecast: {f.reason}", price_dur=D)
                    break
            return
        self._log_fc(self._minute, D, f, True, held)
        self._fed = (D, f)
        fed = dataclasses.replace(obs, ent1_hvac_kw=f.ref_mean_hvac_kW, ent1_active_min_30=f.ref_active_min)
        super()._ent1_retry(fed, cands, refusals)

    # ------------------------------------------------------------ record
    def fc_summary(self) -> dict:
        rows = self.fc_rows
        used = [r for r in rows if r["used"] and not r["held"]]
        return {"config": self.fc.config(), "gated_minutes": self.n_fc_queries,
                "forecast_unavailable_minutes": self.n_fc_unavailable,
                "forecasts_logged": len(rows), "fresh_forecasts_used": len(used),
                "held_minutes": sum(1 for r in rows if r["held"]),
                "engagements": self.engagements,
                "median_ref_mean_hvac_kw": (float(np.median([r["ref_mean_hvac_kw"] for r in used]))
                                            if used else None)}

    def write_fc_log(self, path):
        cols = ["minute", "duration_min", "available", "ref_mean_hvac_kw", "ref_active_min", "n_library",
                "spread_kw", "kth_distance", "live_hvac_kw", "used", "held", "reason"]
        with open(Path(path), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in self.fc_rows:
                w.writerow(r)

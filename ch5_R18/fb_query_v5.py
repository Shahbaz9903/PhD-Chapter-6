"""fb_query_v5.py - Query engine for the Chapter 4 flexibility surface F_b,
version 5.

Version 5 = version 4 (fb_query.py of the Chapter 5 releases, unchanged
below except where marked [V5]) plus three query revisions derived in
derive_fb_v5.py and documented in Chapter 4, Section 4.5.4 and in the
Query_v5 sheet of Fb_Lookup_Table_v5.xlsx:
  [V5-R1] Enterprise 1 input and envelope: the query takes the EXPECTED MEAN
          REFERENCE HVAC POWER OVER THE WINDOW (the quantity Ch.4 S4.4.1
          conditions the response on), not the live HVAC power at the decision
          minute that version 4 was called with; it refuses outside the
          season's sampled range of that quantity.
  [V5-R2] Enterprise 1 band: a fixed fraction of the estimate (the RMS of the
          relative leave-one-out errors of the Chapter 4 events), replacing
          the residual sd of version 4's implementation.
  [V5-R3] Modulating building, winter: durations above 120 minutes refused.
The caller must supply a forecast of the reference demand; its error is not
in the band. posthoc_fv_reference.py documents the prospective evidence.
Every other rule, constant and point estimate is version 4's. The data rows
of the version-5 workbook are identical to version 4's.

Version-4 header follows.

Implements, exactly, the query procedure and refusal rule of Chapter 4
Section 4.5.2 (Figure 4.43) and the accuracy bands of Section 4.5.3, against
the workbook Fb_Lookup_Table_v4__1_.xlsx. Version note (workbook README):
"No version-3 measurement changed. Every v3 row is identical in v4", and the
15 tier-4 responsive-load rows added in v4 carry lever == 'resp_dr', so every
thermal and storage pool drawn here is identical to the frozen v3 basis.

Provenance of every rule and constant
-------------------------------------
[A43]   Ch.4 Fig. 4.43 caption: filter on lever, unit, season, mode; restrict
        to rows with zone temperature within 0.5 K of target; refuse if fewer
        than 2 rows remain or the reference plant would be idle; interpolate
        unmeasured durations linearly inside the matched pool only; never
        extrapolate beyond the sampled envelope.
[B453]  Ch.4 S4.5.3 bands: SBRC sheds <= 21.8 C -> residual sd of the mode
        (0.63..2.69 kW, Zone_Model sheet); > 21.8 C -> at least 60 %% of the
        estimate; mode 6 -> 60 %% everywhere; Ent1 -> duty-conditioned
        magnitude, depth not differentiated; storage -> 2 %%.
[T411]  Ch.4 Table 4.11: own-bus dV/dP computed from the surface alone
        (held-out rows excluded), direction-resolved.
[T412]  Ch.4 Table 4.12: measured cross-bus terms for the MikeCodd/Central
        pair at +50 kW (the only cross terms measured by single probes).
[X13]   Ch.4 S4.4.2: "the median cross-bus term is 1.3 per cent of the
        own-bus response" - used ONLY as a flagged fallback when no measured
        cross term exists. Every use is marked cross_estimated=True.
[SCRN]  Ch.4 S4.3.4/Fig. 4.4: an Enterprise 1 window qualifies only on at
        least 30 plant-minutes of reference activity; the modulating
        building needs no screen. Fan floor 3.265 kW (S4.2, S4.7).
[T47]   Ch.4 Table 4.7: weekends are NOT unavailable as such - Saturday
        morning retains a measurable resource, Saturday afternoon does not.
        Availability is therefore decided by reference plant activity,
        never by day type.
[E1R]   Measured on F_b_Core (this module, ent1_residual_model): the live-
        state rule -(ref HVAC - 3.265) is biased (under-delivery ~10.3 kW
        at 60 min) with residual sd ~4.7 kW; replaces an earlier unsourced
        band of 100 %% of the magnitude, which zeroed dependable capacity.
[ENV]   Ch.4 S4.4 envelope: summer thermal start hours sampled at 10:00,
        13:00, 14:00; zone/outdoor ranges as stated; refusal outside the
        pool is the operative guard (the pool filter enforces the envelope).

Units: dP in kW (negative = shed / demand reduction, matching F_b_Core
dP_mean_kW); voltages in pu on the model's 250 V line-to-neutral base;
dV/dP coefficients internally in pu/kW.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pandas as pd

# ----------------------------------------------------------------- constants
ZONE_MATCH_K = 0.5           # [A43] half-kelvin state match
MIN_POOL = 2                 # [A43] refuse below two rows
CYCLING_THRESHOLD_C = 21.8   # [B453]
WIDE_BAND_FRAC = 0.60        # [B453]
STORAGE_BAND_FRAC = 0.02     # [B453]
ENT1_FAN_FLOOR_KW = 3.265    # [SCRN]
ENT1_MIN_REF_ACTIVE_MIN = 30  # [SCRN]
SBRC_IDLE_FLOOR_KW = 1.0     # [S4.7, T47] SBRC plant-off floors measured at
                             # 0.004..0.906 kW (S4.7 stall screen); Table 4.7
                             # Saturday-afternoon windows average 0.91 kW
                             # (no_resource 8/8) vs Saturday morning 4.45 kW
                             # (resource present 5/5). 1.0 kW sits just above
                             # the highest documented off-floor. NOTE: chosen
                             # with the tier-5 weekend row (0.905 kW) visible,
                             # so that row's refusal is not independent
                             # evidence for this threshold.
CROSS_DEFAULT_FRAC = 0.013   # [X13] flagged fallback only

# [V5] version-5 query revisions (derive_fb_v5.py; Query_v5 sheet; Ch.4 S4.5.4)
FB_VERSION = 5
ENT1_ENVELOPE_KW = {"summer": (38.943, 67.495),   # [V5-R1] min/max mean reference HVAC
                    "winter": (102.99, 125.58)}    # power of the qualified weekday events
ENT1_BAND_FRAC = 0.0647      # [V5-R2] RMS relative leave-one-out error, 8 Chapter 4 events
SBRC_WINTER_MAX_DURATION_MIN = 120.0   # [V5-R3]

# [T412] measured cross-bus terms, pu per kW, from the +50 kW single probes.
# Key: (unit, observed_bus) -> pu/kW.  1.3890e-5 pu / 50 kW etc.
CROSS_BUS_PU_PER_KW = {
    ("MikeCodd", "13"): 1.3890e-5 / 50.0,
    ("Central", "12"): 1.3780e-5 / 50.0,
}


@dataclass
class QueryResult:
    """What the surface returns for one lever query."""
    refused: bool
    reason: str = ""                 # refusal reason, or "" when answered
    dP_kW: Optional[float] = None    # predicted mean response (sign as F_b)
    band_kW: Optional[float] = None  # +/- band on dP_kW
    dV_pu: Optional[float] = None    # predicted own-bus voltage change
    band_dV_pu: Optional[float] = None
    pool_n: int = 0
    pool_durations: tuple = ()
    interpolated: bool = False
    payback_r: Optional[float] = None
    onset_min: Optional[float] = None
    notes: str = ""
    code: str = ""                   # refusal class (R2): idle | pool | duration | weekend


@dataclass
class FbSurface:
    core: pd.DataFrame
    full_map: pd.DataFrame
    zone_model: pd.DataFrame          # mode -> residual sd, fit a, b
    cost: pd.DataFrame                # lever x season payback stats
    workbook_sha256: str
    path: str

    # ------------------------------------------------------------ loading
    @classmethod
    def load(cls, xlsx_path: str | Path) -> "FbSurface":
        xlsx_path = Path(xlsx_path)
        raw = xlsx_path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        core = pd.read_excel(xlsx_path, sheet_name="F_b_Core", header=3)
        full_map = pd.read_excel(xlsx_path, sheet_name="Full_Map", header=3)
        zm = pd.read_excel(xlsx_path, sheet_name="Zone_Model", header=None)
        # Zone_Model: header row is the one starting with 'Mode'
        hdr = zm.index[zm[0].astype(str).str.strip() == "Mode"][0]
        zone_model = zm.iloc[hdr + 1:hdr + 6, 0:6].copy()
        zone_model.columns = ["mode", "a_kW", "b_kW_per_K", "r_zone",
                              "r_T_out", "resid_sd_kW"]
        zone_model = zone_model.apply(pd.to_numeric, errors="coerce")
        zone_model = zone_model.dropna(subset=["mode"]).set_index(
            zone_model["mode"].astype(int))
        cost = pd.read_excel(xlsx_path, sheet_name="Cost_of_Service",
                             header=None)
        return cls(core=core, full_map=full_map, zone_model=zone_model,
                   cost=cost, workbook_sha256=sha, path=str(xlsx_path))

    # ----------------------------------------------------- thermal queries
    def query_sbrc(self, season: str, mode: int, duration_min: float,
                   zone_C: float, ref_plant_active: bool = True,
                   ref_mean_hvac_kW: Optional[float] = None,
                   allow_extrapolation: bool = False) -> QueryResult:
        """SBRC setpoint-mode query per [A43]/[B453].

        `ref_plant_active`: caller-supplied statement that the (reference)
        plant is running in the window. The modulating building needs no
        30-minute screen [SCRN]; a fully idle plant still refuses [A43].
        """
        reasons = []
        if not ref_plant_active:
            reasons.append("no_resource: reference plant idle")
        if ref_mean_hvac_kW is not None and ref_mean_hvac_kW <= SBRC_IDLE_FLOOR_KW:
            reasons.append("no_resource: reference plant at idle floor "
                           f"({ref_mean_hvac_kW:.3f} kW <= "
                           f"{SBRC_IDLE_FLOOR_KW} kW)")
        if reasons:                      # day type is deliberately NOT a
            return QueryResult(True, "; ".join(reasons), code="idle")  # criterion [T47]
        if season == "winter" and duration_min > SBRC_WINTER_MAX_DURATION_MIN:     # [V5-R3]
            return QueryResult(True, f"winter duration {duration_min:g} min above "
                               f"{SBRC_WINTER_MAX_DURATION_MIN:g} min not offered (F_b v5, R3)",
                               code="duration")
        pool = self.core[(self.core.lever == "sbrc_mode")
                         & (self.core.season == season)
                         & (self.core["mode"] == mode)
                         & ((self.core.zone_SBRC_C - zone_C).abs()
                            <= ZONE_MATCH_K)]
        extrap = ""
        if len(pool) < MIN_POOL:
            if not allow_extrapolation:
                return QueryResult(True,
                                   f"pool<{MIN_POOL}: {len(pool)} rows within "
                                   f"{ZONE_MATCH_K} K of {zone_C:.2f} C", code="pool")
            # C3c ablation only: nearest rows regardless of the state window
            base = self.core[(self.core.lever == "sbrc_mode")
                             & (self.core.season == season)
                             & (self.core["mode"] == mode)]
            if len(base) < MIN_POOL:
                return QueryResult(True, "no rows for this mode/season at all", code="pool")
            pool = base.iloc[(base.zone_SBRC_C - zone_C).abs().argsort()[:MIN_POOL]]
            extrap = "zone-extrapolated; "
        durations = sorted(pool.duration_min.dropna().unique())
        est, interp = self._duration_estimate(pool, duration_min, durations)
        if est is None:
            if not allow_extrapolation:
                return QueryResult(True,
                                   "duration outside matched pool "
                                   f"{[int(d) for d in durations]}; extrapolation not offered",
                                   code="duration")
            nearest = min(durations, key=lambda d: abs(d - duration_min))
            est = pool[pool.duration_min == nearest].dP_mean_kW.mean()
            extrap += f"duration-extrapolated from {nearest} min; "
        band = float(self.zone_model.loc[int(mode), "resid_sd_kW"])  # [B453]
        if zone_C > CYCLING_THRESHOLD_C or int(mode) == 6:           # [B453]
            band = max(band, WIDE_BAND_FRAC * abs(est))
        payback = float(pool.payback_r.median()) if pool.payback_r.notna().any() else None
        onset = float(pool.onset_min.median()) if pool.onset_min.notna().any() else None
        return QueryResult(False, dP_kW=float(est), band_kW=float(band),
                           pool_n=len(pool),
                           pool_durations=tuple(durations),
                           interpolated=interp, payback_r=payback,
                           onset_min=onset, notes=extrap)

    def mode_median_dependable(self, season: str, mode: int,
                               duration_min: float) -> float:
        """State-independent dependable magnitude of an SBRC mode, used ONLY
        to test a REFUSED lever against the 0.1 V floor before any fallback
        (decision A, 2 Oct 2026): |median dP over all summer/winter rows of
        the mode at that duration| minus the mode's residual sd, floored at
        zero. It is never used to size a dispatch."""
        rows = self.core[(self.core.lever == "sbrc_mode")
                         & (self.core.season == season)
                         & (self.core["mode"] == mode)
                         & (self.core.duration_min == duration_min)]
        if len(rows) == 0:
            rows = self.core[(self.core.lever == "sbrc_mode")
                             & (self.core.season == season)
                             & (self.core["mode"] == mode)]
        if len(rows) == 0 or int(mode) not in self.zone_model.index:
            return 0.0
        med = abs(float(rows.dP_mean_kW.median()))
        return max(0.0, med - float(self.zone_model.loc[int(mode), "resid_sd_kW"]))

    @staticmethod
    def _duration_estimate(pool: pd.DataFrame, duration_min: float,
                           durations: list) -> tuple[Optional[float], bool]:
        """Mean at a measured duration, or linear interpolation strictly
        inside the matched pool [A43]. No extrapolation."""
        if duration_min in durations:
            return pool[pool.duration_min == duration_min].dP_mean_kW.mean(), False
        below = [d for d in durations if d < duration_min]
        above = [d for d in durations if d > duration_min]
        if not below or not above:
            return None, False
        d0, d1 = max(below), min(above)
        y0 = pool[pool.duration_min == d0].dP_mean_kW.mean()
        y1 = pool[pool.duration_min == d1].dP_mean_kW.mean()
        w = (duration_min - d0) / (d1 - d0)
        return (1 - w) * y0 + w * y1, True

    def ent1_residual_model(self, season: str) -> tuple[dict, float]:
        """Measured error model of the live-state suppression rule [E1R].

        For each qualified, non-weekend Ent1 row: predicted suppression is
        -(ref mean HVAC - fan floor); residual = measured - predicted.
        Rows identical across depths (the Ch.4 depth-independence finding)
        are de-duplicated so one event is not counted twice.
        Returns ({duration_min: mean residual kW}, residual sd kW)."""
        e = self.core[(self.core.lever == "ent1_mode")
                      & (self.core.season == season)
                      & ~self.core.qa_flags.astype(str).str.contains(
                          "weekend", na=False)].copy()
        e["ref_kw"] = e.ref_HVAC_kWh / (e.duration_min / 60.0)
        e["pred"] = -(e.ref_kw - ENT1_FAN_FLOOR_KW).clip(lower=0.0)
        e["resid"] = e.dP_mean_kW - e.pred
        e = e.drop_duplicates(subset=["duration_min", "ref_kw", "dP_mean_kW"])
        bias = e.groupby("duration_min").resid.mean().to_dict()
        sd = float(e.resid.std()) if len(e) > 1 else float("nan")
        return bias, sd

    def query_ent1(self, season: str, ref_mean_hvac_kW: float,
                   ref_active_min_in_window: float,
                   duration_min: float = 60.0,
                   weekend: bool = False) -> QueryResult:
        """Enterprise 1 setback per [A43]/[B453]/[SCRN]/[E1R] and [V5-R1, R2].

        ref_mean_hvac_kW is the EXPECTED MEAN REFERENCE HVAC POWER OVER THE
        WINDOW [V5-R1]. Version 4's callers passed the live HVAC power at the
        decision minute; the prospective test showed that stand-in fails when
        the reference plant is about to stage down.
        Point estimate: the released reference demand above the fan floor,
        bias-corrected by the measured mean residual at the priced
        duration, offered only inside the sampled range of the input [V5-R1];
        band: ENT1_BAND_FRAC of the estimate [V5-R2] (version 4 used the
        residual sd). Depth is not differentiated
        (Ch.4 S4.5.3). Weekend refusal here is an ENVELOPE statement (no
        weekday-qualified Ent1 weekend events), not a day-type availability
        rule; the SBRC query deliberately has no such clause [T47].
        """
        reasons = []
        if ref_active_min_in_window < ENT1_MIN_REF_ACTIVE_MIN:
            reasons.append("no_resource: reference plant idle "
                           f"({ref_active_min_in_window:.0f} < "
                           f"{ENT1_MIN_REF_ACTIVE_MIN} plant-min)")
        if weekend:
            reasons.append("weekend: outside the sampled Ent1 envelope")
        lo, hi = ENT1_ENVELOPE_KW[season]                                          # [V5-R1]
        if not (lo <= ref_mean_hvac_kW <= hi):
            reasons.append(f"envelope: reference demand {ref_mean_hvac_kW:.1f} kW outside the sampled "
                           f"range {lo:.1f} to {hi:.1f} kW (F_b v5, R1)")
        bias, sd = self.ent1_residual_model(season)
        if duration_min not in bias:
            reasons.append(f"duration {duration_min} min not sampled for "
                           f"Ent1 ({sorted(bias)}); extrapolation not offered")
        if reasons:
            return QueryResult(True, "; ".join(reasons),
                               code="envelope" if len(reasons) == 1 and reasons[0].startswith("envelope") else "")
        raw = -(max(ref_mean_hvac_kW - ENT1_FAN_FLOOR_KW, 0.0))
        point = min(0.0, raw + bias[duration_min])
        pool = self.core[(self.core.lever == "ent1_mode")
                         & (self.core.season == season)]
        return QueryResult(False, dP_kW=point, band_kW=ENT1_BAND_FRAC * abs(point),   # [V5-R2]
                           pool_n=len(pool),
                           payback_r=float(pool.payback_r.median()),
                           onset_min=float(pool.onset_min.median()),
                           notes=(f"released reference demand {raw:+.2f} kW, "
                                  f"bias {bias[duration_min]:+.2f} kW at "
                                  f"{duration_min:.0f} min, band = {ENT1_BAND_FRAC:g} x estimate (v5)"))

    # ----------------------------------------------------- storage queries
    def storage_pool(self, unit: str, season: str, direction: int
                     ) -> pd.DataFrame:
        """Direction-resolved probe pool for one unit [T411].
        direction: +1 = injection/discharge probes (pulse_kW > 0),
                   -1 = draw/charge probes (pulse_kW < 0)."""
        c = self.core
        pool = c[(c.lever == "bess_pulse") & (c.season == season)
                 & (c.unit == unit)]
        if direction > 0:
            pool = pool[pool.pulse_kW > 0]
        else:
            pool = pool[pool.pulse_kW < 0]
        return pool

    def query_storage_dV(self, unit: str, season: str, pulse_kW: float
                         ) -> QueryResult:
        """Own-bus voltage prediction for a commanded pulse.

        Estimate = mean over the direction-matched pool of
        (dV_own_bus_pu / pulse_kW_row) x pulse_kW_requested, i.e. linear
        scaling of the measured probe response - exactly the basis of the
        registered tier-5 electrical predictions (Ch.4 Table 4.16).
        Band = 2 %% [B453].
        """
        direction = 1 if pulse_kW >= 0 else -1
        pool = self.storage_pool(unit, season, direction)
        if len(pool) < 1:
            # single-direction storage pools may hold one row; the two-row
            # refusal of [A43] governs *state-matched thermal* pools, while
            # storage carries its own 2 % band from directional symmetry.
            # Still refuse on an empty pool.
            return QueryResult(True, f"no {unit} {season} probes in "
                                     f"direction {direction:+d}")
        k = (pool.dV_own_bus_pu / pool.pulse_kW).mean()   # pu per kW
        dv = float(k * pulse_kW)
        return QueryResult(False, dV_pu=dv,
                           band_dV_pu=abs(dv) * STORAGE_BAND_FRAC,
                           dP_kW=float(pulse_kW),
                           band_kW=abs(pulse_kW) * STORAGE_BAND_FRAC,
                           pool_n=len(pool))

    # -------------------------------------------------- portfolio assembly
    def portfolio_dV(self, components: list[tuple[str, float]], season: str,
                     observe_bus: str) -> tuple[float, bool]:
        """Predicted voltage change at `observe_bus` for simultaneous unit
        pulses, by superposition of own-bus and cross-bus terms [A43 last
        clause, T412]. Returns (dV_pu, any_cross_estimated).

        components: list of (unit, pulse_kW).
        """
        unit_bus = {"SBRC": "17", "MikeCodd": "12", "SciSpace": "12",
                    "iAccel": "11", "AIIM": "10", "Central": "13",
                    "Ent1": "14"}
        total, estimated = 0.0, False
        for unit, p in components:
            own_bus = unit_bus[unit]
            if own_bus == observe_bus:
                r = self.query_storage_dV(unit, season, p)
                if r.refused:
                    raise ValueError(f"portfolio component refused: {r.reason}")
                total += r.dV_pu
            elif (unit, observe_bus) in CROSS_BUS_PU_PER_KW:
                total += CROSS_BUS_PU_PER_KW[(unit, observe_bus)] * p  # [T412]
            else:
                r = self.query_storage_dV(unit, season, p)
                if r.refused:
                    raise ValueError(f"portfolio component refused: {r.reason}")
                total += CROSS_DEFAULT_FRAC * r.dV_pu                  # [X13]
                estimated = True
        return total, estimated

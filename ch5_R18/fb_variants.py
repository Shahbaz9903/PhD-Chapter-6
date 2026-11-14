"""fb_variants.py - Two altered versions of the Chapter 4 flexibility surface,
used ONLY by the R17 ablations of block FS (what each part of F_b contributes
to the G2B controller). fb_query.py itself is unchanged; both classes wrap a
loaded FbSurface and answer the same three calls the controllers make
(query_sbrc, query_ent1, mode_median_dependable).

StateBlindSurface (kinds C4xN, C4OPTxN): the surface without its state
conditioning, i.e. a static flexibility table indexed by lever, season, mode
and duration only. Compared with F_b (fb_query.FbSurface):
  SBRC  - no zone-temperature match: the pool is every row of the season and
          mode; the estimate is F_b's own estimator over that pool (mean at
          the duration, linear interpolation strictly inside the sampled
          durations, no extrapolation);
        - no idle refusal: the plant state is not read;
        - band: the mode's residual sd, widened to 60 % of the estimate for
          mode 6 only (F_b also widens above 21.8 C, a state condition,
          which is dropped);
        - refusals kept: no rows for the season and mode; duration outside
          the sampled durations (an envelope, not a state).
  Ent1  - the estimate is the mean measured response of the season's
          qualified (non-weekend) rows at the duration, de-duplicated across
          depths exactly as fb_query.ent1_residual_model does; the live HVAC
          power and the 30-minute activity screen are not read;
        - band: the sd of those rows' responses about their duration means,
          pooled over the season's durations (the analogue of F_b's
          residual sd). The controllers do not use it: they band Ent1 at
          C3Config.ent1_band_frac of the magnitude in every kind;
        - refusals kept: weekend (an envelope statement in F_b) and an
          unsampled duration (the reason contains "not sampled", so C4's
          120-minute retry behaves as with F_b).
  Payback and onset: medians over the same pool.

PermissiveSurface (kinds C4xR, C4OPTxR): F_b without its refusal rule. Every
answer is F_b's own estimate at the state the controller observes; where F_b
would refuse, it answers instead:
  SBRC  - idle plant: answered as if active (the estimate does not depend on
          the HVAC power, so this is F_b's state-matched estimate);
        - pool below two rows or duration outside the pool: F_b's own
          extrapolation branch (allow_extrapolation=True; the C3c rule);
  Ent1  - activity screen and weekend: not applied;
        - unsampled duration: the bias of the nearest sampled duration.
  A query with no rows at all for the season and mode is still refused.

Neither class changes the electrical (storage) calls; the controllers do not
query them.
"""
from __future__ import annotations

from dataclasses import dataclass

from fb_query import (QueryResult, ENT1_MIN_REF_ACTIVE_MIN, WIDE_BAND_FRAC,
                      MIN_POOL)


@dataclass
class _Wrapped:
    base: object                         # a loaded fb_query.FbSurface

    @property
    def core(self):
        return self.base.core

    @property
    def zone_model(self):
        return self.base.zone_model

    @property
    def workbook_sha256(self):
        return self.base.workbook_sha256

    @property
    def path(self):
        return self.base.path

    def mode_median_dependable(self, season, mode, duration_min):
        return self.base.mode_median_dependable(season, mode, duration_min)


class StateBlindSurface(_Wrapped):
    variant = "state_blind"

    def query_sbrc(self, season, mode, duration_min, zone_C, ref_plant_active=True,
                   ref_mean_hvac_kW=None, allow_extrapolation=False) -> QueryResult:
        c = self.core
        pool = c[(c.lever == "sbrc_mode") & (c.season == season) & (c["mode"] == mode)]
        if len(pool) < MIN_POOL:
            return QueryResult(True, f"state-blind: {len(pool)} rows for {season} mode {mode}",
                               code="pool")
        durations = sorted(pool.duration_min.dropna().unique())
        est, interp = self.base._duration_estimate(pool, duration_min, durations)
        if est is None:
            return QueryResult(True, "duration outside sampled durations "
                                     f"{[int(d) for d in durations]}; extrapolation not offered",
                               code="duration")
        band = float(self.zone_model.loc[int(mode), "resid_sd_kW"])
        if int(mode) == 6:
            band = max(band, WIDE_BAND_FRAC * abs(est))
        payback = float(pool.payback_r.median()) if pool.payback_r.notna().any() else None
        onset = float(pool.onset_min.median()) if pool.onset_min.notna().any() else None
        return QueryResult(False, dP_kW=float(est), band_kW=float(band), pool_n=len(pool),
                           pool_durations=tuple(durations), interpolated=interp,
                           payback_r=payback, onset_min=onset,
                           notes="state-blind: no zone match, no idle test")

    def ent1_rows(self, season):
        """The qualified non-weekend Ent1 rows of a season, de-duplicated
        across depths as in fb_query.ent1_residual_model."""
        c = self.core
        e = c[(c.lever == "ent1_mode") & (c.season == season)
              & ~c.qa_flags.astype(str).str.contains("weekend", na=False)].copy()
        e["ref_kw"] = e.ref_HVAC_kWh / (e.duration_min / 60.0)
        return e.drop_duplicates(subset=["duration_min", "ref_kw", "dP_mean_kW"])

    def query_ent1(self, season, live_hvac_kW, ref_active_min_in_window,
                   duration_min=60.0, weekend=False) -> QueryResult:
        e = self.ent1_rows(season)
        means = e.groupby("duration_min").dP_mean_kW.mean().to_dict()
        reasons = []
        if weekend:
            reasons.append("weekend: outside the sampled Ent1 envelope")
        if duration_min not in means:
            reasons.append(f"duration {duration_min} min not sampled for "
                           f"Ent1 ({sorted(means)}); extrapolation not offered")
        if reasons:
            return QueryResult(True, "; ".join(reasons))
        resid = e.dP_mean_kW - e.duration_min.map(means)
        sd = float(resid.std()) if len(e) > 1 else float("nan")
        pool = self.core[(self.core.lever == "ent1_mode") & (self.core.season == season)]
        return QueryResult(False, dP_kW=float(min(0.0, means[duration_min])), band_kW=sd,
                           pool_n=int(len(e)),
                           payback_r=float(pool.payback_r.median()),
                           onset_min=float(pool.onset_min.median()),
                           notes=f"state-blind: mean of {int((e.duration_min == duration_min).sum())} "
                                 f"rows at {duration_min:.0f} min")


class PermissiveSurface(_Wrapped):
    variant = "no_refusal"

    def query_sbrc(self, season, mode, duration_min, zone_C, ref_plant_active=True,
                   ref_mean_hvac_kW=None, allow_extrapolation=False) -> QueryResult:
        q = self.base.query_sbrc(season, mode, duration_min, zone_C, ref_plant_active=True,
                                 ref_mean_hvac_kW=None, allow_extrapolation=True)
        idle = ((not ref_plant_active) or
                (ref_mean_hvac_kW is not None and ref_mean_hvac_kW <= 1.0))
        if not q.refused and idle:
            q.notes = "idle refusal lifted; " + q.notes
        return q

    def query_ent1(self, season, live_hvac_kW, ref_active_min_in_window,
                   duration_min=60.0, weekend=False) -> QueryResult:
        bias, _sd = self.base.ent1_residual_model(season)
        if not bias:
            return QueryResult(True, f"no Ent1 rows for {season} at all")
        dur = duration_min if duration_min in bias else \
            min(sorted(bias), key=lambda d: abs(d - duration_min))
        q = self.base.query_ent1(season, live_hvac_kW,
                                 max(float(ref_active_min_in_window), float(ENT1_MIN_REF_ACTIVE_MIN)),
                                 duration_min=dur, weekend=False)
        lifted = []
        if ref_active_min_in_window < ENT1_MIN_REF_ACTIVE_MIN:
            lifted.append("activity screen")
        if weekend:
            lifted.append("weekend")
        if dur != duration_min:
            lifted.append(f"duration (bias of {dur:.0f} min used)")
        if lifted and not q.refused:
            q.notes = "lifted: " + ", ".join(lifted) + "; " + q.notes
        return q


VARIANTS = {"N": StateBlindSurface, "R": PermissiveSurface}


def wrap(surface, letter: str):
    """The surface a block FS kind uses: N state-blind, R no refusal; any
    other letter returns F_b itself."""
    cls = VARIANTS.get(letter)
    return cls(surface) if cls else surface

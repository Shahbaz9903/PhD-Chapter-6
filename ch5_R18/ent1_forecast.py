"""ent1_forecast.py - forecast of Enterprise 1's reference HVAC demand over an
event window (release R18, block V5).

Why. Version 5 of the Chapter 4 surface (fb_query_v5.py) answers the
Enterprise 1 setback with the EXPECTED MEAN REFERENCE HVAC POWER OVER THE
WINDOW, and refuses outside the season's sampled range of that quantity
(F_b v5, rule R1). Version 4's callers passed the live HVAC power at the
decision minute; the prospective test of block FV (R17) found that stand-in
unreliable when the staged plant was about to stage up or down. The caller
must supply the forecast; this module is that forecast.

Method: a state-matched analog forecast from the building's own telemetry.
At decision minute t the state of the staged plant is described by four
numbers the controller observes:
    P(t)                      live HVAC power                   scale 50 kW
    Tz(t)                     zone temperature                  scale 0.2 K
    Tz(t) - Tz(t - 15)        zone temperature change, 15 min   scale 0.1 K
    clock(t)                  minute of the day                 scale 60 min
Each is divided by its scale. The library holds every earlier minute s with
a complete free-running window: s lies on an EARLIER day than t, on a
weekday, in the same season as t, between 07:00 and 19:00; none of the
observations s+1 .. s+D was made while the controller held Enterprise 1 in
its setback mode; and s itself is neither such a minute nor within
recovery_min (150) minutes after one, so that the plant's recovery from a
setback (it stayed at the fan floor for 85 to 133 minutes after each release
in the R16 C4 January run) does not enter the library as free-running
behaviour. The forecast is the mean, over the k = 10 library minutes
nearest to t (Euclidean distance on the scaled state; ties by time order), of
    the mean HVAC power over s+1 .. s+D          -> ref_mean_hvac_kW
    the minutes above the fan floor in s+1 .. s+D -> ref_active_min_in_window
With fewer than k library minutes there is no forecast (the caller refuses
the lever).

The method uses only observations made up to t, so it is causal. It needs
no fitted parameter: the four scales and k were set before any test-period
data were examined, and were checked only on the development fortnight
(C0, 2 to 15 Jan 2023; R18_ANALYSIS_PLAN.md section 3). The forecast error
is not part of the surface's band; the controller's own Enterprise 1 band
(C3Config.ent1_band_frac) is unchanged.

Observation timing. The engine steps the twins at minute m with the mode the
controller chose at m - 1, then calls the controller at m with those
outputs. So observation m reflects the mode in force from decision m - 1;
`observe(m, ..., engaged)` takes engaged = that mode differs from baseline.

Missing values. ch5_adapter passes a non-finite Enterprise 1 power as 0.0 kW
(PlantObservation.ent1_hvac_kw), so the NaN handling below acts on the zone
temperature only; a twin failure makes the run INVALID in any case (R15).
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Optional

import numpy as np

ENT1_FAN_FLOOR_KW = 3.265          # fb_query [SCRN]; the adapter's activity test adds 0.05 kW
SEASON_CODE = {"summer": 1, "winter": 2}


@dataclass(frozen=True)
class ForecastConfig:
    k: int = 10
    p_scale_kw: float = 50.0
    tz_scale_k: float = 0.2
    dtz_scale_k: float = 0.1
    clock_scale_min: float = 60.0
    dtz_lag_min: int = 15
    lib_clock_from_min: int = 420          # 07:00
    lib_clock_to_min: int = 1140           # 19:00 (exclusive)
    active_above_kw: float = ENT1_FAN_FLOOR_KW + 0.05
    recovery_min: int = 150                # library minutes this soon after a setback are excluded


@dataclass
class Forecast:
    available: bool
    duration_min: int
    ref_mean_hvac_kW: float = float("nan")
    ref_active_min: float = float("nan")
    n_library: int = 0
    spread_kW: float = float("nan")        # sd of the k analog window means (logged only)
    kth_distance: float = float("nan")     # distance of the k-th analog (logged only)
    reason: str = ""


def is_weekend(minute: int) -> bool:
    """Engine formula (day 0 = Sun 1 Jan 2023), as ch5_adapter._weekend."""
    return ((minute // 1440) + 6) % 7 >= 5


class AnalogReferenceForecast:
    """Collects one observation per minute and answers forecast(t, D)."""

    def __init__(self, cfg: ForecastConfig = ForecastConfig()):
        self.cfg = cfg
        n0 = 1440 * 16
        self._P = np.full(n0, np.nan)
        self._Tz = np.full(n0, np.nan)
        self._season = np.zeros(n0, dtype=np.int8)
        self._weekday = np.zeros(n0, dtype=bool)
        self._engaged = np.zeros(n0, dtype=bool)
        self._seen = np.zeros(n0, dtype=bool)
        self._last = -1
        self._lib_cache = {}                   # (day, D) -> (X, y_mean, y_active)

    # ---------------------------------------------------------- storage
    def _grow(self, minute: int):
        n = len(self._P)
        if minute < n:
            return
        m = max(minute + 1, 2 * n)
        for name, fill, dt in (("_P", np.nan, float), ("_Tz", np.nan, float),
                               ("_season", 0, np.int8), ("_weekday", False, bool),
                               ("_engaged", False, bool), ("_seen", False, bool)):
            old = getattr(self, name)
            new = np.full(m, fill, dtype=dt)
            new[:n] = old
            setattr(self, name, new)

    def observe(self, minute: int, p_kw, tz_c, season: str, weekend: bool, engaged: bool):
        """Record observation `minute` (the twin output the controller reads at
        that minute). Minutes must arrive in increasing order; a repeated or
        earlier minute is refused."""
        minute = int(minute)
        if minute <= self._last:
            raise ValueError(f"observation for minute {minute} after minute {self._last}")
        self._grow(minute)
        self._P[minute] = float(p_kw) if p_kw is not None and np.isfinite(p_kw) else np.nan
        self._Tz[minute] = float(tz_c) if tz_c is not None and np.isfinite(tz_c) else np.nan
        self._season[minute] = SEASON_CODE.get(season, 0)
        self._weekday[minute] = not bool(weekend)
        self._engaged[minute] = bool(engaged)
        self._seen[minute] = True
        self._last = minute

    # ---------------------------------------------------------- features
    def _features(self, s: np.ndarray) -> np.ndarray:
        c = self.cfg
        lag = c.dtz_lag_min
        return np.c_[self._P[s] / c.p_scale_kw,
                     self._Tz[s] / c.tz_scale_k,
                     (self._Tz[s] - self._Tz[s - lag]) / c.dtz_scale_k,
                     (s % 1440) / c.clock_scale_min]

    def _library(self, day: int, D: int, season_code: int):
        key = (day, D, season_code)
        if key in self._lib_cache:
            return self._lib_cache[key]
        c = self.cfg
        end = day * 1440                                   # earlier days only
        lag = c.dtz_lag_min
        s = np.arange(max(lag, 0), max(end, 0))
        if len(s):
            clock = s % 1440
            ok = ((clock >= c.lib_clock_from_min) & (clock < c.lib_clock_to_min)
                  & self._weekday[s] & (self._season[s] == season_code)
                  & self._seen[s] & self._seen[s - lag]
                  & np.isfinite(self._P[s]) & np.isfinite(self._Tz[s]) & np.isfinite(self._Tz[s - lag])
                  & (s + D < end))                         # window s+1..s+D ends before day `day`
            s = s[ok]
        if len(s):
            # window s+1 .. s+D: every minute observed, finite, and not engaged
            n = end + 1
            P = np.nan_to_num(self._P[:n])
            fin = (self._seen[:n] & np.isfinite(self._P[:n])).astype(int)
            eng = self._engaged[:n].astype(int)
            act = (np.nan_to_num(self._P[:n], nan=-1.0) > c.active_above_kw).astype(int)
            cP, cF, cE, cA = (np.concatenate([[0], np.cumsum(a)]) for a in (P, fin, eng, act))
            a, b = s + 1, s + D + 1                        # half-open [a, b)
            full = (cF[b] - cF[a]) == D
            free = (cE[b] - cE[a]) == 0
            r0 = np.maximum(s - c.recovery_min, 0)         # s and the recovery_min minutes before it
            settled = (cE[s + 1] - cE[r0]) == 0
            keep = full & free & settled
            s, a, b = s[keep], a[keep], b[keep]
            y_mean = (cP[b] - cP[a]) / D
            y_act = (cA[b] - cA[a]).astype(float)
            X = self._features(s)
        else:
            X, y_mean, y_act = np.zeros((0, 4)), np.zeros(0), np.zeros(0)
        self._lib_cache = {k: v for k, v in self._lib_cache.items() if k[0] == day}
        self._lib_cache[key] = (X, y_mean, y_act)
        return self._lib_cache[key]

    # ---------------------------------------------------------- forecast
    def forecast(self, minute: int, duration_min: int) -> Forecast:
        c = self.cfg
        t, D = int(minute), int(duration_min)
        if t < 0 or t > self._last or not self._seen[t]:
            return Forecast(False, D, reason="no observation at the decision minute")
        lag = c.dtz_lag_min
        sc = int(self._season[t])
        if sc == 0:
            return Forecast(False, D, reason="season not characterised")
        if t - lag < 0 or not self._seen[t - lag] or not (np.isfinite(self._P[t]) and np.isfinite(self._Tz[t])
                                                         and np.isfinite(self._Tz[t - lag])):
            return Forecast(False, D, reason="state incomplete (power, zone temperature or its 15-min change)")
        X, ym, ya = self._library(t // 1440, D, sc)
        n = len(ym)
        if n < c.k:
            return Forecast(False, D, n_library=n,
                            reason=f"library has {n} free-running windows, fewer than k = {c.k}")
        x = self._features(np.array([t]))[0]
        d2 = ((X - x) ** 2).sum(axis=1)
        idx = np.argsort(d2, kind="stable")[: c.k]
        return Forecast(True, D, ref_mean_hvac_kW=float(ym[idx].mean()),
                        ref_active_min=float(ya[idx].mean()), n_library=n,
                        spread_kW=float(ym[idx].std()), kth_distance=float(np.sqrt(d2[idx[-1]])))

    def config(self) -> dict:
        return asdict(self.cfg)


def replay(minutes, p_kw, tz_c, durations=(60,), decision=None, cfg: ForecastConfig = ForecastConfig(),
           season_of=None):
    """Offline replay on an uncontrolled run (no engaged minutes): feed every
    logged minute in order and forecast at the decision minutes. Returns a
    list of (minute, D, Forecast, realised window mean, realised active
    minutes). `decision(minute)` selects decision minutes (default: weekdays
    08:00 to 18:00). `season_of(minute)` defaults to ch5_adapter's season
    rule. Used by fc_check.py and the tests."""
    if season_of is None:
        def season_of(m):
            day = m // 1440
            if day < 59 or day >= 334:
                return "summer"
            if 151 <= day < 243:
                return "winter"
            return "none"
    if decision is None:
        def decision(m):
            return (not is_weekend(m)) and 480 <= m % 1440 < 1080
    f = AnalogReferenceForecast(cfg)
    minutes = [int(m) for m in minutes]
    for m, p, tz in zip(minutes, p_kw, tz_c):
        f.observe(m, p, tz, season_of(m), is_weekend(m), False)
    out = []
    Dmax = max(durations)
    last = minutes[-1]
    for m in minutes:
        if not decision(m) or m + Dmax > last:
            continue
        for D in durations:
            fc = f.forecast(m, D)
            w = f._P[m + 1: m + D + 1]
            out.append((m, D, fc, float(np.mean(w)), float((np.nan_to_num(w, nan=-1.0) > cfg.active_above_kw).sum())))
    return out

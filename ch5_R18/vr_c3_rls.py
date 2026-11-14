"""vr_c3_rls.py - C3-RLS: C3 with an online correction of the shared source
term (release R10; design approved by the author 5 Oct 2026, recommended
settings).

Why one number: Block E found that the within-day variation of the measured
sensitivities lives in the shared source term (deviations at the own bus and
at distant buses correlate 0.99-1.00). So instead of re-learning the whole
matrix, C3-RLS learns one additive correction theta (pu/kW) applied to every
measured entry:  K_eff[b][j] = K_cell[b][j] + theta.

Learning signal (each minute, after the post-dispatch solve; adapter calls
observe()):  du_j = this minute's change of lever j (the same deltas the
adapter uses for its prediction), x = sum_j du_j (kW), and per measured bus
r_b = dV_meas_b - sum_j K_cell[b][j] du_j, y = mean_b r_b. Model y = theta x.
Recursive least squares with forgetting (Gupta, Sossan, Paolone, EPSR 2022,
use RLS for online sensitivity estimation):
    g = P x / (lam r + x P x);  theta += g (y - theta x);  P = (P - g x P) / lam
(the noise-scaled form: r is the observation-noise variance in pu^2; the
unscaled textbook form, which assumes r = 1, barely learns at these units and
lets P wind up - found by test_c3_rls R2, corrected before release)
Safeguards (recommended settings):
  lam      = 0.983  (about 60 informative minutes of memory)
  x_min_kw = 20     (update only when the total change is >= 20 kW)
  p0       = (2e-5)^2 (pu/kW)^2 prior variance
  r        = (1e-4)^2 pu^2 observation-noise variance (a few per cent of a
             100 kW change's mean voltage response at 7 MVA)
  bounds   = the cell's own measured range of the shared term, p05 - median
             to p95 - median, from its registered matrix statistics
  start    = theta 0: C3-RLS begins as C3.
With enabled=False no update ever happens and C3-RLS is C3 (test_c3_rls R1).
vr_c3.py is unchanged.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from typing import Dict

import numpy as np

from vr_c3 import C3Controller

STORAGE = ("bess:SBRC", "bess:MikeCodd", "bess:SciSpace", "bess:iAccel", "bess:AIIM",
           "bess:Central", "bess:Ent1")
OWN = {"bess:SBRC": "17", "bess:MikeCodd": "12", "bess:SciSpace": "12", "bess:iAccel": "11",
       "bess:AIIM": "10", "bess:Central": "13", "bess:Ent1": "14"}


@dataclass
class RLSConfig:
    lam: float = 0.983
    x_min_kw: float = 20.0
    p0: float = 4e-10
    r: float = 1e-8
    enabled: bool = True


def shared_term_range(k_doc: dict):
    """(median, p05, p95) of the shared source term: medians over the battery
    cross entries (own bus and SBRC-bus 16 excluded) of each statistic."""
    st = k_doc.get("stats", {})
    med, lo, hi = [], [], []
    for lev in STORAGE:
        for b, s in st.get(lev, {}).items():
            if b == OWN[lev] or (lev == "bess:SBRC" and b == "16"):
                continue
            med.append(s["median"]); lo.append(s["p05"]); hi.append(s["p95"])
    if not med:
        return None
    return float(np.median(med)), float(np.median(lo)), float(np.median(hi))


class SharedTermRLS:
    """The estimator alone: one additive correction theta of the shared term.
    Used identically by C3RLSController and by rls_replay.py."""

    def __init__(self, k_base: Dict[str, Dict[str, float]], k_doc: dict, cfg: RLSConfig = None):
        self.cfg = cfg or RLSConfig()
        self.k_base = k_base
        rng = shared_term_range(k_doc)
        if rng is None:
            raise ValueError("C3-RLS needs a measured matrix with statistics (Block E)")
        self.c_med, c_lo, c_hi = rng
        self.lo, self.hi = c_lo - self.c_med, c_hi - self.c_med
        self.theta, self.P, self.n_upd = 0.0, float(self.cfg.p0), 0
        self.last = {"x_kw": 0.0, "updated": 0}

    def observe(self, dv_meas: Dict[str, float], du: Dict[str, float]) -> bool:
        x = float(sum(du.values())) if du else 0.0
        self.last = {"x_kw": x, "updated": 0}
        if not self.cfg.enabled or abs(x) < self.cfg.x_min_kw:
            return False
        rs = []
        for b, v in dv_meas.items():
            row = self.k_base.get(b)
            if row is None or not np.isfinite(v):
                continue
            ks = [row.get(l, float("nan")) for l in du]
            if not all(np.isfinite(k) for k in ks):
                continue
            rs.append(v - sum(k * d for k, d in zip(ks, du.values())))
        if not rs:
            return False
        y = float(np.mean(rs))
        lam, P = self.cfg.lam, self.P
        g = P * x / (lam * self.cfg.r + x * P * x)
        self.theta = float(np.clip(self.theta + g * (y - self.theta * x), self.lo, self.hi))
        self.P = (P - g * x * P) / lam
        self.n_upd += 1
        self.last["updated"] = 1
        return True


class C3RLSController(C3Controller):
    def __init__(self, cfg, fe_cfg, cond_cfg, surface, k_matrix: dict, rls: RLSConfig = None):
        super().__init__(cfg, fe_cfg, cond_cfg, surface, k_matrix)
        self.K_base = {b: dict(row) for b, row in self.K.items()}
        self.est = SharedTermRLS(self.K_base, k_matrix, rls)
        self.rls = self.est.cfg

    @property
    def theta(self):
        return self.est.theta

    @property
    def last(self):
        return self.est.last

    def observe(self, minute: int, dv_meas: Dict[str, float], du: Dict[str, float]):
        if self.est.observe(dv_meas, du):
            th = self.est.theta
            for b, row in self.K_base.items():
                for lev, k in row.items():
                    if not math.isnan(k):
                        self.K[b][lev] = k + th

    def rls_summary(self) -> dict:
        e = self.est
        return {"config": asdict(e.cfg), "shared_term_median": e.c_med,
                "theta_bounds": [e.lo, e.hi], "updates": e.n_upd, "theta_final": e.theta}

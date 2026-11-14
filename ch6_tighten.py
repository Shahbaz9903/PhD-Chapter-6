"""ch6_tighten.py: empirical-quantile back-offs for the planner's hard voltage rows (proposal v2 Section 5).

Residual r = reconstructed no-action voltage minus its forecast [V], one value per (bus, target
minute, issue time), pooled over buses. lead_h is target time minus issue time; tod_h is the clock
time of the TARGET minute (CHOICE C-7), which is also what lookup() uses. For lead-time band h and time-of-day block d:
    beta_lo[h,d] = min(cap_lo, max(0, -Q_alpha(r)))        beta_hi[h,d] = min(cap_hi, max(0, Q_{1-alpha}(r)))
The quantiles use the conservative order statistics (method 'lower' for the lower tail, 'higher'
for the upper tail). A cell with fewer than min_n residuals takes the value of its lead band
pooled over the time-of-day blocks. At alpha = 0.01 the caller pools over time of day (pool_tod).
CHOICE (for registration Part 0): time-of-day blocks of six hours from midnight.
"""
import numpy as np

LEAD_EDGES_H = (0.0, 1.0, 4.0, 24.0, 48.0)
TOD_EDGES_H = (0.0, 6.0, 12.0, 18.0, 24.0)
CAP_HI_V = 7.5          # 253 V minus the 245.5 V PV-bus target


def _band(x, edges):
    """Index of the half-open band [edges[i], edges[i+1]) holding x; the last band is closed above."""
    x = np.asarray(x, float)
    if not np.isfinite(x).all():
        raise ValueError("non-finite lead time or time of day")
    if ((x < edges[0]) | (x > edges[-1])).any():
        raise ValueError("value outside the band edges")
    return np.minimum(np.searchsorted(edges, x, side="right") - 1, len(edges) - 2)


def calibrate(resid, lead_h, tod_h, cap_lo, alpha=0.05, cap_hi=CAP_HI_V, pool_tod=None, min_n=100,
              lead_edges=LEAD_EDGES_H, tod_edges=TOD_EDGES_H):
    """Returns {'beta_lo': (H,D), 'beta_hi': (H,D), 'n': (H,D), 'pooled': (H,D) bool, ...}."""
    resid, lead_h, tod_h = (np.asarray(a, float).ravel() for a in (resid, lead_h, tod_h))
    if not (len(resid) == len(lead_h) == len(tod_h)) or not np.isfinite(resid).all():
        raise ValueError("resid, lead_h and tod_h must be finite and of equal length")
    if not 0 < alpha < 0.5 or cap_lo < 0 or cap_hi < 0:
        raise ValueError("alpha must be in (0, 0.5) and the caps non-negative")
    if pool_tod is None:                  # the conservative arm (alpha below 0.05) pools over time of day
        pool_tod = alpha < 0.05
    H, D = len(lead_edges) - 1, len(tod_edges) - 1
    hb, db = _band(lead_h, lead_edges), _band(np.mod(tod_h, 24.0), tod_edges)
    blo, bhi = np.zeros((H, D)), np.zeros((H, D))
    n, pooled = np.zeros((H, D), int), np.zeros((H, D), bool)

    def pair(r):
        return (min(cap_lo, max(0.0, -float(np.quantile(r, alpha, method="lower")))),
                min(cap_hi, max(0.0, float(np.quantile(r, 1.0 - alpha, method="higher")))))

    for h in range(H):
        rh = resid[hb == h]
        if len(rh) < min_n:
            raise ValueError("lead band %d has only %d residuals (need %d)" % (h, len(rh), min_n))
        ph = pair(rh)
        for dd in range(D):
            r = resid[(hb == h) & (db == dd)]
            n[h, dd] = len(r)
            if pool_tod or len(r) < min_n:
                blo[h, dd], bhi[h, dd] = ph; pooled[h, dd] = True
            else:
                blo[h, dd], bhi[h, dd] = pair(r)
    return {"beta_lo": blo, "beta_hi": bhi, "n": n, "pooled": pooled, "alpha": alpha, "cap_lo": cap_lo,
            "cap_hi": cap_hi, "lead_edges": tuple(lead_edges), "tod_edges": tuple(tod_edges)}


def lookup(table, issue_tod_h, dt):
    """Back-offs for the K steps of a plan issued at clock time issue_tod_h (hours).
    A step takes the largest back-off over every (lead band, time-of-day block) cell it touches,
    sampled every minute of the step. Returns (beta_lo, beta_hi), each (K,)."""
    dt = np.asarray(dt, float)
    le, te = np.asarray(table["lead_edges"]), np.asarray(table["tod_edges"])
    start = np.concatenate([[0.0], np.cumsum(dt)[:-1]])
    if dt.sum() > le[-1] + 1e-9 or not np.isfinite(issue_tod_h):
        raise ValueError("the horizon is longer than the last lead band, or the issue time is not finite")
    lo, hi = np.zeros(len(dt)), np.zeros(len(dt))
    for k, (s, w) in enumerate(zip(start, dt)):
        t = s + np.arange(int(round(w * 60))) / 60.0
        h, d = _band(t, le), _band(np.mod(issue_tod_h + t, 24.0), te)
        lo[k], hi[k] = table["beta_lo"][h, d].max(), table["beta_hi"][h, d].max()
    return lo, hi


def exceedance(resid, beta_lo, beta_hi):
    """Out-of-sample check: shares of residuals below -beta_lo and above +beta_hi (arrays aligned with resid)."""
    resid, beta_lo, beta_hi = np.broadcast_arrays(np.asarray(resid, float), np.asarray(beta_lo, float), np.asarray(beta_hi, float))
    if resid.size == 0 or not (np.isfinite(resid).all() and np.isfinite(beta_lo).all() and np.isfinite(beta_hi).all()):
        raise ValueError("exceedance needs finite, non-empty inputs")
    return float((resid < -np.asarray(beta_lo)).mean()), float((resid > np.asarray(beta_hi)).mean())

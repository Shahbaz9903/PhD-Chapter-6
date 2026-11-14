"""Primary quantities of the Chapter 6 analysis (proposal v2, Section 2).

Follows the Chapter 5 KPI conventions (handoff of 4 Nov 2026, section 3.3):
  EV curtailed          = sum max(0, ev_uncontrolled_kw - ev_actual_kw) / 60   [kWh]
  responsive load shed  = sum |resp_dr_kw| / 60                                 [kWh]
  services cut S        = EV curtailed + responsive load shed
  N216                  = minutes in which any of the nine buses is below 216 V
Voltages are logged in pu on a 250 V base.

Added for Chapter 6:
  VM216, VM218 = volt-minutes of the lowest bus below 216 V / 218 V: sum max(0, limit - min_b V)
  L            = lowest one-minute voltage over the nine buses [V]
The lowest-bus form of VM is this file's choice and is fixed in registration Part 1.
"""
import numpy as np

BUSES = (2, 4, 10, 11, 12, 13, 14, 16, 17)
VCOLS = tuple("v_%d" % b for b in BUSES)
VBASE = 250.0
NEED = ("minute", "ev_uncontrolled_kw", "ev_actual_kw", "resp_dr_kw") + VCOLS


def primary(df, start_min, end_min):
    """Primary quantities over the logged window [start_min, end_min). df: pandas DataFrame."""
    missing = [c for c in NEED if c not in df.columns]
    if missing:
        raise ValueError("missing columns: %s" % missing)
    w = df[(df["minute"] >= start_min) & (df["minute"] < end_min)]
    m = w["minute"].to_numpy()
    if len(m) != end_min - start_min or not np.array_equal(m, np.arange(start_min, end_min)):
        raise ValueError("window [%d, %d) is not complete and contiguous (%d rows)" % (start_min, end_min, len(m)))
    x = w[list(NEED[1:])].to_numpy(dtype=float)
    if not np.isfinite(x).all():
        raise ValueError("non-finite value inside the window")
    v = w[list(VCOLS)].to_numpy(dtype=float) * VBASE
    vmin = v.min(axis=1)
    ev = np.maximum(0.0, w["ev_uncontrolled_kw"].to_numpy(float) - w["ev_actual_kw"].to_numpy(float)).sum() / 60.0
    dr = np.abs(w["resp_dr_kw"].to_numpy(float)).sum() / 60.0
    return {
        "S": float(ev + dr), "S_ev": float(ev), "S_dr": float(dr),
        "N216": int((vmin < 216.0).sum()), "N253": int((v.max(axis=1) > 253.0).sum()),
        "VM216": float(np.maximum(0.0, 216.0 - vmin).sum()),
        "VM218": float(np.maximum(0.0, 218.0 - vmin).sum()),
        "L": float(vmin.min()), "minutes": int(len(m)),
    }

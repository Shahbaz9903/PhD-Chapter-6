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

Added for the integrated C5 (dev19; CH6_RECORD.md 3au, docs/C5_INTEGRATED_DESIGN.md Section 7), function g2b:
  comfort      degree-hours outside the engine's comfort band in occupied hours, per building:
               sum over occupied minutes of max(0, T_LOW - T) + max(0, T - T_HIGH), / 60  [K h]
               (zone temperatures sbrc_t_zone, ent1_t_zone; band and hours as g2b_engine.py defines them:
               T_COMFORT_LOW 21, T_COMFORT_HIGH 26 degC, CAMPUS_OCC_START_H 8 to CAMPUS_OCC_END_H 18, every day;
               minutes with no zone temperature are counted and left out)
  PV removed   by the inverters' volt-watt: sum pv_curtail_kw / 60 [kWh] (the engine's log, on the capped power);
               by the cap: from the cap hook's rows (ch6_pvcap), available less delivered, / 60 [kWh]
Envelope compliance is ch6_envelope.compliance.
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


COMFORT = {"T_COMFORT_LOW": 21.0, "T_COMFORT_HIGH": 26.0, "CAMPUS_OCC_START_H": 8, "CAMPUS_OCC_END_H": 18}
ZONES = (("SBRC", "sbrc_t_zone"), ("Ent1", "ent1_t_zone"))


def g2b(df, start_min, end_min, pvcap_rows=None, comfort=None):
    """Grid-to-building quantities of the integrated C5 over [start_min, end_min) (dev19; module text).
    comfort: the engine's band and hours (default COMFORT; a test checks them against g2b_engine.py's text).
    pvcap_rows: the cap hook's rows (dicts with minute, avail, deliv) or None when the run had no cap."""
    c = dict(COMFORT if comfort is None else comfort)
    w = df[(df["minute"] >= start_min) & (df["minute"] < end_min)]
    m = w["minute"].to_numpy()
    if len(m) != end_min - start_min or not np.array_equal(m, np.arange(start_min, end_min)):
        raise ValueError("window [%d, %d) is not complete and contiguous (%d rows)" % (start_min, end_min, len(m)))
    hod = (m % 1440) / 60.0
    occ = (hod >= c["CAMPUS_OCC_START_H"]) & (hod < c["CAMPUS_OCC_END_H"])
    out = {"occupied_minutes": int(occ.sum())}
    for name, col in ZONES:
        if col not in w.columns:
            out["comfort_%s" % name] = None
            continue
        t = w[col].to_numpy(float)[occ]
        fin = np.isfinite(t)
        tt = t[fin]
        exc = np.maximum(0.0, c["T_COMFORT_LOW"] - tt) + np.maximum(0.0, tt - c["T_COMFORT_HIGH"])
        out["comfort_%s" % name] = {"degree_hours": float(exc.sum() / 60.0), "minutes_outside": int((exc > 0).sum()),
                                    "minutes_missing": int((~fin).sum())}
    if "pv_curtail_kw" not in w.columns:
        raise ValueError("missing column pv_curtail_kw")
    vw = w["pv_curtail_kw"].to_numpy(float)
    if not np.isfinite(vw).all():
        raise ValueError("non-finite pv_curtail_kw inside the window")
    out["pv_removed_voltwatt_kwh"] = float(vw.sum() / 60.0)
    if pvcap_rows is None:
        out["pv_removed_cap_kwh"] = None
    else:
        out["pv_removed_cap_kwh"] = float(sum(sum(r["avail"][b] - r["deliv"][b] for b in r["avail"])
                                              for r in pvcap_rows if start_min <= int(r["minute"]) < end_min) / 60.0)
    return out

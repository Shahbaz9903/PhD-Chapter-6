"""ch6_kmap.py: the measured sensitivity matrix of a cell in volts per kW, and each lever as a net injection.

The Chapter 5 files ch5_R18/K_probe_src<MVA>_pv<n>.json hold, for each of the nine monitored buses, the
voltage change per kW of NET INJECTION INCREASE at a lever, in per unit on a 250 V base. Levers: one per
battery ("bess:<unit>"), the EV charger ("ev"), the responsive loads as one group ("resp_dr") and the load
of each building twin ("sbrc_hvac", "ent1_hvac"). This module reads a file and states, for each lever, the
column of a run's results file that carries it and the sign that turns the column into a net injection:

    battery   bess_<unit>_kw    +   (the command of the minute; discharge is positive in the results file)
    EV        ev_actual_kw      -   (a load)
    load shed resp_dr_kw        +   (the engine logs the power shed, never negative)
    building  <bldg>_bldg_kw    -   (a load)

The two building levers are named after HVAC because HVAC modes are what moves them, but the Chapter 5
probe measured them on the building's whole load (the twin's P_total, which is what the engine writes into
the network), so the whole-load column is the lever. The battery columns of the matrix were measured per kW
of the storage element's solved power; the results file holds the command.

Used by gate 1a (ch6_gates_logs.py) and, later, by the planner's interface layer.
"""
import json
import os

import numpy as np

V_BASE = 250.0
BUSES = ("2", "4", "10", "11", "12", "13", "14", "16", "17")
HERE = os.path.dirname(os.path.abspath(__file__))


def k_file(src, pv):
    return os.path.join(HERE, "ch5_R18", "K_probe_src%s_pv%s.json" % (src, pv))


def lever_column(lever):
    """(results column, sign) such that sign * column is the lever's net injection in kW."""
    if lever.startswith("bess:"):
        return "bess_%s_kw" % lever[5:].lower(), 1.0
    table = {"ev": ("ev_actual_kw", -1.0), "resp_dr": ("resp_dr_kw", 1.0),
             "sbrc_hvac": ("sbrc_bldg_kw", -1.0), "ent1_hvac": ("ent1_bldg_kw", -1.0)}
    if lever not in table:
        raise ValueError("no results column is defined for lever %s" % lever)
    return table[lever]


def load(path):
    """Returns {'buses': tuple, 'levers': tuple, 'K': (B, L) array in V per kW of net injection increase,
    'path': path}. Every bus must carry every lever with a finite value."""
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict) or not isinstance(raw.get("K"), dict):
        raise ValueError("%s holds no matrix" % path)
    if "pu per kW of NET INJECTION" not in str(raw.get("convention", "")) or "250 V" not in str(raw.get("convention", "")):
        raise ValueError("%s does not state the expected convention (pu per kW of net injection, 250 V base)" % path)
    k = raw["K"]
    if set(k) != set(BUSES):
        raise ValueError("%s does not hold exactly the nine monitored buses" % path)
    levers = tuple(sorted(k[BUSES[0]]))
    M = np.empty((len(BUSES), len(levers)))
    for i, b in enumerate(BUSES):
        if tuple(sorted(k[b])) != levers:
            raise ValueError("bus %s of %s has other levers than bus %s" % (b, path, BUSES[0]))
        M[i] = [float(k[b][lv]) for lv in levers]
    if not np.isfinite(M).all():
        raise ValueError("%s holds a non-finite sensitivity" % path)
    for lv in levers:
        lever_column(lv)                                   # every lever must have a results column
    return {"buses": BUSES, "levers": levers, "K": M * V_BASE, "path": path}


def injections(df, levers):
    """(N, L) array: net injection of every lever in every row of a results table, kW."""
    out = np.empty((len(df), len(levers)))
    for j, lv in enumerate(levers):
        col, sign = lever_column(lv)
        out[:, j] = sign * df[col].to_numpy(float)
    return out


def columns_needed(levers):
    return [lever_column(lv)[0] for lv in levers]

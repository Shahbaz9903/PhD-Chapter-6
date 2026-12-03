"""ch6_hvac_profiles.py: the measured payback profiles of the HVAC events C5 may plan (dev20; CH6_RECORD.md 3ay).

The Chapter 4 surface (fb_query_v5) gives an event's in-event change of building load, its onset and band, and a
payback ratio (the median of |E_rebound / E_shift| over the matched pool). It does not give the shape of the payback.
The rebound energy of the surface is the energy of the building-load difference between the event run and its
paired reference over the 240 minutes after the event's end: on all 103 setpoint events of the campaign the logs
reproduce E_rebound_kwh within 0.0006 kWh (CH6_RECORD.md 3ay).

This module builds, from the same logs, the payback profile of every surface cell (building, season, mode, duration):
for each event of the cell, the mean building-load difference in each 15-minute bin of the 240 minutes after the
event's end (16 bins, kW, + = more load in the event run). The events of a cell are the surface's own (sheet
F_b_Core of Fb_Lookup_Table_v5.xlsx):
  SBRC (lever sbrc_mode): every row of the season, mode and duration, weekend rows kept, as query_sbrc's pool keeps them.
  Enterprise 1 (lever ent1_mode): every row of the season and duration with modes pooled (depth is not differentiated),
      weekend rows dropped and duplicate outcomes removed, as ent1_residual_model does.
Each event is matched to the logs (event_traces_v1.csv, written by extract_event_traces_v1.py) by run_id, day, start
hour and duration. The cell also keeps each event's in-event change dP_mean_kW (the workbook's) and its E_rebound_kWh.

At plan time (profile()), a candidate whose query returns dP takes, in each bin, r times each event's change with
r = max(0, dP / mean of the cell's dP_mean_kW): the mean over events (mid), the largest (up: more load) and the
smallest (down). The data file is ch6_hvac_payback_R1.json; load() checks its hash.

    python ch6_hvac_profiles.py build <Fb_Lookup_Table_v5.xlsx> <event_traces_v1.csv> --out ch6_hvac_payback_R1.json
    python ch6_hvac_profiles.py check ch6_hvac_payback_R1.json
"""
import hashlib
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(HERE, "ch6_hvac_payback_R1.json")
DATA_SHA256 = "302c35949be91a42139943da5d7bb744af2c051ba932181c0f5e0b771d55992f"     # the file as built on 3 Dec 2026
POST_MIN = 240
BIN_MIN = 15
N_BINS = POST_MIN // BIN_MIN
BUILDINGS = ("sbrc", "ent1")
LEVER = {"sbrc": "sbrc_mode", "ent1": "ent1_mode"}
REBOUND_TOL_KWH = 0.01                       # bins x 0.25 h against the workbook's E_rebound_kWh, per event


def cell_key(building, season, mode, duration_min):
    """Enterprise 1's cells pool modes (key mode 'any')."""
    m = "any" if building == "ent1" else "%d" % int(mode)
    return "%s|%s|%s|%d" % (building, season, m, int(duration_min))


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def build(xlsx, traces_csv):
    import pandas as pd
    core = pd.read_excel(xlsx, sheet_name="F_b_Core", header=3)
    tr = pd.read_csv(traces_csv)
    tr["d"] = tr["bldg_dr_kw"] - tr["bldg_base_kw"]
    keys = ["run_id", "day", "start_hh", "duration_min"]
    groups = {k: g for k, g in tr.groupby(keys)}
    cells = {}
    for b in BUILDINGS:
        rows = core[core["lever"] == LEVER[b]].copy()
        if b == "ent1":
            rows = rows[~rows["qa_flags"].astype(str).str.contains("weekend", na=False)]
            rows = rows.drop_duplicates(subset=["duration_min", "ref_HVAC_kWh", "dP_mean_kW"])
        for _, r in rows.iterrows():
            k = cell_key(b, r["season"], r["mode"], r["duration_min"])
            gk = (r["run_id"], int(r["day_index"]), float(r["start_h"]), int(r["duration_min"]))
            g = groups.get(gk)
            if g is None:
                raise ValueError("event %s not in the logs" % (gk,))
            D = int(r["duration_min"])
            post = g[(g["rel_min"] >= D) & (g["rel_min"] < D + POST_MIN)].sort_values("rel_min")
            if len(post) != POST_MIN or not np.array_equal(post["rel_min"].to_numpy(), np.arange(D, D + POST_MIN)):
                raise ValueError("event %s: the 240 minutes after the event are not complete in the logs" % (gk,))
            bins = post["d"].to_numpy(float).reshape(N_BINS, BIN_MIN).mean(axis=1)
            c = cells.setdefault(k, {"building": b, "season": str(r["season"]), "mode": k.split("|")[2],
                                     "duration_min": D, "events": [], "dP_kw": [], "e_rebound_kwh": [], "bins_kw": []})
            c["events"].append([str(r["run_id"]), int(r["day_index"]), float(r["start_h"]),
                                int(r["mode"]) if np.isfinite(r["mode"]) else None])
            c["dP_kw"].append(float(r["dP_mean_kW"]))
            c["e_rebound_kwh"].append(float(r["E_rebound_kWh"]))
            c["bins_kw"].append([round(float(x), 6) for x in bins])
    for c in cells.values():
        c["n"] = len(c["events"])
        c["mean_dP_kw"] = float(np.mean(c["dP_kw"]))
    return {"what": "Measured payback profiles of the surface's HVAC events (CH6_RECORD.md 3ay): per cell, each "
                    "event's mean building-load difference (event run less reference, kW) in 15-minute bins over "
                    "the 240 minutes after the event's end.",
            "inputs": {"workbook": {"name": os.path.basename(xlsx), "sha256": _sha(xlsx)},
                       "traces": {"name": os.path.basename(traces_csv), "sha256": _sha(traces_csv)}},
            "built_by": "ch6_hvac_profiles.py", "bin_min": BIN_MIN, "post_min": POST_MIN,
            "cells": dict(sorted(cells.items()))}


def check(data):
    """Each event's bins reproduce its E_rebound_kWh within REBOUND_TOL_KWH. Returns the largest difference."""
    worst = 0.0
    for k, c in data["cells"].items():
        for bins, e in zip(c["bins_kw"], c["e_rebound_kwh"]):
            diff = abs(sum(bins) * BIN_MIN / 60.0 - e)
            if diff > REBOUND_TOL_KWH:
                raise ValueError("cell %s: an event's bins give %.4f kWh against %.4f" % (k, sum(bins) / 4.0, e))
            worst = max(worst, diff)
    return worst


def file_sha(path=DATA_FILE):
    return _sha(path)


def load(path=DATA_FILE, sha256=None):
    if sha256 is not None and _sha(path) != sha256:
        raise ValueError("%s is not the registered file (SHA-256 %s)" % (path, sha256))
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    check(data)
    return data


def profile(data, building, season, mode, duration_min, dP_kw):
    """(up, down, mid) arrays of N_BINS kW for a candidate whose query returned dP_kw; None if the cell is missing."""
    c = data["cells"].get(cell_key(building, season, mode, duration_min))
    if c is None:
        return None
    md = float(c["mean_dP_kw"])
    r = max(0.0, float(dP_kw) / md) if md != 0.0 else 0.0
    x = r * np.asarray(c["bins_kw"], float)
    return x.max(axis=0), x.min(axis=0), x.mean(axis=0)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Build or check the measured payback profiles")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("xlsx")
    b.add_argument("traces")
    b.add_argument("--out", required=True)
    c = sub.add_parser("check")
    c.add_argument("file")
    a = ap.parse_args()
    if a.cmd == "build":
        if os.path.exists(a.out):
            raise SystemExit("%s exists; nothing is overwritten" % a.out)
        d = build(a.xlsx, a.traces)
        w = check(d)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)
        print("cells %d, events %d, largest rebound difference %.5f kWh; written %s"
              % (len(d["cells"]), sum(c["n"] for c in d["cells"].values()), w, a.out))
    else:
        d = load(a.file)
        print("cells %d; largest rebound difference %.5f kWh; SHA-256 %s" % (len(d["cells"]), check(d), file_sha(a.file)))

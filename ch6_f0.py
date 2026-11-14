"""C4R's evening floor F0 for each battery, from a Chapter 5 C4 log of the development fortnight D.

Definition (proposal v2, Section 6; reading C-15 in CH6_RECORD.md): for each battery and each day of
D, the discharge energy C4 delivered beyond its schedule between 16:00 and 22:00,
    E = sum over minutes of max(0, max(actual, 0) - max(schedule, 0)) / 60   [kWh at the terminals]
with actual = final_bess_<unit>_actual_kw and schedule = bess_<unit>_bg_kw of the run's side log.
F0 is the 90th percentile of the 14 daily values (numpy 'higher': an observed day, not interpolated).

    python ch6_f0.py <side log csv> [<side log csv> ...]      prints one JSON record per log
"""
import hashlib
import json
import sys

import numpy as np
import pandas as pd

from ch6_fortnights import window

UNITS = ("sbrc", "mikecodd", "scispace", "iaccel", "aiim", "central", "ent1")
FROM_H, TO_H, PCT = 16.0, 22.0, 90.0


def daily_extra_kwh(df, start_min, end_min):
    """{unit: array of daily kWh}, one value per day of [start_min, end_min)."""
    d = df[(df["minute"] >= start_min) & (df["minute"] < end_min)]
    if len(d) != end_min - start_min or d["minute"].duplicated().any():
        raise ValueError("log does not hold every minute of the window exactly once")
    hod = (d["minute"].to_numpy() % 1440) / 60.0
    day = d["minute"].to_numpy() // 1440
    sel = (hod >= FROM_H) & (hod < TO_H)
    out = {}
    for u in UNITS:
        act = d["final_bess_%s_actual_kw" % u].to_numpy(float)
        bg = d["bess_%s_bg_kw" % u].to_numpy(float)
        if not (np.isfinite(act).all() and np.isfinite(bg).all()):
            raise ValueError("non-finite battery power for " + u)
        extra = np.maximum(0.0, np.maximum(act, 0.0) - np.maximum(bg, 0.0)) / 60.0
        out[u] = np.array([extra[sel & (day == k)].sum() for k in sorted(set(day))])
    return out


def f0(df, start_min, end_min):
    daily = daily_extra_kwh(df, start_min, end_min)
    return {u: float(np.percentile(v, PCT, method="higher")) for u, v in daily.items()}


def record(path):
    w = window("D")
    cols = ["minute"] + ["final_bess_%s_actual_kw" % u for u in UNITS] + ["bess_%s_bg_kw" % u for u in UNITS]
    df = pd.read_csv(path, usecols=cols)
    h = hashlib.sha256(open(path, "rb").read()).hexdigest()
    return {"log": str(path).replace("\\", "/").split("/")[-1], "sha256": h, "window": "D",
            "f0_kwh": {u: round(v, 3) for u, v in f0(df, w["start_min"], w["end_min"]).items()}}


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(json.dumps(record(p)))

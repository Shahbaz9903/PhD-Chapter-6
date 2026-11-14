"""epw_check.py - Compares the 2023 EPW used by the building twins with
observed 2023 hourly air temperatures (NOAA NCEI Global Hourly / ISD), and
measures the time alignment of the EPW and of the twins' logged outdoor
temperature. Read-only; written for the R14 record (EPW_CHECK.md).

Stations (NOAA ISD identifiers; isd-history.csv):
  94749099999  BELLAMBI AWS (Wollongong, -34.383, 150.933)
  95748099999  WOLLONGONG AIRPORT (Albion Park, -34.567, 150.783)
  94767099999  SYDNEY INTL (-33.946, 151.177)
ISD times are UTC; Australian Eastern Standard Time is UTC + 10 h (the EPW
header's time zone, +10, and EnergyPlus's clock, which has no daylight saving).

Usage
  python epw_check.py --epw <EPW> [--isd-dir <folder>] [--results <run>_results.csv]
If a station file is not in --isd-dir it is downloaded from
https://www.ncei.noaa.gov/data/global-hourly/access/2023/<id>.csv
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

STATIONS = {"94749099999": "Bellambi AWS (Wollongong)", "95748099999": "Wollongong Airport (Albion Park)",
            "94767099999": "Sydney Airport"}
URL = "https://www.ncei.noaa.gov/data/global-hourly/access/2023/{}.csv"
LAT, LON, TZ = -34.42, 150.89, 10.0          # Wollongong; AEST
PERIODS = (("Jan 1-15", "2023-01-01", "2023-01-16"), ("Jun 18-Jul 2", "2023-06-18", "2023-07-03"),
           ("Dec 3-17", "2023-12-03", "2023-12-18"), ("whole year", "2023-01-01", "2024-01-01"))


def read_epw(path):
    r = pd.read_csv(path, skiprows=8, header=None)
    r = r[[0, 1, 2, 3, 6, 13]]
    r.columns = ["y", "mo", "d", "h", "tdb", "ghi"]
    ts = [dt.datetime(int(y), int(m), int(d)) + dt.timedelta(hours=int(h)) for y, m, d, h in zip(r.y, r.mo, r.d, r.h)]
    r.index = pd.DatetimeIndex(ts)          # hour-ending h -> clock time h:00 AEST
    return r


def read_isd(path):
    s = pd.read_csv(path, usecols=["DATE", "TMP"], dtype=str)
    v = s.TMP.str.split(",", expand=True)
    val = pd.to_numeric(v[0], errors="coerce")
    ok = val.notna() & (val != 9999)
    o = pd.Series(val[ok].to_numpy() / 10.0, index=pd.to_datetime(s.DATE[ok]) + pd.Timedelta(hours=10)).sort_index()
    return o[~o.index.duplicated()]


def at(obs, index, shift_h):
    return obs.reindex(index + pd.Timedelta(hours=shift_h), method="nearest",
                       tolerance=pd.Timedelta(minutes=10)).to_numpy(dtype=float)


def sun_times(doy):
    g = 2 * math.pi / 365 * (doy - 1)
    eot = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    ha = math.degrees(math.acos(math.cos(math.radians(90.833)) / (math.cos(math.radians(LAT)) * math.cos(decl))
                                - math.tan(math.radians(LAT)) * math.tan(decl)))
    noon = 720 - 4 * LON - eot + TZ * 60
    return (noon - 4 * ha) / 60, noon / 60, (noon + 4 * ha) / 60


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epw", required=True)
    ap.add_argument("--isd-dir", default=".")
    ap.add_argument("--results", default=None, help="a run's _results.csv (minute, t_out_sbrc, t_out_ent1)")
    a = ap.parse_args()
    epw = read_epw(a.epw)
    print("EPW header:", open(a.epw).readline().strip())
    print(f"EPW rows {len(epw)}, year(s) {sorted(epw.y.unique())}, dry-bulb {epw.tdb.min():.1f} to {epw.tdb.max():.1f} degC")
    obs = {}
    for sid, name in STATIONS.items():
        f = Path(a.isd_dir) / f"{sid}.csv"
        if not f.is_file():
            urllib.request.urlretrieve(URL.format(sid), f)
        obs[sid] = read_isd(f)

    print("\n1. EPW dry-bulb row (hour-ending h) against the observation at (h + shift):00 AEST")
    for sid, name in STATIONS.items():
        print(f"  {name}")
        for lab, s0, s1 in PERIODS:
            e = epw.tdb[(epw.index >= s0) & (epw.index < s1)]
            parts = []
            for sh in (-2, -1, 0):
                o = at(obs[sid], e.index, sh)
                k = np.isfinite(o)
                d = e.to_numpy()[k] - o[k]
                parts.append(f"shift {sh:+d} h: r {np.corrcoef(e.to_numpy()[k], o[k])[0, 1]:.3f}, "
                             f"MAE {np.abs(d).mean():.2f}, equal {100 * np.mean(np.abs(d) < 0.05):.0f} %")
            print(f"    {lab:13s} " + " | ".join(parts))

    print("\n2. Fortnight extremes, EPW / Bellambi AWS (degC)")
    b = obs["94749099999"]
    for lab, s0, s1 in PERIODS[:3]:
        e = epw.tdb[(epw.index >= s0) & (epw.index < s1)]
        o = b[(b.index >= s0) & (b.index < s1)]
        print(f"    {lab:13s} max {e.max():.1f} / {o.max():.1f}   min {e.min():.1f} / {o.min():.1f}")

    print("\n3. Diurnal timing (monthly means)")
    for mo in (1, 6, 12):
        o = b[b.index.month == mo]
        po = o.groupby(o.index.hour).mean()
        pe = epw[epw.mo == mo].groupby("h").tdb.mean()
        print(f"    month {mo:2d}: Bellambi max at {po.idxmax():02d}:00, min at {po.idxmin():02d}:00 AEST; "
              f"EPW max at hour-ending {pe.idxmax()}, min at hour-ending {pe.idxmin()}")
    rise_off, set_off, cen_off = [], [], []
    for (mo, d), x in epw.groupby(["mo", "d"]):
        rise, noon, sset = sun_times((dt.date(2023, int(mo), int(d)) - dt.date(2023, 1, 1)).days + 1)
        lit = x[x.ghi > 1]
        if len(lit) < 3:
            continue
        rise_off.append((lit.h.min() - 1) - rise)
        set_off.append(lit.h.max() - sset)
        cen_off.append(float((x.ghi * (x.h - 0.5)).sum() / x.ghi.sum()) - noon)
    print(f"    EPW GHI > 1 W/m2 (medians over days, Wollongong sun in AEST): first lit hour starts "
          f"{np.median(rise_off):+.2f} h after sunrise; last lit hour ends {np.median(set_off):+.2f} h after sunset; "
          f"GHI centroid {np.median(cen_off):+.2f} h after solar noon")

    if a.results:
        d = pd.read_csv(a.results, usecols=lambda c: c in ("minute", "t_out_sbrc", "t_out_ent1"))
        print(f"\n4. Twins' logged outdoor temperature at clock time t against Bellambi at t + shift ({Path(a.results).name})")
        for col in ("t_out_sbrc", "t_out_ent1"):
            if col not in d:
                continue
            ts = pd.Timestamp("2023-01-01") + pd.to_timedelta(d.minute, unit="min")
            tw = pd.Series(d[col].to_numpy(dtype=float), index=ts)
            h = tw[tw.index.minute == 0]
            parts = []
            for sh in (-3, -2, -1, 0):
                o = at(b, h.index, sh)
                k = np.isfinite(o) & np.isfinite(h.to_numpy())
                parts.append(f"shift {sh:+d} h: r {np.corrcoef(h.to_numpy()[k], o[k])[0, 1]:.4f}, "
                             f"MAE {np.abs(h.to_numpy()[k] - o[k]).mean():.3f}")
            print(f"    {col}: " + " | ".join(parts) + f"  (n = {int(k.sum())} h)")


if __name__ == "__main__":
    main()

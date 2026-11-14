"""week_screen.py - 7 MVA undervoltage screen from full-week C0 and C1 runs
(release R6). Scores expectation E1 where both runs exist and replays the
released front end (vr_frontend.py) over each C1 trace to show, day by day,
where undervoltage would engage C2 and C3 - the evidence for or against a
Gate 3b. Read-only: never writes results.

Runs looked for in OpenDSS_CSV_Exports\\results (this release's prefix):
    CH5R?_C0_pv<P>_src7_results.csv and CH5R?_C1_pv<P>_src7_results.csv
Two-week runs (R7, --weeks 2): E1 is scored on WEEK 1 only (minutes
1440-11519), as registered; week 2 (minutes 11520-21599) is reported
separately as the declared replication.
Usage: python week_screen.py [--pv 1 6] [--weeks 2] [--smoke] [results_dir]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
from vr_frontend import FrontEndConfig, SupervisoryFrontEnd  # noqa: E402

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]


def uv_blocks(df):
    v = df[[f"v_{b}" for b in BUSES]] * 250.0
    means = v.groupby((df["minute"] // 10).to_numpy()).mean()
    return int((means < 216.0).any(axis=1).sum())


def replay(df):
    fe = SupervisoryFrontEnd(FrontEndConfig())
    st = [fe.step({b: float(r[f"v_{b}"]) for b in BUSES}).state for _, r in df.iterrows()]
    return pd.Series(st, index=df.index)


DAYS = ["Sun 1 Jan (spin-up)", "Mon 2 Jan", "Tue 3 Jan", "Wed 4 Jan", "Thu 5 Jan",
        "Fri 6 Jan", "Sat 7 Jan", "Sun 8 Jan", "Mon 9 Jan", "Tue 10 Jan", "Wed 11 Jan",
        "Thu 12 Jan", "Fri 13 Jan", "Sat 14 Jan", "Sun 15 Jan"]
WEEK1 = (1440, 11520)
WEEK2 = (11520, 21600)


def in_week(df, w):
    return df[(df["minute"] >= w[0]) & (df["minute"] < w[1])]


def e1_line(b0, b1, label):
    if b0 == 0:
        return f"  {label}: not evaluable (C0 has no statutory undervoltage block)"
    r = (b0 - b1) / b0
    return (f"  {label}: C1 removes {100 * r:.1f} % of C0's blocks ({b0} -> {b1}); "
            f">= 90 %: {'MET' if r >= 0.90 else 'NOT MET'}")


def hhmm(m):
    m = int(m) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", nargs="?", default=None)
    ap.add_argument("--pv", nargs="+", default=["1", "6"])
    ap.add_argument("--smoke", action="store_true", help="screen smoke runs instead (testing)")
    ap.add_argument("--weeks", type=int, choices=(1, 2), default=1)
    ap.add_argument("--release", default=None, help="run prefix release, e.g. R6")
    a = ap.parse_args()
    m = ch5_guard.require(__file__)
    rel = (a.release or m["release"].split("-")[-1]).upper()
    out = Path(a.results_dir) if a.results_dir else HERE / "OpenDSS_CSV_Exports" / "results"
    suf = "_smoke" if a.smoke else ("_w2" if a.weeks == 2 else "")
    print(f"7 MVA undervoltage screen, runs CH5{rel}_*_pv<P>_src7{suf} in {out}")
    found = False
    for pv in a.pv:
        runs = {}
        for kind in ("C0", "C1"):
            p = out / f"CH5{rel}_{kind}_pv{pv}_src7{suf}_results.csv"
            mp = out / f"CH5{rel}_{kind}_pv{pv}_src7{suf}_meta.json"
            if p.is_file() and mp.is_file() and json.loads(mp.read_text()).get("status") == "complete":
                runs[kind] = pd.read_csv(p)
        if not runs:
            print(f"\nPV x{pv}: no complete runs found")
            continue
        found = True
        print(f"\nPV x{pv}")
        for kind, df in runs.items():
            vmin = df[[f"v_{b}" for b in BUSES]].min(axis=1) * 250.0
            q = df["inv_q_kvar"].max() if "inv_q_kvar" in df else float("nan")
            print(f"  {kind}: {len(df)} logged min, lowest {vmin.min():.1f} V, "
                  f"{int((vmin < 222).sum())} min below 222 V, {int((vmin < 216).sum())} below 216 V, "
                  f"statutory UV blocks {uv_blocks(df)}, max inverter Q {q:.0f} kvar")
        if "C0" in runs and "C1" in runs:
            if a.weeks == 2 and not a.smoke:
                print(e1_line(uv_blocks(in_week(runs["C0"], WEEK1)), uv_blocks(in_week(runs["C1"], WEEK1)),
                              "E1 (scored, week 1)"))
                print(e1_line(uv_blocks(in_week(runs["C0"], WEEK2)), uv_blocks(in_week(runs["C1"], WEEK2)),
                              "E1 replication (week 2, declared, not scored)"))
            else:
                print(e1_line(uv_blocks(runs["C0"]), uv_blocks(runs["C1"]), "E1"))
        if "C1" in runs:
            df = runs["C1"]
            st = replay(df)
            uv = df["minute"][st == "UNDERVOLTAGE"]
            share = len(uv) / max(1, len(df))
            print(f"  front-end replay on C1 (no supervisory action): UNDERVOLTAGE {len(uv)} min "
                  f"({100 * share:.2f} % of logged minutes)")
            for d, g in uv.groupby(uv // 1440):
                print(f"    {DAYS[int(d)] if int(d) < len(DAYS) else int(d)}: {len(g)} min, {hhmm(g.min())}-{hhmm(g.max())}"
                      + ("  <- candidate Gate 3b window (>= 30 min)" if len(g) >= 30 else ""))
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())

"""r14_smoke_check.py - Checks the smoke runs (R16_GUIDE.md, Part 2, step 5)
before the G2B campaign starts. Read-only: it reads run files and the EPW.
(The file keeps its R14 name; R15 revised its smoke list and checks, because
every run now starts on 1 January; R16 added C4xM and the identity checks.)

Smoke runs checked (R16): C4, C4xM and C4OPT in January; C0 and C4 in the
summer test period (23 simulated days each, logged day Mon 23 Jan 2023).

Identity checks (R16). R16 changes only the order of C4's levers in
undervoltage (storage before service curtailment), so three smoke runs must
reproduce an R15 smoke run bit for bit (engine results and side log), when
that R15 run is in the results folder:
  - C4xM, 7 MVA, PV x1, January: R15's C4 run (C4xM is the R15 order);
  - C4OPT, 25 MVA, PV x9, January: R15's C4OPT run (no undervoltage minute,
    so the new order is never used);
  - C0, 7 MVA, PV x1, summer: R15's C0 run (C0 has no supervisory layer).
A difference is a failure (engine results, side log without its "kind"
column, and the run records' warm-up and SoC at log start, as
carryover_check compares them). A missing or incomplete R15 run is reported
as "identity not checked", counted on its own line, not failed.

For each smoke run it checks
  1. metadata: complete, made by the installed release, with the period,
     sensing, run window (start at minute 0) and declared FMU stop that
     run_ch5.py should have set;
  2. results: exactly the logged day (1,440 rows, first and last minute);
  3. twins: no frozen or missing zone temperature (ch5_analysis.twin_freeze);
  4. weather: the outdoor temperature the SBRC twin logged follows the EPW's
     dry-bulb temperature on the run's own date (hourly means; best of lags
     -1, 0, +1 h; correlation >= 0.90 and largest difference <= 2.0 degC).
     This is a screen, not a proof that the FMU reads this EPW file.
  5. C4 kinds: the C4 columns are in the side log, the decide() timing is
     recorded, sensing fell back to the step-5 voltages on the first minute
     only, and C4OPT had no solver failure; for information, the logged day's
     EV energy not delivered and responsive load shed;
  6. the identity checks above.
It also prints each run's minutes per simulated day and, from the runs of
10 or more simulated days (the summer-period smokes; in the 2-day January
smokes the fixed start-up time dominates), the expected time of a two-week
run in each period (all start on 1 January).

Usage: python r14_smoke_check.py [results_dir] --epw <path to the 2023 EPW>
Exit 0 if every run present passes; 1 otherwise; runs not yet made are listed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
import run_ch5  # noqa: E402
from carryover_check import first_difference  # noqa: E402

SMOKE = [("C4", 1, "7", "jan"), ("C4xM", 1, "7", "jan"), ("C4OPT", 9, "25", "jan"),
         ("C0", 1, "7", "feb"), ("C4", 1, "7", "feb")]
# R16 identity checks: smoke run -> the R15 smoke run it must reproduce
SAME_AS_R15 = {("C4xM", 1, "7", "jan"): ("C4", 1, "7", "jan"),
               ("C4OPT", 9, "25", "jan"): ("C4OPT", 9, "25", "jan"),
               ("C0", 1, "7", "feb"): ("C0", 1, "7", "feb")}
DAY0 = dt.date(2023, 1, 1)


def read_epw(path: Path) -> pd.Series:
    rows = pd.read_csv(path, skiprows=8, header=None, usecols=[0, 1, 2, 3, 6])
    rows.columns = ["y", "mo", "d", "h", "tdb"]
    idx = [(dt.date(2023, int(m), int(d)) - DAY0).days * 24 + int(h) - 1 for m, d, h in
           zip(rows.mo, rows.d, rows.h)]
    return pd.Series(rows.tdb.to_numpy(dtype=float), index=idx)   # hour index from 1 Jan 00:00 (hour-ending h)


def weather(df: pd.DataFrame, epw: pd.Series, day: int):
    t = df[["minute", "t_out_sbrc"]].dropna()
    hourly = t.groupby(t.minute // 60)["t_out_sbrc"].mean()
    hv = hourly.to_numpy(dtype=float)
    best = None
    for lag in (-1, 0, 1):
        e = epw.reindex(hourly.index + lag).to_numpy(dtype=float)
        ok = np.isfinite(e) & np.isfinite(hv)
        if ok.sum() < 20:
            continue
        r = float(np.corrcoef(hv[ok], e[ok])[0, 1])
        mx = float(np.abs(hv[ok] - e[ok]).max())
        if best is None or r > best[1]:
            best = (lag, r, mx)
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", nargs="?", default=None)
    ap.add_argument("--epw", required=True)
    a = ap.parse_args()
    m = ch5_guard.require(__file__)
    import ch5_analysis as A
    out = Path(a.results_dir) if a.results_dir else HERE / "OpenDSS_CSV_Exports" / "results"
    epw = read_epw(Path(a.epw))
    n_pass, n_fail, missing, rates = 0, 0, [], []
    ident = {"identical": 0, "different": 0, "not checked": 0}
    for kind, pv, src, period in SMOKE:
        name = run_ch5.run_tag(m["release"], kind, pv, src, 1, True, period=period)
        f_meta, f_res, f_log = (out / f"{name}_{s}" for s in ("meta.json", "results.csv", "ch5log.csv"))
        if not f_meta.is_file():
            missing.append(name)
            continue
        meta = json.loads(f_meta.read_text())
        days, stop, log_from, _ = run_ch5.window(1, True, period)
        start = run_ch5.start_minute(period)
        problems = []
        if meta.get("status") != "complete":
            problems.append(f"status {meta.get('status')}")
        if meta.get("release") != m["release"]:
            problems.append(f"release {meta.get('release')} (installed: {m['release']})")
        fdays = (meta.get("horizon_fixes") or {}).get("fmu_declared_stop_days")
        if fdays != run_ch5.fmu_declared_days(period):
            problems.append(f"declared FMU stop {fdays} d (expected {run_ch5.fmu_declared_days(period)} d)")
        sim = meta.get("sim", {})
        if (sim.get("start_min"), sim.get("stop_min"), sim.get("log_from_min"), sim.get("days")) != \
                (start, stop, log_from, days):
            problems.append(f"window {sim}")
        if meta.get("sensing") != run_ch5.sensing_of(kind):
            problems.append(f"sensing {meta.get('sensing')}")
        df = pd.read_csv(f_res)
        if len(df) != 1440 or int(df.minute.iloc[0]) != log_from or int(df.minute.iloc[-1]) != stop - 1:
            problems.append(f"rows {len(df)}, minutes {df.minute.iloc[0]}-{df.minute.iloc[-1]}")
        tf = A.twin_freeze(df)
        if tf["frozen_from"] is not None:
            problems.append(f"twin frozen or missing from minute {tf['frozen_from']}")
        day = log_from // 1440
        best = weather(df, epw, day)
        wtxt = "no weather column" if best is None else \
            f"weather vs EPW {DAY0 + dt.timedelta(days=day)}: r {best[1]:.3f} at lag {best[0]:+d} h, max diff {best[2]:.1f} degC"
        if best is None or best[1] < 0.90 or best[2] > 2.0:
            problems.append("weather does not follow the EPW on the run's date")
        wall = meta.get("wall_clock_min")
        if isinstance(wall, (int, float)) and days:
            if days >= 10:
                rates.append(wall / days)
            wtxt += f"; {wall / days:.2f} min per simulated day"
        extra = ""
        if kind in run_ch5.C4_KINDS:
            log = pd.read_csv(f_log, nrows=5)
            need = {"c4_direction", "c4_vunc_min_v", "c4_r_uv_v", "c4_r_pv_v", "c4_ff_alpha", "c4_s_kw"}
            if not need <= set(log.columns):
                problems.append(f"side log lacks {sorted(need - set(log.columns))}")
            c4 = meta.get("c4", {})
            tm = c4.get("decide_timing", {})
            if not tm:
                problems.append("no decide() timing")
            if meta.get("sensing_fallback_minutes") != 1:
                problems.append(f"sensing fallbacks {meta.get('sensing_fallback_minutes')} (expected 1)")
            if kind == "C4OPT" and c4.get("opt_failures", 1) != 0:
                problems.append(f"C4OPT solver failures {c4.get('opt_failures')}")
            evu, eva = df.ev_uncontrolled_kw.sum() / 60.0, df.ev_actual_kw.sum() / 60.0
            extra = (f"; decide() mean {tm.get('mean_ms')} ms, p99 {tm.get('p99_ms')} ms, max {tm.get('max_ms')} ms; "
                     f"states {meta.get('logged_state_minutes')}; EV not delivered {evu - eva:.1f} kWh "
                     f"({100.0 * (evu - eva) / evu if evu > 0 else 0.0:.1f} %), load shed "
                     f"{df.resp_dr_kw.sum() / 60.0:.1f} kWh")
        ref = SAME_AS_R15.get((kind, pv, src, period))
        if ref is not None:
            rname = run_ch5.run_tag("CH5-R15", ref[0], ref[1], ref[2], 1, True, period=ref[3])
            rfiles = {suf: out / f"{rname}_{suf}" for suf in ("results.csv", "ch5log.csv", "meta.json")}
            rmeta = json.loads(rfiles["meta.json"].read_text()) if rfiles["meta.json"].is_file() else {}
            if not all(f.is_file() for f in rfiles.values()) or rmeta.get("status") != "complete":
                ident["not checked"] += 1
                extra += f"; identity not checked ({rname} missing or incomplete in the folder)"
            else:
                dif = None
                for suf in ("results.csv", "ch5log.csv"):
                    # the side log's "kind" column names the controller (C4 vs C4xM); not a result
                    a_, b_ = (pd.read_csv(out / f"{n}_{suf}").drop(columns=["kind"], errors="ignore")
                              for n in (rname, name))
                    d_ = first_difference(a_, b_)
                    if d_:
                        dif = f"{suf}: {d_}"
                        break
                if dif is None:
                    for k in ("warmup", "soc_at_log_start_pct"):
                        if rmeta.get(k) != meta.get(k):
                            dif = f"meta {k} differs"
                            break
                if dif:
                    ident["different"] += 1
                    problems.append(f"differs from {rname} ({dif})")
                else:
                    ident["identical"] += 1
                    extra += f"; identical to {rname}"
        ok = not problems
        n_pass += ok
        n_fail += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}  ({meta.get('wall_clock_min')} min)  {wtxt}{extra}"
              + ("" if ok else f"\n      problems: {problems}"))
    for n in missing:
        print(f"TODO  {n}  (not run yet)")
    if rates:
        lo, hi = min(rates), max(rates)
        print("Expected time of one two-week run (all start on 1 January), from these smoke runs:")
        for per in run_ch5.PERIODS:
            d = run_ch5.window(2, False, per)[0]
            print(f"  {per}: {d} simulated days, about {lo * d / 60:.1f} to {hi * d / 60:.1f} h")
    print(f"Identity checks (R16 against R15): {ident['identical']} identical, {ident['different']} different, "
          f"{ident['not checked']} not checked")
    print("=" * 74)
    print(f"Smoke check: {n_pass} passed, {n_fail} failed, {len(missing)} not run")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

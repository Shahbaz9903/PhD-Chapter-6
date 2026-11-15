"""Gates 2 and 4 of registration Part 0, scored from Chapter 5 logs of the development fortnight D (read only).

Run through ch6_gates.py:
    python ch6_gates.py 2 --part0-deposited
    python ch6_gates.py 4 --part0-deposited
The flag is the author's statement that Part 0 is on OSF; without it nothing is read (gate2 and gate4
refuse to run unless called with deposited=True).

Gate 2 (common random numbers). ev_uncontrolled_kw of three runs of D at 7 MVA, PV x1, seed 42 (C1, C4 at
222 V, C4 at 220 V). Pass: identical in every logged minute (largest absolute difference exactly 0).

Gate 4 (battery model). For each battery, the planner's energy equation with one efficiency,
    stored energy += eta * charge energy,   stored energy -= discharge energy / eta,   eta = 0.95,
is run open loop for 24 hours from the logged state of charge, on the logged one-minute power of the C4 run
of D at 222 V, and compared with the logged state of charge 24 hours later. Starts are every 15 minutes with
the whole 24 hours inside D (1,248 starts; a start needs the state of charge at the end of the minute before
it, so the first start is 15 minutes into D). Pass: 95th percentile of the absolute error at most 2 % of
capacity for every battery. Readings of the registered text that this file fixes (CH6_RECORD.md, C-23):
power is the results column bess_<name>_kw (the command the engine integrated), state of charge is
bess_<name>_soc (logged at the end of the same minute), the error is taken at the 24-hour point, capacity is
the engine's kwh_rated, and the percentile is an observed value on the high side.
Reported beside it, with no pass mark: the same error when the power is first averaged over the planner's
15-minute steps, which is what the planner's model works with; and the number of clamp minutes (state of
charge moved, logged power zero), because the engine zeroes the logged command when it stops a battery at a rail.

Gate 4 also prints the corridor half-width (no pass mark; C-24): per battery, the 95th percentile over every
4-hour window inside D of |energy moved beyond the schedule| = |sum of (bess_<name>_kw - bess_<name>_bg_kw)| / 60
(kWh at the terminals, no efficiency applied), pooled over the C4 runs of D at 218, 220, 222 and 224 V.
"""
import os

import numpy as np
import pandas as pd

import ch6_runs
from ch6_fortnights import ALL

ETA = 0.95
HORIZON_MIN = 1440
START_STEP_MIN = 15
PASS_PCT = 2.0
WINDOW_MIN = 240
C1_RUN = "CH5R17P_C1_pv1_src7_w2"


def _window(df, cols):
    w = ALL["D"]
    d = df[(df["minute"] >= w["start_min"]) & (df["minute"] < w["end_min"])].sort_values("minute")
    if len(d) != w["end_min"] - w["start_min"] or d["minute"].duplicated().any() or \
            not np.array_equal(d["minute"].to_numpy(), np.arange(w["start_min"], w["end_min"])):
        raise ValueError("the file does not hold every minute of D exactly once")
    for c in cols:
        if not np.isfinite(d[c].to_numpy(float)).all():
            raise ValueError("non-finite values in " + c)
    return d


def ev_identity(series):
    """series: {run name: array of ev_uncontrolled_kw over D}. Returns (largest absolute difference, pass)."""
    names = sorted(series)
    if len(names) < 2:
        raise ValueError("gate 2 needs at least two runs")
    ref = np.asarray(series[names[0]], float)
    if not np.isfinite(ref).all():
        raise ValueError("non-finite EV demand in " + names[0])
    worst = 0.0
    for n in names[1:]:
        x = np.asarray(series[n], float)
        if x.shape != ref.shape:
            raise ValueError("runs differ in length")
        if not np.isfinite(x).all():
            raise ValueError("non-finite EV demand in " + n)
        worst = max(worst, float(np.max(np.abs(x - ref))))
    return worst, worst == 0.0


def stored_change_kwh(kw, minutes_per_step=1.0, eta=ETA):
    """Change of stored energy per step for power kw (discharge positive), the planner's equation."""
    e = np.asarray(kw, float) * minutes_per_step / 60.0
    return np.where(e > 0, -e / eta, -e * eta)


def open_loop_errors(kw, soc_end, kwh_rated, eta=ETA, planner_steps=False):
    """Errors [% of capacity] of the 24-hour open-loop prediction, one per start.
    kw[i]: power during minute i; soc_end[i]: state of charge [%] at the end of minute i."""
    kw, soc = np.asarray(kw, float), np.asarray(soc_end, float)
    n = len(kw)
    if planner_steps:
        nb = n // START_STEP_MIN
        d = stored_change_kwh(kw[:nb * START_STEP_MIN].reshape(nb, START_STEP_MIN).mean(axis=1),
                              START_STEP_MIN, eta)
        d = np.repeat(d / START_STEP_MIN, START_STEP_MIN)          # spread back over the minutes
    else:
        d = stored_change_kwh(kw, 1.0, eta)
    cum = np.concatenate([[0.0], np.cumsum(d)])                     # cum[i] = change over minutes 0..i-1
    starts = np.arange(START_STEP_MIN, n - HORIZON_MIN + 1, START_STEP_MIN)
    pred_pct = soc[starts - 1] + 100.0 * (cum[starts + HORIZON_MIN] - cum[starts]) / kwh_rated
    return pred_pct - soc[starts + HORIZON_MIN - 1]


def p95(x):
    return float(np.percentile(np.abs(np.asarray(x, float)), 95.0, method="higher"))


def beyond_schedule_windows(kw, bg):
    """|energy moved beyond the schedule| [kWh] in every 4-hour window of the series."""
    x = (np.asarray(kw, float) - np.asarray(bg, float)) / 60.0
    cum = np.concatenate([[0.0], np.cumsum(x)])
    return np.abs(cum[WINDOW_MIN:] - cum[:-WINDOW_MIN])


def clamp_minutes(kw, soc_end):
    """Minutes in which the state of charge moved although the logged power is zero. The engine zeroes the
    logged command in a minute in which it stops a battery at a rail, so such a minute's energy is missing
    from the log and shows up as model error (up to about 1 % of capacity per minute at rated power)."""
    kw, soc = np.asarray(kw, float), np.asarray(soc_end, float)
    return int(np.sum((np.abs(kw[1:]) < 1e-3) & (np.abs(np.diff(soc)) > 1e-9)))


def _find(out_dir, names, suffixes):
    """First name that has every one of the files, so results and side log always belong to one run."""
    for n in names:
        if all(os.path.isfile(os.path.join(out_dir, n + s)) for s in suffixes):
            return n
    return None


def _need(deposited):
    if deposited is not True:
        raise PermissionError("gates 2 and 4 are scored only after registration Part 0 is on OSF")


def gate2(out_dir, deposited=False):
    _need(deposited)
    rn = ch6_runs.reused_names()
    runs = {"C1": (C1_RUN,), "C4 222 V": rn["C4_D_uv222"], "C4 220 V": rn["C4_D_uv220"]}
    series = {}
    for label, names in runs.items():
        n = _find(out_dir, names, ("_results.csv",))
        if n is None:
            print("gate 2: NOT SCORED, %s (%s) is not in %s" % (label, " or ".join(names), out_dir))
            return 2
        df = pd.read_csv(os.path.join(out_dir, n + "_results.csv"), usecols=["minute", "ev_uncontrolled_kw"])
        series[n] = _window(df, ["ev_uncontrolled_kw"])["ev_uncontrolled_kw"].to_numpy(float)
        print("gate 2: %-9s %s  (%d minutes, %.1f kWh uncontrolled EV demand)"
              % (label, n, len(series[n]), series[n].sum() / 60.0))
    worst, ok = ev_identity(series)
    print("gate 2: largest absolute difference %.17g kW" % worst)
    print("gate 2: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def gate4(out_dir, engine_path, deposited=False):
    """Return code: 0 pass, 1 fail, 2 not scored, 3 pass mark met but the corridor half-width not computed."""
    _need(deposited)
    from ch6_engine_read import battery_configs
    cfgs = battery_configs(engine_path)
    if len(cfgs) == 0:
        raise ValueError("the engine defines no battery")
    if any(abs(c["eta"] - ETA) > 0 for c in cfgs):
        print("gate 4: note, the engine's efficiencies are %s; the planner uses %.2f for all"
              % (sorted({c["eta"] for c in cfgs}), ETA))
    rn = ch6_runs.reused_names()
    main = _find(out_dir, rn["C4_D_uv222"], ("_results.csv",))
    if main is None:
        print("gate 4: NOT SCORED, the C4 run of D at 222 V is not in %s" % out_dir)
        return 2
    cols = ["minute"] + ["%s_%s" % (c["name"].lower(), k) for c in cfgs for k in ("kw", "soc")]
    d = _window(pd.read_csv(os.path.join(out_dir, main + "_results.csv"), usecols=cols), cols[1:])
    print("gate 4: run %s, efficiency %.2f, %d-minute horizon, starts every %d minutes"
          % (main, ETA, HORIZON_MIN, START_STEP_MIN))
    print("%-15s %9s %7s %12s %12s %14s %14s" % ("battery", "capacity", "starts", "p95 |err| %", "max |err| %",
                                                   "15-min p95 %", "clamp minutes"))
    ok = True
    for c in cfgs:
        p = c["name"].lower()
        e1 = open_loop_errors(d[p + "_kw"], d[p + "_soc"], c["kwh_rated"])
        e15 = open_loop_errors(d[p + "_kw"], d[p + "_soc"], c["kwh_rated"], planner_steps=True)
        ok = ok and p95(e1) <= PASS_PCT
        print("%-15s %9.0f %7d %12.4f %12.4f %14.4f %14d" % (c["name"], c["kwh_rated"], len(e1), p95(e1),
                                                             float(np.max(np.abs(e1))), p95(e15),
                                                             clamp_minutes(d[p + "_kw"], d[p + "_soc"])))
    print("gate 4: pass mark p95 at most %.1f %% of capacity for every battery: %s" % (PASS_PCT, "PASS" if ok else "FAIL"))
    # corridor half-width
    pooled, used = {c["name"]: [] for c in cfgs}, []
    for t in ch6_runs.TARGETS:
        n = main if t == 222 else _find(out_dir, rn["C4_D_uv%d" % t], ("_results.csv", "_ch5log.csv"))
        if n is None or not os.path.isfile(os.path.join(out_dir, n + "_ch5log.csv")):
            print("corridor half-width: NOT COMPUTED, the C4 run of D at %d V lacks its results or side log" % t)
            return 3 if ok else 1
        kwc = [c["name"].lower() + "_kw" for c in cfgs]
        r = _window(pd.read_csv(os.path.join(out_dir, n + "_results.csv"), usecols=["minute"] + kwc), kwc)
        bgc = [c["name"].lower() + "_bg_kw" for c in cfgs]
        g = _window(pd.read_csv(os.path.join(out_dir, n + "_ch5log.csv"), usecols=["minute"] + bgc), bgc)
        used.append(n)
        for c in cfgs:
            p = c["name"].lower()
            pooled[c["name"]].append(beyond_schedule_windows(r[p + "_kw"], g[p + "_bg_kw"]))
    print("corridor half-width (no pass mark), pooled over %s" % ", ".join(used))
    print("%-15s %12s %14s   %s" % ("battery", "p95 kWh", "% of capacity", "p95 kWh at 218, 220, 222, 224 V"))
    for c in cfgs:
        w = pooled[c["name"]]
        allw = np.concatenate(w)
        hw = float(np.percentile(allw, 95.0, method="higher"))
        print("%-15s %12.2f %14.2f   %s" % (c["name"], hw, 100.0 * hw / c["kwh_rated"],
                                            ", ".join("%.2f" % float(np.percentile(x, 95.0, method="higher")) for x in w)))
    return 0 if ok else 1

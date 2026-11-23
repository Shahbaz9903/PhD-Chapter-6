"""Gates 1a, 2 and 4 of registration Part 0, scored from Chapter 5 logs of the development fortnight D (read only).

Run through ch6_gates.py:
    python ch6_gates.py 2 --part0-deposited
    python ch6_gates.py 4 --part0-deposited
    python ch6_gates.py 1a --part0-deposited --addendum2-deposited
The flags are the author's statements that Part 0, and for gate 1a its second addendum, are on OSF; without
them nothing is read (the gate functions refuse to run unless called with deposited=True).

Gate 1a (the linear voltage model across two runs; method in docs/REGISTRATION_PART0_ADDENDUM2.md). The C4
run of D at 222 V and the paired C1 run differ only in what the controller did. For every minute and bus,
    error = (V of the C4 run - sum over levers of K[bus, lever] * (injection in C4 - injection in C1)) - V of the C1 run,
with K the cell's measured matrix (ch6_kmap.py) and every lever taken from the two results files. The first
bracket is the no-action voltage reconstructed from the C4 run; C1 is the no-action plant.
Registered verdict (Part 0): at every bus the median absolute error is at most 0.5 V and the 95th percentile
at most 1.5 V, over all minutes. Design reading (second addendum): the same marks on the active minutes of
each bus (predicted change of at least 0.25 V), because minutes with equal levers score zero error whatever
the matrix. If either reading misses the marks, the response fixed in the addendum is applied once: a gain
per bus and volt-var regime of the C1 voltage, fitted on D and scored in sample. Diagnostics with no pass
mark are printed beside it, and every scoring is recorded by ch6_gates.py.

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
        raise PermissionError("gates 1a, 2 and 4 are scored only after registration Part 0 is on OSF")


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


# ------------------------------------------------------------------------------------------------ gate 1a
G1A_MEDIAN_V, G1A_P95_V = 0.5, 1.5        # pass marks of Part 0
G1A_ACTIVE_V, G1A_MIN_CELL = 0.25, 100    # "active": predicted change of at least this size; cells and readings need this many minutes
C0_RUNS = ("CH5R17P_C0_pv1_src7_w2", "CH5R11_C0_pv1_src7_w2")   # the plant without Layer 1; a diagnostic only, used if a
#                                         file is there. The run on the author's PC is the second, made by release CH5-R11.
VV_FULL_V, VV_ZERO_V, VV_DEAD_END_V = 207.0, 220.0, 240.0       # the simulator's volt-var curve
REGIME_NAMES = ("at or below 207 V", "207 to 220 V", "220 V or above")
PAIR_COLS = (("ev_uncontrolled_kw", "uncontrolled EV demand"), ("resp_base_kw", "responsive load before shedding"),
             ("pv_total_kw", "available PV"))
DIAG_COLS = ("inv_q_kvar", "pv_curtail_kw", "sbrc_hvac_kw", "ent1_hvac_kw", "t_out_sbrc")   # printed only; may be missing
ADDENDUM2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "REGISTRATION_PART0_ADDENDUM2.md")


def high(x, q):
    """q-th percentile of |x| as an observed value on the high side."""
    return float(np.percentile(np.abs(np.asarray(x, float)), q, method="higher"))


def predicted_change(inj_ctl, inj_ref, K):
    """(N, B) volts: K times the lever difference between two runs."""
    return (np.asarray(inj_ctl, float) - np.asarray(inj_ref, float)) @ np.asarray(K, float).T


def recon_error(v_ctl, v_ref, pred, gain=None):
    """(N, B) volts: reconstructed no-action voltage of the controlled run minus the reference run's voltage.
    gain, if given, is an (N, B) factor on the predicted change."""
    pred = np.asarray(pred, float) if gain is None else np.asarray(pred, float) * np.asarray(gain, float)
    return (np.asarray(v_ctl, float) - pred) - np.asarray(v_ref, float)


def regimes(v_ref):
    """0 at or below 207 V, 1 between, 2 at 220 V or above (the reference run's voltage at that bus and minute)."""
    v = np.asarray(v_ref, float)
    return np.where(v <= VV_FULL_V, 0, np.where(v < VV_ZERO_V, 1, 2))


def fit_gains(observed, pred, reg):
    """Per bus and regime: least squares through the origin of the observed voltage difference on the predicted
    one (slope = sum(pred * observed) / sum(pred * pred)), over the minutes of that regime with
    |predicted| >= G1A_ACTIVE_V. A cell with fewer than G1A_MIN_CELL such minutes keeps the gain 1.
    Returns (gains (3, B), counts (3, B))."""
    observed, pred, reg = np.asarray(observed, float), np.asarray(pred, float), np.asarray(reg)
    B = pred.shape[1]
    g, n = np.ones((3, B)), np.zeros((3, B), int)
    for r in range(3):
        for b in range(B):
            m = (reg[:, b] == r) & (np.abs(pred[:, b]) >= G1A_ACTIVE_V)
            n[r, b] = int(m.sum())
            if n[r, b] >= G1A_MIN_CELL:
                g[r, b] = float(np.dot(pred[m, b], observed[m, b]) / np.dot(pred[m, b], pred[m, b]))
    return g, n


def gain_field(gains, reg):
    """(N, B) gain of each minute and bus from the (3, B) table."""
    reg = np.asarray(reg)
    return np.asarray(gains, float)[reg, np.arange(reg.shape[1])[None, :]]


def bus_stats(err, active=None):
    """Per bus: (median |error|, 95th percentile |error|, mean signed error, largest |error|, minutes used).
    active, if given, is an (N, B) mask of the minutes used at each bus; a bus with none gets NaN values."""
    err = np.asarray(err, float)
    rows = []
    for b in range(err.shape[1]):
        e = err[:, b] if active is None else err[np.asarray(active)[:, b], b]
        if len(e) == 0:
            rows.append((float("nan"), float("nan"), float("nan"), float("nan"), 0))
        else:
            rows.append((high(e, 50.0), high(e, 95.0), float(e.mean()), float(np.abs(e).max()), int(len(e))))
    return rows


def meets(rows, min_n=1):
    """The two pass marks at every bus; a bus with fewer than min_n minutes does not meet them."""
    return all(r[4] >= min_n and r[0] <= G1A_MEDIAN_V and r[1] <= G1A_P95_V for r in rows)


def _sha_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _meta_check(out_dir, name, controller):
    """The run must be a complete run of the stated controller at 7 MVA, PV x1, EV seed 42. Returns its release."""
    import json
    p = os.path.join(out_dir, name + "_meta.json")
    if not os.path.isfile(p):
        raise ValueError("%s has no metadata file" % name)
    try:
        with open(p, "r", encoding="utf-8") as f:
            m = json.load(f)
        got = (m.get("status"), m.get("controller"), str((m.get("source") or {}).get("label")), float(m.get("pv_scale")),
               int(m.get("ev_seed")))
    except (OSError, ValueError, TypeError, AttributeError) as e:
        raise ValueError("the metadata of %s cannot be read (%s)" % (name, e))
    want = ("complete", controller, "7", 1.0, 42)
    if got != want:
        raise ValueError("%s is not a complete %s run at 7 MVA, PV x1, EV seed 42 (status, controller, source, PV, seed: %s)"
                         % (name, controller, got))
    return str(m.get("release"))


def _read_run(out_dir, name, K):
    import ch6_kmap
    path = os.path.join(out_dir, name + "_results.csv")
    have = set(pd.read_csv(path, nrows=0).columns)
    vcols = ["v_%s" % b for b in K["buses"]]
    kwc = [c for c in ch6_kmap.columns_needed(K["levers"]) if c.startswith("bess_")]
    need = vcols + ch6_kmap.columns_needed(K["levers"]) + [c for c, _ in PAIR_COLS]
    lack = [c for c in ["minute"] + need if c not in have]
    if lack:
        raise ValueError("%s lacks the column(s) %s" % (name, ", ".join(lack)))
    extra = [c for c in list(DIAG_COLS) + [c[:-3] + "_soc" for c in kwc] if c in have and c not in need]
    d = _window(pd.read_csv(path, usecols=["minute"] + need + extra), need)
    if (d["resp_dr_kw"].to_numpy(float) < 0.0).any():
        raise ValueError("resp_dr_kw of %s is negative somewhere; the sign convention of ch6_kmap does not hold" % name)

    def col(c):
        return d[c].to_numpy(float) if c in d else np.full(len(d), np.nan)

    clamps = sum(clamp_minutes(d[c], d[c[:-3] + "_soc"]) for c in kwc if c[:-3] + "_soc" in d
                 and np.isfinite(d[c[:-3] + "_soc"].to_numpy(float)).all())
    return {"name": name, "v": d[vcols].to_numpy(float) * 250.0, "inj": ch6_kmap.injections(d, K["levers"]),
            "pair": {c: d[c].to_numpy(float) for c, _ in PAIR_COLS}, "diag": {c: col(c) for c in DIAG_COLS},
            "clamps": int(clamps), "sha": _sha_file(path)}


def _paired(a, b):
    """The two runs must have had the same uncontrolled inputs, or they are not a pair."""
    for key, what in PAIR_COLS:
        if float(np.max(np.abs(a["pair"][key] - b["pair"][key]))) != 0.0:
            raise ValueError("%s differs between %s and %s; they are not a pair" % (what, a["name"], b["name"]))


def _nanmean(x):
    x = np.asarray(x, float)
    return float(np.nanmean(x)) if np.isfinite(x).any() else float("nan")


def _print_bus_table(title, buses, rows, min_n=1):
    print(title)
    print("   %-5s %9s %14s %14s %12s %12s" % ("bus", "minutes", "median |err| V", "p95 |err| V", "mean err V", "max |err| V"))
    for b, r in zip(buses, rows):
        flag = "" if meets([r], min_n) else ("   too few minutes" if r[4] < min_n else "   above the mark")
        print("   %-5s %9d %14.3f %14.3f %12.3f %12.3f%s" % (b, r[4], r[0], r[1], r[2], r[3], flag))


def _as_dict(buses, rows):
    def num(x):
        return None if not np.isfinite(x) else float(x)
    return {b: {"median_abs_v": num(r[0]), "p95_abs_v": num(r[1]), "mean_v": num(r[2]), "max_abs_v": num(r[3]), "minutes": r[4]}
            for b, r in zip(buses, rows)}


def gate1a(out_dir, engine_path, deposited=False, addendum2=False, version=None):
    """Returns (code, detail).
    Registered verdict (Part 0, all minutes): PASS, MARK MET WITH THE REGIME GAINS (the response), or FAIL.
    Design reading (second addendum, active minutes as well): which voltage model the planner may use.
    Code: 0 registered PASS and the matrix as measured also holds on active minutes; 4 registered PASS but not
    confirmed on active minutes; 3 registered mark met only with the regime gains; 1 registered FAIL; 2 not scored."""
    _need(deposited)
    if addendum2 is not True:
        raise PermissionError("gate 1a is scored only after the second addendum to Part 0 is on OSF")
    import ch6_kmap
    from ch6_engine_read import constants
    vv = constants(engine_path, ("VV_V1", "VV_V2", "VV_V3"))
    for key, want in (("VV_V1", VV_FULL_V), ("VV_V2", VV_ZERO_V), ("VV_V3", VV_DEAD_END_V)):
        if abs(vv[key] * 250.0 - want) > 1e-9:
            raise ValueError("the engine's volt-var breakpoint %s is %.2f V, not %.0f V" % (key, vv[key] * 250.0, want))
    K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
    rn = ch6_runs.reused_names()
    names = {"C4": _find(out_dir, rn["C4_D_uv222"], ("_results.csv",)), "C1": _find(out_dir, (C1_RUN,), ("_results.csv",))}
    for label, n in names.items():
        if n is None:
            print("gate 1a: NOT SCORED, the %s run of D is not in %s" % (label, out_dir))
            return 2, {}
    rel = {k: _meta_check(out_dir, n, k) for k, n in names.items()}
    c4, c1 = _read_run(out_dir, names["C4"], K), _read_run(out_dir, names["C1"], K)
    _paired(c4, c1)
    buses, levers = K["buses"], K["levers"]
    print("gate 1a: controlled run %s (%s), no-action run %s (%s), matrix %s, %d minutes, %d buses, %d levers"
          % (c4["name"], rel["C4"], c1["name"], rel["C1"], os.path.basename(K["path"]), len(c4["v"]), len(buses), len(levers)))
    pred = predicted_change(c4["inj"], c1["inj"], K["K"])
    active = np.abs(pred) >= G1A_ACTIVE_V
    err = recon_error(c4["v"], c1["v"], pred)
    rows = bus_stats(err)
    ok = meets(rows)
    _print_bus_table("gate 1a, as registered: reconstructed no-action voltage of the C4 run minus the C1 voltage, all minutes",
                     buses, rows)
    print("gate 1a: pass mark median at most %.1f V and 95th percentile at most %.1f V at every bus: %s"
          % (G1A_MEDIAN_V, G1A_P95_V, "PASS" if ok else "FAIL"))
    rows_a = bus_stats(err, active)
    ok_a = meets(rows_a, G1A_MIN_CELL)
    print("")
    _print_bus_table("design reading (second addendum): the same on active minutes only (predicted change of at least %.2f V "
                     "at that bus;\n   minutes in which the two runs' levers are equal score zero error whatever the matrix)"
                     % G1A_ACTIVE_V, buses, rows_a, G1A_MIN_CELL)
    print("design reading with the matrix as measured: %s" % ("marks met" if ok_a else "marks NOT met"))
    detail = {"release": version, "addendum2_sha256": _sha_file(ADDENDUM2) if os.path.isfile(ADDENDUM2) else None,
              "runs": {k: {"name": v, "release": rel[k], "results_sha256": (c4 if k == "C4" else c1)["sha"]}
                       for k, v in names.items()},
              "matrix": os.path.basename(K["path"]), "matrix_sha256": _sha_file(K["path"]),
              "as_registered": _as_dict(buses, rows), "pass_as_registered": bool(ok),
              "active_minutes": _as_dict(buses, rows_a), "active_marks_met": bool(ok_a)}

    # ---- diagnostics, no pass mark
    reg = regimes(c1["v"])
    obs = c4["v"] - c1["v"]
    print("\ndiagnostics (no pass mark)")
    du = np.abs(c4["inj"] - c1["inj"])
    print("   lever difference between the runs, mean |kW| and share of minutes above 1 kW:")
    for j, lv in enumerate(levers):
        print("      %-14s %9.2f kW %8.1f %%" % (lv, du[:, j].mean(), 100.0 * (du[:, j] > 1.0).mean()))
    print("   by volt-var regime of the C1 voltage (all buses pooled):")
    print("      %-20s %10s %14s %14s %12s %14s %14s" % ("regime", "bus-min", "median |err| V", "p95 |err| V", "mean err V",
                                                         "mean pred V", "mean observed V"))
    detail["by_regime"] = {}
    for r in range(3):
        m = reg == r
        if m.any():
            vals = (int(m.sum()), high(err[m], 50.0), high(err[m], 95.0), float(err[m].mean()), float(pred[m].mean()),
                    float(obs[m].mean()))
            print("      %-20s %10d %14.3f %14.3f %12.3f %14.3f %14.3f" % ((REGIME_NAMES[r],) + vals))
            detail["by_regime"][REGIME_NAMES[r]] = dict(zip(("bus_minutes", "median_abs_v", "p95_abs_v", "mean_v", "mean_pred_v",
                                                             "mean_observed_v"), vals))
    print("   by size of the predicted change (all buses pooled):")
    for lo, hi_, lab in ((0.0, 0.25, "under 0.25 V"), (0.25, 2.0, "0.25 to 2 V"), (2.0, np.inf, "2 V or more")):
        m = (np.abs(pred) >= lo) & (np.abs(pred) < hi_)
        if m.any():
            print("      %-20s %10d %14.3f %14.3f %12.3f" % (lab, int(m.sum()), high(err[m], 50.0), high(err[m], 95.0),
                                                            float(err[m].mean())))
    lreg = regimes(c1["v"].min(axis=1)[:, None])[:, 0]
    print("   total inverter reactive power, mean kvar, by regime of the lowest C1 bus voltage:")
    for r in range(3):
        m = lreg == r
        if m.any():
            print("      %-20s %8d min   C1 %8.1f   C4 %8.1f" % (REGIME_NAMES[r], int(m.sum()), _nanmean(c1["diag"]["inv_q_kvar"][m]),
                                                               _nanmean(c4["diag"]["inv_q_kvar"][m])))
    print("   minutes with PV curtailed by Layer 1: C1 %d, C4 %d (the matrix has no PV lever)"
          % (int(np.nansum(c1["diag"]["pv_curtail_kw"] > 1e-6)), int(np.nansum(c4["diag"]["pv_curtail_kw"] > 1e-6))))
    for bld, lab in (("sbrc", "modulating"), ("ent1", "staged")):
        j = levers.index(bld + "_hvac")
        other = (-c4["inj"][:, j] - c4["diag"][bld + "_hvac_kw"]) - (-c1["inj"][:, j] - c1["diag"][bld + "_hvac_kw"])
        print("   %s building: load other than HVAC differs between the runs by at most %s kW (it is inside the lever)"
              % (lab, "%.3f" % float(np.nanmax(np.abs(other))) if np.isfinite(other).any() else "n/a"))
    dt = np.abs(c4["diag"]["t_out_sbrc"] - c1["diag"]["t_out_sbrc"])
    print("   outdoor temperature differs between the runs by at most %s degC" % ("%.4f" % float(np.nanmax(dt)) if np.isfinite(dt).any() else "n/a"))
    print("   minutes in which a battery's state of charge moved with a logged command of zero (rail clamps): C1 %d, C4 %d"
          % (c1["clamps"], c4["clamps"]))
    gains, counts = fit_gains(obs, pred, reg)
    print("   least-squares gain of the observed on the predicted change (1 = the matrix as measured; '-' = fewer than %d minutes):"
          % G1A_MIN_CELL)
    print("      %-20s %s" % ("regime", " ".join("%7s" % ("bus " + b) for b in buses)))
    for r in range(3):
        print("      %-20s %s" % (REGIME_NAMES[r], " ".join(("%7.3f" % gains[r, i]) if counts[r, i] >= G1A_MIN_CELL else "%7s" % "-"
                                                            for i in range(len(buses)))))
    detail["gains"] = {REGIME_NAMES[r]: {b: (float(gains[r, i]) if counts[r, i] >= G1A_MIN_CELL else None)
                                         for i, b in enumerate(buses)} for r in range(3)}
    gf = gain_field(gains, reg)

    # ---- the response of Part 0, applied once, when either reading misses the marks
    ok_g = ok_ga = None
    if not (ok and ok_a):
        err_g = recon_error(c4["v"], c1["v"], pred, gf)
        rows_g, rows_ga = bus_stats(err_g), bus_stats(err_g, active)
        ok_g, ok_ga = meets(rows_g), meets(rows_ga, G1A_MIN_CELL)
        print("\nresponse fixed in the second addendum: a gain per bus and volt-var regime, fitted on D.")
        print("In sample: the gains are scored below on the same minutes they were fitted on.")
        _print_bus_table("   all minutes", buses, rows_g)
        _print_bus_table("   active minutes", buses, rows_ga, G1A_MIN_CELL)
        print("with the regime gains: all minutes %s, active minutes %s"
              % ("marks met" if ok_g else "marks NOT met", "marks met" if ok_ga else "marks NOT met"))
        detail.update({"with_gains": _as_dict(buses, rows_g), "with_gains_active": _as_dict(buses, rows_ga),
                       "pass_with_gains": bool(ok_g), "active_marks_met_with_gains": bool(ok_ga), "gains_scored_in_sample": True})
    registered = "PASS" if ok else ("MARK MET WITH THE REGIME GAINS" if ok_g else "FAIL")
    few = any(r[4] < G1A_MIN_CELL for r in rows_a)
    design = "matrix as measured" if (ok and ok_a) else ("matrix with the regime gains" if (ok_g and ok_ga) else
                                                         ("no reading" if few else "neither"))
    code = (0 if ok_a else 4) if ok else (3 if ok_g else 1)
    detail.update({"registered_verdict": registered, "design_reading": design})

    # ---- the other targets of D with the gains fitted at 222 V; the plant without Layer 1
    print("\nother C4 runs of D against the same C1 run (no pass mark; gains as fitted at 222 V): worst bus,")
    print("   all minutes median, p95 | active minutes median, p95; first with the matrix as measured, then with the gains")
    detail["other_targets"] = {}
    for t in (218, 220, 224):
        n = _find(out_dir, rn["C4_D_uv%d" % t], ("_results.csv",))
        if n is None:
            print("   %d V: run not found" % t)
            continue
        try:
            _meta_check(out_dir, n, "C4")
            o = _read_run(out_dir, n, K)
            _paired(o, c1)
        except ValueError as e:
            print("   %d V: not usable (%s)" % (t, e))
            continue
        p = predicted_change(o["inj"], c1["inj"], K["K"])
        act = np.abs(p) >= G1A_ACTIVE_V
        out = {}
        for lab, g in (("as_measured", None), ("with_gains", gf)):
            e = recon_error(o["v"], c1["v"], p, g)
            out[lab] = {"all": _as_dict(buses, bus_stats(e)), "active": _as_dict(buses, bus_stats(e, act))}
        detail["other_targets"][str(t)] = {"name": n, "results_sha256": o["sha"], **out}

        def worst(d, k):
            xs = [v[k] for v in d.values() if v[k] is not None]
            return max(xs) if xs else float("nan")
        print("   %d V: %.3f, %.3f | %.3f, %.3f V;   with gains %.3f, %.3f | %.3f, %.3f V   (%s)" % (
            t, worst(out["as_measured"]["all"], "median_abs_v"), worst(out["as_measured"]["all"], "p95_abs_v"),
            worst(out["as_measured"]["active"], "median_abs_v"), worst(out["as_measured"]["active"], "p95_abs_v"),
            worst(out["with_gains"]["all"], "median_abs_v"), worst(out["with_gains"]["all"], "p95_abs_v"),
            worst(out["with_gains"]["active"], "median_abs_v"), worst(out["with_gains"]["active"], "p95_abs_v"), n))
    n0 = _find(out_dir, C0_RUNS, ("_results.csv",))
    if n0 is None:
        print("plant without Layer 1 (%s): not in the results folder; this diagnostic is skipped" % " or ".join(C0_RUNS))
    else:
        try:
            rel0 = _meta_check(out_dir, n0, "C0")
            c0 = _read_run(out_dir, n0, K)
            _paired(c4, c0)
            p0 = predicted_change(c4["inj"], c0["inj"], K["K"])
            e0 = recon_error(c4["v"], c0["v"], p0)
            a0 = np.abs(p0) >= G1A_ACTIVE_V
            r0, r0a = bus_stats(e0), bus_stats(e0, a0)
            dead = ((c4["v"] >= VV_ZERO_V) & (c4["v"] <= VV_DEAD_END_V)).all(axis=1)
            print("plant without Layer 1 as the reference (%s, %s; no pass mark):" % (n0, rel0))
            print("   all minutes: worst bus median %.3f V, p95 %.3f V; mean error %.3f V"
                  % (max(r[0] for r in r0), max(r[1] for r in r0), float(e0.mean())))
            detail["without_layer1"] = {"name": n0, "release": rel0, "results_sha256": c0["sha"], "all": _as_dict(buses, r0),
                                        "active": _as_dict(buses, r0a), "deadband_minutes": int(dead.sum())}
            if dead.sum() >= G1A_MIN_CELL:
                rd = bus_stats(e0[dead], a0[dead])
                print("   active minutes with every C4 bus between 220 and 240 V (%d such minutes; no reactive support in either run): "
                      "worst bus median %.3f V, p95 %.3f V" % (int(dead.sum()), np.nanmax([r[0] for r in rd]), np.nanmax([r[1] for r in rd])))
                detail["without_layer1"]["deadband_active"] = _as_dict(buses, rd)
            else:
                print("   fewer than %d minutes with every C4 bus between 220 and 240 V (%d): no reading" % (G1A_MIN_CELL, int(dead.sum())))
        except ValueError as e:
            print("plant without Layer 1 (%s): not usable (%s)" % (n0, e))
    print("\ngate 1a, registered verdict: %s" % registered)
    print("gate 1a, design reading: %s" % {
        "matrix as measured": "the planner may use the matrix as measured",
        "matrix with the regime gains": "the planner may use the matrix with the regime gains",
        "no reading": "no reading; a bus has fewer than %d active minutes, so the two runs do not test the model there" % G1A_MIN_CELL,
        "neither": "neither model holds as it stands; claims about the network rows are narrowed and the planner's voltage "
                   "reference is reconsidered before gate 1b"}[design])
    return code, detail

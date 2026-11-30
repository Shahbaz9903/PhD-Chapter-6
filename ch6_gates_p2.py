"""ch6_gates_p2.py: score the gates of phase 2 (registration Part 1b Section 14), read only.

    python ch6_gates_p2.py 7b  --part1b-deposited TIME   switch-on: C5 equals C4 before the planner switches on
    python ch6_gates_p2.py 10  --part1b-deposited TIME   smoke runs at 7 and 25 MVA and of C4R
    python ch6_gates_p2.py 6a  --part1b-deposited TIME   timing and identity of the cascade on the smoke runs' states
                                                         (on the PC with no other run going)
    python ch6_gates_p2.py 6b  --part1b-deposited TIME   the repeat of C5's W run at setting 1 equals that run
    python ch6_gates_p2.py 3   --part1b-deposited TIME   HVAC materiality from the Chapter 5 pairs of C4 with and
                                                         without its HVAC levers

TIME is the time the author gave for the OSF deposit of Part 1b; nothing is scored without it. Each scoring is
appended to CH6R1_gates.json in the results folder (ch6_gates.record), with the files' SHA-256.
"""
import glob
import json
import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

import ch6_gates
import ch6_guard
import ch6_runs
import ch6_state
import run_ch6
from ch6_fortnights import ALL

G7B = {"c5": "CH6R1_C5_pv1_src7_G7B_uv222_gate7b_switch_on", "c4": "CH6R1_C4_pv1_src7_G7B_uv222_gate7b_reference"}
SMOKE = ("CH6R1_C5_pv1_src7_SMOKE_uv222_smoke", "CH6R1_C5_pv9_src25_SMOKE_uv222_smoke",
         "CH6R1_C4R_pv1_src7_SMOKE_uv222_smoke")
REPEAT = ("CH6R1_C5_pv1_src7_W_uv222_setting1", "CH6R1_C5_pv1_src7_W_uv222_setting1_repeat")
HVAC_PAIRS = (("CH5R17_C4_pv1_src7_w2", "CH5R17_C4xH_pv1_src7_w2", "D"),
              (("CH5R17_C4_pv1_src7_w2_feb", "CH5R16_C4_pv1_src7_w2_feb"), "CH5R17_C4xH_pv1_src7_w2_feb", "U1"),
              (("CH5R16_C4_pv1_src7_w2_jun", "CH5R17_C4_pv1_src7_w2_jun"), "CH5R18_C4xH_pv1_src7_w2_jun", "U4"))
P95_MAX_S, MAX_S, REPEATS = 20.0, 60.0, 3
SOLVE_TIME_KEYS = ("seconds", "time", "wall")


def compare_range(a_path, b_path, lo, hi):
    """ch6_gates.compare_csv restricted to the minutes lo <= minute < hi of both files."""
    a, b = pd.read_csv(a_path, low_memory=False), pd.read_csv(b_path, low_memory=False)
    a = a[(a["minute"] >= lo) & (a["minute"] < hi)].reset_index(drop=True)
    b = b[(b["minute"] >= lo) & (b["minute"] < hi)].reset_index(drop=True)
    tmp = os.path.join(os.path.dirname(a_path), "_ch6_g7b_tmp")
    pa, pb = tmp + "_a.csv", tmp + "_b.csv"
    try:
        a.to_csv(pa, index=False)
        b.to_csv(pb, index=False)
        cells, diff = ch6_gates.compare_csv(pa, pb)
    finally:
        for p in (pa, pb):
            if os.path.isfile(p):
                os.remove(p)
    if len(a) != hi - lo:
        diff.append("the window holds %d of its %d minutes" % (len(a), hi - lo))
    return cells, diff


def _latest(name, out_dir, sel):
    return ch6_state.latest(ch6_runs.by_name()[name], out_dir, sel)


def _plans(out_dir, tag):
    p = os.path.join(out_dir, tag + "_c5_plans.jsonl")
    if not os.path.isfile(p):
        return None
    with open(p, "r", encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def gate7b(out_dir, sel):
    bad, det = [], {}
    tags = {}
    for k, n in G7B.items():
        st, tag, att = _latest(n, out_dir, sel)
        tags[k] = tag
        det[k] = {"run": tag, "state": st}
        if st != "complete":
            bad.append("%s is not complete: %s" % (n, st))
    if bad:
        return "FAIL", bad, det
    w = ALL["G7B"]
    lo, hi = w["start_min"], w["switch_on_min"]
    for suf in ("_results.csv", "_ch5log.csv"):
        cells, diff = compare_range(os.path.join(out_dir, tags["c5"] + suf), os.path.join(out_dir, tags["c4"] + suf), lo, hi)
        print("gate 7b: %s, minutes %d to %d: %d cells compared, %d columns differ" % (suf, lo, hi - 1, cells, len(diff)))
        bad += [suf + " " + d for d in diff]
        if cells == 0:
            bad.append(suf + " nothing was compared")
        det[suf] = {"cells": cells, "c5_sha256": ch6_state.sha256(os.path.join(out_dir, tags["c5"] + suf)),
                    "c4_sha256": ch6_state.sha256(os.path.join(out_dir, tags["c4"] + suf))}
    pl = _plans(out_dir, tags["c5"]) or []
    first = pl[0] if pl else None
    if not first or first.get("t") != hi or not first.get("ok"):
        bad.append("C5's first plan is not a solved plan at minute %d (%s)" % (hi, first and {k: first.get(k) for k in ("t", "ok", "reason")}))
    return ("PASS" if not bad else "FAIL"), bad, det


NO_FORECAST = ("no forecast", "a forecast is missing")
# what each smoke run's summary must show (registration Part 1b Section 14, gate 10)
OPTION = {"planner_alone": lambda s: s.get("planner_alone") is True and (s.get("counts") or {}).get("planner_alone_minutes", 0) > 0,
          "I2_floors": lambda s: s.get("interface") == "I2",
          "I3_width1": lambda s: s.get("interface") == "I3" and bool(s.get("corridor_half_width_kwh")),
          "h24_notail": lambda s: s.get("horizon_min") == 1440,
          "fc_perfect": lambda s: s.get("perfect_forecast") is True,
          "ks0.7": lambda s: s.get("k_factor") is True,
          "age5": lambda s: s.get("v_age_min") == 5,
          "vn1": lambda s: s.get("v_noise_sd_v") == 1.0 and s.get("v_noise_seed") == 2,
          "env_flexible": lambda s: s.get("envelope_hook_counts") is not None,
          "env_export": lambda s: s.get("envelope_hook_counts") is not None,
          "C5NV": lambda s: s.get("voltage_rows") is False}


def smoke_runs():
    return [r for r in ch6_runs.matrix() if r["window"] == "SMOKE" and r["phase"] == 2]


def not_made_at_25(out_dir):
    """True when the inverter check at 25 MVA (Part 1b Section 9) is recorded as failed: no planner run is made there."""
    import ch6_c5_campaign as CC
    try:
        with open(CC.QGUARD_FILE, "r", encoding="utf-8") as f:
            return json.load(f)["cells"]["src25_pv9"]["pass"] is not True
    except Exception:
        return False


def first_with_forecast(pl):
    """Index of the first re-plan issued with a forecast (solved or not), or None."""
    return next((i for i, x in enumerate(pl) if x.get("ok") or not str(x.get("reason") or "").startswith(NO_FORECAST)),
                None)


def gate10(out_dir, sel):
    import ch6_kpi
    bad, det = [], {}
    w = ALL["SMOKE"]
    skip25 = not_made_at_25(out_dir)
    for r in smoke_runs():
        n = r["name"]
        if skip25 and r["src"] == 25 and r["arm"] in ("C5", "C5NV"):
            det[n] = {"state": "not made: the inverter check at 25 MVA failed"}
            continue
        st, tag, att = _latest(n, out_dir, sel)
        det[n] = {"run": tag, "state": st}
        if st != "complete":
            bad.append("%s is not complete: %s" % (n, st))
            continue
        p = os.path.join(out_dir, tag + "_results.csv")
        d = pd.read_csv(p, low_memory=False)
        m = d["minute"].to_numpy()
        if not np.array_equal(np.sort(m), np.arange(w["start_min"], w["end_min"])):
            bad.append("%s does not hold every minute of %d to %d once" % (tag, w["start_min"], w["end_min"] - 1))
        need = [c for c in ch6_kpi.NEED if c != "minute"]
        miss = [c for c in need if c not in d.columns]
        if miss or not np.isfinite(d[[c for c in need if c in d.columns]].to_numpy(float)).all():
            bad.append("%s: a quantity of Part 1a Section 4 is missing or not finite (%s)" % (tag, miss[:5]))
        det[n]["results_sha256"] = ch6_state.sha256(p)
        if r["arm"] in ("C5", "C5NV", "C4E"):
            pl = _plans(out_dir, tag)
            sp = os.path.join(out_dir, tag + "_c5_summary.json")
            if pl is None or not os.path.isfile(sp):
                bad.append("%s: plan records or summary not written" % tag)
                continue
            with open(sp, "r", encoding="utf-8") as f:
                summ = json.load(f)
            key = r["pert"] or ("C5NV" if r["arm"] == "C5NV" else r["variant"])
            if key in OPTION and not OPTION[key](summ):
                bad.append("%s: the summary does not show the option %s in force" % (tag, key))
            if r["arm"] == "C4E":
                if pl:
                    bad.append("%s: C4E made %d re-plans" % (tag, len(pl)))
                continue
            i0 = first_with_forecast(pl)
            fails = [x["t"] for x in pl[i0:] if not x.get("ok")] if i0 is not None else []
            det[n].update({"replans": len(pl), "first_with_forecast": pl[i0]["t"] if i0 is not None else None,
                           "without_plan_after_it": fails, "option": key})
            if i0 is None:
                bad.append("%s: no re-plan was issued with a forecast" % tag)
            elif fails:
                bad.append("%s: re-plans issued with a forecast that returned no plan, at %s" % (tag, fails[:10]))
    return ("PASS" if not bad else "FAIL"), bad, det


def _outputs_equal(a, b):
    """True if two planner outputs are equal in every value except solve times."""
    if set(a) != set(b):
        return False
    for k in a:
        if any(s in k for s in SOLVE_TIME_KEYS):
            continue
        x, y = a[k], b[k]
        if isinstance(x, dict) and isinstance(y, dict):
            if not _outputs_equal(x, y):
                return False
        elif isinstance(x, (list, tuple)) and x and isinstance(x[0], dict):
            if len(x) != len(y) or not all(_outputs_equal(p, q) for p, q in zip(x, y)):
                return False
        else:
            try:
                xa, ya = np.asarray(x), np.asarray(y)
                if xa.shape != ya.shape:
                    return False
                if xa.dtype.kind in "fc":
                    if not np.array_equal(xa, ya, equal_nan=True):
                        return False
                elif not np.array_equal(xa, ya):
                    return False
            except Exception:
                if x != y:
                    return False
    return True


MIN_STATES = 90


def gate6a(out_dir, sel):
    """Timing is the verdict; identity of the repeat solves is reported beside it (Part 1b Section 14)."""
    import ch6_planner as P
    bad, det, times, differ = [], {}, [], []
    n_states = 0
    skip25 = not_made_at_25(out_dir)
    for n in SMOKE[:2]:
        if skip25 and "_src25_" in n:
            det[n] = {"state": "not made: the inverter check at 25 MVA failed"}
            continue
        st, tag, att = _latest(n, out_dir, sel)
        files = sorted(glob.glob(os.path.join(out_dir, glob.escape(tag) + "_plan_t*.pkl"))) if tag else []
        det[n] = {"run": tag, "state": st, "states": len(files)}
        if st != "complete" or len(files) < MIN_STATES:
            bad.append("%s: %s, %d dumped states (at least %d needed)" % (n, st, len(files), MIN_STATES))
            continue
        planner = None
        for fp in files:
            with open(fp, "rb") as f:
                rec = pickle.load(f)
            if planner is None:
                planner = P.Planner(rec["static"])
            outs = []
            for _ in range(REPEATS):
                t0 = time.perf_counter()
                outs.append(planner.solve(rec["dyn"]))
                times.append(time.perf_counter() - t0)
            n_states += 1
            if not all(_outputs_equal(outs[0], o) for o in outs[1:]):
                differ.append("%s at minute %d" % (tag, rec["t"]))
    det["identity"] = "PASS" if not differ else "FAIL"
    det["identity_differences"] = differ[:30]
    if differ:
        print("gate 6 (a), identity (reported): the repeat solves differ in %d states, first %s" % (len(differ), differ[0]))
    if times:
        x = np.asarray(times)
        p95, mx = float(np.percentile(x, 95.0, method="higher")), float(x.max())
        det.update({"solves": len(x), "states": n_states, "median_s": float(np.median(x)), "p95_s": p95, "max_s": mx})
        print("gate 6 (a): %d states, %d solves: median %.2f s, 95th percentile %.2f s, largest %.2f s"
              % (n_states, len(x), np.median(x), p95, mx))
        if p95 > P95_MAX_S:
            bad.append("95th percentile %.2f s above %.0f s" % (p95, P95_MAX_S))
        if mx > MAX_S:
            bad.append("a solve took %.2f s, above %.0f s" % (mx, MAX_S))
    elif not bad:
        bad.append("no state was solved")
    return ("PASS" if not bad else "FAIL"), bad, det


def gate6b(out_dir, sel):
    bad, det, tags = [], {}, []
    for n in REPEAT:
        st, tag, att = _latest(n, out_dir, sel)
        det[n] = {"run": tag, "state": st}
        tags.append(tag)
        if st != "complete":
            bad.append("%s is not complete: %s" % (n, st))
    if bad:
        return "FAIL", bad, det
    for suf in ("_results.csv", "_ch5log.csv"):
        cells, diff = ch6_gates.compare_csv(os.path.join(out_dir, tags[1] + suf), os.path.join(out_dir, tags[0] + suf))
        print("gate 6 (b): %s: %d cells compared, %d columns differ" % (suf, cells, len(diff)))
        bad += [suf + " " + d for d in diff]
    pa, pb = _plans(out_dir, tags[0]), _plans(out_dir, tags[1])
    if pa is None or pb is None or len(pa) != len(pb) or not all(_outputs_equal(x, y) for x, y in zip(pa, pb)):
        bad.append("the plan records differ (apart from solve times)")
    det["plans"] = len(pa or [])
    return ("PASS" if not bad else "FAIL"), bad, det


def gate3(out_dir, sel):
    import ch6_kpi
    import ch6_rules
    bad, det, passed = [], {"pairs": []}, False
    for parent, abl, win in HVAC_PAIRS:
        parents = parent if isinstance(parent, tuple) else (parent,)
        par = next((p for p in parents if os.path.isfile(os.path.join(out_dir, p + "_results.csv"))), None)
        if par is None or not os.path.isfile(os.path.join(out_dir, abl + "_results.csv")):
            bad.append("pair %s / %s: a results file is missing" % (parents, abl))
            continue
        w = ALL[win]
        k = {}
        for nm in (par, abl):
            p = os.path.join(out_dir, nm + "_results.csv")
            k[nm] = ch6_kpi.primary(pd.read_csv(p, usecols=list(ch6_kpi.NEED)), w["start_min"], w["end_min"])
            k[nm]["sha256"] = ch6_state.sha256(p)
        se = ch6_rules.smallest_effect(k[par]["S"])
        rise = k[abl]["S"] - k[par]["S"]
        det["pairs"].append({"parent": par, "without_hvac": abl, "window": win, "S_parent": k[par]["S"],
                             "S_without": k[abl]["S"], "rise_kwh": rise, "smallest_effect_kwh": se,
                             "sha256": {par: k[par]["sha256"], abl: k[abl]["sha256"]}})
        print("gate 3: %s: S %.1f kWh, without the HVAC levers %.1f kWh, rise %+.1f kWh against a smallest effect of %.1f kWh"
              % (win, k[par]["S"], k[abl]["S"], rise, se))
        passed = passed or rise > se
    if bad:
        return "NOT SCORED", bad, det
    return ("PASS" if passed else "FAIL"), ([] if passed else ["no pair's rise exceeds its smallest effect"]), det


def scored(out_dir, gate):
    """The first recorded PASS or FAIL of a gate, or None."""
    try:
        with open(os.path.join(out_dir, ch6_state.GATE_RECORD), "r", encoding="utf-8") as f:
            rec = json.load(f)
    except Exception:
        return None
    return next((e for e in rec if e.get("gate") == gate and e.get("result") in ("PASS", "FAIL")), None)


GATES = {"7b": gate7b, "10": gate10, "6a": gate6a, "6b": gate6b, "3": gate3}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3 or argv[0] not in GATES or argv[1] != "--part1b-deposited" or not argv[2].strip():
        print(__doc__)
        return 2
    man = ch6_guard.verify()
    out_dir = os.path.join(run_ch6.INPUT_ROOT, "OpenDSS_CSV_Exports", "results")
    sel = run_ch6.read_selection(out_dir)
    prior = scored(out_dir, argv[0])
    if prior is not None:
        print("gate %s: already scored %s at %s; the first scored attempt is the verdict (Part 1b Section 14)"
              % (argv[0], prior["result"], prior.get("time")))
        return 0 if prior["result"] == "PASS" else 1
    result, bad, det = GATES[argv[0]](out_dir, sel)
    for b in bad[:30]:
        print("   " + b)
    print("gate %s: %s" % (argv[0], result))
    det.update({"release": (man or {}).get("version"), "part1b_deposited_given": argv[2], "problems": bad[:30]})
    if not ch6_gates.record(out_dir, argv[0], result, det):
        return 2
    return 0 if result == "PASS" else (2 if result == "NOT SCORED" else 1)


if __name__ == "__main__":
    sys.exit(main())

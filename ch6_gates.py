"""ch6_gates.py: score the drop A gates from finished runs (read only).

    python ch6_gates.py 7a     carry-over: C4 run by this release on D equals the Chapter 5 run, value for value
    python ch6_gates.py 8      perturbation pass-through: the same with telemetry 5 minutes old
    python ch6_gates.py 9      new fortnights: every finished run of W, U2, U3 and U5 is complete with healthy twins
    python ch6_gates.py 2 --part0-deposited     common random numbers (ch6_gates_logs.py), from Chapter 5 logs
    python ch6_gates.py 4 --part0-deposited     battery model and corridor half-width, from Chapter 5 logs

Gates 7a and 8 compare every column of the results file and of the side log. Pass = no cell differs
(a missing value equals a missing value). The run name inside a file is not data and is not compared.
"""
import json
import os
import sys

import numpy as np
import pandas as pd

import ch6_guard
import ch6_runs
import run_ch6

PAIRS = {"7a": ("CH6R1_C4_pv1_src7_D_uv222_gate7a_carryover", "C4_D_uv222"),
         "8": ("CH6R1_C4_pv1_src7_D_uv222_gate8_passthrough_age5", "C4_D_uv222_age5")}
NAME_COLS = ("run", "tag", "scenario")


def compare_csv(a_path, b_path):
    """(cells compared, list of 'column: n differing rows, first at minute m')."""
    a, b = pd.read_csv(a_path, low_memory=False), pd.read_csv(b_path, low_memory=False)
    out = []
    if list(a.columns) != list(b.columns):
        out.append("columns differ: only new %s; only Chapter 5 %s" % (
            sorted(set(a.columns) - set(b.columns))[:8], sorted(set(b.columns) - set(a.columns))[:8]))
    if len(a) != len(b):
        out.append("row counts differ: %d against %d" % (len(a), len(b)))
        return 0, out
    cells = 0
    for c in [c for c in a.columns if c in b.columns and c not in NAME_COLS]:
        x, y = a[c].to_numpy(), b[c].to_numpy()
        if x.dtype.kind in "fiu" and y.dtype.kind in "fiu":
            same = (x == y) | (np.isnan(x.astype(float)) & np.isnan(y.astype(float)))
        else:
            xs, ys = a[c].astype(str).to_numpy(), b[c].astype(str).to_numpy()
            same = xs == ys
        cells += len(x)
        if not same.all():
            i = int(np.flatnonzero(~same)[0])
            out.append("%s: %d rows differ, first at minute %s (%r against %r)"
                       % (c, int((~same).sum()), a["minute"].iloc[i] if "minute" in a else i, x[i], y[i]))
    return cells, out


def gate_pair(out_dir, gate):
    new, key = PAIRS[gate]
    old = None
    for n in ch6_runs.reused_names()[key]:
        if os.path.isfile(os.path.join(out_dir, n + "_results.csv")):
            old = n
            break
    if old is None:
        print("gate %s: NOT SCORED, the Chapter 5 run %s is not in %s" % (gate, ch6_runs.reused_names()[key], out_dir))
        return 2
    bad = []
    mpath = os.path.join(out_dir, new + "_meta.json")
    if os.path.isfile(mpath):
        with open(mpath, "r", encoding="utf-8") as f:
            meta = json.load(f)
        want = ch6_runs.ch5_args(ch6_runs.by_name()[new], 222)
        if meta.get("status") != "complete":
            bad.append("the new run is not complete: %s" % meta.get("status"))
        if (meta.get("ch6") or {}).get("ch5_args") != want:
            bad.append("the new run was not made with the arguments %s" % want)
    for suffix in ("_results.csv", "_ch5log.csv"):
        pa, pb = os.path.join(out_dir, new + suffix), os.path.join(out_dir, old + suffix)
        if not os.path.isfile(pa):
            print("gate %s: NOT SCORED, %s has not been made" % (gate, new + suffix))
            return 2
        cells, diff = compare_csv(pa, pb)
        print("gate %s: %s against %s: %d cells compared, %d columns differ" % (gate, new + suffix, old + suffix,
                                                                             cells, len(diff)))
        bad += [suffix + " " + d for d in diff]
        if cells == 0 and not diff:
            bad.append(suffix + " nothing was compared")
    for d in bad[:30]:
        print("   " + d)
    print("gate %s: %s" % (gate, "PASS" if not bad else "FAIL"))
    return 0 if not bad else 1


def gate9(out_dir):
    sel = run_ch6.read_selection(out_dir)
    import ch6_campaign
    seen, bad = {}, []
    for r in ch6_runs.phase1():
        if r["window"] not in ("W", "U2", "U3", "U5"):
            continue
        st, tag = ch6_campaign.state(r, out_dir, sel)
        if st in ("missing", "needs selection"):
            continue
        ok = st == "complete" and ch6_campaign.twin_ok(out_dir, tag)
        seen.setdefault(r["window"], [0, 0])
        seen[r["window"]][0] += 1
        seen[r["window"]][1] += ok
        if not ok:
            bad.append("%s: %s" % (tag, st))
    for w in ("W", "U2", "U3", "U5"):
        n = seen.get(w, [0, 0])
        print("gate 9: %-2s %d finished runs, %d complete with healthy twins" % (w, n[0], n[1]))
    for b in bad:
        print("   " + b)
    if bad:
        print("gate 9: FAIL")
        return 1
    if any(w not in seen for w in ("U2", "U3", "U5")):
        print("gate 9: NOT YET SCORED for every new fortnight (no finished run in some)")
        return 2
    print("gate 9: PASS")
    return 0


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ("2", "4", "7a", "8", "9") or args[1:] not in ([], ["--part0-deposited"]):
        print(__doc__)
        return 2
    ch6_guard.verify()
    out_dir = os.path.join(run_ch6.INPUT_ROOT, "OpenDSS_CSV_Exports", "results")
    if args[0] in ("2", "4"):
        if args[1:] != ["--part0-deposited"]:
            print("gate %s: NOT SCORED. Its pass mark is in registration Part 0, which must be on OSF first.\n"
                  "When it is, run:  python ch6_gates.py %s --part0-deposited" % (args[0], args[0]))
            return 2
        import ch6_gates_logs
        try:
            if args[0] == "2":
                return ch6_gates_logs.gate2(out_dir, deposited=True)
            ch5_guard, _ = run_ch6.load_ch5()
            return ch6_gates_logs.gate4(out_dir, str(ch5_guard.input_path("g2b_engine.py", ch5_guard.load_manifest())),
                                        deposited=True)
        except ValueError as e:                      # a file that cannot be scored is not a failed gate
            print("gate %s: NOT SCORED, %s" % (args[0], e))
            return 2
    return gate9(out_dir) if args[0] == "9" else gate_pair(out_dir, args[0])


if __name__ == "__main__":
    sys.exit(main())

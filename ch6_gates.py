"""ch6_gates.py: score the drop A gates from finished runs (read only).

    python ch6_gates.py 7a     carry-over: C4 run by this release on D equals the Chapter 5 run, value for value
    python ch6_gates.py 8      perturbation pass-through: the same with telemetry 5 minutes old
    python ch6_gates.py 9      new windows: every phase 1 run of W, U2, U3 and U5 is complete with healthy twins
    python ch6_gates.py 2 --part0-deposited     common random numbers (ch6_gates_logs.py), from Chapter 5 logs
    python ch6_gates.py 4 --part0-deposited     battery model and corridor half-width, from Chapter 5 logs
    python ch6_gates.py 1a --part0-deposited --addendum2-deposited
                                                the linear voltage model across the C4 and C1 runs of D; the second
                                                flag states that the second addendum to Part 0 is on OSF
    python ch6_gates.py 1c --part0-deposited --addendum3-deposited
                                                voltage model M1 (matrix plus the reactive response of Layer 1) on the
                                                C4R runs of D (ch6_gates_vmodel.py); the second flag states that the
                                                third addendum to Part 0 is on OSF
    python ch6_gates.py 1b --part0-deposited --addendum4-deposited
                                                forecast of the no-action voltage and the back-offs from D
                                                (ch6_gates_1b.py); the second flag states that the fourth addendum
                                                to Part 0 is on OSF

Gates 7a and 8 compare every column of the results file and of the side log. Pass = no cell differs
(a missing value equals a missing value). Columns named run, tag or scenario, if a file has them, hold
the run name and are not compared. Each scoring of gates 1a, 1b, 1c, 7a, 8 and 9 is appended to CH6R1_gates.json in
the results folder; gates 2 and 4 print their result only. For gates 1b and 1c an attempt that is not scored is
appended too.
"""
import json
import os
import sys

import numpy as np
import pandas as pd

import ch6_guard
import ch6_runs
import run_ch6

import ch6_state

PAIRS = ch6_state.GATE_RUNS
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
    st, new = ch6_state.state(ch6_runs.by_name()[new], out_dir, {})          # the latest attempt's files
    mpath = os.path.join(out_dir, new + "_meta.json")
    if not os.path.isfile(mpath):
        print("gate %s: NOT SCORED, %s has not been made" % (gate, new + "_meta.json"))
        return 2
    with open(mpath, "r", encoding="utf-8") as f:
        meta = json.load(f)
    want = ch6_runs.ch5_args(ch6_runs.by_name()[PAIRS[gate][0]], 222)
    if st != "complete":
        bad.append("the new run is not complete: %s" % st)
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
    detail = ch6_state.gate_binding(out_dir, gate)
    detail.update({"chapter5": old, "chapter5_results_sha256": ch6_state.sha256(os.path.join(out_dir, old + "_results.csv")),
                   "problems": bad[:30]})
    if not record(out_dir, gate, "PASS" if not bad else "FAIL", detail):
        return 2
    return 0 if not bad else 1


def record(out_dir, gate, result, detail):
    """Append one scoring to CH6R1_gates.json in the results folder (the runner reads the latest per gate)."""
    import time
    p = os.path.join(out_dir, ch6_state.GATE_RECORD)
    try:
        rec = []
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f:
                rec = json.load(f)
        rec.append({"gate": gate, "result": result, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "detail": detail})
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1)
            f.write("\n")
        os.replace(p + ".tmp", p)
        return True
    except (OSError, ValueError) as e:
        print("gate %s: the result above could NOT be recorded in %s (%s). Close the file if it is open and "
              "score the gate again." % (gate, p, e))
        return False


NEW_WINDOWS = ("W", "U2", "U3", "U5")


def gate9(out_dir):
    """Pass: every phase 1 run of every new window is complete with healthy twins. Fail: a run of a new
    window did not end complete in three attempts. Otherwise not yet scored."""
    sel = run_ch6.read_selection(out_dir)
    ch6_campaign = ch6_state
    n, done, failed, waiting = {}, {}, [], []
    for r in ch6_runs.phase1():
        w = r["window"]
        if w not in NEW_WINDOWS:
            continue
        n[w] = n.get(w, 0) + 1
        st, tag, attempt = ch6_campaign.latest(r, out_dir, sel)
        if st == "complete" and ch6_campaign.twin_ok(out_dir, tag):
            done[w] = done.get(w, 0) + 1
        elif st in ("missing", "needs selection"):
            pass
        elif attempt >= ch6_runs.MAX_ATTEMPTS:
            failed.append("%s: %s (attempt %d)" % (tag, st, attempt))
        else:
            waiting.append("%s: %s (attempt %d; make it again with --retry)" % (tag, st, attempt))
    for w in NEW_WINDOWS:
        print("gate 9: %-2s %d of %d runs complete with healthy twins" % (w, done.get(w, 0), n[w]))
    for b in failed + waiting:
        print("   " + b)
    if failed:
        print("gate 9: FAIL")
        record(out_dir, "9", "FAIL", {"failed": failed})
        return 1
    if any(done.get(w, 0) < n[w] for w in NEW_WINDOWS):
        print("gate 9: NOT YET SCORED (runs of the new windows are still to be made or made again)")
        return 2
    print("gate 9: PASS")
    record(out_dir, "9", "PASS", {"runs": dict(n)})
    return 0


FLAGS = {"2": ["--part0-deposited"], "4": ["--part0-deposited"], "1a": ["--part0-deposited", "--addendum2-deposited"],
         "1c": ["--part0-deposited", "--addendum3-deposited"], "1b": ["--part0-deposited", "--addendum4-deposited"]}
NEEDS = {"1a": ", and so must the second addendum to Part 0, which fixes how the gate is computed",
         "1c": ", and so must the third addendum to Part 0, which fixes the model and how it is checked",
         "1b": ", and so must the fourth addendum to Part 0, which fixes the forecast and how the back-offs are computed"}


ERRATUM_1A = ("the regimes and the breakpoint check of gate 1a use 207, 220 and 240 V, the defaults in the engine's text. "
              "The curve in force in every run is 220, 228, 240 and 250 V, set by vr_config_week.py. The computation is left "
              "as the second addendum fixed it. See docs/REGISTRATION_PART0_ADDENDUM2_ERRATUM.md: the gate is read as failed "
              "with the matrix as measured, and the regime gains are not relied on.")


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ("1a", "1b", "1c", "2", "4", "7a", "8", "9") or \
            any(a not in ("--part0-deposited", "--addendum2-deposited", "--addendum3-deposited", "--addendum4-deposited")
                for a in args[1:]) or \
            (args[1:] and (args[0] not in FLAGS or args[1:] != FLAGS[args[0]][:len(args) - 1])):
        print(__doc__)
        return 2
    man = ch6_guard.verify()
    out_dir = os.path.join(run_ch6.INPUT_ROOT, "OpenDSS_CSV_Exports", "results")
    if args[0] in FLAGS:
        flags = FLAGS[args[0]]
        if args[1:] != flags:
            print("gate %s: NOT SCORED. Its pass mark is in registration Part 0, which must be on OSF first%s.\n"
                  "When it is, run:  python ch6_gates.py %s %s" % (args[0], NEEDS.get(args[0], ""), args[0], " ".join(flags)))
            return 2
        import ch6_gates_logs
        try:
            if args[0] == "2":
                return ch6_gates_logs.gate2(out_dir, deposited=True)
            ch5_guard, _ = run_ch6.load_ch5()
            ch5_man = ch5_guard.load_manifest()
            engine = str(ch5_guard.input_path("g2b_engine.py", ch5_man))
            if args[0] == "1a":
                code, detail = ch6_gates_logs.gate1a(out_dir, engine, deposited=True, addendum2=True,
                                                     version=(man or {}).get("version"))
            elif args[0] == "1b":
                import ch6_gates_1b
                code, detail = ch6_gates_1b.gate1b(
                    out_dir, engine, str(ch5_guard.input_path("vr_config_week.py", ch5_man)), deposited=True,
                    addendum4=True, version=(man or {}).get("version"))
            elif args[0] == "1c":
                import ch6_gates_vmodel
                code, detail = ch6_gates_vmodel.gate1c(
                    out_dir, engine, str(ch5_guard.input_path("vr_config_week.py", ch5_man)), deposited=True,
                    addendum3=True, version=(man or {}).get("version"))
            else:
                return ch6_gates_logs.gate4(out_dir, engine, deposited=True)
            if args[0] == "1a" and code != 2:
                detail["erratum"] = ERRATUM_1A
                print("\ngate 1a, note added on 24 November 2026: " + ERRATUM_1A)
            if code != 2:
                if record(out_dir, args[0], detail["registered_verdict"], detail):
                    print("gate %s: recorded in %s" % (args[0], ch6_state.GATE_RECORD))
            return code
        except ValueError as e:                      # a file that cannot be scored is not a failed gate
            print("gate %s: NOT SCORED, %s" % (args[0], e))
            if args[0] in ("1b", "1c"):              # third and fourth addenda: every attempt is recorded
                if record(out_dir, args[0], "NOT SCORED", {"reason": str(e), "release": (man or {}).get("version")}):
                    print("gate %s: the attempt is recorded in %s" % (args[0], ch6_state.GATE_RECORD))
            return 2
        except Exception as e:                       # anything else: recorded for gates 1b and 1c, then raised
            if args[0] in ("1b", "1c"):
                record(out_dir, args[0], "NOT SCORED", {"reason": "%s: %s" % (type(e).__name__, e),
                                                        "release": (man or {}).get("version")})
            raise
    return gate9(out_dir) if args[0] == "9" else gate_pair(out_dir, args[0])


if __name__ == "__main__":
    sys.exit(main())

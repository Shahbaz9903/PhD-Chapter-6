"""ch6_select.py: apply the registered selection rules to the open development runs and record the result.

    python ch6_select.py c4-target       C4's target, from the Chapter 5 C4 runs of D (218 to 224 V)
    python ch6_select.py c4r-setting     C4R's setting, from its four runs of the tuning week W at 222 V
    python ch6_select.py c4r-target      C4R's target, from its four runs of D at the kept setting
    python ch6_select.py c5-setting      C5's setting, from its four runs of W at 222 V (registration Part 1b)
    python ch6_select.py c5-target       C5's target, from its four runs of D at the kept setting
    python ch6_select.py c5nv-target     C5-NV's target, from its four runs of D (the kept setting, no voltage rows)

Each command prints the table it used and adds one entry to CH6R1_selection.json in the results folder.
An entry is written once: a second call recomputes it and must find the same answer, otherwise it stops.
Only open runs are read (Chapter 5 runs of D and C4R's development runs); no evaluation run is opened.
"""
import json
import os
import sys

import pandas as pd

import ch6_guard
import ch6_kpi
import ch6_rules
import ch6_runs
import run_ch6
from ch6_fortnights import ALL


def kpi(out_dir, tag, window):
    path = os.path.join(out_dir, tag + "_results.csv")
    with open(os.path.join(out_dir, tag + "_meta.json"), "r", encoding="utf-8") as f:
        meta = json.load(f)
    if meta.get("status") != "complete":
        raise SystemExit("[select] ABORT: %s is not complete (%s)" % (tag, meta.get("status")))
    w = ALL[window]
    k = ch6_kpi.primary(pd.read_csv(path, usecols=list(ch6_kpi.NEED)), w["start_min"], w["end_min"])
    k.update({"run": tag, "results_sha256": ch6_guard.sha256(path)})
    return k


def _complete_tag(r, out_dir, sel):
    """File tag of the run's latest attempt, which must be complete."""
    import ch6_state
    st, tag = ch6_state.state(r, out_dir, sel)
    if st != "complete":
        raise SystemExit("[select] ABORT: %s is '%s'" % (r["name"], st))
    return tag


def _same_rows(old_rows, new_rows):
    key = lambda rows: sorted((x["run"], x["results_sha256"]) for x in rows)
    return key(old_rows) == key(new_rows)


def _first(out_dir, names):
    for n in names:
        if os.path.isfile(os.path.join(out_dir, n + "_results.csv")):
            return n
    raise SystemExit("[select] ABORT: none of %s found in %s" % (list(names), out_dir))


def _table(rows, key):
    print("%-8s %10s %6s %9s %8s  %s" % (key, "S kWh", "N216", "VM216", "L V", "run"))
    for r in rows:
        print("%-8s %10.1f %6d %9.2f %8.3f  %s" % (r[key], r["S"], r["N216"], r["VM216"], r["L"], r["run"]))


def c4_target(out_dir, sel):
    names = ch6_runs.reused_names()
    rows = []
    for t in ch6_runs.TARGETS:
        k = kpi(out_dir, _first(out_dir, names["C4_D_uv%d" % t]), "D")
        k["target"] = t
        rows.append(k)
    _table(rows, "target")
    res = ch6_rules.select_target(rows)
    return "C4", {"target": res["target"], "safe_on_D": res["safe_on_D"], "rows": rows}


def c4r_setting(out_dir, sel):
    rows = []
    for r in ch6_runs.phase1("c4r_W"):
        k = kpi(out_dir, _complete_tag(r, out_dir, sel), "W")
        k["setting"] = int(r["variant"][len("setting"):])
        rows.append(k)
    rows.sort(key=lambda x: x["setting"])
    _table(rows, "setting")
    return "C4R", {"setting": ch6_rules.select_setting(rows), "setting_rows": rows}


def c4r_target(out_dir, sel):
    if "setting" not in sel.get("C4R", {}):
        raise SystemExit("[select] ABORT: run 'python ch6_select.py c4r-setting' first")
    rows = []
    for r in ch6_runs.phase1("c4r_D"):
        tag = _complete_tag(r, out_dir, sel)
        with open(os.path.join(out_dir, tag + "_meta.json"), "r", encoding="utf-8") as f:
            used = json.load(f)["ch6"]["c4r"]["setting"]
        if used != sel["C4R"]["setting"]:
            raise SystemExit("[select] ABORT: %s was run with setting %s, not the kept setting %s"
                             % (tag, used, sel["C4R"]["setting"]))
        k = kpi(out_dir, tag, "D")
        k["target"] = int(r["target"])
        rows.append(k)
    _table(rows, "target")
    res = ch6_rules.select_target(rows)
    out = dict(sel["C4R"])
    out.update({"target": res["target"], "safe_on_D": res["safe_on_D"], "target_rows": rows})
    return "C4R", out


def c5_setting(out_dir, sel):
    """Registration Part 1b Section 4: C5's four settings on W at 222 V, by the rule C4R's setting follows."""
    rows = []
    for r in ch6_runs.phase2("c5_W"):
        k = kpi(out_dir, _complete_tag(r, out_dir, sel), "W")
        k["setting"] = int(r["variant"][len("setting"):])
        rows.append(k)
    rows.sort(key=lambda x: x["setting"])
    if [x["setting"] for x in rows] != [1, 2, 3, 4]:
        raise SystemExit("[select] ABORT: C5's four W runs are not all there")
    _table(rows, "setting")
    return "C5", {"setting": ch6_rules.select_setting(rows), "setting_rows": rows}


def _planner_target(out_dir, sel, arm, stage):
    if "setting" not in sel.get("C5", {}):
        raise SystemExit("[select] ABORT: run 'python ch6_select.py c5-setting' first")
    rows = []
    for r in ch6_runs.phase2(stage):
        tag = _complete_tag(r, out_dir, sel)
        with open(os.path.join(out_dir, tag + "_meta.json"), "r", encoding="utf-8") as f:
            used = json.load(f)["ch6"]["c5"]["setting"]
        if used != sel["C5"]["setting"]:
            raise SystemExit("[select] ABORT: %s was run with setting %s, not the kept setting %s"
                             % (tag, used, sel["C5"]["setting"]))
        k = kpi(out_dir, tag, "D")
        k["target"] = int(r["target"])
        rows.append(k)
    if sorted(x["target"] for x in rows) != list(ch6_runs.TARGETS):
        raise SystemExit("[select] ABORT: %s's four runs of D are not all there" % arm)
    _table(rows, "target")
    res = ch6_rules.select_target(rows)
    out = dict(sel.get(arm, {})) if arm == "C5" else {"setting": sel["C5"]["setting"]}
    out.update({"target": res["target"], "safe_on_D": res["safe_on_D"], "target_rows": rows})
    return arm, out


def c5_target(out_dir, sel):
    return _planner_target(out_dir, sel, "C5", "c5_D")


def c5nv_target(out_dir, sel):
    return _planner_target(out_dir, sel, "C5NV", "c5nv_D")


COMMANDS = {"c4-target": (c4_target, ("target", "safe_on_D")), "c4r-setting": (c4r_setting, ("setting",)),
            "c4r-target": (c4r_target, ("target", "safe_on_D")), "c5-setting": (c5_setting, ("setting",)),
            "c5-target": (c5_target, ("target", "safe_on_D")), "c5nv-target": (c5nv_target, ("target", "safe_on_D"))}


def main(argv=None, out_dir=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in COMMANDS:
        print(__doc__)
        return 2
    man = ch6_guard.verify()
    out_dir = out_dir or os.path.join(run_ch6.INPUT_ROOT, "OpenDSS_CSV_Exports", "results")
    sel = run_ch6.read_selection(out_dir)
    fn, keys = COMMANDS[argv[0]]
    arm, entry = fn(out_dir, sel)
    old = sel.get(arm, {})
    for k in keys:
        if k in old and old[k] != entry[k]:
            print("[select] STOP: %s %s is recorded as %s but now computes as %s. Nothing was written."
                  % (arm, k, old[k], entry[k]))
            return 1
    rows_key = ("setting_rows" if argv[0] in ("c4r-setting", "c5-setting")
                else ("target_rows" if argv[0] in ("c4r-target", "c5-target", "c5nv-target") else "rows"))
    if all(k in old for k in keys):
        if not _same_rows(old.get(rows_key, []), entry.get(rows_key, [])):
            print("[select] STOP: %s is recorded from other result files than the ones found now. Nothing was written."
                  % arm)
            return 1
        print("[select] %s: %s (already recorded, confirmed)" % (arm, {k: old[k] for k in keys}))
        return 0
    entry["release"] = man["version"]
    sel[arm] = entry
    path = os.path.join(out_dir, run_ch6.SELECTION)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(sel, f, indent=1)
        f.write("\n")
    os.replace(path + ".tmp", path)                    # the record is complete or unchanged, never half written
    print("[select] %s: %s recorded in %s" % (arm, {k: entry[k] for k in keys}, path))
    return 0


if __name__ == "__main__":
    sys.exit(main())

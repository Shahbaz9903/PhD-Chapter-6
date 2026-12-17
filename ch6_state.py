"""State of a campaign run on disk, shared by the run driver, the campaign runner, the selection script and
the gates. Read only.

A run's files are <tag>_meta.json, _results.csv, _ch5log.csv (and _probelog.csv, _fclog.csv for some arms).
The first attempt's tag is the run's name with its target; a run that did not end complete is made again
under <tag>_a2, then <tag>_a3 (ch6_runs.file_tag). Console logs written by the runner are not run files.
"""
import hashlib
import json
import os

import ch6_runs

RUN_FILES = ("_meta.json", "_results.csv", "_ch5log.csv", "_probelog.csv", "_fclog.csv")
GATE_RECORD = "CH6R1_gates.json"
GATE_RUNS = {"7a": ("CH6R1_C4_pv1_src7_D_uv222_gate7a_carryover", "C4_D_uv222"),
             "8": ("CH6R1_C4_pv1_src7_D_uv222_gate8_passthrough_age5", "C4_D_uv222_age5")}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def has_files(out_dir, tag):
    return any(os.path.isfile(os.path.join(out_dir, tag + s)) for s in RUN_FILES)


def _one(r, out_dir, tag, attempt, setting):
    """State of one attempt that has left files."""
    mpath = os.path.join(out_dir, tag + "_meta.json")
    if not os.path.isfile(mpath):
        return "files without metadata (the run was interrupted)"
    try:
        with open(mpath, "r", encoding="utf-8") as f:
            meta = json.load(f)
    except Exception:
        return "unreadable metadata"
    st = str(meta.get("status", "no status"))
    if st == "complete":
        c6 = meta.get("ch6") or {}
        if not os.path.isfile(os.path.join(out_dir, tag + "_results.csv")):
            return "results file missing"
        if c6.get("matrix_name") != r["name"] or c6.get("attempt", 1) != attempt:
            return "no Chapter 6 record in the metadata"
        if r["arm"] in ("C4R", "C4RE") and (c6.get("c4r") or {}).get("setting") != setting:   # C4RE: B2
            return "C4R schedule record missing or of another setting"
        if r["arm"] in ch6_runs.PLANNER_RUN_ARMS:
            sp = os.path.join(out_dir, tag + "_c5_summary.json")
            if not os.path.isfile(sp):
                return "C5 summary missing"
            try:
                with open(sp, "r", encoding="utf-8") as f:
                    dis = json.load(f).get("disabled")
            except Exception:
                return "C5 summary unreadable"
            if dis and r["arm"] not in ("C4E", "C4RE"):    # registration Part 1b Section 3, validity
                return "planner disabled: %s" % dis
            if r["arm"] not in ("C4E", "C4RE") and (c6.get("c5") or {}).get("setting") != setting:
                return "C5 record missing or of another setting"
        tw = meta.get("twin_check", {})
        if any(tw.get("fmu_dead", {"x": True}).values()) or tw.get("frozen_from", 0) is not None:
            return "building twin check failed or absent"
    return st


def latest(r, out_dir, selection):
    """(state, file tag, attempt number) of the run's latest attempt.
    state: 'complete', 'missing' (no attempt has left files), 'needs selection', or a text saying what is
    wrong. Attempts must be numbered without a gap, and no attempt may follow a complete one; otherwise the
    state says so and nothing is treated as complete."""
    setting = None
    try:
        target = int(selection[ch6_runs.sel_key(r["arm"])]["target"]) if r["target"] == "sel" else int(r["target"])
        if r["arm"] in ("C4R", "C4RE"):                 # C4RE (B2): C4R's kept setting below the hook
            setting = (int(r["variant"][len("setting"):]) if r["variant"].startswith("setting")
                       else int(selection["C4R"]["setting"]))
        elif r["arm"] in ("C5", "C5NV"):
            import ch6_c5_campaign
            setting = ch6_c5_campaign.run_setting(r, selection)
    except Exception:
        return "needs selection", None, 0
    tags = [ch6_runs.file_tag(r, target, k) for k in range(1, ch6_runs.MAX_ATTEMPTS + 1)]
    present = [has_files(out_dir, t) for t in tags]
    if not any(present):
        return "missing", tags[0], 1
    last = max(k for k in range(len(tags)) if present[k])
    if not all(present[:last + 1]):
        return "attempts are not numbered without a gap (files of a later attempt exist without the earlier one)", \
            tags[last], last + 1
    for k in range(last):
        if _one(r, out_dir, tags[k], k + 1, setting) == "complete":
            return "a later attempt exists beside the complete attempt %d" % (k + 1), tags[last], last + 1
    return _one(r, out_dir, tags[last], last + 1, setting), tags[last], last + 1


def is_broken(st):
    """True for the two states that no further attempt may follow: the files on disk contradict each other."""
    return st.startswith("attempts are not numbered") or st.startswith("a later attempt exists")


def state(r, out_dir, selection):
    """(state, file tag) of the run's latest attempt."""
    return latest(r, out_dir, selection)[:2]


def twin_ok(out_dir, tag):
    with open(os.path.join(out_dir, tag + "_meta.json"), "r", encoding="utf-8") as f:
        tw = json.load(f).get("twin_check", {})
    return (not any(tw.get("fmu_dead", {"x": True}).values())) and tw.get("frozen_from", 0) is None


def gate_binding(out_dir, gate):
    """What a scoring of gate 7a or 8 is tied to: the latest attempt of its run and the hash of its results."""
    st, tag, attempt = latest(ch6_runs.by_name()[GATE_RUNS[gate][0]], out_dir, {})
    p = os.path.join(out_dir, (tag or "") + "_results.csv")
    return {"new": tag, "attempt": attempt, "state": st,
            "new_results_sha256": sha256(p) if os.path.isfile(p) else None}


def gates_passed(out_dir, gates=("7a", "8")):
    """True when, for each gate, the latest recorded scoring is a pass and (gates 7a and 8) it was made on the
    files that are the run's latest attempt now. ch6_gates.py writes the record."""
    p = os.path.join(out_dir, GATE_RECORD)
    try:
        with open(p, "r", encoding="utf-8") as f:
            rec = json.load(f)
        last = {}
        for e in rec:
            last[e["gate"]] = e
        for g in gates:
            e = last.get(g)
            if e is None or e["result"] != "PASS":
                return False
            if g in GATE_RUNS:
                now = gate_binding(out_dir, g)
                d = e.get("detail") or {}
                if now["state"] != "complete" or now["new"] != d.get("new") or \
                        now["new_results_sha256"] is None or now["new_results_sha256"] != d.get("new_results_sha256"):
                    return False
        return True
    except Exception:
        return False

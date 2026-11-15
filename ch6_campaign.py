"""ch6_campaign.py: list and run the phase 1 runs (drop A) in their registered order.

    python ch6_campaign.py list                    every phase 1 run, its stage and its state
    python ch6_campaign.py run --stage gates       run that stage's missing runs, one after another
    python ch6_campaign.py run --stage c4r_W
    python ch6_campaign.py run --stage c4r_D
    python ch6_campaign.py run --stage sealed [--max N]

Stages, in order: gates (2 runs), c4r_W (4), c4r_D (4), sealed (59). ch6_select.py is run between
them (the guide says when). A run whose files exist and whose metadata says "complete" is skipped; the
campaign stops at the first run that does not end "complete" (a failed building twin makes a run
INVALID), and when a file named STOP_CH6 exists in this folder. Nothing is deleted or overwritten: with
--retry such a run is made again under a new name (suffix _a2, then _a3) and its earlier files stay.
Stages after "gates" start only when gates 7a and 8 have been scored PASS (ch6_gates.py).
This script computes no KPI: runs of stage "sealed" are checked for completion and twin health only.
"""
import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
STOP_FILE = os.path.join(ROOT, "STOP_CH6")
STAGES = ("gates", "c4r_W", "c4r_D", "sealed")

import ch6_guard                                    # noqa: E402
import ch6_runs                                     # noqa: E402
import run_ch6                                      # noqa: E402
from ch6_fortnights import ALL                      # noqa: E402


def results_dir():
    return os.path.join(run_ch6.INPUT_ROOT, "OpenDSS_CSV_Exports", "results")


RUN_FILES = ("_meta.json", "_results.csv", "_ch5log.csv", "_probelog.csv", "_fclog.csv")


def _has_files(out_dir, tag):
    return any(os.path.isfile(os.path.join(out_dir, tag + s)) for s in RUN_FILES)


def state(r, out_dir, selection):
    """State and file tag of the run's latest attempt:
    ('complete' | 'missing' | 'needs selection' | other status text, file tag or None)."""
    return latest(r, out_dir, selection)[:2]


def latest(r, out_dir, selection):
    """(state, file tag, attempt number) of the latest attempt that has left a metadata file."""
    setting = None
    try:
        if r["target"] == "sel":
            target = int(selection[r["arm"]]["target"])
        else:
            target = int(r["target"])
        if r["arm"] == "C4R":
            setting = (int(r["variant"][len("setting"):]) if r["variant"].startswith("setting")
                       else int(selection["C4R"]["setting"]))
    except Exception:
        return "needs selection", None, 0
    attempt = 1
    while attempt < ch6_runs.MAX_ATTEMPTS and _has_files(out_dir, ch6_runs.file_tag(r, target, attempt + 1)):
        attempt += 1
    tag = ch6_runs.file_tag(r, target, attempt)
    mpath = os.path.join(out_dir, tag + "_meta.json")
    if not os.path.isfile(mpath):
        if _has_files(out_dir, tag):
            return "files without metadata (the run was interrupted)", tag, attempt
        return "missing", tag, attempt
    try:
        with open(mpath, "r", encoding="utf-8") as f:
            meta = json.load(f)
    except Exception:
        return "unreadable metadata", tag, attempt
    st = str(meta.get("status", "no status"))
    if st == "complete":
        c6 = meta.get("ch6") or {}
        if not os.path.isfile(os.path.join(out_dir, tag + "_results.csv")):
            return "results file missing", tag, attempt
        if c6.get("matrix_name") != r["name"] or c6.get("attempt", 1) != attempt:
            return "no Chapter 6 record in the metadata", tag, attempt
        if r["arm"] == "C4R" and (c6.get("c4r") or {}).get("setting") != setting:
            return "C4R schedule record missing or of another setting", tag, attempt
        tw = meta.get("twin_check", {})
        if any(tw.get("fmu_dead", {"x": True}).values()) or tw.get("frozen_from", 0) is not None:
            return "building twin check failed or absent", tag, attempt
    return st, tag, attempt


GATE_RECORD = "CH6R1_gates.json"


def gates_passed(out_dir, gates=("7a", "8")):
    """True when the latest recorded scoring of each gate is a pass (ch6_gates.py writes the record)."""
    p = os.path.join(out_dir, GATE_RECORD)
    if not os.path.isfile(p):
        return False
    with open(p, "r", encoding="utf-8") as f:
        rec = json.load(f)
    last = {}
    for e in rec:
        last[e["gate"]] = e["result"]
    return all(last.get(g) == "PASS" for g in gates)


def twin_ok(out_dir, tag):
    with open(os.path.join(out_dir, tag + "_meta.json"), "r", encoding="utf-8") as f:
        tw = json.load(f).get("twin_check", {})
    return (not any(tw.get("fmu_dead", {"x": True}).values())) and tw.get("frozen_from", 0) is None


def cmd_list(out_dir):
    sel = run_ch6.read_selection(out_dir)
    n = {}
    print("%-58s %-7s %5s  %s" % ("run", "stage", "days", "state"))
    for r in ch6_runs.phase1():
        st, tag = state(r, out_dir, sel)
        n[st] = n.get(st, 0) + 1
        print("%-58s %-7s %5d  %s" % (r["name"], ch6_runs.stage(r), ALL[r["window"]]["sim_days"], st))
    print("\n" + ", ".join("%d %s" % (v, k) for k, v in sorted(n.items())))
    print("results folder: %s" % out_dir)
    return 0


def cmd_run(out_dir, stage, max_runs, retry=False):
    if stage != "gates" and not gates_passed(out_dir):
        print("[campaign] STOP: gates 7a and 8 must both be scored PASS before stage %s "
              "(python ch6_gates.py 7a, then python ch6_gates.py 8)" % stage)
        return 1
    todo = ch6_runs.phase1(stage)
    made = 0
    for r in todo:
        sel = run_ch6.read_selection(out_dir)
        st, tag, attempt = latest(r, out_dir, sel)
        if st == "complete":
            continue
        if st == "needs selection":
            print("[campaign] STOP: %s needs a selection first (ch6_select.py; see the guide)" % r["name"])
            return 1
        if st != "missing":
            if not retry:
                print("[campaign] STOP: %s is '%s' (attempt %d). Nothing was overwritten. To make it again under "
                      "a new name, repeat the command with --retry." % (r["name"], st, attempt))
                return 1
            if attempt >= ch6_runs.MAX_ATTEMPTS:
                print("[campaign] STOP: %s did not end complete in %d attempts" % (r["name"], attempt))
                return 1
            attempt += 1
            target = int(sel[r["arm"]]["target"]) if r["target"] == "sel" else int(r["target"])
            tag = ch6_runs.file_tag(r, target, attempt)
        if os.path.exists(STOP_FILE):
            print("[campaign] STOP_CH6 found: stopping before %s" % r["name"])
            return 0
        if max_runs is not None and made >= max_runs:
            print("[campaign] --max %d reached" % max_runs)
            return 0
        t0 = time.time()
        print("\n[campaign] %s  START %s (%d simulated days)" % (time.strftime("%Y-%m-%d %H:%M"), r["name"],
                                                               ALL[r["window"]]["sim_days"]), flush=True)
        log, k = os.path.join(out_dir, tag + "_console.log"), 1
        while os.path.exists(log):                     # an earlier attempt's log is kept
            k += 1
            log = os.path.join(out_dir, tag + "_console_attempt%d.log" % k)
        with open(log, "x", encoding="utf-8", errors="replace") as fh:
            rc = subprocess.call([sys.executable, os.path.join(ROOT, "run_ch6.py"), "--run", r["name"],
                                  "--attempt", "%d" % attempt], cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT)
        st, tag_now, _ = latest(r, out_dir, run_ch6.read_selection(out_dir))
        mins = (time.time() - t0) / 60.0
        if rc != 0 or st != "complete" or tag_now != tag or not twin_ok(out_dir, tag):
            print("[campaign] STOP: %s ended with code %d, state '%s' after %.1f min. Console log: %s"
                  % (r["name"], rc, st, mins, log))
            return 1
        made += 1
        print("[campaign] %s  DONE  %s in %.1f min (complete, twins healthy)" % (time.strftime("%Y-%m-%d %H:%M"),
                                                                                r["name"], mins), flush=True)
    print("\n[campaign] stage %s: every run is complete (%d made now)" % (stage, made))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("list", "run"))
    ap.add_argument("--stage", choices=STAGES)
    ap.add_argument("--max", type=int, default=None)
    ap.add_argument("--retry", action="store_true",
                    help="make again, under a new name, a run whose latest attempt did not end complete")
    a = ap.parse_args()
    man = ch6_guard.verify()
    out_dir = results_dir()
    if not os.path.isdir(out_dir):
        print("[campaign] ABORT: results folder not found: %s" % out_dir)
        return 2
    if a.command == "list":
        return cmd_list(out_dir)
    if not a.stage:
        ap.error("run needs --stage")
    if not run_ch6.campaign_build(man):
        print("[campaign] ABORT: %s is a development build; campaign runs are made with a release build only"
              % man.get("version"))
        return 2
    return cmd_run(out_dir, a.stage, a.max, a.retry)


if __name__ == "__main__":
    sys.exit(main())

"""campaign_runner.py - run the registered campaign (campaign_plan.json)
unattended, under the frozen campaign release (R11).

    python campaign_runner.py --dry-run            what would run, in order
    python campaign_runner.py                      run everything still to do
    python campaign_runner.py --max-runs 14        at most 14 runs this session
    python campaign_runner.py --blocks A,C         only these blocks
    python campaign_runner.py --status             progress and integrity

Rules
- A run whose _meta.json says "complete" is skipped (safe to restart any time).
- A run with partial files (results or meta present, not complete) STOPS the
  campaign: nothing is deleted automatically; ask before removing them.
- Each run is a fresh "python run_ch5.py ..." process (the Enterprise 1 FMU
  module does not release its FMUs within a process).
- The campaign stops at the first run that does not finish complete.
- Create a file named STOP_CAMPAIGN in this folder to stop after the current
  run; delete it before starting again.
- Run names come from run_ch5.run_tag (one definition for driver and runner).
From R12 the campaign release is fixed in campaign_release.json (R11): runs
are named after it, checked against its code fingerprints, and refused when a
different release is installed.
Every run's console output is also written to <results>/logs/<run>.log, and a
one-line record of each start, finish and stop to <results>/CH5<rel>_campaign_log.txt.

R14: --plan selects the plan file (default campaign_plan.json, the registered
R11 campaign, whose behaviour is unchanged). A plan may declare its own
campaign release ("campaign_release") and frozen-fingerprint file
("release_file"); entries may carry "period" and "sensing", which reach
run_ch5.py and the run name.
    python campaign_runner.py --plan campaign_plan_g2b.json --dry-run

R15: a plan may list "optional_blocks". Without --blocks, the runner runs only
the other blocks; an optional block runs only when named in --blocks.
--status counts optional blocks separately. Plans without optional blocks
(the R11 plan) behave exactly as before.

R17: entries may also carry the R17 options of run_ch5.py ("uv_target",
"k_scale", "k_perturb", "k_seed", "v_noise_sd", "v_noise_seed", "v_age_min",
"fv_schedule") and, for the probe block KP, "smoke": true with
"probe_every". An entry without them gives exactly the R16 name and
arguments.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
import run_ch5  # noqa: E402

STOP_FILE = HERE / "STOP_CAMPAIGN"
RUN_FILE_SUFFIXES = ("results.csv", "ch5log.csv", "meta.json", "probelog.csv")
CAMPAIGN_FILE = HERE / "campaign_release.json"     # R12: frozen record of the campaign release


def campaign_release(m: dict = None, doc: dict = None) -> dict:
    """The release that makes every campaign run. Releases from R12 on carry
    campaign_release.json (R11's code fingerprints, frozen); R11 itself is the
    campaign release, so without the file the installed release is used.
    R14: a plan document that declares "campaign_release" uses its own
    "release_file" when present; otherwise the installed release when it is
    the declared one; otherwise a record with no fingerprints, so that
    running is refused and status reports every run as a mismatch."""
    if doc is not None and doc.get("campaign_release"):
        f = HERE / doc["release_file"] if doc.get("release_file") else None
        if f is not None and f.is_file():
            return json.loads(f.read_text())
        if m is None:
            m = ch5_guard.load_manifest()
        if m["release"] == doc["campaign_release"]:
            return {"release": m["release"], "code_sha256": m["code"],
                    "k_matrices": {k: v["sha256"] for k, v in m["k_matrices"].items()}}
        return {"release": doc["campaign_release"], "code_sha256": None, "k_matrices": {}}
    if CAMPAIGN_FILE.is_file():
        return json.loads(CAMPAIGN_FILE.read_text())
    if m is None:
        m = ch5_guard.load_manifest()
    return {"release": m["release"], "code_sha256": m["code"],
            "k_matrices": {k: v["sha256"] for k, v in m["k_matrices"].items()}}


def load_plan(path: Path = HERE / "campaign_plan.json") -> list:
    return json.loads(Path(path).read_text())["runs"]


def load_plan_doc(path: Path = HERE / "campaign_plan.json") -> dict:
    return json.loads(Path(path).read_text())


def name_of(m: dict, r: dict, doc: dict = None) -> str:
    """Campaign run name: always named after the campaign release."""
    return run_ch5.run_tag(campaign_release(m, doc)["release"], r["controller"], r["pv"], r["source"], r["weeks"],
                           bool(r.get("smoke", False)), "on", int(r.get("probe_every", 0)),
                           r.get("ev_seed", 42), r.get("replicate", 1),
                           r.get("period", "jan"), r.get("sensing"),
                           **{k: r[k] for k in R17_FIELDS if k in r})


R17_FIELDS = ("uv_target", "k_scale", "k_perturb", "k_seed", "v_noise_sd", "v_noise_seed",
              "v_age_min", "fv_schedule")


def args_of(r: dict) -> list:
    a = ["--controller", r["controller"], "--source", str(r["source"]), "--pv-scale", f"{r['pv']:g}"]
    if r.get("smoke"):                                   # R17 block KP (probe runs)
        a += ["--smoke"]
    else:
        a += ["--weeks", str(r["weeks"])]
    if r.get("probe_every"):
        a += ["--probe-every", str(int(r["probe_every"]))]
    if r.get("ev_seed", 42) != run_ch5.DEFAULT_EV_SEED:
        a += ["--ev-seed", str(r["ev_seed"])]
    if r.get("replicate", 1) > 1:
        a += ["--replicate", str(r["replicate"])]
    if r.get("period", "jan") != "jan":
        a += ["--period", r["period"]]
    if r.get("sensing"):
        a += ["--sensing", r["sensing"]]
    for k in R17_FIELDS:                                 # R17 options, as given in the plan
        if k in r and r[k] is not None:
            v = r[k]
            a += ["--" + k.replace("_", "-"), (f"{v:g}" if isinstance(v, float) else str(v))]
    return a


def state_of(out: Path, name: str) -> str:
    meta = out / f"{name}_meta.json"
    if meta.is_file():
        try:
            if json.loads(meta.read_text()).get("status") == "complete":
                return "done"
        except (ValueError, OSError):
            pass
        return "partial"
    # R14 review fix: only this run's own files count. A glob on f"{name}_*"
    # also matched longer names that extend this one (..._w2_dec, ..._w2_sp,
    # ..._w2_rep2), so a finished December run made its January twin look partial.
    if any((out / f"{name}_{s}").exists() for s in RUN_FILE_SUFFIXES):
        return "partial"
    return "todo"


def subprocess_executor(args: list, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as log:
        p = subprocess.Popen([sys.executable, str(HERE / "run_ch5.py")] + args, cwd=str(HERE),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        for line in p.stdout:
            sys.stdout.write(line)
            log.write(line)
        return p.wait()


def note(out: Path, m: dict, text: str):
    rel = m["release"].split("-")[-1]
    with open(out / f"CH5{rel}_campaign_log.txt", "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now().isoformat(timespec='seconds')}  {text}\n")


def optional_blocks(doc: dict = None) -> set:
    return set((doc or {}).get("optional_blocks", []))


def run_campaign(out: Path, m: dict, plan: list, executor=subprocess_executor, max_runs=None,
                 blocks=None, dry_run=False, doc: dict = None) -> int:
    opt = optional_blocks(doc)
    if blocks is None:
        todo = [r for r in plan if r["block"] not in opt]
        skipped = sorted({r["block"] for r in plan if r["block"] in opt})
        if skipped:
            print(f"[campaign] optional block(s) {', '.join(skipped)} not selected; "
                  f"name them in --blocks to run them")
    else:
        todo = [r for r in plan if r["block"] in blocks]
    states = [(r, name_of(m, r, doc), state_of(out, name_of(m, r, doc))) for r in todo]
    pending = [(r, n) for r, n, s in states if s != "done"]
    print(f"[campaign] {len(todo)} runs selected: {len(todo) - len(pending)} done, {len(pending)} to do")
    camp = campaign_release(m, doc)
    if not dry_run and pending and m["release"] != camp["release"]:
        print(f"[campaign] REFUSED: campaign runs are made by {camp['release']} only, and this folder has "
              f"{m['release']} installed. To finish the campaign, reinstall the {camp['release']} zip, "
              f"run the campaign, then install {m['release']} again. Nothing was run.")
        return 4
    if dry_run:
        for i, (r, n) in enumerate(pending, 1):
            print(f"  {i:2d}. block {r['block']:6s} {n}   python run_ch5.py {' '.join(args_of(r))}")
        return 0
    started = 0
    for r, n in pending:
        if max_runs is not None and started >= max_runs:
            print(f"[campaign] reached --max-runs {max_runs}; stopping (run the same command to continue)")
            return 0
        if STOP_FILE.exists():
            print("[campaign] STOP_CAMPAIGN found; stopping before the next run (delete the file to continue)")
            note(out, m, "stopped by STOP_CAMPAIGN")
            return 0
        if state_of(out, n) == "partial":
            print(f"[campaign] STOP: {n} has partial files from an interrupted run. Nothing was deleted. "
                  f"Tell me before removing them.")
            note(out, m, f"STOP partial {n}")
            return 3
        started += 1
        note(out, m, f"start {n}")
        print(f"\n[campaign] run {started}: block {r['block']}  {n}")
        rc = executor(args_of(r), out / "logs" / f"{n}.log")
        if rc != 0 or state_of(out, n) != "done":
            print(f"[campaign] STOP: {n} did not finish complete (exit {rc}). Log: logs/{n}.log")
            note(out, m, f"STOP failed {n} exit {rc}")
            return 1
        note(out, m, f"done {n}")
    print("[campaign] all selected runs complete")
    return 0


def status(out: Path, m: dict, plan: list, doc: dict = None) -> int:
    by, bad = {}, []
    for r in plan:
        n = name_of(m, r, doc)
        s = state_of(out, n)
        d = by.setdefault(r["block"], {"done": 0, "todo": 0, "partial": 0})
        d[s] += 1
        if s == "done":
            mt = json.loads((out / f"{n}_meta.json").read_text())
            camp = campaign_release(m, doc)
            if mt.get("release") != camp["release"] or mt.get("code_sha256") != camp["code_sha256"]:
                bad.append(n)
    opt = optional_blocks(doc)
    for b, d in by.items():
        print(f"  block {b:6s} done {d['done']:2d}  to do {d['todo']:2d}  partial {d['partial']}"
              + ("   (optional)" if b in opt else ""))
    integ = ("every complete run was made by the campaign release's exact code "
             f"({campaign_release(m, doc)['release']})" if not bad else f"MISMATCH {bad}")
    if not opt:
        tot = sum(d["done"] for d in by.values())
        print(f"[campaign] {tot}/{len(plan)} complete; integrity: " + integ)
    else:
        req = [b for b in by if b not in opt]
        r_done = sum(by[b]["done"] for b in req)
        r_all = sum(sum(by[b].values()) for b in req)
        o_done = sum(by[b]["done"] for b in by if b in opt)
        o_all = sum(sum(by[b].values()) for b in by if b in opt)
        print(f"[campaign] {r_done}/{r_all} required runs complete; optional {o_done}/{o_all}; integrity: " + integ)
    return 0 if not bad else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", nargs="?", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--max-runs", type=int, default=None)
    ap.add_argument("--blocks", default=None, help="comma-separated, e.g. A,C")
    ap.add_argument("--plan", default="campaign_plan.json",
                    help="plan file in this folder (default: the registered R11 campaign)")
    a = ap.parse_args()
    m = ch5_guard.require(__file__)
    out = Path(a.results_dir) if a.results_dir else HERE / "OpenDSS_CSV_Exports" / "results"
    doc = load_plan_doc(HERE / a.plan)
    plan = doc["runs"]
    doc = doc if doc.get("campaign_release") else None          # R11 plan: legacy behaviour
    if a.status:
        return status(out, m, plan, doc)
    blocks = set(a.blocks.split(",")) if a.blocks else None
    return run_campaign(out, m, plan, max_runs=a.max_runs, blocks=blocks, dry_run=a.dry_run, doc=doc)


if __name__ == "__main__":
    sys.exit(main())

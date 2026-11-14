"""rerun_check.py - reruns of runs whose building twins failed (release R12;
rule registered in SCORING_NOTES.md, N12).

A campaign run whose twins froze is set aside, never deleted, in
<results>\\quarantine_frozen\\ and rerun under the campaign release (R11).
For every set-aside run this check requires:
  1. the set-aside copy really froze (twin rule N12), at minute F;
  2. the rerun exists in the results folder, is complete, was made by the
     campaign release with its exact code fingerprints, and its twins are
     healthy over the whole run;
  3. the rerun is IDENTICAL to the set-aside copy at every minute before F,
     in every common column of the engine results and of the side log, and
     in the warm-up record and SoC at the start of logging (metadata), which
     shows the rerun is the same computation and the failure began at F;
  4. (R13) at least MIN_COMPARE_MIN logged minutes lie before F, so the
     comparison has substance: a failure in the spin-up day or the first
     hour of logging cannot be verified this way and is referred to the
     author; and every set-aside run carries a registered campaign run name.
PASS if every set-aside run meets 1-4 (no set-aside run: nothing to check).
Usage: python rerun_check.py [results_dir]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
import ch5_analysis as A  # noqa: E402
import carryover_check as cc  # noqa: E402
import campaign_runner as cr  # noqa: E402

MIN_COMPARE_MIN = 60


def check_one(out: Path, name: str, camp: dict, names=None):
    inv = out / A.INVALID_DIR
    if names is not None and name not in names:
        return False, None, "not a registered campaign run name"
    old = pd.read_csv(inv / f"{name}_results.csv")
    tw_old = A.twin_freeze(old)
    F = tw_old["frozen_from"]
    if F is None:
        return False, None, "set-aside copy shows no twin freeze (not a twin-failure copy)"
    if F - A.WEEKS[1][0] < MIN_COMPARE_MIN:
        return False, F, (f"failure at minute {F} leaves fewer than {MIN_COMPARE_MIN} logged minutes to compare; "
                          "cannot be verified this way - refer to the author")
    mp = out / f"{name}_meta.json"
    if not mp.is_file():
        return False, F, "rerun not found in the results folder"
    meta = json.loads(mp.read_text())
    if meta.get("status") != "complete":
        return False, F, f"rerun status {meta.get('status')}"
    if meta.get("release") != camp["release"] or meta.get("code_sha256") != camp["code_sha256"]:
        return False, F, f"rerun not made by the campaign release's exact code ({camp['release']})"
    new = pd.read_csv(out / f"{name}_results.csv")
    tw_new = A.twin_freeze(new)
    if tw_new["frozen_from"] is not None:
        return False, F, f"rerun's twins also froze, from minute {tw_new['frozen_from']}"
    qm = inv / f"{name}_meta.json"
    if not qm.is_file():
        return False, F, "set-aside copy's metadata not found"
    qmeta = json.loads(qm.read_text())
    for key in ("warmup", "soc_at_log_start_pct"):
        if qmeta.get(key) != meta.get(key):
            return False, F, f"metadata {key} differs between the set-aside copy and the rerun"
    for label, a, b in (("engine results", old, new),
                        ("side log", pd.read_csv(inv / f"{name}_ch5log.csv"), pd.read_csv(out / f"{name}_ch5log.csv"))):
        d = cc.first_difference(a[a["minute"] < F], b[b["minute"] < F])
        if d:
            return False, F, f"{label} differ before minute {F}: {d}"
    n = int((new["minute"] < F).sum())
    return True, F, (f"identical over the {n} logged minutes before the failure and in the warm-up record; "
                     "rerun healthy throughout")


def evaluate(out: Path, camp: dict) -> dict:
    """{run name: (passed, freeze minute, detail)} for every set-aside run."""
    inv = out / A.INVALID_DIR
    if not inv.is_dir():
        return {}
    names = sorted(p.name[: -len("_results.csv")] for p in inv.glob("*_results.csv"))
    m = ch5_guard.load_manifest()
    registered = {cr.name_of(m, r) for r in cr.load_plan()}
    res = {}
    for n in names:
        try:
            res[n] = check_one(out, n, camp, registered)
        except Exception as e:          # unreadable or incomplete files: report, never pass
            res[n] = (False, None, f"could not check: {e}")
    return res


def main() -> int:
    ch5_guard.require(__file__)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    camp = json.loads((HERE / "campaign_release.json").read_text())
    res = evaluate(out, camp)
    if not res:
        print(f"[rerun] no set-aside runs in {out / A.INVALID_DIR}: nothing to check")
        print("RERUN CHECK: PASSED (nothing to check)")
        return 0
    for n, (ok, F, d) in res.items():
        fm = f"froze at minute {F} (day {F // 1440}, {F % 1440 // 60:02d}:{F % 60:02d})" if F is not None else "no freeze found"
        print(f"  {'PASS' if ok else 'FAIL'}  {n}: set-aside copy {fm}; {d}")
    bad = [n for n, r in res.items() if not r[0]]
    print("RERUN CHECK: " + ("PASSED" if not bad else f"NOT PASSED ({len(bad)} of {len(res)}) - send this output"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())

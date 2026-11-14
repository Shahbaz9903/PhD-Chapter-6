"""test_r11.py - the campaign release tools (R11).

S1 run_tag reproduces the exact names of real earlier runs.
S2 EV seed, on the REAL engine EV model: without the option the engine class
   is untouched (seed 42); seeds 43 and 44 draw different sessions from 42 and
   from each other; the same seed twice draws identical sessions.
S3 Campaign plan: 68 runs (A 40, C 10, B 5, D 4, F 1, anchor 8), unique names,
   every run legal under the driver's own scenario rule, every C3-family cell
   registered, every command line parses back to the same run name.
S4 Runner (as the campaign release) with a stand-in executor in a temporary folder: runs in order,
   skips complete runs, honours --max-runs, stops on a failed run, stops
   without running on partial files, stops on STOP_CAMPAIGN.
S5 Carry-over comparison: identical frames pass; one changed cell is found.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    M = ch5_guard.require(__file__, inputs=("g2b_engine.py",))
else:
    M = ch5_guard.load_manifest()
import run_ch5  # noqa: E402
import campaign_runner as cr  # noqa: E402
import carryover_check as cc  # noqa: E402


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    return ok


def s1():
    t = run_ch5.run_tag
    cases = [(t("CH5-R10", "C3RLS", 1, "7", 2, False), "CH5R10_C3RLS_pv1_src7_w2"),
             (t("CH5-R8", "C0", 1, "7", 2, False, "on", 5), "CH5R8_C0_pv1_src7_w2_probe5"),
             (t("CH5-R6", "C0", 1, "7", 1, False), "CH5R6_C0_pv1_src7"),
             (t("CH5-R5", "C1", 1, "7", 1, True), "CH5R5_C1_pv1_src7_smoke"),
             (t("CH5-R3", "C0", 6, "25", 1, True, "on", 5), "CH5R3_C0_pv6_src25_smoke_probe5"),
             (t("CH5-R11", "C3", 6, "7", 2, False, "on", 0, 43), "CH5R11_C3_pv6_src7_w2_evs43"),
             (t("CH5-R11", "C3", 6, "7", 2, False, "on", 0, 42, 2), "CH5R11_C3_pv6_src7_w2_rep2")]
    bad = [(a, b) for a, b in cases if a != b]
    return check("S1 run names match real earlier runs", not bad, f"{len(cases)} names; mismatches {bad}")


def engine():
    sp = importlib.util.spec_from_file_location(f"eng_{id(object())}", str(ch5_guard.input_path("g2b_engine.py", M)))
    e = importlib.util.module_from_spec(sp)
    with contextlib.redirect_stdout(io.StringIO()):
        sp.loader.exec_module(e)
    return e


def sessions(e, seed=None):
    if seed is not None:
        run_ch5.install_ev_seed(e, seed)
    with contextlib.redirect_stdout(io.StringIO()):
        return [tuple(sorted(s.items())) for s in e.EVFleetModel(n_days=15).sessions]


def s2():
    e0 = engine()
    cls0 = e0.EVFleetModel
    s42 = sessions(e0)
    untouched = e0.EVFleetModel is cls0
    s43, s43b, s44 = sessions(engine(), 43), sessions(engine(), 43), sessions(engine(), 44)
    ok = untouched and s43 == s43b and s43 != s42 and s44 != s42 and s44 != s43
    return check("S2 EV seed on the real engine model", ok,
                 f"default class untouched {untouched}; sessions 42/43/44: {len(s42)}/{len(s43)}/{len(s44)}; "
                 f"43 reproducible {s43 == s43b}; all three differ {s43 != s42 and s44 != s42 and s44 != s43}")


def s3():
    plan = cr.load_plan()
    from collections import Counter
    counts = dict(Counter(r["block"] for r in plan))
    names = [cr.name_of(M, r) for r in plan]
    illegal = [n for r, n in zip(plan, names) if run_ch5.scenario_error(r["controller"], r["source"])]
    unreg = [n for r, n in zip(plan, names) if r["controller"].startswith("C3")
             and f"src{r['source']}_pv{r['pv']:g}" not in M["k_matrices"]]
    reparse = []
    for r, n in zip(plan, names):
        old = sys.argv
        sys.argv = ["run_ch5.py"] + cr.args_of(r)
        try:
            a = run_ch5.parse_args()
        finally:
            sys.argv = old
        if run_ch5.run_tag(cr.campaign_release(M)["release"], a.controller, a.pv_scale, a.source, a.weeks,
                           a.smoke, a.features, a.probe_every, a.ev_seed, a.replicate) != n:
            reparse.append(n)
    ok = (len(plan) == 68 and counts == {"A": 40, "C": 10, "B": 5, "D": 4, "F": 1, "anchor": 8}
          and len(set(names)) == 68 and not illegal and not unreg and not reparse)
    return check("S3 campaign plan complete and legal", ok,
                 f"{len(plan)} runs {counts}; unique {len(set(names))}; illegal {illegal}; unregistered {unreg}; "
                 f"command lines that do not reproduce their name {reparse}")


def s4():
    # runner mechanics, run as the campaign release (from R12 any other release is refused: test_r12 R6)
    M = dict(globals()["M"], release=cr.campaign_release(globals()["M"])["release"])
    out = Path(tempfile.mkdtemp(prefix="campaign_"))
    plan = cr.load_plan()[:4]
    calls = []

    def ok_exec(args, log):
        r = next(r for r in plan if cr.args_of(r) == args)
        n = cr.name_of(M, r)
        (out / f"{n}_meta.json").write_text(json.dumps({"status": "complete"}))
        calls.append(n)
        return 0

    def fail_exec(args, log):
        calls.append("fail")
        return 1
    with contextlib.redirect_stdout(io.StringIO()):
        a = cr.run_campaign(out, M, plan, executor=ok_exec, max_runs=2)
        n_after_max = len(calls)
        b = cr.run_campaign(out, M, plan, executor=ok_exec)
        n_after_all = len(calls)
        c = cr.run_campaign(out, M, plan, executor=ok_exec)
        n_after_skip = len(calls)
        out2 = Path(tempfile.mkdtemp(prefix="campaign_"))
        calls.clear()
        d = cr.run_campaign(out2, M, plan, executor=fail_exec)
        n_fail = len(calls)
        out3 = Path(tempfile.mkdtemp(prefix="campaign_"))
        (out3 / f"{cr.name_of(M, plan[0])}_results.csv").write_text("minute\n")
        calls.clear()
        e = cr.run_campaign(out3, M, plan, executor=ok_exec)
        n_partial = len(calls)
        cr.STOP_FILE.write_text("stop")
        try:
            calls.clear()
            f = cr.run_campaign(Path(tempfile.mkdtemp(prefix="campaign_")), M, plan, executor=ok_exec)
            n_stop = len(calls)
        finally:
            cr.STOP_FILE.unlink()
    for p in (out, out2, out3):
        shutil.rmtree(p, ignore_errors=True)
    ok = (a == 0 and n_after_max == 2 and b == 0 and n_after_all == 4 and n_after_skip == 4
          and d == 1 and n_fail == 1 and e == 3 and n_partial == 0 and f == 0 and n_stop == 0)
    return check("S4 runner: order, skip, max-runs, stop on failure, partial and STOP file", ok,
                 f"max-runs 2 -> {n_after_max}; finish -> {n_after_all}; rerun ran {n_after_skip - n_after_all}; "
                 f"failure -> exit {d} after {n_fail}; partial -> exit {e}, ran {n_partial}; STOP file -> ran {n_stop}")


def s5():
    a = pd.DataFrame({"minute": range(1440, 1450), "v_17": [0.95] * 10, "state": ["NORMAL"] * 10})
    b = a.copy()
    b.loc[5, "v_17"] = 0.9500001
    same, diff = cc.first_difference(a, a.copy()), cc.first_difference(a, b)
    return check("S5 carry-over comparison", same is None and diff is not None and "v_17" in diff and "1445" in diff,
                 f"identical -> {same}; changed -> {diff}")


def main() -> int:
    ok = [s1(), s2(), s3(), s4(), s5()]
    print("=" * 74)
    print(f"R11 tools: {sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())

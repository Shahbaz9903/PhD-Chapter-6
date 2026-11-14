"""carryover_check.py - the frozen campaign release behaves exactly as the
gated code did (registered in R11).

Pairs
- Carry-over: each campaign run whose plan entry names a gate-run twin (same
  controller, cell, two weeks, seed 42) made under R8, R9 or R10.
- Determinism (Block F): the C3, 7 MVA, PV x6 run and its _rep2 repeat.
Rule: for every pair where both runs exist, the engine results and the side
log are identical in every common column and row, and the warm-up record and
SoC at log start are identical. PASS if every available pair is identical;
pairs not yet run are listed as pending. Any difference: stop interpreting
campaign results and send the output.
Usage: python carryover_check.py [results_dir] [--plan campaign_plan_g2b.json]
R14: --plan checks another plan's pairs (block G of the G2B plan: R14 with
pre sensing against the R11 runs; block F4: the C4 repeat).
R16: the G2B plan also names a twin for every block DS run: the same run
made under R15. C2+ and C3 are unchanged in R16, so each pair must be
identical (evidence that R16 changed C4 only).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
import campaign_runner as cr  # noqa: E402


def first_difference(a: pd.DataFrame, b: pd.DataFrame):
    cols = [c for c in a.columns if c in b.columns]
    if len(a) != len(b):
        return f"row counts differ ({len(a)} vs {len(b)})"
    a, b = a.reset_index(drop=True), b.reset_index(drop=True)
    for c in cols:
        x, y = a[c], b[c]
        if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
            ne = ~((x == y) | (x.isna() & y.isna()))
        else:
            # R16: missing on both sides is equal. pandas 3 keeps a missing text
            # value missing under astype(str), and missing != missing there.
            eq = (x.astype(str) == y.astype(str))
            eq = eq.fillna(False).astype(bool)
            ne = ~(eq | (x.isna() & y.isna()))
        if ne.any():
            i = int(ne.idxmax())
            return f"column {c}, minute {a['minute'].iloc[i] if 'minute' in a else i}: {x.iloc[i]!r} vs {y.iloc[i]!r}"
    return None


def compare_runs(out: Path, n1: str, n2: str):
    for n in (n1, n2):
        if cr.state_of(out, n) != "done":
            return "pending", f"{n} not complete yet"
    for suffix in ("results.csv", "ch5log.csv"):
        d = first_difference(pd.read_csv(out / f"{n1}_{suffix}"), pd.read_csv(out / f"{n2}_{suffix}"))
        if d:
            return "different", f"{suffix}: {d}"
    m1, m2 = (json.loads((out / f"{n}_meta.json").read_text()) for n in (n1, n2))
    for k in ("warmup", "soc_at_log_start_pct"):
        if m1.get(k) != m2.get(k):
            return "different", f"meta {k} differs"
    return "identical", ""


def pairs(m: dict, plan: list, doc: dict = None):
    out = []
    for r in plan:
        if r.get("twin"):
            out.append(("carry-over", cr.name_of(m, r, doc), r["twin"]))
    rep = [r for r in plan if r.get("replicate", 1) > 1]
    for r in rep:
        base = dict(r, replicate=1)
        out.append(("determinism", cr.name_of(m, base, doc), cr.name_of(m, r, doc)))
    return out


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", nargs="?", default=None)
    ap.add_argument("--plan", default="campaign_plan.json")
    a_ = ap.parse_args()
    m = ch5_guard.require(__file__)
    out = Path(a_.results_dir) if a_.results_dir else HERE / "OpenDSS_CSV_Exports" / "results"
    doc = cr.load_plan_doc(HERE / a_.plan)
    plan, doc = doc["runs"], (doc if doc.get("campaign_release") else None)
    res = []
    for kind, a, b in pairs(m, plan, doc):
        s, d = compare_runs(out, a, b)
        res.append(s)
        print(f"  {s.upper():10s} {kind:11s} {a}  vs  {b}" + (f"   [{d}]" if d else ""))
    n_id, n_diff, n_pend = res.count("identical"), res.count("different"), res.count("pending")
    print(f"[carry-over] {n_id} identical, {n_diff} different, {n_pend} pending")
    if n_diff:
        print("CARRY-OVER: NOT PASSED - stop interpreting campaign results and send this output")
        return 1
    print("CARRY-OVER: PASSED so far" + (" (all pairs checked)" if not n_pend else f" ({n_pend} pairs still to run)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

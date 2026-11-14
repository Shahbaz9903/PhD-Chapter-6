"""gatew_check.py - Gate W: a two-week run reproduces a one-week run over the
first week, bit for bit (approved 2 Oct 2026, condition 2).

R7 history: Gate W NOT PASSED (3 Oct 2026) against the R6 one-week run; two
engine horizon defects found (load-jitter normalisation and end padding; FMU
declared stop time) and corrected in R8 (ch5_adapter.install_horizon_fixes).
From R8 both runs are made by the CURRENT release, with the fixes:
    python run_ch5.py --controller C0 --source 7 --pv-scale 1
    python run_ch5.py --controller C0 --source 7 --pv-scale 1 --weeks 2
    python gatew_check.py
PASS requires: both runs complete with identical horizon-fix settings;
engine results and side log identical in every cell over logged minutes
1440-11519; identical warm-up record and SoC at the start of logging.
Usage: python gatew_check.py [--ref RUN] [--test RUN] [results_dir]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

WEEK1_END = 11520


def compare(ref: pd.DataFrame, test: pd.DataFrame):
    """First difference between ref and the matching rows of test, or None."""
    if list(ref.columns) != list(test.columns):
        return f"columns differ: {sorted(set(ref.columns) ^ set(test.columns))[:6]}"
    t = test[test["minute"] < WEEK1_END].reset_index(drop=True)
    r = ref.reset_index(drop=True)
    if len(r) != len(t):
        return f"row counts differ: reference {len(r)}, test week 1 {len(t)}"
    for c in r.columns:
        a, b = r[c], t[c]
        if pd.api.types.is_numeric_dtype(a) and pd.api.types.is_numeric_dtype(b):
            ne = ~((a == b) | (a.isna() & b.isna()))
        else:
            ne = a.astype(str) != b.astype(str)
        if ne.any():
            i = int(ne.idxmax())
            return f"column {c}: first difference at minute {int(r['minute'].iloc[i])} ({a.iloc[i]!r} vs {b.iloc[i]!r}), {int(ne.sum())} cells"
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", nargs="?", default=None)
    ap.add_argument("--ref", default=None)
    ap.add_argument("--test", default=None)
    a = ap.parse_args()
    m = ch5_guard.require(__file__)
    rel = m["release"].split("-")[-1]
    test = a.test or f"CH5{rel}_C0_pv1_src7_w2"
    a.ref = a.ref or f"CH5{rel}_C0_pv1_src7"
    out = Path(a.results_dir) if a.results_dir else HERE / "OpenDSS_CSV_Exports" / "results"
    need = [out / f"{n}_{s}" for n in (a.ref, test) for s in ("results.csv", "ch5log.csv", "meta.json")]
    missing = [p.name for p in need if not p.is_file()]
    if missing:
        print(f"missing: {missing}")
        return 1
    mr, mt = (json.loads((out / f"{n}_meta.json").read_text()) for n in (a.ref, test))
    ok = mr.get("status") == "complete" and mt.get("status") == "complete" and mt.get("weeks") == 2
    print(f"reference {a.ref} ({mr.get('release')}, {mr.get('rows')} rows) vs test {test} "
          f"({mt.get('release')}, weeks {mt.get('weeks')}, {mt.get('rows')} rows)")
    hf_r, hf_t = mr.get("horizon_fixes") or {}, mt.get("horizon_fixes") or {}
    keys = ("resp_jitter_reference_minutes", "fmu_declared_stop_days")
    same_fix = bool(hf_r) and all(hf_r.get(k) == hf_t.get(k) for k in keys)
    ok &= same_fix
    print(f"  horizon fixes  : " + (f"identical {dict((k, hf_r[k]) for k in keys)}" if same_fix
                                    else f"MISSING OR DIFFERENT (reference {hf_r or 'none'}, test {hf_t or 'none'})"))
    for label, suffix in (("engine results", "results.csv"), ("side log", "ch5log.csv")):
        d = compare(pd.read_csv(out / f"{a.ref}_{suffix}"), pd.read_csv(out / f"{test}_{suffix}"))
        ok &= d is None
        print(f"  {label:15s}: " + ("IDENTICAL over week 1" if d is None else f"DIFFERENT - {d}"))
    for key in ("warmup", "soc_at_log_start_pct"):
        same = mr.get(key) == mt.get(key)
        ok &= same
        print(f"  {key:15s}: " + ("identical" if same else f"DIFFERENT {mr.get(key)} vs {mt.get(key)}"))
    print("GATE W: " + ("PASSED" if ok else "NOT PASSED - stop; one-week and two-week runs are not comparable"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

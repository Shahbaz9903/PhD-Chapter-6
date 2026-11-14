"""twin_screen.py - did the building twins keep running in every run?
(release R12, extended in R13 to name missing values; rule N12 in
SCORING_NOTES.md, the shared definition in ch5_analysis.twin_freeze)

In a healthy run each building's zone temperature changes every minute
(115 of 115 healthy runs on 7 Oct 2026: longest constant stretch 1 minute).
g2b_engine silently reuses a failed twin's last outputs, so a failure shows
as a zone temperature that stops changing; and when the Enterprise 1 twin
fails to start, the engine logs its zone temperature as NaN.
FROZEN  = either zone temperature constant for 10 or more logged minutes.
MISSING = either zone temperature NaN.
Read-only; reads only the results folder itself (set-aside copies in
quarantine_frozen are not screened).
    python twin_screen.py [results_dir]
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


def main() -> int:
    ch5_guard.require(__file__)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    files = sorted(out.glob("CH5R*_results.csv"))
    print(f"twin screen of {len(files)} runs in {out} (FROZEN = a zone temperature constant "
          f">= {A.TWIN_FREEZE_MIN} min; MISSING = a zone temperature NaN)\n")
    print(f"{'run':44s} {'status':9s} {'wall min':>8s} {'SBRC':>6s} {'Ent1':>6s}  verdict")
    n_bad = 0
    for f in files:
        name = f.name[: -len("_results.csv")]
        meta = out / f"{name}_meta.json"
        st, wall = "-", float("nan")
        if meta.is_file():
            m = json.loads(meta.read_text())
            st, wall = m.get("status", "-"), m.get("wall_clock_min", float("nan"))
        try:
            tw = A.twin_freeze(pd.read_csv(f, usecols=["minute", "sbrc_t_zone", "ent1_t_zone"]))
        except Exception as e:
            print(f"{name:44s} {st:9s} {wall:8.1f}  unreadable: {e}")
            n_bad += 1
            continue
        t = tw["frozen_from"]
        kind = "MISSING (NaN)" if (tw["sbrc_nan_min"] or tw["ent1_nan_min"]) else "FROZEN"
        verdict = "ok" if t is None else f"{kind} from minute {t} (day {t // 1440}, {t % 1440 // 60:02d}:{t % 60:02d})"
        n_bad += t is not None
        print(f"{name:44s} {st:9s} {wall:8.1f} {tw['sbrc_longest_constant_min']:6d} "
              f"{tw['ent1_longest_constant_min']:6d}  {verdict}")
    print(f"\n{n_bad} run(s) FROZEN, MISSING or unreadable; {len(files) - n_bad} ok "
          "(SBRC / Ent1 columns: longest constant zone-temperature stretch, minutes)")
    return 0 if n_bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

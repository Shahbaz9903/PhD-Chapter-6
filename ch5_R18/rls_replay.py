"""rls_replay.py - offline replay of the C3-RLS estimator on a probe record
(release R10). Registered rule (R10_GUIDE.md): the learned estimate must
track the true shared source term better than the fixed registered median.

Truth: at each probed minute, the shared term measured there (median of the
battery cross coefficients dV_b/dP over that minute's probes; own bus and
SBRC at bus 16 excluded; |dP| >= 10 kW).
Replay: the SAME estimator class C3-RLS uses (vr_c3_rls.SharedTermRLS, same
settings), fed that minute's battery probes as observations AFTER the
estimate for that minute is recorded: every comparison is one step ahead.
Metric: median over probed minutes of |estimate - truth| / truth, for the
learned estimate (median + theta) and for the fixed median alone.
PASS if the learned error is smaller.
Caveat printed with the result: probes are rich, regular excitation (14
battery samples every 5 minutes); in closed loop the estimator learns only
from the controller's own and the schedule's changes, which are sparser.
Usage: python rls_replay.py [--cell src7_pv1] [--log FILE] [results_dir]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
from vr_c3_rls import SharedTermRLS, RLSConfig, STORAGE, OWN  # noqa: E402

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]


def truth_at(g: pd.DataFrame) -> float:
    xs = []
    for lev in STORAGE:
        s = g[(g.lever == lev) & (g.dp_inj_kw.abs() >= 10)]
        for b in BUSES:
            if b == OWN[lev] or (lev == "bess:SBRC" and b == "16"):
                continue
            c = (s[f"dv_{b}"] / s.dp_inj_kw).dropna()
            xs += c.tolist()
    return float(np.median(xs)) if xs else float("nan")


def replay(probe: pd.DataFrame, k_doc: dict, cfg: RLSConfig = None):
    k_base = {b: dict(row) for b, row in k_doc["K"].items()}
    est = SharedTermRLS(k_base, k_doc, cfg)
    rows = []
    for minute, g in probe.groupby("minute", sort=True):
        c_true = truth_at(g)
        rows.append((minute, c_true, est.c_med, est.c_med + est.theta))
        for _, r in g[g.lever.isin(STORAGE) & (g.dp_inj_kw.abs() >= 10)].iterrows():
            est.observe({b: float(r[f"dv_{b}"]) for b in BUSES}, {r.lever: float(r.dp_inj_kw)})
    df = pd.DataFrame(rows, columns=["minute", "truth", "fixed", "learned"]).dropna()
    e_fix = float(np.median((df.fixed - df.truth).abs() / df.truth))
    e_rls = float(np.median((df.learned - df.truth).abs() / df.truth))
    return e_fix, e_rls, est, df


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", nargs="?", default=None)
    ap.add_argument("--cell", default="src7_pv1")
    ap.add_argument("--log", default="CH5R8_C0_pv1_src7_w2_probe5_probelog.csv")
    a = ap.parse_args()
    m = ch5_guard.require(__file__)
    out = Path(a.results_dir) if a.results_dir else HERE / "OpenDSS_CSV_Exports" / "results"
    lp = out / a.log
    if not lp.is_file():
        print(f"missing {lp}")
        return 1
    k_doc = json.loads((HERE / m["k_matrices"][a.cell]["file"]).read_text())
    e_fix, e_rls, est, df = replay(pd.read_csv(lp), k_doc)
    days = df.minute.floordiv(1440).nunique()
    print(f"replay of {lp.name} with the registered {a.cell} matrix: {len(df)} probed minutes over {days} days")
    print(f"  shared term: registered median {est.c_med * 1e5:.4f}e-5 pu/kW; truth ranged "
          f"{df.truth.min() * 1e5:.3f} to {df.truth.max() * 1e5:.3f}e-5")
    print(f"  one-step-ahead median error: fixed median {100 * e_fix:.2f} %, learned {100 * e_rls:.2f} % "
          f"({100 * (1 - e_rls / e_fix):+.1f} % change); {est.n_upd} updates; theta stayed within "
          f"[{est.lo * 1e5:+.3f}, {est.hi * 1e5:+.3f}]e-5")
    print("  caveat: probes give regular, rich excitation; closed-loop learning is sparser (Gate 3d tests that)")
    ok = e_rls < e_fix
    print("REPLAY: " + ("PASSED - the learned estimate tracks the shared term better than the fixed median"
                        if ok else "NOT PASSED - stop; the estimator does not improve on the fixed median"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

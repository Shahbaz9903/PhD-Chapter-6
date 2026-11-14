"""blocke_window_check.py - are the holiday-Monday matrices representative?
(release R7; rule approved by the author on 2 Oct 2026, condition 3)

All 13 Block E matrices were measured on Monday 2 Jan 2023, a public holiday.
One two-week probe run at 7 MVA PV x1 tests them:
    python run_ch5.py --controller C0 --source 7 --pv-scale 1 --probe-every 5 --weeks 2
    python blocke_window_check.py
REGISTERED RULE: compute the median coefficients over the whole two-week
probe log (build_k_probe estimator). If each of the seven battery own-bus
coefficients AND the shared source term (median battery cross term, SBRC at
bus 16 excluded) is within 5 % of the registered src7_pv1 matrix: KEEP all
13 matrices. Otherwise: RE-MEASURE all 13 cells over two weeks before Gate 3b.
Weekday-only medians and per-day source terms are printed for information;
they do not enter the decision.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
import build_k_probe as bk  # noqa: E402

TOL = 0.05
UNITS = ["bess:SBRC", "bess:MikeCodd", "bess:SciSpace", "bess:iAccel", "bess:AIIM",
         "bess:Central", "bess:Ent1"]
WORKDAYS = {2, 3, 4, 5, 8, 9, 10, 11, 12}       # Tue 3-Fri 6, Mon 9-Fri 13 Jan (day index)


def source_term(K):
    xs = [K[b][u] for u in UNITS for b in bk.BUSES
          if b != bk.OWN[u] and not (u == "bess:SBRC" and b == "16") and u in K[b]]
    return float(np.median(xs))


def decide(K_reg, K_new):
    rows, ok = [], True
    for u in UNITS:
        b = bk.OWN[u]
        e = abs(K_new[b][u] / K_reg[b][u] - 1)
        ok &= e <= TOL
        rows.append((f"{u.replace('bess:', '')} own bus {b}", K_reg[b][u], K_new[b][u], e))
    sr, sn = source_term(K_reg), source_term(K_new)
    e = abs(sn / sr - 1)
    ok &= e <= TOL
    rows.append(("shared source term", sr, sn, e))
    return ok, rows


def main() -> int:
    m = ch5_guard.require(__file__)
    rel = m["release"].split("-")[-1]
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    run = f"CH5{rel}_C0_pv1_src7_w2_probe5"
    lp, mp = out / f"{run}_probelog.csv", out / f"{run}_meta.json"
    if not lp.is_file() or not mp.is_file():
        print(f"missing {lp.name} or its meta")
        return 1
    meta = json.loads(mp.read_text())
    if meta.get("status") != "complete" or meta.get("weeks") != 2:
        print(f"{run}: status {meta.get('status')}, weeks {meta.get('weeks')} - not usable")
        return 1
    K_reg = json.loads((HERE / m["k_matrices"]["src7_pv1"]["file"]).read_text())["K"]
    probe = pd.read_csv(lp)
    K_new, _ = bk.coefficients(probe)
    ok, rows = decide(K_reg, K_new)
    print(f"two-week probe log {lp.name}: {len(probe)} samples over "
          f"{probe['minute'].floordiv(1440).nunique()} days")
    print(f"{'quantity (1e-5 pu/kW)':28s} {'holiday':>9s} {'2 weeks':>9s} {'diff':>7s}")
    for name, a, b, e in rows:
        print(f"{name:28s} {a * 1e5:9.4f} {b * 1e5:9.4f} {100 * e:6.2f} %{'' if e <= TOL else '  > 5 %'}")
    wk = probe[probe["minute"].floordiv(1440).isin(WORKDAYS)]
    K_wk, _ = bk.coefficients(wk)
    print(f"(information) working days only: shared source term {source_term(K_wk) * 1e5:.4f}, "
          f"AIIM own {K_wk['10']['bess:AIIM'] * 1e5:.4f}")
    days = ["Mon 2 (holiday)", "Tue 3", "Wed 4", "Thu 5", "Fri 6", "Sat 7", "Sun 8",
            "Mon 9", "Tue 10", "Wed 11", "Thu 12", "Fri 13", "Sat 14", "Sun 15"]
    per = []
    for d, g in probe.groupby(probe["minute"] // 1440):
        Kd, _ = bk.coefficients(g)
        per.append(f"{days[int(d) - 1] if 1 <= d <= 14 else d}: {source_term(Kd) * 1e5:.3f}")
    print("(information) shared source term by day: " + "; ".join(per))
    print("DECISION: " + ("KEEP all 13 registered matrices" if ok
                          else "RE-MEASURE all 13 cells over two weeks before Gate 3b"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Gate 1 - validate fb_query before it enters the Chapter 5 control loop.

Criterion (revised 29 Sep 2026 after the provenance audit; see GATE1_STATUS.md)
  A  Electrical: the four tier-5 electrical registrations reproduced to 0.2 %
     (these WERE formed by the codified procedure, so exact reproduction is
     the right test).
  B  Refusal: the Saturday-afternoon held-out window is refused, no_resource.
  C  Thermal, out of sample: fb_query's own prediction for each weekday
     thermal held-out event lies inside fb_query's own band around the
     measured value. Measured values are read from Full_Map, not typed.
     This is an out-of-sample test (the rows are absent from F_b_Core) but
     NOT a blind one: the measurements are known. The blind claim remains
     the Chapter 4 registration.
  Informational, never gating: with --frozen-csv, the frozen file's hash and
  the registered-recipe values, recorded for the Chapter 4 correction.

Why the thermal registrations are not a gate target: the audit showed T1
(-2.0) equals the zone fit without the duration factor the registration
states it applied, and T3 (-1.5) is reproduced by no computation on the
frozen basis. Tuning fb_query toward hand-set numbers would be curve-fitting.

Usage (from the release folder):
  python gate1_regression.py
  python gate1_regression.py --frozen-csv OpenDSS_CSV_Exports\flex_map_v3_frozen.csv
The workbook is the registered input Fb_Lookup_Table_v4.xlsx, located and
hash-verified by ch5_guard (release manifest); nothing else is accepted.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
ch5_guard.require(__file__, inputs=("Fb_Lookup_Table_v4.xlsx",))
from fb_query import FbSurface  # noqa: E402

FROZEN_V3_SHA256 = ("1ce25bf96af3e85735aba07a975fe92c"
                    "ee82a87854f77c86b55fa469b9dd2094")      # Ch.4 S4.3.12
ELEC_TOL = 0.002


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--frozen-csv", default=None)
    return ap.parse_args()


def check(results, crit, name, ok, detail):
    results.append((crit, name, bool(ok), detail))


def main() -> int:
    args = parse_args()
    s = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx"))
    print(f"workbook sha256[:16] = {s.workbook_sha256[:16]}  ({s.path})")
    fm = s.full_map
    core_ids = set(s.core.run_id.astype(str) + "|" + s.core.label.astype(str))
    held = fm[~(fm.run_id.astype(str) + "|" + fm.label.astype(str)).isin(core_ids)
              & fm.run_id.astype(str).str.startswith("FX3_T5")].copy()
    if len(held) != 8:
        sys.exit(f"expected 8 tier-5 held-out rows, found {len(held)}")
    R = []

    # ---- A: electrical, codified procedure --------------------------------
    for name, target, got in [
        ("E1 linearity MikeCodd +25, bus 12", 3.804e-4,
         s.query_storage_dV("MikeCodd", "summer", 25.0).dV_pu),
        ("E2 superposition, bus 12", 7.7458e-4,
         s.portfolio_dV([("MikeCodd", 50.0), ("Central", 50.0)], "summer", "12")[0]),
        ("E3 superposition, bus 13", 7.1879e-4,
         s.portfolio_dV([("MikeCodd", 50.0), ("Central", 50.0)], "summer", "13")[0]),
        ("E4 extrapolation SBRC +100, bus 17", 5.779e-3,
         s.query_storage_dV("SBRC", "summer", 100.0).dV_pu),
    ]:
        err = abs(got / target - 1)
        check(R, "A", name, err < ELEC_TOL,
              f"registered {target:.5g} pu, got {got:.5g} ({100*err:.2f} %)")

    # ---- B: refusal on the Saturday-afternoon window -----------------------
    wk = held[(held.lever == "sbrc_mode") & (held.day_type == "weekend")]
    row = wk.iloc[0]
    ref_mean = float(row.ref_HVAC_kWh) / (float(row.duration_min) / 60.0)
    q = s.query_sbrc("summer", int(row["mode"]), float(row.duration_min),
                     float(row.zone_SBRC_C), ref_mean_hvac_kW=ref_mean)
    check(R, "B", f"T4 Saturday 13:00 (ref mean {ref_mean:.3f} kW)",
          q.refused and "no_resource" in q.reason,
          q.reason if q.refused else f"answered {q.dP_kW:+.2f} kW")

    # ---- C: thermal out-of-sample, own band --------------------------------
    th = held[(held.lever == "sbrc_mode") & (held.day_type == "weekday")]
    names = {90: "T1 90-min interpolation", 11: "T2 unseen 11:00 start"}
    for _, r in th.iterrows():
        label = (names[90] if r.duration_min == 90 else
                 names[11] if r.start_h == 11 else "T3 portfolio thermal")
        q = s.query_sbrc("summer", int(r["mode"]), float(r.duration_min),
                         float(r.zone_SBRC_C))
        meas = float(r.dP_mean_kW)
        if q.refused:
            check(R, "C", label, False, f"refused: {q.reason}")
            continue
        err = abs(meas - q.dP_kW)
        check(R, "C", f"{label} (mode {int(r['mode'])}, zone {r.zone_SBRC_C:.2f})",
              err <= q.band_kW,
              f"pred {q.dP_kW:+.3f} +/- {q.band_kW:.2f}, measured {meas:+.3f}, "
              f"|err| {err:.3f} kW, pool n={q.pool_n}"
              + (", interpolated" if q.interpolated else ""))

    # ---- informational: provenance of the registrations --------------------
    info = []
    if args.frozen_csv:
        p = Path(args.frozen_csv)
        if not p.is_file():
            info.append(f"frozen CSV not found: {p}")
        else:
            sha = hashlib.sha256(p.read_bytes()).hexdigest()
            info.append(f"frozen CSV sha256 {sha[:16]}... "
                        + ("MATCHES Ch.4 1ce25bf9" if sha == FROZEN_V3_SHA256
                           else "DOES NOT MATCH - not the frozen basis"))
            if sha == FROZEN_V3_SHA256:
                m = pd.read_csv(p)
                sb = m[(m.kind == "sbrc_mode")
                       & (~m.winter.astype(str).str.lower().eq("true"))]

                def fit(qm):
                    d = sb[(sb["mode"] == qm) & sb.x_tz_sbrc.notna()]
                    b, a = np.polyfit(d.x_tz_sbrc - 22.5, d.dP_evt_kw, 1)
                    return a, b
                cell = lambda qm, du: sb[(sb["mode"] == qm)
                                         & (sb.duration_min == du)].dP_evt_kw.mean()
                for t, qm, z, du, reg in [("T1", 5, 22.12, 90, -2.0),
                                          ("T2", 4, 21.86, 120, -1.0),
                                          ("T3", 5, 22.05, 120, -1.5)]:
                    a, b = fit(qm)
                    f = (1.0 if du == 120 else
                         (0.5 * cell(qm, 60) + 0.5 * cell(qm, 120)) / cell(qm, 120))
                    fit_only = a + b * (z - 22.5)
                    info.append(f"{t}: registered {reg:+.1f} | fit alone {fit_only:+.2f}"
                                f" | fit x factor {fit_only * f:+.2f} (factor {f:.3f})")

    # ---- report ------------------------------------------------------------
    print("\n" + "=" * 86)
    for crit, name, ok, detail in R:
        print(f"{'PASS' if ok else 'FAIL'}  [{crit}] {name:<44} {detail}")
    print("=" * 86)
    if info:
        print("Provenance record (informational, not gating):")
        for line in info:
            print("   " + line)
        print("=" * 86)
    by = {c: all(ok for cc, _n, ok, _d in R if cc == c) for c in "ABC"}
    print("  ".join(f"{c}:{'pass' if by[c] else 'FAIL'}" for c in "ABC"))
    passed = all(by.values())
    print("GATE 1: " + ("PASSED" if passed else "NOT PASSED")
          + "  (criterion revised 29 Sep 2026; pending supervisor approval)")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

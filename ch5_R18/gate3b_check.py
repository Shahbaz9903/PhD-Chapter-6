"""gate3b_check.py - Gate 3b: the undervoltage direction on the real system
(design approved by the author on 2 Oct 2026; runs are two weeks, condition
approved the same day). Registered in GATE3B_PROCEDURE.md before any run.

Runs (release R7, --weeks 2, features on): C1, C2, C3 at 7 MVA, PV x1 and
PV x6 (six runs). Every criterion uses all 14 logged days.
 G3b.1 integrity     six runs complete under this release with weeks = 2;
                     each C3 run used its cell's registered matrix (file, SHA)
 G3b.2 engagement    C2 and C3 each >= 30 logged minutes in UNDERVOLTAGE
 G3b.3 physical      as Gate 3 G3.3 (C2, C3)
 G3b.4 accuracy      C3: sign agreement >= 95 %; median relative error <=
                     0.5 x the cell's largest storage own-bus spread
 G3b.5 no harm       statutory UNDERVOLTAGE blocks (10-min mean of any bus
                     < 216 V): C2 <= C1 and C3 <= C1 at each cell
 G3b.6 comfort guard as Gate 3 G3.6 (directional)
 G3b.7 delivery      C3: no battery lever excluded
 G3b.8 direction     over UNDERVOLTAGE minutes, sum of (P_j - P_bg,j) over the
                     seven batteries is > 0 (net discharge or suspended
                     charging) for C2 and C3 at each cell
Determinism is not repeated (shown on the real FMUs in Gate 3, G3.8).
Usage: python gate3b_check.py [results_dir]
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
import gate3_check as g3  # noqa: E402

CELLS = {"1": "src7_pv1", "6": "src7_pv6"}
UNITS = ["sbrc", "mikecodd", "scispace", "iaccel", "aiim", "central", "ent1"]
OWN = {"bess:SBRC": "17", "bess:MikeCodd": "12", "bess:SciSpace": "12", "bess:iAccel": "11",
       "bess:AIIM": "10", "bess:Central": "13", "bess:Ent1": "14"}


def run_name(rel, kind, pv):
    return f"CH5{rel}_{kind}_pv{pv}_src7_w2"


def uv_blocks(df):
    v = df[[c for c in df.columns if c.startswith("v_")]] * 250.0
    means = v.groupby((df["minute"] // 10).to_numpy()).mean()
    return int((means < g3.STAT_LO).any(axis=1).sum())


def evaluate(out: Path, m: dict) -> list:
    rel = m["release"].split("-")[-1]
    R, missing = {}, {}
    for pv in CELLS:
        for kind in ("C1", "C2", "C3"):
            r, why = g3.load_run(out, run_name(rel, kind, pv))
            if r is None:
                missing[(kind, pv)] = why
            R[(kind, pv)] = r
    res = []
    bad = []
    for (kind, pv), r in R.items():
        if r is None:
            continue
        mt = r["meta"]
        good = (mt.get("status") == "complete" and mt.get("release") == m["release"]
                and mt.get("weeks") == 2)
        if kind == "C3":
            reg = m["k_matrices"].get(CELLS[pv], {})
            km = mt.get("k_matrix", {})
            good &= (km.get("measured") is True and km.get("file") == reg.get("file")
                     and km.get("sha256") == reg.get("sha256"))
        if not good:
            bad.append(f"{kind}/pv{pv}")
    res.append(("G3b.1 integrity", not missing and not bad,
                f"missing {missing}" if missing else (f"bad: {bad}" if bad else
                "6 two-week runs complete; C3 matrices = registered cells")))
    if missing:
        return res

    det, ok = [], True
    for pv in CELLS:
        for kind in ("C2", "C3"):
            n = int((R[(kind, pv)]["df"]["state"] == "UNDERVOLTAGE").sum())
            ok &= n >= 30
            det.append(f"{kind}@pv{pv} {n} min")
    res.append(("G3b.2 engagement (undervoltage)", ok, "; ".join(det)))

    cfgs = g3.bess_configs(m)
    rated = {c["name"].lower(): c["kw_rated"] for c in cfgs}
    lims = {c["name"].lower(): (c["soc_min_pct"], c["soc_max_pct"]) for c in cfgs}
    det, ok = [], True
    for pv in CELLS:
        for kind in ("C2", "C3"):
            df, lg = R[(kind, pv)]["df"], R[(kind, pv)]["log"]
            b = g3.closure_breaks(df, cfgs)
            over = sum(int((df[f"{n}_kw"].abs() > rated[n] + 0.1).sum()) for n in rated)
            socb = sum(int(((df[f"{n}_soc"] < lims[n][0] - 1e-6) | (df[f"{n}_soc"] > lims[n][1] + 1e-6)).sum())
                       for n in rated)
            evb = int(((lg["ev_limit_pct"] < 20.0 - 1e-9) | (lg["ev_limit_pct"] > 100.0 + 1e-9)).sum())
            drb = int(((df["resp_dr_state"] < -1e-9) | (df["resp_dr_state"] > 1 + 1e-9)).sum())
            modeb = int((~df["hvac_mode"].isin([1, 2, 3, 4, 5, 6])).sum()
                        + (~df["hvac_mode_ent1"].isin([0, 1, 2])).sum())
            e1 = 0
            if kind == "C3":
                tr = [int(df["minute"].iloc[i]) // 1440 for i in range(1, len(df))
                      if df["hvac_mode_ent1"].iloc[i - 1] == g3.ENT1_BASE
                      and df["hvac_mode_ent1"].iloc[i] != g3.ENT1_BASE]
                e1 = int((pd.Series(tr).value_counts() > 1).sum()) if tr else 0
            tot = b + over + socb + evb + drb + modeb + e1
            ok &= tot == 0
            det.append(f"{kind}@pv{pv}: closure {b}, rating {over}, soc {socb}, ev {evb}, dr {drb}, "
                       f"modes {modeb}, ent1>1/day {e1}")
    res.append(("G3b.3 physical validity", ok, "; ".join(det)))

    det, ok = [], True
    for pv, cell in CELLS.items():
        lg = R[("C3", pv)]["log"]
        kdoc = json.loads((HERE / m["k_matrices"][cell]["file"]).read_text())
        bound = 0.5 * max(kdoc["stats"][l][b]["spread_rel"] for l, b in OWN.items())
        p, q = [], []
        for c in [c for c in lg.columns if c.startswith("dv_pred_")]:
            sel = lg[c].abs() >= 0.1 / 250.0
            p += lg.loc[sel, c].tolist()
            q += lg.loc[sel, "dv_meas_" + c[len("dv_pred_"):]].tolist()
        p, q = np.array(p), np.array(q)
        if len(p) == 0:
            ok = False
            det.append(f"C3@pv{pv}: no minute with |pred| >= 0.1 V")
            continue
        sign = float(np.mean(np.sign(p) == np.sign(q)))
        med = float(np.median(np.abs(q - p) / np.abs(p)))
        ok &= sign >= 0.95 and med <= bound
        det.append(f"C3@pv{pv}: n={len(p)} sign {100 * sign:.1f} %, median {100 * med:.2f} % "
                   f"(bound {100 * bound:.3f} %)")
    res.append(("G3b.4 dispatch accuracy", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        b1 = uv_blocks(R[("C1", pv)]["df"])
        for kind in ("C2", "C3"):
            bk_ = uv_blocks(R[(kind, pv)]["df"])
            ok &= bk_ <= b1
            det.append(f"{kind}@pv{pv} {bk_} vs C1 {b1}")
    res.append(("G3b.5 no harm vs C1 (UV blocks)", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        for kind in ("C2", "C3"):
            df = R[(kind, pv)]["df"]
            n = badn = 0
            for mc, zc, base in (("hvac_mode", "sbrc_t_zone", g3.SBRC_BASE),
                                 ("hvac_mode_ent1", "ent1_t_zone", g3.ENT1_BASE)):
                for k, z in g3.new_engagements(df, mc, zc, base):
                    n += 1
                    badn += int((k == "shed" and not z < 26.0) or (k == "precool" and not z > 21.0))
            ok &= badn == 0
            det.append(f"{kind}@pv{pv}: {n} engagements, {badn} outside guard")
    res.append(("G3b.6 comfort guard", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        ex = R[("C3", pv)]["meta"].get("delivery_exclusions", []) or []
        nb = sum(1 for e in ex if str(e.get("lever", "")).startswith("bess:"))
        ok &= nb == 0
        det.append(f"C3@pv{pv}: battery exclusions {nb}, building {len(ex) - nb}")
    res.append(("G3b.7 delivery check", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        for kind in ("C2", "C3"):
            df, lg = R[(kind, pv)]["df"], R[(kind, pv)]["log"]
            j = df[["minute", "state"] + [f"bess_{u}_kw" for u in UNITS]].merge(
                lg[["minute"] + [f"bess_{u}_bg_kw" for u in UNITS]], on="minute")
            uv = j[j["state"] == "UNDERVOLTAGE"]
            net = float(sum((uv[f"bess_{u}_kw"] - uv[f"bess_{u}_bg_kw"]).sum() for u in UNITS) / 60.0)
            ok &= net > 0.0
            det.append(f"{kind}@pv{pv}: {net:+.1f} kWh beyond TOU over {len(uv)} UV min")
    res.append(("G3b.8 response direction", ok, "; ".join(det)))
    return res


def main() -> int:
    m = ch5_guard.require(__file__)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    res = evaluate(out, m)
    print("=" * 96)
    for name, ok, detail in res:
        print(f"{'PASS' if ok else 'FAIL'}  {name:36s} {detail}")
    print("=" * 96)
    passed = len(res) == 8 and all(ok for _, ok, _ in res)
    print("GATE 3b: " + ("PASSED" if passed else "NOT PASSED"))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

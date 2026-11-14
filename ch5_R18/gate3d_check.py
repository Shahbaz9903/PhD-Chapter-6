"""gate3d_check.py - functional gate for C3-RLS (release R10).

Runs (two weeks, features on): C3RLS at 7 MVA, PV x1 and PV x6, made by this
release. Baselines: the R8 C1 runs (C1 path unchanged in R10; adapter diff
R9 -> R10 is conditional on kind == "C3RLS" or a new helper).
Criteria: the eight Gate 3b criteria applied to C3-RLS, plus
 G3d.9 estimator: >= 100 updates per run; the logged correction within its
       bounds at every logged minute; at a bound in <= 50 % of logged minutes.
Usage: python gate3d_check.py [results_dir]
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
import gate3b_check as g3b  # noqa: E402

BASE_REL = "R8"
CELLS = {"1": "src7_pv1", "6": "src7_pv6"}


def evaluate(out: Path, m: dict) -> list:
    rel = m["release"].split("-")[-1]
    R, missing = {}, {}
    for pv in CELLS:
        for key, name in (("C3RLS", f"CH5{rel}_C3RLS_pv{pv}_src7_w2"), ("C1", f"CH5{BASE_REL}_C1_pv{pv}_src7_w2")):
            r, why = g3.load_run(out, name)
            R[(key, pv)] = r
            if r is None:
                missing[name] = why
    if missing:
        return [("G3d.1 integrity", False, f"missing {missing}")]
    bad = []
    for pv, cell in CELLS.items():
        mp, mb = R[("C3RLS", pv)]["meta"], R[("C1", pv)]["meta"]
        reg, km = m["k_matrices"].get(cell, {}), mp.get("k_matrix", {})
        hp, hb = mp.get("horizon_fixes") or {}, mb.get("horizon_fixes") or {}
        if not (mp.get("status") == "complete" and mp.get("release") == m["release"] and mp.get("weeks") == 2
                and mp.get("controller") == "C3RLS" and "rls" in mp
                and km.get("measured") is True and km.get("sha256") == reg.get("sha256")):
            bad.append(f"C3RLS/pv{pv}")
        if not (mb.get("status") == "complete" and mb.get("weeks") == 2 and bool(hb)
                and all(hp.get(k) == hb.get(k) for k in ("resp_jitter_reference_minutes", "fmu_declared_stop_days"))):
            bad.append(f"C1 baseline/pv{pv}")
    res = [("G3d.1 integrity", not bad, f"bad: {bad}" if bad else
            "2 C3-RLS runs (registered matrices) + 2 R8 C1 baselines, identical horizon fixes")]

    det, ok = [], True
    for pv in CELLS:
        n = int((R[("C3RLS", pv)]["df"]["state"] == "UNDERVOLTAGE").sum())
        ok &= n >= 30
        det.append(f"pv{pv} {n} min")
    res.append(("G3d.2 engagement (undervoltage)", ok, "; ".join(det)))

    cfgs = g3.bess_configs(m)
    rated = {c["name"].lower(): c["kw_rated"] for c in cfgs}
    lims = {c["name"].lower(): (c["soc_min_pct"], c["soc_max_pct"]) for c in cfgs}
    det, ok = [], True
    for pv in CELLS:
        df, lg = R[("C3RLS", pv)]["df"], R[("C3RLS", pv)]["log"]
        b = g3.closure_breaks(df, cfgs)
        over = sum(int((df[f"{n}_kw"].abs() > rated[n] + 0.1).sum()) for n in rated)
        socb = sum(int(((df[f"{n}_soc"] < lims[n][0] - 1e-6) | (df[f"{n}_soc"] > lims[n][1] + 1e-6)).sum()) for n in rated)
        evb = int(((lg["ev_limit_pct"] < 20.0 - 1e-9) | (lg["ev_limit_pct"] > 100.0 + 1e-9)).sum())
        drb = int(((df["resp_dr_state"] < -1e-9) | (df["resp_dr_state"] > 1 + 1e-9)).sum())
        modeb = int((~df["hvac_mode"].isin([1, 2, 3, 4, 5, 6])).sum() + (~df["hvac_mode_ent1"].isin([0, 1, 2])).sum())
        tr = [int(df["minute"].iloc[i]) // 1440 for i in range(1, len(df))
              if df["hvac_mode_ent1"].iloc[i - 1] == g3.ENT1_BASE and df["hvac_mode_ent1"].iloc[i] != g3.ENT1_BASE]
        e1 = int((pd.Series(tr).value_counts() > 1).sum()) if tr else 0
        tot = b + over + socb + evb + drb + modeb + e1
        ok &= tot == 0
        det.append(f"pv{pv}: closure {b}, rating {over}, soc {socb}, ev {evb}, dr {drb}, modes {modeb}, ent1>1/day {e1}")
    res.append(("G3d.3 physical validity", ok, "; ".join(det)))

    det, ok = [], True
    for pv, cell in CELLS.items():
        lg = R[("C3RLS", pv)]["log"]
        kdoc = json.loads((HERE / m["k_matrices"][cell]["file"]).read_text())
        bound = 0.5 * max(kdoc["stats"][l][b]["spread_rel"] for l, b in g3b.OWN.items())
        p, q = [], []
        for c in [c for c in lg.columns if c.startswith("dv_pred_")]:
            sel = lg[c].abs() >= 0.1 / 250.0
            p += lg.loc[sel, c].tolist(); q += lg.loc[sel, "dv_meas_" + c[8:]].tolist()
        p, q = np.array(p), np.array(q)
        if not len(p):
            ok = False; det.append(f"pv{pv}: no minute with |pred| >= 0.1 V"); continue
        sign = float(np.mean(np.sign(p) == np.sign(q))); med = float(np.median(np.abs(q - p) / np.abs(p)))
        ok &= sign >= 0.95 and med <= bound
        det.append(f"pv{pv}: n={len(p)} sign {100 * sign:.1f} %, median {100 * med:.2f} % (bound {100 * bound:.3f} %)")
    res.append(("G3d.4 dispatch accuracy", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        b1, bk = g3b.uv_blocks(R[("C1", pv)]["df"]), g3b.uv_blocks(R[("C3RLS", pv)]["df"])
        ok &= bk <= b1
        det.append(f"pv{pv} {bk} vs C1 {b1}")
    res.append(("G3d.5 no harm vs C1 (UV blocks)", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        df = R[("C3RLS", pv)]["df"]; n = badn = 0
        for mc, zc, base in (("hvac_mode", "sbrc_t_zone", g3.SBRC_BASE), ("hvac_mode_ent1", "ent1_t_zone", g3.ENT1_BASE)):
            for k, z in g3.new_engagements(df, mc, zc, base):
                n += 1; badn += int((k == "shed" and not z < 26.0) or (k == "precool" and not z > 21.0))
        ok &= badn == 0
        det.append(f"pv{pv}: {n} engagements, {badn} outside guard")
    res.append(("G3d.6 comfort guard", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        ex = R[("C3RLS", pv)]["meta"].get("delivery_exclusions", []) or []
        nb = sum(1 for e in ex if str(e.get("lever", "")).startswith("bess:"))
        ok &= nb == 0
        det.append(f"pv{pv}: battery exclusions {nb}, building {len(ex) - nb}")
    res.append(("G3d.7 delivery check", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        df, lg = R[("C3RLS", pv)]["df"], R[("C3RLS", pv)]["log"]
        j = df[["minute", "state"] + [f"bess_{u}_kw" for u in g3b.UNITS]].merge(
            lg[["minute"] + [f"bess_{u}_bg_kw" for u in g3b.UNITS]], on="minute")
        uv = j[j["state"] == "UNDERVOLTAGE"]
        net = float(sum((uv[f"bess_{u}_kw"] - uv[f"bess_{u}_bg_kw"]).sum() for u in g3b.UNITS) / 60.0)
        ok &= net > 0.0
        det.append(f"pv{pv}: {net:+.1f} kWh beyond TOU over {len(uv)} UV min")
    res.append(("G3d.8 response direction", ok, "; ".join(det)))

    det, ok = [], True
    for pv in CELLS:
        lg, rls = R[("C3RLS", pv)]["log"], R[("C3RLS", pv)]["meta"]["rls"]
        lo, hi = rls["theta_bounds"]
        th = lg["rls_theta"].to_numpy()
        inside = bool(np.all((th >= lo - 1e-15) & (th <= hi + 1e-15)))
        at_b = float(np.mean((np.abs(th - lo) < 1e-15) | (np.abs(th - hi) < 1e-15)))
        n_upd = int(rls["updates"])
        ok &= n_upd >= 100 and inside and at_b <= 0.5
        det.append(f"pv{pv}: {n_upd} updates, within bounds {inside}, at a bound {100 * at_b:.1f} % of minutes, "
                   f"correction {np.nanmin(th) * 1e5:+.3f} to {np.nanmax(th) * 1e5:+.3f}e-5")
    res.append(("G3d.9 estimator", ok, "; ".join(det)))
    return res


def main() -> int:
    m = ch5_guard.require(__file__)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    res = evaluate(out, m)
    print("=" * 96)
    for name, ok, detail in res:
        print(f"{'PASS' if ok else 'FAIL'}  {name:36s} {detail}")
    print("=" * 96)
    passed = len(res) == 9 and all(ok for _, ok, _ in res)
    print("GATE 3d (C3-RLS): " + ("PASSED" if passed else "NOT PASSED"))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

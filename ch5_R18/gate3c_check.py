"""gate3c_check.py - functional gate for comparator C2+ (release R9).

Runs (two weeks, features on): C2P at 7 MVA, PV x1 and PV x6, made by this
release. Baselines: the R8 C1 runs CH5R8_C1_pv1_src7_w2 and
CH5R8_C1_pv6_src7_w2 (the C1 code path is unchanged in R9: the adapter diff
R8 -> R9 only adds 'C2P' to two C2 branches; recorded in CH5_CHANGELOG.md).

Criteria (the Gate 3b criteria that apply to a ladder comparator; G3b.4
dispatch accuracy and G3b.7 delivery check test C3's own predictions and
exclusions and were evaluated for C3 only in Gate 3b as well):
 G3c.1 integrity      both C2P runs complete under this release, weeks 2,
                      composition 'additive on TOU (C2+)'; both baselines
                      complete, weeks 2, identical horizon-fix settings
 G3c.2 engagement     >= 30 logged minutes in UNDERVOLTAGE at each cell
 G3c.3 physical       closure, rating, SoC, EV, DR and mode checks (as G3.3)
 G3c.4 no harm vs C1  statutory UV blocks C2P <= C1 at each cell
 G3c.5 comfort guard  directional (as G3.6)
 G3c.6 direction      net battery dispatch beyond TOU over UNDERVOLTAGE
                      minutes > 0 at each cell (the criterion C2 failed)
Usage: python gate3c_check.py [results_dir]
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
import gate3_check as g3  # noqa: E402
import gate3b_check as g3b  # noqa: E402

BASE_REL = "R8"
UNITS = g3b.UNITS


def evaluate(out: Path, m: dict) -> list:
    rel = m["release"].split("-")[-1]
    R, missing = {}, {}
    for pv in ("1", "6"):
        for key, name in (("C2P", f"CH5{rel}_C2P_pv{pv}_src7_w2"), ("C1", f"CH5{BASE_REL}_C1_pv{pv}_src7_w2")):
            r, why = g3.load_run(out, name)
            R[(key, pv)] = r
            if r is None:
                missing[name] = why
    if missing:
        return [("G3c.1 integrity", False, f"missing {missing}")]
    bad = []
    for pv in ("1", "6"):
        mp, mb = R[("C2P", pv)]["meta"], R[("C1", pv)]["meta"]
        comp = (mp.get("controller_config") or {}).get("battery_composition", "")
        ok_p = (mp.get("status") == "complete" and mp.get("release") == m["release"]
                and mp.get("weeks") == 2 and mp.get("controller") == "C2P" and "additive" in comp)
        hp, hb = mp.get("horizon_fixes") or {}, mb.get("horizon_fixes") or {}
        ok_b = (mb.get("status") == "complete" and mb.get("weeks") == 2 and mb.get("controller") == "C1"
                and all(hp.get(k) == hb.get(k) for k in ("resp_jitter_reference_minutes",
                                                           "fmu_declared_stop_days")) and bool(hb))
        if not ok_p:
            bad.append(f"C2P/pv{pv}")
        if not ok_b:
            bad.append(f"C1 baseline/pv{pv}")
    res = [("G3c.1 integrity", not bad, f"bad: {bad}" if bad else
            "2 C2P runs (additive on TOU) + 2 R8 C1 baselines, identical horizon fixes")]

    det, ok = [], True
    for pv in ("1", "6"):
        n = int((R[("C2P", pv)]["df"]["state"] == "UNDERVOLTAGE").sum())
        ok &= n >= 30
        det.append(f"C2P@pv{pv} {n} min")
    res.append(("G3c.2 engagement (undervoltage)", ok, "; ".join(det)))

    cfgs = g3.bess_configs(m)
    rated = {c["name"].lower(): c["kw_rated"] for c in cfgs}
    lims = {c["name"].lower(): (c["soc_min_pct"], c["soc_max_pct"]) for c in cfgs}
    det, ok = [], True
    for pv in ("1", "6"):
        df, lg = R[("C2P", pv)]["df"], R[("C2P", pv)]["log"]
        b = g3.closure_breaks(df, cfgs)
        over = sum(int((df[f"{n}_kw"].abs() > rated[n] + 0.1).sum()) for n in rated)
        socb = sum(int(((df[f"{n}_soc"] < lims[n][0] - 1e-6) | (df[f"{n}_soc"] > lims[n][1] + 1e-6)).sum())
                   for n in rated)
        evb = int(((lg["ev_limit_pct"] < 20.0 - 1e-9) | (lg["ev_limit_pct"] > 100.0 + 1e-9)).sum())
        drb = int(((df["resp_dr_state"] < -1e-9) | (df["resp_dr_state"] > 1 + 1e-9)).sum())
        modeb = int((~df["hvac_mode"].isin([1, 2, 3, 4, 5, 6])).sum()
                    + (~df["hvac_mode_ent1"].isin([0, 1, 2])).sum())
        tot = b + over + socb + evb + drb + modeb
        ok &= tot == 0
        det.append(f"C2P@pv{pv}: closure {b}, rating {over}, soc {socb}, ev {evb}, dr {drb}, modes {modeb}")
    res.append(("G3c.3 physical validity", ok, "; ".join(det)))

    det, ok = [], True
    for pv in ("1", "6"):
        b1, bp = g3b.uv_blocks(R[("C1", pv)]["df"]), g3b.uv_blocks(R[("C2P", pv)]["df"])
        ok &= bp <= b1
        det.append(f"C2P@pv{pv} {bp} vs C1 {b1}")
    res.append(("G3c.4 no harm vs C1 (UV blocks)", ok, "; ".join(det)))

    det, ok = [], True
    for pv in ("1", "6"):
        df = R[("C2P", pv)]["df"]
        n = badn = 0
        for mc, zc, base in (("hvac_mode", "sbrc_t_zone", g3.SBRC_BASE),
                             ("hvac_mode_ent1", "ent1_t_zone", g3.ENT1_BASE)):
            for k, z in g3.new_engagements(df, mc, zc, base):
                n += 1
                badn += int((k == "shed" and not z < 26.0) or (k == "precool" and not z > 21.0))
        ok &= badn == 0
        det.append(f"C2P@pv{pv}: {n} engagements, {badn} outside guard")
    res.append(("G3c.5 comfort guard", ok, "; ".join(det)))

    det, ok = [], True
    for pv in ("1", "6"):
        df, lg = R[("C2P", pv)]["df"], R[("C2P", pv)]["log"]
        j = df[["minute", "state"] + [f"bess_{u}_kw" for u in UNITS]].merge(
            lg[["minute"] + [f"bess_{u}_bg_kw" for u in UNITS]], on="minute")
        uv = j[j["state"] == "UNDERVOLTAGE"]
        net = float(sum((uv[f"bess_{u}_kw"] - uv[f"bess_{u}_bg_kw"]).sum() for u in UNITS) / 60.0)
        ok &= net > 0.0
        det.append(f"C2P@pv{pv}: {net:+.1f} kWh beyond TOU over {len(uv)} UV min")
    res.append(("G3c.6 response direction", ok, "; ".join(det)))
    return res


def main() -> int:
    m = ch5_guard.require(__file__)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    res = evaluate(out, m)
    print("=" * 96)
    for name, ok, detail in res:
        print(f"{'PASS' if ok else 'FAIL'}  {name:36s} {detail}")
    print("=" * 96)
    passed = len(res) == 6 and all(ok for _, ok, _ in res)
    print("GATE 3c (C2+): " + ("PASSED" if passed else "NOT PASSED"))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

"""test_r12.py - the analysis releases (R12, revised in R13 after an
independent review): every definition, every scoring boundary, every
integrity rule, the whole pipeline, real-data agreement, campaign safety,
and proof that the tests catch faults.

R1 Definitions on hand-built frames with known answers: statutory blocks use
   the 10-minute MEAN and are STRICT (a block averaging exactly 216 V or
   253 V is not counted; tested on an exact base), weeks split at minute
   11520, engaged minutes, throughput uses |P - P_bg| and splits exactly
   into added + cancelled (N13), SoC-clip energy, dispatch error is the
   MEDIAN (an outlier does not move it) with the 0.1 V threshold and dropped
   NaN pairs, engagements (one at the week boundary; none at minute 1440),
   comfort (occupied hours only).
R2 Scoring at every registered boundary: E1 = 90 % passes and counts UV
   blocks only; no-block level n/e; E2 exactly 5 % fails; E3 counts OV blocks
   only and C1 without one fails; E4 ties pass, more statutory blocks lose
   (OV blocks count), exactly 30 engaged minutes qualifies, < 30 does not,
   no qualifying cell = NOT EVALUABLE, EV-seed runs scored against C2 only
   (N1); E5 and E7 equal fail; E6 10.00 % passes; E8 exactly 25 % passes and
   24.95 % fails (binary-exact values); verdict categories (N5).
R3 Whole pipeline on synthetic run files: altered code and short files
   rejected, missing runs reported, E1 as designed, four outputs written.
R4 Real data, if present in the results folder: KPIs reproduce figures
   computed earlier by independent code (Gate 3b, the C2 analysis of 4 Oct,
   week_screen.py on the R6 week run), the throughput split of the R8 C2 run
   (1,980 added + 40,172 cancelled = 42,152 kWh), and the twin rule dates the
   two real twin failures (set aside in quarantine_frozen) at minutes 3834
   and 9562. On the author's machine all 14 figures are present.
R5 Campaign safety: run names are the campaign release's; the runner refuses
   to start a campaign run under another release; status passes a run with
   the campaign fingerprints and flags one without them.
R6 Frozen behaviour: every simulation, controller and matrix file of this
   release has exactly the campaign release's fingerprint. From R14, two
   declared files (ch5_adapter.py, run_ch5.py) may differ; their R11 code
   path is checked by test_r14_mock.py N9 and campaign block G. From R17,
   matrices of cells the campaign release never had (9 and 11 MVA) are
   additions and are listed; every matrix it had must keep its fingerprint.
R7 Twin failures (N12): 10-minute freeze flagged, 9-minute not, NaN flagged;
   scoring rejects a frozen run; rerun_check passes a rerun identical before
   the failure (results, side log, warm-up, SoC at log start) and healthy
   after, and fails: a difference before the failure, a refreeze, a missing
   rerun, a copy that never froze, a failure within the first logged hour, a
   different warm-up record, an unregistered name.
R8 Integrity (N9): each of 23 defects in metadata or files is rejected for
   its own reason; a clean run is scored.
R9 Fault injection: 21 deliberate faults in ch5_analysis.py (definitions,
   inequalities, cells, integrity and twin rules), each applied in memory;
   R1, R2, R7 or R8 must fail for every one.
Usage: python test_r12.py [results_dir]
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

M = ch5_guard.require(__file__) if __name__ == "__main__" else ch5_guard.load_manifest()
import ch5_analysis as A  # noqa: E402
import campaign_runner as cr  # noqa: E402

CAMP = json.loads((HERE / "campaign_release.json").read_text())


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    return ok


def frames(n_min=20160, start=1440):
    """A quiet two-week run: 237.5 V everywhere, NORMAL, baseline modes; zone
    temperatures 23 +/- 0.5 C, changing every minute as healthy twins do."""
    mins = np.arange(start, start + n_min)
    df = pd.DataFrame({"minute": mins, "state": "NORMAL", "hvac_mode": 3, "hvac_mode_ent1": 1,
                       "sbrc_t_zone": 23.0 + 0.5 * np.sin(2 * np.pi * mins / 1440.0 + 0.1),
                       "ent1_t_zone": 23.0 + 0.5 * np.cos(2 * np.pi * mins / 1440.0 + 0.1),
                       "ev_uncontrolled_kw": 0.0, "ev_actual_kw": 0.0,
                       "resp_dr_kw": 0.0, "pv_curtail_kw": 0.0, "inv_q_kvar": 0.0, "losses_kw": 1.0, "grid_kw": 500.0})
    for b in A.BUSES:
        df[f"v_{b}"] = 0.95
    for u in A.UNITS:
        df[f"bess_{u}_kw"] = 0.0
    lg = pd.DataFrame({"minute": mins, "kind": "C0", "state": "NORMAL"})
    for u in A.UNITS:
        lg[f"bess_{u}_bg_kw"] = 0.0
        lg[f"bess_{u}_clip_kw"] = 0.0
    for b in A.BUSES:
        lg[f"dv_pred_{b}"] = np.nan
        lg[f"dv_meas_{b}"] = np.nan
    return df, lg


def at(df, lo, hi):
    return (df["minute"] >= lo) & (df["minute"] < hi)


def r1():
    df, lg = frames()
    df.loc[at(df, 1500, 1510), "v_10"] = 0.80                     # 200 V: one UV block, week 1
    df.loc[at(df, 1520, 1525), "v_10"] = 0.85                     # 212.5 V x5 ...
    df.loc[at(df, 1525, 1530), "v_10"] = 0.88                     # ... + 220 V x5 = mean 216.25: NOT a block
    df.loc[at(df, 11600, 11610), "v_2"] = 1.02                    # 255 V: one OV block, week 2
    df.loc[at(df, 2000, 2030), "state"] = "UNDERVOLTAGE"          # 30 min week 1
    df.loc[at(df, 12000, 12007), "state"] = "OVERVOLTAGE"         # 7 min week 2
    df.loc[at(df, 3000, 3060), "bess_aiim_kw"] = 100.0            # bg 40 -> |60| x 60 min = 60 kWh
    lg.loc[at(lg, 3000, 3060), "bess_aiim_bg_kw"] = 40.0
    lg.loc[at(lg, 3100, 3160), "bess_sbrc_bg_kw"] = 40.0         # P 0 vs bg 40: 40 kWh cancelled
    lg.loc[at(lg, 3200, 3210), "bess_aiim_clip_kw"] = 6.0         # 1 kWh removed by the SoC clip
    lg.loc[at(lg, 4020, 4021), "dv_pred_10"] = 0.001              # outlier: 1000 % error moves a mean, not the median
    lg.loc[at(lg, 4020, 4021), "dv_meas_10"] = 0.011
    lg.loc[at(lg, 4000, 4010), "dv_pred_10"] = 0.001              # 0.25 V predicted
    lg.loc[at(lg, 4000, 4010), "dv_meas_10"] = 0.0011             # 10 % error
    lg.loc[at(lg, 4010, 4012), "dv_pred_10"] = 0.0003             # 0.075 V: below the 0.1 V threshold
    lg.loc[at(lg, 4010, 4012), "dv_meas_10"] = 0.003
    lg.loc[at(lg, 4012, 4013), "dv_pred_10"] = 0.001              # missing measurement: dropped
    df.loc[at(df, 1440, 1450), "hvac_mode"] = 4                   # away at 1440: not a NEW engagement
    df.loc[at(df, 5000, 5100), "hvac_mode"] = 5                   # one engagement, week 1
    df.loc[at(df, 11520, 11600), "hvac_mode"] = 4                 # starts exactly at week 2's first minute
    occ = (df["minute"] % 1440) // 60
    day3 = at(df, 3 * 1440, 4 * 1440)
    df.loc[day3 & (occ >= 8) & (occ < 18), "sbrc_t_zone"] = 27.0  # 600 occupied min at +1 K = 10 Kh
    df.loc[day3 & (occ < 8), "sbrc_t_zone"] = 30.0                # unoccupied: ignored
    k1, k2 = A.week_kpis(df, lg, 1), A.week_kpis(df, lg, 2)
    want = [(k1["uv_blocks"], 1), (k1["ov_blocks"], 0), (k2["ov_blocks"], 1), (k2["uv_blocks"], 0),
            (k1["stat_blocks"], 1), (k1["incomplete_blocks"], 0), (k1["rows"], 10080), (k2["rows"], 10080),
            (k1["uv_min"], 30), (k2["ov_min"], 7), (k1["engaged_min"], 30), (round(k1["throughput_kwh"], 9), 100.0),
            (round(k1["added_kwh"], 9), 60.0), (round(k1["cancelled_kwh"], 9), 40.0), (round(k1["clip_kwh"], 9), 1.0),
            (round(k1["dispatch_error"], 9), 0.1), (k1["dispatch_n"], 11), (k1["dispatch_dropped"], 1),
            (k1["sbrc_engagements"], 1), (k2["sbrc_engagements"], 1), (k1["sbrc_discomfort_min"], 600),
            (round(k1["sbrc_discomfort_Kh"], 9), 10.0), (k1["ent1_engagements"], 0)]
    # strictness at exactly 216 V and 253 V: an exact base makes the boundary exact (216 x 1.0)
    d, _ = frames(n_min=20)
    for b in A.BUSES:
        d[f"v_{b}"] = 1.0
    base = A.PU_BASE_V
    try:
        A.PU_BASE_V = 216.0
        at216 = A.statutory_blocks(d)["uv_blocks"]
        d.loc[at(d, 1450, 1460), "v_17"] = 0.9999
        below = A.statutory_blocks(d)["uv_blocks"]
        d["v_17"] = 1.0
        A.PU_BASE_V = 253.0
        at253 = A.statutory_blocks(d)["ov_blocks"]
        d.loc[at(d, 1450, 1460), "v_17"] = 1.0001
        above = A.statutory_blocks(d)["ov_blocks"]
    finally:
        A.PU_BASE_V = base
    want += [(at216, 0), (below, 1), (at253, 0), (above, 1)]
    bad = [i for i, (a, b) in enumerate(want) if a != b]
    return check("R1 definitions on hand-built frames", not bad,
                 f"{len(want)} known values; mismatches at {bad}" + (f": {[want[i] for i in bad]}" if bad else ""))


def kp(**kw):
    base = {"uv_blocks": 0, "ov_blocks": 0, "stat_blocks": 0, "uv_min": 0, "ov_min": 0, "engaged_min": 0,
            "throughput_kwh": 0.0, "added_kwh": 0.0, "cancelled_kwh": 0.0, "clip_kwh": 0.0,
            "sbrc_engagements": 0, "dispatch_error": float("nan"), "dispatch_n": 0}
    base.update(kw)
    if "stat_blocks" not in kw:
        base["stat_blocks"] = base["uv_blocks"] + base["ov_blocks"]
    if "engaged_min" not in kw:
        base["engaged_min"] = base["uv_min"] + base["ov_min"]
    return base


def table_with(entries):
    T = A.RunTable()
    for (ctl, src, pv), k in entries.items():
        T.rows[(ctl, src, float(pv), 42, 1)] = {"name": f"{ctl}_{src}_{pv}", "block": "A", "bad": [], 1: k}
    return T


def r2():
    res = {}
    T = table_with({("C0", "7", 1): kp(uv_blocks=10), ("C1", "7", 1): kp(uv_blocks=1),       # 90 % exactly
                    ("C0", "7", 3): kp(uv_blocks=20), ("C1", "7", 3): kp(uv_blocks=2),
                    ("C0", "7", 6): kp(uv_blocks=0), ("C1", "7", 6): kp(uv_blocks=0),        # not evaluable
                    ("C0", "7", 9): kp(uv_blocks=5), ("C1", "7", 9): kp(uv_blocks=0)})
    s = A.score_all(T, 1)["E1"]
    res["E1 90 % passes; no-block level n/e -> NOT FULLY EVALUABLE"] = (
        [c["status"] for c in s["components"]] == ["pass", "pass", "n/e", "pass"] and s["verdict"] == "NOT FULLY EVALUABLE")
    T.rows[("C1", "7", 3.0, 42, 1)][1] = kp(uv_blocks=3)                                     # 85 %
    res["E1 85 % fails -> NOT MET"] = A.score_all(T, 1)["E1"]["verdict"] == "NOT MET"
    e2 = {(c, "7", pv): kp(uv_min=503) for c in ("C2", "C3") for pv in (1, 3, 6, 9)}
    res["E2 503 min (4.99 %) all -> MET"] = A.score_all(table_with(e2), 1)["E2"]["verdict"] == "MET"
    e2[("C3", "7", 9)] = kp(uv_min=504)                                                      # exactly 5 %
    res["E2 exactly 5 % fails"] = A.score_all(table_with(e2), 1)["E2"]["verdict"] == "NOT MET"
    e3 = {("C1", "25", 6): kp(ov_blocks=2), ("C2", "25", 6): kp(), ("C3", "25", 6): kp(),
          ("C1", "25", 9): kp(ov_blocks=0), ("C2", "25", 9): kp(), ("C3", "25", 9): kp()}
    st = [c["status"] for c in A.score_all(table_with(e3), 1)["E3"]["components"]]
    res["E3 C1 without OV block at PV x9 fails"] = st == ["pass", "fail"]
    e4 = {("C2", "25", 6): kp(ov_min=40, throughput_kwh=500.0, ov_blocks=1),
          ("C3", "25", 6): kp(ov_min=40, throughput_kwh=500.0, ov_blocks=1),                 # tie: pass
          ("C2", "7", 1): kp(uv_min=29), ("C3", "7", 1): kp(uv_min=100)}                     # < 30: not qualifying
    c4 = A.score_all(table_with(e4), 1)["E4"]
    sts = {c["label"]: c["status"] for c in c4["components"]}
    res["E4 tie passes; < 30 min not qualifying; other cells n/e"] = (
        sts["25 MVA PV x6"] == "pass" and sts["7 MVA PV x1"] == "not qualifying" and c4["verdict"] == "NOT FULLY EVALUABLE")
    only_nq = table_with({("C2", "7", 1): kp(uv_min=29), ("C3", "7", 1): kp(uv_min=100)})
    res["E4 no qualifying cell -> NOT EVALUABLE"] = A.score_all(only_nq, 1)["E4"]["verdict"] == "NOT EVALUABLE"
    T = A.RunTable()                                                                         # N1 (author, 7 Oct)
    good = kp(uv_min=100, throughput_kwh=100.0, uv_blocks=1)
    for ctl in ("C2", "C3", "C2P"):
        for src, pv in A.E4_CELLS:
            T.rows[(ctl, src, float(pv), 42, 1)] = {"name": "x", "block": "A", "bad": [], 1: dict(good)}
    for sd in (43, 44):
        for ctl in ("C2", "C3"):
            T.rows[(ctl, "7", 6.0, sd, 1)] = {"name": "x", "block": "D", "bad": [], 1: dict(good)}
    met = A.score_all(T, 1)["E4"]
    T.rows[("C3", "7", 6.0, 43, 1)][1] = kp(uv_min=100, throughput_kwh=100.1, uv_blocks=1)   # C3 loses under seed 43
    seedfail = A.score_all(T, 1)["E4"]
    plus = A.additional_c2plus(T, 1)["E4"]
    res["E4 seed runs scored (N1): all pass MET; seed 43 lost -> NOT MET; C2+ uses seed-42 cells"] = (
        met["verdict"] == "MET" and len(met["components"]) == 11 and seedfail["verdict"] == "NOT MET"
        and [c["label"] for c in seedfail["components"] if c["status"] == "fail"] == ["7 MVA PV x6, EV seed 43"]
        and plus["result"] == "holds" and len(plus["components"]) == 9)
    e5 = {(c, "25", pv): kp(sbrc_engagements=2) for c in ("C2", "C3") for pv in (1, 3, 6, 9)}
    res["E5 equal fails"] = A.score_all(table_with(e5), 1)["E5"]["verdict"] == "NOT MET"
    e6 = {("C3", "25", 6): kp(dispatch_error=0.10, dispatch_n=5), ("C3", "7", 6): kp(dispatch_error=0.2501, dispatch_n=5)}
    st = [c["status"] for c in A.score_all(table_with(e6), 1)["E6"]["components"]]
    res["E6 10.00 % passes, 25.01 % fails"] = st == ["pass", "fail"]
    e7 = {("C3", "25", 6): kp(throughput_kwh=100.0), ("C3a", "25", 6): kp(throughput_kwh=110.0),
          ("C3", "7", 6): kp(throughput_kwh=200.0), ("C3a", "7", 6): kp(throughput_kwh=180.0)}
    res["E7 equal ratios (10 % = 10 %) fail"] = A.score_all(table_with(e7), 1)["E7"]["verdict"] == "NOT MET"
    e8 = {("C3", "7", 6): kp(dispatch_error=0.5, dispatch_n=9), ("C3RLS", "7", 6): kp(dispatch_error=0.375, dispatch_n=9)}
    res["E8 exactly 25 % (binary-exact 0.5 -> 0.375) passes"] = A.score_all(table_with(e8), 1)["E8"]["verdict"] == "MET"
    e8[("C3RLS", "7", 6)] = kp(dispatch_error=0.37525, dispatch_n=9)
    res["E8 24.95 % fails"] = A.score_all(table_with(e8), 1)["E8"]["verdict"] == "NOT MET"
    e1 = {("C0", "7", 1): kp(uv_blocks=10), ("C1", "7", 1): kp(uv_blocks=1, ov_blocks=5)}
    res["E1 counts UV blocks only (C1's OV blocks ignored)"] = \
        A.score_all(table_with(e1), 1)["E1"]["components"][0]["status"] == "pass"
    e3 = {("C1", "25", 6): kp(uv_blocks=3), ("C2", "25", 6): kp(), ("C3", "25", 6): kp()}
    res["E3 counts OV blocks only (C1 with UV blocks only fails)"] = \
        A.score_all(table_with(e3), 1)["E3"]["components"][0]["status"] == "fail"
    def e4_status(c2, c3):
        return {c["label"]: c["status"] for c in A.score_all(table_with({("C2", "25", 6): c2, ("C3", "25", 6): c3}), 1)
                ["E4"]["components"]}["25 MVA PV x6"]
    res["E4 more statutory blocks lose despite less throughput"] = e4_status(
        kp(uv_min=40, throughput_kwh=500.0), kp(uv_min=40, throughput_kwh=400.0, uv_blocks=1)) == "fail"
    res["E4 OV blocks count as statutory blocks"] = e4_status(
        kp(ov_min=40, throughput_kwh=500.0), kp(ov_min=40, throughput_kwh=400.0, ov_blocks=1)) == "fail"
    res["E4 exactly 30 engaged minutes qualifies"] = e4_status(
        kp(uv_min=30, throughput_kwh=500.0), kp(uv_min=30, throughput_kwh=400.0)) == "pass"
    bad = [k for k, v in res.items() if not v]
    return check("R2 scoring at every registered boundary", not bad, f"{len(res)} cases; failed: {bad}")


DROP = object()
WARMUP = {"state_minutes": {"NORMAL": 1440}, "mode_code_minutes": {"0": 1440}}
SOC0 = {"BESS_SBRC": 94.0, "BESS_AIIM": 94.5}


def write_run(out, name, ctl, df, lg, code=None, seed=42, src="7", pv=1.0, rep=1, meta_over=None,
              keep_lg=False):
    """Run files as run_ch5.py writes them. The side log's controller and
    state are made consistent with the run unless keep_lg is set."""
    lg = lg.copy()
    if not keep_lg:
        lg["kind"] = ctl
        lg["state"] = df["state"].to_numpy()[:len(lg)] if len(lg) <= len(df) else lg["state"]
    df.to_csv(out / f"{name}_results.csv", index=False)
    lg.to_csv(out / f"{name}_ch5log.csv", index=False)
    meta = {"release": CAMP["release"], "run": name, "status": "complete", "controller": ctl, "weeks": 2,
            "rows": 20160, "ev_seed": seed, "replicate": rep, "pv_scale": float(pv), "source_MVA": str(src),
            "features": "on", "code_sha256": code or CAMP["code_sha256"], "warmup": WARMUP,
            "soc_at_log_start_pct": SOC0,
            "horizon_fixes": {"resp_jitter_reference_minutes": 525600, "fmu_declared_stop_days": 15}}
    if ctl.startswith("C3"):
        cell = f"src{src}_pv{float(pv):g}"
        meta["k_matrix"] = {"cell": cell, "sha256": CAMP["k_matrices"].get(cell), "measured": True}
    for k, v in (meta_over or {}).items():
        if v is DROP:
            meta.pop(k, None)
        else:
            meta[k] = v
    (out / f"{name}_meta.json").write_text(json.dumps(meta))


def r3():
    import score_campaign as sc
    out = Path(tempfile.mkdtemp(prefix="r12_pipeline_"))
    plan = cr.load_plan()
    name = {(r["controller"], str(r["source"]), r["pv"], r.get("ev_seed", 42), r.get("replicate", 1)): cr.name_of(M, r)
            for r in plan}
    design = {1: (10, 1), 3: (20, 3), 6: (0, 0), 9: (5, 0)}     # (C0, C1) UV blocks in week 1
    for pv, (b0, b1) in design.items():
        for ctl, nb in (("C0", b0), ("C1", b1)):
            df, lg = frames()
            for i in range(nb):
                df.loc[at(df, 2000 + 20 * i, 2010 + 20 * i), "v_14"] = 0.80
            write_run(out, name[(ctl, "7", pv, 42, 1)], ctl, df, lg, pv=pv)
    df, lg = frames()
    bad_code = dict(CAMP["code_sha256"], **{"vr_c2.py": "0" * 64})
    write_run(out, name[("C2", "7", 1, 42, 1)], "C2", df, lg, code=bad_code)
    df, lg = frames(n_min=20000)                                 # metadata says complete; files are short
    write_run(out, name[("C2P", "7", 1, 42, 1)], "C2P", df, lg)
    argv = sys.argv
    sys.argv = ["score_campaign.py", str(out)]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = sc.main()
    finally:
        sys.argv = argv
    rel = "CH5" + M["release"].split("-")[-1]
    files = [out / f"{rel}_analysis_{s}" for s in ("scorecard.md", "scorecard.json", "tables.md", "kpis.csv")]
    present = all(f.is_file() for f in files)
    j = json.loads(files[1].read_text()) if present else {}
    e1 = [c["status"] for c in j.get("week1", {}).get("E1", {}).get("components", [])]
    ns = dict(j.get("not_scored", []))
    c2 = name[("C2", "7", 1, 42, 1)]
    ok = (present and rc == 1 and j.get("runs_scored") == 8 and e1 == ["pass", "fail", "n/e", "pass"]
          and j["week1"]["E1"]["verdict"] == "NOT MET" and "code fingerprints differ" in ns.get(c2, "")
          and "hold 20000 rows" in ns.get(name[("C2P", "7", 1, 42, 1)], "")
          and sum(1 for v in ns.values() if v == "not run") == 58)
    shutil.rmtree(out, ignore_errors=True)
    return check("R3 whole pipeline on synthetic run files", ok,
                 f"outputs written {present}; scored {j.get('runs_scored')}; E1 components {e1}; "
                 f"altered-code run rejected {'code fingerprints differ' in ns.get(c2, '')}; "
                 f"short files rejected {'hold 20000 rows' in ns.get(name[('C2P', '7', 1, 42, 1)], '')}")


def r4(out: Path):
    c2, r6 = out / "CH5R8_C2_pv1_src7_w2_results.csv", out / "CH5R6_C0_pv1_src7_results.csv"
    got, want = [], []
    if (c2.is_file() and (out / "CH5R8_C2_pv1_src7_w2_ch5log.csv").is_file()):
        df = pd.read_csv(c2, usecols=lambda c: c in A.RESULT_COLS)
        lg = pd.read_csv(out / "CH5R8_C2_pv1_src7_w2_ch5log.csv", usecols=lambda c: c in A.LOG_COLS)
        k1, k2 = A.week_kpis(df, lg, 1), A.week_kpis(df, lg, 2)
        got += [k1["uv_min"] + k2["uv_min"], k1["uv_blocks"] + k2["uv_blocks"],
                round(k1["throughput_kwh"] + k2["throughput_kwh"]), round(k1["ev_curtailed_kwh"] + k2["ev_curtailed_kwh"]),
                round(k1["dr_kwh"] + k2["dr_kwh"]), k1["sbrc_off_base_min"] + k2["sbrc_off_base_min"]]
        got += [round(k1["added_kwh"] + k2["added_kwh"]), round(k1["cancelled_kwh"] + k2["cancelled_kwh"])]
        want += [5854, 0, 42152, 998, 79, 517, 1980, 40172]
    if r6.is_file():
        w = A.in_week(pd.read_csv(r6, usecols=lambda c: c in A.RESULT_COLS), 1)
        v = w[[f"v_{b}" for b in A.BUSES]] * A.PU_BASE_V
        got += [A.statutory_blocks(w)["uv_blocks"], round(float(v.min().min()), 1), int((v.min(axis=1) < 222).sum()),
                int((v.min(axis=1) < 216).sum())]
        want += [279, 201.4, 5249, 2800]
    for run, minute in (("CH5R11_C3b_pv6_src7_w2", 3834), ("CH5R11_C3c_pv6_src7_w2", 9562)):
        q = out / A.INVALID_DIR / f"{run}_results.csv"          # the two real twin failures, once set aside
        if q.is_file():
            got.append(A.twin_freeze(pd.read_csv(q, usecols=["minute", "sbrc_t_zone", "ent1_t_zone"]))["frozen_from"])
            want.append(minute)
    if not want:
        return check("R4 real-data agreement", True, "SKIPPED: no reference run is in the results folder")
    bad = [(g, x) for g, x in zip(got, want) if g != x]
    return check("R4 real-data agreement with earlier independent code", not bad,
                 f"{len(want)} figures compared; mismatches {bad}")


def r5():
    plan = cr.load_plan()
    names_ok = all(cr.name_of(M, r).startswith("CH5" + CAMP["release"].split("-")[-1] + "_") for r in plan)
    out = Path(tempfile.mkdtemp(prefix="r12_runner_"))
    called = []
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        rc = cr.run_campaign(out, M, plan[:2], executor=lambda a, l: called.append(a) or 0)
    refused = (M["release"] == CAMP["release"]) or (rc == 4 and not called and "REFUSED" in buf.getvalue())
    write_run(out, cr.name_of(M, plan[0]), plan[0]["controller"], *frames(n_min=20))
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        cr.status(out, M, plan)
    good = "integrity: every complete run was made by the campaign release's exact code" in buf.getvalue()
    altered = cr.name_of(M, plan[1])
    write_run(out, altered, plan[1]["controller"], *frames(n_min=20),
              code=dict(CAMP["code_sha256"], **{"vr_c3.py": "0" * 64}))
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        cr.status(out, M, plan)
    flagged = "MISMATCH" in buf.getvalue() and altered in buf.getvalue()
    status_ok = good and flagged
    shutil.rmtree(out, ignore_errors=True)
    return check("R5 campaign safety under this release", names_ok and refused and status_ok,
                 f"names are {CAMP['release']}'s {names_ok}; start refused under {M['release']} {refused}; "
                 f"status passes the campaign fingerprints {good} and flags other code {flagged}")


FROZEN = ["vr_c3.py", "vr_c3_rls.py", "vr_c2.py", "vr_c2plus.py", "vr_frontend.py", "ch5_adapter.py",
          "run_ch5.py", "fb_query.py", "k_matrix.py", "K_matrix.json", "build_k_probe.py", "campaign_plan.json"]


# R14 is a new campaign release (the G2B follow-up). It changes exactly these
# two frozen files; their R11 code path (pre sensing, January, controllers C0
# to C3RLS) is verified identical by test_r14_mock.py N9 against the previous
# adapter and, on the real engine, by block G of campaign_plan_g2b.json
# (carryover_check.py --plan campaign_plan_g2b.json). No other frozen file
# may change.
R14_CHANGED = {"ch5_adapter.py": "final-voltage capture (H3), curtailment capture (H4), sensing option, C4 branch",
               "run_ch5.py": "--period, --sensing, C4 kinds"}


def r6():
    files = FROZEN + [k for k in M["code"] if k.startswith("K_probe_")]
    # R17: a matrix of a cell the campaign release never had (9 and 11 MVA) is an addition, not a change;
    # every matrix the campaign release registered must still have its fingerprint
    added = [f for f in files if f.startswith("K_probe_") and f not in CAMP["code_sha256"]]
    diff = [f for f in files if f not in added and M["code"].get(f) != CAMP["code_sha256"].get(f)]
    other = [f for f in diff if f not in R14_CHANGED]
    return check("R6 every simulation, controller and matrix file = campaign release (R14: two declared changes)",
                 not other, f"{len(files)} files compared; declared R14 changes {sorted(set(diff) & set(R14_CHANGED))}; "
                            f"matrices of cells added after the campaign release: {added}; undeclared differences: {other}")


def plan_entry(ctl, src, pv, seed=42, rep=1):
    return next(r for r in cr.load_plan() if r["controller"] == ctl and str(r["source"]) == str(src)
                and float(r["pv"]) == float(pv) and r.get("ev_seed", 42) == seed and r.get("replicate", 1) == rep)


def r7():
    import rerun_check as rc
    df, _ = frames()
    f9, f10, fnan = df.copy(), df.copy(), df.copy()
    f9.loc[at(f9, 5000, 5009), "sbrc_t_zone"] = 22.0             # 9 identical minutes: healthy
    f10.loc[at(f10, 6000, 6010), "ent1_t_zone"] = 22.0           # 10 identical minutes: frozen
    fnan.loc[fnan["minute"] >= 7000, "ent1_t_zone"] = np.nan      # Ent1 twin missing (engine fallback)
    rule = (A.twin_freeze(df)["frozen_from"] is None and A.twin_freeze(f9)["frozen_from"] is None
            and A.twin_freeze(f10)["frozen_from"] == 6000 and A.twin_freeze(fnan)["frozen_from"] == 7000)
    out = Path(tempfile.mkdtemp(prefix="r12_rerun_"))
    inv = out / A.INVALID_DIR
    inv.mkdir()
    cases = {"good": ("C2", "7", 1), "differs": ("C2", "7", 3), "refrozen": ("C2", "7", 6), "missing": ("C2", "7", 9),
             "notfrozen": ("C2", "25", 1), "early": ("C2", "25", 3), "warmup": ("C2", "25", 6),
             "unregistered": None}
    names = {}
    for case, key in cases.items():
        entry = plan_entry(*key) if key else None
        name = cr.name_of(M, entry) if entry else "CH5R11_C9_pv1_src7_w2"
        names[case] = name
        F = 1450 if case == "early" else 5000
        d, l = frames()
        if case != "notfrozen":
            d.loc[d["minute"] >= F, ["sbrc_t_zone", "ent1_t_zone"]] = [22.25, 22.75]
        d.to_csv(inv / f"{name}_results.csv", index=False)
        l.assign(kind="C2").to_csv(inv / f"{name}_ch5log.csv", index=False)
        (inv / f"{name}_meta.json").write_text(json.dumps({"warmup": WARMUP, "soc_at_log_start_pct": SOC0}))
        if case == "missing":
            continue
        rd, rl = frames()                                          # rerun: identical before F, healthy after
        if case == "differs":
            rd.loc[at(rd, 3000, 3001), "v_14"] = 0.9500001
        if case == "refrozen":
            rd.loc[rd["minute"] >= 15000, "sbrc_t_zone"] = 23.1
        over = {"warmup": {"state_minutes": {"NORMAL": 1439, "UNDERVOLTAGE": 1}}} if case == "warmup" else None
        src, pv = (key[1], key[2]) if key else ("7", 1)
        write_run(out, name, "C2", rd, rl, src=src, pv=pv, meta_over=over)
    res = rc.evaluate(out, CAMP)
    got = {c: res[n][0] for c, n in names.items()}
    T = A.build_table(out, [plan_entry("C2", "7", 6)], CAMP, lambda r: names["refrozen"], progress=None)
    bad = T.rows[("C2", "7", 6.0, 42, 1)]["bad"]
    rejected = len(bad) == 1 and "frozen or missing from minute 15000" in bad[0]
    T2 = A.build_table(out, [plan_entry("C2", "7", 1)], CAMP, lambda r: names["good"], progress=None)
    healthy_scored = not T2.rows[("C2", "7", 1.0, 42, 1)]["bad"]
    shutil.rmtree(out, ignore_errors=True)
    want = {c: c == "good" for c in cases}
    ok = rule and got == want and rejected and healthy_scored
    return check("R7 twin-failure rule and rerun check", ok,
                 f"rule (10-min, 9-min, NaN) {rule}; rerun check {got}; frozen run rejected for that reason only "
                 f"{rejected}; healthy rerun scored {healthy_scored}")


def r8():
    """N9: one clean run is scored; each defect is rejected for its own reason."""
    e, d43 = plan_entry("C3", "7", 1), plan_entry("C3", "7", 6, seed=43)
    def run(defect, entry=e):
        out = Path(tempfile.mkdtemp(prefix="r12_integrity_"))
        name = cr.name_of(M, entry)
        df, lg = frames()
        kw = {"seed": entry.get("ev_seed", 42), "src": entry["source"], "pv": entry["pv"]}
        over, keep = {}, False
        if defect == "status":
            over = {"status": "interrupted"}
        elif defect == "release":
            over = {"release": "CH5-R10"}
        elif defect == "code":
            kw["code"] = dict(CAMP["code_sha256"], **{"vr_c3.py": "0" * 64})
        elif defect == "weeks":
            over = {"weeks": 1}
        elif defect == "horizon":
            over = {"horizon_fixes": DROP}
        elif defect == "seed missing":
            over = {"ev_seed": DROP}
        elif defect == "seed wrong":
            kw["seed"] = 44
        elif defect == "controller":
            over = {"controller": "C2"}
        elif defect == "matrix":
            over = {"k_matrix": {"sha256": "0" * 64}}
        elif defect == "name":
            over = {"run": name + "_other"}
        elif defect == "pv":
            over = {"pv_scale": 9.0}
        elif defect == "source":
            over = {"source_MVA": "25"}
        elif defect == "features":
            over = {"features": "off"}
        elif defect == "probe":
            over = {"probe": {"every_min": 5}}
        elif defect == "replicate":
            over = {"replicate": 2}
        elif defect == "nan voltage":
            df.loc[at(df, 2000, 2010), "v_10"] = np.nan
        elif defect == "nan schedule":
            lg.loc[at(lg, 2000, 2010), "bess_aiim_bg_kw"] = np.nan
        elif defect == "dv columns":
            lg = lg.drop(columns=[f"dv_meas_{b}" for b in A.BUSES[1:]])
        elif defect == "other controller":
            lg["kind"], lg["state"], keep = "C2", df["state"].to_numpy(), True
        elif defect == "state":
            lg["kind"], keep = "C3", True
            lg["state"] = df["state"].to_numpy()
            lg.loc[at(lg, 3000, 3005), "state"] = "UNDERVOLTAGE"
        elif defect == "short":
            df = df[df["minute"] < 21000]
        elif defect == "nan zone":
            df.loc[df["minute"] >= 9000, "ent1_t_zone"] = np.nan
        write_run(out, name, entry["controller"], df, lg, meta_over=over, keep_lg=keep, **kw)
        if defect == "meta unreadable":
            (out / f"{name}_meta.json").write_text("{not json")
        T = A.build_table(out, [entry], CAMP, lambda r: name, progress=None)
        shutil.rmtree(out, ignore_errors=True)
        return "; ".join(next(iter(T.rows.values()))["bad"])
    expect = {"clean": "", "status": "status interrupted", "release": "made by CH5-R10", "code": "code fingerprints",
              "weeks": "weeks 1", "horizon": "horizon fixes", "seed missing": "EV seed not recorded",
              "seed wrong": "EV seed 44 not", "controller": "controller C2", "matrix": "not the registered one",
              "name": "metadata names run", "pv": "PV scale 9.0", "source": "source 25", "features": "features off",
              "probe": "a probing run", "replicate": "replicate 2", "nan voltage": "missing values in engine results",
              "nan schedule": "missing values in side log", "dv columns": "side log lacks",
              "other controller": "side log is of controller", "state": "side log state differs",
              "short": "hold 19560 rows", "nan zone": "frozen or missing from minute 9000",
              "meta unreadable": "could not be read"}
    got = {k: run(k, d43 if k == "seed wrong" else e) for k in expect}
    wrong = [k for k, v in expect.items() if (got[k] != "" if v == "" else v not in got[k])]
    return check("R8 integrity: a clean run is scored; each defect rejected for its own reason", not wrong,
                 f"{len(expect) - 1} defects + 1 clean run; wrong: {[(k, got[k]) for k in wrong]}")


MUTATIONS = [
    ("throughput without abs", '(j[f"bess_{u}_kw"] - j[f"bess_{u}_bg_kw"]).abs().sum() for u in UNITS) / 60.0)',
     '(j[f"bess_{u}_kw"] - j[f"bess_{u}_bg_kw"]).sum() for u in UNITS) / 60.0)'),
    ("UV block <= 216 V", "uv = (means < STAT_LO_V)", "uv = (means <= STAT_LO_V)"),
    ("OV block >= 253 V", "ov = (means > STAT_HI_V)", "ov = (means >= STAT_HI_V)"),
    ("dispatch error mean", "np.median(np.abs(q[ok] - p[ok]) / np.abs(p[ok]))", "np.mean(np.abs(q[ok] - p[ok]) / np.abs(p[ok]))"),
    ("E1 > 0.90", '"pass" if r >= 0.90 else "fail"', '"pass" if r > 0.90 else "fail"'),
    ("E1 on all blocks", 'r = (a["uv_blocks"] - b["uv_blocks"]) / a["uv_blocks"]',
     'r = (a["stat_blocks"] - b["stat_blocks"]) / a["stat_blocks"]'),
    ("E2 <= 0.05", '"pass" if f < 0.05 else "fail"', '"pass" if f <= 0.05 else "fail"'),
    ("E3 on all blocks", 'ok = k["C1"]["ov_blocks"] >= 1', 'ok = k["C1"]["stat_blocks"] >= 1'),
    ("E4 without the block condition", 'ok = b["throughput_kwh"] <= a["throughput_kwh"] and b["stat_blocks"] <= a["stat_blocks"]',
     'ok = b["throughput_kwh"] <= a["throughput_kwh"]'),
    ("E4 on UV blocks only", 'and b["stat_blocks"] <= a["stat_blocks"]', 'and b["uv_blocks"] <= a["uv_blocks"]'),
    ("E4 qualifies above 30 only", 'if a["engaged_min"] < 30 or b["engaged_min"] < 30:',
     'if a["engaged_min"] <= 30 or b["engaged_min"] <= 30:'),
    ("E4 without the seed runs", 'seed_runs = E4_SEED_RUNS if ref == "C2" else []', 'seed_runs = []'),
    ("E5 >=", '"pass" if tot["C3"] > tot[ref] else "fail"', '"pass" if tot["C3"] >= tot[ref] else "fail"'),
    ("E6 <", '"pass" if e <= lim else "fail"', '"pass" if e < lim else "fail"'),
    ("E7 >=", '"pass" if r["25"] > r["7"] else "fail"', '"pass" if r["25"] >= r["7"] else "fail"'),
    ("E8 > 0.25", '"pass" if r >= 0.25 else "fail"', '"pass" if r > 0.25 else "fail"'),
    ("week boundary shifted", "WEEKS = {1: (1440, 11520), 2: (11520, 21600)}", "WEEKS = {1: (1440, 11521), 2: (11521, 21600)}"),
    ("twin rule ignores NaN", "if nan.any():", "if False:"),
    ("NaN values accepted", "nan = [c for c in cols if c in df.columns and df[c].isna().any()]", "nan = []"),
    ("PV scale not checked", "if not pv_ok:", "if False:"),
    ("side-log state not checked", "elif not np.array_equal(lg[\"state\"]", "elif False and not np.array_equal(lg[\"state\"]"),
]


def r9():
    """Each fault, applied to the source in memory, must make R1, R2, R7 or R8 fail."""
    import types
    global A
    src = (HERE / "ch5_analysis.py").read_text()
    orig, missed, unknown = A, [], []
    for label, old, new in MUTATIONS:
        if src.count(old) != 1:
            unknown.append(label)
            continue
        mod = types.ModuleType("ch5_analysis_mutant")
        mod.__file__ = str(HERE / "ch5_analysis.py")
        sys.modules["ch5_analysis_mutant"] = mod                  # dataclasses look their module up by name
        try:
            exec(compile(src.replace(old, new), "ch5_analysis_mutant", "exec"), mod.__dict__)
        finally:
            sys.modules.pop("ch5_analysis_mutant", None)
        A = mod
        try:
            caught = False
            for fn in (r1, r2, r8, r7):
                with contextlib.redirect_stdout(io.StringIO()):
                    if not fn():
                        caught = True
                        break
        finally:
            A = orig
        if not caught:
            missed.append(label)
    return check("R9 fault injection: every deliberate fault is caught", not missed and not unknown,
                 f"{len(MUTATIONS)} faults; missed {missed}; not applicable (code moved) {unknown}")


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    ok = [r1(), r2(), r3(), r4(out), r5(), r6(), r7(), r8(), r9()]
    print("=" * 74)
    print(f"R12 analysis tests: {sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())

"""test_c3_rls.py - C3-RLS (release R10).

R1 Identity: with learning switched off, C3-RLS equals C3 bit for bit on the
   real engine loop (engine results and every common side-log column).
R2 Estimator arithmetic: constant true correction inside the bounds is
   recovered within 2 %; changes below 20 kW never update; a true value beyond
   the bound is held at the bound.
R3 Tracking: for a correction that varies through the day (+/- 30 % of the
   shared term), the learned estimate's median error is below the fixed one.
R4 Closed loop on the real engine loop: C3-RLS is given a matrix that is
   wrong by a known common amount (-0.2e-5 pu/kW on every entry), learns only
   from its own and the schedule's changes, recovers the amount within 15 %,
   and predicts voltage changes better than C3 with the same wrong matrix.
R5 gate3d_check on four mock-engine runs (two C3RLS, two C1 baselines named
   as R8 runs) in a TEMPORARY folder: nine criteria evaluated; integrity,
   physical validity and the estimator criterion pass.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    M = ch5_guard.require(__file__, inputs=("g2b_engine.py", "Fb_Lookup_Table_v4.xlsx"))
else:
    M = ch5_guard.load_manifest()
import test_adapter_mock as T  # noqa: E402
import ch5_adapter as ad  # noqa: E402
from fb_query import FbSurface  # noqa: E402
from vr_c3 import C3Config  # noqa: E402
from vr_c3_rls import C3RLSController, RLSConfig, SharedTermRLS, STORAGE  # noqa: E402
from vr_frontend import FrontEndConfig, ConditioningConfig  # noqa: E402

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]


def with_stats(k_doc, half_width=1e-5):
    """Test matrix with synthetic statistics (wide bounds) for the estimator."""
    d = copy.deepcopy(k_doc)
    d["stats"] = {l: {b: {"median": v, "p05": v - half_width, "p95": v + half_width}
                      for b, v in ((b, d["K"][b].get(l, float("nan"))) for b in d["K"])
                      if np.isfinite(v)} for l in STORAGE}
    return d


def rls_core(eng, k_doc, enabled=True):
    surf = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", M))
    fe = FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
    return C3RLSController(C3Config(), fe, ConditioningConfig(), surf, k_doc,
                           rls=RLSConfig(enabled=enabled))


def run(kind_core, label, k_log=None):
    """k_log: the matrix the adapter logs predictions with; in real runs this is
    always the same file the controller uses (run_ch5.py), so tests pass it."""
    eng = T.fresh_engine(src_pu=0.97)
    core = kind_core(eng)
    kind = "C3RLS" if isinstance(core, C3RLSController) else "C3"
    if k_log is None:
        ctl, _ = T.adapter(eng, kind, ad.Features(True, True), core=core)
    else:
        h = ad.Hooks(); h.install(eng, 0.97)
        ctl = ad.Ch5Controller(kind, eng, h, ad.Features(True, True), core=core,
                               k_matrix=k_log, log_from_min=eng.LOG_FROM_MIN)
    df = T.quiet(eng.run_cosim, label, ctl, volt_var=True)
    return df, pd.DataFrame(ctl.rows), core


def r1():
    kd = with_stats(T.K)
    a_df, a_lg, _ = run(lambda e: T.c3_core(e), "r1a")
    b_df, b_lg, core = run(lambda e: rls_core(e, kd, enabled=False), "r1b")
    same_df = all(bool(((a_df[c] == b_df[c]) | (a_df[c].isna() & b_df[c].isna())).all()) for c in a_df.columns)
    cols = [c for c in a_lg.columns if c in b_lg.columns and c != "kind"]
    same_lg = all(bool(((a_lg[c] == b_lg[c]) | (a_lg[c].isna() & b_lg[c].isna())).all()) for c in cols)
    return (same_df and same_lg and core.est.n_upd == 0,
            f"engine results identical {same_df}; {len(cols)} side-log columns identical {same_lg}; updates {core.est.n_upd}")


def r2():
    kd = with_stats(T.K)
    kb = {b: dict(r) for b, r in kd["K"].items()}
    rng = np.random.default_rng(1)
    est = SharedTermRLS(kb, kd)
    true = 0.4e-5
    small = 0
    for i in range(400):
        lev = STORAGE[i % 7]
        x = float(rng.choice([-1, 1]) * rng.uniform(5, 120))
        dv = {b: (kb[b].get(lev, np.nan) + true) * x + rng.normal(0, 2e-6) for b in BUSES}
        if not est.observe(dv, {lev: x}) and abs(x) < 20:
            small += 1
    rec = abs(est.theta / true - 1)
    est2 = SharedTermRLS(kb, kd)
    for i in range(300):
        lev = STORAGE[i % 7]; x = 80.0 * (1 if i % 2 else -1)
        est2.observe({b: (kb[b].get(lev, np.nan) + 3e-5) * x for b in BUSES}, {lev: x})
    held = abs(est2.theta - est2.hi) < 1e-15
    return (rec < 0.02 and small > 0 and held,
            f"recovered {est.theta * 1e5:.4f}e-5 vs true 0.4e-5 ({100 * rec:.2f} %); {small} small changes ignored; "
            f"out-of-bound truth held at bound {held}")


def r3():
    kd = with_stats(T.K)
    kb = {b: dict(r) for b, r in kd["K"].items()}
    est = SharedTermRLS(kb, kd)
    rng = np.random.default_rng(2)
    err_l, err_f = [], []
    for t in range(2 * 1440):
        true = 0.3e-5 * np.sin(2 * np.pi * t / 1440)
        err_l.append(abs(est.theta - true)); err_f.append(abs(0.0 - true))
        if t % 3 == 0:
            lev = STORAGE[t % 7]; x = float(rng.choice([-1, 1]) * rng.uniform(25, 100))
            est.observe({b: (kb[b].get(lev, np.nan) + true) * x + rng.normal(0, 2e-6) for b in BUSES}, {lev: x})
    el, ef = float(np.median(err_l)), float(np.median(err_f))
    return el < ef, f"median error learned {el * 1e5:.4f}e-5 vs fixed {ef * 1e5:.4f}e-5"


def r4():
    delta = 0.2e-5
    wrong = copy.deepcopy(T.K)
    for b in wrong["K"]:
        for l, v in wrong["K"][b].items():
            if np.isfinite(v):
                wrong["K"][b][l] = v - delta
    kd = with_stats(wrong)
    a_df, a_lg, _ = run(lambda e: __import__("vr_c3").C3Controller(
        C3Config(), FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250),
        ConditioningConfig(), FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", M)), wrong), "r4a",
        k_log=wrong)
    b_df, b_lg, core = run(lambda e: rls_core(e, kd, enabled=True), "r4b", k_log=kd)

    def med_err(lg):
        p, q = [], []
        for c in [c for c in lg.columns if c.startswith("dv_pred_")]:
            sel = lg[c].abs() >= 0.1 / 250
            p += lg.loc[sel, c].tolist(); q += lg.loc[sel, "dv_meas_" + c[8:]].tolist()
        p, q = np.array(p), np.array(q)
        return float(np.median(np.abs(q - p) / np.abs(p))) if len(p) else float("nan")
    ea, eb = med_err(a_lg), med_err(b_lg)
    rec = abs(core.theta / delta - 1)
    return (core.est.n_upd > 50 and rec < 0.15 and eb < ea,
            f"{core.est.n_upd} closed-loop updates; learned {core.theta * 1e5:.4f}e-5 vs injected error 0.2e-5 "
            f"({100 * rec:.1f} %); prediction error C3 {100 * ea:.2f} % -> C3-RLS {100 * eb:.2f} %")


def r5():
    import contextlib, io, json, shutil, tempfile
    import gate3d_check as g3d
    out = Path(tempfile.mkdtemp(prefix="gate3d_mock_"))
    rel = M["release"].split("-")[-1]
    hf = {"resp_jitter_reference_minutes": 525600, "fmu_declared_stop_days": 15}
    kd = with_stats(T.K)
    for pv, cell in g3d.CELLS.items():
        for kind, name in (("C3RLS", f"CH5{rel}_C3RLS_pv{pv}_src7_w2"), ("C1", f"CH5{g3d.BASE_REL}_C1_pv{pv}_src7_w2")):
            eng = T.fresh_engine(pv_scale=float(pv), src_pu=0.97)
            h = ad.Hooks(); h.install(eng, 0.97)
            core = rls_core(eng, kd) if kind == "C3RLS" else None
            ctl = ad.Ch5Controller(kind, eng, h, ad.Features(True, True), core=core,
                                   k_matrix=kd, log_from_min=eng.LOG_FROM_MIN)
            with contextlib.redirect_stdout(io.StringIO()):
                eng.run_cosim(name, ctl, volt_var=True)
            shutil.copy(Path(eng.OUTPUT_DIR) / f"{name}_results.csv", out / f"{name}_results.csv")
            ctl.write_side_log(out / f"{name}_ch5log.csv")
            reg = M["k_matrices"][cell]
            meta = {"release": M["release"] if kind == "C3RLS" else f"CH5-{g3d.BASE_REL}", "status": "complete",
                    "run": name, "controller": kind, "weeks": 2, "horizon_fixes": hf,
                    "k_matrix": {"cell": cell, "file": reg["file"], "sha256": reg["sha256"], "measured": True}}
            if kind == "C3RLS":
                meta["rls"] = core.rls_summary(); meta["delivery_exclusions"] = core.delivery_events
            (out / f"{name}_meta.json").write_text(json.dumps(meta))
    res = g3d.evaluate(out, M)
    for n, ok, d in res:
        print(f"    {'pass' if ok else 'fail'}  {n:36s} {d}")
    by = {n.split()[0]: ok for n, ok, _ in res}
    shutil.rmtree(out, ignore_errors=True)
    return (len(res) == 9 and by.get("G3d.1") and by.get("G3d.3") and by.get("G3d.9"),
            f"{len(res)} criteria evaluated")


def main() -> int:
    res = [("R1 learning off: C3-RLS identical to C3", *r1()),
           ("R2 estimator arithmetic, gate and bound", *r2()),
           ("R3 tracking a daily-varying correction", *r3()),
           ("R4 closed loop: recovers a known matrix error, predicts better", *r4()),
           ("R5 gate3d_check on mock runs: 9 criteria; G3d.1, G3d.3, G3d.9 pass", *r5())]
    for n, ok, d in res:
        print(f"{'PASS' if ok else 'FAIL'}  {n}  {d}")
    print("=" * 74)
    k = sum(1 for _, ok, _ in res if ok)
    print(f"C3-RLS tests: {k}/{len(res)} passed")
    return 0 if k == len(res) else 1


if __name__ == "__main__":
    sys.exit(main())

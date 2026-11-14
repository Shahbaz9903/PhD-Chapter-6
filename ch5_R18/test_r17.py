"""test_r17.py - Tests of the R17 additions, against the REAL g2b_engine.run_cosim
loop with the fakes of test_adapter_mock.py (fake network = base + K x
injections, fake twins, fake PV and responsive loads; BESSController,
EVFleetModel, _apply_inverter_control and the minute loop are the engine's
own), plus direct checks of the surface variants and the run names.

Tests
  Q1 Run names: every run of the R11 and G2B plans, and a grid of options,
     gets the same name as under R16 (with --prev: computed by R16's own
     run_tag; without: a fixed list of R16 names); R17 suffixes appear only
     for non-default values, in the documented order.
  Q2 Every entry of every R17 plan in this folder is accepted by the
     driver's argument parser, and the parsed run's name equals the
     runner's name for the entry (one definition end to end).
  Q3 Options are accepted only where they apply (r17_option_error): a seed
     only with its option, finite values only, and values the run name's %g
     formatting keeps distinct; the 9 and 11 MVA sources are the
     interpolated cells.
  Q4 perturbed_k: a plain copy at the defaults; scale exact; per-element
     factors inside [1 - f, 1 + f], reproducible per seed, different
     between seeds; missing elements stay missing and do not change the
     draws of the other elements.
  Q5 Surface variants against the workbook: StateBlindSurface answers
     (estimate and band) do not depend on zone temperature or plant power,
     and equal the row means and the mode's band computed here; PermissiveSurface gives F_b's own answer wherever F_b
     answers, and answers where F_b refuses (idle, pool, duration, weekend,
     activity screen).
  Q6 FS kinds: each is built by build_core with exactly its own change
     (no band; no HVAC; the state-blind or permissive surface; C4-OPT for
     the C4OPTx kinds), and the candidates C4 forms from one observation
     reflect it (thermal band 0; no thermal candidate; magnitudes from the
     variant surface; an idle SBRC answered only by the permissive surface).
  Q7 Every FS kind completes a mock run; the no-HVAC kinds never command an
     HVAC mode.
  Q8 Undervoltage target: build_core sets C3's front-end threshold and C4's
     target (and front end); in the mock contingency C4 engages
     undervoltage in fewer minutes at 218 V than at 222 V and at 224 V.
  Q9 Telemetry age: with age n the core reads, from minute n on, exactly the
     engine's logged final voltages of minute t - n, and C4's curtailment
     input sums to the engine's logged curtailment of minute t - n.
  Q10 Voltage noise: the voltages the core reads differ from what it would
     read without noise by zero-mean noise of the requested standard
     deviation; the same seed reproduces the run exactly, another seed
     does not; the engine's network voltages of the noisy run are logged
     unchanged in kind (the noise reaches only the core).
  Q11 C1P: the engine applies each scheduled mode in exactly the scheduled
     rows (both twins, independently) and the baseline elsewhere; before
     the first event the run is identical to C1 in every column.
  Q12 Schedule validation refuses overlapping events, modes F_b does not
     characterise, events outside the logged window, a file name that does
     not match its id, and duplicate event names.
  Q13 Registered FV schedules (fv_schedule_*.json in this folder): each
     loads within its period's window, has no event on a day F_b was
     sampled on (2 to 8 Jan, 3 to 9 Jul), and lists exactly the events of
     its registered predictions (fv_predictions.json).
  Q14 Carry-over (needs --prev <folder with the R16 release>): for C1, C2P
     (post), C3 (pre and post), C4, C4xS, C4xZ and C4OPT the R16 driver
     construction and adapter and the R17 ones give identical engine
     results and side logs on the mock. Skipped without --prev.
  Q15 With a perturbed controller matrix (x 0.7), the core holds the scaled
     matrix while the dispatch-accuracy log keeps the registered one: on the
     mock, whose network is the registered matrix, dv_pred still equals
     dv_meas, for C4 and for C3.
  Q16 fv_check.py on synthetic data (a mock C1 run as the baseline, a
     registration made with fv_check's own functions, and FV runs built from
     the baseline with known responses): integrity passes; delivered equals
     the imposed response; after_other, matched and state_as_registered as
     constructed; the untouched building shows no coupling; the verdicts run.
     An altered schedule row, an altered prediction and an incomplete run
     each stop the scoring.
  Q17 fv_check's decisions, against values computed here: in band at 0.999
     and not at 1.001 band widths; an unmatched event (0.5 kW before the
     start); a changed decision-minute state; coupling flagged for a building
     moved before its first event; the binomial tail P(X <= k); one event per
     cluster; H4 and H5 in the right direction (each reversed case fails);
     ties excluded from H5; the Holm step-down over H4 and H5 (a pair with
     both unadjusted p between 0.025 and 0.05, neither shown after
     adjustment; the adjusted p equal to the values computed here); the
     descriptive accuracy measures against hand-computed values and on
     answered, matched events only; H2 per run and on one event per calendar
     day (the earliest); the sensitivity without zero-in-band events.
  Q18 Every entry of campaign_plan_r17.json can run under this release: each
     C3 and C4 entry's cell has a registered (measured) matrix whose file
     matches its manifest hash, and each FV entry names a schedule
     registered in the manifest with its predictions.

Usage: python test_r17.py [--prev <folder holding the R16 run_ch5.py and ch5_adapter.py>]
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import hashlib
import importlib.util
import io
import json
import math
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    ch5_guard.require(__file__, inputs=("g2b_engine.py", "Fb_Lookup_Table_v4.xlsx"))
import test_adapter_mock as tam  # noqa: E402
import ch5_adapter as ad  # noqa: E402
import run_ch5  # noqa: E402
import campaign_runner as cr  # noqa: E402
import fb_variants as fv  # noqa: E402
from fv_schedule import FvSchedule  # noqa: E402
from fb_query import FbSurface  # noqa: E402
from vr_c3 import PlantObservation, load_k  # noqa: E402
import vr_c2, vr_c2plus, vr_c3_rls, vr_c4, vr_frontend  # noqa: E402,F401  (pre-import for --prev)

check, quiet = tam.check, tam.quiet
V = 250.0
_SURF = {}


def surface():
    if "s" not in _SURF:
        _SURF["s"] = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", tam.M))
    return _SURF["s"]


def same_frame(x, y):
    return list(x.columns) == list(y.columns) and len(x) == len(y) and all(
        bool(((x[c] == y[c]) | (x[c].isna() & y[c].isna())).all()) for c in x.columns)


def mock_run(kind, sens=None, src_pu=0.97, pv_scale=6.0, core_kw=None, ctl_kw=None, A=None, R=None,
             pv_high=False, days=3):
    A, R = A or ad, R or run_ch5
    eng = tam.fresh_engine(pv_scale=pv_scale, src_pu=src_pu)
    eng.PU_BASE_V_LN = 250.0
    if days != 3:
        eng.SIM_DAYS, eng.STOP_TIME_MIN = days, days * 1440
    if pv_high:                                   # push the PV buses into volt-watt at midday
        eng.OpenDSSWrapper.base_pu = dict(eng.OpenDSSWrapper.base_pu, **{"17": 0.972, "16": 0.97})
    sensing = R.sensing_of(kind, sens)
    h = A.Hooks()
    h.install(eng, src_pu, capture_final=R.capture_final_for(kind, sensing))
    core, K, cfg = R.build_core(kind, eng, h, tam.M, HERE / "K_matrix.json", **(core_kw or {}))
    if K is None:
        K = load_k(HERE / "K_matrix.json")
    ctl = A.Ch5Controller(kind, eng, h, A.Features(True, True), core=core, k_matrix=K,
                          log_from_min=eng.LOG_FROM_MIN, sensing=("pre" if sensing == "none" else sensing),
                          **(ctl_kw or {}))
    df = quiet(eng.run_cosim, f"r17_{kind}", ctl, volt_var=kind != "C0")
    return eng, core, cfg, ctl, df, pd.DataFrame(ctl.rows)


def load_prev(prev):
    """R16's run_ch5 and ch5_adapter as separate modules. The controller
    modules they import are the ones already loaded here; Q14 first checks
    that those files are byte-identical in both releases."""
    mods = {}
    saved = list(sys.path)
    try:
        for name in ("ch5_adapter", "run_ch5"):
            spec = importlib.util.spec_from_file_location(f"{name}_prev", str(Path(prev) / f"{name}.py"))
            mod = importlib.util.module_from_spec(spec)
            sys.modules[f"{name}_prev"] = mod
            spec.loader.exec_module(mod)
            mods[name] = mod
    finally:
        sys.path[:] = saved
    return mods["ch5_adapter"], mods["run_ch5"]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ----------------------------------------------------------------------- Q1-Q4
R16_NAMES = [  # (run_tag arguments, the name R16 gave), from the R16 runs on the author's PC
    (("CH5-R16", "C4OPT", 9, "25", 2, False), {"period": "jun"}, "CH5R16_C4OPT_pv9_src25_w2_jun"),
    (("CH5-R16", "C3", 1, "7", 2, False), {"period": "feb", "sensing": "post"}, "CH5R16_C3_pv1_src7_w2_feb_sp"),
    (("CH5-R16", "C4", 1, "7", 2, False), {"replicate": 2}, "CH5R16_C4_pv1_src7_w2_rep2"),
    (("CH5-R16", "C4xM", 6, "25", 2, False), {}, "CH5R16_C4xM_pv6_src25_w2"),
    (("CH5-R16", "C2P", 6, "7", 2, False), {"sensing": "post"}, "CH5R16_C2P_pv6_src7_w2_sp"),
    (("CH5-R16", "C0", 1, "7", 2, False), {"period": "feb"}, "CH5R16_C0_pv1_src7_w2_feb"),
    (("CH5-R11", "C3", 6, "7", 2, False), {"ev_seed": 43}, "CH5R11_C3_pv6_src7_w2_evs43"),
    (("CH5-R3", "C0", 1, "7", 1, True), {"probe_every": 5}, "CH5R3_C0_pv1_src7_smoke_probe5"),
    (("CH5-R16", "C4", 1, "7", 1, True), {"period": "feb"}, "CH5R16_C4_pv1_src7_smoke_feb"),
]


def q1(prev_rt):
    rt = run_ch5.run_tag
    bad = []
    for args, kw, want in R16_NAMES:
        if rt(*args, **kw) != want:
            bad.append((want, rt(*args, **kw)))
    n_plan = 0
    if prev_rt is not None:
        for plan in ("campaign_plan.json", "campaign_plan_g2b.json"):
            doc = cr.load_plan_doc(HERE / plan)
            for r in doc["runs"]:
                for rel in ("CH5-R11", "CH5-R16", "CH5-R17"):
                    a = (rel, r["controller"], r["pv"], r["source"], r["weeks"], False, "on", 0,
                         r.get("ev_seed", 42), r.get("replicate", 1), r.get("period", "jan"), r.get("sensing"))
                    n_plan += 1
                    if rt(*a) != prev_rt(*a):
                        bad.append((prev_rt(*a), rt(*a)))
        for kind in [k for k in run_ch5.CONTROLLERS if k in prev_rt.__globals__["CONTROLLERS"]]:
            for per in ("jan", "feb", "jun"):
                for sens in ((None,) if run_ch5.sensing_of(kind) in ("none", "post") else (None, "pre", "post")):
                    a = ("CH5-R17", kind, 6, "25", 2, False)
                    kw = {"period": per, "sensing": sens, "ev_seed": 44, "replicate": 3}
                    n_plan += 1
                    if rt(*a, **kw) != prev_rt(*a, **kw):
                        bad.append((prev_rt(*a, **kw), rt(*a, **kw)))
    new = [(rt("CH5-R17", "C3", 1, "7", 2, False, period="feb", sensing="post", uv_target=218),
            "CH5R17_C3_pv1_src7_w2_feb_sp_uv218"),
           (rt("CH5-R17", "C4", 1, "7", 2, False, uv_target=222.0), "CH5R17_C4_pv1_src7_w2"),
           (rt("CH5-R17", "C4", 1, "7", 2, False, k_scale=0.7), "CH5R17_C4_pv1_src7_w2_ks0.7"),
           (rt("CH5-R17", "C3", 1, "7", 2, False, sensing="post", k_perturb=0.3, k_seed=1),
            "CH5R17_C3_pv1_src7_w2_sp_kp0.3s1"),
           (rt("CH5-R17", "C4", 1, "7", 2, False, v_noise_sd=0.5), "CH5R17_C4_pv1_src7_w2_vn0.5"),
           (rt("CH5-R17", "C4", 1, "7", 2, False, v_noise_sd=1.0, v_noise_seed=7), "CH5R17_C4_pv1_src7_w2_vn1s7"),
           (rt("CH5-R17", "C4", 1, "7", 2, False, v_age_min=5), "CH5R17_C4_pv1_src7_w2_age5"),
           (rt("CH5-R17", "C4OPTxN", 9, "25", 2, False, period="feb"), "CH5R17_C4OPTxN_pv9_src25_w2_feb"),
           (rt("CH5-R17", "C1P", 1, "7", 2, False, period="jun", fv_schedule="W1"), "CH5R17_C1P_pv1_src7_w2_jun_W1"),
           (rt("CH5-R17", "C0", 1, "9", 1, True, probe_every=5), "CH5R17_C0_pv1_src9_smoke_probe5"),
           (rt("CH5-R17", "C4", 6, "11", 2, False, ev_seed=43, uv_target=220, replicate=2),
            "CH5R17_C4_pv6_src11_w2_evs43_uv220_rep2")]
    badn = [(a, b) for a, b in new if a != b]
    return check("Q1 run names: R16 names unchanged; R17 suffixes only for non-default values",
                 not bad and not badn,
                 f"{len(R16_NAMES)} fixed R16 names" + (f", {n_plan} names against R16's run_tag" if prev_rt else
                                                        " (pass --prev for the full comparison)")
                 + f", {len(new)} R17 names; wrong {bad[:3]} {badn}")


def q2():
    bad, n = [], 0
    saved = sys.argv
    try:
        for plan in sorted(HERE.glob("campaign_plan_r17*.json")):
            doc = cr.load_plan_doc(plan)
            m = dict(tam.M, release=doc["campaign_release"])
            for r in doc["runs"]:
                n += 1
                sys.argv = ["run_ch5.py"] + cr.args_of(r)
                try:
                    with contextlib.redirect_stderr(io.StringIO()):
                        a = run_ch5.parse_args()
                except SystemExit:
                    bad.append(f"{plan.name}: refused {cr.args_of(r)}")
                    continue
                name = run_ch5.run_tag(doc["campaign_release"], a.controller, a.pv_scale, a.source, a.weeks,
                                       a.smoke, a.features, a.probe_every, a.ev_seed, a.replicate, a.period,
                                       a.sensing, a.uv_target, a.k_scale, a.k_perturb, a.k_seed, a.v_noise_sd,
                                       a.v_noise_seed, a.v_age_min, a.fv_schedule)
                if name != cr.name_of(m, r, doc):
                    bad.append(f"{name} != {cr.name_of(m, r, doc)}")
    finally:
        sys.argv = saved
    return check("Q2 every R17 plan entry parses, and the driver's name equals the runner's",
                 n > 0 and not bad, f"{n} entries; problems {bad[:4]}")


def q3():
    e = run_ch5.r17_option_error
    d = dict(sensing=None, uv_target=None, k_scale=1.0, k_perturb=0.0, v_noise_sd=0.0, v_age_min=1,
             fv_schedule=None, k_seed=1, v_noise_seed=1)
    cases = [("C4", {}, None), ("C3", {"uv_target": 218.0}, None), ("C4OPTxN", {"uv_target": 224.0}, None),
             ("C2P", {"uv_target": 218.0}, "err"), ("C1", {"uv_target": 218.0}, "err"),
             ("C3RLS", {"k_scale": 0.7}, "err"), ("C3", {"k_perturb": 0.3}, None),
             ("C4", {"k_scale": -1.0}, "err"), ("C4", {"k_perturb": 1.0}, "err"),
             ("C2P", {"v_noise_sd": 0.5}, None), ("C1", {"v_noise_sd": 0.5}, "err"),
             ("C4", {"v_age_min": 5}, None), ("C3", {"v_age_min": 2}, "err"),
             ("C3", {"v_age_min": 2, "sensing": "post"}, None), ("C4xS", {"v_age_min": 2}, "err"),
             ("C1P", {}, "err"), ("C1P", {"fv_schedule": "F1"}, None), ("C1", {"fv_schedule": "F1"}, "err"),
             ("C4", {"v_age_min": 0}, "err"),
             ("C3", {"k_seed": 2}, "err"), ("C3", {"k_perturb": 0.3, "k_seed": 2}, None),
             ("C4", {"v_noise_seed": 2}, "err"), ("C4", {"v_noise_sd": 0.5, "v_noise_seed": 2}, None),
             ("C4", {"k_scale": float("nan")}, "err"), ("C4", {"v_noise_sd": float("inf")}, "err"),
             ("C4", {"k_scale": 0.7000001}, "err"), ("C4", {"uv_target": 219.5}, None)]
    bad = []
    for kind, kw, want in cases:
        got = e(kind, **dict(d, **kw))
        if (got is None) != (want is None):
            bad.append((kind, kw, got))
    src = run_ch5.SOURCES
    s_ok = (src["9"] == ("normal", (9.0, 10.0, 0.97375), False) and src["11"] == ("normal", (11.0, 12.0, 0.9775), False)
            and abs(0.97 + (9 - 7) * (0.985 - 0.97) / 8 - 0.97375) < 1e-12
            and abs(0.97 + (11 - 7) * (0.985 - 0.97) / 8 - 0.9775) < 1e-12)
    stiff = run_ch5.scenario_error("C1P", "stiff") is not None and run_ch5.scenario_error("C1", "stiff") is None
    unreg = run_ch5.select_k(tam.M, "9", 3, "C4")[3] is not None          # src9_pv3: never measured
    c0 = run_ch5.select_k(tam.M, "9", 1, "C0")[3] is None
    return check("Q3 options accepted only where they apply; 9 and 11 MVA cells interpolated; C3/C4 need a "
                 "registered matrix", not bad and s_ok and stiff and unreg and c0,
                 f"{len(cases)} cases, wrong {bad}; sources {s_ok}; C1P refused on stiff {stiff}; "
                 f"C4 at an unregistered cell refused {unreg}; C0 accepted {c0}")


def q4():
    K = load_k(HERE / "K_probe_src7_pv1.json")
    p0 = run_ch5.perturbed_k(K)
    same = all((K["K"][b][l] == p0["K"][b][l]) or (math.isnan(K["K"][b][l]) and math.isnan(p0["K"][b][l]))
               for b in K["K"] for l in K["K"][b]) and p0 is not K and p0["K"] is not K["K"]
    p7 = run_ch5.perturbed_k(K, scale=0.7)
    sc = all(math.isnan(K["K"][b][l]) or p7["K"][b][l] == K["K"][b][l] * 0.7 * 1.0 for b in K["K"] for l in K["K"][b])
    pa, pb, pc = (run_ch5.perturbed_k(K, frac=0.3, seed=s) for s in (1, 1, 2))
    ratios = [pa["K"][b][l] / K["K"][b][l] for b in K["K"] for l in K["K"][b]
              if not math.isnan(K["K"][b][l]) and K["K"][b][l] != 0]
    inside = all(0.7 - 1e-12 <= r <= 1.3 + 1e-12 for r in ratios)
    spread = (max(ratios) - min(ratios)) > 0.3
    rep = json.dumps(pa["K"]) == json.dumps(pb["K"]) and json.dumps(pa["K"]) != json.dumps(pc["K"])
    nan_kept = all(math.isnan(pa["K"][b][l]) == math.isnan(K["K"][b][l]) for b in K["K"] for l in K["K"][b])
    import copy
    Kn = copy.deepcopy(K)
    bb = sorted(Kn["K"])[0]
    ll = [l for l in sorted(Kn["K"][bb]) if not math.isnan(Kn["K"][bb][l])][0]
    Kn["K"][bb][ll] = float("nan")
    pn = run_ch5.perturbed_k(Kn, frac=0.3, seed=1)
    nan_kept = nan_kept and all(pn["K"][b][l] == pa["K"][b][l] for b in K["K"] for l in K["K"][b]
                                if (b, l) != (bb, ll) and not math.isnan(K["K"][b][l]))
    return check("Q4 perturbed_k: copy at defaults; exact scale; factors in [0.7, 1.3], reproducible per seed",
                 same and sc and inside and spread and rep and nan_kept,
                 f"copy {same}; scale {sc}; {len(ratios)} finite factors in [{min(ratios):.3f}, {max(ratios):.3f}]; "
                 f"same seed same, other seed different {rep}; missing kept {nan_kept}")


# ----------------------------------------------------------------------- Q5-Q8
def q5():
    s = surface()
    sb, pm = fv.StateBlindSurface(s), fv.PermissiveSurface(s)
    c = s.core
    bad = []
    # state-blind SBRC: independent of state, equals the row mean at the duration
    for season, modes in (("summer", (1, 2, 4, 5, 6)), ("winter", (6,))):
        for m in modes:
            for dur in (60.0, 120.0, 240.0):
                rows = c[(c.lever == "sbrc_mode") & (c.season == season) & (c["mode"] == m) & (c.duration_min == dur)]
                ans = {(z, p): sb.query_sbrc(season, m, dur, z, ref_mean_hvac_kW=p)
                       for z in (19.0, 22.0, 25.5) for p in (0.2, 5.0)}
                vals = {round(q.dP_kW, 12) for q in ans.values() if not q.refused}
                bands = {round(q.band_kW, 12) for q in ans.values() if not q.refused}
                if len(rows) and (len(vals) != 1 or abs(vals.pop() - rows.dP_mean_kW.mean()) > 1e-9):
                    bad.append(("sbrc", season, m, dur))
                sd = float(s.zone_model.loc[m, "resid_sd_kW"])
                want_band = max(sd, 0.6 * abs(rows.dP_mean_kW.mean())) if m == 6 else sd
                if len(rows) and (len(bands) != 1 or abs(bands.pop() - want_band) > 1e-9):
                    bad.append(("sbrc band", season, m, dur))
    # state-blind Ent1: mean of the qualified, de-duplicated rows; weekend refused; winter 60 min refused
    e = c[(c.lever == "ent1_mode") & (c.season == "summer") & ~c.qa_flags.astype(str).str.contains("weekend", na=False)]
    e = e.assign(ref_kw=e.ref_HVAC_kWh / (e.duration_min / 60.0)).drop_duplicates(
        subset=["duration_min", "ref_kw", "dP_mean_kW"])
    want60 = e[e.duration_min == 60].dP_mean_kW.mean()
    q1_, q2_ = sb.query_ent1("summer", 150.0, 30, 60.0), sb.query_ent1("summer", 10.0, 0, 60.0)
    if abs(q1_.dP_kW - want60) > 1e-9 or abs(q2_.dP_kW - want60) > 1e-9:
        bad.append(("ent1 summer 60", q1_.dP_kW, want60))
    if not sb.query_ent1("summer", 150.0, 30, 60.0, weekend=True).refused:
        bad.append("ent1 weekend not refused")
    w60 = sb.query_ent1("winter", 150.0, 30, 60.0)
    if not (w60.refused and "not sampled" in w60.reason) or sb.query_ent1("winter", 150.0, 30, 120.0).refused:
        bad.append("ent1 winter durations")
    # permissive: identical where F_b answers, answers where F_b refuses
    n_same = n_lift = 0
    for season, modes in (("summer", (1, 2, 4, 5, 6)), ("winter", (6,))):
        for m in modes:
            for dur in (60.0, 90.0, 120.0, 300.0):
                for z in (18.0, 21.0, 21.8, 22.3, 23.9, 26.0):
                    for p in (0.5, 4.0):
                        f = s.query_sbrc(season, m, dur, z, ref_mean_hvac_kW=p)
                        g = pm.query_sbrc(season, m, dur, z, ref_mean_hvac_kW=p)
                        if not f.refused:
                            n_same += 1
                            if (g.refused or g.dP_kW != f.dP_kW or g.band_kW != f.band_kW
                                    or g.payback_r != f.payback_r or g.onset_min != f.onset_min):
                                bad.append(("perm sbrc", season, m, dur, z, p))
                        else:
                            n_lift += 1
                            if g.refused:
                                bad.append(("perm refused", season, m, dur, z, p, f.code))
    for season in ("summer", "winter"):
        for live in (3.0, 40.0, 150.0):
            for act in (0, 10, 30):
                for wk in (False, True):
                    for dur in (60.0, 120.0):
                        f = s.query_ent1(season, live, act, dur, wk)
                        g = pm.query_ent1(season, live, act, dur, wk)
                        if not f.refused:
                            n_same += 1
                            if g.refused or g.dP_kW != f.dP_kW or g.band_kW != f.band_kW:
                                bad.append(("perm ent1", season, live, act, wk, dur))
                        else:
                            n_lift += 1
                            if g.refused:
                                bad.append(("perm ent1 refused", season, live, act, wk, dur))
    return check("Q5 surface variants: state-blind = row means, independent of state; permissive = F_b where "
                 "F_b answers, answers where F_b refuses", not bad,
                 f"permissive: {n_same} answered queries identical, {n_lift} refusals lifted; problems {bad[:4]}")


def _obs(zone=22.0, sbrc_kw=5.0, ent1_kw=60.0, act=30.0, weekend=False):
    units = {"SBRC": 100.0, "MikeCodd": 100.0, "SciSpace": 100.0, "iAccel": 100.0, "AIIM": 100.0,
             "Central": 100.0, "Ent1": 100.0}
    return PlantObservation("summer", weekend, {u: 0.0 for u in units}, dict(units), dict(units), dict(units),
                            50.0, 500.0, zone, sbrc_kw, 23.0, ent1_kw, act)


def q6():
    eng = tam.fresh_engine(src_pu=0.97)
    eng.PU_BASE_V_LN = 250.0
    built = {}
    for k in ("C4", "C4OPT") + run_ch5.FS_KINDS:
        h = ad.Hooks()
        h.install(eng, 0.97, capture_final=True)
        core, _, cfg = run_ch5.build_core(k, eng, h, tam.M, HERE / "K_matrix.json")
        built[k] = (core, cfg)
    bad = []
    for k in run_ch5.FS_KINDS:
        base = "C4OPT" if k.startswith("C4OPT") else "C4"
        core, cfg = built[k]
        b0 = built[base][0]
        d3 = {f: v for f, v in dataclasses.asdict(core.cfg).items() if dataclasses.asdict(b0.cfg)[f] != v}
        d4 = {f: v for f, v in dataclasses.asdict(core.c4).items() if dataclasses.asdict(b0.c4)[f] != v}
        letter = k[-1]
        want3 = {"B": {"no_band": True}, "H": {"enable_hvac": False}}.get(letter, {})
        cls = {"N": fv.StateBlindSurface, "R": fv.PermissiveSurface}.get(letter, FbSurface)
        if d3 != want3 or d4 != {} or type(core.surface) is not cls or "fb_variant" not in cfg:
            bad.append((k, d3, d4, type(core.surface).__name__))
    # candidates from one observation (occupied weekday, undervoltage, sustained)
    from types import SimpleNamespace
    fe = SimpleNamespace(uv_sustained=True, ov_sustained=True)
    minute = 2 * 1440 + 10 * 60                                   # Tue 3 Jan 2023 10:00

    def cands(k, obs):
        core = built[k][0]
        cc, rf = core._candidates(+1, fe, obs, minute)
        return {(c.lever, c.mode): c for c in cc if c.lever.endswith("_hvac")}, rf

    o = _obs()
    base, _ = cands("C4", o)
    nb, _ = cands("C4xB", o)
    nh, rh = cands("C4xH", o)
    nn, _ = cands("C4xN", o)
    if not base or any(c.band_kw for c in nb.values()) or set(nb) != set(base):
        bad.append(("xB", {k: c.band_kw for k, c in nb.items()}))
    if nh or rh:
        bad.append(("xH", list(nh), rh))
    sbs = fv.StateBlindSurface(surface())
    for (lev, m), c in nn.items():
        if lev == "sbrc_hvac" and abs(c.magnitude_kw + sbs.query_sbrc("summer", m, 60.0, 0.0).dP_kW) > 1e-9:
            bad.append(("xN sbrc", m, c.magnitude_kw))
        if lev == "ent1_hvac" and abs(c.magnitude_kw + sbs.query_ent1("summer", 0.0, 0.0, 60.0).dP_kW) > 1e-9:
            bad.append(("xN ent1", c.magnitude_kw))
    idle = _obs(sbrc_kw=0.3)
    i4, r4 = cands("C4", idle)
    ir, _ = cands("C4xR", idle)
    if any(l == "sbrc_hvac" for l, _ in i4) or not any(l == "sbrc_hvac" for l, _ in ir) or \
            not any(r.get("code") == "idle" for r in r4):
        bad.append(("xR idle", list(i4), list(ir)))
    return check("Q6 FS kinds: exactly one change each; candidates show it (band 0, no HVAC, state-blind "
                 "magnitudes, idle SBRC answered only without refusal)", not bad,
                 f"{len(run_ch5.FS_KINDS)} kinds; C4 thermal candidates {sorted(base)}; problems {bad}")


def q7():
    bad, info = [], []
    for k in run_ch5.FS_KINDS:
        try:
            eng, core, cfg, ctl, df, log = mock_run(k)
            hv = int((log.mode_code != 0).sum())
            info.append(f"{k} {hv}")
            if len(df) != 2880 or (k.endswith("xH") and hv):
                bad.append((k, len(df), hv))
        except Exception as exc:                                  # pragma: no cover
            bad.append((k, f"{type(exc).__name__}: {exc}"))
    return check("Q7 every FS kind completes a mock run; no-HVAC kinds never command a mode", not bad,
                 f"HVAC minutes: {', '.join(info)}; problems {bad}")


def q8():
    eng = tam.fresh_engine(src_pu=0.97)
    eng.PU_BASE_V_LN = 250.0
    h = ad.Hooks()
    h.install(eng, 0.97, capture_final=True)
    c4, _, cfg4 = run_ch5.build_core("C4", eng, h, tam.M, HERE / "K_matrix.json", uv_target=218.0)
    c3, _, cfg3 = run_ch5.build_core("C3", eng, h, tam.M, HERE / "K_matrix.json", uv_target=218.0)
    c0, _, _ = run_ch5.build_core("C4", eng, h, tam.M, HERE / "K_matrix.json")
    set_ok = (c4.c4.v_uv_v == 218.0 and c4.fe.cfg.v_act_lo_v == 218.0 and c3.fe.cfg.v_act_lo_v == 218.0
              and c0.c4.v_uv_v == 222.0 and c0.fe.cfg.v_act_lo_v == 222.0
              and cfg4["c4"]["v_uv_v"] == 218.0 and cfg3["front_end"]["v_act_lo_v"] == 218.0)
    n = {}
    for uv in (218.0, None, 224.0):
        _, _, _, _, _, log = mock_run("C4", core_kw={"uv_target": uv})
        n[uv or 222.0] = int((log.c4_direction == 1).sum())
    c3n = {}
    for uv in (218.0, 224.0):
        _, _, _, _, _, log = mock_run("C3", core_kw={"uv_target": uv})
        c3n[uv] = int((log.state == "UNDERVOLTAGE").sum())
    order = n[218.0] < n[222.0] < n[224.0] and c3n[218.0] < c3n[224.0]
    return check("Q8 undervoltage target set in C3 and C4; fewer engaged minutes at lower targets",
                 set_ok and order, f"configured {set_ok}; C4 undervoltage minutes {n}; C3 {c3n}")


# ----------------------------------------------------------------------- Q9-Q11
def q9():
    res = []
    ok = True
    for age in (2, 5):
        eng, core, cfg, ctl, df, log = mock_run("C4", ctl_kw={"v_age_min": age}, pv_high=True)
        d = df.set_index("minute")
        lg = log.set_index("minute")
        buses = list(eng.MONITOR_BUSES)
        worst, cmax, ncurt = 0.0, 0.0, 0
        for m in lg.index:
            if m - age not in d.index:
                continue
            for b in buses:
                worst = max(worst, abs(lg.at[m, f"vin_{b}"] - d.at[m - age, f"v_{b}"]))
            cc = [c for c in lg.columns if c.startswith("curt_in_bus")]
            tot = float(np.nansum([lg.at[m, c] for c in cc])) if cc else 0.0
            cmax = max(cmax, abs(tot - d.at[m - age, "pv_curtail_kw"]))
            ncurt += int(d.at[m - age, "pv_curtail_kw"] > 1e-6)
        fb = ctl.n_sensing_fallback
        ok &= worst == 0.0 and cmax < 1e-6 and ncurt > 0 and fb == age
        res.append(f"age {age}: max |vin - v(t-{age})| {worst:.1e} pu, curtailment {cmax:.1e} kW "
                   f"({ncurt} curtailed minutes), fallback minutes {fb}")
    return check("Q9 telemetry age: the core reads the final voltages and curtailment of minute t - n", ok,
                 "; ".join(res))


def q10():
    sd = 1.0
    _, _, _, c0, d0, l0 = mock_run("C4")
    _, _, _, c1, d1, l1 = mock_run("C4", ctl_kw={"v_noise_sd_v": sd, "v_noise_seed": 1})
    _, _, _, c2, d2, l2 = mock_run("C4", ctl_kw={"v_noise_sd_v": sd, "v_noise_seed": 1})
    _, _, _, c3, d3, l3 = mock_run("C4", ctl_kw={"v_noise_sd_v": sd, "v_noise_seed": 2})
    # noise = what the core read minus the noise-free reading of the same run (previous minute's final voltage)
    d = d1.set_index("minute")
    lg = l1.set_index("minute")
    buses = [c[4:] for c in l1.columns if c.startswith("vin_")]
    z = np.array([(lg.at[m, f"vin_{b}"] - d.at[m - 1, f"v_{b}"]) * V for m in lg.index[1:] for b in buses])
    sd_ok = abs(z.std() / sd - 1.0) < 0.03 and abs(z.mean()) < 0.03
    rep = same_frame(l1, l2) and same_frame(d1, d2)
    diff = not same_frame(l1, l3)
    # pre sensing (C3): the noisy reading against the step-5 voltage logged as vpre_
    _, _, _, _, _, lp = mock_run("C3", ctl_kw={"v_noise_sd_v": 0.5, "v_noise_seed": 3})
    zp = np.concatenate([(lp[f"vin_{b}"] - lp[f"vpre_{b}"]).to_numpy() * V for b in buses])
    pre_ok = abs(zp.std() / 0.5 - 1.0) < 0.03
    return check("Q10 voltage noise: zero mean, requested sd, reproducible per seed; also on pre sensing",
                 sd_ok and rep and diff and pre_ok,
                 f"post: n {len(z)}, mean {z.mean():+.4f} V, sd {z.std():.4f} V (want {sd}); same seed identical {rep}; "
                 f"other seed differs {diff}; pre: sd {zp.std():.4f} V (want 0.5)")


def _schedule(folder, sid, events, period="jan", weeks=2):
    p = Path(folder) / f"fv_schedule_{sid}.json"
    p.write_text(json.dumps({"id": sid, "period": period, "weeks": weeks, "events": events}))
    return p


def q11():
    tmp = tempfile.mkdtemp(prefix="r17_fv_")
    ev = [{"event": "T-01", "building": "SBRC", "mode": 5, "start_minute": 1440 + 600, "duration_min": 60},
          {"event": "T-02", "building": "Ent1", "mode": 2, "start_minute": 1440 + 630, "duration_min": 45},
          {"event": "T-03", "building": "SBRC", "mode": 1, "start_minute": 2880 + 780, "duration_min": 120},
          {"event": "T-04", "building": "Ent1", "mode": 0, "start_minute": 2880 + 780, "duration_min": 30}]
    s = FvSchedule.load(_schedule(tmp, "T", ev), log_from_min=1440, stop_min=4320)
    _, _, _, cp, dp, lp = mock_run("C1P", ctl_kw={"fv_schedule": s})
    _, _, _, c1, d1, l1 = mock_run("C1")
    d = dp.set_index("minute")
    want_s = pd.Series(3, index=d.index)
    want_e = pd.Series(1, index=d.index)
    for e in ev:
        idx = range(e["start_minute"], e["start_minute"] + e["duration_min"])
        (want_s if e["building"] == "SBRC" else want_e).loc[list(idx)] = e["mode"]
    m_ok = bool((d.hvac_mode == want_s).all() and (d.hvac_mode_ent1 == want_e).all())
    first = min(e["start_minute"] for e in ev)
    pre_same = same_frame(dp[dp.minute < first].reset_index(drop=True), d1[d1.minute < first].reset_index(drop=True))
    moved = bool((dp.set_index("minute").loc[1440 + 600:1440 + 659, "sbrc_hvac_kw"]
                  != d1.set_index("minute").loc[1440 + 600:1440 + 659, "sbrc_hvac_kw"]).any())
    union = set()
    for e in ev:
        union.update(range(e["start_minute"], e["start_minute"] + e["duration_min"]))
    n_ok = cp.n_hvac_calls == len(union)              # minutes with any building away from baseline
    return check("Q11 C1P: every scheduled mode in exactly its rows, both twins; identical to C1 before the first event",
                 m_ok and pre_same and moved and n_ok,
                 f"modes exact {m_ok}; identical to C1 before minute {first} {pre_same}; SBRC power responds {moved}; "
                 f"engaged minutes {cp.n_hvac_calls}")


def q12():
    tmp = tempfile.mkdtemp(prefix="r17_fvbad_")
    ok_ev = {"event": "X-01", "building": "SBRC", "mode": 5, "start_minute": 2000, "duration_min": 60}
    cases = {
        "overlap": [ok_ev, dict(ok_ev, event="X-02", start_minute=2050)],
        "mode": [dict(ok_ev, mode=3)],
        "ent1 mode": [dict(ok_ev, building="Ent1", mode=1)],
        "before window": [dict(ok_ev, start_minute=1000)],
        "after run": [dict(ok_ev, start_minute=4300)],
        "duration": [dict(ok_ev, duration_min=0)],
        "duplicate": [ok_ev, dict(ok_ev, start_minute=3000)],
        "fractional mode": [dict(ok_ev, mode=5.5)],
        "fractional start": [dict(ok_ev, start_minute=2000.5)],
        "text duration": [dict(ok_ev, duration_min="60")],
        "too early": [dict(ok_ev, start_minute=1440 + 59)],
    }
    missed = []
    for name, evs in cases.items():
        p = _schedule(tmp, "X", evs)
        try:
            FvSchedule.load(p, log_from_min=1440, stop_min=4320)
            missed.append(name)
        except ValueError:
            pass
    p = Path(tmp) / "fv_schedule_Y.json"
    p.write_text(json.dumps({"id": "Z", "period": "jan", "weeks": 2, "events": [ok_ev]}))
    try:
        FvSchedule.load(p)
        missed.append("id")
    except ValueError:
        pass
    good = FvSchedule.load(_schedule(tmp, "G", [ok_ev, dict(ok_ev, event="X-02", start_minute=2060)]),
                           log_from_min=1440, stop_min=4320)
    adj = good.modes_for_row(2059)[0] == 5 and good.modes_for_row(2060)[2] == "X-02" and good.modes_for_row(2120)[0] == 3
    return check("Q12 schedule validation refuses every malformed schedule", not missed and adj,
                 f"{len(cases) + 1} malformed cases, accepted wrongly: {missed}; back-to-back events {adj}")


def q13():
    files = sorted(HERE.glob("fv_schedule_*.json"))
    if not files:
        print("SKIP  Q13 no registered FV schedules in this folder")
        return None
    pred_f = HERE / "fv_predictions.json"
    preds = json.loads(pred_f.read_text()) if pred_f.is_file() else {"events": []}
    pev = {e["event"]: e for e in preds["events"]}
    bad, n = [], 0
    fb_days = set(range(1, 8)) | set(range(183, 190))
    for f in files:
        sid = f.stem.split("_", 2)[2]
        d = json.loads(f.read_text())
        days, stop, log_from, _ = run_ch5.window(d["weeks"], False, d["period"])
        s = FvSchedule.load(f, log_from_min=log_from, stop_min=stop)
        for e in s.events:
            n += 1
            if e.start_minute // 1440 in fb_days or (e.end_minute - 1) // 1440 in fb_days:
                bad.append(f"{e.event} on an F_b sampling day")
            p = pev.get(e.event)
            if p is None or (p["building"], p["mode"], p["start_minute"], p["duration_min"], p["schedule"]) != \
                    (e.building, e.mode, e.start_minute, e.duration_min, sid):
                bad.append(f"{e.event} not as registered")
        if f.name not in tam.M["code"]:
            bad.append(f"{f.name} not in the manifest")
    extra = set(pev) - {e.event for f in files for e in FvSchedule.load(f).events}
    if extra:
        bad.append(f"predictions without a scheduled event: {sorted(extra)[:3]}")
    return check("Q13 registered FV schedules: inside their windows, held-out days only, as registered",
                 not bad, f"{len(files)} schedules, {n} events; problems {bad[:4]}")


def q14(prev):
    if not prev:
        print("SKIP  Q14 carry-over against R16: pass --prev <folder holding the R16 release> to run it")
        return None
    same_ctrl = {f: sha(HERE / f) == sha(Path(prev) / f)
                 for f in ("vr_c3.py", "vr_c4.py", "vr_frontend.py", "fb_query.py", "vr_c2.py", "vr_c2plus.py",
                           "vr_c3_rls.py")}
    if not all(same_ctrl.values()):
        return check("Q14 carry-over", False, f"controller files differ from --prev: {same_ctrl}")
    A0, R0 = load_prev(prev)
    res = []
    for kind, sens in (("C1", None), ("C2P", "post"), ("C3", None), ("C3", "post"), ("C4", None), ("C4xS", None),
                       ("C4xZ", None), ("C4OPT", None)):
        _, _, _, _, d0, l0 = mock_run(kind, sens=sens, A=A0, R=R0)
        _, _, _, _, d1, l1 = mock_run(kind, sens=sens)
        res.append((f"{kind}{'/' + sens if sens else ''}", same_frame(d0, d1), same_frame(l0, l1), len(d0)))
    return check("Q14 carry-over: R16 and R17 construction and adapter identical on the mock (defaults)",
                 all(a and b for _, a, b, _ in res),
                 "; ".join(f"{k}: engine {a}, side log {b} ({n} rows)" for k, a, b, n in res))


def q15():
    res = [_q15(k) for k in ("C4", "C3")]
    return check("Q15 perturbed matrix reaches the core only; dv_pred keeps the registered matrix (C4 and C3)",
                 all(r[0] for r in res), "; ".join(r[1] for r in res))


def _q15(kind):
    _, core, _, ctl, df, log = mock_run(kind, core_kw={"k_scale": 0.7})
    K = load_k(HERE / "K_matrix.json")
    scaled = all(math.isnan(K["K"][b][l]) or abs(core.K[b][l] - 0.7 * K["K"][b][l]) <= 1e-15
                 for b in K["K"] for l in K["K"][b])
    reg_kept = ctl.K["K"] == K["K"] or json.dumps(ctl.K["K"]) == json.dumps(K["K"])
    buses = [c[8:] for c in log.columns if c.startswith("dv_pred_")]
    ratios = []
    for b in buses:
        m = log[f"dv_meas_{b}"].abs() > 1e-6
        r = (log.loc[m, f"dv_pred_{b}"] / log.loc[m, f"dv_meas_{b}"]).dropna()
        ratios += list(r)
    med = float(np.median(ratios)) if ratios else float("nan")
    return (scaled and reg_kept and abs(med - 1.0) < 0.02,
            f"{kind}: core matrix = 0.7 x registered {scaled}; adapter matrix registered {reg_kept}; "
            f"median dv_pred/dv_meas {med:.4f} over {len(ratios)} bus-minutes (0.7 would mean the wrong matrix)")


def q16():
    import fv_check as fc
    import shutil
    tmp = Path(tempfile.mkdtemp(prefix="r17_fvcheck_"))
    eng, _, _, _, dfb, _ = mock_run("C1", days=4)
    base = dfb.set_index("minute")
    S = surface()
    surfs = (S, fv.StateBlindSurface(S), fv.PermissiveSurface(S))
    bname = "CH5T_C0_base"
    dfb.to_csv(tmp / f"{bname}_results.csv", index=False)
    # events: weekday (Mon 2 Jan is day 1) SBRC at 10:00 and 13:00, Ent1 at 14:00 (after), on days 1 and 2
    ev = [dict(event="X1-S01", building="SBRC", mode=5, start_minute=1440 + 600, duration_min=60),
          dict(event="X1-E01", building="Ent1", mode=2, start_minute=1440 + 840, duration_min=60),
          dict(event="X1-S02", building="SBRC", mode=4, start_minute=2880 + 780, duration_min=120)]
    for e in ev:
        e["start"] = ""
    sched = {"id": "X1", "period": "jan", "weeks": 2, "events": ev}
    (tmp / "fv_schedule_X1.json").write_text(json.dumps(sched))
    regev = []
    for e in ev:
        st = fc.state_at(base, e["start_minute"] - 1)
        q = fc.queries(surfs, "summer", e, st)
        regev.append(dict(e, schedule="X1", period="jan", season="summer", purpose="test",
                          first_of_building_in_run=True, baseline_state=st, fb=q["fb"],
                          state_blind=q["state_blind"], permissive=q["permissive"] if q["fb"]["refused"] else None))
    reg = {"workbook_sha256": S.workbook_sha256, "baseline_runs": {"jan": bname}, "events": regev}
    (tmp / "fv_predictions.json").write_text(json.dumps(reg, default=float))
    from fv_schedule import FvSchedule
    s = FvSchedule.load(tmp / "fv_schedule_X1.json")
    resp = {"X1-S01": -1.25, "X1-E01": -20.0, "X1-S02": +0.5}

    def make_run(mutate=None):
        x = base.copy()
        ms = [s.modes_for_row(int(t)) for t in x.index]
        x["hvac_mode"] = [a for a, _, _ in ms]
        x["hvac_mode_ent1"] = [b for _, b, _ in ms]
        for e in ev:
            col = "sbrc_hvac_kw" if e["building"] == "SBRC" else "ent1_hvac_kw"
            x.loc[e["start_minute"]:e["start_minute"] + e["duration_min"] - 1, col] += resp[e["event"]]
        if mutate:
            mutate(x)
        name = fc.run_name("CH5-R17T", "X1", "jan")
        x.reset_index().to_csv(tmp / f"{name}_results.csv", index=False)
        (tmp / f"{name}_meta.json").write_text(json.dumps({"status": "complete"}))

    make_run()
    evs, coup, probs = fc.score(tmp, "CH5-R17T", tmp, surfs)
    ok = not probs and len(evs) == 3
    d_ok = ok and all(abs(r.delivered_kw - resp[r.event]) < 1e-9 for r in evs.itertuples())
    flags = ok and dict(zip(evs.event, evs.after_other)) == {"X1-S01": False, "X1-E01": True, "X1-S02": True} \
        and bool(evs.matched.all()) and bool(evs.state_as_registered.all())
    cpl = ok and bool(coup[coup.building == "Ent1"].identical.all())
    with contextlib.redirect_stdout(io.StringIO()):
        summ = fc.verdicts(evs, coup) if ok else {}
    ran = "H1_sbrc_summer" in summ and "H5_sbrc_idle" in summ
    stops = []
    make_run(lambda x: x.__setitem__("hvac_mode", x["hvac_mode"].where(x.index != 1440 + 610, 3)))
    stops.append(any("modes differ" in p for p in fc.score(tmp, "CH5-R17T", tmp, surfs)[2]))
    make_run()
    r2 = json.loads((tmp / "fv_predictions.json").read_text())
    r2["events"][0]["fb"]["dP_kw"] = (r2["events"][0]["fb"]["dP_kw"] or 0.0) + 0.5
    (tmp / "fv_predictions.json").write_text(json.dumps(r2))
    stops.append(any("not reproduced" in p for p in fc.score(tmp, "CH5-R17T", tmp, surfs)[2]))
    (tmp / "fv_predictions.json").write_text(json.dumps(reg, default=float))
    name = fc.run_name("CH5-R17T", "X1", "jan")
    (tmp / f"{name}_meta.json").write_text(json.dumps({"status": "INVALID"}))
    stops.append(any("not complete" in p for p in fc.score(tmp, "CH5-R17T", tmp, surfs)[2]))
    shutil.rmtree(tmp, ignore_errors=True)
    return check("Q16 fv_check on synthetic runs: delivered, flags and coupling as constructed; stops on an altered "
                 "schedule, an altered prediction and an incomplete run",
                 ok and d_ok and flags and cpl and ran and all(stops),
                 f"problems {probs}; delivered exact {d_ok}; flags {flags}; Ent1 untouched before its event {cpl}; "
                 f"verdicts ran {ran}; stops {stops}")


def q17():
    import fv_check as fc
    from scipy.stats import binom, binomtest
    bad = []
    # --- part A: verdict functions on hand-made events
    def evrow(i, b="SBRC", season="summer", inb=True, cl=None, fbe=1.0, sbe=2.0, refused=False, code="",
              delivered=0.0, perm=np.nan, matched=True, after=False, D=60, sched="T", start=None, pred=-2.0):
        return dict(event=f"E{i}", building=b, season=season, schedule=sched,
                    start_minute=1000 + i if start is None else start, duration_min=D,
                    fb_refused=refused, fb_code=code, fb_in_band=None if refused else inb,
                    fb_error_kw=np.nan if refused else fbe, sb_error_kw=sbe, sb_refused=False,
                    fb_band_kw=1.0, fb_pred_kw=pred, delivered_kw=delivered, perm_pred_kw=perm,
                    matched=matched, after_other=after, cluster=cl or f"c{i}", state_as_registered=True,
                    delivered_first10_kw=-1.0, delivered_first30_kw=-1.5, state_ent1_live_kw=0.0,
                    state_ent1_active_min_30=0.0, sb_pred_kw=-2.0)
    for n, k in ((10, 4), (10, 3), (35, 19), (35, 18)):
        sub = pd.DataFrame([evrow(i, inb=i < k) for i in range(n)])
        with contextlib.redirect_stdout(io.StringIO()):
            r = fc.coverage(sub, "t")
        want = float(binom.cdf(k, n, 0.683))
        if abs(r["p_below_nominal"] - want) > 1e-12 or (r["verdict"] == "PASS") != (want >= 0.05):
            bad.append(("binomial", n, k, r["p_below_nominal"], want))
    # one event per cluster: the earliest decides (first in band, second out)
    sub = pd.DataFrame([evrow(0, inb=True, cl="A"), evrow(1, inb=False, cl="A"), evrow(2, inb=False, cl="B")])
    with contextlib.redirect_stdout(io.StringIO()):
        r = fc.coverage(sub, "t")
    if (r["clusters"], r["clusters_in_band"]) != (2, 1):
        bad.append(("cluster", r["clusters"], r["clusters_in_band"]))
    Sf = surface()
    k1 = fc.cluster_key(Sf, "summer", {"building": "SBRC", "mode": 5, "duration_min": 60}, {"sbrc_zone_C": 22.0})
    k2 = fc.cluster_key(Sf, "summer", {"building": "SBRC", "mode": 5, "duration_min": 60}, {"sbrc_zone_C": 22.01})
    k3 = fc.cluster_key(Sf, "summer", {"building": "SBRC", "mode": 5, "duration_min": 60}, {"sbrc_zone_C": 23.9})
    k4 = fc.cluster_key(Sf, "summer", {"building": "SBRC", "mode": 5, "duration_min": 120}, {"sbrc_zone_C": 22.0})
    k5 = fc.cluster_key(Sf, "winter", {"building": "Ent1", "mode": 2, "duration_min": 120}, {})
    if not (k1 == k2 and k1 != k3 and k1 != k4 and k5 == "Ent1|winter|120"):
        bad.append(("cluster keys", k1, k3, k4, k5))
    coup = pd.DataFrame([dict(run="r", building="SBRC", minutes=10, own_events=1, identical=True, max_abs_kw=0.0,
                              max_60min_mean_abs_kw=0.0, max_abs_60min_mean_kw=0.0)])
    good4 = [evrow(i, fbe=0.5, sbe=2.0) for i in range(9)] + [evrow(9, fbe=3.0, sbe=1.0)]
    rev4 = [evrow(i, fbe=2.0, sbe=0.5) for i in range(10)]
    idle_ok = [evrow(20 + i, refused=True, code="idle", delivered=0.1, perm=-3.0) for i in range(8)]
    idle_rev = [evrow(30 + i, refused=True, code="idle", delivered=-3.0, perm=-3.0) for i in range(8)]
    ties = [evrow(40, refused=True, code="idle", delivered=0.0, perm=0.0)]
    with contextlib.redirect_stdout(io.StringIO()):
        a = fc.verdicts(pd.DataFrame(good4 + idle_ok + ties), coup)
        b = fc.verdicts(pd.DataFrame(rev4 + idle_rev), coup)
    if not (a["H4_state_conditioning"]["fb_closer"] == 9 and a["H4_state_conditioning"]["verdict"] == "PASS"
            and abs(a["H4_state_conditioning"]["p"] - binomtest(9, 10, 0.5, alternative="greater").pvalue) < 1e-12):
        bad.append(("H4", a["H4_state_conditioning"]))
    if b["H4_state_conditioning"]["verdict"] != "NOT SHOWN":
        bad.append(("H4 reversed", b["H4_state_conditioning"]))
    h5 = a["H5_sbrc_idle"]
    if not (h5["n"] == 8 and h5["ties"] == 1 and h5["refusal_better"] == 8 and h5["verdict"] == "PASS"):
        bad.append(("H5", h5))
    if b["H5_sbrc_idle"]["verdict"] != "NOT SHOWN":
        bad.append(("H5 reversed", b["H5_sbrc_idle"]))
    # Holm step-down over H4 and H5 (family of two)
    p4a = binomtest(9, 10, 0.5, alternative="greater").pvalue
    p5a = 0.5 ** 8
    if not (abs(a["H5_sbrc_idle"]["p_holm"] - 2 * p5a) < 1e-12
            and abs(a["H4_state_conditioning"]["p_holm"] - max(2 * p5a, p4a)) < 1e-12
            and a["H4_state_conditioning"]["verdict"] == "PASS" and a["H5_sbrc_idle"]["verdict"] == "PASS"):
        bad.append(("Holm, both pass", a["H4_state_conditioning"], a["H5_sbrc_idle"]))
    h4m = [evrow(50 + i, fbe=0.5, sbe=2.0) for i in range(11)] + [evrow(70 + i, fbe=2.0, sbe=0.5) for i in range(3)]
    h5m = [evrow(80 + i, refused=True, code="idle", delivered=0.1, perm=-3.0) for i in range(5)]
    with contextlib.redirect_stdout(io.StringIO()):
        c = fc.verdicts(pd.DataFrame(h4m + h5m), coup)
    p4c = binomtest(11, 14, 0.5, alternative="greater").pvalue          # 0.0287
    p5c = 0.5 ** 5                                                       # 0.0313
    h4c, h5c = c["H4_state_conditioning"], c["H5_sbrc_idle"]
    if not (p4c < 0.05 and p5c < 0.05 and h4c["verdict_unadjusted"] == "PASS" and h5c["verdict_unadjusted"] == "PASS"
            and abs(h4c["p_holm"] - 2 * p4c) < 1e-12 and abs(h5c["p_holm"] - max(2 * p4c, p5c)) < 1e-12
            and h4c["verdict"] == "NOT SHOWN" and h5c["verdict"] == "NOT SHOWN"):
        bad.append(("Holm, neither after adjustment", h4c, h5c))
    # descriptive accuracy against hand-computed values
    acc_rows = [evrow(90 + i, fbe=e_, sbe=s_, delivered=d_)
                for i, (e_, s_, d_) in enumerate(((0.5, 1.0, -2.0), (-1.5, -2.0, -4.0), (2.5, 3.0, 2.0), (0.0, 0.0, 0.0)))]
    acc = fc.accuracy(pd.DataFrame(acc_rows))
    want = dict(n=4, bias_kw=0.375, mae_kw=1.125, rmse_kw=math.sqrt(8.75 / 4), mean_abs_delivered_kw=2.0,
                bias_rel=0.1875, mae_rel=0.5625, rmse_rel=math.sqrt(8.75 / 4) / 2.0, in_band_1x=0.5, in_band_2x=0.75,
                state_blind_n=4, state_blind_bias_kw=0.5, state_blind_mae_kw=1.5,
                state_blind_rmse_kw=math.sqrt(14.0 / 4))
    if any(abs(acc[k] - v) > 1e-12 for k, v in want.items()):
        bad.append(("accuracy", {k: (acc[k], v) for k, v in want.items() if abs(acc[k] - v) > 1e-12}))
    # verdicts: accuracy on answered, matched events only; H2 per run and one event per day (earliest);
    # the sensitivity without events where a zero response is in band
    win = []
    for d in range(3):                                            # three shared days: W1 09:00 in band, W3 10:00 out
        win.append(evrow(100 + d, season="winter", sched="W1", start=d * 1440 + 540, inb=True, fbe=0.5))
        win.append(evrow(110 + d, season="winter", sched="W3", start=d * 1440 + 600, inb=False, fbe=1.5))
    extra = [evrow(120, fbe=50.0, inb=False, matched=False),        # unmatched: must not enter the accuracy
             evrow(121, inb=True, fbe=0.2, pred=-0.5)]               # |prediction| <= band: a zero-in-band event
    summer = [evrow(130 + i, fbe=0.5) for i in range(4)]
    with contextlib.redirect_stdout(io.StringIO()):
        v = fc.verdicts(pd.DataFrame(win + extra + summer), coup)
    ok_v = (v["accuracy_SBRC_summer"]["n"] == 5 and abs(v["accuracy_SBRC_summer"]["mae_kw"] - (4 * 0.5 + 0.2) / 5) < 1e-12
            and v["accuracy_SBRC_winter"]["n"] == 6
            and (v["H2_W1_info"]["n"], v["H2_W1_info"]["in_band"]) == (3, 3)
            and (v["H2_W3_info"]["n"], v["H2_W3_info"]["in_band"]) == (3, 0)
            and (v["H2_day_robustness"]["n"], v["H2_day_robustness"]["in_band"]) == (3, 3)
            and v["H2_sbrc_winter"]["day_verdict"] == v["H2_day_robustness"]["verdict"]
            and v["H1_sensitivity_no_zero_in_band"]["n"] == v["H1_sbrc_summer"]["n"] - 1 == 4)
    if not ok_v:
        bad.append(("accuracy filter, H2 per run and per day, zero-in-band sensitivity",
                    {k: v.get(k) for k in ("accuracy_SBRC_summer", "H2_W1_info", "H2_W3_info", "H2_day_robustness",
                                           "H1_sensitivity_no_zero_in_band")}))
    # --- part B: score() on synthetic runs, decisions at their boundaries
    tmp = Path(tempfile.mkdtemp(prefix="r17_fvq17_"))
    _, _, _, _, dfb, _ = mock_run("C1", days=4)
    base = dfb.set_index("minute")
    S = surface()
    surfs = (S, fv.StateBlindSurface(S), fv.PermissiveSurface(S))
    dfb.to_csv(tmp / "CH5T_C0_base_results.csv", index=False)
    picks = []
    for start in (1440 + 600, 2 * 1440 + 600, 3 * 1440 + 600):             # Mon, Tue, Wed 10:00
        found = None
        for m in (5, 6, 4, 1, 2):
            for D in (120, 240, 60):
                e = dict(building="SBRC", mode=m, start_minute=start, duration_min=D)
                q = fc.queries(surfs, "summer", e, fc.state_at(base, start - 1))
                if not q["fb"]["refused"]:
                    found = (e, q)
                    break
            if found:
                break
        if found:
            picks.append(found)
    if len(picks) < 3:
        bad.append(("no answered SBRC events on the mock", len(picks)))
        return check("Q17 fv_check decisions", False, f"{bad}")
    ev = []
    for i, (e, q) in enumerate(picks[:3]):
        ev.append(dict(e, event=f"Y1-S0{i + 1}", start=""))
    ev.append(dict(event="Y1-E01", building="Ent1", mode=2, start_minute=3 * 1440 + 840, duration_min=60, start=""))
    (tmp / "fv_schedule_Y1.json").write_text(json.dumps({"id": "Y1", "period": "jan", "weeks": 2, "events": ev}))
    regev = []
    for e in ev:
        st = fc.state_at(base, e["start_minute"] - 1)
        q = fc.queries(surfs, "summer", e, st)
        regev.append(dict(e, schedule="Y1", period="jan", season="summer", purpose="test",
                          first_of_building_in_run=True, baseline_state=st, fb=q["fb"],
                          state_blind=q["state_blind"], permissive=q["permissive"] if q["fb"]["refused"] else None))
    (tmp / "fv_predictions.json").write_text(json.dumps({"workbook_sha256": S.workbook_sha256,
                                                         "baseline_runs": {"jan": "CH5T_C0_base"},
                                                         "events": regev}, default=float))
    from fv_schedule import FvSchedule
    sch = FvSchedule.load(tmp / "fv_schedule_Y1.json")
    x = base.copy()
    ms = [sch.modes_for_row(int(t)) for t in x.index]
    x["hvac_mode"] = [a_ for a_, _, _ in ms]
    x["hvac_mode_ent1"] = [b_ for _, b_, _ in ms]
    r1, r2 = regev[0]["fb"], regev[1]["fb"]
    e1, e2, e3 = ev[0], ev[1], ev[2]
    x.loc[e1["start_minute"]:e1["start_minute"] + e1["duration_min"] - 1, "sbrc_hvac_kw"] += r1["dP_kw"] + 0.999 * r1["band_kw"]
    x.loc[e2["start_minute"]:e2["start_minute"] + e2["duration_min"] - 1, "sbrc_hvac_kw"] += r2["dP_kw"] + 1.001 * r2["band_kw"]
    x.loc[e3["start_minute"] - 60:e3["start_minute"] - 1, "sbrc_hvac_kw"] += 0.5        # unmatched
    x.loc[e3["start_minute"] - 1, "sbrc_t_zone"] += 0.05                                 # state changed, within 0.1 K
    x.loc[2 * 1440 + 120:2 * 1440 + 239, "ent1_hvac_kw"] += 2.0   # after the run's first event, before Ent1's own
    name = fc.run_name("CH5-R17T", "Y1", "jan")
    x.reset_index().to_csv(tmp / f"{name}_results.csv", index=False)
    (tmp / f"{name}_meta.json").write_text(json.dumps({"status": "complete"}))
    evs, cp, probs = fc.score(tmp, "CH5-R17T", tmp, surfs)
    if probs:
        bad.append(("problems", probs))
    else:
        d = evs.set_index("event")
        if not (d.at["Y1-S01", "fb_in_band"] is True or d.at["Y1-S01", "fb_in_band"] == True):    # noqa: E712
            bad.append(("in band at 0.999", d.at["Y1-S01", "fb_error_kw"]))
        if d.at["Y1-S02", "fb_in_band"]:
            bad.append(("in band at 1.001", d.at["Y1-S02", "fb_error_kw"]))
        if d.at["Y1-S03", "matched"] or d.at["Y1-S03", "state_as_registered"]:
            bad.append(("unmatched / changed state", d.at["Y1-S03", "matched"], d.at["Y1-S03", "state_as_registered"]))
        if not (d.at["Y1-S01", "matched"] and d.at["Y1-S02", "matched"]):
            bad.append(("matched", d.at["Y1-S01", "matched"], d.at["Y1-S02", "matched"]))
        c = cp.set_index("building")
        if c.at["Ent1", "identical"] or abs(c.at["Ent1", "max_60min_mean_abs_kw"] - 2.0) > 1e-9:
            bad.append(("coupling", c.loc["Ent1"].to_dict()))
        with contextlib.redirect_stdout(io.StringIO()):
            out = fc.verdicts(evs, cp)
        if {"run": name, "building": "Ent1"} not in out["coupling_material"]:
            bad.append(("coupling flag", out["coupling_material"]))
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    return check("Q17 fv_check decisions against values computed here (band edges, matched, state, coupling, "
                 "binomial tail, clusters, H4 and H5 directions, ties)", not bad, f"problems {bad}")


def q18():
    p = HERE / "campaign_plan_r17.json"
    if not p.is_file():
        print("SKIP  Q18 no campaign_plan_r17.json in this folder")
        return None
    doc = cr.load_plan_doc(p)
    m = tam.M
    bad, cells, n_fv = [], set(), 0
    for r in doc["runs"]:
        cell, kreg, kf, err = run_ch5.select_k(m, str(r["source"]), r["pv"], r["controller"])
        if err:
            bad.append(f"{r['block']} {r['controller']} {cell}: no registered matrix")
            continue
        if kreg is not None:
            cells.add(cell)
            if not kf.is_file() or sha(kf) != kreg["sha256"]:
                bad.append(f"{cell}: {kreg['file']} missing or not its registered hash")
        if r.get("fv_schedule"):
            n_fv += 1
            f = f"fv_schedule_{r['fv_schedule']}.json"
            if f not in m["code"] or "fv_predictions.json" not in m["code"]:
                bad.append(f"{f} or fv_predictions.json not in the manifest")
    return check("Q18 every R17 plan entry can run under this release (matrices and FV schedules registered)",
                 not bad, f"{len(doc['runs'])} entries; {len(cells)} matrix cells used: {sorted(cells)}; "
                          f"{n_fv} FV entries; problems {bad[:4]}")


def main(prev=None) -> int:
    prev_rt = load_prev(prev)[1].run_tag if prev else None
    results = []
    for f in (lambda: q1(prev_rt), q2, q3, q4, q5, q6, q7, q8, q9, q10, q11, q12, q13, lambda: q14(prev), q15, q16, q17, q18):
        r = f()
        if r is not None:
            results.append(r)
    print("=" * 74)
    print(f"R17 tests (real engine loop, fake network): {sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prev", default=None, help="folder holding the R16 run_ch5.py and ch5_adapter.py")
    sys.exit(main(ap.parse_args().prev))

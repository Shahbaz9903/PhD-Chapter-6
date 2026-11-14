"""test_r18.py - tests of release R18 (real engine loop, fake network, as
test_r17.py).

  S1  Run names: every R17 name unchanged (with --prev: against R17's own
      run_tag); the new kinds named as registered.
  S2  Every R18 plan entry parses; the driver's name equals the runner's;
      23 runs in the registered blocks.
  S3  C4xL: every finite element of a bus's row in the controller's matrix
      equals that row's mean, the missing pattern is kept, and nothing else
      in the construction differs from C4; on the mock the dispatch-accuracy
      log keeps the registered matrix.
  S4  Forecaster (ent1_forecast.py): causal (a forecast does not change when
      later observations change); library from earlier weekdays of the same
      season only; windows containing an engaged minute, and library minutes
      that are engaged or within 150 minutes after one, excluded; exact on
      a series that repeats every weekday; no forecast with fewer than k
      library windows; observations out of order refused.
  S5  Surface version 5: fb_query_v5.py is the file of the Chapter 4
      delivery (when that folder is present); its SBRC answers at 60 and
      120 minutes and its storage answers equal version 4's; its Enterprise
      1 answer at input x equals version 4's at x inside the sampled range,
      and it refuses outside it.
  S6  C4v5 never passes the live HVAC power to the surface: every Enterprise
      1 query carries the forecast logged at that minute and window; with
      no forecast the lever is refused with code "forecast" and the surface
      is not asked; the duration retry uses the 120-minute forecast; while
      engaged, the forecast that priced the engagement is used until the
      priced window ends, then the lever is refused.
  S7  C4xL, C4v5 and C4OPTv5 complete a mock run; the forecast log and the
      summary are written; no Enterprise 1 engagement before a forecast
      exists; the logged live power is the twin's; the engaged flag of each
      observation is the previous decision's mode; held minutes carry the
      engagement's forecast and end within its priced window.
  S8  Carry-over (needs --prev <folder holding the R17 release>): the
      controller files are byte-identical to R17's, and for C1, C2+ post,
      C3, C3 post, C4, C4xS, C4xZ, C4-OPT, C4xN and C4-OPTxH the engine
      results and side logs equal R17's on the mock.
  S9  fc_check.py on synthetic C0 runs: forecast exact after the first
      weekday on a repeating series; summary written; a run that is not a
      complete C0 run stops it.
  S10 Every R18 plan entry can run under this release: kinds known,
      matrices registered, the version-5 workbook registered.

Usage: python test_r18.py [--prev <folder holding the R17 run_ch5.py and ch5_adapter.py>]
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import dataclasses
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
    ch5_guard.require(__file__, inputs=("g2b_engine.py", "Fb_Lookup_Table_v4.xlsx", "Fb_Lookup_Table_v5.xlsx"))
import test_adapter_mock as tam  # noqa: E402
import test_r17 as t17  # noqa: E402
import ch5_adapter as ad  # noqa: E402
import run_ch5  # noqa: E402
import campaign_runner as cr  # noqa: E402
import ent1_forecast as ef  # noqa: E402
import vr_c4_v5  # noqa: E402
from fb_query import FbSurface as FbV4  # noqa: E402
from fb_query_v5 import FbSurface as FbV5  # noqa: E402
import fb_query_v5  # noqa: E402
from vr_c3 import PlantObservation, load_k  # noqa: E402

check, quiet = tam.check, tam.quiet
mock_run, load_prev, same_frame, sha = t17.mock_run, t17.load_prev, t17.same_frame, t17.sha
OWN = (("SBRC", "17"), ("MikeCodd", "12"), ("SciSpace", "12"), ("iAccel", "11"), ("AIIM", "10"),
       ("Central", "13"), ("Ent1", "14"))
_S = {}


def v4():
    if "4" not in _S:
        _S["4"] = FbV4.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", tam.M))
    return _S["4"]


def v5():
    if "5" not in _S:
        _S["5"] = FbV5.load(ch5_guard.input_path("Fb_Lookup_Table_v5.xlsx", tam.M))
    return _S["5"]


# ----------------------------------------------------------------------- S1, S2
def s1(prev_rt):
    rt = run_ch5.run_tag
    bad, n = [], 0
    if prev_rt is not None:
        for plan in sorted(HERE.glob("campaign_plan*.json")):
            if plan.name == "campaign_plan_r18.json":
                continue
            doc = cr.load_plan_doc(plan)
            rel = doc.get("campaign_release", "CH5-R11")
            for r in doc["runs"]:
                kw = {k: r[k] for k in cr.R17_FIELDS if k in r}
                a = (rel, r["controller"], r["pv"], r["source"], r["weeks"], bool(r.get("smoke", False)), "on",
                     int(r.get("probe_every", 0)), r.get("ev_seed", 42), r.get("replicate", 1),
                     r.get("period", "jan"), r.get("sensing"))
                n += 1
                if rt(*a, **kw) != prev_rt(*a, **kw):
                    bad.append((prev_rt(*a, **kw), rt(*a, **kw)))
        for kind in prev_rt.__globals__["CONTROLLERS"]:
            for per in ("jan", "feb", "jun"):
                n += 1
                kw = {"period": per, "ev_seed": 43}
                if kind == "C1P":
                    kw["fv_schedule"] = "J1"
                a = ("CH5-R18", kind, 1, "7", 2, False)
                if rt(*a, **kw) != prev_rt(*a, **kw):
                    bad.append((prev_rt(*a, **kw), rt(*a, **kw)))
    new = [(rt("CH5-R18", "C4xL", 1, "7", 2, False), "CH5R18_C4xL_pv1_src7_w2"),
           (rt("CH5-R18", "C4xL", 9, "25", 2, False, period="feb"), "CH5R18_C4xL_pv9_src25_w2_feb"),
           (rt("CH5-R18", "C4v5", 1, "7", 2, False, period="feb"), "CH5R18_C4v5_pv1_src7_w2_feb"),
           (rt("CH5-R18", "C4OPTv5", 1, "7", 2, False, period="jun"), "CH5R18_C4OPTv5_pv1_src7_w2_jun"),
           (rt("CH5-R18", "C4xN", 1, "7", 2, False, ev_seed=43), "CH5R18_C4xN_pv1_src7_w2_evs43"),
           (rt("CH5-R18", "C3", 1, "7", 2, False, period="feb", sensing="post", ev_seed=44),
            "CH5R18_C3_pv1_src7_w2_feb_sp_evs44"),
           (rt("CH5-R18", "C4", 1, "7", 2, False), "CH5R18_C4_pv1_src7_w2")]
    badn = [(a, b) for a, b in new if a != b]
    return check("S1 run names: every R17 name unchanged; new kinds named as registered",
                 not bad and not badn,
                 (f"{n} names against R17's run_tag" if prev_rt else "(pass --prev for the comparison with R17)")
                 + f"; {len(new)} R18 names; wrong {bad[:3]} {badn}")


def s2():
    p = HERE / "campaign_plan_r18.json"
    doc = cr.load_plan_doc(p)
    m = dict(tam.M, release=doc["campaign_release"])
    bad, saved = [], sys.argv
    try:
        for r in doc["runs"]:
            sys.argv = ["run_ch5.py"] + cr.args_of(r)
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    a = run_ch5.parse_args()
            except SystemExit:
                bad.append(f"refused {cr.args_of(r)}")
                continue
            name = run_ch5.run_tag(doc["campaign_release"], a.controller, a.pv_scale, a.source, a.weeks,
                                   a.smoke, a.features, a.probe_every, a.ev_seed, a.replicate, a.period,
                                   a.sensing, a.uv_target, a.k_scale, a.k_perturb, a.k_seed, a.v_noise_sd,
                                   a.v_noise_seed, a.v_age_min, a.fv_schedule)
            if name != cr.name_of(m, r, doc):
                bad.append(f"{name} != {cr.name_of(m, r, doc)}")
    finally:
        sys.argv = saved
    counts = {}
    for r in doc["runs"]:
        counts[r["block"]] = counts.get(r["block"], 0) + 1
    want = {"G18R": 1, "FSS": 4, "FSW": 4, "V5": 6, "ES": 4, "L": 4}
    names = [cr.name_of(m, r, doc) for r in doc["runs"]]
    gate = [r for r in doc["runs"] if r["block"] == "G18R"]
    ok_gate = (len(gate) == 1 and gate[0]["twin"] == "CH5R17_C4_pv1_src7_w2"
               and cr.name_of(m, gate[0], doc) == "CH5R18_C4_pv1_src7_w2")
    return check("S2 every R18 plan entry parses; driver name = runner name; 23 runs in the registered blocks",
                 not bad and counts == want and len(set(names)) == len(names) == 23 and ok_gate
                 and doc["campaign_release"] == "CH5-R18",
                 f"{len(doc['runs'])} entries {counts}; unique names {len(set(names))}; gate {ok_gate}; problems {bad[:3]}")


# ----------------------------------------------------------------------- S3
def s3():
    kf = HERE / "K_probe_src7_pv1.json"
    K = load_k(kf)
    eng = tam.fresh_engine(pv_scale=1.0, src_pu=0.97)
    h = ad.Hooks()
    h.install(eng, 0.97, capture_final=True)
    core_l, K_l, cfg_l = run_ch5.build_core("C4xL", eng, h, tam.M, kf)
    core_c, K_c, cfg_c = run_ch5.build_core("C4", eng, h, tam.M, kf)
    flat, rows = True, []
    for b in K["K"]:
        fin = [x for x in K["K"][b].values() if not math.isnan(x)]
        mean = sum(fin) / len(fin) if fin else float("nan")
        rows.append(mean)
        for l, x in K["K"][b].items():
            y = core_l.K[b][l]
            if math.isnan(x) != math.isnan(y) or (not math.isnan(x) and abs(y - mean) > 1e-18):
                flat = False
    reg = json.dumps(K_l["K"]) == json.dumps(K["K"]) and json.dumps(core_c.K) == json.dumps(
        {b: dict(K["K"][b]) for b in K["buses"]})
    only = (cfg_l["c3"] == cfg_c["c3"] and cfg_l["c4"] == cfg_c["c4"] and cfg_l["front_end"] == cfg_c["front_end"]
            and "locational" in cfg_l and type(core_l) is type(core_c)
            and cfg_l["k_controller"]["sha256_of_values"] != cfg_c["k_controller"]["sha256_of_values"])
    _, core, _, ctl, df, log = mock_run("C4xL", pv_scale=6.0)
    K0 = load_k(HERE / "K_matrix.json")
    reg_kept = json.dumps(ctl.K["K"]) == json.dumps(K0["K"])
    ratios = []
    for b in [c[8:] for c in log.columns if c.startswith("dv_pred_")]:
        msk = log[f"dv_meas_{b}"].abs() > 1e-6
        ratios += list((log.loc[msk, f"dv_pred_{b}"] / log.loc[msk, f"dv_meas_{b}"]).dropna())
    med = float(np.median(ratios)) if ratios else float("nan")
    return check("S3 C4xL: each bus row flattened to its mean; only the matrix differs from C4; dv_pred keeps "
                 "the registered matrix", flat and reg and only and reg_kept and abs(med - 1) < 0.02,
                 f"row means {min(rows):.3e} to {max(rows):.3e} pu/kW; flattened {flat}; registered copy kept {reg}; "
                 f"only change {only}; mock: adapter matrix registered {reg_kept}, median dv_pred/dv_meas {med:.4f} "
                 f"over {len(ratios)}")


# ----------------------------------------------------------------------- S4
def _series(days=6, start_day=0, plant=None, tz=None, seed=None):
    """Synthetic Enterprise 1 telemetry, one row per minute from start_day."""
    rng = np.random.default_rng(seed) if seed is not None else None
    mins = np.arange(start_day * 1440, (start_day + days) * 1440)
    c = mins % 1440
    P = np.where((c >= 480) & (c < 1080), np.where((c // 60) % 2 == 0, 160.0, 3.265), 0.0) if plant is None \
        else plant(mins)
    T = 23.0 + 0.5 * np.sin(2 * np.pi * c / 120.0) if tz is None else tz(mins)
    if rng is not None:
        P = P + rng.normal(0, 5, len(P))
    return mins, P, T


def _feed(f, mins, P, T, engaged=None, season="summer"):
    for i, m in enumerate(mins):
        f.observe(int(m), P[i], T[i], season, ef.is_weekend(int(m)), bool(engaged[i]) if engaged is not None else False)


def s4():
    probs = []
    k = ef.ForecastConfig().k
    mins, P, T = _series(days=22)                # day 0 = Sun 1 Jan 2023; days 1-5, 8-12, 15-19 weekdays
    t = 17 * 1440 + 600                          # Tue 17 Jan 10:00: 12 earlier weekdays, at least k identical analogs
    real = float(np.mean(P[t + 1: t + 61]))
    act_real = float((P[t + 1: t + 61] > ef.ForecastConfig().active_above_kw).sum())
    f = ef.AnalogReferenceForecast()
    _feed(f, mins, P, T)
    fc = f.forecast(t, 60)
    if not (fc.available and abs(fc.ref_mean_hvac_kW - real) < 1e-9 and abs(fc.ref_active_min - act_real) < 1e-9):
        probs.append(f"repeating series: forecast {fc.ref_mean_hvac_kW}/{fc.ref_active_min} vs {real}/{act_real}")
    lib_all = 12 * 720
    if fc.n_library != lib_all:
        probs.append(f"library {fc.n_library}, expected {lib_all} (12 weekdays x 720 minutes)")
    # no library on the first weekday (day 0 is a Sunday)
    fc1 = f.forecast(1 * 1440 + 600, 60)
    if fc1.available or "fewer than k" not in fc1.reason:
        probs.append(f"first weekday: {fc1}")
    # causal: later observations do not change the forecast at t
    fa = ef.AnalogReferenceForecast()
    _feed(fa, mins[: t + 1], P[: t + 1], T[: t + 1])
    Pb = P.copy(); Pb[t + 1:] = 999.0
    Tb = T.copy(); Tb[t + 1:] = 30.0
    fb = ef.AnalogReferenceForecast()
    _feed(fb, mins, Pb, Tb)
    if fa.forecast(t, 60).ref_mean_hvac_kW != fb.forecast(t, 60).ref_mean_hvac_kW:
        probs.append("forecast changed when later observations changed")
    # earlier minutes of the same day are never in the library
    Pc = P.copy(); Pc[17 * 1440: t - 200] = 500.0
    fc_ = ef.AnalogReferenceForecast()
    _feed(fc_, mins, Pc, T)
    g = fc_.forecast(t, 60)
    if g.ref_mean_hvac_kW != fc.ref_mean_hvac_kW or g.n_library != lib_all:
        probs.append("earlier minutes of the same day reached the library")
    # weekend minutes excluded
    wk = np.array([ef.is_weekend(int(m)) for m in mins])
    P2 = P.copy(); P2[wk] = 777.0
    f2 = ef.AnalogReferenceForecast(); _feed(f2, mins, P2, T)
    g2 = f2.forecast(t, 60)
    if abs(g2.ref_mean_hvac_kW - real) > 1e-9 or g2.n_library != lib_all:
        probs.append(f"weekend minutes reached the library ({g2.n_library})")
    # other seasons excluded: days before day 8 labelled winter
    f3 = ef.AnalogReferenceForecast()
    for i, m in enumerate(mins):
        f3.observe(int(m), P[i], T[i], "winter" if int(m) < 8 * 1440 else "summer", ef.is_weekend(int(m)), False)
    g3 = f3.forecast(t, 60)
    if g3.n_library != 7 * 720:
        probs.append(f"other-season minutes: library {g3.n_library}, expected {7 * 720}")
    # engaged windows excluded: on day 16 the plant is held at the floor 10:00-11:59 (engaged)
    P4 = P.copy(); E4 = np.zeros(len(P), dtype=bool)
    sl = slice(16 * 1440 + 600, 16 * 1440 + 720)
    P4[sl] = 3.265; E4[sl] = True
    f4 = ef.AnalogReferenceForecast(); _feed(f4, mins, P4, T, engaged=E4)
    f4n = ef.AnalogReferenceForecast(); _feed(f4n, mins, P4, T, engaged=None)
    a4, a4n = f4.forecast(t, 60), f4n.forecast(t, 60)
    rec = ef.ForecastConfig().recovery_min
    n_overlap = sum(1 for s_ in range(420, 1140)
                    if (s_ + 1 <= 719 and s_ + 60 >= 600) or (600 <= s_ <= 719 + rec))
    if not (a4.n_library == lib_all - n_overlap and a4n.n_library == lib_all and abs(a4.ref_mean_hvac_kW - real) < 1e-9):
        probs.append(f"engaged windows: library {a4.n_library} (want {lib_all - n_overlap}), forecast {a4.ref_mean_hvac_kW} vs {real}")
    # fewer than k library windows -> no forecast
    f5 = ef.AnalogReferenceForecast(ef.ForecastConfig(k=lib_all + 1))
    _feed(f5, mins, P, T)
    if f5.forecast(t, 60).available:
        probs.append("forecast with fewer than k library windows")
    # out of order refused
    try:
        f.observe(int(mins[-1]), 1.0, 23.0, "summer", False, False)
        probs.append("repeated minute accepted")
    except ValueError:
        pass
    return check("S4 forecaster: causal; earlier weekdays of the same season only; engaged windows excluded; "
                 "exact on a repeating series; none below k; order enforced", not probs,
                 f"problems {probs[:4]}" if probs else f"k = {k}; repeating series exact ({real:.2f} kW); library "
                 f"{lib_all} -> {a4.n_library} without the {n_overlap} minutes whose window holds an engaged minute "
                 f"or that are engaged or recovering")


# ----------------------------------------------------------------------- S5
def s5():
    probs = []
    ch4 = HERE / "Ch4_Fb_v5" / "fb_query_v5.py"
    same_file = (sha(ch4) == sha(HERE / "fb_query_v5.py")) if ch4.is_file() else None
    if same_file is False:
        probs.append("fb_query_v5.py differs from Ch4_Fb_v5/fb_query_v5.py")
    S4, S5 = v4(), v5()
    n = 0
    for season in ("summer", "winter"):
        for mode in (1, 2, 4, 5, 6):
            for dur in (60.0, 120.0):
                for z in np.arange(20.0, 27.01, 0.5):
                    for ref in (0.5, 3.0, 8.0):
                        a = S4.query_sbrc(season, mode, dur, float(z), ref_mean_hvac_kW=ref)
                        b = S5.query_sbrc(season, mode, dur, float(z), ref_mean_hvac_kW=ref)
                        n += 1
                        if (a.refused, a.dP_kW, a.band_kW, a.code) != (b.refused, b.dP_kW, b.band_kW, b.code):
                            probs.append(f"sbrc {season} {mode} {dur} {z}: {a} vs {b}")
    for u in ("SBRC", "MikeCodd", "Ent1"):
        for season in ("summer", "winter"):
            for kw in (-50.0, -10.0, 10.0, 50.0):
                try:
                    a, b = S4.query_storage_dV(u, season, kw), S5.query_storage_dV(u, season, kw)
                except Exception as exc:                                        # pragma: no cover
                    a = b = repr(exc)
                n += 1
                if repr(a) != repr(b):
                    probs.append(f"storage {u} {season} {kw}")
    lo, hi = fb_query_v5.ENT1_ENVELOPE_KW["summer"]
    for x in np.arange(10.0, 160.0, 2.5):
        a = S4.query_ent1("summer", float(x), 60.0, duration_min=60.0)
        b = S5.query_ent1("summer", float(x), 60.0, duration_min=60.0)
        n += 1
        inside = lo <= x <= hi
        if inside and (b.refused or a.refused or abs(a.dP_kW - b.dP_kW) > 1e-12):
            probs.append(f"ent1 {x}: v4 {a.dP_kW} v5 {b.dP_kW}")
        if not inside and (not b.refused or b.code != "envelope"):
            probs.append(f"ent1 {x} outside the range answered ({b})")
    return check("S5 surface v5: the Chapter 4 file; SBRC (60, 120 min) and storage answers equal v4; Enterprise 1 "
                 "equals v4 at the same input inside the sampled range, refused outside",
                 not probs, f"{n} queries; same file as Ch4_Fb_v5: {same_file}; problems {probs[:3]}")


# ----------------------------------------------------------------------- S6
class _Rec:
    def __init__(self, surf):
        self.calls = []
        self.core = None
        self._orig = surf.query_ent1

    def __call__(self, season, ref, act, duration_min=60.0, weekend=False):
        m = getattr(self.core, "_minute", None)
        self.calls.append((season, float(ref), float(act), float(duration_min), m))
        return self._orig(season, ref, act, duration_min=duration_min, weekend=weekend)


def _v5_core(optimal=False):
    eng = tam.fresh_engine(pv_scale=1.0, src_pu=0.97)
    h = ad.Hooks()
    h.install(eng, 0.97, capture_final=True)
    core, K, cfg = run_ch5.build_core("C4OPTv5" if optimal else "C4v5", eng, h, tam.M, HERE / "K_matrix.json")
    return core


def s6():
    probs = []
    # (a) mock run: every query carries the logged forecast; none on the first weekday
    surf = copy.copy(v5())
    rec = _Rec(surf)
    surf.query_ent1 = rec
    orig = run_ch5.build_core

    def patched(kind, *a, **k):
        core, K, cfg = orig(kind, *a, **k)
        if kind in run_ch5.V5_KINDS:
            core.surface = surf
            rec.core = core
        return core, K, cfg
    run_ch5.build_core = patched
    try:
        _, core, _, ctl, df, log = mock_run("C4v5", pv_scale=6.0)
    finally:
        run_ch5.build_core = orig
    used = {(r["minute"], r["duration_min"]): r for r in core.fc_rows if r["used"]}
    fc_minutes = [r["minute"] for r in core.fc_rows]
    for (season, ref, act, dur, m) in rec.calls:
        r = used.get((m, int(dur)))
        if r is None or r["ref_mean_hvac_kw"] != ref or r["ref_active_min"] != act:
            probs.append(f"query at minute {m} with {ref} kW, {act} min, {dur} min is not that minute's logged forecast")
    day1 = [r for r in core.fc_rows if r["minute"] // 1440 == 1]
    day1_used = [r for r in day1 if r["used"]]
    ref_codes = log.c3_refusals.dropna().astype(str)
    fc_refusals = ref_codes[ref_codes.str.contains('"forecast"') | ref_codes.str.contains("'forecast'")]
    if day1_used or not day1:
        probs.append(f"first weekday: {len(day1)} gated minutes, {len(day1_used)} used forecasts")
    if not len(rec.calls):
        probs.append("no Enterprise 1 query at all on the mock")
    if not len(fc_refusals):
        probs.append("no 'forecast' refusal logged on the first weekday")
    # (b) duration retry uses the 120-minute forecast (winter minute, synthetic history)
    core2 = _v5_core()
    surf2 = copy.copy(v5())
    rec2 = _Rec(surf2)
    surf2.query_ent1 = rec2
    core2.surface = surf2
    # 115 kW from 08:00 to 11:30, 105 kW to 18:00: the 60- and 120-minute windows from 10:30 differ
    mins, P, T = _series(days=12, start_day=152,
                         plant=lambda m: np.where(((m % 1440) >= 480) & ((m % 1440) < 690), 115.0,
                                                  np.where(((m % 1440) >= 690) & ((m % 1440) < 1080), 105.0, 3.265)))
    for i, m in enumerate(mins):
        core2.fc.observe(int(m), P[i], T[i], "winter", ef.is_weekend(int(m)), False)
    t = max(m for m in mins if not ef.is_weekend(int(m)) and m % 1440 == 630)
    core2._minute = int(t)
    obs = PlantObservation(season="winter", weekend=False, bess_bg_kw={}, bess_rated_kw={},
                           bess_dis_headroom_kw={}, bess_chg_headroom_kw={}, ev_kw=0.0, resp_base_kw=0.0,
                           sbrc_zone_C=22.0, sbrc_hvac_kw=5.0, ent1_zone_C=22.0, ent1_hvac_kw=3.265,
                           ent1_active_min_30=0.0)
    refusals = [{"lever": "ent1_hvac", "mode": 2, "reason": "duration 60.0 min not sampled for Ent1 ([120]); "
                 "extrapolation not offered", "code": "", "price_dur": None, "fb_dependable_kw": 0.0}]
    cands = []
    core2._ent1_retry(obs, cands, refusals)
    f120 = core2.fc.forecast(int(t), 120)
    f60 = core2.fc.forecast(int(t), 60)
    ok_retry = (len(rec2.calls) == 1 and rec2.calls[0][3] == 120.0 and rec2.calls[0][1] == f120.ref_mean_hvac_kW
                and abs(f120.ref_mean_hvac_kW - f60.ref_mean_hvac_kW) > 1.0 and len(cands) == 1 and not refusals)
    if not ok_retry:
        probs.append(f"retry: calls {rec2.calls}, forecast 120 min {f120.ref_mean_hvac_kW}, 60 min "
                     f"{f60.ref_mean_hvac_kW}, cands {len(cands)}, refusals {refusals}")
    # (d) while engaged: the engagement's forecast until the priced window ends, then none
    e = int(t)
    f_e = core2.fc.forecast(e, 120)
    core2._ent1_mode, core2._ent1_since = 2, e
    core2._eng = (e, 120, f_e)
    a, ha = core2._forecast_for(e + 30, 60)
    b, hb = core2._forecast_for(e + 119, 120)
    c_, hc = core2._forecast_for(e + 120, 120)
    if not (a is f_e and ha and b is f_e and hb and not c_.available and hc and "elapsed" in c_.reason):
        probs.append(f"held forecast: {a is f_e}, {b is f_e}, after the window {c_}")
    core2._ent1_mode, core2._ent1_since, core2._eng = 1, None, None
    # (c) the constructor refuses a version-4 surface
    try:
        vr_c4_v5.C4RefController(core2.cfg, core2.c4, core2.fe.cfg, core2.cond.cfg, v4(),
                                 {"buses": core2.buses, "K": core2.K})
        probs.append("C4RefController accepted a version-4 surface")
    except ValueError:
        pass
    return check("S6 C4v5: every Enterprise 1 query carries a logged forecast; no query and a 'forecast' refusal "
                 "without one; the duration retry uses the 120-minute forecast; v4 surface refused",
                 not probs, f"{len(rec.calls)} queries on the mock, each matched to a logged forecast; "
                 f"{len(fc_minutes)} gated minutes, {len(day1)} on the first weekday without a forecast; "
                 f"problems {probs[:3]}")


# ----------------------------------------------------------------------- S7
def s7():
    res, probs = [], []
    tmp = Path(tempfile.mkdtemp(prefix="r18_fclog_"))
    for kind in ("C4xL", "C4v5", "C4OPTv5"):
        _, core, cfg, ctl, df, log = mock_run(kind, pv_scale=6.0)
        n = len(df)
        ent1_days = sorted({int(m) // 1440 for m, e in zip(log.minute, log.ent1_mode) if e != 1})
        line = f"{kind}: {n} rows, Enterprise 1 engaged on days {ent1_days}"
        if n != 2880:
            probs.append(f"{kind}: {n} rows")
        if kind in run_ch5.V5_KINDS:
            core.write_fc_log(tmp / f"{kind}_fclog.csv")
            fl = pd.read_csv(tmp / f"{kind}_fclog.csv")
            sm = core.fc_summary()
            line += (f", forecasts logged {len(fl)} (fresh used {sm['fresh_forecasts_used']}, held minutes "
                     f"{sm['held_minutes']}), engagements {len(sm['engagements'])}")
            if 1 in ent1_days:
                probs.append(f"{kind} engaged Enterprise 1 on the first weekday (no forecast exists)")
            if len(fl) != sm["forecasts_logged"] or cfg.get("fb_version") != 5 or "ent1_forecast" not in cfg:
                probs.append(f"{kind}: log or configuration record incomplete")
            # the logged live power is the twin's at that minute (both windows)
            P = dict(zip(df.minute, df.ent1_hvac_kw))
            bad_live = [r for r in core.fc_rows if r["minute"] in P and abs(r["live_hvac_kw"] - P[r["minute"]]) > 1e-9]
            if bad_live:
                probs.append(f"{kind}: logged live power differs from the twin at {len(bad_live)} rows")
            # engaged flag of observation m = mode chosen at m - 1
            mode = dict(zip(log.minute, log.ent1_mode))
            bad_flag = [m for m in mode if (m - 1) in mode and bool(core.fc._engaged[m]) != (mode[m - 1] != 1)]
            if bad_flag:
                probs.append(f"{kind}: engaged flag wrong at {len(bad_flag)} minutes (first {bad_flag[:3]})")
            # held minutes carry the engagement's forecast and end within the priced window
            for eg in sm["engagements"]:
                held = [r for r in core.fc_rows if r["held"] and r["minute"] > eg["minute"]
                        and r["minute"] < eg.get("released_minute", 10 ** 9)]
                if any(r["used"] and r["ref_mean_hvac_kw"] != eg["ref_mean_hvac_kw"] for r in held):
                    probs.append(f"{kind}: a held minute used another forecast")
                rel = eg.get("released_minute")
                lim = eg["duration_min"] + core.cfg.thermal_min_hold_min + core.c4.release_hold_min + 1
                if rel is not None and rel - eg["minute"] > lim:
                    probs.append(f"{kind}: engagement at {eg['minute']} held {rel - eg['minute']} min (limit {lim})")
            if kind == "C4OPTv5" and not sm["engagements"]:
                probs.append("C4OPTv5 never engaged Enterprise 1 on the mock (the held checks would be vacuous)")
        res.append(line)
    return check("S7 C4xL, C4v5 and C4OPTv5 complete a mock run; forecast log and summary written; no Enterprise 1 "
                 "engagement before a forecast exists; live power and engaged flags as observed; held minutes "
                 "keep the engagement's forecast", not probs, "; ".join(res) + (f"; problems {probs}" if probs else ""))


# ----------------------------------------------------------------------- S8
def s8(prev):
    if not prev:
        print("SKIP  S8 carry-over against R17: pass --prev <folder holding the R17 release> to run it")
        return None
    files = ("vr_c3.py", "vr_c4.py", "vr_frontend.py", "fb_query.py", "fb_variants.py", "vr_c2.py",
             "vr_c2plus.py", "vr_c3_rls.py", "ch5_adapter.py", "campaign_runner.py", "carryover_check.py")
    same = {f: sha(HERE / f) == sha(Path(prev) / f) for f in files}
    if not all(same.values()):
        return check("S8 carry-over", False, f"files differ from --prev: {[f for f, s in same.items() if not s]}")
    A0, R0 = load_prev(prev)
    res = []
    for kind, sens in (("C1", None), ("C2P", "post"), ("C3", None), ("C3", "post"), ("C4", None), ("C4xS", None),
                       ("C4xZ", None), ("C4OPT", None), ("C4xN", None), ("C4OPTxH", None)):
        _, _, c0, _, d0, l0 = mock_run(kind, sens=sens, A=A0, R=R0)
        _, _, c1, _, d1, l1 = mock_run(kind, sens=sens)
        res.append((f"{kind}{'/' + sens if sens else ''}", same_frame(d0, d1), same_frame(l0, l1), c0 == c1, len(d0)))
    return check("S8 carry-over: controller files identical to R17; R17 and R18 construction and adapter identical "
                 "on the mock", all(a and b and c for _, a, b, c, _ in res),
                 "; ".join(f"{k}: engine {a}, side log {b}, config {c}" for k, a, b, c, _ in res))


# ----------------------------------------------------------------------- S9
def s9():
    import fc_check
    tmp = Path(tempfile.mkdtemp(prefix="r18_fccheck_"))
    first = {"jan": 1, "feb": 22, "jun": 169}
    for period, name in fc_check.RUNS.items():
        mins, P, T = _series(days=21, start_day=first[period])
        pd.DataFrame({"minute": mins, "ent1_hvac_kw": P, "ent1_t_zone": T}).to_csv(tmp / f"{name}_results.csv",
                                                                                 index=False)
        (tmp / f"{name}_meta.json").write_text(json.dumps({"status": "complete", "controller": "C0"}))
    saved = sys.argv
    try:
        sys.argv = ["fc_check.py", str(tmp)]
        with contextlib.redirect_stdout(io.StringIO()):
            rc = fc_check.main()
        summ = json.loads((tmp / "fc_check_summary.json").read_text())
        d = pd.read_csv(tmp / "fc_check.csv")
        a = d[d.available == 1]
        late = a[a.minute // 1440 - a.period.map(first) >= 14]          # third week: at least 10 earlier weekdays
        exact = len(late) > 0 and bool(np.allclose(late.fc_mean_kw, late.real_mean_kw))
        live_err = float((a.live_kw - a.real_mean_kw).abs().mean())
        (tmp / f"{fc_check.RUNS['feb']}_meta.json").write_text(json.dumps({"status": "complete", "controller": "C4"}))
        with contextlib.redirect_stdout(io.StringIO()):
            rc2 = fc_check.main()
    finally:
        sys.argv = saved
    ok = rc == 0 and exact and live_err > 1.0 and set(summ["periods"]) == {"jan", "feb", "jun"} and rc2 == 2 \
        and "D120" in summ["periods"]["jun"]
    return check("S9 fc_check on synthetic C0 runs: exact on a repeating series, live stand-in not; stops on a run "
                 "that is not C0", ok, f"exit {rc}; {len(late)} third-week forecasts exact {exact}; live MAE {live_err:.1f} kW; "
                 f"non-C0 run stops it (exit {rc2})")


# ----------------------------------------------------------------------- S10
def s10():
    doc = cr.load_plan_doc(HERE / "campaign_plan_r18.json")
    m = tam.M
    bad, cells = [], set()
    for r in doc["runs"]:
        if r["controller"] not in run_ch5.CONTROLLERS:
            bad.append(f"unknown kind {r['controller']}")
        cell, kreg, kf, err = run_ch5.select_k(m, str(r["source"]), r["pv"], r["controller"])
        if err:
            bad.append(f"{r['block']} {r['controller']} {cell}: no registered matrix")
            continue
        cells.add(cell)
        if kreg is not None and (not kf.is_file() or sha(kf) != kreg["sha256"]):
            bad.append(f"{cell}: matrix missing or not its registered hash")
    v5in = "Fb_Lookup_Table_v5.xlsx" in m["inputs"] and ch5_guard.find_input("Fb_Lookup_Table_v5.xlsx", m)[0] is not None
    for f in ("ent1_forecast.py", "vr_c4_v5.py", "fb_query_v5.py", "fc_check.py", "campaign_plan_r18.json"):
        if f not in m["code"]:
            bad.append(f"{f} not in the manifest")
    return check("S10 every R18 plan entry can run under this release (kinds, matrices, version-5 workbook)",
                 not bad and v5in, f"{len(doc['runs'])} entries; cells {sorted(cells)}; v5 workbook found and "
                                   f"verified {v5in}; problems {bad[:4]}")


def main(prev=None) -> int:
    prev_rt = load_prev(prev)[1].run_tag if prev else None
    results = []
    for f in (lambda: s1(prev_rt), s2, s3, s4, s5, s6, s7, lambda: s8(prev), s9, s10):
        results.append(f())
    ran = [r for r in results if r is not None]
    print("=" * 74)
    print(f"R18 tests (real engine loop, fake network): {sum(ran)}/{len(ran)} passed"
          + ("" if prev else " (S8 skipped: pass --prev)"))
    return 0 if all(ran) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prev", default=None, help="folder holding the R17 run_ch5.py and ch5_adapter.py")
    sys.exit(main(ap.parse_args().prev))

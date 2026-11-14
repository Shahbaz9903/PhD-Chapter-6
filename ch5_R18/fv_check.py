"""fv_check.py - Scoring of block FV (R17): the prospective closed-loop
validation of the Chapter 4 flexibility surface F_b, exactly as registered in
FV_REGISTRATION.md. Released with the predictions (fv_predictions.json) and
the seven schedules (fv_schedule_<ID>.json) BEFORE any FV run.

    python fv_check.py                     results in OpenDSS_CSV_Exports\\results
    python fv_check.py <results_dir> [--release CH5-R17]

Steps (a failure in 1 or 2 stops the scoring; nothing is scored on runs that
are not what was registered):
  1 integrity: each FV run (C1P, 7 MVA, PV x1, two weeks, its period and
    schedule) is complete; its logged SBRC and Enterprise 1 modes equal the
    schedule in every row; before the run's first event every building column
    equals the period's baseline run (bit for bit);
  2 the registered predictions are recomputed from the baseline run, the
    workbook and fb_query/fb_variants, and must equal fv_predictions.json;
  3 coupling between the twins (registered diagnostic): for each run and each
    building, the building's HVAC power against the baseline from the run's
    start to the building's own first event (the whole run if it has none):
    largest one-minute difference, largest 60-minute mean |difference| and
    largest |60-minute mean difference|. W1 and W3 (SBRC events only) measure
    the effect of SBRC events on Enterprise 1; W2 (Enterprise 1 only) the
    reverse;
  4 every event is scored (below); fv_events.csv, fv_coupling.csv and
    fv_summary.json are written beside the results and the registered
    verdicts are printed.
Event scoring (decision minute j = start - 1; baseline = the period's C0 run,
whose building trajectories equal every C0 and C1 run of the period):
  realised state at j, from the FV run, as the controllers read it (SBRC zone
  temperature and 30-minute mean HVAC power; Enterprise 1 live HVAC power,
  active plant-minutes in the last 30, weekend); state_as_registered says
  whether it equals the registered (baseline) state;
  prediction = F_b at the realised state and the event's own duration (the
  primary prediction), the state-blind table, and the permissive answer;
  delivered = mean over the event rows of (HVAC power in the FV run - in the
  baseline), kW (negative = shed); also over the first 10 and 30 minutes;
  matched = |zone temperature difference at j| <= 0.1 K and mean |HVAC power
  difference| over the 60 minutes before the start <= 0.25 kW (SBRC) or
  1.0 kW (Enterprise 1);
  in band = |delivered - prediction| <= band;
  after_other = an event of the other building started earlier in the same run;
  cluster = the events whose F_b answer comes from the same workbook rows:
  SBRC (season, mode, duration, row indices of the state-matched pool);
  Enterprise 1 (season, duration), since every Enterprise 1 answer uses the
  same residual model of its season.
Verdicts (FV_REGISTRATION.md section 5):
  H1 to H3 coverage of the stated band: exact one-sided binomial test against
     68.3 %, alpha 0.05, on events (the registered verdict); the same test on
     one event per cluster (its earliest) is reported as a robustness check,
     and the report says when the two verdicts differ; H1 also without
     after_other events; H2 also on one event per calendar day across W1
     and W3 (the earliest; robustness check, since the two runs share their
     weekdays), and for W1 alone and W3 alone (information); H1 and H2 also
     without the events where no response at all would be in band
     (|prediction| <= band; sensitivity);
  H4 state conditioning: one-sided sign test (F_b's absolute error smaller
     than the state-blind table's), ties excluded; per building reported
     with a Wilcoxon signed-rank test as information;
  H5 SBRC idle refusals: one-sided sign test that "no response" is a better
     prediction than the permissive answer, ties excluded;
  H4 and H5 are the two claims of superiority and form one family: each
     verdict is taken on its Holm step-down adjusted p (family-wise alpha
     0.05); the unadjusted p and verdict are reported as information
     (registration of 26 Oct 2026, FV_REGISTRATION.md section 10); a test
     that cannot be evaluated leaves the family, and the other is then
     judged at 0.05;
  descriptive accuracy per building and season (answered, matched events):
     bias, MAE and RMSE of delivered - predicted, the same normalised by the
     mean |delivered|, and the in-band share at 1 and 2 band widths, for F_b
     and, where it answers, the state-blind table;
  Enterprise 1 refusals, envelope refusals and H6: descriptive.
The functions take the registration folder as an argument so that
test_r17.py can exercise them on synthetic data.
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

SEASON = {"jan": "summer", "feb": "summer", "jun": "winter"}
COL = {"SBRC": ("sbrc_hvac_kw", "sbrc_t_zone", "hvac_mode", 3),
       "Ent1": ("ent1_hvac_kw", "ent1_t_zone", "hvac_mode_ent1", 1)}
BUILDING_COLS = ["sbrc_bldg_kw", "sbrc_hvac_kw", "sbrc_t_zone", "ent1_bldg_kw", "ent1_hvac_kw", "ent1_t_zone"]
MATCH_K = 0.1
MATCH_KW = {"SBRC": 0.25, "Ent1": 1.0}
NO_RESOURCE_KW = {"SBRC": 1.0, "Ent1": 3.265}       # fb_query SBRC_IDLE_FLOOR_KW, ENT1_FAN_FLOOR_KW
NOMINAL = 0.683
ALPHA = 0.05
TOL = 1e-9


def run_name(release, sid, period):
    import run_ch5
    return run_ch5.run_tag(release, "C1P", 1, "7", 2, False, period=period, fv_schedule=sid)


def load(out: Path, name: str) -> pd.DataFrame:
    p = out / f"{name}_results.csv"
    if not p.is_file():
        raise FileNotFoundError(f"{p.name} not found in {out}")
    return pd.read_csv(p).set_index("minute")


def state_at(df, j):
    P, Pe = df["sbrc_hvac_kw"], df["ent1_hvac_kw"]
    w = range(j - 29, j + 1)
    return dict(decision_minute=j, sbrc_zone_C=float(df.at[j, "sbrc_t_zone"]), sbrc_ref30_kw=float(P.loc[w].mean()),
                ent1_live_kw=float(Pe.at[j]), ent1_active_min_30=float((Pe.loc[w] > 3.265 + 0.05).sum()),
                weekend=bool(((j // 1440) + 6) % 7 >= 5))


def ent1_code(reason):
    return "".join(c for c, w in (("I", "idle"), ("W", "weekend"), ("D", "not sampled")) if w in reason)


def queries(surfs, season, ev, st):
    S, SB, PM = surfs
    D = float(ev["duration_min"])
    out = {}
    for key, s in (("fb", S), ("state_blind", SB), ("permissive", PM)):
        if ev["building"] == "SBRC":
            q = s.query_sbrc(season, ev["mode"], D, st["sbrc_zone_C"], ref_mean_hvac_kW=st["sbrc_ref30_kw"])
        else:
            q = s.query_ent1(season, st["ent1_live_kw"], st["ent1_active_min_30"], D, st["weekend"])
            q.code = q.code or ent1_code(q.reason)
        out[key] = dict(refused=bool(q.refused), reason=q.reason, code=q.code, dP_kw=q.dP_kW, band_kw=q.band_kW,
                        payback_r=q.payback_r, onset_min=q.onset_min, pool_n=int(q.pool_n))
    return out


def cluster_key(S, season, ev, st):
    """Events whose F_b answer comes from the same workbook rows."""
    if ev["building"] == "Ent1":
        return f"Ent1|{season}|{int(ev['duration_min'])}"
    c = S.core
    pool = c[(c.lever == "sbrc_mode") & (c.season == season) & (c["mode"] == ev["mode"])
             & ((c.zone_SBRC_C - st["sbrc_zone_C"]).abs() <= 0.5)]
    return f"SBRC|{season}|{int(ev['mode'])}|{int(ev['duration_min'])}|" + ",".join(map(str, sorted(pool.index)))


def same(a, b):
    for k in a:
        x, y = a[k], b.get(k)
        if isinstance(x, float) or isinstance(y, float):
            if x is None or y is None:
                if x is not y:
                    return False
            elif not (abs(float(x) - float(y)) <= TOL or (np.isnan(x) and np.isnan(y))):
                return False
        elif x != y:
            return False
    return True


def binom_p(k, n, p=NOMINAL):
    """P(X <= k) for X ~ Binomial(n, p): one-sided test that coverage is below nominal."""
    from scipy.stats import binom
    return float(binom.cdf(k, n, p))


def holm(ps: dict) -> dict:
    """Holm's step-down adjusted p-values for the family of tests given
    ({name: unadjusted p}); a test whose p is NaN is not part of the family."""
    fam = {k: v for k, v in ps.items() if v == v}
    order = sorted(fam, key=lambda k: fam[k])
    m, run, out = len(order), 0.0, {}
    for i, k in enumerate(order):
        run = max(run, min(1.0, (m - i) * fam[k]))
        out[k] = run
    return out


def accuracy(sub) -> dict:
    """Descriptive accuracy of F_b (and of the state-blind table where it
    answers) on answered events: error = delivered - predicted, kW."""
    n = int(len(sub))
    if not n:
        return dict(n=0)
    e = sub.fb_error_kw.astype(float)
    d = sub.delivered_kw.astype(float)
    scale = float(d.abs().mean())
    sb = sub[~sub.sb_refused.astype(bool)].sb_error_kw.astype(float)
    out = dict(n=n, bias_kw=float(e.mean()), mae_kw=float(e.abs().mean()), rmse_kw=float(np.sqrt((e ** 2).mean())),
               mean_abs_delivered_kw=scale,
               bias_rel=float(e.mean() / scale) if scale > 0 else float("nan"),
               mae_rel=float(e.abs().mean() / scale) if scale > 0 else float("nan"),
               rmse_rel=float(np.sqrt((e ** 2).mean()) / scale) if scale > 0 else float("nan"),
               in_band_1x=float((e.abs() <= sub.fb_band_kw.astype(float)).mean()),
               in_band_2x=float((e.abs() <= 2.0 * sub.fb_band_kw.astype(float)).mean()),
               state_blind_n=int(len(sb)),
               state_blind_bias_kw=float(sb.mean()) if len(sb) else float("nan"),
               state_blind_mae_kw=float(sb.abs().mean()) if len(sb) else float("nan"),
               state_blind_rmse_kw=float(np.sqrt((sb ** 2).mean())) if len(sb) else float("nan"))
    return out


def sign_p(k, n):
    """One-sided sign test: P(X >= k) for X ~ Binomial(n, 0.5)."""
    from scipy.stats import binomtest
    return float(binomtest(k, n, 0.5, alternative="greater").pvalue) if n else float("nan")


def coupling(df, b, sched, run):
    rows = []
    for bld, (pcol, _t, _m, _base) in COL.items():
        own = [e.start_minute for e in sched.events if e.building == bld]
        end = min(own) if own else int(df.index.max()) + 1
        d = (df[pcol] - b[pcol]).loc[df.index < end]
        rows.append(dict(run=run, building=bld, minutes=int(len(d)), own_events=len(own),
                         identical=bool((d == 0).all()), max_abs_kw=float(d.abs().max()) if len(d) else 0.0,
                         max_60min_mean_abs_kw=float(d.abs().rolling(60).mean().max()) if len(d) >= 60 else 0.0,
                         max_abs_60min_mean_kw=float(d.rolling(60).mean().abs().max()) if len(d) >= 60 else 0.0))
    return rows


def score(out: Path, release: str, reg_dir: Path, surfs):
    """(events DataFrame, coupling DataFrame, problems). Problems in steps 1
    and 2 mean the runs or the registration are not what was registered."""
    from fv_schedule import FvSchedule
    S = surfs[0]
    reg = json.loads((reg_dir / "fv_predictions.json").read_text())
    if reg["workbook_sha256"] != S.workbook_sha256:
        return None, None, ["the workbook is not the registered one"]
    by_sched = {}
    for e in reg["events"]:
        by_sched.setdefault(e["schedule"], []).append(e)
    base = {per: load(out, name) for per, name in reg["baseline_runs"].items()}
    problems, rows, coup = [], [], []
    for sid, evs in sorted(by_sched.items()):
        per = evs[0]["period"]
        season = SEASON[per]
        sched = FvSchedule.load(reg_dir / f"fv_schedule_{sid}.json")
        name = run_name(release, sid, per)
        meta_p = out / f"{name}_meta.json"
        if not meta_p.is_file() or json.loads(meta_p.read_text()).get("status") != "complete":
            problems.append(f"{name}: not complete")
            continue
        df = load(out, name)
        b = base[per]
        idx = df.index
        want = pd.DataFrame([sched.modes_for_row(int(t))[:2] for t in idx], index=idx, columns=["s", "e"])
        if not ((df["hvac_mode"] == want["s"]).all() and (df["hvac_mode_ent1"] == want["e"]).all()):
            problems.append(f"{name}: logged modes differ from the schedule")
        first = min(e.start_minute for e in sched.events)
        pre = idx[idx < first]
        for c in BUILDING_COLS:
            x, y = df.loc[pre, c], b.loc[pre, c]
            if not ((x == y) | (x.isna() & y.isna())).all():
                problems.append(f"{name}: {c} differs from the baseline before the first event")
                break
        coup += coupling(df, b, sched, name)
        for ev in evs:
            j = ev["start_minute"] - 1
            st_b = state_at(b, j)
            rq = queries(surfs, season, ev, st_b)
            if not (same(st_b, ev["baseline_state"]) and same(rq["fb"], ev["fb"])
                    and same(rq["state_blind"], ev["state_blind"])
                    and (ev["permissive"] is None or same(rq["permissive"], ev["permissive"]))):
                problems.append(f"{ev['event']}: registered prediction not reproduced")
            st = state_at(df, j)
            q = queries(surfs, season, ev, st)
            pcol, tcol, _, _ = COL[ev["building"]]
            S0, D = ev["start_minute"], ev["duration_min"]
            dP = (df[pcol] - b[pcol])
            delivered = float(dP.loc[range(S0, S0 + D)].mean())
            mism = float(dP.loc[range(S0 - 60, S0)].abs().mean())
            dT = float(df.at[j, tcol] - b.at[j, tcol])
            matched = abs(dT) <= MATCH_K and mism <= MATCH_KW[ev["building"]]
            other = [e for e in sched.events if e.building != ev["building"] and e.start_minute < S0]
            f = q["fb"]
            sbq = q["state_blind"]
            err = (delivered - f["dP_kw"]) if not f["refused"] else np.nan
            end = min(S0 + D + 240, int(df.index.max()) + 1)
            rows.append(dict(event=ev["event"], schedule=sid, period=per, season=season, building=ev["building"],
                             mode=ev["mode"], start=ev["start"], start_minute=S0, duration_min=D,
                             purpose=ev["purpose"], matched=matched, after_other=bool(other),
                             state_as_registered=same(st, ev["baseline_state"]),
                             cluster=cluster_key(S, season, ev, st),
                             pre_mismatch_kw=mism, dT_at_decision_K=dT, delivered_kw=delivered,
                             delivered_first10_kw=float(dP.loc[range(S0, S0 + min(D, 10))].mean()),
                             delivered_first30_kw=float(dP.loc[range(S0, S0 + min(D, 30))].mean()),
                             baseline_mean_kw=float(b[pcol].loc[range(S0, S0 + D)].mean()),
                             rebound_kwh_240=float(dP.loc[range(S0 + D, end)].sum() / 60.0),
                             fb_refused=f["refused"], fb_code=f["code"], fb_pred_kw=f["dP_kw"],
                             fb_band_kw=f["band_kw"], fb_payback_r=f["payback_r"], fb_error_kw=err,
                             fb_in_band=(abs(err) <= f["band_kw"]) if not f["refused"] else None,
                             registered_pred_kw=ev["fb"]["dP_kw"],
                             sb_pred_kw=sbq["dP_kw"], sb_refused=sbq["refused"],
                             sb_error_kw=(delivered - sbq["dP_kw"]) if not sbq["refused"] else np.nan,
                             perm_pred_kw=q["permissive"]["dP_kw"] if f["refused"] else np.nan,
                             **{f"state_{k}": v for k, v in st.items()}))
    return pd.DataFrame(rows), pd.DataFrame(coup), problems


def coverage(sub, label):
    n = int(len(sub))
    k = int(sub.fb_in_band.astype(bool).sum()) if n else 0
    p = binom_p(k, n) if n else float("nan")
    verdict = ("PASS" if p >= ALPHA else "FAIL") if n else "NOT EVALUABLE"
    first = sub.sort_values("start_minute").groupby("cluster").head(1) if n else sub
    nc, kc = int(len(first)), int(first.fb_in_band.astype(bool).sum()) if n else 0
    pc = binom_p(kc, nc) if nc else float("nan")
    robust = (pc >= ALPHA) if nc else None
    med_err = float(sub.fb_error_kw.median()) if n else float("nan")
    med_band = float(sub.fb_band_kw.median()) if n else float("nan")
    print(f"  {label}: {k}/{n} in band; P(X <= {k} | 68.3 %) = {p:.3f} -> {verdict}; one event per cluster: "
          f"{kc}/{nc} in band, p = {pc:.3f} ({'same verdict' if robust == (verdict == 'PASS') else 'NOT ROBUST to clustering'}); "
          f"median error {med_err:+.2f} kW, median band {med_band:.2f} kW")
    return dict(n=n, in_band=k, p_below_nominal=p, verdict=verdict, clusters=nc, clusters_in_band=kc,
                p_clusters=pc, cluster_verdict=("PASS" if robust else "FAIL") if nc else "NOT EVALUABLE",
                median_error_kw=med_err, median_band_kw=med_band)


def verdicts(ev: pd.DataFrame, coup: pd.DataFrame) -> dict:
    from scipy.stats import wilcoxon
    out = {}
    print("Coupling between the twins (each building before its own first event):")
    for r in coup.itertuples():
        print(f"  {r.run} {r.building}: {r.minutes} min, identical {r.identical}, largest |dP| {r.max_abs_kw:.3f} kW, "
              f"largest 60-min mean |dP| {r.max_60min_mean_abs_kw:.3f} kW, largest |60-min mean dP| "
              f"{r.max_abs_60min_mean_kw:.3f} kW")
    material = coup[coup.max_60min_mean_abs_kw > coup.building.map(MATCH_KW)]
    out["coupling"] = coup.to_dict("records")
    out["coupling_material"] = material[["run", "building"]].to_dict("records")
    print(f"  coupling above the matched thresholds in {len(material)} run-building pairs")
    ans = ev[(~ev.fb_refused) & ev.matched]
    print("Registered verdicts (FV_REGISTRATION.md section 5):")
    out["H1_sbrc_summer"] = coverage(ans[(ans.building == "SBRC") & (ans.season == "summer")], "H1 SBRC summer")
    out["H1_sensitivity_no_after_other"] = coverage(
        ans[(ans.building == "SBRC") & (ans.season == "summer") & ~ans.after_other],
        "   H1 without events after an Enterprise 1 event (sensitivity)")
    out["H2_sbrc_winter"] = coverage(ans[(ans.building == "SBRC") & (ans.season == "winter")], "H2 SBRC winter")
    w = ans[(ans.building == "SBRC") & (ans.season == "winter")]
    if len(w):                                # W1 and W3 share their weekdays: one event per calendar day
        wd = w.assign(day_=(w.start_minute // 1440).astype(int)).sort_values("start_minute").groupby("day_").head(1)
        r = coverage(wd.drop(columns="day_"), "   H2 one event per calendar day, W1 and W3 together (robustness)")
        out["H2_day_robustness"] = r
        same_v = (r["verdict"] == out["H2_sbrc_winter"]["verdict"])
        out["H2_sbrc_winter"]["day_verdict"] = r["verdict"]
        print(f"     H2 event-level {out['H2_sbrc_winter']['verdict']}, one event per day {r['verdict']}: "
              + ("same verdict" if same_v else "NOT ROBUST to shared days"))
    if "schedule" in ans:
        for sid in sorted(w.schedule.unique()):
            out[f"H2_{sid}_info"] = coverage(w[w.schedule == sid], f"   H2 {sid} only (information)")
    hard = ans[ans.fb_pred_kw.abs() > ans.fb_band_kw]   # events where a zero response would be out of band
    out["H1_sensitivity_no_zero_in_band"] = coverage(
        hard[(hard.building == "SBRC") & (hard.season == "summer")],
        "   H1 without events where no response would be in band (sensitivity)")
    out["H2_sensitivity_no_zero_in_band"] = coverage(
        hard[(hard.building == "SBRC") & (hard.season == "winter")],
        "   H2 without events where no response would be in band (sensitivity)")
    out["H3_ent1"] = coverage(ans[ans.building == "Ent1"], "H3 Enterprise 1 (both seasons)")
    for s in ("summer", "winter"):
        out[f"H3_ent1_{s}_info"] = coverage(ans[(ans.building == "Ent1") & (ans.season == s)],
                                            f"   Enterprise 1 {s} (information)")
    pair = ans[~ans.sb_refused]
    d = pair.sb_error_kw.abs() - pair.fb_error_kw.abs()
    nz = d[d.abs() > TOL]
    k4, n4 = int((nz > 0).sum()), int(len(nz))
    p4 = sign_p(k4, n4)
    v4 = ("PASS" if p4 < ALPHA else "NOT SHOWN") if n4 else "NOT EVALUABLE"
    print(f"  H4 state conditioning: {len(pair)} paired events, {len(pair) - n4} ties; F_b closer in {k4} of {n4}; "
          f"one-sided sign test p = {p4:.4f} -> {v4} (unadjusted)")
    out["H4_state_conditioning"] = dict(n_pairs=int(len(pair)), ties=int(len(pair) - n4), fb_closer=k4, n=n4,
                                        p=p4, verdict=v4)
    for b in ("SBRC", "Ent1"):
        pb = pair[pair.building == b]
        db = pb.sb_error_kw.abs() - pb.fb_error_kw.abs()
        db = db[db.abs() > TOL]
        pw = float(wilcoxon(db, alternative="greater").pvalue) if len(db) >= 2 else float("nan")
        print(f"     {b}: F_b closer in {int((db > 0).sum())} of {len(db)} non-tied pairs; median |error| F_b "
              f"{pb.fb_error_kw.abs().median():.2f} kW, state-blind {pb.sb_error_kw.abs().median():.2f} kW; "
              f"Wilcoxon p = {pw:.4f} (information)")
        out[f"H4_{b}_info"] = dict(n=int(len(db)), fb_closer=int((db > 0).sum()), wilcoxon_p=pw)
    is_nr = ev.fb_refused & (((ev.building == "SBRC") & (ev.fb_code == "idle"))
                             | ((ev.building == "Ent1") & ev.fb_code.astype(str).str.contains("I")))
    si = ev[is_nr & (ev.building == "SBRC") & ev.matched]
    e0, e1 = si.delivered_kw.abs(), (si.delivered_kw - si.perm_pred_kw).abs()
    keep = (e0 - e1).abs() > TOL
    k5, n5 = int((e0[keep] < e1[keep]).sum()), int(keep.sum())
    p5 = sign_p(k5, n5)
    v5 = ("PASS" if p5 < ALPHA else "NOT SHOWN") if n5 else "NOT EVALUABLE"
    below = int((si.delivered_kw.abs() < NO_RESOURCE_KW["SBRC"]).sum())
    print(f"  H5 SBRC idle refusals: {len(si)} matched, {len(si) - n5} ties; no response the better prediction in "
          f"{k5} of {n5}; one-sided sign test p = {p5:.4f} -> {v5} (unadjusted); |delivered| below 1.0 kW in {below} of {len(si)}")
    out["H5_sbrc_idle"] = dict(n=n5, ties=int(len(si) - n5), refusal_better=k5, p=p5, verdict=v5, below_floor=below)
    adj = holm({"H4_state_conditioning": p4, "H5_sbrc_idle": p5})
    for key in ("H4_state_conditioning", "H5_sbrc_idle"):
        o = out[key]
        o["verdict_unadjusted"] = o["verdict"]
        o["p_holm"] = adj.get(key, float("nan"))
        if key in adj:
            o["verdict"] = "PASS" if adj[key] < ALPHA else "NOT SHOWN"
    print(f"  H4 and H5, Holm step-down over the two (the registered verdicts): H4 p_holm = "
          f"{out['H4_state_conditioning']['p_holm']:.4f} -> {out['H4_state_conditioning']['verdict']}; "
          f"H5 p_holm = {out['H5_sbrc_idle']['p_holm']:.4f} -> {out['H5_sbrc_idle']['verdict']}")
    ei = ev[is_nr & (ev.building == "Ent1")]
    out["ent1_refusals_descriptive"] = ei[["event", "fb_code", "matched", "state_ent1_live_kw",
                                           "state_ent1_active_min_30", "delivered_kw", "perm_pred_kw"]].to_dict("records")
    print(f"  Enterprise 1 idle and activity-screen refusals (descriptive): {len(ei)} events")
    env = ev[ev.fb_refused & ~is_nr]
    out["envelope_refusals"] = env[["event", "building", "fb_code", "matched", "delivered_kw", "perm_pred_kw",
                                    "sb_pred_kw"]].to_dict("records")
    print(f"  Envelope refusals (pool, duration, weekend; descriptive): {len(env)} events")
    h6 = ans[ans.duration_min == 60]
    if len(h6):
        r10 = (h6.delivered_first10_kw / h6.fb_pred_kw).median()
        r30 = (h6.delivered_first30_kw / h6.fb_pred_kw).median()
        print(f"  H6 (descriptive) 60-minute events: median delivered/predicted over the first 10 min {r10:.2f}, "
              f"first 30 min {r30:.2f}, whole hour {(h6.delivered_kw / h6.fb_pred_kw).median():.2f}")
        out["H6_first_minutes"] = dict(n=int(len(h6)), median_ratio_10=float(r10), median_ratio_30=float(r30))
    print("  Accuracy (descriptive; answered, matched events; error = delivered - predicted):")
    for b in ("SBRC", "Ent1"):
        for s in ("summer", "winter"):
            a = accuracy(ans[(ans.building == b) & (ans.season == s)])
            out[f"accuracy_{b}_{s}"] = a
            if a["n"]:
                print(f"     {b} {s}: n {a['n']}; bias {a['bias_kw']:+.2f} kW, MAE {a['mae_kw']:.2f} kW, RMSE "
                      f"{a['rmse_kw']:.2f} kW (relative to mean |delivered| {a['mean_abs_delivered_kw']:.2f} kW: "
                      f"{a['bias_rel']:+.2f}, {a['mae_rel']:.2f}, {a['rmse_rel']:.2f}); in band at 1x "
                      f"{a['in_band_1x']:.2f}, at 2x {a['in_band_2x']:.2f}; state-blind (n {a['state_blind_n']}) "
                      f"MAE {a['state_blind_mae_kw']:.2f} kW")
    out["unmatched_events"] = ev[~ev.matched].event.tolist()
    out["state_not_as_registered"] = ev[~ev.state_as_registered].event.tolist()
    print(f"  Unmatched events (scored separately, not in H1 to H5): {len(out['unmatched_events'])}; events whose "
          f"decision-minute state differs from the registered one: {len(out['state_not_as_registered'])}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", nargs="?", default=None)
    ap.add_argument("--release", default="CH5-R17")
    a = ap.parse_args()
    m = ch5_guard.require(__file__, inputs=("Fb_Lookup_Table_v4.xlsx",))
    out = Path(a.results_dir) if a.results_dir else HERE / "OpenDSS_CSV_Exports" / "results"
    from fb_query import FbSurface
    from fb_variants import StateBlindSurface, PermissiveSurface
    S = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", m))
    ev, coup, problems = score(out, a.release, HERE, (S, StateBlindSurface(S), PermissiveSurface(S)))
    if problems:
        print("FV: STOP - the runs are not what was registered; nothing is scored:")
        for p in problems:
            print("   " + p)
        return 1
    ev.to_csv(out / "fv_events.csv", index=False)
    coup.to_csv(out / "fv_coupling.csv", index=False)
    summary = verdicts(ev, coup)
    (out / "fv_summary.json").write_text(json.dumps(summary, indent=1, default=float) + "\n")
    print(f"FV: {len(ev)} events scored; fv_events.csv, fv_coupling.csv and fv_summary.json written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

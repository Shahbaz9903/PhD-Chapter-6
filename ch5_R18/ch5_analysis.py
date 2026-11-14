"""ch5_analysis.py - campaign analysis library (release R12).

Implements, word for word, the definitions of EXPECTATIONS_REGISTER.md
("Common definitions" and the Score lines of E1-E8) and the interpretation
notes of SCORING_NOTES.md (N1-N13, registered before any campaign score
was computed; R13 revision after an independent review). Every function names the definition it implements.
No simulation code is imported: this module only reads result files.

Units: bus voltages in the results are per unit on a 250 V line-to-neutral
base (PU_BASE_V); powers in kW, one row per logged minute.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

PU_BASE_V = 250.0
STAT_LO_V, STAT_HI_V = 216.0, 253.0          # statutory limits (register)
ACT_LO_V, ACT_HI_V = 222.0, 248.0            # supervisory action thresholds
ACC_MIN_V = 0.1                              # |dV_pred| >= 0.1 V (register)
COMFORT_LO_C, COMFORT_HI_C = 21.0, 26.0      # assessment band (specification)
OCC_START_H, OCC_END_H = 8, 18               # as vr_c2 / vr_c3 _occupied()
SBRC_BASE, ENT1_BASE = 3, 1                  # baseline HVAC modes
BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
UNITS = ["sbrc", "mikecodd", "scispace", "iaccel", "aiim", "central", "ent1"]
WEEKS = {1: (1440, 11520), 2: (11520, 21600)}   # register "Week"; week 2 = replication
WEEK_MINUTES = 10080
DEFAULT_SEED = 42

RESULT_COLS = (["minute", "state", "hvac_mode", "hvac_mode_ent1", "sbrc_t_zone", "ent1_t_zone",
                "ev_uncontrolled_kw", "ev_actual_kw", "resp_dr_kw", "pv_curtail_kw", "inv_q_kvar",
                "losses_kw", "grid_kw"] + [f"v_{b}" for b in BUSES] + [f"bess_{u}_kw" for u in UNITS])
LOG_COLS = (["minute", "kind", "state"] + [f"bess_{u}_bg_kw" for u in UNITS]
            + [f"bess_{u}_clip_kw" for u in UNITS]
            + [f"dv_pred_{b}" for b in BUSES] + [f"dv_meas_{b}" for b in BUSES])
ZONE_COLS = ["sbrc_t_zone", "ent1_t_zone"]


# ----------------------------------------------------------------- loading
def load_frames(out: Path, name: str):
    """Engine results and side log of one run, only the columns used here."""
    df = pd.read_csv(out / f"{name}_results.csv", usecols=lambda c: c in RESULT_COLS)
    lg_cols = set(pd.read_csv(out / f"{name}_ch5log.csv", nrows=0).columns)
    want = [c for c in LOG_COLS if c in lg_cols] + (["rls_theta"] if "rls_theta" in lg_cols else [])
    lg = pd.read_csv(out / f"{name}_ch5log.csv", usecols=want)
    return df, lg


def in_week(frame: pd.DataFrame, week: int) -> pd.DataFrame:
    lo, hi = WEEKS[week]
    return frame[(frame["minute"] >= lo) & (frame["minute"] < hi)]


# ------------------------------------------------------- register definitions
def statutory_blocks(df: pd.DataFrame) -> Dict[str, int]:
    """Register 'Statutory block': a 10-minute block in which the 10-minute mean
    of any of the nine bus voltages is below 216 V (undervoltage block) or above
    253 V (overvoltage block). Blocks are clock-aligned (minute // 10); week
    boundaries are multiples of 10, so every block lies inside one week. N2: a
    block counts once in 'stat' even if it were both UV and OV."""
    v = df[[f"v_{b}" for b in BUSES]] * PU_BASE_V
    g = v.groupby((df["minute"] // 10).to_numpy())
    means, sizes = g.mean(), g.size()
    uv = (means < STAT_LO_V).any(axis=1)
    ov = (means > STAT_HI_V).any(axis=1)
    return {"uv_blocks": int(uv.sum()), "ov_blocks": int(ov.sum()), "stat_blocks": int((uv | ov).sum()),
            "incomplete_blocks": int((sizes != 10).sum())}


def engaged_minutes(df: pd.DataFrame) -> Dict[str, int]:
    """Register 'Engaged minutes': logged minutes whose engine state is
    OVERVOLTAGE or UNDERVOLTAGE."""
    uv = int((df["state"] == "UNDERVOLTAGE").sum())
    ov = int((df["state"] == "OVERVOLTAGE").sum())
    return {"uv_min": uv, "ov_min": ov, "engaged_min": uv + ov}


def supervisory_throughput(df: pd.DataFrame, lg: pd.DataFrame) -> float:
    """Register 'Supervisory battery throughput': sum over logged minutes and the
    seven batteries of |P_j - P_bg,j| / 60, in kWh."""
    j = df[["minute"] + [f"bess_{u}_kw" for u in UNITS]].merge(
        lg[["minute"] + [f"bess_{u}_bg_kw" for u in UNITS]], on="minute", how="inner")
    if len(j) != len(df):
        raise ValueError(f"side log does not cover every logged minute ({len(j)} of {len(df)})")
    return float(sum((j[f"bess_{u}_kw"] - j[f"bess_{u}_bg_kw"]).abs().sum() for u in UNITS) / 60.0)


def throughput_parts(df: pd.DataFrame, lg: pd.DataFrame) -> Dict[str, float]:
    """N13 (descriptive): the register's throughput sum |P - P_bg| / 60 split
    exactly into energy ADDED to the schedule (same sign, |P| > |P_bg|; or the
    whole |P| when the signs differ) and schedule energy CANCELLED (same sign,
    |P| < |P_bg|; or the whole |P_bg| when the signs differ), so that
    throughput = added + cancelled. 'of which SoC clip' is the energy the
    adapter's SoC clip removed (side log clip_kw; P = pre-clip command - clip),
    which a controller that never dispatches beyond the schedule still shows."""
    j = df[["minute"] + [f"bess_{u}_kw" for u in UNITS]].merge(
        lg[["minute"] + [c for c in lg.columns if c.startswith("bess_")]], on="minute", how="inner")
    P = np.stack([j[f"bess_{u}_kw"].to_numpy() for u in UNITS])
    B = np.stack([j[f"bess_{u}_bg_kw"].to_numpy() for u in UNITS])
    same = np.sign(P) == np.sign(B)
    added = np.where(same, np.maximum(0.0, np.abs(P) - np.abs(B)), np.abs(P))
    cancelled = np.where(same, np.maximum(0.0, np.abs(B) - np.abs(P)), np.abs(B))
    clip = sum(j[f"bess_{u}_clip_kw"].abs().sum() for u in UNITS if f"bess_{u}_clip_kw" in j) / 60.0
    return {"added_kwh": float(added.sum() / 60.0), "cancelled_kwh": float(cancelled.sum() / 60.0),
            "clip_kwh": float(clip)}


def dispatch_error(lg: pd.DataFrame):
    """Register 'Dispatch-accuracy error': median over logged minutes and buses
    with |dV_pred| >= 0.1 V of |dV_meas - dV_pred| / |dV_pred| (Gate 3 G3.4).
    N8: dV columns are per unit on 250 V; pairs with a missing measurement are
    dropped and counted. Returns (error or nan, samples used, pairs dropped)."""
    p, q = [], []
    for b in BUSES:
        pc, qc = f"dv_pred_{b}", f"dv_meas_{b}"
        if pc not in lg.columns or qc not in lg.columns:
            continue
        sel = lg[pc].abs() * PU_BASE_V >= ACC_MIN_V
        p.append(lg.loc[sel, pc].to_numpy()); q.append(lg.loc[sel, qc].to_numpy())
    if not p:
        return float("nan"), 0, 0
    p, q = np.concatenate(p), np.concatenate(q)
    ok = np.isfinite(p) & np.isfinite(q)
    if not ok.any():
        return float("nan"), 0, int((~ok).sum())
    return float(np.median(np.abs(q[ok] - p[ok]) / np.abs(p[ok]))), int(ok.sum()), int((~ok).sum())


def engagement_minutes(df_all: pd.DataFrame, col: str, base: int) -> np.ndarray:
    """E5 / N7: minutes t at which a building leaves its baseline mode
    (mode[t-1] == base and mode[t] != base), over the WHOLE logged run, for
    consecutive logged minutes only. Each engagement belongs to the week that
    contains t. At minute 1440 the previous minute is unlogged spin-up, so a
    mode already away from baseline there is not counted as a new engagement."""
    m, mins = df_all[col].to_numpy(), df_all["minute"].to_numpy()
    if len(m) < 2:
        return np.array([], dtype=int)
    idx = np.where((m[:-1] == base) & (m[1:] != base) & (np.diff(mins) == 1))[0] + 1
    return mins[idx]


def count_in_week(minutes: np.ndarray, week: int) -> int:
    lo, hi = WEEKS[week]
    return int(np.sum((minutes >= lo) & (minutes < hi)))


# ----------------------------------------------------- descriptive KPIs (N10)
def comfort(df: pd.DataFrame, col: str):
    """Occupied minutes (08:00-18:00, every day, as the controllers' own
    _occupied()) with zone temperature outside 21-26 C, and the
    degree-hours outside that band."""
    h = (df["minute"] % 1440) // 60
    t = df.loc[(h >= OCC_START_H) & (h < OCC_END_H), col]
    excess = (t - COMFORT_HI_C).clip(lower=0) + (COMFORT_LO_C - t).clip(lower=0)
    return int((excess > 0).sum()), float(excess.sum() / 60.0)


def week_kpis(df_all: pd.DataFrame, lg_all: pd.DataFrame, week: int) -> dict:
    df, lg = in_week(df_all, week), in_week(lg_all, week)
    v = df[[f"v_{b}" for b in BUSES]] * PU_BASE_V
    k = {"rows": int(len(df))}
    k.update(statutory_blocks(df))
    k.update(engaged_minutes(df))
    k["vmin_V"] = float(v.min().min())
    k["vmax_V"] = float(v.max().max())
    k["min_below_222V"] = int((v.min(axis=1) < ACT_LO_V).sum())
    k["min_above_248V"] = int((v.max(axis=1) > ACT_HI_V).sum())
    k["throughput_kwh"] = supervisory_throughput(df, lg)
    k.update(throughput_parts(df, lg))
    k["bess_gross_kwh"] = float(sum(df[f"bess_{u}_kw"].abs().sum() for u in UNITS) / 60.0)
    k["ev_curtailed_kwh"] = float((df["ev_uncontrolled_kw"] - df["ev_actual_kw"]).clip(lower=0).sum() / 60.0)
    k["dr_kwh"] = float(df["resp_dr_kw"].abs().sum() / 60.0)
    k["pv_curtailed_kwh"] = float(df["pv_curtail_kw"].clip(lower=0).sum() / 60.0)
    k["inverter_q_kvarh"] = float(df["inv_q_kvar"].abs().sum() / 60.0)
    k["losses_kwh"] = float(df["losses_kw"].sum() / 60.0)
    k["grid_import_peak_kw"] = float(df["grid_kw"].max())
    k["sbrc_engagements"] = count_in_week(engagement_minutes(df_all, "hvac_mode", SBRC_BASE), week)
    k["ent1_engagements"] = count_in_week(engagement_minutes(df_all, "hvac_mode_ent1", ENT1_BASE), week)
    k["sbrc_off_base_min"] = int((df["hvac_mode"] != SBRC_BASE).sum())
    k["ent1_off_base_min"] = int((df["hvac_mode_ent1"] != ENT1_BASE).sum())
    k["sbrc_discomfort_min"], k["sbrc_discomfort_Kh"] = comfort(df, "sbrc_t_zone")
    k["ent1_discomfort_min"], k["ent1_discomfort_Kh"] = comfort(df, "ent1_t_zone")
    err, n, dropped = dispatch_error(lg)
    k["dispatch_error"], k["dispatch_n"], k["dispatch_dropped"] = err, n, dropped
    if "rls_theta" in lg.columns:
        th = lg["rls_theta"].to_numpy(dtype=float)
        k["rls_theta_min"], k["rls_theta_max"] = float(np.nanmin(th)), float(np.nanmax(th))
    return k


# ------------------------------------------------------- twin health (N12)
TWIN_FREEZE_MIN = 10          # healthy runs: zone temperature changes every minute (113 of 113 runs)
INVALID_DIR = "quarantine_frozen"


def twin_freeze(df: pd.DataFrame) -> dict:
    """N12: g2b_engine silently reuses a building twin's last outputs when the
    twin fails, so a failed twin shows as a zone temperature that stops
    changing; and when the Enterprise 1 twin fails to start, the engine runs
    the building as a plain load and logs its zone temperature as NaN. Returns,
    per building, the longest run of identical consecutive zone-temperature
    values (minutes) and the number of NaN values, and 'frozen_from': the
    first minute of the first constant run lasting >= TWIN_FREEZE_MIN minutes
    or of the first NaN value (None if healthy)."""
    res, starts = {}, []
    mins = df["minute"].to_numpy()
    for b, col in (("sbrc", "sbrc_t_zone"), ("ent1", "ent1_t_zone")):
        v = df[col].to_numpy(dtype=float)
        nan = np.isnan(v)
        res[f"{b}_nan_min"] = int(nan.sum())
        if nan.any():
            starts.append(int(mins[np.flatnonzero(nan)[0]]))
        change = np.flatnonzero(np.diff(v) != 0)
        s = np.concatenate(([0], change + 1))
        e = np.concatenate((change, [len(v) - 1]))
        lengths = e - s + 1
        res[f"{b}_longest_constant_min"] = int(lengths.max()) if len(v) else 0
        bad = np.flatnonzero(lengths >= TWIN_FREEZE_MIN)
        if len(bad):
            starts.append(int(mins[s[bad[0]]]))
    res["frozen_from"] = min(starts) if starts else None
    return res


def data_complete(df: pd.DataFrame, lg: pd.DataFrame, controller: str) -> List[str]:
    """N9: the files themselves, not only the metadata, must (1) hold every
    logged minute 1440-21599 once and in order, in both files; (2) contain no
    missing value in any engine-results column used here (zone temperatures
    are judged by the twin rule, N12) or in the schedule columns; (3) carry all
    nine buses' predicted and measured voltage-change columns; (4) be one run:
    the side log's controller is the planned one and its state equals the
    engine's state at every minute."""
    want = np.arange(WEEKS[1][0], WEEKS[2][1])
    bad = []
    for label, f in (("engine results", df), ("side log", lg)):
        m = f["minute"].to_numpy()
        if len(m) != len(want) or not np.array_equal(m, want):
            bad.append(f"{label} hold {len(m)} rows, not minutes 1440-21599 once and in order")
    if bad:
        return bad
    cols = [c for c in RESULT_COLS if c not in ZONE_COLS]
    missing = [c for c in cols if c not in df.columns]
    nan = [c for c in cols if c in df.columns and df[c].isna().any()]
    if missing:
        bad.append(f"engine results lack {missing[:4]}")
    if nan:
        bad.append(f"missing values in engine results {nan[:4]}")
    need = [f"bess_{u}_bg_kw" for u in UNITS] + [f"dv_pred_{b}" for b in BUSES] + [f"dv_meas_{b}" for b in BUSES] \
        + ["kind", "state"]
    lack = [c for c in need if c not in lg.columns]
    if lack:
        bad.append(f"side log lacks {lack[:4]}")
        return bad
    nan_bg = [c for c in need[:len(UNITS)] if lg[c].isna().any()]
    if nan_bg:
        bad.append(f"missing values in side log {nan_bg[:4]}")
    kinds = sorted(set(lg["kind"].astype(str)))
    if kinds != [controller]:
        bad.append(f"side log is of controller {kinds}, not {controller}")
    elif not np.array_equal(lg["state"].astype(str).to_numpy(), df["state"].astype(str).to_numpy()):
        bad.append("side log state differs from engine state (files from different runs?)")
    return bad


# ---------------------------------------------------------- integrity (N9)
def integrity(meta: dict, plan_entry: dict, campaign: dict, name: Optional[str] = None) -> List[str]:
    """Reasons a run may not be scored (empty list = scorable). N9: the
    metadata must match the campaign release AND the plan entry it is scored
    as (name, controller, source, PV, EV seed, replicate, features on, no
    probing)."""
    bad = []
    if name is not None and meta.get("run") != name:
        bad.append(f"metadata names run {meta.get('run')}, not {name}")
    if str(meta.get("source_MVA")) != str(plan_entry["source"]):
        bad.append(f"source {meta.get('source_MVA')} not {plan_entry['source']}")
    try:
        pv_ok = float(meta.get("pv_scale")) == float(plan_entry["pv"])
    except (TypeError, ValueError):
        pv_ok = False
    if not pv_ok:
        bad.append(f"PV scale {meta.get('pv_scale')} not {plan_entry['pv']}")
    if meta.get("features") != "on":
        bad.append(f"features {meta.get('features')}, not on")
    if meta.get("probe"):
        bad.append("a probing run")
    if int(meta.get("replicate") or 0) != int(plan_entry.get("replicate", 1)):
        bad.append(f"replicate {meta.get('replicate')} not {plan_entry.get('replicate', 1)}")
    if "ev_seed" not in meta:
        bad.append("EV seed not recorded")
    if meta.get("status") != "complete":
        bad.append(f"status {meta.get('status')}")
    if meta.get("release") != campaign["release"]:
        bad.append(f"made by {meta.get('release')}, campaign release is {campaign['release']}")
    if meta.get("code_sha256") != campaign["code_sha256"]:
        bad.append("code fingerprints differ from the campaign release")
    if meta.get("weeks") != 2 or meta.get("rows") != 2 * WEEK_MINUTES:
        bad.append(f"weeks {meta.get('weeks')}, rows {meta.get('rows')}")
    hf = meta.get("horizon_fixes") or {}
    if hf.get("resp_jitter_reference_minutes") != 525600 or hf.get("fmu_declared_stop_days") != 15:
        bad.append("horizon fixes missing or different")
    elif str(meta.get("ev_seed")) != str(plan_entry.get("ev_seed", DEFAULT_SEED)):
        bad.append(f"EV seed {meta.get('ev_seed')} not {plan_entry.get('ev_seed', DEFAULT_SEED)}")
    if meta.get("controller") != plan_entry["controller"]:
        bad.append(f"controller {meta.get('controller')}")
    if plan_entry["controller"].startswith("C3"):
        cell = f"src{plan_entry['source']}_pv{plan_entry['pv']:g}"
        km = meta.get("k_matrix") or {}
        if km.get("sha256") != campaign["k_matrices"].get(cell):
            bad.append(f"matrix for {cell} not the registered one")
    return bad


# ------------------------------------------------------------- run table
@dataclass
class RunTable:
    """KPIs of every campaign run, keyed (controller, source, pv, seed, rep)."""
    rows: Dict[tuple, dict] = field(default_factory=dict)        # key -> {"name", "block", "bad", 1: kpis, 2: kpis}

    def get(self, ctl, src, pv, week, seed=DEFAULT_SEED, rep=1) -> Optional[dict]:
        r = self.rows.get((ctl, str(src), float(pv), int(seed), int(rep)))
        if r is None or r["bad"] or week not in r:
            return None
        return r[week]

    def why_missing(self, ctl, src, pv, seed=DEFAULT_SEED, rep=1) -> str:
        r = self.rows.get((ctl, str(src), float(pv), int(seed), int(rep)))
        if r is None:
            return "run not found"
        return "; ".join(r["bad"]) if r["bad"] else "no data"


def build_table(out: Path, plan: List[dict], campaign: dict, name_of, progress=print,
                rerun_status: Optional[Dict[str, tuple]] = None) -> RunTable:
    """rerun_status: {run name: (passed, detail)} from rerun_check.evaluate for
    runs whose failed copy was set aside (N12); such a run is scored only if
    its rerun passed."""
    t = RunTable()
    rerun_status = rerun_status or {}
    for i, r in enumerate(plan, 1):
        name = name_of(r)
        key = (r["controller"], str(r["source"]), float(r["pv"]), int(r.get("ev_seed", DEFAULT_SEED)),
               int(r.get("replicate", 1)))
        row = {"name": name, "block": r["block"], "bad": []}
        mp = out / f"{name}_meta.json"
        if not mp.is_file():
            row["bad"] = ["not run"]
        else:
            try:
                row["bad"] = integrity(json.loads(mp.read_text()), r, campaign, name)
                if name in rerun_status and not rerun_status[name][0]:
                    row["bad"].append(f"rerun check failed: {rerun_status[name][1]}")
                if not row["bad"]:
                    df, lg = load_frames(out, name)
                    row["bad"] = data_complete(df, lg, r["controller"])
                    if not row["bad"]:
                        tw = twin_freeze(df)
                        if tw["frozen_from"] is not None:
                            row["bad"] = [f"building twins frozen or missing from minute {tw['frozen_from']} (N12)"]
                        else:
                            for w in WEEKS:
                                row[w] = week_kpis(df, lg, w)
            except Exception as e:              # unreadable or malformed files: reported, never scored
                row = {"name": name, "block": r["block"], "bad": [f"files could not be read or scored: {e}"]}
        t.rows[key] = row
        if progress:
            progress(f"  [{i:2d}/{len(plan)}] {name}: " + ("ok" if not row["bad"] else "NOT SCORED - " + "; ".join(row["bad"])))
    return t


# ------------------------------------------------------- expectation scoring
def verdict(components: List[dict]) -> str:
    """N5: MET if every component is evaluable and satisfied; NOT MET if any
    evaluable component fails; NOT FULLY EVALUABLE if none fails but at least
    one is not evaluable; NOT EVALUABLE if no component is evaluable."""
    st = [c["status"] for c in components]
    if not st or all(s == "n/e" for s in st):
        return "NOT EVALUABLE"
    if "fail" in st:
        return "NOT MET"
    if "n/e" in st:
        return "NOT FULLY EVALUABLE"
    return "MET"


def comp(label, status, detail):
    return {"label": label, "status": status, "detail": detail}


def score_e1(T: RunTable, w: int):
    out = []
    for pv in (1, 3, 6, 9):
        a, b = T.get("C0", "7", pv, w), T.get("C1", "7", pv, w)
        if a is None or b is None:
            out.append(comp(f"PV x{pv}", "n/e", "missing: " + (T.why_missing("C0", "7", pv) if a is None
                                                               else T.why_missing("C1", "7", pv))))
        elif a["uv_blocks"] == 0:
            out.append(comp(f"PV x{pv}", "n/e", "C0 has no statutory undervoltage block (register: not evaluable)"))
        else:
            r = (a["uv_blocks"] - b["uv_blocks"]) / a["uv_blocks"]
            out.append(comp(f"PV x{pv}", "pass" if r >= 0.90 else "fail",
                            f"C0 {a['uv_blocks']} -> C1 {b['uv_blocks']} UV blocks: removed {100 * r:.1f} % (>= 90 %)"))
    return out


def score_e2(T: RunTable, w: int):
    out = []
    for pv in (1, 3, 6, 9):
        for c in ("C2", "C3"):
            k = T.get(c, "7", pv, w)
            if k is None:
                out.append(comp(f"{c} PV x{pv}", "n/e", T.why_missing(c, "7", pv)))
            else:
                f = k["uv_min"] / WEEK_MINUTES
                out.append(comp(f"{c} PV x{pv}", "pass" if f < 0.05 else "fail",
                                f"{k['uv_min']} UNDERVOLTAGE min = {100 * f:.2f} % (< 5 %)"))
    return out


def score_e3(T: RunTable, w: int):
    out = []
    for pv in (6, 9):
        k = {c: T.get(c, "25", pv, w) for c in ("C1", "C2", "C3")}
        miss = [c for c, v in k.items() if v is None]
        if miss:
            out.append(comp(f"PV x{pv}", "n/e", f"missing {miss}"))
            continue
        ok = k["C1"]["ov_blocks"] >= 1 and k["C2"]["ov_blocks"] == 0 and k["C3"]["ov_blocks"] == 0
        out.append(comp(f"PV x{pv}", "pass" if ok else "fail",
                        f"OV blocks C1 {k['C1']['ov_blocks']} (>= 1), C2 {k['C2']['ov_blocks']} (= 0), "
                        f"C3 {k['C3']['ov_blocks']} (= 0)"))
    return out


E4_CELLS = [("7", pv) for pv in (1, 3, 6, 9)] + [("25", pv) for pv in (1, 3, 6, 9)] + [("15", 6)]
E4_SEED_RUNS = [("7", 6, 43), ("7", 6, 44)]     # block D; N1 (author, 7 Oct 2026): scored in E4


def score_e4(T: RunTable, w: int, ref: str = "C2", seed: int = DEFAULT_SEED, cells=E4_CELLS,
             seed_runs=None):
    """E4 / N1, N2: every cell (source, PV) at the default EV seed, plus - when
    the reference is C2 - the block D runs at EV seeds 43 and 44 (N1: the
    author chose to score them, so E4 is met only if the condition also holds
    under those EV patterns). Block D ran C2 and C3 only, so the C2+
    comparison uses the seed-42 cells. A component qualifies when ref and C3
    each have >= 30 engaged minutes."""
    if seed_runs is None:
        seed_runs = E4_SEED_RUNS if ref == "C2" else []
    jobs = [(src, pv, seed) for src, pv in cells] + list(seed_runs)
    out = []
    for src, pv, sd in jobs:
        a, b = T.get(ref, src, pv, w, sd), T.get("C3", src, pv, w, sd)
        lab = f"{src} MVA PV x{pv}" + ("" if sd == DEFAULT_SEED else f", EV seed {sd}")
        if a is None or b is None:
            out.append(comp(lab, "n/e", "missing: " + (T.why_missing(ref, src, pv, sd) if a is None
                                                       else T.why_missing("C3", src, pv, sd))))
            continue
        if a["engaged_min"] < 30 or b["engaged_min"] < 30:
            out.append(comp(lab, "not qualifying", f"engaged min {ref} {a['engaged_min']}, C3 {b['engaged_min']} (< 30)"))
            continue
        ok = b["throughput_kwh"] <= a["throughput_kwh"] and b["stat_blocks"] <= a["stat_blocks"]
        out.append(comp(lab, "pass" if ok else "fail",
                        f"throughput C3 {b['throughput_kwh']:.0f} vs {ref} {a['throughput_kwh']:.0f} kWh "
                        f"[N13: added/cancelled C3 {b['added_kwh']:.0f}/{b['cancelled_kwh']:.0f}, "
                        f"{ref} {a['added_kwh']:.0f}/{a['cancelled_kwh']:.0f}]; "
                        f"statutory blocks C3 {b['stat_blocks']} vs {ref} {a['stat_blocks']}"))
    return out


def score_e5(T: RunTable, w: int, ref: str = "C2"):
    tot, miss = {ref: 0, "C3": 0}, []
    for pv in (1, 3, 6, 9):
        for c in (ref, "C3"):
            k = T.get(c, "25", pv, w)
            if k is None:
                miss.append(f"{c} PV x{pv}")
            else:
                tot[c] += k["sbrc_engagements"]
    if miss:
        return [comp("25 MVA, PV x1-x9 summed", "n/e", f"missing {miss}")]
    return [comp("25 MVA, PV x1-x9 summed", "pass" if tot["C3"] > tot[ref] else "fail",
                 f"new SBRC engagements C3 {tot['C3']} vs {ref} {tot[ref]} (C3 > {ref})")]


def score_e6(T: RunTable, w: int):
    out = []
    for src, lim in (("25", 0.10), ("7", 0.25)):
        k = T.get("C3", src, 6, w)
        if k is None or not np.isfinite(k["dispatch_error"]):
            out.append(comp(f"{src} MVA PV x6", "n/e", T.why_missing("C3", src, 6) if k is None
                            else "no minute with |dV_pred| >= 0.1 V"))
        else:
            e = k["dispatch_error"]
            out.append(comp(f"{src} MVA PV x6", "pass" if e <= lim else "fail",
                            f"error {100 * e:.2f} % (<= {100 * lim:.0f} %), n = {k['dispatch_n']}"))
    return out


def score_e7(T: RunTable, w: int):
    r = {}
    for src in ("25", "7"):
        a, b = T.get("C3a", src, 6, w), T.get("C3", src, 6, w)
        if a is None or b is None or b["throughput_kwh"] == 0:
            return [comp("25 vs 7 MVA, PV x6", "n/e",
                         f"{src} MVA: " + ("C3 throughput is zero" if (a and b) else
                                           T.why_missing("C3a" if a is None else "C3", src, 6)))]
        r[src] = abs(a["throughput_kwh"] - b["throughput_kwh"]) / b["throughput_kwh"]
        r[src + "_parts"] = (f"C3a {a['added_kwh']:.0f}/{a['cancelled_kwh']:.0f} (clip {a['clip_kwh']:.0f}), "
                             f"C3 {b['added_kwh']:.0f}/{b['cancelled_kwh']:.0f} (clip {b['clip_kwh']:.0f})")
    return [comp("25 vs 7 MVA, PV x6", "pass" if r["25"] > r["7"] else "fail",
                 f"|C3a - C3| / C3 throughput: 25 MVA {100 * r['25']:.1f} % vs 7 MVA {100 * r['7']:.1f} % (25 > 7) "
                 f"[N13 added/cancelled: 25 MVA {r['25_parts']}; 7 MVA {r['7_parts']}]")]


def score_e8(T: RunTable, w: int):
    a, b = T.get("C3", "7", 6, w), T.get("C3RLS", "7", 6, w)
    if a is None or b is None or not (np.isfinite(a["dispatch_error"]) and np.isfinite(b["dispatch_error"])) \
            or a["dispatch_error"] == 0:
        return [comp("7 MVA PV x6", "n/e", "missing run or no qualifying minute")]
    r = (a["dispatch_error"] - b["dispatch_error"]) / a["dispatch_error"]
    return [comp("7 MVA PV x6", "pass" if r >= 0.25 else "fail",
                 f"error C3 {100 * a['dispatch_error']:.2f} % -> C3-RLS {100 * b['dispatch_error']:.2f} %: "
                 f"reduction {100 * r:.1f} % (>= 25 %)")]


EXPECTATIONS = {
    "E1": ("C1 removes >= 90 % of C0's statutory UV blocks at 7 MVA, every PV level", score_e1),
    "E2": ("C2 and C3 each < 5 % of logged minutes in UNDERVOLTAGE at 7 MVA, every PV level", score_e2),
    "E3": ("25 MVA, PV x6 and x9: C1 leaves >= 1 OV block; C2 and C3 remove all", score_e3),
    "E4": ("Where both engage, C3 throughput <= C2 and C3 statutory blocks <= C2", score_e4),
    "E5": ("25 MVA cells: C3 starts more SBRC thermal engagements than C2", score_e5),
    "E6": ("C3 dispatch error <= 10 % at 25 MVA and <= 25 % at 7 MVA (PV x6)", score_e6),
    "E7": ("Removing locational weighting (C3a) moves throughput more at 25 than at 7 MVA", score_e7),
    "E8": ("C3-RLS reduces C3's dispatch error at 7 MVA PV x6 by >= 25 %", score_e8),
}


def score_all(T: RunTable, w: int) -> dict:
    res = {}
    for e, (text, fn) in EXPECTATIONS.items():
        cs = fn(T, w)
        scored = [c for c in cs if c["status"] != "not qualifying"]
        res[e] = {"statement": text, "verdict": verdict(scored), "components": cs}
    return res


def additional_c2plus(T: RunTable, w: int) -> dict:
    """Declared additional comparison (R9, corrected by N3): E4 and E5 with C2+
    in place of C2. Reported as 'holds' / 'does not hold', never as a verdict."""
    out = {}
    for e, fn in (("E4", score_e4), ("E5", score_e5)):
        cs = fn(T, w, ref="C2P")
        v = verdict([c for c in cs if c["status"] != "not qualifying"])
        out[e] = {"result": {"MET": "holds", "NOT MET": "does not hold"}.get(v, v.lower()), "components": cs}
    return out


def seed_robustness(T: RunTable, w: int) -> List[dict]:
    """N1: C2 against C3 at 7 MVA PV x6 for each EV seed, side by side (the
    seed 43 and 44 rows are also E4 components)."""
    rows = []
    for seed in (42, 43, 44):
        a, b = T.get("C2", "7", 6, w, seed), T.get("C3", "7", 6, w, seed)
        rows.append({"seed": seed, "C2": a, "C3": b,
                     "e4_form": None if (a is None or b is None) else
                     score_e4(T, w, "C2", seed, cells=[("7", 6)], seed_runs=[])[0]})
    return rows

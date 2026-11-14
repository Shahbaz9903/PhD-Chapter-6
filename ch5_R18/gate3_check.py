"""gate3_check.py - Gate 3: the first real C2 and C3 runs (criteria registered
in GATE3_PROCEDURE.md before any run; approved by the author 2 Oct 2026).

Cells: 25 MVA PV x6 (overvoltage) and 7 MVA PV x6 (undervoltage).
Runs (smoke, features on): C0, C2, C3 at each cell, and a second C3 at 7 MVA
(--replicate 2). Usage, after the seven runs:
    python gate3_check.py [results_dir]

Criteria
 G3.1 integrity     every run complete under this release; each C3 run used
                    its cell's registered measured matrix (file and SHA-256)
 G3.2 engagement    C2 and C3 each spend >= 30 logged minutes in the expected
                    state (OVERVOLTAGE at 25 MVA, UNDERVOLTAGE at 7 MVA)
 G3.3 physical      C2 and C3: battery energy closes every logged minute;
                    |command| <= rating + 0.1 kW; SoC within [min, max];
                    EV limit within [20, 100] %; DR state within [0, 1];
                    mode codes valid; C3: at most one Enterprise 1
                    engagement per day
 G3.4 accuracy      C3, minutes with |dV_pred| >= 0.1 V at a bus: sign
                    agreement >= 95 %; median |meas-pred|/|pred| <= 0.5 x the
                    cell's largest within-day storage own-bus spread
 G3.5 no harm       statutory 10-min violation blocks (any bus, 10-min mean
                    outside 216-253 V): C2 <= C0 and C3 <= C0 at each cell
 G3.6 comfort guard every NEW shed engagement starts with that building's
                    zone < 26.0 C; every NEW pre-cool starts with zone > 21.0 C
                    (directional form of the approved criterion; the
                    controllers' guards are directional)
 G3.7 delivery      no battery lever excluded by the delivery check (C3);
                    building exclusions reported
 G3.8 determinism   the repeated C3 run at 7 MVA is identical to the first
                    (engine results and side log, every cell)
Exit 0 only if all eight pass.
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

CELLS = {"25": ("OVERVOLTAGE", "src25_pv6"), "7": ("UNDERVOLTAGE", "src7_pv6")}
STAT_LO, STAT_HI = 216.0, 253.0
SBRC_BASE, ENT1_BASE = 3, 1


def run_name(rel, kind, src, rep=1):
    return f"CH5{rel}_{kind}_pv6_src{src}_smoke" + (f"_rep{rep}" if rep > 1 else "")


def load_run(out, name):
    paths = {k: out / f"{name}_{k}" for k in ("results.csv", "ch5log.csv", "meta.json")}
    missing = [p.name for p in paths.values() if not p.is_file()]
    if missing:
        return None, f"missing {missing}"
    return {"df": pd.read_csv(paths["results.csv"]),
            "log": pd.read_csv(paths["ch5log.csv"]),
            "meta": json.loads(paths["meta.json"].read_text())}, ""


def bess_configs(m):
    src = ch5_guard.input_path("g2b_engine.py", m).read_text(encoding="utf-8")
    s = src.index("BESS_CONFIGS = [")
    e = src.index("\n]\n", s) + 2
    ns: dict = {}
    exec(src[s:e], {}, ns)
    return ns["BESS_CONFIGS"]


def closure_breaks(df, cfgs):
    bad = 0
    for cfg in cfgs:
        n = cfg["name"].lower()
        soc, kw = df[f"{n}_soc"].to_numpy(), df[f"{n}_kw"].to_numpy()
        for i in range(1, len(df)):
            if abs(kw[i]) < 1e-3:
                exp = 0.0
            else:
                e = kw[i] / 60.0
                exp = (-100 * (e / cfg["eta"]) / cfg["kwh_rated"] if e > 0
                       else 100 * (-e * cfg["eta"]) / cfg["kwh_rated"])
            if abs((soc[i] - soc[i - 1]) - exp) > 1e-9:
                bad += 1
    return bad


def stat_blocks(df):
    v = df[[c for c in df.columns if c.startswith("v_")]] * 250.0
    blk = (df["minute"] // 10).to_numpy()
    means = v.groupby(blk).mean()
    return int(((means > STAT_HI) | (means < STAT_LO)).any(axis=1).sum())


def new_engagements(df, mode_col, zone_col, base):
    """(kind, zone at the deciding minute) for each transition from baseline.
    The mode logged at minute t was decided at t-1, on the zone logged at t-1."""
    out = []
    mode, zone = df[mode_col].to_numpy(), df[zone_col].to_numpy()
    for i in range(1, len(df)):
        if mode[i - 1] == base and mode[i] != base:
            out.append(("shed" if mode[i] > base or (base == ENT1_BASE and mode[i] == 0)
                        else "precool", float(zone[i - 1])))
    return out


def evaluate(out: Path, m: dict) -> list:
    rel = m["release"].split("-")[-1]
    res = []
    runs = {}
    for src in CELLS:
        for kind in ("C0", "C2", "C3"):
            runs[(kind, src, 1)] = load_run(out, run_name(rel, kind, src))
    runs[("C3", "7", 2)] = load_run(out, run_name(rel, "C3", "7", 2))
    missing = {k: why for k, (r, why) in runs.items() if r is None}
    ok1 = not missing
    det = []
    for (kind, src, rep), (r, _) in runs.items():
        if r is None:
            continue
        mt = r["meta"]
        good = mt.get("status") == "complete" and mt.get("release") == m["release"]
        if kind == "C3":
            reg = m["k_matrices"].get(CELLS[src][1], {})
            km = mt.get("k_matrix", {})
            good &= (km.get("measured") is True and km.get("file") == reg.get("file")
                     and km.get("sha256") == reg.get("sha256"))
        ok1 &= good
        if not good:
            det.append(f"{kind}/{src}/rep{rep}")
    res.append(("G3.1 integrity", ok1, f"missing {missing}" if missing else
                (f"bad: {det}" if det else "7 runs complete; C3 matrices = registered cells")))
    if missing:
        return res
    R = {k: v[0] for k, v in runs.items()}

    # G3.2
    det, ok = [], True
    for src, (state, _) in CELLS.items():
        for kind in ("C2", "C3"):
            n = int((R[(kind, src, 1)]["df"]["state"] == state).sum())
            ok &= n >= 30
            det.append(f"{kind}@{src}MVA {n} min {state.lower()}")
    res.append(("G3.2 engagement", ok, "; ".join(det)))

    # G3.3
    cfgs = bess_configs(m)
    rated = {c["name"].lower(): c["kw_rated"] for c in cfgs}
    lims = {c["name"].lower(): (c["soc_min_pct"], c["soc_max_pct"]) for c in cfgs}
    det, ok = [], True
    for src in CELLS:
        for kind in ("C2", "C3"):
            r = R[(kind, src, 1)]
            df, lg = r["df"], r["log"]
            b = closure_breaks(df, cfgs)
            over = sum(int((df[f"{n}_kw"].abs() > rated[n] + 0.1).sum()) for n in rated)
            socb = sum(int(((df[f"{n}_soc"] < lims[n][0] - 1e-6) |
                            (df[f"{n}_soc"] > lims[n][1] + 1e-6)).sum()) for n in rated)
            evb = int(((lg["ev_limit_pct"] < 20.0 - 1e-9) | (lg["ev_limit_pct"] > 100.0 + 1e-9)).sum())
            drb = int(((df["resp_dr_state"] < -1e-9) | (df["resp_dr_state"] > 1 + 1e-9)).sum())
            modeb = int((~df["hvac_mode"].isin([1, 2, 3, 4, 5, 6])).sum()
                        + (~df["hvac_mode_ent1"].isin([0, 1, 2])).sum())
            e1 = 0
            if kind == "C3":
                eng = new_engagements(df, "hvac_mode_ent1", "ent1_t_zone", ENT1_BASE)
                days = df["minute"] // 1440
                per_day = pd.Series([int(days.iloc[i]) for i in range(1, len(df))
                                     if df["hvac_mode_ent1"].iloc[i - 1] == ENT1_BASE
                                     and df["hvac_mode_ent1"].iloc[i] != ENT1_BASE]).value_counts()
                e1 = int((per_day > 1).sum()) if len(per_day) else 0
            bad = b + over + socb + evb + drb + modeb + e1
            ok &= bad == 0
            det.append(f"{kind}@{src}: closure {b}, rating {over}, soc {socb}, ev {evb}, dr {drb}, "
                       f"modes {modeb}, ent1>1/day {e1}")
    res.append(("G3.3 physical validity", ok, "; ".join(det)))

    # G3.4
    det, ok = [], True
    for src, (_, cell) in CELLS.items():
        lg = R[("C3", src, 1)]["log"]
        kdoc = json.loads((HERE / m["k_matrices"][cell]["file"]).read_text())
        own = {"bess:SBRC": "17", "bess:MikeCodd": "12", "bess:SciSpace": "12",
               "bess:iAccel": "11", "bess:AIIM": "10", "bess:Central": "13", "bess:Ent1": "14"}
        bound = 0.5 * max(kdoc["stats"][l][b]["spread_rel"] for l, b in own.items())
        p, q = [], []
        for c in [c for c in lg.columns if c.startswith("dv_pred_")]:
            bus = c[len("dv_pred_"):]
            sel = lg[c].abs() >= 0.1 / 250.0
            p += lg.loc[sel, c].tolist()
            q += lg.loc[sel, f"dv_meas_{bus}"].tolist()
        p, q = np.array(p), np.array(q)
        if len(p) == 0:
            ok = False
            det.append(f"C3@{src}: no minute with |pred| >= 0.1 V")
            continue
        sign = float(np.mean(np.sign(p) == np.sign(q)))
        med = float(np.median(np.abs(q - p) / np.abs(p)))
        ok &= sign >= 0.95 and med <= bound
        det.append(f"C3@{src}: n={len(p)} sign {100 * sign:.1f} %, median rel err {100 * med:.1f} % "
                   f"(bound {100 * bound:.1f} %)")
    res.append(("G3.4 dispatch accuracy", ok, "; ".join(det)))

    # G3.5
    det, ok = [], True
    for src in CELLS:
        b0 = stat_blocks(R[("C0", src, 1)]["df"])
        for kind in ("C2", "C3"):
            bk = stat_blocks(R[(kind, src, 1)]["df"])
            ok &= bk <= b0
            det.append(f"{kind}@{src} {bk} vs C0 {b0}")
    res.append(("G3.5 no harm (statutory 10-min blocks)", ok, "; ".join(det)))

    # G3.6
    det, ok = [], True
    for src in CELLS:
        for kind in ("C2", "C3"):
            df = R[(kind, src, 1)]["df"]
            bad = 0
            n = 0
            for mode_col, zone_col, base in (("hvac_mode", "sbrc_t_zone", SBRC_BASE),
                                             ("hvac_mode_ent1", "ent1_t_zone", ENT1_BASE)):
                for k, z in new_engagements(df, mode_col, zone_col, base):
                    n += 1
                    if (k == "shed" and not z < 26.0) or (k == "precool" and not z > 21.0):
                        bad += 1
            ok &= bad == 0
            det.append(f"{kind}@{src}: {n} engagements, {bad} outside guard")
    res.append(("G3.6 comfort guard", ok, "; ".join(det)))

    # G3.7
    det, ok = [], True
    for src in CELLS:
        ex = R[("C3", src, 1)]["meta"].get("delivery_exclusions", []) or []
        bess = [e for e in ex if str(e.get("lever", "")).startswith("bess:")]
        ok &= not bess
        det.append(f"C3@{src}: battery exclusions {len(bess)}, building exclusions {len(ex) - len(bess)}")
    res.append(("G3.7 delivery check", ok, "; ".join(det)))

    # G3.8
    a, b = R[("C3", "7", 1)], R[("C3", "7", 2)]

    def same(x, y):
        if list(x.columns) != list(y.columns) or len(x) != len(y):
            return False
        return all(bool(((x[c] == y[c]) | (x[c].isna() & y[c].isna())).all()) for c in x.columns)
    ok8 = same(a["df"], b["df"]) and same(a["log"], b["log"])
    res.append(("G3.8 determinism", ok8, "C3@7 run 1 vs run 2: "
                + ("identical (results and side log)" if ok8 else "DIFFERENT")))
    return res


def main() -> int:
    m = ch5_guard.require(__file__)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    res = evaluate(out, m)
    print("=" * 96)
    for name, ok, detail in res:
        print(f"{'PASS' if ok else 'FAIL'}  {name:40s} {detail}")
    print("=" * 96)
    passed = len(res) == 8 and all(ok for _, ok, _ in res)
    print("GATE 3: " + ("PASSED" if passed else "NOT PASSED"))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

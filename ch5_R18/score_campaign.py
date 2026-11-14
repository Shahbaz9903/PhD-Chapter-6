"""score_campaign.py - score the registered campaign (release R12).

    python score_campaign.py [results_dir]

Reads the 68 campaign runs (made by the campaign release, CH5-R11), checks
each one's integrity against R11's frozen code fingerprints
(campaign_release.json) and its building twins' health (N12, with
rerun_check for any run set aside after a twin failure), and writes into the
results folder:
  <REL>_analysis_scorecard.md    E1-E8 verdicts on week 1 (registered),
                                 week-2 replication, declared C2+ comparison,
                                 EV-seed robustness
  <REL>_analysis_scorecard.json  the same, machine-readable
  <REL>_analysis_tables.md       campaign tables (both weeks)
  <REL>_analysis_kpis.csv        every KPI of every run and week
Definitions: EXPECTATIONS_REGISTER.md (scores) and SCORING_NOTES.md N1-N13 (where
the register is silent; KPI definitions). Nothing is simulated.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
import campaign_runner as cr  # noqa: E402
import ch5_analysis as A  # noqa: E402
import rerun_check as rc  # noqa: E402

CTL_ORDER = ["C0", "C1", "C2", "C2P", "C3", "C3a", "C3b", "C3c", "C3d", "C3RLS"]
CTL_LABEL = {"C2P": "C2+", "C3RLS": "C3-RLS"}


def label(c):
    return CTL_LABEL.get(c, c)


def fmt(v, nd=0):
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "-"
    return f"{v:,.{nd}f}" if isinstance(v, float) else f"{v:,}"


def load_campaign(m: dict):
    camp = json.loads((HERE / "campaign_release.json").read_text())
    plan_hash = hashlib.sha256((HERE / "campaign_plan.json").read_bytes()).hexdigest()
    if plan_hash != camp["campaign_plan_sha256"]:
        raise SystemExit("ABORT: campaign_plan.json differs from the registered campaign plan")
    return camp, cr.load_plan()


# ------------------------------------------------------------------ writers
def scorecard_md(rel, camp, T, s1, s2, add1, add2, seeds1, seeds2, n_ok, n_all, not_scored, reruns) -> str:
    L = [f"# Chapter 5 campaign scorecard ({rel}, campaign runs made by {camp['release']})", "",
         f"Runs scored: {n_ok} of {n_all}." + (" Runs NOT scored:" if not_scored else ""), ""]
    for n, why in not_scored:
        L.append(f"- {n}: {why}")
    if reruns:
        L += ["", "Runs rerun after a building-twin failure (N12); the failed copies are kept in "
              f"results/{A.INVALID_DIR}:", ""]
        for n, (ok, F, d) in reruns.items():
            L.append(f"- {n}: failed copy froze at minute {F}; rerun check {'PASSED' if ok else 'NOT PASSED'} - {d}")
    L += ["", "Definitions: EXPECTATIONS_REGISTER.md; interpretation notes N1-N13: SCORING_NOTES.md.",
          "Reading E4 and E7 (N13): the registered throughput counts every deviation from the TOU schedule,",
          "including schedule energy a controller CANCELS and energy the SoC clip removes; each E4 and E7",
          "component therefore shows its added / cancelled split, and the C2+ form of E4 is the like-for-like",
          "comparison (C2 replaces the schedule; C2+ and C3 add to it).",
          "Verdicts are scored on WEEK 1 (Mon 2 - Sun 8 Jan 2023), as registered. Week 2 (Mon 9 - Sun 15 Jan)",
          "is the declared replication: it never changes a week-1 verdict.", "",
          "## Verdicts", "", "| | Expectation | Week 1 (verdict) | Week 2 (replication) | |", "|---|---|---|---|---|"]
    for e in s1:
        agree = "agrees" if s1[e]["verdict"] == s2[e]["verdict"] else "DIFFERS"
        L.append(f"| {e} | {s1[e]['statement']} | **{s1[e]['verdict']}** | {s2[e]['verdict']} | {agree} |")
    for wk, s in ((1, s1), (2, s2)):
        L += ["", f"## Components, week {wk}" + (" (registered verdicts)" if wk == 1 else " (replication)"), ""]
        for e, r in s.items():
            L.append(f"**{e}: {r['verdict']}**")
            for c in r["components"]:
                L.append(f"- {c['label']}: {c['status']} - {c['detail']}")
            L.append("")
    L += ["## Declared additional comparison: C2+ in place of C2 (E4, E5; N3)", "",
          "Reported as holds / does not hold; never a verdict. Verdicts on E4 and E5 are against C2.",
          "Block D ran C2 and C3 only, so the C2+ form of E4 uses the seed-42 cells (N1).", ""]
    for wk, add in ((1, add1), (2, add2)):
        for e, r in add.items():
            L.append(f"**Week {wk}, {e} with C2+: {r['result']}**")
            for c in r["components"]:
                L.append(f"- {c['label']}: {c['status']} - {c['detail']}")
            L.append("")
    L += ["## EV seeds at 7 MVA PV x6 (block D; seeds 43 and 44 are also E4 components, N1)", "",
          "| Week | EV seed | C2 stat. blocks | C3 stat. blocks | C2 throughput kWh | C3 throughput kWh | E4 form |",
          "|---|---|---|---|---|---|---|"]
    for wk, rows in ((1, seeds1), (2, seeds2)):
        for r in rows:
            a, b = r["C2"], r["C3"]
            e4 = r["e4_form"]["status"] if r["e4_form"] else "missing"
            L.append(f"| {wk} | {r['seed']} | {fmt(a and a['stat_blocks'])} | {fmt(b and b['stat_blocks'])} | "
                     f"{fmt(a and a['throughput_kwh'])} | {fmt(b and b['throughput_kwh'])} | {e4} |")
    return "\n".join(L) + "\n"


KPI_TABLE = [("UV blk", "uv_blocks", 0), ("OV blk", "ov_blocks", 0), ("Engaged min", "engaged_min", 0),
             ("Vmin V", "vmin_V", 1), ("Vmax V", "vmax_V", 1), ("Throughput kWh", "throughput_kwh", 0),
             ("Added kWh", "added_kwh", 0), ("Cancelled kWh", "cancelled_kwh", 0), ("SoC clip kWh", "clip_kwh", 0),
             ("EV curtailed kWh", "ev_curtailed_kwh", 0), ("DR kWh", "dr_kwh", 0),
             ("SBRC eng.", "sbrc_engagements", 0), ("Ent1 eng.", "ent1_engagements", 0),
             ("SBRC discomfort Kh", "sbrc_discomfort_Kh", 1), ("Ent1 discomfort Kh", "ent1_discomfort_Kh", 1),
             ("Dispatch error %", "dispatch_error", 1)]


def table(T, rows, wk) -> list:
    head = "| Source | PV | Controller | " + " | ".join(h for h, _, _ in KPI_TABLE) + " |"
    L = [head, "|" + "---|" * (3 + len(KPI_TABLE))]
    for src, pv, ctl, seed, rep in rows:
        k = T.get(ctl, src, pv, wk, seed, rep)
        cells = []
        for _, key, nd in KPI_TABLE:
            v = None if k is None else k.get(key)
            if key == "dispatch_error" and v is not None:
                v = 100 * v if (isinstance(v, float) and math.isfinite(v) and ctl.startswith("C3")) else None
            cells.append(fmt(v, nd))
        name = label(ctl) + ("" if seed == A.DEFAULT_SEED else f" (seed {seed})")
        L.append(f"| {'as-built' if src == 'stiff' else src + ' MVA'} | x{pv:g} | {name} | " + " | ".join(cells) + " |")
    return L


def tables_md(rel, T, plan) -> str:
    def rows_of(block):
        rs = [(str(r["source"]), float(r["pv"]), r["controller"], int(r.get("ev_seed", 42)), int(r.get("replicate", 1)))
              for r in plan if r["block"] == block]
        return sorted(rs, key=lambda x: ({"stiff": 0, "25": 1, "15": 2, "7": 3}[x[0]], x[1], CTL_ORDER.index(x[2]), x[3]))
    L = [f"# Chapter 5 campaign tables ({rel})", "",
         "Week 1 carries the registered results; week 2 is the declared replication. Definitions: SCORING_NOTES.md (N10).",
         "Dispatch error is shown for the C3 family only. '-' = run missing or not scored.", ""]
    for wk in (1, 2):
        for title, block in (("Main sweep (block A)", "A"), ("Intermediate source (block B)", "B"),
                             ("Ablations and C3-RLS (block C)", "C"), ("EV-seed replicates (block D)", "D"),
                             ("As-built anchor", "anchor")):
            rows = rows_of(block)
            if block in ("C", "D"):                      # add the C3 / C2 references at seed 42
                refs = sorted({(s, p) for s, p, *_ in rows})
                extra = [(s, p, c, 42, 1) for s, p in refs for c in (("C3",) if block == "C" else ("C2", "C3"))]
                rows = sorted(rows + extra, key=lambda x: ({"25": 1, "15": 2, "7": 3}[x[0]], x[1],
                                                            CTL_ORDER.index(x[2]), x[3]))
            L += [f"## Week {wk}: {title}", ""] + table(T, rows, wk) + [""]
    return "\n".join(L) + "\n"


def kpi_csv(T) -> pd.DataFrame:
    recs = []
    for (ctl, src, pv, seed, rep), r in T.rows.items():
        base = {"run": r["name"], "block": r["block"], "controller": ctl, "source": src, "pv": pv,
                "ev_seed": seed, "replicate": rep, "integrity_ok": not r["bad"],
                "in_expectations": r["block"] in ("A", "B", "C", "D") and rep == 1,
                "not_scored_reason": "; ".join(r["bad"])}
        if r["bad"]:
            recs.append(dict(base, week=None))
        for w in (1, 2):
            if w in r:
                recs.append({**base, "week": w, **r[w]})
    return pd.DataFrame(recs)


def main() -> int:
    m = ch5_guard.require(__file__)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    camp, plan = load_campaign(m)
    rel = "CH5" + m["release"].split("-")[-1]
    print(f"[score] campaign release {camp['release']}; {len(plan)} registered runs; reading {out}")
    reruns = rc.evaluate(out, camp)
    for n, (ok, F, d) in reruns.items():
        print(f"[score] set-aside run {n}: rerun check {'PASSED' if ok else 'NOT PASSED'} - {d}")
    T = A.build_table(out, plan, camp, lambda r: cr.name_of(m, r),
                      rerun_status={n: (ok, d) for n, (ok, F, d) in reruns.items()})
    not_scored = [(r["name"], "; ".join(r["bad"])) for r in T.rows.values() if r["bad"]]
    n_ok = len(T.rows) - len(not_scored)
    s1, s2 = A.score_all(T, 1), A.score_all(T, 2)
    add1, add2 = A.additional_c2plus(T, 1), A.additional_c2plus(T, 2)
    seeds1, seeds2 = A.seed_robustness(T, 1), A.seed_robustness(T, 2)
    (out / f"{rel}_analysis_scorecard.md").write_text(
        scorecard_md(m["release"], camp, T, s1, s2, add1, add2, seeds1, seeds2, n_ok, len(T.rows), not_scored, reruns),
        encoding="utf-8")
    (out / f"{rel}_analysis_scorecard.json").write_text(json.dumps(
        {"analysis_release": m["release"], "campaign_release": camp["release"], "runs_scored": n_ok,
         "runs_registered": len(T.rows), "not_scored": not_scored,
         "reruns_after_twin_failure": {n: {"passed": ok, "frozen_from": F, "detail": d} for n, (ok, F, d) in reruns.items()},
         "week1": s1, "week2_replication": s2,
         "c2plus_additional": {"week1": add1, "week2": add2}}, indent=1, default=str), encoding="utf-8")
    (out / f"{rel}_analysis_tables.md").write_text(tables_md(m["release"], T, plan), encoding="utf-8")
    kpi_csv(T).to_csv(out / f"{rel}_analysis_kpis.csv", index=False)
    print("=" * 96)
    print(f"{'':4s}{'week 1 (registered verdict)':30s}{'week 2 (replication)':26s}")
    for e in s1:
        print(f"{e:4s}{s1[e]['verdict']:30s}{s2[e]['verdict']:26s}"
              + ("" if s1[e]["verdict"] == s2[e]["verdict"] else "differs"))
    print("=" * 96)
    print(f"[score] {n_ok}/{len(T.rows)} runs scored" + (f"; {len(not_scored)} NOT scored (see scorecard)" if not_scored else ""))
    print(f"[score] written: {rel}_analysis_scorecard.md, _scorecard.json, _tables.md, _kpis.csv in {out}")
    return 0 if not not_scored else 1


if __name__ == "__main__":
    sys.exit(main())

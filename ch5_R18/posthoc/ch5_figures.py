"""ch5_figures.py - Chapter 5 / paper figures from the logged campaign data.

Read-only: reads the R13 KPI table and campaign run files; writes figures.
Registered quantities (Fig. 1, Fig. 2a) come from the R13 scorer's KPI table
(CH5R13_analysis_kpis.csv). Mechanism figures (Fig. 2b, 3, 4, 5) are POST HOC
and are labelled so in their captions (FIGURES.md).

Usage:
  python ch5_figures.py --results <results dir> --kpis <CH5R13_analysis_kpis.csv>
                        --code <release dir with vr_frontend.py, K_probe_*.json>
                        --out <output dir>
Run files needed (results + _ch5log), campaign names (release R11):
  CH5R11_{C2,C2P,C3}_pv1_src7_w2   CH5R11_{C1,C3}_pv9_src25_w2
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.gridspec import GridSpec  # noqa: E402

# ----------------------------------------------------------------- style
COL = {"C0": "#D55E00", "C1": "#009E73", "C2": "#E69F00", "C2P": "#CC79A7", "C3": "#0072B2"}
LAB = {"C0": "C0 (no control)", "C1": "C1 (Layer 1 only)", "C2": "C2 (ladder)",
       "C2P": "C2+ (ladder, additive)", "C3": "C3 (surface-informed)"}
MRK = {"C0": "o", "C1": "s", "C2": "o", "C2P": "s", "C3": "D"}
INK, INK2, GRID = "#1a1a1a", "#555555", "#d9d9d9"
BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
UNITS = ["sbrc", "mikecodd", "scispace", "iaccel", "aiim", "central", "ent1"]
UNAME = {"sbrc": "SBRC", "mikecodd": "MikeCodd", "scispace": "SciSpace", "iaccel": "iAccel",
         "aiim": "AIIM", "central": "Central", "ent1": "Ent1"}
W1, W2 = (1440, 11520), (11520, 21600)
DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DOUBLE = 7.16   # in, IEEE double column


def style():
    plt.rcParams.update({
        "font.family": "serif",
        "font.serif": ["Times New Roman", "Liberation Serif", "TeX Gyre Termes", "DejaVu Serif"],
        "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8, "legend.fontsize": 7,
        "xtick.labelsize": 7, "ytick.labelsize": 7,
        "axes.edgecolor": INK2, "axes.linewidth": 0.6, "axes.labelcolor": INK,
        "xtick.color": INK2, "ytick.color": INK2, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
        "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.4, "grid.linestyle": "-",
        "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False,
        "legend.frameon": False, "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
        "savefig.dpi": 600, "figure.dpi": 150,
    })


def save(fig, out: Path, name: str):
    for ext in ("pdf", "png", "svg"):
        fig.savefig(out / f"{name}.{ext}", bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def tag(ax, s):
    t = ax.get_title(loc="left")
    if t:
        ax.set_title(f"{s} {t}", loc="left", color=INK)
    else:
        ax.text(0.0, 1.03, s, transform=ax.transAxes, ha="left", va="bottom", fontsize=8, color=INK)


def hhmm(m):
    return f"{(m % 1440) // 60:02d}:{m % 60:02d}"


def day_label(m):
    d = m // 1440
    return f"{DOW[(d + 6) % 7]} {d + 1} Jan 2023"


# ----------------------------------------------------------------- data
def load_run(res_dir: Path, name: str) -> pd.DataFrame:
    R = pd.read_csv(res_dir / f"{name}_results.csv")
    L = pd.read_csv(res_dir / f"{name}_ch5log.csv")
    keep = [c for c in L.columns if c not in R.columns or c == "minute"]
    J = R.merge(L[keep], on="minute", how="inner", validate="one_to_one").reset_index(drop=True)
    v = J[[f"v_{b}" for b in BUSES]].to_numpy() * 250.0
    J["vmin_fin"], J["vmax_fin"] = v.min(1), v.max(1)
    if "vpre_2" in J:
        p = J[[f"vpre_{b}" for b in BUSES]].to_numpy() * 250.0
        J["vmin_pre"], J["vmax_pre"] = p.min(1), p.max(1)
    J["P_fleet"] = sum(J[f"bess_{u}_kw"] for u in UNITS)
    J["P_bg"] = sum(J[f"bess_{u}_bg_kw"] for u in UNITS)
    return J


def replay_states(J: pd.DataFrame, cols, code_dir: Path):
    sys.path.insert(0, str(code_dir))
    from vr_frontend import FrontEndConfig, SupervisoryFrontEnd
    fe = SupervisoryFrontEnd(FrontEndConfig())
    out = []
    for row in J[cols].to_numpy():
        out.append(fe.step({b: float(x) for b, x in zip(BUSES, row)}).state)
    return np.array(out)


def recon_c3(J: pd.DataFrame, K: dict):
    """vr_c3.py A3, reproduced from logged quantities (validated against c3_need)."""
    a, thr = 0.1, 222.0 / 250.0
    n = len(J)
    vpre = J[[f"vpre_{b}" for b in BUSES]].to_numpy()
    state = J.state.to_numpy()
    app = {f"bess:{UNAME[u]}": (J[f"bess_{u}_pre_clip_kw"] - J[f"bess_{u}_clip_kw"]
                                - J[f"bess_{u}_bg_kw"]).to_numpy() for u in UNITS}
    app["ev"] = (J.ev_unc_kw - J.ev_kw).to_numpy()
    app["resp_dr"] = np.where(state != "NORMAL", J.resp_dr_frac * 0.30 * J.resp_base_kw, 0.0)
    for lev in ("sbrc_hvac", "ent1_hvac"):
        app[lev] = np.zeros(n)
    for i, s in enumerate(J.c3_alloc):
        d = json.loads(s) if isinstance(s, str) and s else {}
        for key, kw in d.items():
            lev = key.split("|")[0]
            if lev in ("sbrc_hvac", "ent1_hvac"):
                app[lev][i] = kw
    Km = np.array([[0.0 if math.isnan(K[b].get(l, float("nan"))) else K[b][l] for l in app] for b in BUSES])
    U = np.stack([app[l] for l in app], axis=1)            # n x levers
    own = np.vstack([np.zeros(len(BUSES)), (U[:-1] @ Km.T)])
    vf = np.empty_like(vpre); ef = np.empty_like(vpre)
    vf[0], ef[0] = vpre[0], 0.0
    for i in range(1, n):
        vf[i] = vf[i - 1] + a * (vpre[i] - vf[i - 1])
        ef[i] = ef[i - 1] + a * (own[i] - ef[i - 1])
    vunc = (vf - ef) * 250.0
    gap = 222.0 - vunc
    need_rec = np.where((state == "UNDERVOLTAGE")[:, None] & (gap > 0), J.severity.to_numpy()[:, None] * gap, 0.0)
    need_log = np.zeros_like(need_rec)
    for i, s in enumerate(J.c3_need):
        for b, v in (json.loads(s) if isinstance(s, str) and s else {}).items():
            need_log[i, BUSES.index(b)] = v
    settle = J.minute.to_numpy() >= J.minute.min() + 150
    m = settle & (state == "UNDERVOLTAGE")
    err = float(np.abs(need_rec - need_log)[m].max()) if m.any() else float("nan")
    return vunc, gap, need_log, err


# ----------------------------------------------------------------- Fig 1
def fig1(K: pd.DataFrame, out: Path):
    A = K[(K.block == "A") & (K.ev_seed == 42) & (K.replicate == 1)].copy()
    A["source"] = A.source.astype(str)
    pvs = [1, 3, 6, 9]
    fig = plt.figure(figsize=(DOUBLE, 2.35))
    gs = GridSpec(1, 4, figure=fig, width_ratios=[1.15, 1.15, 0.95, 0.9], wspace=0.42)
    x = np.arange(len(pvs)); w = 0.36

    def val(ctl, src, pv, wk, col):
        r = A[(A.controller == ctl) & (A.source == src) & (A.pv == pv) & (A.week == wk)]
        return float(r[col].iloc[0])

    for k, (src, col, title) in enumerate((("7", "uv_blocks", "7 MVA source: undervoltage"),
                                           ("25", "ov_blocks", "25 MVA source: overvoltage"))):
        ax = fig.add_subplot(gs[0, k])
        for j, ctl in enumerate(("C0", "C1")):
            y1 = [val(ctl, src, p, 1, col) for p in pvs]
            y2 = [val(ctl, src, p, 2, col) for p in pvs]
            xx = x + (j - 0.5) * w
            ax.bar(xx, y1, w - 0.04, color=COL[ctl], label=f"{LAB[ctl]}, week 1", zorder=2)
            ax.scatter(xx, y2, s=14, marker="D", facecolor="white", edgecolor=INK, linewidth=0.7,
                       zorder=3, label="week 2 (replication)" if j == 1 else None)
            for xi, v in zip(xx, y1):
                if ctl == "C0" and v >= 100:
                    ax.text(xi, v - 8, f"{v:.0f}", ha="center", va="top", fontsize=6.3, color="white", rotation=90)
                else:
                    ax.text(xi, v + 18, f"{v:.0f}", ha="center", va="bottom", fontsize=6.3, color=INK)
        ax.set_xticks(x, [f"x{p}" for p in pvs]); ax.set_xlabel("PV scale")
        ax.set_ylabel("Statutory blocks per week"); ax.set_title(title, loc="left", color=INK)
        ax.set_ylim(0, 400); ax.grid(axis="x", visible=False)
        tag(ax, "(a)" if k == 0 else "(b)")
    # (c) residual blocks at 7 MVA PV x1
    ax = fig.add_subplot(gs[0, 2])
    ctls = ["C1", "C2", "C2P", "C3"]
    for i, ctl in enumerate(ctls):
        y1, y2 = val(ctl, "7", 1, 1, "uv_blocks"), val(ctl, "7", 1, 2, "uv_blocks")
        ax.bar(i, y1, 0.62, color=COL[ctl], zorder=2)
        ax.scatter(i, y2, s=14, marker="D", facecolor="white", edgecolor=INK, linewidth=0.7, zorder=3)
        ax.text(i, y1 + 0.15, f"{y1:.0f}", ha="center", va="bottom", fontsize=6.5, color=INK)
    ax.set_xticks(range(4), ["C1", "C2", "C2+", "C3"]); ax.set_ylim(0, 6.5)
    ax.set_ylabel("Undervoltage blocks per week"); ax.grid(axis="x", visible=False)
    ax.set_title("7 MVA, PV x1: after Layer 1", loc="left", color=INK)
    tag(ax, "(c)")
    # right gutter: legend + statistics
    ax_g = fig.add_subplot(gs[0, 3]); ax_g.axis("off")
    h = [plt.Rectangle((0, 0), 1, 1, color=COL[c]) for c in ("C0", "C1", "C2", "C2P", "C3")]
    h.append(plt.Line2D([], [], marker="D", ls="", mfc="white", mec=INK, ms=4))
    ax_g.legend(h, [LAB[c] for c in ("C0", "C1", "C2", "C2P", "C3")] + ["Week 2 (replication)"],
                loc="upper left", bbox_to_anchor=(-0.05, 1.02), handlelength=1.2, borderaxespad=0)
    rem = [100 * (1 - val("C1", "7", p, 1, "uv_blocks") / val("C0", "7", p, 1, "uv_blocks")) for p in pvs]
    ax_g.text(-0.05, 0.40,
              "Layer 1 removed\n"
              f"{min(rem):.1f}-{max(rem):.0f} % of C0 UV blocks\n(7 MVA, week 1; E1 met)\n"
              "and all OV blocks (25 MVA).\n\n"
              "All other cells: 0 blocks\nfor C1, C2, C2+ and C3\nin both weeks.",
              va="top", ha="left", fontsize=6.8, color=INK, linespacing=1.25, transform=ax_g.transAxes)
    save(fig, out, "Fig1_layer1_division_of_labour")


# ----------------------------------------------------------------- Fig 2
def fig2(K: pd.DataFrame, runs: dict, out: Path):
    A = K[(K.block == "A") & (K.ev_seed == 42) & (K.replicate == 1)].copy()
    A["source"] = A.source.astype(str)
    cells = [("7", 1), ("7", 3), ("7", 6), ("7", 9), ("25", 6), ("25", 9)]
    fig = plt.figure(figsize=(DOUBLE, 2.7))
    gs = GridSpec(1, 3, figure=fig, width_ratios=[1.35, 1.15, 0.75], wspace=0.55)
    ax = fig.add_subplot(gs[0, 0])
    yoff = {"C2": 0.22, "C2P": 0.0, "C3": -0.22}
    for r, (src, pv) in enumerate(cells):
        y = len(cells) - 1 - r
        c1 = A[(A.controller == "C1") & (A.source == src) & (A.pv == pv) & (A.week == 1)].throughput_kwh.iloc[0]
        ax.plot([c1, c1], [y - 0.38, y + 0.38], color=COL["C1"], lw=1.0, zorder=2)
        for ctl in ("C2", "C2P", "C3"):
            for wk, fc in ((1, COL[ctl]), (2, "white")):
                t = A[(A.controller == ctl) & (A.source == src) & (A.pv == pv) & (A.week == wk)].throughput_kwh.iloc[0]
                ax.scatter(t, y + yoff[ctl], s=16, marker=MRK[ctl], facecolor=fc, edgecolor=COL[ctl],
                           linewidth=0.8, zorder=3)
            b = A[(A.controller == ctl) & (A.source == src) & (A.pv == pv) & (A.week == 1)].stat_blocks.iloc[0]
            if b > 0:
                t = A[(A.controller == ctl) & (A.source == src) & (A.pv == pv) & (A.week == 1)].throughput_kwh.iloc[0]
                ax.text(t / 1.3, y + yoff[ctl], f"{b:.0f} blocks", va="center", ha="right", fontsize=6.3, color=INK)
    ax.set_yticks(range(len(cells)), [f"{s} MVA, x{p}" + (" *" if s == "25" else "") for s, p in cells][::-1])
    ax.set_xscale("log"); ax.set_xlim(120, 40000)
    tk = [200, 1000, 5000, 20000]
    ax.set_xticks(tk, [f"{t:,}" for t in tk]); ax.minorticks_off()
    ax.set_xlabel("Supervisory battery throughput, kWh per week (log)")
    ax.set_title("Registered throughput, qualifying cells", loc="left", color=INK)
    ax.grid(axis="y", visible=False)
    tag(ax, "(a)")
    # (b) energy delivered during UNDERVOLTAGE minutes, 7 MVA PV x1, week 1
    ax = fig.add_subplot(gs[0, 1])
    rows, stats = [], {}
    for ctl in ("C2", "C2P", "C3"):
        J = runs[f"{ctl}_pv1_src7"]
        J = J[(J.minute >= W1[0]) & (J.minute < W1[1])]
        uv = (J.state == "UNDERVOLTAGE").to_numpy()
        bat = float(((J.P_fleet - J.P_bg).to_numpy()[uv]).sum() / 60.0)
        ev = float(((J.ev_uncontrolled_kw - J.ev_actual_kw).to_numpy()[uv]).sum() / 60.0)
        dr = float(J.resp_dr_kw.to_numpy()[uv].sum() / 60.0)
        th = int((J.hvac_dr.to_numpy()[uv] != 0).sum())
        rows.append((ctl, bat, ev, dr)); stats[ctl] = (bat, ev, dr, th, int(uv.sum()))
    levers = ["Battery, net vs\nschedule", "EV curtailment", "Responsive DR"]
    yb = np.arange(3)[::-1]
    h = 0.24
    for j, (ctl, bat, ev, dr) in enumerate(rows):
        vals = [bat, ev, dr]
        ax.barh(yb + (1 - j) * h, vals, h - 0.03, color=COL[ctl], zorder=2)
        for yy, v in zip(yb + (1 - j) * h, vals):
            ax.text(v + 25, yy, f"{v:,.0f}", va="center", fontsize=6.3, color=INK)
    ax.set_yticks(yb, levers); ax.set_xlim(0, 2700)
    ax.set_xlabel("Energy in UNDERVOLTAGE minutes, kWh")
    ax.set_title("7 MVA, PV x1, week 1 (post hoc)", loc="left", color=INK)
    ax.grid(axis="y", visible=False)
    tag(ax, "(b)")
    ax_g = fig.add_subplot(gs[0, 2]); ax_g.axis("off")
    hs = [plt.Line2D([], [], marker=MRK[c], ls="", mfc=COL[c], mec=COL[c], ms=4) for c in ("C2", "C2P", "C3")]
    hs += [plt.Line2D([], [], marker="o", ls="", mfc="white", mec=INK2, ms=4),
           plt.Line2D([], [], color=COL["C1"], lw=1.0)]
    ax_g.legend(hs, ["C2 (ladder)", "C2+ (ladder, additive)", "C3 (surface-informed)",
                     "Hollow: week 2", "C1: SoC clip only"],
                loc="upper left", bbox_to_anchor=(-0.1, 1.02), handlelength=1.2, borderaxespad=0)
    txt = "* Engagement triggered by\nthe pre-Layer-1 reading\n(Fig. 5).\n\nThermal off-baseline\nminutes in UV (b):\n" + "\n".join(
        f"  {('C2+' if c == 'C2P' else c)}: {stats[c][3]} of {stats[c][4]}" for c in ("C2", "C2P", "C3"))
    ax_g.text(-0.1, 0.42, txt, va="top", fontsize=6.8, color=INK, linespacing=1.25, transform=ax_g.transAxes)
    save(fig, out, "Fig2_intervention_cost")
    return stats


# ----------------------------------------------------------------- Fig 3
def fig3(runs: dict, out: Path, m0=5640):
    lo, hi = m0 - 15, m0 + 55
    fig = plt.figure(figsize=(DOUBLE, 3.6))
    gs = GridSpec(3, 2, figure=fig, width_ratios=[3.2, 1.0], height_ratios=[1.0, 1.25, 0.45],
                  hspace=0.18, wspace=0.08)
    axP = fig.add_subplot(gs[0, 0]); axV = fig.add_subplot(gs[1, 0], sharex=axP)
    axS = fig.add_subplot(gs[2, 0], sharex=axP)
    bmeans = {}
    bg_spread = 0.0
    S3 = runs["C3_pv1_src7"]; S3 = S3[(S3.minute >= lo) & (S3.minute < hi)]
    axP.plot(S3.minute, S3.P_bg, color=INK2, lw=1.6, alpha=0.45, label="TOU schedule", zorder=2)
    for k, ctl in enumerate(("C2", "C2P", "C3")):
        J = runs[f"{ctl}_pv1_src7"]
        S = J[(J.minute >= lo) & (J.minute < hi)]
        bg_spread = max(bg_spread, float(np.abs(S.P_bg.to_numpy() - S3.P_bg.to_numpy()).max()))
        axP.plot(S.minute, S.P_fleet, color=COL[ctl], lw=1.1, label=LAB[ctl], zorder=3)
        axV.plot(S.minute, S.vmin_fin, color=COL[ctl], lw=1.1, zorder=3)
        uv = (S.state == "UNDERVOLTAGE").to_numpy()
        mm = S.minute.to_numpy()
        axS.fill_between(mm, 2 - k - 0.35, 2 - k + 0.35, where=uv, step="post", color=COL[ctl], lw=0)
        first = mm[uv & (mm >= m0)][0]
        axS.text(first - 0.6, 2 - k, f"{hhmm(first)}", va="center", ha="right", fontsize=6.3, color=INK)
        blk = J[(J.minute >= m0) & (J.minute < m0 + 10)]
        bmeans[ctl] = float(blk[[f"v_{b}" for b in BUSES]].mean().min() * 250.0)
    for ax in (axP, axV, axS):
        ax.axvspan(m0, m0 + 10, color="#eeeeee", zorder=0, lw=0)
    for yv, lab in ((216, "216 V statutory"), (222, "222 V action")):
        axV.axhline(yv, color=INK, lw=0.6, zorder=1)
        axV.text(hi - 0.5, yv + 0.3, lab, ha="right", va="bottom", fontsize=6.3, color=INK)
    axP.set_ylabel("Fleet battery power,\nkW (+ discharge)"); axV.set_ylabel("Lowest bus\nvoltage, V")
    axP.axhline(0, color=INK2, lw=0.5)
    axS.set_yticks([2, 1, 0], ["C2", "C2+", "C3"]); axS.set_ylim(-0.6, 2.6); axS.grid(False)
    axS.set_ylabel("UV state")
    ticks = list(range(lo - lo % 10 + 10, hi, 10))
    axS.set_xticks(ticks, [hhmm(t) for t in ticks]); axS.set_xlim(lo, hi - 1)
    plt.setp(axP.get_xticklabels(), visible=False); plt.setp(axV.get_xticklabels(), visible=False)
    axS.set_xlabel(f"{day_label(m0)}, 7 MVA, PV x1")
    axV.set_ylim(203, 230)
    tag(axP, "(a)"); tag(axV, "(b)"); tag(axS, "(c)")
    axG = fig.add_subplot(gs[:, 1]); axG.axis("off")
    hs, ls = axP.get_legend_handles_labels()
    axG.legend(hs, ls, loc="upper left", bbox_to_anchor=(0.02, 1.0), handlelength=1.4, borderaxespad=0)
    J2 = runs["C2_pv1_src7"]; S2 = J2[(J2.minute >= m0) & (J2.minute < hi)]
    st2 = S2.state.to_numpy(); mm2 = S2.minute.to_numpy()
    ex = mm2[1:][(st2[:-1] == "UNDERVOLTAGE") & (st2[1:] == "NORMAL")]
    dips = [float(S2[(S2.minute >= e) & (S2.minute < e + 3)].vmin_fin.min()) for e in ex]
    c2_exit = ("C2 leaves UV at " + " and ".join(hhmm(int(e)) for e in ex) +
               "\nand each time returns to the\nschedule in one step; its\nlowest bus falls to\n" +
               " and ".join(f"{d:.1f}" for d in dips) + " V.\n\n") if len(ex) else ""
    txt = (f"Shaded: block {hhmm(m0)}-{hhmm(m0 + 9)}.\nBlock mean of lowest bus:\n" +
           "\n".join(f"  {('C2+' if c == 'C2P' else c)}: {bmeans[c]:.1f} V" for c in ("C2", "C2P", "C3")) +
           "\n(statutory block if < 216 V)\n\n"
           "At 22:00 the TOU rule starts\noff-peak grid charging at\nrated power (1,170 kW\nfleet within 4 min).\n\n" + c2_exit +
           "All four 22:00 blocks of\nC2+ and C3 (both weeks)\nfollow the same daily step.")
    axG.text(0.02, 0.66, txt, va="top", fontsize=6.8, color=INK, linespacing=1.25, transform=axG.transAxes)
    save(fig, out, "Fig3_schedule_step_event")
    return bmeans, bg_spread


# ----------------------------------------------------------------- Fig 4
def fig4(J: pd.DataFrame, K: dict, out: Path, ev0=19200, ev1=19270):
    vunc, gap, need, err = recon_c3(J, K)
    st = J.state.to_numpy()
    resid = np.array([max(json.loads(s).values()) if isinstance(s, str) and s not in ("", "{}") else 0.0
                      for s in J.c3_residual])
    fig = plt.figure(figsize=(DOUBLE, 2.75))
    gs = GridSpec(2, 3, figure=fig, width_ratios=[1.05, 1.5, 0.72], height_ratios=[1.35, 0.65],
                  hspace=0.15, wspace=0.42)
    ax = fig.add_subplot(gs[:, 0])
    summary = {}
    for wk, (a, b), lw in ((1, W1, 1.2), (2, W2, 0.8)):
        m = (J.minute.to_numpy() >= a) & (J.minute.to_numpy() < b) & (st == "UNDERVOLTAGE")
        low = m & (J.vmin_fin.to_numpy() < 222.0)
        series = {"Final shortfall below 222 V": (222.0 - J.vmin_fin.to_numpy()[low], INK),
                  "Gap of uncontrolled V (worst bus)": (np.clip(gap.max(1)[low], 0, None), "#7a7a7a"),
                  "C3 requirement s x gap": (need.max(1)[low], COL["C3"])}
        for nm, (x, c) in series.items():
            xs = np.sort(x); ys = np.arange(1, len(xs) + 1) / len(xs)
            ax.step(xs, ys, where="post", color=c, lw=lw, alpha=1.0 if wk == 1 else 0.55,
                    label=f"{nm}" if wk == 1 else None)
        summary[wk] = dict(n=int(low.sum()), need=float(np.median(need.max(1)[low])),
                           short=float(np.median(222.0 - J.vmin_fin.to_numpy()[low])),
                           gap=float(np.median(np.clip(gap.max(1)[low], 0, None))),
                           resid_n=int((resid[m] > 0.05).sum()), uv=int(m.sum()))
    ax.set_xlim(0, 4); ax.set_ylim(0, 1.0)
    ax.set_xlabel("Volts"); ax.set_ylabel("Cumulative share of UV minutes\nwith final voltage < 222 V")
    ax.set_title("C3, 7 MVA, PV x1", loc="left", color=INK)
    tag(ax, "(a)")
    # (b) event timeline
    S = (J.minute.to_numpy() >= ev0) & (J.minute.to_numpy() < ev1)
    mm = J.minute.to_numpy()[S]
    wb = gap.argmax(1)[S]
    vu = vunc[S][np.arange(S.sum()), wb]
    nd = need[S][np.arange(S.sum()), wb]
    axb = fig.add_subplot(gs[0, 1]); axc = fig.add_subplot(gs[1, 1], sharex=axb)
    axb.plot(mm, J.vmin_fin.to_numpy()[S], color=INK, lw=1.1, label="Lowest bus voltage (final)")
    axb.plot(mm, vu, color="#7a7a7a", lw=1.1, label="Uncontrolled voltage, filtered (worst bus)")
    axb.plot(mm, np.where(nd > 0, vu + nd, np.nan), color=COL["C3"], lw=1.1, label="C3 target: uncontrolled + requirement")
    for yv, lab in ((216, "216 V"), (222, "222 V")):
        axb.axhline(yv, color=INK, lw=0.5, zorder=1)
        axb.text(mm[-1], yv + 0.3, lab, ha="right", va="bottom", fontsize=6.3, color=INK)
    blk = (19240, 19250)
    for a_ in (axb, axc):
        a_.axvspan(*blk, color="#eeeeee", lw=0, zorder=0)
    axb.set_ylabel("Volts"); axb.set_ylim(208, 228)
    axc.plot(mm, J.severity.to_numpy()[S], color=COL["C3"], lw=1.1)
    axc.set_ylabel("Severity s"); axc.set_ylim(0, 1.05)
    ticks = list(range(ev0, ev1, 10))
    axc.set_xticks(ticks, [hhmm(t) for t in ticks]); axc.set_xlim(ev0, ev1 - 1)
    axc.set_xlabel(f"{day_label(ev0)}")
    plt.setp(axb.get_xticklabels(), visible=False)
    axb.set_title("Statutory block of C3 in week 2", loc="left", color=INK)
    tag(axb, "(b)"); tag(axc, "(c)")
    axg = fig.add_subplot(gs[:, 2]); axg.axis("off")
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = axb.get_legend_handles_labels()
    axg.legend(h1 + h2, ["(a) " + l for l in l1] + ["(b) " + l for l in l2], loc="upper left",
               bbox_to_anchor=(-0.12, 1.02), handlelength=1.2, borderaxespad=0, fontsize=6.3)
    s1, s2 = summary[1], summary[2]
    txt = ("Medians (a), week 1 / week 2:\n"
           f"  shortfall {s1['short']:.2f} / {s2['short']:.2f} V\n"
           f"  gap {s1['gap']:.2f} / {s2['gap']:.2f} V\n"
           f"  requirement {s1['need']:.2f} / {s2['need']:.2f} V\n"
           f"Residual > 0.05 V: {s1['resid_n']} and {s2['resid_n']}\nof {s1['uv']} and {s2['uv']} UV minutes.\n"
           "Light lines: week 2.")
    axg.text(-0.12, 0.30, txt, va="top", fontsize=6.6, color=INK, linespacing=1.25, transform=axg.transAxes)
    save(fig, out, "Fig4_C3_requirement_sizing")
    return summary, err


# ----------------------------------------------------------------- Fig 5
def fig5(J1: pd.DataFrame, J3: pd.DataFrame, code_dir: Path, out: Path, day=2):
    pre_cols = [f"vpre_{b}" for b in BUSES]
    s1_pre = replay_states(J1, pre_cols, code_dir)
    fin = J1[[f"v_{b}" for b in BUSES]]
    J1f = J1.copy(); J1f[pre_cols] = fin.to_numpy()
    s1_fin = replay_states(J1f, pre_cols, code_dir)
    J3f = J3.copy(); J3f[pre_cols] = J3[[f"v_{b}" for b in BUSES]].to_numpy()
    s3_fin = replay_states(J3f, pre_cols, code_dir)
    s3_log = J3.state.to_numpy()
    s3_pre = replay_states(J3, pre_cols, code_dir)
    assert (s3_pre == s3_log).all(), "replay of C3 does not reproduce its logged state"
    lo, hi = day * 1440 + 7 * 60, day * 1440 + 19 * 60
    S = (J1.minute.to_numpy() >= lo) & (J1.minute.to_numpy() < hi)
    mm = J1.minute.to_numpy()[S]
    fig = plt.figure(figsize=(DOUBLE, 3.1))
    gs = GridSpec(2, 3, figure=fig, width_ratios=[2.0, 1.05, 0.72], height_ratios=[1.4, 0.8],
                  hspace=0.42, wspace=0.42)
    axa = fig.add_subplot(gs[0, 0]); axb = fig.add_subplot(gs[1, 0], sharex=axa)
    ov = s1_pre[S] == "OVERVOLTAGE"
    for a_ in (axa, axb):
        a_.fill_between(mm, 0, 1, where=ov, step="post", color="#eeeeee", lw=0, zorder=0,
                        transform=a_.get_xaxis_transform())
    axa.plot(mm, J1.vmax_pre.to_numpy()[S], color=COL["C0"], lw=0.9, label="Step-5 voltage (what the front end reads)")
    axa.plot(mm, J1.vmax_fin.to_numpy()[S], color=COL["C1"], lw=0.9, label="Final network state (logged)")
    for yv, lab in ((246, "246 V volt-watt start"), (248, "248 V front-end action")):
        axa.axhline(yv, color=INK, lw=0.5, zorder=1)
        axa.text(mm[-1] - 5, yv + 0.15, lab, ha="right", va="bottom", fontsize=6.3, color=INK)
    axa.set_ylabel("Highest bus\nvoltage, V"); axa.set_ylim(238, 253)
    axb.plot(mm, J1.pv_curtail_kw.to_numpy()[S], color=INK2, lw=0.9)
    axb.set_ylabel("PV curtailed\nby Layer 1, kW"); axb.set_ylim(0, None)
    ticks = list(range(lo, hi + 1, 120))
    axb.set_xticks(ticks, [hhmm(t) for t in ticks]); axb.set_xlim(lo, hi)
    axb.set_xlabel(f"C1, 25 MVA, PV x9, {day_label(lo)}")
    plt.setp(axa.get_xticklabels(), visible=False)
    tag(axa, "(a)"); tag(axb, "(b)")
    # (c) scatter gap vs curtailed
    axc = fig.add_subplot(gs[0, 1])
    vw = J1.pv_curtail_kw.to_numpy() > 1e-6
    gapv = (J1.vmax_pre - J1.vmax_fin).to_numpy()[vw]
    cur = J1.pv_curtail_kw.to_numpy()[vw]
    r = float(np.corrcoef(cur, gapv)[0, 1])
    axc.scatter(cur, gapv, s=2, color=COL["C1"], alpha=0.35, lw=0, rasterized=True)
    axc.set_xlabel("PV curtailed, kW"); axc.set_ylabel("Step-5 voltage\nminus final, V")
    axc.set_title(f"All volt-watt minutes (n = {vw.sum():,})", loc="left", color=INK)
    tag(axc, "(c)")
    # (d) OV-state minutes
    axd = fig.add_subplot(gs[1, 1])
    vals = [("C1", "replay,\nstep-5", (s1_pre == "OVERVOLTAGE").sum()),
            ("C1", "replay,\nfinal", (s1_fin == "OVERVOLTAGE").sum()),
            ("C3", "logged\nstate", (s3_log == "OVERVOLTAGE").sum()),
            ("C3", "replay,\nfinal", (s3_fin == "OVERVOLTAGE").sum())]
    for i, (c, lab, v) in enumerate(vals):
        axd.bar(i, v, 0.62, color=COL[c], zorder=2)
        axd.text(i, v + 60, f"{v:,}", ha="center", va="bottom", fontsize=6.3, color=INK)
    axd.text(0.98, 0.97, "(d)", transform=axd.transAxes, ha="right", va="top", fontsize=8, color=INK)
    axd.set_xticks(range(4), [f"{c}\n{l}" for c, _, l in [(v[0], 0, v[1]) for v in vals]], fontsize=6)
    axd.set_ylim(0, 3000); axd.set_ylabel("OV-state minutes\n(fortnight)"); axd.grid(axis="x", visible=False)
    axg = fig.add_subplot(gs[:, 2]); axg.axis("off")
    h, l = axa.get_legend_handles_labels()
    h.append(plt.Rectangle((0, 0), 1, 1, color="#eeeeee")); l.append("Would-be OVERVOLTAGE state")
    axg.legend(h, l, loc="upper left", bbox_to_anchor=(-0.15, 1.02), handlelength=1.2, borderaxespad=0, fontsize=6.3)
    q = np.percentile(gapv, [50, 95])
    txt = (f"Over the fortnight (C1):\n  step-5 > 248 V: {(J1.vmax_pre > 248).sum():,} min\n"
           f"  final > 248 V: {(J1.vmax_fin > 248).sum()} min\n"
           f"  gap median {q[0]:.2f} V,\n  95th pct {q[1]:.2f} V\n  r(gap, curtailed) = {r:.2f}\n\n"
           "(d) replays the shared front\nend on each voltage record;\nreplayed on step-5 voltages\nit reproduces C3's logged\nstate at every minute.")
    axg.text(-0.15, 0.55, txt, va="top", fontsize=6.6, color=INK, linespacing=1.25, transform=axg.transAxes)
    save(fig, out, "Fig5_reading_point_artefact")
    return {"r": r, "gap_q": q.tolist(), "ov": {f"{c} {l.replace(chr(10), ' ')}": int(v) for c, l, v in vals},
            "pre_gt_248": int((J1.vmax_pre > 248).sum()), "fin_gt_248": int((J1.vmax_fin > 248).sum()),
            "n_vw": int(vw.sum())}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True, type=Path)
    ap.add_argument("--kpis", required=True, type=Path)
    ap.add_argument("--code", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    style()
    KP = pd.read_csv(a.kpis)
    runs = {k: load_run(a.results, f"CH5R11_{k}_w2") for k in
            ("C2_pv1_src7", "C2P_pv1_src7", "C3_pv1_src7", "C1_pv9_src25", "C3_pv9_src25")}
    Kmat = json.loads((a.code / "K_probe_src7_pv1.json").read_text())["K"]
    report = {}
    fig1(KP, a.out)
    report["fig2"] = fig2(KP, runs, a.out)
    report["fig3_block_means"], report["fig3_schedule_spread_kw"] = fig3(runs, a.out)
    report["fig4"], report["fig4_recon_max_err_V"] = fig4(runs["C3_pv1_src7"], Kmat, a.out)
    report["fig5"] = fig5(runs["C1_pv9_src25"], runs["C3_pv9_src25"], a.code, a.out)
    (a.out / "figure_numbers.json").write_text(json.dumps(report, indent=1, default=float))
    print(json.dumps(report, indent=1, default=float))


if __name__ == "__main__":
    main()

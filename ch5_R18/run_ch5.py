"""run_ch5.py - The only entry point for Chapter 5 co-simulation runs.

    python run_ch5.py --controller C2 --pv-scale 6 --source 7 [--smoke]
    python run_ch5.py --gate2-reference --smoke                 (Gate 2a)
    python run_ch5.py --controller C0 --features off --smoke    (Gate 2a)
    python run_ch5.py --controller C0 --source stiff --pv-scale 1 --probe-every 5 --smoke
    python run_ch5.py --controller C2 --source 7 --pv-scale 6 --weeks 2   (two logged weeks)
                                                                (Block E)
    python run_ch5.py --controller C4 --source 7 --pv-scale 1 --weeks 2 --period feb   (R15)
    python run_ch5.py --controller C3 --source 7 --pv-scale 1 --weeks 2 --sensing post (R14)

One run per process (the Enterprise 1 wrapper does not dispose its FMUs).
Before anything is simulated this script:
  1. verifies the release (ch5_guard) and every input it reads by SHA-256:
     g2b_engine.py, vr_config_week.py, Innovation Campus.dss, the F_b
     workbook (C3 runs);
  2. loads the engine from the verified file only (no search, no fallback);
  3. pre-imports the two twin wrapper modules exactly as the engine would
     (engine's own _import_sf_module, same order, same directories) and
     verifies the files Python actually loaded against the manifest's
     runtime_modules - including Simulation_function_E1.py 0674fc5e...;
  4. applies vr_config_week.apply() for the PV scale and source condition,
     then the Chapter 3 baseline mode tables (adapter);
  5. refuses to overwrite an existing result.
After the run it writes <run>_ch5log.csv and <run>_meta.json beside the
engine's <run>_results.csv.

Sources (R3, corrected):
  stiff = the as-built network: the .dss file defines no source impedance, so
          OpenDSS's default applies; this is the network Chapters 3 and 4
          validated and characterised. Only the Vsource edit is suppressed;
          PV scaling and inverter oversizing are applied as in every scenario.
  25    = ASSUMED weak source, 25/26 MVA, 1.00 pu (the conference "normal",
          previously mislabelled "as modelled")
  15    = ASSUMED intermediate, 15/16 MVA, 0.985 pu (proposal design choice)
  7     = ASSUMED N-1, 7/8 MVA, 0.97 pu
The source parameters actually in force are read back from OpenDSS and
recorded in every run's metadata.

EV seed (R11): --ev-seed N draws EV sessions with seed N (Block D); the
default 42 is the engine's own seed and changes nothing; other seeds add the
suffix _evsN to the run name.

Horizon fixes (R8): every run's responsive-load jitter is built on a fixed
one-year horizon and every run declares the FMU stop at 15 days, so results
over shared days do not depend on the run length (Gate W).

Comparators (R9): C2 is the conference ladder as published (battery target
replaces the TOU command); C2P (C2+) is the same ladder applied additively on
the TOU command (vr_c2plus.py). Both run on the weak-source cells only.

C3-RLS (R10): C3 plus a one-number online correction of the shared source
term (vr_c3_rls.py); runs only on measured weak-source cells, like C3.

Run window (R7): one spin-up day (Sun 1 Jan 2023) and --weeks logged weeks
from Mon 2 Jan. --weeks 1 keeps the original names; --weeks 2 (Mon 2 to
Sun 15 Jan) adds the suffix _w2. Expectations E1-E8 are scored on week 1;
week 2 is the declared replication (EXPECTATIONS_REGISTER.md).

Scenario rule (decision B, author, 2 Oct 2026): the as-built network
('stiff') runs C0 and C1 ONLY. Its buses sit near 250 V around the clock,
above the conference action threshold (248 V), so C2/C3 would be held in the
overvoltage state permanently; the comparison of C2 and C3 runs on the
assumed weak-source cells, where the thresholds were designed.

Periods (R15): every run starts on Sun 1 Jan 2023, minute 0. The twins'
HVAC FMUs cannot start later: the wrappers initialise them at time 0
whatever start is requested, and the SBRC HVAC FMU then fails (author's
fmu_start_test.py, 8 Oct 2026; R14's December and June start days are
withdrawn). Only the period's two weeks are logged:
  jan (default) logged from Mon 2 Jan 2023: the development fortnight;
                1 spin-up day, FMUs declared to 15 days (unchanged from R11)
  feb           logged from Mon 23 Jan 2023: the summer test fortnight
                (23 Jan-5 Feb); 22 lead-in days, FMUs declared to 36 days
  jun           logged from Mon 19 Jun 2023: the winter test fortnight
                (19 Jun-2 Jul); 169 lead-in days, FMUs declared to 183 days
The declared FMU stop is fixed per period (its two-week stop day), so every
run compared within a period declares the same stop (the Gate W rule).
Profiles are built from day 0 and indexed by absolute minute, so SIM_DAYS is
the stop day. feb and jun add _feb / _jun to the name.

Sensing (R14): --sensing pre gives the supervisory core the step-5 voltages
(R11 behaviour, before Layer 1 is re-applied); post gives it the previous
minute's final voltages (adapter H3). C2, C2P and C3* default to pre; post
adds _sp to the name. C4, C4xF, C4xZ, C4xP, C4xM and C4OPT always use post; C4xS is
C4 with pre sensing (the sensing ablation). C0 and C1 have no front end.

C4 (R14, vr_c4.py): the G2B controller and its paper ablation ladder:
  C4    full design            C4xS  sensing before Layer 1
  C4xF  no schedule feed-forward   C4xZ  C3's undervoltage sizing
  C4xP  no PV curtailment recovery C4OPT the same problem solved exactly
                                       each minute (MILP, scipy >= 1.9)
  C4xM  (R16) the one-class lever order of R14 and R15: EV limiting and
        responsive load ranked with the batteries (C4 and the other kinds
        put them in cost class 2, after storage and thermal levers)
C4 kinds run only on measured cells, like C3. They use the R16 cost classes,
so --ev-cost-class applies to C3 only and is refused for a C4 kind.

R17 (author, 25 Oct 2026: the 74 runs of the R17 plan of 22 Oct, plus the
closed-loop validation of the Chapter 4 surface). Every new option is off by
default, and a run with every option at its default follows the R16 code
path exactly (carry-over block G17):
  --source 9, 11  ASSUMED intermediate sources, 9/10 and 11/12 MVA, with the
                  feeder-head voltage interpolated linearly in MVA between the
                  7 MVA (0.97 pu) and 15 MVA (0.985 pu) cells: 0.97375 and
                  0.9775 pu (author's choice, 25 Oct 2026). C3 and C4 need a
                  registered measured matrix for the cell (probe block KP).
  --uv-target V   undervoltage action threshold of C3 (front end v_act_lo_v)
                  and C4 (v_uv_v, and its front end); 222 V is the R16 value.
  --k-scale s, --k-perturb f, --k-seed n
                  the controller's sensitivity matrix is the registered matrix
                  with every finite element multiplied by s x (1 + u), u drawn
                  uniformly in [-f, f] per element (numpy default_rng(n), sorted
                  bus then lever order). The dispatch-accuracy log (dv_pred)
                  keeps the registered matrix. C3 and C4 kinds only.
  --v-noise-sd V, --v-noise-seed n
                  Gaussian noise on the voltages the supervisory core reads
                  (ch5_adapter). Supervisory kinds only.
  --v-age-min n   age of the voltages (and of C4's curtailment record) the core
                  reads, post sensing only; 1 is the R14 to R16 value.
  FS kinds (block FS, what each part of F_b contributes):
     C4xN, C4OPTxN  F_b without state conditioning (fb_variants.StateBlindSurface)
     C4xR, C4OPTxR  F_b without its refusal rule (fb_variants.PermissiveSurface)
     C4xB, C4OPTxB  F_b's accuracy band not used (C3Config.no_band, as C3b)
     C4xH, C4OPTxH  no HVAC levers (C3Config.enable_hvac False)
  C1P --fv-schedule ID
                  block FV: C1 plus the HVAC events of the registered schedule
                  fv_schedule_<ID>.json (fv_schedule.py, FV_REGISTRATION.md).
  Name suffixes, only for non-default values: _uv<V>, _ks<s>, _kp<f>s<n>,
  _vn<V> (and s<n> for a seed other than 1), _age<n>, _<ID> for C1P.

R18 (author, 1 Nov 2026: the top-up campaign of the Q1 paper plan, with the
locational ablation). Two kinds of C4 are added; every earlier kind, option
and name is unchanged (carry-over gate G18R and test_r18 S8):
  C4xL           C4 without locational differentiation: in the controller's
                 copy of the matrix, every finite element of a bus's row is
                 replaced by that row's mean (location_blind_k), so every
                 lever has the same effect at a given bus and each bus keeps
                 its mean sensitivity. C3a (R11) used one mean for the whole
                 matrix, which also changes the gain; block R tests gain. The
                 dispatch-accuracy log keeps the registered matrix.
  C4v5, C4OPTv5  C4 and C4-OPT with version 5 of the Chapter 4 surface
                 (fb_query_v5.py, Fb_Lookup_Table_v5.xlsx) and the analog
                 forecast of Enterprise 1's reference demand (ent1_forecast.py,
                 vr_c4_v5.py). Each run also writes <run>_fclog.csv (every
                 forecast the controller made) and meta["ent1_forecast"].

Sensitivity matrices (R4): one MEASURED matrix per (source, PV) cell, from
the Block E probe runs, shipped and hash-registered (manifest k_matrices).
Selection is by EXACT cell, e.g. src25_pv6; there is no interpolation and no
borrowing between cells. C3 refuses any unregistered cell. Every run's
dispatch-accuracy log (dv_pred) uses its own cell's matrix when registered,
otherwise the Chapter 4 matrix, and the metadata records which.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import importlib.util
import json
import os
import platform
import sys
import time
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

FS_KINDS = ("C4xN", "C4xR", "C4xB", "C4xH", "C4OPTxN", "C4OPTxR", "C4OPTxB", "C4OPTxH")   # R17
L_KINDS = ("C4xL",)                                                                       # R18
V5_KINDS = ("C4v5", "C4OPTv5")                                                            # R18
CONTROLLERS = ("C0", "C1", "C2", "C2P", "C3", "C3a", "C3b", "C3c", "C3d", "C3RLS",
               "C4", "C4xS", "C4xF", "C4xZ", "C4xP", "C4xM", "C4OPT") + FS_KINDS + ("C1P",) \
    + L_KINDS + V5_KINDS
C4_KINDS = ("C4", "C4xS", "C4xF", "C4xZ", "C4xP", "C4xM", "C4OPT") + FS_KINDS + L_KINDS + V5_KINDS
DEFAULT_UV_TARGET_V = 222.0          # vr_frontend.FrontEndConfig.v_act_lo_v = vr_c4.C4Config.v_uv_v
DEFAULT_NOISE_SEED = 1
DEFAULT_V_AGE_MIN = 1
# R15. period -> (first logged day index, day 0 = Sun 1 Jan 2023; its label;
# name suffix; declared FMU stop in days = the period's two-week stop day).
# Every run starts at minute 0 (see the module docstring).
PERIODS = {"jan": (1, "Mon 2 Jan 2023", "", 15),
           "feb": (22, "Mon 23 Jan 2023", "_feb", 36),
           "jun": (169, "Mon 19 Jun 2023", "_jun", 183)}
SOURCES = {"stiff": ("normal", None, True), "25": ("normal", None, False),
           "15": ("normal", (15.0, 16.0, 0.985), False),
           "7": ("contingency", None, False),
           # R17: pu interpolated linearly in MVA between 7 (0.97) and 15 (0.985)
           "9": ("normal", (9.0, 10.0, 0.97375), False),
           "11": ("normal", (11.0, 12.0, 0.9775), False)}


def parse_args():
    ap = argparse.ArgumentParser(description="Chapter 5 run driver")
    ap.add_argument("--controller", choices=CONTROLLERS)
    ap.add_argument("--gate2-reference", action="store_true",
                    help="plain TOU controller with no adapter hooks (Gate 2a)")
    ap.add_argument("--pv-scale", type=float, default=6.0)
    ap.add_argument("--source", choices=list(SOURCES), default="25")
    ap.add_argument("--features", choices=("on", "solve", "off"), default="on")
    ap.add_argument("--probe-every", type=int, default=0,
                    help="Block E: probe every N logged minutes (C0 only)")
    ap.add_argument("--ev-cost-class", type=int, choices=(0, 1), default=1,
                    help="C3 only: 1 = EV limiting costed (default), 0 = free")
    ap.add_argument("--smoke", action="store_true",
                    help="1 warm-up day + 1 logged day")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--weeks", type=int, choices=(1, 2), default=1,
                    help="logged weeks of the period (jan: 2 = Mon 2 to Sun 15 Jan 2023; see --period)")
    ap.add_argument("--ev-seed", type=int, default=42,
                    help="EV session seed (Block D replicates); 42 = engine default, no name suffix")
    ap.add_argument("--replicate", type=int, default=1,
                    help="replicate index >= 2 for a deliberate repeat run (name suffix _repN)")
    ap.add_argument("--period", choices=tuple(PERIODS), default="jan",
                    help="jan = 2-15 Jan 2023 (development); feb = 23 Jan-5 Feb 2023 (summer test); "
                         "jun = 19 Jun-2 Jul 2023 (winter test); every run starts on 1 Jan")
    ap.add_argument("--sensing", choices=("pre", "post"), default=None,
                    help="C2/C2P/C3*: pre (default, R11) or post (suffix _sp); fixed for C4 kinds")
    # R17
    ap.add_argument("--uv-target", type=float, default=None,
                    help="C3/C4 kinds: undervoltage action threshold in V (default 222, suffix _uv<V>)")
    ap.add_argument("--k-scale", type=float, default=1.0,
                    help="C3/C4 kinds: controller matrix x this factor (suffix _ks<s>)")
    ap.add_argument("--k-perturb", type=float, default=0.0,
                    help="C3/C4 kinds: per-element factor 1+u, u uniform in [-f, f] (suffix _kp<f>s<seed>)")
    ap.add_argument("--k-seed", type=int, default=1, help="seed of --k-perturb")
    ap.add_argument("--v-noise-sd", type=float, default=0.0,
                    help="supervisory kinds: voltage noise sd in V on what the core reads (suffix _vn<V>)")
    ap.add_argument("--v-noise-seed", type=int, default=DEFAULT_NOISE_SEED, help="seed of --v-noise-sd")
    ap.add_argument("--v-age-min", type=int, default=DEFAULT_V_AGE_MIN,
                    help="post sensing: age in minutes of the voltages the core reads (default 1, suffix _age<n>)")
    ap.add_argument("--fv-schedule", default=None,
                    help="C1P only: id of a registered schedule fv_schedule_<ID>.json (block FV)")
    a = ap.parse_args()
    if bool(a.controller) == bool(a.gate2_reference):
        ap.error("give exactly one of --controller or --gate2-reference")
    if a.gate2_reference and a.features != "on":
        ap.error("--gate2-reference uses no adapter; do not pass --features")
    if a.probe_every and (a.controller != "C0" or a.features == "off"):
        ap.error("--probe-every needs --controller C0 with --features on or solve")
    if a.replicate < 1:
        ap.error("--replicate must be >= 1")
    if a.smoke and a.weeks != 1:
        ap.error("--smoke and --weeks are exclusive (smoke is one logged day)")
    if a.controller or a.gate2_reference:
        err = sensing_error(a.controller or "GATE2REF", a.sensing)
        if err:
            ap.error(err)
    if a.controller in C4_KINDS and a.ev_cost_class != 1:
        ap.error(f"--ev-cost-class applies to C3 only; {a.controller} uses the R16 cost classes")
    if a.controller or a.gate2_reference:
        err = r17_option_error(a.controller or "GATE2REF", a.sensing, a.uv_target, a.k_scale,
                               a.k_perturb, a.v_noise_sd, a.v_age_min, a.fv_schedule, a.probe_every,
                               a.k_seed, a.v_noise_seed)
        if err:
            ap.error(err)
    return a


def r17_option_error(kind, sensing, uv_target, k_scale, k_perturb, v_noise_sd, v_age_min,
                     fv_schedule, probe_every=0, k_seed=1, v_noise_seed=DEFAULT_NOISE_SEED):
    """Which R17 options a controller kind accepts (None when the call is valid).
    Values must be finite and must survive the run name's %g formatting, so
    that two different runs can never share a name; a seed is accepted only
    with the option it seeds."""
    import math
    for nm, v in (("--uv-target", uv_target), ("--k-scale", k_scale), ("--k-perturb", k_perturb),
                  ("--v-noise-sd", v_noise_sd)):
        if v is not None and (not math.isfinite(v) or float(f"{v:g}") != float(v)):
            return f"{nm} {v!r}: give a finite value with at most 6 significant digits"
    if k_seed != 1 and k_perturb == 0.0:
        return "--k-seed applies only with --k-perturb"
    if v_noise_seed != DEFAULT_NOISE_SEED and v_noise_sd == 0.0:
        return "--v-noise-seed applies only with --v-noise-sd"
    k_kind = kind.startswith(("C3", "C4")) and kind != "C3RLS"
    if uv_target is not None and not k_kind:
        return f"--uv-target applies to C3 and C4 kinds, not {kind}"
    if uv_target is not None and not (200.0 <= uv_target <= 240.0):
        return "--uv-target must lie between 200 and 240 V"
    if (k_scale != 1.0 or k_perturb != 0.0) and not k_kind:
        return f"--k-scale and --k-perturb apply to C3 and C4 kinds (not C3RLS), not {kind}"
    if k_scale <= 0 or not (0.0 <= k_perturb < 1.0):
        return "--k-scale must be > 0 and --k-perturb in [0, 1)"
    supervisory = kind not in ("C0", "C1", "C1P", "GATE2REF")
    if v_noise_sd < 0:
        return "--v-noise-sd must be >= 0"
    if v_noise_sd > 0 and not supervisory:
        return f"--v-noise-sd applies to supervisory controllers, not {kind}"
    if v_age_min < 1:
        return "--v-age-min must be >= 1"
    if v_age_min != DEFAULT_V_AGE_MIN and (not supervisory or sensing_of(kind, sensing) != "post"):
        return f"--v-age-min applies to post sensing only ({kind} uses {sensing_of(kind, sensing)})"
    if (kind == "C1P") != (fv_schedule is not None):
        return "C1P needs --fv-schedule, and --fv-schedule applies to C1P only"
    if kind == "C1P" and probe_every:
        return "C1P does not probe"
    return None


def perturbed_k(K: dict, scale: float = 1.0, frac: float = 0.0, seed: int = 1) -> dict:
    """R17 robustness block: the controller's copy of a sensitivity matrix.
    Every finite element is multiplied by scale x (1 + u), u ~ U[-frac, frac]
    drawn per element in sorted bus, then sorted lever order (one draw for
    every element, finite or not, so the draws do not depend on which are
    missing). scale 1 and frac 0 return an unmodified deep copy."""
    import copy
    import math
    import numpy as np
    out = copy.deepcopy(K)
    if float(scale) == 1.0 and float(frac) == 0.0:
        return out
    rng = np.random.default_rng(int(seed)) if frac > 0 else None
    for b in sorted(out["K"]):
        for lev in sorted(out["K"][b]):
            u = float(rng.uniform(-frac, frac)) if rng is not None else 0.0
            x = out["K"][b][lev]
            if x is not None and not math.isnan(x):
                out["K"][b][lev] = x * scale * (1.0 + u)
    return out


def location_blind_k(K: dict) -> dict:
    """R18 block L: the controller's copy of a matrix without locational
    differentiation. Every finite element of a bus's row is replaced by the
    mean of that row's finite elements; missing elements stay missing. Each
    bus keeps its mean sensitivity (the controller's gain), and every lever
    has the same effect at that bus."""
    import copy
    import math
    out = copy.deepcopy(K)
    for b in sorted(out["K"]):
        fin = [x for x in out["K"][b].values() if x is not None and not math.isnan(x)]
        if not fin:
            continue
        mean = sum(fin) / len(fin)
        for lev in out["K"][b]:
            x = out["K"][b][lev]
            if x is not None and not math.isnan(x):
                out["K"][b][lev] = mean
    return out


def sensing_of(kind: str, requested=None) -> str:
    """The sensing a run uses: 'none' (no front end), 'pre' or 'post'."""
    if kind in ("C0", "C1", "C1P", "GATE2REF"):
        return "none"
    if kind == "C4xS":
        return "pre"
    if kind in C4_KINDS:
        return "post"
    return requested or "pre"


def capture_final_for(kind: str, sensing: str) -> bool:
    """Whether the adapter must capture final voltages and curtailment (hooks
    H3 and H4): post sensing, or any C4 kind (C4xS also needs last minute's
    curtailment). Used by main() and by test_r14_driver.py."""
    return sensing == "post" or kind in C4_KINDS


def sensing_error(kind: str, requested):
    if requested is None:
        return None
    if kind in ("C0", "C1", "C1P", "GATE2REF"):
        return f"--sensing does not apply to {kind} (no supervisory front end)"
    if kind in C4_KINDS and requested != sensing_of(kind):
        return (f"{kind} is defined with {sensing_of(kind)} sensing; use C4 (post) or "
                f"C4xS (pre) instead of --sensing {requested}")
    return None


DEFAULT_EV_SEED = 42      # g2b_engine.EVFleetModel default


def run_tag(release: str, kind: str, pv_scale: float, source: str, weeks: int, smoke: bool,
            features: str = "on", probe_every: int = 0, ev_seed: int = DEFAULT_EV_SEED,
            replicate: int = 1, period: str = "jan", sensing=None,
            uv_target=None, k_scale: float = 1.0, k_perturb: float = 0.0, k_seed: int = 1,
            v_noise_sd: float = 0.0, v_noise_seed: int = DEFAULT_NOISE_SEED,
            v_age_min: int = DEFAULT_V_AGE_MIN, fv_schedule=None) -> str:
    """The run name. Single definition, used by this driver and campaign_runner.py.
    R14 added the period suffix and _sp for post sensing on a controller
    whose default is pre (R15 periods: _feb, _jun); jan runs with default
    sensing keep the R11 names. R17 suffixes (non-default values only), after
    _probe and before _rep: _uv<V>, _ks<s>, _kp<f>s<seed>, _vn<V>[s<seed>],
    _age<n>, _<schedule id>."""
    tag = f"CH5{release.split('-')[-1]}_{kind}_pv{float(pv_scale):g}_src{source}"
    tag += window(weeks, smoke, period)[3]
    if kind not in C4_KINDS and sensing_of(kind, sensing) == "post":
        tag += "_sp"
    tag += f"_evs{int(ev_seed)}" if int(ev_seed) != DEFAULT_EV_SEED else ""
    tag += {"off": "_featoff", "solve": "_featsolve", "on": ""}[features]
    tag += f"_probe{probe_every}" if probe_every else ""
    if uv_target is not None and float(uv_target) != DEFAULT_UV_TARGET_V:
        tag += f"_uv{float(uv_target):g}"
    tag += f"_ks{float(k_scale):g}" if float(k_scale) != 1.0 else ""
    tag += f"_kp{float(k_perturb):g}s{int(k_seed)}" if float(k_perturb) != 0.0 else ""
    if float(v_noise_sd) != 0.0:
        tag += f"_vn{float(v_noise_sd):g}" + (f"s{int(v_noise_seed)}" if int(v_noise_seed) != DEFAULT_NOISE_SEED else "")
    tag += f"_age{int(v_age_min)}" if int(v_age_min) != DEFAULT_V_AGE_MIN else ""
    tag += f"_{fv_schedule}" if fv_schedule else ""
    tag += f"_rep{replicate}" if replicate > 1 else ""
    return tag


def install_ev_seed(cosim, seed: int):
    """Draw EV sessions with another seed (Block D). Only called when the seed
    differs from the engine default, so default runs are untouched."""
    base = cosim.EVFleetModel

    class SeededEVFleetModel(base):
        def __init__(self, *args, **kw):
            kw["seed"] = int(seed)
            super().__init__(*args, **kw)
    cosim.EVFleetModel = SeededEVFleetModel


def window(weeks: int, smoke: bool, period: str = "jan"):
    """(simulated days, stop minute, log-from minute, name suffix).
    Every run starts at minute 0 (R15); simulated days = the stop day. For
    jan the values are those of R11 (1 spin-up day)."""
    first, _label, psuf, _fd = PERIODS[period]
    if smoke:
        if weeks != 1:
            raise ValueError("smoke runs have one logged day")
        return first + 1, (first + 1) * 1440, first * 1440, "_smoke" + psuf
    days = first + 7 * int(weeks)
    return days, days * 1440, first * 1440, ("" if weeks == 1 else f"_w{int(weeks)}") + psuf


def start_minute(period: str = "jan") -> int:
    """First simulated minute: 0 for every period (R15; the twins cannot start later)."""
    return 0


def fmu_declared_days(period: str = "jan") -> int:
    """Declared FMU stop for every run of a period: its two-week stop day (R15)."""
    return PERIODS[period][3]


def scenario_error(kind: str, source: str):
    """Decision B: the as-built anchor runs C0 and C1 only."""
    if source == "stiff" and (kind in ("C2", "C2P", "C1P") or kind.startswith(("C3", "C4"))):
        return ("[ch5] ABORT: the as-built network ('stiff') runs C0 and C1 only "
                "(decision B, 2 Oct 2026). Its buses sit near 250 V all day, above the "
                "248 V action threshold, so C2/C3 would be permanently engaged.")
    return None


def select_k(m: dict, source: str, pv_scale: float, kind: str):
    """Exact-cell sensitivity-matrix selection (R4). Returns
    (cell, registry entry or None, matrix path, error message or None).
    C3 and C4 variants require a registered (measured) cell; other controllers
    fall back to the Chapter 4 matrix for dv_pred logging only."""
    cell = f"src{source}_pv{float(pv_scale):g}"
    kreg = m.get("k_matrices", {}).get(cell)
    if kind.startswith(("C3", "C4")) and kreg is None:
        return cell, None, None, (
            f"[ch5] ABORT: release {m['release']} registers no MEASURED sensitivity "
            f"matrix for cell {cell}. Registered cells: {sorted(m.get('k_matrices', {}))}. "
            f"C3 and C4 run only on measured cells.")
    return cell, kreg, HERE / (kreg["file"] if kreg else "K_matrix.json"), None


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def twin_check(df, sf_mods: dict):
    """(record, failure text or None). A run whose twin failed anywhere,
    including the lead-in of a feb or jun run, is INVALID (R15): the
    wrapper's own "FMU died" flag (the engine only prints it), or a zone
    temperature frozen or missing in the logged rows (registered rule N12,
    ch5_analysis.twin_freeze)."""
    twin = {"fmu_dead": {k: bool(getattr(md, "_fmu_dead", False)) for k, md in sf_mods.items()}}
    try:
        if df is not None and len(df):
            import ch5_analysis as _an
            twin.update(_an.twin_freeze(df))
    except Exception as exc:                                         # pragma: no cover
        twin["check_error"] = f"{type(exc).__name__}: {exc}"
    if any(twin["fmu_dead"].values()) or twin.get("frozen_from") is not None:
        return twin, (f"INVALID: building twin failed (FMU died: {twin['fmu_dead']}; "
                      f"zone temperature frozen or missing from minute {twin.get('frozen_from')})")
    return twin, None


def build_core(kind: str, cosim, hooks, m: dict, k_file, ev_cost_class: int = 1,
               uv_target=None, k_scale: float = 1.0, k_perturb: float = 0.0, k_seed: int = 1):
    """Supervisory core, sensitivity matrix and recorded configuration for a
    controller kind (R14: moved out of main() unchanged, so the driver's own
    construction can be tested against the mock engine; test_r14_driver.py).
    Returns (core, K, ctrl_cfg); core and K are None for C0, C1 and C1P.
    K is always the registered matrix (it feeds the dispatch-accuracy log);
    R17: the core receives perturbed_k(K, k_scale, k_perturb, k_seed), which
    is a plain copy at the defaults, and uv_target (None = 222 V) sets the
    undervoltage threshold of C3 and C4. Raises RuntimeError when a C4-OPT
    kind lacks scipy.optimize.milp."""
    ctrl_cfg = {}
    core, K = None, None
    fe_uv = {} if uv_target is None else {"v_act_lo_v": float(uv_target)}
    k_pert = {"scale": float(k_scale), "perturb_frac": float(k_perturb), "seed": int(k_seed)}
    if kind in ("C2", "C2P"):
        from vr_frontend import FrontEndConfig, ConditioningConfig
        from vr_c2 import C2Controller, LadderConfig
        from vr_c2plus import C2PlusController
        lad = LadderConfig(occ_start_h=cosim.CAMPUS_OCC_START_H,
                           occ_end_h=cosim.CAMPUS_OCC_END_H,
                           t_comfort_hi=cosim.T_COMFORT_HIGH,
                           t_comfort_lo=cosim.T_COMFORT_LOW,
                           timestep_min=float(cosim.TIMESTEP_MIN),
                           background_rule="tou_shadow")
        fe = FrontEndConfig(pu_base_v_ln=cosim.PU_BASE_V_LN,
                            v_stat_lo=cosim.V_LIMIT_LOWER,
                            v_stat_hi=cosim.V_LIMIT_UPPER)
        zt = lambda: [hooks.twin.get("SBRC", {}).get("T_zone_C"),
                      hooks.twin.get("Ent1", {}).get("T_zone_C")]
        cls = C2PlusController if kind == "C2P" else C2Controller
        core = cls(lad, fe, ConditioningConfig(), zone_temps=zt)
        ctrl_cfg = {"ladder": asdict(lad), "front_end": asdict(fe),
                    "battery_composition": "additive on TOU (C2+)" if kind == "C2P"
                                           else "replaces TOU (conference)"}
    elif kind.startswith("C3"):
        from fb_query import FbSurface
        from vr_frontend import FrontEndConfig, ConditioningConfig
        from vr_c3 import C3Controller, C3Config, load_k
        c3 = C3Config(occ_start_h=cosim.CAMPUS_OCC_START_H,
                      occ_end_h=cosim.CAMPUS_OCC_END_H,
                      t_comfort_hi=cosim.T_COMFORT_HIGH,
                      t_comfort_lo=cosim.T_COMFORT_LOW,
                      ev_cost_class=ev_cost_class,
                      no_locational=kind == "C3a", no_band=kind == "C3b",
                      no_refusal=kind == "C3c", ladder_order=kind == "C3d")
        fe = FrontEndConfig(pu_base_v_ln=cosim.PU_BASE_V_LN,
                            v_stat_lo=cosim.V_LIMIT_LOWER,
                            v_stat_hi=cosim.V_LIMIT_UPPER, **fe_uv)
        surf = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", m))
        K = load_k(k_file)                              # measured cell (checked above)
        if kind == "C3RLS":
            from vr_c3_rls import C3RLSController, RLSConfig
            rcfg = RLSConfig()
            core = C3RLSController(c3, fe, ConditioningConfig(), surf, K, rls=rcfg)
        else:
            core = C3Controller(c3, fe, ConditioningConfig(), surf, perturbed_k(K, k_pert["scale"], k_pert["perturb_frac"], k_pert["seed"]))
        ctrl_cfg = {"c3": asdict(c3), "front_end": asdict(fe)}
        if kind == "C3RLS":
            ctrl_cfg["rls"] = asdict(rcfg)
    elif kind in C4_KINDS:
        from fb_query import FbSurface
        from vr_frontend import FrontEndConfig, ConditioningConfig
        from vr_c3 import C3Config, load_k
        from vr_c4 import C4Controller, C4Config
        from fb_variants import wrap
        base, letter = (kind[:-2], kind[-1]) if kind in FS_KINDS else (kind, "")
        if kind in L_KINDS:                                       # R18: C4 without locational sensitivities
            base = "C4"
        elif kind in V5_KINDS:                                    # R18: C4 / C4-OPT with F_b v5 and forecast
            base = kind[:-2]
        if base == "C4OPT":
            import scipy
            sv = tuple(int(x) for x in scipy.__version__.split(".")[:2])
            if sv < (1, 9):
                raise RuntimeError(f"[ch5] ABORT: C4OPT needs scipy >= 1.9 (scipy.optimize.milp); "
                                   f"found {scipy.__version__}")
        c3 = C3Config(occ_start_h=cosim.CAMPUS_OCC_START_H,
                      occ_end_h=cosim.CAMPUS_OCC_END_H,
                      t_comfort_hi=cosim.T_COMFORT_HIGH,
                      t_comfort_lo=cosim.T_COMFORT_LOW,
                      ev_cost_class=ev_cost_class,
                      no_band=letter == "B", enable_hvac=letter != "H")       # R17 FS kinds
        c4_uv = {} if uv_target is None else {"v_uv_v": float(uv_target)}
        c4 = C4Config(feedforward=kind != "C4xF", full_sizing=kind != "C4xZ",
                      pv_recovery=kind != "C4xP", optimal=base == "C4OPT",
                      pv_restore=sensing_of(kind) == "post",
                      service_last=kind != "C4xM", **c4_uv)
        fe = FrontEndConfig(pu_base_v_ln=cosim.PU_BASE_V_LN,
                            v_stat_lo=cosim.V_LIMIT_LOWER,
                            v_stat_hi=cosim.V_LIMIT_UPPER, **fe_uv)
        K = load_k(k_file)                              # measured cell (checked above)
        if kind in V5_KINDS:                            # R18 block V5
            from fb_query_v5 import FbSurface as FbSurfaceV5
            from vr_c4_v5 import C4RefController
            from ent1_forecast import ForecastConfig
            surf = FbSurfaceV5.load(ch5_guard.input_path("Fb_Lookup_Table_v5.xlsx", m))
            fc_cfg = ForecastConfig()
            core = C4RefController(c3, c4, fe, ConditioningConfig(), surf,
                                   perturbed_k(K, k_pert["scale"], k_pert["perturb_frac"], k_pert["seed"]),
                                   fc_cfg=fc_cfg)
        elif kind in L_KINDS:                           # R18 block L
            surf = wrap(FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", m)), letter)
            core = C4Controller(c3, c4, fe, ConditioningConfig(), surf,
                                location_blind_k(perturbed_k(K, k_pert["scale"], k_pert["perturb_frac"], k_pert["seed"])))
        else:
            surf = wrap(FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", m)), letter)
            core = C4Controller(c3, c4, fe, ConditioningConfig(), surf, perturbed_k(K, k_pert["scale"], k_pert["perturb_frac"], k_pert["seed"]))
        ctrl_cfg = {"c3": asdict(c3), "c4": asdict(c4), "front_end": asdict(fe)}
        if kind in V5_KINDS:
            ctrl_cfg["fb_version"] = 5
            ctrl_cfg["ent1_forecast"] = asdict(fc_cfg)
        if kind in L_KINDS:
            ctrl_cfg["locational"] = "none: each bus row of the controller's matrix = its mean over the levers (location_blind_k)"
        if letter:
            ctrl_cfg["fb_variant"] = getattr(surf, "variant", "F_b") if letter in "NR" else \
                {"B": "no band (C3Config.no_band)", "H": "no HVAC levers (C3Config.enable_hvac False)"}[letter]
    if core is not None and kind != "C3RLS" and kind not in ("C2", "C2P"):
        ctrl_cfg["k_controller"] = dict(k_pert, sha256_of_values=_k_digest(core.K))
    return core, K, ctrl_cfg


def _k_digest(Kd: dict) -> str:
    """SHA-256 of a controller's matrix values (bus -> lever -> pu/kW), for the run record."""
    import hashlib
    txt = json.dumps({b: {l: (None if v != v else repr(float(v))) for l, v in sorted(r.items())}
                      for b, r in sorted(Kd.items())}, sort_keys=True)
    return hashlib.sha256(txt.encode("utf-8")).hexdigest()


def main() -> int:
    a = parse_args()
    m = ch5_guard.require(__file__, inputs=("g2b_engine.py", "vr_config_week.py",
                                            "Innovation Campus.dss"))
    t_start = time.time()

    # --- 2. engine from the verified file only
    eng_path = ch5_guard.input_path("g2b_engine.py", m)
    cosim = load_module("g2b_engine", eng_path)
    if not hasattr(cosim, "PU_BASE_V_LN"):
        print("[ch5] ABORT: engine lacks PU_BASE_V_LN marker")
        return 2
    dss_path = ch5_guard.input_path("Innovation Campus.dss", m)
    if Path(cosim.DSS_FILE_PATH).resolve() != dss_path.resolve():
        print(f"[ch5] ABORT: engine reads {cosim.DSS_FILE_PATH}, "
              f"registered DSS is {dss_path}")
        return 2

    # --- 3. twin wrapper modules: pre-import in engine order, verify
    loaded, sf_mods = {}, {}
    for modname, sdir in ((cosim.SBRC_SF_MODULE, cosim.SBRC_SF_DIR),
                          (cosim.ENT1_SF_MODULE, cosim.ENT1_SF_DIR)):
        mod = cosim._import_sf_module(modname, sdir)
        if mod is None:
            print(f"[ch5] ABORT: could not import {modname} from {sdir}")
            return 2
        f = Path(mod.__file__).resolve()
        h = ch5_guard.sha256(f)
        want = m["runtime_modules"][modname]["sha256"]
        if h != want:
            print(f"[ch5] ABORT: {modname} loaded from {f} has sha256 "
                  f"{h[:12]}..., release requires {want[:12]}... "
                  f"({m['runtime_modules'][modname]['what']})")
            return 2
        loaded[modname] = {"file": str(f), "sha256": h}
        sf_mods[modname] = mod
    print("[ch5] twin wrapper modules verified: "
          + ", ".join(f"{k} {v['sha256'][:8]}" for k, v in loaded.items()))

    # --- 4. scenario
    cfg = load_module("vr_config_week", ch5_guard.input_path("vr_config_week.py", m))
    condition, override, as_built = SOURCES[a.source]
    cfg.apply(cosim, pv_scale=a.pv_scale, condition=condition)
    if override:
        cosim.SOURCE_MVASC3, cosim.SOURCE_MVASC1, cosim.SOURCE_PU = override
    src_pu = float(getattr(cosim, "SOURCE_PU", 1.0))
    import ch5_adapter as ad
    src_rec = ad.install_source_override(cosim, keep_as_built=as_built)
    ad.install_mode_tables(cosim)                      # Chapter 3 baseline modes
    print("[ch5] mode table APPLIED (supersedes the config banner above): "
          f"baseline SBRC mode {ad.SBRC_BASE}, Ent1 mode {ad.ENT1_BASE}; "
          f"C2 levels -> SBRC {ad.C2_LEVEL_TO_SBRC}, Ent1 {ad.C2_LEVEL_TO_ENT1}")
    if as_built:
        print("[ch5] source: AS-BUILT network (Vsource edit suppressed; "
              "PV and inverter edits applied). Ignore 'MVAsc3=25' in the engine banner.")
    kind0 = "GATE2REF" if a.gate2_reference else a.controller
    err = scenario_error(kind0, a.source)
    if err:
        print(err)
        return 2
    cell, kreg, k_file, err = select_k(m, a.source, a.pv_scale, kind0)
    if err:
        print(err)
        return 2
    print(f"[ch5] sensitivity matrix for {cell}: {k_file.name} "
          + ("(measured, registered)" if kreg else "(Chapter 4; cell not measured - dv_pred informational only)"))
    days, stop, log_from, wsuf = window(a.weeks, a.smoke, a.period)
    start = start_minute(a.period)                     # 0 (R15)
    cosim.START_TIME_MIN = start
    cosim.SIM_DAYS, cosim.STOP_TIME_MIN, cosim.LOG_FROM_MIN = days, stop, log_from
    hfix = ad.install_horizon_fixes(cosim, fmu_days=fmu_declared_days(a.period))
    print(f"[ch5] horizon fixes: load jitter on a fixed {hfix['resp_jitter_reference_minutes']} min "
          f"horizon; FMUs declared to {hfix['fmu_declared_stop_days']} d for every {a.period} run")
    print(f"[ch5] run window: minutes {start}-{stop - 1} ({log_from // 1440} lead-in day(s) from "
          f"Sun 1 Jan 2023), logged minutes {log_from}-{stop - 1}"
          + ("" if a.smoke else f" = {a.weeks} week(s) from {PERIODS[a.period][1]}")
          + ". Ignore the window line in the engine banner." )

    kind = "GATE2REF" if a.gate2_reference else a.controller
    sensing = sensing_of(kind, a.sensing)
    tag = run_tag(m["release"], kind, a.pv_scale, a.source, a.weeks, a.smoke, a.features,
                  a.probe_every, a.ev_seed, a.replicate, a.period, a.sensing,
                  a.uv_target, a.k_scale, a.k_perturb, a.k_seed, a.v_noise_sd, a.v_noise_seed,
                  a.v_age_min, a.fv_schedule)
    fv = None
    if kind == "C1P":                                  # R17 block FV
        from fv_schedule import FvSchedule
        fname = f"fv_schedule_{a.fv_schedule}.json"
        if fname not in m["code"]:
            print(f"[ch5] ABORT: {fname} is not a registered schedule of {m['release']}")
            return 2
        try:
            fv = FvSchedule.load(HERE / fname, log_from_min=log_from, stop_min=stop)
        except ValueError as exc:
            print(f"[ch5] ABORT: schedule {fname}: {exc}")
            return 2
        if fv.period != a.period or (fv.weeks != a.weeks and not a.smoke):
            print(f"[ch5] ABORT: schedule {fname} is for period {fv.period}, {fv.weeks} week(s); "
                  f"this run is {a.period}, {a.weeks} week(s)")
            return 2
        print(f"[ch5] FV schedule {fv.id}: {len(fv.events)} events ({fname}, "
              f"sha256 {m['code'][fname][:12]}...)")
    if a.ev_seed != DEFAULT_EV_SEED:
        install_ev_seed(cosim, a.ev_seed)
        print(f"[ch5] EV sessions drawn with seed {a.ev_seed} (engine default {DEFAULT_EV_SEED})")
    out_dir = Path(cosim.OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    targets = [out_dir / f"{tag}_results.csv", out_dir / f"{tag}_ch5log.csv",
               out_dir / f"{tag}_meta.json", out_dir / f"{tag}_probelog.csv",
               out_dir / f"{tag}_fclog.csv"]                                  # R18
    if any(p.exists() for p in targets) and not a.overwrite:
        print(f"[ch5] ABORT: results for {tag} already exist in {out_dir}; "
              f"pass --overwrite to replace them deliberately")
        return 2

    # --- controller
    volt_var = kind not in ("C0", "GATE2REF")
    ctrl_cfg = {}
    if a.gate2_reference:
        _src_pu = src_pu
        if abs(_src_pu - 1.0) > 1e-9:                    # same edit as run_week_summer
            orig = cosim.OpenDSSWrapper.__init__

            def init(self_, *x, **k):
                orig(self_, *x, **k)
                txt = f"{_src_pu:.4f}" if abs(round(_src_pu, 4) - _src_pu) < 1e-12 else repr(float(_src_pu))
                self_.cmd(f"Vsource.Source.pu={txt}")                 # R17: as ch5_adapter H1
            cosim.OpenDSSWrapper.__init__ = init

        def controller(voltages, current_dr, minute, bess_list, ev, resp_mgr):
            for b in bess_list:
                b.tou_step(minute, float(cosim.TIMESTEP_MIN))
            ev.set_limit(100.0)
            resp_mgr.set_dr(0.0)
            return {"state": "NORMAL", "worst_v": float("nan"),
                    "worst_bus": "N/A", "hvac_dr": 0}
        hooks = None
    else:
        hooks = ad.Hooks()
        hooks.install(cosim, src_pu, capture_final=capture_final_for(kind, sensing))
        feats = ad.Features.parse(a.features)
        try:
            core, K, ctrl_cfg = build_core(kind, cosim, hooks, m, k_file, a.ev_cost_class,
                                           a.uv_target, a.k_scale, a.k_perturb, a.k_seed)
        except RuntimeError as exc:
            print(exc)
            return 2
        if K is None:
            from vr_c3 import load_k
            K = load_k(k_file)                              # for dv_pred logging
        controller = ad.Ch5Controller(kind, cosim, hooks, feats, core=core,
                                      k_matrix=K, log_from_min=cosim.LOG_FROM_MIN,
                                      sensing=("pre" if sensing == "none" else sensing),
                                      v_age_min=a.v_age_min, v_noise_sd_v=a.v_noise_sd,
                                      v_noise_seed=a.v_noise_seed, fv_schedule=fv)
        controller.probe_every = int(a.probe_every)

    meta = {"release": m["release"], "run": tag, "argv": sys.argv[1:],
            "started": _dt.datetime.now().isoformat(timespec="seconds"),
            "controller": kind, "volt_var": volt_var, "replicate": a.replicate,
            "weeks": (0 if a.smoke else a.weeks),
            "ev_seed": a.ev_seed,
            "period": {"name": a.period, "first_logged_day_index": PERIODS[a.period][0],
                       "first_logged_day": PERIODS[a.period][1], "start_min": start,
                       "fmu_declared_days": fmu_declared_days(a.period)},
            "sensing": sensing,
            "r17_options": {"uv_target_v": (DEFAULT_UV_TARGET_V if a.uv_target is None else a.uv_target),
                            "k_scale": a.k_scale, "k_perturb": a.k_perturb, "k_seed": a.k_seed,
                            "v_noise_sd_v": a.v_noise_sd, "v_noise_seed": a.v_noise_seed,
                            "v_age_min": a.v_age_min,
                            "fv_schedule": (dict(fv.record(), sha256=m["code"][f"fv_schedule_{fv.id}.json"])
                                            if fv is not None else None)},
            "horizon_fixes": hfix,
            "pv_scale": a.pv_scale, "source_MVA": a.source,
            "source": {"label": a.source, "as_built": as_built,
                       "configured_mvasc3": cosim.SOURCE_MVASC3,
                       "configured_mvasc1": cosim.SOURCE_MVASC1,
                       "pu": src_pu, "condition": condition},
            "mode_table": {"baseline": {"SBRC": ad.SBRC_BASE, "Ent1": ad.ENT1_BASE},
                           "c2_levels_to_sbrc": ad.C2_LEVEL_TO_SBRC,
                           "c2_levels_to_ent1": ad.C2_LEVEL_TO_ENT1},
            "k_matrix": {"cell": cell, "file": k_file.name,
                         "sha256": ch5_guard.sha256(k_file),
                         "measured": kreg is not None},
            "features": a.features if not a.gate2_reference else "none (reference)",
            "controller_config": ctrl_cfg,
            "code_sha256": m["code"],
            "inputs_sha256": {k: v["sha256"] for k, v in m["inputs"].items()},
            "runtime_modules": loaded,
            "engine_file": str(eng_path), "dss_file": str(dss_path),
            "sim": {"days": cosim.SIM_DAYS, "start_min": cosim.START_TIME_MIN,
                    "stop_min": cosim.STOP_TIME_MIN, "log_from_min": cosim.LOG_FROM_MIN},
            "python": sys.version.split()[0], "platform": platform.platform()}
    try:
        import numpy, pandas
        meta["numpy"], meta["pandas"] = numpy.__version__, pandas.__version__
        from importlib.metadata import version as _version     # does not import scipy
        meta["scipy"] = _version("scipy")
    except Exception:
        pass

    status = "incomplete"
    df = None
    try:
        df = cosim.run_cosim(tag, controller, volt_var=volt_var)
        status = "complete" if df is not None and len(df) else "no rows"
        meta["rows"] = int(len(df)) if df is not None else 0
    finally:
        # R15: a twin that failed anywhere in the run (including the lead-in
        # of a feb or jun run) makes the run INVALID, so the campaign runner
        # stops at it. Failure = the wrapper's own "FMU died" flag, or a zone
        # temperature frozen or missing in the logged rows (registered rule
        # N12, ch5_analysis.twin_freeze). The engine only prints the former.
        twin, failed = twin_check(df, sf_mods)
        meta["twin_check"] = twin
        if status == "complete" and failed:
            status = failed
        meta["status"] = status
        meta["finished"] = _dt.datetime.now().isoformat(timespec="seconds")
        meta["wall_clock_min"] = round((time.time() - t_start) / 60.0, 2)
        if as_built:
            meta["source"]["vsource_edits_suppressed"] = src_rec["suppressed"]
            if src_rec["suppressed"] != 1:
                meta["status"] = status = f"INVALID: {src_rec['suppressed']} source edits suppressed (expected 1)"
        if not a.gate2_reference:
            meta["source"]["in_force"] = hooks.source
            controller.write_side_log(out_dir / f"{tag}_ch5log.csv")
            if a.probe_every:
                controller.write_probe_log(out_dir / f"{tag}_probelog.csv")
                meta["probe"] = {"every_min": a.probe_every, "kw": controller.probe_kw,
                                 "rows": len(controller.probe_rows)}
            meta["warmup"] = {"state_minutes": controller.state_minutes["warmup"],
                              "mode_code_minutes": controller.mode_minutes["warmup"]}
            meta["logged_state_minutes"] = controller.state_minutes["logged"]
            meta["soc_at_log_start_pct"] = {k: round(v, 6) for k, v in controller.soc_at_log_start.items()}
            meta["soc_clip_battery_minutes"] = controller.n_clip_min
            meta["soc_clip_battery_minutes_logged"] = controller.n_clip_min_logged
            meta["soc_first_clip_minute"] = controller.first_clip_minute
            meta["soc_clipped_kwh_by_unit"] = {k: round(v, 6) for k, v in controller.clip_kwh_by_unit.items()}
            meta["soc_clipped_kwh"] = round(controller.e_clipped_kwh, 6)
            meta["hvac_engaged_minutes"] = controller.n_hvac_calls
            if kind == "C3RLS":
                meta["rls"] = controller.core.rls_summary()
            if kind.startswith(("C3", "C4")):
                meta["fallback_minutes"] = controller.core.n_fallback_min
                meta["delivery_exclusions"] = controller.core.delivery_events
            if sensing == "post":
                meta["sensing_fallback_minutes"] = controller.n_sensing_fallback
            if kind in C4_KINDS:
                meta["c4"] = controller.core.summary()
                meta["c4"]["decide_timing"] = controller.decide_timing()
            if kind in V5_KINDS:                                       # R18 block V5
                try:
                    meta["ent1_forecast"] = controller.core.fc_summary()
                    controller.core.write_fc_log(out_dir / f"{tag}_fclog.csv")
                except Exception as exc:                               # pragma: no cover
                    meta["ent1_forecast_error"] = f"{type(exc).__name__}: {exc}"
        (out_dir / f"{tag}_meta.json").write_bytes(
            (json.dumps(meta, indent=1, default=str) + "\n").encode("utf-8"))
        print(f"[ch5] {tag}: {status}; meta written to {out_dir}")
    return 0 if status == "complete" else 1


if __name__ == "__main__":
    sys.exit(main())

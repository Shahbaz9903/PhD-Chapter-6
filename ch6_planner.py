"""ch6_planner.py: the C5 planner core (proposal v2 Section 5; formulation of rev 123 Section 5.2).

A lexicographic linear program on plain arrays. It knows nothing about the engine, the adapter
or C4: the interface layer builds its inputs from measurements and forecasts and turns its
output into what C4 receives. HVAC events are not part of the core (gated arm, built last).

Units: kW, kWh, hours, volts. Sign convention for every sensitivity: volts per kW of NET
INJECTION INCREASE at the lever (battery discharge, less EV or load demand, more PV output).

Voltage model (no-action reference = Layer 1 with the TOU battery schedule):
    V[b,k] = V0[b,k] + sum_j Kb[b,j] (p[j,k] - p_tou[j,k]) + Kev[b] cev[k]
                     + sum_g Kdr[b,g] r[g,k] - sum_p Kpv[b,p] cpv[p,k]
    p = pd - pc (battery net discharge), cev = EV power curtailed, r = load shed, cpv = PV curtailed.

Rows:
    e[j,k] = e[j,k-1] + dt_k (eta pc - pd/eta)             battery energy (e[j,-1] = e0)
    216 + beta_lo <= V <= 253 - beta_hi                     hard; slack only in tier H1
    V >= 216 + m - sT ;  V <= 245.5 + sP at the PV buses    target rows, slack in tier A
    imp - exp = Pnet + g_b (sum p_tou - sum p) - g_ev cev - g_dr sum r + g_pv sum cpv
                                                            feeder-head balance; g = static "import_gain"
                                                            (kW of import per kW of lever; 1.0 by default; g_pv
                                                            from dev19, static "import_gain" key "pv")
    -exp_env <= imp - exp <= imp_env                        envelope (optional); slack in tier H2
    sig_j >= R_j - e[j,K-1]                                 terminal reserve shortfall
    sum_j e[j,k] + sev_k >= Rev_k                           evening reserve (optional, static "evening_reserve";
                                                            dev11): stored energy the planner keeps through a
                                                            published risk window; shortfall sev priced in tier C
    w[j,k] >= |p[j,k] - p[j,k-1]|                           power-change term (p[j,-1] = p_prev)
    V >= 216 + m + beta_hedge - sH                          hedged target rows (optional, static "hedge"; dev13):
                                                            the target rows with their right-hand side raised by
                                                            beta_hedge (B,K), slack in tier AH

Tiers, minimised in this order (static "tier_order" "target_first", the default; with "services_first" B comes
before A), each capped at its optimum plus a tolerance before the next:
    H1  volt-hours outside the hard rows      (solved only if the hard rows cannot all be met)
    H2  kWh outside the envelope              (solved only if the envelope cannot be met)
    A   volt-hours below the target and above the PV-bus target
    B   kWh of EV curtailed + load shed + PV curtailed
    AH  volt-hours below the hedged target (only with static "hedge"; after A and B in either order, before C)
    C   energy cost + omega * reserve shortfall + rho * power changes (+ eve_cost * evening shortfall)
With the hedge, tiers A and B keep their optima; among the plans that meet them, AH prefers those that would still
reach the target if the forecast reads high by beta_hedge, before cost is considered.

Reactive response of Layer 1 (optional, static key "reactive"; form L2 of ch6_vrows.py). With it, every voltage
row is written for the voltage A + s q of model M1 (A = V0 + levers - s Q0) with one variable q per step and
side: the lower rows with q_lo certified by  z_u <= 1,  (V2-V1) z_u + A_bu + s_bu q_lo <= V2,
sum_u Hz_u z_u - sum_j kappa_j (pd+pc)_j >= q_lo;  the upper rows with q_hi certified by
(V2-V1) u_u + A_bu + s_bu q_hi >= V2,  (V4-V3) u_u + A_bu + s_bu q_hi >= V3 (form "abs" steps only),
u_u = u+_u - u-_u,  u-_u <= 1 (form "abs") or 0 (form "dead"),  sum_u (Hz_u u+_u - Hmin_u u-_u) <= q_hi.
A plan that meets these rows keeps M1's voltage within them (ch6_vrows.py states why).

Battery exclusivity binaries are left out. Every solution is checked; if a battery charges and
discharges in the same step, the cascade is solved again with the binaries (use_binaries).
Solver: HiGHS through scipy.optimize.milp (scipy >= 1.9; the campaign PC has scipy 1.18.1).

Shadow prices of stored energy (optional, static "shadow_prices"; dev16, CH6_RECORD.md 3an). After tier A is solved
without binaries, the same tier A problem (objective, rows with the caps of the tiers before it, bounds) is solved
again with scipy.optimize.linprog (HiGHS) to read its duals. The price of battery j is mu_j = max(0, -y_j), with y_j
the dual of its energy balance at the first step: the tier A volt-hours saved per kWh more stored at the start of
the plan. The prices are kept only if linprog's value equals tier A's within 1e-6 V h plus 1e-6 of it; the plan
itself is the milp solution, as without the option. With HVAC events (below) the event binaries are held at tier A's
solution in that LP, so the prices are those of the chosen events.

HVAC events (optional, static "hvac"; dev20, CH6_RECORD.md 3ay). One binary x[c,s] per candidate type c (a building,
a setpoint mode and a duration) and start step s (the first n_start steps, each 15 minutes). The interface layer gives,
per solve, which candidates the Chapter 4 surface admits (hvac_ok) and each candidate's change of its building's load
on every step (hvac_L: kW, + = more load) on three sides: up (the most load the measured band and payback allow),
down (the least) and mid; and the change already fixed by executed events (hvac_fix). Per building g and step k:
    hu[g,k] = hvac_fix[up][g,k] + sum_{c in g, s} x[c,s] L_up[c,s,k]        (likewise hd with down, hm with mid)
    every lower voltage row (VLO, VT, VH, RZ) gains - Kh[b,g] hu[g,k]; every upper row (VHI, VP, RUE, RUX) - Kh[b,g] hd[g,k]
    the feeder-head row gains the import g_h[g] hm[g,k]
    sum_{c in g} sum_{s <= tau < s + w_c} x[c,s] <= 1 for every tau    (w_c: the duration plus gap_min, in steps)
Kh: volts per kW of net injection at the building (minus its load). Tier T, after AH (or after B without the hedge)
and before C: the setpoint offset in K h, sum x[c,s] |dk_c| dur_c / 60.

How the events are decided (static hvac "method"; dev21, CH6_RECORD.md 3ba, 3bb). "relax_fix" (the default): pass 1
solves the whole cascade with every x[c,s] continuous in [0, 1] (every stage an LP); if pass 1 completes tier T, the
events whose value is at least 0.5 are taken in order of value (ties by type, then start step), each only if its
window (duration plus gap_min) does not overlap one already taken at the same building; if pass 1 fails or stops
before completing T, no event is taken. Pass 2 solves the cascade again with every x fixed at that choice and tier T
left out (it is then a constant, reported among the tiers). Both passes share the one time budget; shadow prices are
read in pass 2 only. "milp": the exact cascade with x binary (dev20; every stage a MIP; check T1 found it beyond the
budget, 3ba), kept for offline comparison.

Tier T of pass 1 (dev22, CH6_RECORD.md 3bf). In pass 1 tier T is an LP (no integer column). It is solved by milp
with its own time limit T_CAP_S (or the time left, if less). If that stage does not end optimal (status 0), the same
problem (objective, rows with the caps of the tiers before it, bounds) is solved again by interior point
(scipy.optimize.linprog, method "highs-ipm") in the time left. Its solution is accepted only if linprog ends optimal,
no row or bound is violated by more than IPM_ACCEPT, and its T value is not above the T value of the incumbent (the
solution of the tier solved just before T, which meets T's problem) by more than T's tolerance. Accepted, it takes the
place of milp's solution: T's cap is set from it and tier C follows. Not accepted, pass 1 stops at T as in dev21 and
no event is taken. Diagnosis D-E2 (3be, 3bf) found HiGHS's dual simplex failing on this feasible LP (model status
Unknown, Not Set or Solve error) in all nine dumped re-plans on the PC; interior point solved all nine on both
machines. Both stages are recorded (method "milp" and "ipm"); every stage that does not end optimal keeps HiGHS's
message.
"""
import time
import numpy as np
from scipy import sparse as sp
from scipy.optimize import Bounds, LinearConstraint, linprog, milp

V_LO, V_HI, V_PV = 216.0, 253.0, 245.5
EV_MAX_FRAC, DR_MAX_FRAC = 0.8, 0.3
TIERS = ("H1", "H2", "A", "B", "C")
TIERS_HEDGE = ("H1", "H2", "A", "B", "AH", "C")              # with static "hedge" (dev13)
TOL_ABS = {"H1": 1e-5, "H2": 1e-4, "A": 1e-5, "B": 1e-4, "AH": 1e-5, "T": 1e-4}
HVAC_STEP_H = 0.25                                             # the start grid of HVAC events (dev20)
HVAC_SIDES = ("up", "down", "mid")  # cap = optimum + TOL_ABS + TOL_REL * |optimum|
TOL_REL = 1e-7
ZERO_TIER = 1e-9                                               # a tier optimum at or below this is capped at exactly zero
E_TOL_FRAC = 0.01                                              # measured energy may lie this share of the upper energy limit outside the limits
SIMULT_KW = 1e-4                                               # charge and discharge both above this = simultaneous
INF = np.inf
THROUGHPUT_EPS = 1e-6                                          # per kWh charged or discharged, in tier C only
T_CAP_S = 10.0                                                 # dev22: tier T's own time limit with milp in pass 1
IPM_ACCEPT = 1e-6                                              # dev22: largest row or bound violation accepted from interior point
RX_V_MIN, RX_V_MAX = 150.0, 300.0                              # range of bus voltage over which the reactive rows' bounds hold


class _Res:
    """dev22: the fields of a solver result that the cascade reads (the interior-point fallback of tier T)."""

    def __init__(self, x, fun, status, success):
        self.x, self.fun, self.status, self.success = x, fun, status, success


def horizon(n15=96, n_tail=12, tail_h=2.0):
    """Step lengths in hours: 96 steps of 15 minutes, then 12 steps of 2 hours (48 hours)."""
    return np.concatenate([np.full(n15, 0.25), np.full(n_tail, tail_h)])


class _Index:
    def __init__(self):
        self.n, self.blocks = 0, {}

    def add(self, name, *shape):
        size = int(np.prod(shape))
        self.blocks[name] = (self.n, shape)
        self.n += size

    def __call__(self, name):
        start, shape = self.blocks[name]
        return np.arange(start, start + int(np.prod(shape))).reshape(shape)


class Planner:
    """Static data of one cell and one horizon; solve() takes the per-re-plan data.

    static keys:
      dt (K,) hours; eta; pmax (J,) kW; emin, emax (J,) kWh effective limits;
      Kb (B,J), Kev (B,), Kdr (B,G), Kpv (B,P) volts per kW of net injection increase;
      pv_buses: indices (into the B monitored buses) that carry the 245.5 V row;
      voltage_rows: False drops every voltage row and tier A (the C5-NV arm);
      envelope: True adds the envelope rows (imp_env, exp_env are then needed in solve());
      evening_reserve: True adds the evening reserve rows (eve_req, eve_cost in solve(); dev11);
      hedge: True adds the hedged target rows and tier AH (beta_hedge in solve(); dev13; needs voltage_rows).
    """

    def __init__(self, static):
        s = static
        self.dt = np.asarray(s["dt"], float)
        self.K = K = len(self.dt)
        self.eta = float(s.get("eta", 0.95))
        self.pmax = np.asarray(s["pmax"], float)
        self.emin, self.emax = np.asarray(s["emin"], float), np.asarray(s["emax"], float)
        self.Kb = np.atleast_2d(np.asarray(s["Kb"], float))
        self.B, self.J = B, J = self.Kb.shape
        self.Kev = np.asarray(s["Kev"], float).reshape(B)
        self.Kdr = np.asarray(s["Kdr"], float).reshape(B, -1)
        self.Kpv = np.asarray(s["Kpv"], float).reshape(B, -1)
        self.G, self.P = self.Kdr.shape[1], self.Kpv.shape[1]
        self.pv_buses = np.asarray(s.get("pv_buses", []), int)
        if len(self.pv_buses) and (self.pv_buses.min() < 0 or self.pv_buses.max() >= B):
            raise ValueError("pv_buses must index the monitored buses")
        self.Q = len(self.pv_buses)
        self.voltage_rows = bool(s.get("voltage_rows", True))
        self.envelope = bool(s.get("envelope", False))
        self.evening = bool(s.get("evening_reserve", False))
        self.hedge = bool(s.get("hedge", False))
        if self.hedge and not self.voltage_rows:
            raise ValueError("hedge needs the voltage rows")
        self.tiers = TIERS_HEDGE if self.hedge else TIERS
        self.hv = None
        if s.get("hvac") is not None:                      # dev20: HVAC events and tier T (module text)
            self.hv = self._hvac_static(s["hvac"])
            self.tiers = self.tiers[:-1] + ("T", "C")
        self.shadow_prices = bool(s.get("shadow_prices", False))
        if self.shadow_prices and not self.voltage_rows:
            raise ValueError("shadow_prices need the voltage rows (tier A)")
        self.simultaneous = str(s.get("simultaneous", "binaries"))
        # tier order: "target_first" (H1, H2, A, B, C; rev 123 and proposal v2) or "services_first" (H1, H2, B, A, C:
        # services are cut only as far as the hard rows need; the margin up to the target is sought without them)
        # kW of feeder import per kW of each lever (ch6_import_gains.py); 1.0 each = the dev9 and earlier balance
        ig = s.get("import_gain") or {}
        self.g_bess, self.g_ev, self.g_dr = (float(ig.get(k, 1.0)) for k in ("bess", "ev", "dr"))
        self.g_pv = float(ig.get("pv", 1.0))           # dev19: kW of import per kW of PV curtailed (1.0 before dev19)
        if not all(0.0 < g <= 1.5 for g in (self.g_bess, self.g_ev, self.g_dr, self.g_pv)):
            raise ValueError("import gains must lie in (0, 1.5]")
        self.order = str(s.get("tier_order", "target_first"))
        if self.order not in ("target_first", "services_first"):
            raise ValueError("tier_order must be 'target_first' or 'services_first'")
        if self.simultaneous not in ("binaries", "allow"):
            raise ValueError("simultaneous must be 'binaries' (re-solve with exclusivity binaries) or 'allow'")
        self.rx = None
        if s.get("reactive") is not None:
            r = s["reactive"]
            rx = {"s": np.asarray(r["s"], float).reshape(B), "unit_bus": np.asarray(r["unit_bus"], int),
                  "bat_unit": np.asarray(r["bat_unit"], int).reshape(J), "curve": tuple(float(x) for x in r["curve"]),
                  "Hz": np.asarray(r["Hz"], float), "Hmin": np.asarray(r["Hmin"], float),
                  "kappa": np.asarray(r["kappa"], float).reshape(J)}
            U = len(rx["unit_bus"])
            v1, v2, v3, v4 = rx["curve"]
            if not (0 < v1 < v2 < v3 < v4) or (rx["s"] < 0).any() or not np.isfinite(rx["s"]).all():
                raise ValueError("reactive: the curve must rise and every s must be non-negative")
            if rx["Hz"].shape != (U,) or rx["Hmin"].shape != (U,) or (rx["Hmin"] < 0).any() or (rx["Hz"] < rx["Hmin"]).any():
                raise ValueError("reactive: Hz and Hmin need one entry per unit, with 0 <= Hmin <= Hz")
            if (rx["unit_bus"] < 0).any() or (rx["unit_bus"] >= B).any() or len(set(rx["bat_unit"])) != J \
                    or (rx["bat_unit"] < 0).any() or (rx["bat_unit"] >= U).any() or (rx["kappa"] < 0).any():
                raise ValueError("reactive: unit buses, the battery-to-unit map or kappa are not valid")
            rx["U"] = U
            rx["pv_units"] = np.array([u for u in range(U) if u not in set(rx["bat_unit"].tolist())], int)
            self.rx = rx
        if not (len(self.pmax) == len(self.emin) == len(self.emax) == J):
            raise ValueError("pmax, emin, emax must have one entry per battery column of Kb")
        if (self.dt <= 0).any() or (self.pmax < 0).any() or (self.emax < self.emin).any():
            raise ValueError("dt must be positive, pmax non-negative and emax >= emin")
        if not 0 < self.eta <= 1:
            raise ValueError("eta must be in (0, 1]")
        for a in (self.Kb, self.Kev, self.Kdr, self.Kpv):
            if not np.isfinite(a).all():
                raise ValueError("sensitivities must be finite")
        self._models = {}

    def _hvac_static(self, h):
        B, K = self.B, self.K
        Kh = np.atleast_2d(np.asarray(h["Kh"], float))
        if Kh.shape[0] != B or not np.isfinite(Kh).all():
            raise ValueError("hvac: Kh needs one finite row per monitored bus")
        G = Kh.shape[1]
        types = list(h["types"])
        if not types:
            raise ValueError("hvac: no candidate types")
        S = int(h.get("n_start", 96))
        gap = float(h.get("gap_min", 240.0))
        gi = np.asarray(h.get("import_gain", [1.0] * G), float).reshape(-1)
        if not (1 <= S <= K and np.allclose(self.dt[:S], HVAC_STEP_H)):
            raise ValueError("hvac: the first n_start steps must last 15 minutes")
        if len(gi) != G or not all(0.0 < g <= 1.5 for g in gi) or gap < 0:
            raise ValueError("hvac: one import gain in (0, 1.5] per building and a non-negative gap")
        g_of = np.array([int(t["g"]) for t in types])
        dur = np.array([float(t["dur_min"]) for t in types])
        dk = np.array([abs(float(t["dk"])) for t in types])
        if (g_of < 0).any() or (g_of >= G).any() or (dur <= 0).any() or (dur % 15).any() or not np.isfinite(dk).all():
            raise ValueError("hvac: each type needs a building index, a duration in whole 15-minute steps and an offset")
        w = np.ceil((dur + gap) / 15.0).astype(int)
        method = str(h.get("method", "relax_fix"))
        if method not in ("relax_fix", "milp"):
            raise ValueError("hvac: method must be 'relax_fix' or 'milp'")
        return {"Kh": Kh, "G": G, "C": len(types), "S": S, "g_of": g_of, "dur": dur, "dk": dk, "w": w, "gi": gi,
                "gap": gap, "types": [dict(t) for t in types], "method": method}

    # ------------------------------------------------------------------ model
    def _build(self, binaries):
        K, J, B, G, P, Q = self.K, self.J, self.B, self.G, self.P, self.Q
        ix = _Index()
        for name, shape in (("pc", (J, K)), ("pd", (J, K)), ("e", (J, K)), ("cev", (K,)), ("r", (G, K)),
                            ("cpv", (P, K)), ("sT", (B, K)), ("sP", (Q, K)), ("hlo", (B, K)), ("hhi", (B, K)),
                            ("imp", (K,)), ("exp", (K,)), ("gi", (K,)), ("ge", (K,)), ("sig", (J,)), ("w", (J, K))):
            ix.add(name, *shape)
        if self.evening:
            ix.add("sev", K)
        if self.hedge:
            ix.add("sH", B, K)
        if binaries:
            ix.add("z", J, K)
        hv = self.hv
        if hv is not None:
            ix.add("hx", hv["C"], hv["S"])
            for nm in ("hu", "hd", "hm"):
                ix.add(nm, hv["G"], K)
        rx = self.rx if self.voltage_rows else None
        if rx is not None:
            U = rx["U"]
            for name, shape in (("qlo", (K,)), ("zr", (U, K)), ("qhi", (K,)), ("up", (U, K)), ("um", (U, K))):
                ix.add(name, *shape)
        n = ix.n
        rows, cols, vals, nrow = [], [], [], [0]
        groups = {}

        def block(name, count):
            groups[name] = (nrow[0], count)
            nrow[0] += count
            return np.arange(groups[name][0], groups[name][0] + count)

        def put(r, c, v):
            r, c, v = np.broadcast_arrays(np.asarray(r), np.asarray(c), np.asarray(v, float))
            rows.append(r.ravel()); cols.append(c.ravel()); vals.append(v.ravel())

        pc, pd, e = ix("pc"), ix("pd"), ix("e")
        # battery energy
        eb = block("EB", J * K).reshape(J, K)
        put(eb, e, 1.0)
        put(eb[:, 1:], e[:, :-1], -1.0)
        put(eb, pc, -self.eta * self.dt[None, :])
        put(eb, pd, self.dt[None, :] / self.eta)

        def vlin(rr, buses, side="lo"):
            """rr: (len(buses), K) row ids; adds the lever part of V at those buses (side: which HVAC load bound)."""
            nb = len(buses)
            if hv is not None:                                 # dev20: minus the building load change, per side
                hvar = ix("hu") if side == "lo" else ix("hd")
                put(rr[:, None, :], hvar[None, :, :], -hv["Kh"][buses][:, :, None])
            put(rr[:, None, :], pd[None, :, :], self.Kb[buses][:, :, None])
            put(rr[:, None, :], pc[None, :, :], -self.Kb[buses][:, :, None])
            put(rr, ix("cev")[None, :], self.Kev[buses][:, None])
            if G:
                put(rr[:, None, :], ix("r")[None, :, :], self.Kdr[buses][:, :, None])
            if P:
                put(rr[:, None, :], ix("cpv")[None, :, :], -self.Kpv[buses][:, :, None])

        dyn_pos = {}
        if self.voltage_rows:
            allb = np.arange(B)
            rr = block("VLO", B * K).reshape(B, K); vlin(rr, allb); put(rr, ix("hlo"), 1.0)
            if rx is not None:
                put(rr, ix("qlo")[None, :], rx["s"][:, None])
            rr = block("VHI", B * K).reshape(B, K); vlin(rr, allb, "hi"); put(rr, ix("hhi"), -1.0)
            if rx is not None:
                put(rr, ix("qhi")[None, :], rx["s"][:, None])
            rr = block("VT", B * K).reshape(B, K); vlin(rr, allb); put(rr, ix("sT"), 1.0)
            if rx is not None:
                put(rr, ix("qlo")[None, :], rx["s"][:, None])
            if self.hedge:                                     # the target rows again, raised by beta_hedge in solve()
                rr = block("VH", B * K).reshape(B, K); vlin(rr, allb); put(rr, ix("sH"), 1.0)
                if rx is not None:
                    put(rr, ix("qlo")[None, :], rx["s"][:, None])
            if Q:
                rr = block("VP", Q * K).reshape(Q, K); vlin(rr, self.pv_buses, "hi"); put(rr, ix("sP"), -1.0)
                if rx is not None:
                    put(rr, ix("qhi")[None, :], rx["s"][self.pv_buses][:, None])
            if rx is not None:
                v1, v2, v3, v4 = rx["curve"]
                ub_ = rx["unit_bus"]
                sb = rx["s"][ub_]
                # lower side: (V2-V1) z + A_bu + s_bu qlo <= V2
                rr = block("RZ", U * K).reshape(U, K); vlin(rr, ub_)
                put(rr, ix("zr"), v2 - v1); put(rr, ix("qlo")[None, :], sb[:, None])
                rs_ = block("RQLO", K)
                put(rs_, ix("qlo"), -1.0)
                jb = rx["bat_unit"]
                put(rs_[None, :], ix("zr")[jb], rx["Hz"][jb][:, None])
                put(rs_[None, :], pd, -rx["kappa"][:, None]); put(rs_[None, :], pc, -rx["kappa"][:, None])
                # upper side: (V2-V1) u + A + s qhi >= V2 ; (V4-V3) u + A + s qhi >= V3
                for name, slope in (("RUE", v2 - v1), ("RUX", v4 - v3)):
                    rr = block(name, U * K).reshape(U, K); vlin(rr, ub_, "hi")
                    put(rr, ix("up"), slope); put(rr, ix("um"), -slope); put(rr, ix("qhi")[None, :], sb[:, None])
                rh_ = block("RQHI", K)
                put(rh_, ix("qhi"), -1.0)
                put(rh_[None, :], ix("up")[jb], rx["Hz"][jb][:, None])
                put(rh_[None, :], ix("um")[jb], -rx["Hmin"][jb][:, None])
                pvu = rx["pv_units"]
                if len(pvu):                    # PV headroom changes per solve: placeholders, set in solve()
                    dyn_pos["zr_pv"] = (np.repeat(rs_[None, :], len(pvu), 0), ix("zr")[pvu])
                    dyn_pos["up_pv"] = (np.repeat(rh_[None, :], len(pvu), 0), ix("up")[pvu])
                    dyn_pos["um_pv"] = (np.repeat(rh_[None, :], len(pvu), 0), ix("um")[pvu])
        # feeder head
        hd = block("HEAD", K)
        put(hd, ix("imp"), 1.0); put(hd, ix("exp"), -1.0)
        put(hd[None, :], pd, self.g_bess); put(hd[None, :], pc, -self.g_bess)
        put(hd, ix("cev"), self.g_ev)
        if G:
            put(hd[None, :], ix("r"), self.g_dr)
        if P:
            put(hd[None, :], ix("cpv"), -self.g_pv)
        if hv is not None:                                         # dev20: building load change, mid side
            put(hd[None, :], ix("hm"), -hv["gi"][:, None])
            for nm in ("HU", "HD", "HM"):                          # h = fix + sum x L: the x part is set per solve
                rr = block(nm, hv["G"] * K).reshape(hv["G"], K)
                put(rr, ix({"HU": "hu", "HD": "hd", "HM": "hm"}[nm]), 1.0)
            ex = block("HX", hv["G"] * hv["S"]).reshape(hv["G"], hv["S"])
            hx = ix("hx")
            for c in range(hv["C"]):
                for s_ in range(hv["S"]):
                    taus = np.arange(s_, min(s_ + hv["w"][c], hv["S"]))
                    put(ex[hv["g_of"][c], taus], hx[c, s_], 1.0)
        if self.envelope:
            ei = block("ENVI", K); put(ei, ix("imp"), 1.0); put(ei, ix("exp"), -1.0); put(ei, ix("gi"), -1.0)
            ee = block("ENVE", K); put(ee, ix("exp"), 1.0); put(ee, ix("imp"), -1.0); put(ee, ix("ge"), -1.0)
        # terminal reserve
        rs = block("RES", J); put(rs, ix("sig"), 1.0); put(rs, e[:, -1], 1.0)
        if self.evening:                                           # sum_j e[j,k] + sev_k >= eve_req_k
            ev_r = block("EVR", K)
            put(ev_r[None, :], e, 1.0); put(ev_r, ix("sev"), 1.0)
        # power changes: w - (p_k - p_{k-1}) >= 0 and w + (p_k - p_{k-1}) >= 0
        for name, sgn in (("RUP", 1.0), ("RDN", -1.0)):
            rm = block(name, J * K).reshape(J, K)
            put(rm, ix("w"), 1.0)
            put(rm, pd, -sgn); put(rm, pc, sgn)
            put(rm[:, 1:], pd[:, :-1], sgn); put(rm[:, 1:], pc[:, :-1], -sgn)
        if binaries:
            z = ix("z")
            b1 = block("BINC", J * K).reshape(J, K); put(b1, pc, 1.0); put(b1, z, -self.pmax[:, None])
            b2 = block("BIND", J * K).reshape(J, K); put(b2, pd, 1.0); put(b2, z, self.pmax[:, None])
        tiers = self.tiers
        cap = block("CAP", len(tiers))
        # tier vectors
        T = np.zeros((len(tiers), n))
        dtb = self.dt[None, :]
        T[0, ix("hlo")] = dtb; T[0, ix("hhi")] = dtb
        T[1, ix("gi")] = self.dt; T[1, ix("ge")] = self.dt
        T[2, ix("sT")] = dtb
        if Q:
            T[2, ix("sP")] = dtb
        T[3, ix("cev")] = self.dt
        if G:
            T[3, ix("r")] = dtb
        if P:
            T[3, ix("cpv")] = dtb
        if self.hedge:
            T[tiers.index("AH"), ix("sH")] = dtb
        if hv is not None:
            T[tiers.index("T"), ix("hx")] = (hv["dk"] * hv["dur"] / 60.0)[:, None]
        # tier C is filled per solve (tariff, omega, rho); CAP rows hold every tier before C
        for i, name in enumerate(tiers):
            if name == "C":
                continue
            nz = np.nonzero(T[i])[0]
            put(cap[i], nz, T[i, nz])
        A = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(nrow[0], n))
        return {"ix": ix, "n": n, "A": A, "groups": groups, "T": T, "m": nrow[0], "dyn_pos": dyn_pos}

    def _model(self, binaries):
        if binaries not in self._models:
            self._models[binaries] = self._build(binaries)
        return self._models[binaries]

    # ------------------------------------------------------------------ solve
    def solve(self, dyn, use_binaries=False, time_budget=60.0, _deadline=None):
        """One re-plan. dyn keys (all arrays over the K steps unless noted):
          e0 (J,) kWh measured; p_prev (J,) kW net discharge in the last minute;
          p_tou (J,K) kW net discharge of the TOU schedule (the no-action reference);
          V0 (B,K) no-action voltage forecast used by the lower rows; V0_hi (B,K) for the upper rows
            (default V0; in the tail the caller passes the minimum and the maximum over each step);
          beta_lo, beta_hi (B,K) or scalars; m: the level C4 holds minus 216 V;
          ev_fc (K,), load_fc (G,K), pv_fc (P,K) kW forecasts of uncontrolled quantities;
          pnet (K,) kW no-action feeder-head forecast, import positive;
          price (K,) per kWh; price_exp (default 0); reserve (J,) kWh at the end of the horizon;
          omega (per kWh of reserve shortfall); rho (per kW of power change);
          imp_env, exp_env (K,) kW when the planner was built with envelope=True.
        time_budget: seconds for the WHOLE re-plan (every stage and a re-solve with binaries share it).
        Returns a dict; ok is False when any stage failed (the interface then falls back)."""
        t_start = time.perf_counter()
        if not (np.isfinite(time_budget) and time_budget > 0):
            raise ValueError("time_budget must be positive and finite")
        deadline = _deadline if _deadline is not None else t_start + float(time_budget)
        d = self._check(dyn)
        M = self._model(bool(use_binaries))
        ix, n, g = M["ix"], M["n"], M["groups"]
        K, J, B, G, P, Q = self.K, self.J, self.B, self.G, self.P, self.Q
        lo, hi = np.full(M["m"], -INF), np.full(M["m"], INF)

        def rows(name):
            a, c = g[name]
            return slice(a, a + c)

        rhs = np.zeros((J, K)); rhs[:, 0] = d["e0"]
        lo[rows("EB")] = hi[rows("EB")] = rhs.ravel()
        if self.voltage_rows:
            base = self.Kb @ d["p_tou"]                                   # (B,K) volts already in V0
            c_lo, c_hi = d["V0"] - base, d["V0_hi"] - base
            lo[rows("VLO")] = (V_LO + d["beta_lo"] - c_lo).ravel()
            hi[rows("VHI")] = (V_HI - d["beta_hi"] - c_hi).ravel()
            lo[rows("VT")] = (V_LO + d["m"] - c_lo).ravel()
            if self.hedge:
                lo[rows("VH")] = (V_LO + d["m"] + d["beta_hedge"] - c_lo).ravel()
            if Q:
                hi[rows("VP")] = (V_PV - c_hi[self.pv_buses]).ravel()
        A_now = M["A"]
        if self.voltage_rows and self.rx is not None:
            rx = self.rx
            v1, v2, v3, v4 = rx["curve"]
            sv = rx["s"]
            sQlo, sQhi = sv[:, None] * d["Q0"][None, :], sv[:, None] * d["Q0_hi"][None, :]
            # the voltage rows hold the lever part plus s q; their constant part is A's: c - s Q0
            lo[rows("VLO")] = (V_LO + d["beta_lo"] - (c_lo - sQlo)).ravel()
            hi[rows("VHI")] = (V_HI - d["beta_hi"] - (c_hi - sQhi)).ravel()
            lo[rows("VT")] = (V_LO + d["m"] - (c_lo - sQlo)).ravel()
            if self.hedge:
                lo[rows("VH")] = (V_LO + d["m"] + d["beta_hedge"] - (c_lo - sQlo)).ravel()
            if Q:
                hi[rows("VP")] = (V_PV - (c_hi - sQhi)[self.pv_buses]).ravel()
            ub_ = rx["unit_bus"]
            hi[rows("RZ")] = (v2 - (c_lo - sQlo)[ub_]).ravel()
            lo[rows("RQLO")] = 0.0
            lo[rows("RUE")] = (v2 - (c_hi - sQhi)[ub_]).ravel()
            fa = np.broadcast_to(d["form_abs"][None, :], (rx["U"], K))
            lo[rows("RUX")] = np.where(fa, (v3 - (c_hi - sQhi)[ub_]), -INF).ravel()
            hi[rows("RQHI")] = 0.0
            if M["dyn_pos"]:
                A_now = M["A"].tolil()
                for key, src in (("zr_pv", d["H_pv"]), ("up_pv", d["H_pv"]), ("um_pv", -d["H_pv"])):
                    rr_, cc_ = M["dyn_pos"][key]
                    A_now[rr_.ravel(), cc_.ravel()] = src.ravel()
                A_now = A_now.tocsr()
        lo[rows("HEAD")] = hi[rows("HEAD")] = d["pnet"] + self.g_bess * d["p_tou"].sum(axis=0)
        if self.envelope:
            hi[rows("ENVI")] = d["imp_env"]; hi[rows("ENVE")] = d["exp_env"]
        lo[rows("RES")] = d["reserve"]
        if self.evening:
            lo[rows("EVR")] = d["eve_req"]
        for name, sgn in (("RUP", 1.0), ("RDN", -1.0)):
            r0 = np.zeros((J, K)); r0[:, 0] = -sgn * d["p_prev"]
            lo[rows(name)] = r0.ravel()
        if use_binaries:
            hi[rows("BINC")] = 0.0
            hi[rows("BIND")] = np.repeat(self.pmax, K)
        hv = self.hv
        if hv is not None:                                         # dev20: the x part of h = fix + sum x L, per solve
            for i_, nm in enumerate(("HU", "HD", "HM")):
                lo[rows(nm)] = hi[rows(nm)] = d["hvac_fix"][i_].ravel()
            hi[rows("HX")] = 1.0
            ok_ = d["hvac_ok"] > 0.5
            hx_ = ix("hx")
            r_, c_, v_ = [], [], []
            for i_, nm in enumerate(("HU", "HD", "HM")):
                base_row = g[nm][0]
                Lx = d["hvac_L"][i_]                                # (C, S, K)
                cc, ss, kk = np.nonzero((Lx != 0.0) & ok_[:, :, None])
                r_.append(base_row + hv["g_of"][cc] * K + kk)
                c_.append(hx_[cc, ss])
                v_.append(-Lx[cc, ss, kk])
            Dm = sp.csr_matrix((np.concatenate(v_), (np.concatenate(r_), np.concatenate(c_))), shape=A_now.shape)
            A_now = (A_now + Dm).tocsr()
        # bounds
        lb, ub = np.zeros(n), np.full(n, INF)
        ub[ix("pc")] = ub[ix("pd")] = self.pmax[:, None]
        lb[ix("e")] = np.minimum(self.emin, d["e0"])[:, None]
        ub[ix("e")] = np.maximum(self.emax, d["e0"])[:, None]
        ub[ix("cev")] = EV_MAX_FRAC * d["ev_fc"]
        if G:
            ub[ix("r")] = DR_MAX_FRAC * d["load_fc"]
        if P:
            ub[ix("cpv")] = d["pv_fc"]
        if not self.voltage_rows:
            for nm in ("sT", "sP", "hlo", "hhi"):
                ub[ix(nm)] = 0.0
        if not self.envelope:
            ub[ix("gi")] = ub[ix("ge")] = 0.0
        if self.voltage_rows and self.rx is not None:
            # finite bounds, valid for every bus voltage between RX_V_MIN and RX_V_MAX (free variables slow the MIP)
            rx = self.rx
            v1, v2, v3, v4 = rx["curve"]
            zmin = (v2 - RX_V_MAX) / (v2 - v1)
            umax = (v2 - RX_V_MIN) / (v2 - v1)
            Hall = np.zeros((rx["U"], K))
            Hall[rx["bat_unit"]] = rx["Hz"][rx["bat_unit"]][:, None]
            Hall[rx["pv_units"]] = d["H_pv"]
            hsum = Hall.sum(axis=0)
            lb[ix("zr")] = zmin; ub[ix("zr")] = 1.0
            lb[ix("qlo")] = zmin * hsum - (rx["kappa"] * self.pmax).sum() * 2.0
            ub[ix("qlo")] = hsum
            ub[ix("up")] = umax
            ub[ix("um")] = np.where(d["form_abs"][None, :], 1.0, 0.0)
            lb[ix("qhi")] = -hsum
            ub[ix("qhi")] = umax * hsum
        integrality = np.zeros(n)
        if use_binaries:
            ub[ix("z")] = 1.0; integrality[ix("z")] = 1
        if hv is not None:
            ub[ix("hx")] = np.where(d["hvac_ok"] > 0.5, 1.0, 0.0); integrality[ix("hx")] = 1
            for i_, nm in enumerate(("hu", "hd", "hm")):            # finite bounds, valid for any choice of events
                Lx = d["hvac_L"][i_] * (d["hvac_ok"] > 0.5)[:, :, None]
                lo_g, hi_g = np.zeros((hv["G"], K)), np.zeros((hv["G"], K))
                for gg in range(hv["G"]):
                    sel = Lx[hv["g_of"] == gg]
                    lo_g[gg] = np.minimum(sel, 0.0).sum(axis=(0, 1))
                    hi_g[gg] = np.maximum(sel, 0.0).sum(axis=(0, 1))
                lb[ix(nm)] = d["hvac_fix"][i_] + lo_g
                ub[ix(nm)] = d["hvac_fix"][i_] + hi_g
        # tier C
        tiers = self.tiers
        iC = tiers.index("C")
        T = M["T"].copy()
        T[iC, ix("imp")] = self.dt * d["price"]
        T[iC, ix("exp")] = -self.dt * d["price_exp"]
        T[iC, ix("sig")] = d["omega"]
        T[iC, ix("w")] = d["rho"]
        if self.evening:
            T[iC, ix("sev")] = d["eve_cost"]
        # a throughput term too small to change any tier: it removes charging and discharging in the same step
        # where nothing requires it (a degenerate optimum), so the re-solve with binaries is kept for real need
        T_report = T.copy()                                            # tiers as defined, without the term below
        T[iC, ix("pd")] += THROUGHPUT_EPS * self.dt[None, :]
        T[iC, ix("pc")] += THROUGHPUT_EPS * self.dt[None, :]
        cap_rows = np.arange(g["CAP"][0], g["CAP"][0] + len(tiers))
        stages, x = [], None

        def run(tier, ub_now, incumbent=None):
            i = tiers.index(tier)
            t0 = time.perf_counter()
            left = deadline - t0
            if left <= 0.01:
                stages.append({"tier": tier, "status": 1, "ok": False, "value": None, "seconds": 0.0,
                               "binaries": bool(use_binaries)})
                return None
            # dev22: tier T of pass 1 is an LP; milp gets T_CAP_S, then interior point if it does not end optimal
            lp_T = tier == "T" and passno[0] == 1 and not np.any(integrality)
            res = milp(T[i], constraints=LinearConstraint(A_now, lo, hi), bounds=Bounds(lb, ub_now),
                       integrality=integrality, options={"time_limit": float(min(left, T_CAP_S) if lp_T else left),
                                                         "presolve": True, "mip_rel_gap": 0.0})
            st = {"tier": tier, "status": int(res.status), "ok": bool(res.success and res.x is not None),
                  "value": float(res.fun) if res.success else None, "seconds": time.perf_counter() - t0,
                  "binaries": bool(use_binaries)}
            if res.status != 0:
                st["message"] = str(res.message)
            if lp_T:
                st["method"] = "milp"
            if passno[0]:
                st["pass"] = passno[0]
            stages.append(st)
            if lp_T and not st["ok"]:
                res = self._t_ipm(T[i], A_now, lo, hi, lb, ub_now, deadline, incumbent, stages)
                stages[-1]["pass"] = passno[0]
            if tier == "A" and self.shadow_prices and st["ok"] and not use_binaries and passno[0] != 1:
                lb_p, ub_p = lb, ub_now
                if hv is not None:                                 # dev20: events held at tier A's choice
                    lb_p, ub_p = lb.copy(), ub_now.copy()
                    xr = np.round(res.x[ix("hx")])
                    lb_p[ix("hx")] = ub_p[ix("hx")] = xr
                prices["mu"] = self._prices(T[i], A_now, lo, hi, lb_p, ub_p, g["EB"], st["value"])
            return res

        stopped = {}
        prices = {}
        passno = [0]                                               # dev21: 1 or 2 with relax-and-fix, else 0

        def cascade(order, ub_now):
            xx = None
            for tier in order:
                res = run(tier, ub_now, xx)
                if res is None or not stages[-1]["ok"]:
                    if xx is not None and tier in ("A", "AH", "T", "C") and tier != order[0]:
                        # dev10: a later tier that fails (time limit, numerical trouble) leaves the plan of the tiers
                        # already solved, which meets every row and every tier above it
                        stopped["at"] = tier
                        return xx
                    return None
                xx = res.x
                if tier != "C":
                    i = tiers.index(tier)
                    v = max(0.0, float(T[i] @ xx))
                    # an optimum of zero is held at zero, so a lower tier cannot spend the tolerance
                    hi[cap_rows[i]] = 0.0 if v <= ZERO_TIER else v + TOL_ABS[tier] + TOL_REL * abs(v)
            return xx

        tT = ("T",) if hv is not None else ()
        if self.order == "services_first":
            main = ("B",) + (("A",) if self.voltage_rows else ()) + (("AH",) if self.hedge else ()) + tT + ("C",)
        else:
            main = (("A",) if self.voltage_rows else ()) + ("B",) + (("AH",) if self.hedge else ()) + tT + ("C",)
        # fast path: hard rows and envelope met exactly
        ub_fast = ub.copy()
        for nm in ("hlo", "hhi", "gi", "ge"):
            ub_fast[ix(nm)] = 0.0
        pre = (("H1",) if self.voltage_rows else ()) + (("H2",) if self.envelope else ())

        def full(order):
            n0 = len(stages)
            hi[cap_rows] = INF
            xx = cascade(order, ub_fast)
            rel = False
            if xx is None and stages[-1]["status"] in (2, 4) and len(stages) == n0 + 1:  # infeasible at the first stage
                rel = True
                hi[cap_rows] = INF
                xx = cascade(pre + order, ub)
            return xx, rel

        rf_info = None
        if hv is not None and hv["method"] == "relax_fix":                 # dev21 (module text)
            passno[0] = 1
            integrality[ix("hx")] = 0
            x1, rel1 = full(main)
            st1 = stopped.pop("at", None)
            complete = x1 is not None and st1 not in ("A", "AH", "T")
            xv = np.clip(x1[ix("hx")], 0.0, 1.0) if complete else np.zeros((hv["C"], hv["S"]))
            pick = self._round_events(xv)
            lb[ix("hx")] = pick
            ub[ix("hx")] = pick
            ub_fast[ix("hx")] = pick
            frac = (xv > 0.01) & (xv < 0.99)
            t1 = [s_ for s_ in stages if s_["tier"] == "T" and s_.get("pass") == 1]
            rf_info = {"pass1_ok": x1 is not None, "pass1_stopped_at": st1, "pass1_relaxed_hard_rows": rel1,
                       "pass1_T_method": t1[-1].get("method") if (complete and t1) else None,     # dev22
                       "complete": bool(complete), "at_least_half": int((xv >= 0.5).sum()), "fractional": int(frac.sum()),
                       "max_dist_from_integer": float(np.minimum(xv, 1.0 - xv).max()) if xv.size else 0.0,
                       "pass1_T": float(T_report[tiers.index("T")] @ x1) if complete else None}
            passno[0] = 2
            x, relaxed = full(tuple(t_ for t_ in main if t_ != "T"))
        else:
            x, relaxed = full(main)
        out = {"ok": x is not None, "stages": stages, "relaxed_hard_rows": relaxed, "binaries_used": bool(use_binaries),
               "stopped_at": stopped.get("at"), "mu_e0": prices.get("mu", {}).get("mu"),
               "mu_check": prices.get("mu", {}).get("check"),
               "seconds": None, "n_vars": n, "n_rows": M["m"]}
        if x is None:
            out["seconds"] = time.perf_counter() - t_start
            return out
        x = np.where(np.abs(x) < 1e-9, 0.0, x)
        pcv, pdv = x[ix("pc")], x[ix("pd")]
        simult = np.argwhere(np.minimum(pcv, pdv) > SIMULT_KW)
        if len(simult) and not use_binaries and self.simultaneous == "binaries":
            again = self.solve(dyn, use_binaries=True, time_budget=time_budget, _deadline=deadline)
            again["stages"] = stages + again["stages"]
            again["simultaneous_steps_relaxed"] = int(len(simult))
            again["seconds"] = time.perf_counter() - t_start
            return again
        p = pdv - pcv
        lever = self.Kb @ (p - d["p_tou"]) + self.Kev[:, None] * x[ix("cev")][None, :]
        if G:
            lever = lever + self.Kdr @ x[ix("r")]
        if P:
            lever = lever - self.Kpv @ x[ix("cpv")]
        lever_hi = lever
        if hv is not None:
            lever_hi = lever - hv["Kh"] @ x[ix("hd")]
            lever = lever - hv["Kh"] @ x[ix("hu")]
            xs = np.round(x[ix("hx")]).astype(int)
            out["hvac"] = {"x": xs, "chosen": [(int(c), int(s_)) for c, s_ in np.argwhere(xs > 0)],
                           "up": x[ix("hu")], "down": x[ix("hd")], "mid": x[ix("hm")],
                           "offered": int((d["hvac_ok"] > 0.5).sum()), "method": hv["method"], "relax_fix": rf_info}
        out.update({
            "p": p, "pc": pcv, "pd": pdv, "e": x[ix("e")], "cev": x[ix("cev")], "r": x[ix("r")], "cpv": x[ix("cpv")],
            "V": d["V0"] + lever if self.voltage_rows else None, "tier_order": self.order,
            "V_hi": d["V0_hi"] + lever_hi if self.voltage_rows else None, "imp": x[ix("imp")], "exp": x[ix("exp")],
            "sT": x[ix("sT")], "sP": x[ix("sP")], "sig": x[ix("sig")],
            "sev": x[ix("sev")] if self.evening else None,
            "sH": x[ix("sH")] if self.hedge else None,
            "q_lo": x[ix("qlo")] if (self.voltage_rows and self.rx is not None) else None,
            "q_hi": x[ix("qhi")] if (self.voltage_rows and self.rx is not None) else None,
            "tiers": {t: float(T_report[i] @ x) for i, t in enumerate(tiers)},
            "simultaneous_steps": int(len(simult)), "seconds": time.perf_counter() - t_start,
        })
        return out

    def _round_events(self, xv):
        """dev21: the events of a relaxed solution xv (C, S): value at least 0.5, in order of value (ties by type, then
        start step), each kept only if its window does not overlap one kept at the same building."""
        hv = self.hv
        pick = np.zeros_like(xv)
        kept = []
        order = np.lexsort((np.arange(xv.size) % xv.shape[1], np.arange(xv.size) // xv.shape[1], -xv.ravel()))
        for f in order:
            c, s_ = divmod(int(f), xv.shape[1])
            if xv[c, s_] < 0.5:
                break
            g_ = hv["g_of"][c]
            if all(not (hv["g_of"][c2] == g_ and s_ < s2 + hv["w"][c2] and s2 < s_ + hv["w"][c]) for c2, s2 in kept):
                kept.append((c, s_))
                pick[c, s_] = 1.0
        return pick

    def _t_ipm(self, c, A, lo, hi, lb, ub, deadline, incumbent, stages):
        """dev22: tier T's LP solved again by interior point after milp did not end optimal; the stage is appended to
        stages. Rows with equal finite bounds are equalities, the others are split into upper rows (as in D-E2's
        variant (c), b1report/de2_diag.py). Returns an object with x, fun, status, success (success only if accepted)."""
        t0 = time.perf_counter()
        left = deadline - t0
        st = {"tier": "T", "method": "ipm", "status": 1, "ok": False, "value": None, "seconds": 0.0, "binaries": False,
              "accepted": False}
        out = _Res(None, None, 1, False)
        if left <= 0.01:
            st["message"] = "no time left"
            stages.append(st)
            return out
        A = sp.csr_matrix(A)
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        lb, ub = np.asarray(lb, float), np.asarray(ub, float)
        eq = np.isfinite(lo) & np.isfinite(hi) & (lo == hi)
        up = np.isfinite(hi) & ~eq
        dn = np.isfinite(lo) & ~eq
        r = linprog(c, A_ub=sp.vstack([A[up], -A[dn]]).tocsr(), b_ub=np.r_[hi[up], -lo[dn]],
                    A_eq=A[eq] if eq.any() else None, b_eq=lo[eq] if eq.any() else None,
                    bounds=np.c_[lb, ub], method="highs-ipm", options={"time_limit": float(left)})
        st["status"] = int(r.status)
        if r.status != 0:
            st["message"] = str(r.message)
        if r.status == 0 and r.x is not None:
            x = np.asarray(r.x, float)
            ax = A @ x
            viol = float(max(0.0, np.max(lo - ax), np.max(ax - hi), np.max(lb - x), np.max(x - ub)))
            val = float(c @ x)
            ref = float(c @ incumbent) if incumbent is not None else INF
            ok = bool(viol <= IPM_ACCEPT and val <= ref + TOL_ABS["T"] + TOL_REL * abs(ref))
            st.update({"violation": viol, "value": val if ok else None, "incumbent_value": ref, "accepted": ok,
                       "ok": ok})
            if not ok:
                st["message"] = "not accepted: violation %.3g, value %.12g against the incumbent's %.12g" % (
                    viol, val, ref)
            out = _Res(x if ok else None, val if ok else None, int(r.status), ok)
        st["seconds"] = time.perf_counter() - t0
        stages.append(st)
        return out

    def _prices(self, c, A, lo, hi, lb, ub, eb_group, value):
        """dev16: tier A solved again as an LP for its duals; the price of each battery's stored energy at the start."""
        t0 = time.perf_counter()
        A = sp.csr_matrix(A)
        lo, hi = np.asarray(lo, float).copy(), np.asarray(hi, float).copy()
        eq = np.isfinite(lo) & np.isfinite(hi) & (np.abs(hi - lo) <= 1e-12)
        up, dn = np.isfinite(hi) & ~eq, np.isfinite(lo) & ~eq
        res = linprog(c, A_ub=sp.vstack([A[up], -A[dn]]).tocsr(), b_ub=np.r_[hi[up], -lo[dn]], A_eq=A[eq], b_eq=lo[eq],
                      bounds=np.c_[lb, ub], method="highs")
        check = {"status": int(res.status), "lp_value": float(res.fun) if res.status == 0 else None,
                 "tier_value": float(value), "seconds": time.perf_counter() - t0}
        if res.status != 0 or abs(res.fun - value) > 1e-6 + 1e-6 * abs(value):
            return {"mu": None, "check": check}
        y = np.zeros(len(lo))
        y[np.flatnonzero(eq)] = res.eqlin.marginals
        nu = int(up.sum())
        y[np.flatnonzero(up)] += res.ineqlin.marginals[:nu]
        y[np.flatnonzero(dn)] -= res.ineqlin.marginals[nu:]
        a, cnt = eb_group
        yb = y[a:a + cnt].reshape(self.J, self.K)
        return {"mu": [max(0.0, -float(v)) for v in yb[:, 0]], "check": check}

    # ------------------------------------------------------------------ input checks
    def _check(self, dyn):
        K, J, B, G, P = self.K, self.J, self.B, self.G, self.P
        d = {}

        def arr(key, shape, default=None, nonneg=False):
            v = dyn.get(key, default)
            if v is None:
                raise ValueError("missing input: %s" % key)
            a = np.broadcast_to(np.asarray(v, float), shape).astype(float)
            if not np.isfinite(a).all():
                raise ValueError("non-finite input: %s" % key)
            if nonneg and (a < 0).any():
                raise ValueError("negative input: %s" % key)
            d[key] = a

        arr("e0", (J,), nonneg=True); arr("p_prev", (J,), 0.0); arr("p_tou", (J, K))
        arr("ev_fc", (K,), nonneg=True); arr("load_fc", (G, K), 0.0, nonneg=True); arr("pv_fc", (P, K), 0.0, nonneg=True)
        arr("pnet", (K,)); arr("price", (K,), nonneg=True); arr("reserve", (J,), 0.0, nonneg=True)
        if self.voltage_rows:
            arr("V0", (B, K)); arr("V0_hi", (B, K), dyn.get("V0"))
            arr("beta_lo", (B, K), 0.0, nonneg=True); arr("beta_hi", (B, K), 0.0, nonneg=True)
            d["m"] = float(dyn["m"])
            if not 0 <= d["m"] <= V_PV - V_LO:
                raise ValueError("m must lie between 0 and %.1f V" % (V_PV - V_LO))
            if (d["V0_hi"] < d["V0"] - 1e-9).any():
                raise ValueError("V0_hi must not be below V0")
            if (d["beta_lo"] > d["m"] + 1e-9).any():
                raise ValueError("beta_lo must not exceed m (the hard row would bind before the target row)")
            if self.hedge:
                arr("beta_hedge", (B, K), nonneg=True)
                if (d["m"] + d["beta_hedge"] > V_PV - V_LO + 1e-9).any():
                    raise ValueError("beta_hedge would put the hedged target above %.1f V" % V_PV)
            if self.rx is not None:
                arr("Q0", (K,)); arr("Q0_hi", (K,), dyn.get("Q0"))
                arr("H_pv", (len(self.rx["pv_units"]), K), 0.0, nonneg=True)
                fa = np.broadcast_to(np.asarray(dyn.get("form_abs", False), bool), (K,)).copy()
                d["form_abs"] = fa
        else:
            d["V0"] = d["V0_hi"] = np.zeros((B, K)); d["m"] = 0.0
        if self.envelope:
            arr("imp_env", (K,), nonneg=True); arr("exp_env", (K,), nonneg=True)
        if self.hv is not None:
            hv = self.hv
            arr("hvac_ok", (hv["C"], hv["S"]))
            arr("hvac_L", (3, hv["C"], hv["S"], K), 0.0)
            arr("hvac_fix", (3, hv["G"], K), 0.0)
            if not np.isin(d["hvac_ok"], (0.0, 1.0)).all():
                raise ValueError("hvac_ok must hold 0 or 1")
            if (d["hvac_L"][0] < d["hvac_L"][1] - 1e-9).any() or (d["hvac_fix"][0] < d["hvac_fix"][1] - 1e-9).any():
                raise ValueError("hvac: the up side must not lie below the down side")
        if self.evening:
            arr("eve_req", (K,), 0.0, nonneg=True); arr("eve_cost", (K,), 0.0, nonneg=True)
            if (d["eve_req"] > self.emax.sum() + 1e-6).any():
                raise ValueError("eve_req above the planner's total upper energy limit")
        for key in ("price_exp", "omega", "rho"):
            d[key] = float(dyn.get(key, 0.0))
            if d[key] < 0 or not np.isfinite(d[key]):
                raise ValueError("%s must be finite and non-negative" % key)
        if d["price_exp"] > d["price"].min() + 1e-12:
            raise ValueError("price_exp above the import price would make tier C unbounded")
        tol = E_TOL_FRAC * self.emax
        if (d["e0"] < self.emin - tol).any() or (d["e0"] > self.emax + tol).any():
            raise ValueError("measured energy is more than %.0f %% of the upper energy limit outside the effective limits"
                             % (100 * E_TOL_FRAC))
        if (np.abs(d["p_tou"]) > self.pmax[:, None] + 1e-9).any():
            raise ValueError("p_tou exceeds the battery rating")
        return d

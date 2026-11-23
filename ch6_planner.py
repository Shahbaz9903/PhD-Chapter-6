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
    imp - exp = Pnet + sum p_tou - sum u                    feeder-head balance
    -exp_env <= imp - exp <= imp_env                        envelope (optional); slack in tier H2
    sig_j >= R_j - e[j,K-1]                                 terminal reserve shortfall
    w[j,k] >= |p[j,k] - p[j,k-1]|                           power-change term (p[j,-1] = p_prev)

Tiers, minimised in this order, each capped at its optimum plus a tolerance before the next:
    H1  volt-hours outside the hard rows      (solved only if the hard rows cannot all be met)
    H2  kWh outside the envelope              (solved only if the envelope cannot be met)
    A   volt-hours below the target and above the PV-bus target
    B   kWh of EV curtailed + load shed + PV curtailed
    C   energy cost + omega * reserve shortfall + rho * power changes

Battery exclusivity binaries are left out. Every solution is checked; if a battery charges and
discharges in the same step, the cascade is solved again with the binaries (use_binaries).
Solver: HiGHS through scipy.optimize.milp (scipy >= 1.9; the campaign PC has scipy 1.18.1).
"""
import time
import numpy as np
from scipy import sparse as sp
from scipy.optimize import Bounds, LinearConstraint, milp

V_LO, V_HI, V_PV = 216.0, 253.0, 245.5
EV_MAX_FRAC, DR_MAX_FRAC = 0.8, 0.3
TIERS = ("H1", "H2", "A", "B", "C")
TOL_ABS = {"H1": 1e-5, "H2": 1e-4, "A": 1e-5, "B": 1e-4}      # cap = optimum + TOL_ABS + TOL_REL * |optimum|
TOL_REL = 1e-7
ZERO_TIER = 1e-9                                               # a tier optimum at or below this is capped at exactly zero
E_TOL_FRAC = 0.01                                              # measured energy may lie this share of the upper energy limit outside the limits
SIMULT_KW = 1e-4                                               # charge and discharge both above this = simultaneous
INF = np.inf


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
      envelope: True adds the envelope rows (imp_env, exp_env are then needed in solve()).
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

    # ------------------------------------------------------------------ model
    def _build(self, binaries):
        K, J, B, G, P, Q = self.K, self.J, self.B, self.G, self.P, self.Q
        ix = _Index()
        for name, shape in (("pc", (J, K)), ("pd", (J, K)), ("e", (J, K)), ("cev", (K,)), ("r", (G, K)),
                            ("cpv", (P, K)), ("sT", (B, K)), ("sP", (Q, K)), ("hlo", (B, K)), ("hhi", (B, K)),
                            ("imp", (K,)), ("exp", (K,)), ("gi", (K,)), ("ge", (K,)), ("sig", (J,)), ("w", (J, K))):
            ix.add(name, *shape)
        if binaries:
            ix.add("z", J, K)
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

        def vlin(rr, buses):
            """rr: (len(buses), K) row ids; adds the lever part of V at those buses."""
            nb = len(buses)
            put(rr[:, None, :], pd[None, :, :], self.Kb[buses][:, :, None])
            put(rr[:, None, :], pc[None, :, :], -self.Kb[buses][:, :, None])
            put(rr, ix("cev")[None, :], self.Kev[buses][:, None])
            if G:
                put(rr[:, None, :], ix("r")[None, :, :], self.Kdr[buses][:, :, None])
            if P:
                put(rr[:, None, :], ix("cpv")[None, :, :], -self.Kpv[buses][:, :, None])

        if self.voltage_rows:
            allb = np.arange(B)
            rr = block("VLO", B * K).reshape(B, K); vlin(rr, allb); put(rr, ix("hlo"), 1.0)
            rr = block("VHI", B * K).reshape(B, K); vlin(rr, allb); put(rr, ix("hhi"), -1.0)
            rr = block("VT", B * K).reshape(B, K); vlin(rr, allb); put(rr, ix("sT"), 1.0)
            if Q:
                rr = block("VP", Q * K).reshape(Q, K); vlin(rr, self.pv_buses); put(rr, ix("sP"), -1.0)
        # feeder head
        hd = block("HEAD", K)
        put(hd, ix("imp"), 1.0); put(hd, ix("exp"), -1.0)
        put(hd[None, :], pd, 1.0); put(hd[None, :], pc, -1.0)
        put(hd, ix("cev"), 1.0)
        if G:
            put(hd[None, :], ix("r"), 1.0)
        if P:
            put(hd[None, :], ix("cpv"), -1.0)
        if self.envelope:
            ei = block("ENVI", K); put(ei, ix("imp"), 1.0); put(ei, ix("exp"), -1.0); put(ei, ix("gi"), -1.0)
            ee = block("ENVE", K); put(ee, ix("exp"), 1.0); put(ee, ix("imp"), -1.0); put(ee, ix("ge"), -1.0)
        # terminal reserve
        rs = block("RES", J); put(rs, ix("sig"), 1.0); put(rs, e[:, -1], 1.0)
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
        cap = block("CAP", len(TIERS))
        # tier vectors
        T = np.zeros((len(TIERS), n))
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
        # tier C is filled per solve (tariff, omega, rho); CAP rows hold tiers H1..B
        for i in range(4):
            nz = np.nonzero(T[i])[0]
            put(cap[i], nz, T[i, nz])
        A = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(nrow[0], n))
        return {"ix": ix, "n": n, "A": A, "groups": groups, "T": T, "m": nrow[0]}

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
            if Q:
                hi[rows("VP")] = (V_PV - c_hi[self.pv_buses]).ravel()
        lo[rows("HEAD")] = hi[rows("HEAD")] = d["pnet"] + d["p_tou"].sum(axis=0)
        if self.envelope:
            hi[rows("ENVI")] = d["imp_env"]; hi[rows("ENVE")] = d["exp_env"]
        lo[rows("RES")] = d["reserve"]
        for name, sgn in (("RUP", 1.0), ("RDN", -1.0)):
            r0 = np.zeros((J, K)); r0[:, 0] = -sgn * d["p_prev"]
            lo[rows(name)] = r0.ravel()
        if use_binaries:
            hi[rows("BINC")] = 0.0
            hi[rows("BIND")] = np.repeat(self.pmax, K)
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
        integrality = np.zeros(n)
        if use_binaries:
            ub[ix("z")] = 1.0; integrality[ix("z")] = 1
        # tier C
        T = M["T"].copy()
        T[4, ix("imp")] = self.dt * d["price"]
        T[4, ix("exp")] = -self.dt * d["price_exp"]
        T[4, ix("sig")] = d["omega"]
        T[4, ix("w")] = d["rho"]
        cap_rows = np.arange(g["CAP"][0], g["CAP"][0] + len(TIERS))
        stages, x = [], None

        def run(tier, ub_now):
            i = TIERS.index(tier)
            t0 = time.perf_counter()
            left = deadline - t0
            if left <= 0.01:
                stages.append({"tier": tier, "status": 1, "ok": False, "value": None, "seconds": 0.0,
                               "binaries": bool(use_binaries)})
                return None
            res = milp(T[i], constraints=LinearConstraint(M["A"], lo, hi), bounds=Bounds(lb, ub_now),
                       integrality=integrality, options={"time_limit": float(left), "presolve": True,
                                                         "mip_rel_gap": 0.0})
            st = {"tier": tier, "status": int(res.status), "ok": bool(res.success and res.x is not None),
                  "value": float(res.fun) if res.success else None, "seconds": time.perf_counter() - t0,
                  "binaries": bool(use_binaries)}
            stages.append(st)
            return res

        def cascade(order, ub_now):
            xx = None
            for tier in order:
                res = run(tier, ub_now)
                if res is None or not stages[-1]["ok"]:
                    return None
                xx = res.x
                if tier != "C":
                    i = TIERS.index(tier)
                    v = max(0.0, float(T[i] @ xx))
                    # an optimum of zero is held at zero, so a lower tier cannot spend the tolerance
                    hi[cap_rows[i]] = 0.0 if v <= ZERO_TIER else v + TOL_ABS[tier] + TOL_REL * abs(v)
            return xx

        main = (("A",) if self.voltage_rows else ()) + ("B", "C")
        # fast path: hard rows and envelope met exactly
        ub_fast = ub.copy()
        for nm in ("hlo", "hhi", "gi", "ge"):
            ub_fast[ix(nm)] = 0.0
        x = cascade(main, ub_fast)
        relaxed = False
        if x is None and stages[-1]["status"] in (2, 4) and len(stages) == 1:  # infeasible at the first stage
            relaxed = True
            hi[cap_rows] = INF
            pre = (("H1",) if self.voltage_rows else ()) + (("H2",) if self.envelope else ())
            x = cascade(pre + main, ub)
        out = {"ok": x is not None, "stages": stages, "relaxed_hard_rows": relaxed, "binaries_used": bool(use_binaries),
               "seconds": None, "n_vars": n, "n_rows": M["m"]}
        if x is None:
            out["seconds"] = time.perf_counter() - t_start
            return out
        x = np.where(np.abs(x) < 1e-9, 0.0, x)
        pcv, pdv = x[ix("pc")], x[ix("pd")]
        simult = np.argwhere(np.minimum(pcv, pdv) > SIMULT_KW)
        if len(simult) and not use_binaries:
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
        out.update({
            "p": p, "pc": pcv, "pd": pdv, "e": x[ix("e")], "cev": x[ix("cev")], "r": x[ix("r")], "cpv": x[ix("cpv")],
            "V": d["V0"] + lever if self.voltage_rows else None,
            "V_hi": d["V0_hi"] + lever if self.voltage_rows else None, "imp": x[ix("imp")], "exp": x[ix("exp")],
            "sT": x[ix("sT")], "sP": x[ix("sP")], "sig": x[ix("sig")],
            "tiers": {t: float(T[i] @ x) for i, t in enumerate(TIERS)},
            "simultaneous_steps": int(len(simult)), "seconds": time.perf_counter() - t_start,
        })
        return out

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
        else:
            d["V0"] = d["V0_hi"] = np.zeros((B, K)); d["m"] = 0.0
        if self.envelope:
            arr("imp_env", (K,), nonneg=True); arr("exp_env", (K,), nonneg=True)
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

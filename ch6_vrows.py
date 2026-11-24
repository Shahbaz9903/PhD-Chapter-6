"""Linear form L1 of voltage model M1 for the planner's voltage rows (Part 1b, item 1).

M1 (ch6_vmodel.py):  v = v0 + w + s (Q(v, H) - Q0),   w = K du,   Q = sum_j H_j f(v_bj),   Q0 = sum_j H0_j f(v0_bj).

L1 linearises M1 about the no-action point (v0, H0) of each step, with the reactive response solved exactly
for that linearisation:

    g_j = H0_j f'(v0_bj)          (<= 0: the inverters withdraw support as the voltage rises)
    a   = sum_j g_j s_bj          (<= 0)
    F   = sum_j f(v0_bj) dH_j     (the change of reactive power from the change of headroom)
    dv  = w + s (sum_j g_j w_bj + F) / (1 - a)

so  dv = M w + s F / (1 - a),  with  M = I + s gE / (1 - a),  gE[b'] = sum over units j at bus b' of g_j.

Headroom. A battery's headroom H(p) = c sqrt(kva^2 - p^2) is concave in its power p. L1 replaces it by the
chord from p = 0 to p = pmax:  H_lin(|p|) = H(0) - kappa |p|,  kappa = (H(0) - H(pmax)) / pmax,  which lies at
or below H on [-pmax, pmax]. So dH_j = H(0) - kappa |p_j| - H0_j with |p_j| = pd_j + pc_j in the planner. With
f >= 0 (injection) less headroom means a lower voltage, and with f <= 0 (absorption) a higher one, so the chord
errs on the side of the row that binds in each regime. PV headroom is taken as at no action (PV curtailment by
the planner is not credited with extra reactive support).

f' is the slope of the curve at v0: -1/(V2 - V1) inside (V1, V2), -1/(V4 - V3) inside (V3, V4), 0 elsewhere
(at a breakpoint the slope of the side towards the dead band is used). L1 is exact for M1 when every bus stays
inside one segment of the curve and no battery power changes; the check on the development runs gives its error
otherwise.
"""
import numpy as np

import ch6_vmodel as M


def vv_slope(v, curve):
    """df/dv of the volt-var curve (per volt), at v (volts)."""
    v1, v2, v3, v4 = M.check_curve(curve)
    v = np.asarray(v, float)
    return np.where((v > v1) & (v < v2), -1.0 / (v2 - v1), np.where((v > v3) & (v < v4), -1.0 / (v4 - v3), 0.0))


def battery_chord(units, const, pmax):
    """(H(0), kappa) per battery unit: the chord of the headroom from 0 to pmax kW. pmax: dict name -> kW."""
    h0, kap = [], []
    for u in units:
        if u["kind"] != "bess":
            continue
        hz = float(M.battery_headroom(0.0, u["kva"], const["qmax_frac"]))
        pm = float(pmax[u["name"]])
        if not 0.0 < pm <= u["kva"]:
            raise ValueError("pmax of %s (%s kW) is not within its kVA rating" % (u["name"], pm))
        hp = float(M.battery_headroom(pm, u["kva"], const["qmax_frac"]))
        h0.append(hz)
        kap.append((hz - hp) / pm)
    return np.array(h0), np.array(kap)


def coefficients(v0, H0, units, s, curve):
    """For each row of v0 (N, B) with no-action headroom H0 (N, U): the matrix M (N, B, B) that maps w = K du to
    the voltage change, and the vectors s f_j / (1 - a) (N, B, U) that map a headroom change of unit j to it."""
    v0, H0, s = (np.asarray(x, float) for x in (v0, H0, s))
    idx = np.array([u["bus_index"] for u in units])
    N, B = v0.shape
    g = H0 * vv_slope(v0[:, idx], curve)                         # (N, U)
    a = (g * s[idx][None, :]).sum(axis=1)                         # (N,)
    gE = np.zeros((N, B))
    np.add.at(gE, (slice(None), idx), g)                          # sum of g over the units at each bus
    Mm = np.eye(B)[None, :, :] + s[None, :, None] * gE[:, None, :] / (1.0 - a)[:, None, None]
    fv = M.vv_fraction(v0[:, idx], curve)                         # (N, U)
    Fc = s[None, :, None] * fv[:, None, :] / (1.0 - a)[:, None, None]
    return Mm, Fc


def predict(v0, w, H0, units, s, curve, abs_p, const, pmax):
    """Voltage by L1 (N, B) for matrix change w = K du (N, B) and battery |power| abs_p (N, J), J the batteries in
    unit order. Every other unit's headroom is taken as at no action."""
    Mm, Fc = coefficients(v0, H0, units, s, curve)
    hz, kap = battery_chord(units, const, pmax)
    jb = [i for i, u in enumerate(units) if u["kind"] == "bess"]
    dH = np.zeros_like(np.asarray(H0, float))
    dH[:, jb] = hz[None, :] - kap[None, :] * np.asarray(abs_p, float) - np.asarray(H0, float)[:, jb]
    return np.asarray(v0, float) + np.einsum("nbc,nc->nb", Mm, np.asarray(w, float)) + np.einsum("nbu,nu->nb", Fc, dH)


# ------------------------------------------------------------------------------------------------- form L2
# L2: rows that bound M1 from the safe side, linear in the levers with one extra variable per step.
#
# M1 per step: v = A + s Q,  A = v0 + w - s Q0,  Q = sum_j H_j f(v_bj).  Q is the unique root of Q = Phi(Q), with
# Phi decreasing; so for any map Phi_low <= Phi the root Q_low <= Q, and for Phi_up >= Phi the root Q_up >= Q.
#
# Lower rows (v >= L): f(v) >= min(1, e(v)), e(v) = (V2 - v)/(V2 - V1), for every v (e <= f in the dead band and
# above), and H_j >= H(0)_j - kappa_j |p_j| for a battery (the chord). Hence, with variables q, z_j:
#     z_j <= 1,   z_j <= e(A_bj + s_bj q),   sum_j Hz_j z_j - sum_batteries kappa_j |p_j| >= q,   A_b + s_b q >= L_b
# implies Phi(q) >= q, so Q >= q and v_b >= A_b + s_b q >= L_b. (H z >= Hz z - kappa |p| for any z <= 1 because
# 0 <= Hz - H <= kappa |p|.) The rows are exact for M1 where every inverter bus lies at or below V2 and no battery
# power changes; elsewhere they are conservative.
#
# Upper rows (v <= U): two upper bounds of f hold for every v: f(v) <= max(e(v), 0) (form "dead", tight at or
# below V3, blind to absorption above it), and f(v) <= max(e(v), x(v), -1), x(v) = (V3 - v)/(V4 - V3) (form
# "abs", tight above V3, loose in the dead band). Each gives valid rows on its own; the planner picks one per step
# before the solve, "dead" where every bus's no-action voltage is below V3 and "abs" otherwise, so the choice
# changes only how tight the rows are, never whether they hold. For form "abs", and
# H(pmax)_j <= H_j <= Hz_j. With variables q, u_j = u+_j - u-_j (u+, u- >= 0):
#     u_j >= e(A_bj + s_bj q),  u_j >= x(A_bj + s_bj q),  u_j >= -1     (form "dead": u_j >= e, u_j >= 0)
#     sum_j (Hz_j u+_j - Hmin_j u-_j) <= q,   A_b + s_b q <= U_b
# implies Phi(q) <= q, so Q <= q and v_b <= U_b. Exact for M1 where every inverter bus lies between V3 and V4 and
# every battery is at the bound of headroom used; conservative elsewhere (loose in the dead band, far from U).


def upper_form(v0, curve):
    """Per row of v0 (N, B): True where the upper rows take form "abs" (some bus at or above V3), else "dead"."""
    return np.asarray(v0, float).max(axis=1) >= M.check_curve(curve)[2]


def l2_bounds(v0, w, H0, units, s, curve, abs_p, const, pmax, H_pv=None, form_abs=None):
    """The tightest voltages the L2 rows certify, for given levers: (v_low, v_up), each (N, B), with
    v_low <= M1 <= v_up. abs_p (N, J) battery |power|; H_pv (N, U) headroom of the PV units (default H0)."""
    v0, w, H0, s = (np.asarray(x, float) for x in (v0, w, H0, s))
    v1, v2, v3, v4 = M.check_curve(curve)
    idx = np.array([u["bus_index"] for u in units])
    jb = [i for i, u in enumerate(units) if u["kind"] == "bess"]
    hz, kap = battery_chord(units, const, pmax)
    hmin = hz - kap * np.array([float(pmax[u["name"]]) for u in units if u["kind"] == "bess"])
    q0 = (H0 * M.vv_fraction(v0[:, idx], curve)).sum(axis=1)
    A = v0 + w - s[None, :] * q0[:, None]
    Hup = np.array(H0 if H_pv is None else H_pv, float).copy()
    Hlo, Hdn = Hup.copy(), Hup.copy()
    Hlo[:, jb] = hz[None, :]
    Hup[:, jb] = hz[None, :]
    Hdn[:, jb] = hmin[None, :]
    loss = (kap[None, :] * np.asarray(abs_p, float)).sum(axis=1)
    tot = Hup.sum(axis=1) + 1.0

    def root(phi):
        lo, hi = -2.0 * tot, 2.0 * tot
        for _ in range(M.BISECTIONS):
            mid = 0.5 * (lo + hi)
            up = mid - phi(mid) > 0.0
            hi = np.where(up, mid, hi)
            lo = np.where(up, lo, mid)
        return 0.5 * (lo + hi)

    def vj(q):
        return A[:, idx] + s[idx][None, :] * q[:, None]

    def phi_low(q):
        e = (v2 - vj(q)) / (v2 - v1)
        return (Hlo * np.minimum(1.0, e)).sum(axis=1) - loss

    fa = upper_form(v0, curve) if form_abs is None else np.broadcast_to(np.asarray(form_abs, bool), (len(v0),))

    def phi_up(q):
        v = vj(q)
        e = (v2 - v) / (v2 - v1)
        u = np.where(fa[:, None], np.maximum(np.maximum(e, (v3 - v) / (v4 - v3)), -1.0), np.maximum(e, 0.0))
        return (np.where(u >= 0, Hup * u, Hdn * u)).sum(axis=1)

    ql, qu = root(phi_low), root(phi_up)
    return A + s[None, :] * ql[:, None], A + s[None, :] * qu[:, None]

"""Voltage model M1 of the third addendum to registration Part 0.

The measured matrix K gives the voltage change per kW of net injection with the inverters' reactive power
held. In every campaign run Layer 1 (volt-var) is on, and its reactive power moves with the voltage, so the
voltage change between two runs is the matrix's change plus the effect of the change in reactive power:

    v_hat[b] = v_ref[b] + (K (inj - inj_ref))[b] + s[b] * (Q_hat - Q_ref)
    Q_hat    = sum over inverter units j of  H_j(p_j) * f(v_hat[bus of j])          (a fixed point)
    Q_ref    = the same sum at the reference run's own voltages and powers

f is the volt-var curve in force (read from the scenario configuration, not from the engine's defaults),
H_j the reactive headroom of unit j at its active power p_j, and s[b] volts per kvar of total inverter
reactive power, one value per bus, fitted on runs named in the model file. The fixed point is solved by
bisection: with every s >= 0 the right-hand side does not rise with Q, so the root is unique.

Nothing here imports or runs the simulator; its constants are read from the file's text.
"""
import ast

import numpy as np

CURVE_NAMES = ("VV_V1", "VV_V2", "VV_V3", "VV_V4")
PV_ON_KW = 1.0            # the engine gives a PV inverter no reactive power at or below this output
BISECTIONS = 60


def curve_in_force(config_path):
    """(V1, V2, V3, V4) in volts line to neutral as the scenario configuration sets them in apply():
    full injection at or below V1, none from V2 to V3, full absorption from V4. Each must be set exactly once,
    as a plain statement of apply(),  cosim.VV_Vn = volts_to_pu(<number>),  and the file must not touch the headroom
    constants. An assignment made in another way (setattr, a loop) is not seen here; the gate therefore also checks
    the curve against the logged reactive power of the runs it can."""
    with open(config_path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "apply"]
    if len(fn) != 1:
        raise ValueError("the scenario configuration does not define apply() exactly once")
    found = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for t in targets:
            for a in ast.walk(t):
                if isinstance(a, ast.Attribute) and a.attr in ("VV_QMAX_FRAC", "INVERTER_OVERSIZE"):
                    raise ValueError("the scenario configuration sets %s; the model takes it from the engine" % a.attr)
                if isinstance(a, ast.Attribute) and a.attr in CURVE_NAMES:
                    val = getattr(node, "value", None)
                    ok = (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(t, ast.Attribute)
                          and isinstance(t.value, ast.Name) and t.value.id == "cosim"
                          and isinstance(val, ast.Call) and isinstance(val.func, ast.Name)
                          and val.func.id == "volts_to_pu" and len(val.args) == 1 and not val.keywords
                          and isinstance(val.args[0], ast.Constant) and isinstance(val.args[0].value, (int, float))
                          and not isinstance(val.args[0].value, bool))
                    if not ok or a.attr in found:
                        raise ValueError("the scenario configuration does not set %s once as volts_to_pu(<number>)"
                                         % a.attr)
                    found[a.attr] = float(val.args[0].value)
    inside = {n.targets[0].attr for n in fn[0].body if isinstance(n, ast.Assign) and len(n.targets) == 1
              and isinstance(n.targets[0], ast.Attribute) and n.targets[0].attr in CURVE_NAMES}     # not under an if or a loop
    missing = [n for n in CURVE_NAMES if n not in found or n not in inside]
    if missing:
        raise ValueError("the scenario configuration does not set %s in apply()" % ", ".join(missing))
    curve = tuple(found[n] for n in CURVE_NAMES)
    check_curve(curve)
    return curve


def check_curve(curve):
    c = tuple(float(x) for x in curve)
    if len(c) != 4 or not all(np.isfinite(c)) or not (0.0 < c[0] < c[1] < c[2] < c[3]):
        raise ValueError("the volt-var breakpoints %s are not four rising voltages" % (curve,))
    return c


def vv_fraction(v, curve):
    """Share of the reactive headroom at voltage v (volts): +1 at or below V1, falling to 0 at V2, 0 to V3,
    falling to -1 at V4. The engine's _vv_fraction, for arrays."""
    v1, v2, v3, v4 = check_curve(curve)
    v = np.asarray(v, float)
    return np.where(v <= v1, 1.0, np.where(v < v2, (v2 - v) / (v2 - v1),
                    np.where(v <= v3, 0.0, np.where(v < v4, -(v - v3) / (v4 - v3), -1.0))))


def inverter_units(engine_path, buses):
    """The inverters that take part in volt-var, from the engine's text: every battery, and the PV systems
    grouped by bus. Returns (units, constants). A unit is a dict with kind ('bess' or 'pv'), bus, bus_index
    (position in `buses`), and for a battery name, column (its kW column) and kva; for a PV group kvas.
    Valid at PV scale 1 only: the engine multiplies a PV system's kVA by its PV scale, and this function does not."""
    from ch6_engine_read import battery_configs, constants
    c = constants(engine_path, ("INVERTER_OVERSIZE", "VV_QMAX_FRAC", "PV_SYSTEMS"))
    over, frac = float(c["INVERTER_OVERSIZE"]), float(c["VV_QMAX_FRAC"])
    if not (over >= 1.0 and 0.0 < frac <= 1.0):
        raise ValueError("the engine's inverter constants are not usable (oversize %s, share %s)" % (over, frac))
    buses = [str(b) for b in buses]
    units = []
    for cfg in battery_configs(engine_path):
        name, bus = str(cfg["name"]), str(cfg["bus"])
        if not name.startswith("BESS_") or bus not in buses:
            raise ValueError("battery %s at bus %s cannot be placed on the monitored buses" % (name, bus))
        units.append({"kind": "bess", "name": name, "bus": bus, "bus_index": buses.index(bus),
                      "column": "bess_%s_kw" % name[len("BESS_"):].lower(), "kva": float(cfg["kw_rated"]) * over})
    by_bus = {}
    for row in c["PV_SYSTEMS"]:
        by_bus.setdefault(str(row[1]), []).append(float(row[2]))
    for bus in by_bus:
        if bus not in buses:
            raise ValueError("a PV system sits at bus %s, which is not monitored" % bus)
    for bus in sorted(by_bus, key=buses.index):
        units.append({"kind": "pv", "bus": bus, "bus_index": buses.index(bus), "kvas": tuple(by_bus[bus])})
    return units, {"oversize": over, "qmax_frac": frac}


def battery_headroom(p_kw, kva, qmax_frac):
    """kvar: the share of sqrt(kVA^2 - kW^2) that volt-var may use, as the engine computes it."""
    p = np.asarray(p_kw, float)
    return qmax_frac * np.sqrt(np.maximum(0.0, kva ** 2 - p ** 2))


def pv_headroom(p_bus_kw, kvas, oversize, qmax_frac):
    """kvar of the PV systems at one bus, from the bus's total output. The results file gives the output per
    bus and not per system, so the systems of a bus are taken to run at one common share of their ratings.
    A system counts only while its own output is above PV_ON_KW."""
    p = np.asarray(p_bus_kw, float)
    g = p / float(sum(kvas))
    h = np.zeros_like(p)
    for k in kvas:
        h = h + np.where(g * k > PV_ON_KW, qmax_frac * k * np.sqrt(np.maximum(0.0, oversize ** 2 - g ** 2)), 0.0)
    return h


def pv_bus_output(df, units):
    """{bus: kW array} of available PV per PV bus from a results frame: buses 17 and 12 have their own
    column, and at most one further PV bus takes the rest of the total."""
    pv_buses = [u["bus"] for u in units if u["kind"] == "pv"]
    known = {b: df["pv_bus%s_kw" % b].to_numpy(float) for b in pv_buses if "pv_bus%s_kw" % b in df}
    rest = [b for b in pv_buses if b not in known]
    if len(rest) > 1:
        raise ValueError("the results file cannot give the PV output of buses %s separately" % ", ".join(rest))
    if rest:
        known[rest[0]] = df["pv_total_kw"].to_numpy(float) - sum(known.values())
    return known


def columns_needed(units):
    pv = [u["bus"] for u in units if u["kind"] == "pv"]
    return [u["column"] for u in units if u["kind"] == "bess"] + (["pv_total_kw"] if pv else [])


def headroom(df, units, const):
    """(N, U) kvar of headroom of each unit in each minute of a results frame."""
    pv = pv_bus_output(df, units)
    cols = []
    for u in units:
        if u["kind"] == "bess":
            cols.append(battery_headroom(df[u["column"]].to_numpy(float), u["kva"], const["qmax_frac"]))
        else:
            cols.append(pv_headroom(pv[u["bus"]], u["kvas"], const["oversize"], const["qmax_frac"]))
    return np.stack(cols, axis=1)


def unit_q(v, H, units, curve):
    """(N, U) kvar that each unit settles at when the bus voltages are v (N, B) volts."""
    idx = [u["bus_index"] for u in units]
    return np.asarray(H, float) * vv_fraction(np.asarray(v, float)[:, idx], curve)


def solve(base_v, H, units, s, q_ref, curve):
    """Closed-loop voltage (N, B) and total inverter reactive power (N,) for
        v = base_v + s * (Q - q_ref),   Q = sum_j H_j f(v[bus_j]).
    base_v is the reference voltage plus the matrix's change; q_ref the reference run's modelled total."""
    base_v, H, s, q_ref = (np.asarray(x, float) for x in (base_v, H, s, q_ref))
    idx = [u["bus_index"] for u in units]
    if (s[idx] < 0.0).any() or not np.isfinite(s).all():
        raise ValueError("a reactive coefficient at an inverter bus is negative or not a number; the fixed point "
                         "is then not unique")
    if (H < 0.0).any() or not (np.isfinite(H).all() and np.isfinite(base_v).all() and np.isfinite(q_ref).all()):
        raise ValueError("headroom, base voltage or reference reactive power is negative or not a number")
    tot = H.sum(axis=1)
    lo, hi = -tot, tot.copy()                        # |Q| cannot exceed the total headroom

    def excess(q):                                   # Q minus what the inverters would give at Q; rises with Q
        v = base_v[:, idx] + s[idx][None, :] * (q - q_ref)[:, None]
        return q - (H * vv_fraction(v, curve)).sum(axis=1)

    for _ in range(BISECTIONS):
        mid = 0.5 * (lo + hi)
        up = excess(mid) > 0.0
        hi = np.where(up, mid, hi)
        lo = np.where(up, lo, mid)
    q = 0.5 * (lo + hi)
    return base_v + s[None, :] * (q - q_ref)[:, None], q


def fit_s(resid, dq):
    """(B,) volts per kvar: least squares through the origin of the voltage change the matrix leaves
    unexplained, resid (N, B), on the change in total inverter reactive power, dq (N,)."""
    resid, dq = np.asarray(resid, float), np.asarray(dq, float)
    den = float(np.dot(dq, dq))
    if not den > 0.0:
        raise ValueError("the reactive power does not differ between the runs; no coefficient can be fitted")
    return (resid * dq[:, None]).sum(axis=0) / den


def predict(v_ref, pred_k, H, H_ref, units, s, curve):
    """Model M1. v_ref (N, B): voltages of the reference run. pred_k (N, B): K times the lever departures.
    H, H_ref (N, U): headroom in the predicted run and in the reference run.
    Returns (v_hat (N, B), Q_hat (N,), Q_ref (N,))."""
    q_ref = unit_q(v_ref, H_ref, units, curve).sum(axis=1)
    v_hat, q_hat = solve(np.asarray(v_ref, float) + np.asarray(pred_k, float), H, units, s, q_ref, curve)
    return v_hat, q_hat, q_ref

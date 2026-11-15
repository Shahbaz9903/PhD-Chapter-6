"""Read facts from g2b_engine.py without importing it (its top level opens the network and plots).

The battery class, the tariff function and the constants they use are taken from the source text with
ast and executed on their own. Used by the tests of the C4R schedule and by gate 4 (battery capacities).
"""
import ast
import types

WANT = ("TOU_PEAK_START_H", "TOU_PEAK_END_H", "OFFPEAK_SOC_TARGET", "SC_TAU_MIN", "SC_RAMP_FRAC",
        "INVERTER_OVERSIZE", "BESS_CONFIGS", "BESS_CHARGE_START_H", "BESS_CHARGE_END_H",
        "BESS_CHARGE_PCT", "BESS_DISCHARGE_START_H", "BESS_DISCHARGE_END_H", "BESS_DISCHARGE_PCT")


def engine_namespace(path):
    """Namespace with BESSController, is_tou_peak and the constants in WANT."""
    with open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    body = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in WANT:
            body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == "is_tou_peak":
            body.append(node)
        elif isinstance(node, ast.ClassDef) and node.name == "BESSController":
            body.append(node)
    ns = {}
    exec(compile(ast.Module(body=body, type_ignores=[]), path, "exec"), ns)
    return types.SimpleNamespace(**{k: v for k, v in ns.items() if not k.startswith("__")})


def battery_configs(path):
    """[{name, kw_rated, kwh_rated, eta, soc_min_pct, soc_max_pct, has_pv, ...}] as the engine defines them."""
    return [dict(c) for c in engine_namespace(path).BESS_CONFIGS]

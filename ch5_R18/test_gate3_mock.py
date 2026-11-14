"""test_gate3_mock.py - prove gate3_check.py on mock-engine runs BEFORE it
judges real ones.

Generates the seven Gate 3 runs (C0, C2, C3 at a 'normal' and a
'contingency' fake cell, plus a repeated C3) with the REAL engine loop and the
fake network of test_adapter_mock.py, writes them with the exact names and
files run_ch5.py produces into a TEMPORARY folder (your results folder is
never touched), and runs gate3_check.evaluate() on them.

Known answers asserted: all eight criteria are evaluated; G3.1 integrity
passes (metadata written as run_ch5 writes it); G3.3 physical validity
passes (real battery and EV models, SoC clip on); G3.8 determinism passes
(identical repeat). The remaining criteria are printed - on the fake network
their outcome is informative, not a test of the checker.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    M = ch5_guard.require(__file__, inputs=("g2b_engine.py", "Fb_Lookup_Table_v4.xlsx"))
else:
    M = ch5_guard.load_manifest()
import test_adapter_mock as T  # noqa: E402
import ch5_adapter as ad  # noqa: E402
import gate3_check as g3  # noqa: E402
from vr_c2 import C2Controller, LadderConfig  # noqa: E402
from vr_frontend import FrontEndConfig, ConditioningConfig  # noqa: E402


def make_run(out: Path, kind: str, src: str, rep: int = 1):
    pu = 1.0 if src == "25" else 0.97
    eng = T.fresh_engine(pv_scale=6.0, src_pu=pu)
    h = ad.Hooks()
    h.install(eng, pu)
    core = None
    if kind == "C2":
        fe = FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
        core = C2Controller(LadderConfig(background_rule="tou_shadow"), fe, ConditioningConfig(),
                            zone_temps=lambda: [h.twin.get("SBRC", {}).get("T_zone_C"),
                                                h.twin.get("Ent1", {}).get("T_zone_C")])
    elif kind == "C3":
        core = T.c3_core(eng)
    ctl = ad.Ch5Controller(kind, eng, h, ad.Features(True, True), core=core,
                           k_matrix=T.K, log_from_min=eng.LOG_FROM_MIN)
    name = g3.run_name(M["release"].split("-")[-1], kind, src, rep)
    with contextlib.redirect_stdout(io.StringIO()):
        eng.run_cosim(name, ctl, volt_var=(kind != "C0"))
    shutil.copy(Path(eng.OUTPUT_DIR) / f"{name}_results.csv", out / f"{name}_results.csv")
    ctl.write_side_log(out / f"{name}_ch5log.csv")
    cell = g3.CELLS[src][1]
    reg = M["k_matrices"][cell]
    meta = {"release": M["release"], "status": "complete", "run": name, "controller": kind,
            "k_matrix": {"cell": cell, "file": reg["file"], "sha256": reg["sha256"],
                         "measured": True},
            "delivery_exclusions": core.delivery_events if kind == "C3" else []}
    (out / f"{name}_meta.json").write_text(json.dumps(meta))


def main() -> int:
    out = Path(tempfile.mkdtemp(prefix="gate3_mock_"))
    for src in ("25", "7"):
        for kind in ("C0", "C2", "C3"):
            make_run(out, kind, src)
    make_run(out, "C3", "7", rep=2)
    res = g3.evaluate(out, M)
    for name, ok, detail in res:
        print(f"  {'pass' if ok else 'fail'}  {name:40s} {detail}")
    by = {n.split()[0]: ok for n, ok, _ in res}
    checks = [("all eight criteria evaluated", len(res) == 8),
              ("G3.1 integrity passes on correctly written runs", by.get("G3.1") is True),
              ("G3.3 physical validity passes (real battery/EV models, clip on)", by.get("G3.3") is True),
              ("G3.8 determinism passes on an identical repeat", by.get("G3.8") is True)]
    print("=" * 74)
    for n, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {n}")
    shutil.rmtree(out, ignore_errors=True)
    print(f"Gate 3 checker test: {sum(ok for _, ok in checks)}/{len(checks)} passed")
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())

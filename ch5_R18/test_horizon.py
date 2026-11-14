"""test_horizon.py - R8 horizon fixes, tested where the defects live.

H1 The engine's REAL ResponsiveBuildingManager loader on synthetic year-long
   load CSVs: without the fix an 8-day and a 15-day run differ over their
   shared days (jitter normalisation) and the 8-day run slumps in its last
   minutes (end padding), reproducing Gate W (R7); with the fix the 2-, 8- and
   15-day shapes are bit-identical over their shared minutes.
H2 The declared FMU stop: unfixed it follows the run length (2, 8, 15 d);
   fixed it is 15 d for every run, and a longer run is refused.
H3 Real engine loop (fake network and twins): every twin is initialised with
   the fixed 15-day stop, for a 3-day and a 5-day run.
(The mock harness replaces the load manager with a fake, which is why M11
could not see defect 1; H1 uses the real class.)
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    M = ch5_guard.require(__file__, inputs=("g2b_engine.py",))
else:
    M = ch5_guard.load_manifest()
import ch5_adapter as ad  # noqa: E402


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    return ok


def real_engine():
    path = ch5_guard.input_path("g2b_engine.py", M)
    sp = importlib.util.spec_from_file_location(f"g2b_engine_h_{id(object())}", str(path))
    mod = importlib.util.module_from_spec(sp)
    with contextlib.redirect_stdout(io.StringIO()):
        sp.loader.exec_module(mod)
    return mod


def h1():
    d = Path(tempfile.mkdtemp(prefix="h1_csv_"))
    h = np.arange(8760)
    (d / "load_a.csv").write_text("\n".join(f"{100 + 50 * np.sin(2 * np.pi * x / 24) + 20 * np.sin(2 * np.pi * x / 168):.4f}"
                                            for x in h))
    def shapes(fixed):
        eng = real_engine()
        if fixed:
            ad.install_horizon_fixes(eng)
        return {n: eng.ResponsiveBuildingManager(None, csv_dir=str(d), n_days=n)._load_shape_csv("load_a.csv")
                for n in (2, 8, 15)}
    u, f = shapes(False), shapes(True)
    shared_u = float(np.max(np.abs(u[8] - u[15][:11520])))
    slump = float(u[8][-5:].mean() / u[15][11515:11520].mean())
    ident = np.array_equal(f[8], f[15][:11520]) and np.array_equal(f[2], f[15][:2880])
    shutil.rmtree(d, ignore_errors=True)
    return check("H1 real load loader: defect reproduced unfixed; bit-identical fixed",
                 shared_u > 0 and slump < 0.9 and ident,
                 f"unfixed: max shared-day difference {shared_u:.3g} kW-pu, last 5 min at "
                 f"{100 * slump:.0f} % of the 15-day value; fixed: 2/8/15-day identical {ident}")


def h2():
    u, f = real_engine(), real_engine()
    ad.install_horizon_fixes(f)
    days = lambda fn, stop: fn(0, stop) / 86400.0
    unf = [days(u._fmu_init_stop_s, s) for s in (2880, 11520, 21600)]
    fix = [days(f._fmu_init_stop_s, s) for s in (2880, 11520, 21600)]
    try:
        f._fmu_init_stop_s(0, 22000)
        refused = False
    except ValueError:
        refused = True
    return check("H2 declared FMU stop: run length unfixed, 15 d fixed, longer refused",
                 unf == [2.0, 8.0, 15.0] and fix == [15.0, 15.0, 15.0] and refused,
                 f"unfixed {unf} d; fixed {fix} d; 22,000-min run refused {refused}")


def h3():
    import test_adapter_mock as T
    seen = []
    for days in (3, 5):
        eng = T.fresh_engine(src_pu=0.97)
        eng.SIM_DAYS, eng.STOP_TIME_MIN = days, days * 1440
        rec = ad.install_horizon_fixes(eng)
        orig = eng.FMUDualBuilding.initialize
        eng.FMUDualBuilding.initialize = lambda self, *a: (seen.append((days, a)), orig(self, *a))[1]
        c, _ = T.adapter(eng, "C0", ad.Features(True, True))
        T.quiet(eng.run_cosim, f"h3_{days}", c, volt_var=False)
    stops = sorted({round(a[1] / 86400.0, 6) for _, a in seen if len(a) >= 2})
    return check("H3 real engine loop: every twin initialised with the fixed 15-day stop",
                 len(seen) >= 2 and stops == [15.0],
                 f"{len(seen)} twin initialisations over 3- and 5-day runs; declared stops {stops} d")


def main() -> int:
    ok = [h1(), h2(), h3()]
    print("=" * 74)
    print(f"Horizon fixes: {sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())

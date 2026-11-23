"""Fit voltage model M1 on the fitting set and write it to a file (ch6_vmodel_R1.json of the release).

    python tools/freeze_vmodel.py <results folder> <g2b_engine.py> <vr_config_week.py> <out.json>

The engine and the configuration are read as text. The fitting set is the C1 run and the four C4 runs of the
development fortnight (third addendum to Part 0). The C4R runs are not read.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ch6_gates_vmodel                              # noqa: E402


def main():
    if len(sys.argv) != 5:
        print(__doc__)
        return 2
    out_dir, engine, config, out = sys.argv[1:]
    model = ch6_gates_vmodel.fit_model(out_dir, engine, config)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(model, f, indent=1, sort_keys=True)
        f.write("\n")
    print("written: %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

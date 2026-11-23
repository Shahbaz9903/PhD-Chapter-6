"""Fit voltage model M1 on the fitting set and write it to a file (ch6_vmodel_R1.json of the release).

    python tools/freeze_vmodel.py <results folder> <g2b_engine.py> <vr_config_week.py> <out.json>

The engine and the configuration are read as text. The fitting set is the C1 run and the four C4 runs of the
development fortnight (third addendum to Part 0). Of the four C4R runs that the check will use, only the metadata
are read and the results files are hashed as bytes, so that the check can be tied to these files.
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
    model["check"] = ch6_gates_vmodel.pin_check_runs(out_dir)         # names and file hashes only; nothing is parsed
    for t, v in model["check"].items():
        print("   check run at %s V: %s, SHA-256 %s" % (t, v["name"], v["results_sha256"]))
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(model, f, indent=1, sort_keys=True)
        f.write("\n")
    print("written: %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

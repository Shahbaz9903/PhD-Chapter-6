"""manifest_diff.py: which files differ between two release manifests (ch6_manifest.json).

    python tools/manifest_diff.py OLD_MANIFEST NEW_MANIFEST [--allow FILE ...]

Prints every file that was added, removed or changed. With --allow, exits 0 only if every difference is one of the
allowed files (registration Part 1b Section 17: release CH6-R1.B1 is build dev18 with the calibration files of
Section 9 and VERSION added or changed, and nothing else); otherwise exits 1.
"""
import json
import sys


def diff(old, new):
    a, b = old.get("files", {}), new.get("files", {})
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    changed = sorted(f for f in set(a) & set(b) if a[f] != b[f])
    return added, removed, changed


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2:
        print(__doc__)
        return 2
    allow = set(argv[argv.index("--allow") + 1:]) if "--allow" in argv else None
    with open(argv[0], "r", encoding="utf-8") as f:
        old = json.load(f)
    with open(argv[1], "r", encoding="utf-8") as f:
        new = json.load(f)
    added, removed, changed = diff(old, new)
    print("old %s (commit %s), new %s (commit %s)" % (old.get("version"), str(old.get("git_commit"))[:12],
                                                     new.get("version"), str(new.get("git_commit"))[:12]))
    for name, xs in (("added", added), ("removed", removed), ("changed", changed)):
        for x in xs:
            print("  %-8s %s" % (name, x))
    if allow is None:
        return 0
    bad = [x for x in added + removed + changed if x not in allow]
    print("differences outside the allowed files: %s" % (bad if bad else "none"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())

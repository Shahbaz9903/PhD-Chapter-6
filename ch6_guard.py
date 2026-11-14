"""ch6_guard.py: refuse to run unless every file matches ch6_manifest.json.

Usage:  python ch6_guard.py        prints 'CH6-R1 <version> VERIFIED (<n> files)' or exits 2.
Import: ch6_guard.verify() returns the manifest dict or raises SystemExit(2).
The manifest lists the SHA-256 of every release file (read as bytes). A file that is
missing or differs stops the run; extra files in the folder are ignored, because the
release lives in a shared folder.
"""
import hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = "ch6_manifest.json"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(folder=HERE, quiet=False):
    mpath = os.path.join(folder, MANIFEST)
    if not os.path.exists(mpath):
        print("[ch6_guard] FAILED: %s not found in %s" % (MANIFEST, folder))
        raise SystemExit(2)
    with open(mpath, "r", encoding="utf-8") as f:
        man = json.load(f)
    bad = []
    for rel, want in sorted(man["files"].items()):
        p = os.path.join(folder, *rel.split("/"))
        if not os.path.exists(p):
            bad.append("missing   " + rel)
        elif sha256(p) != want:
            bad.append("different " + rel)
    if bad:
        print("[ch6_guard] FAILED: %d of %d files do not match release %s" % (len(bad), len(man["files"]), man["version"]))
        for b in bad:
            print("   " + b)
        raise SystemExit(2)
    if not quiet:
        print("%s VERIFIED (%d files, commit %s)" % (man["version"], len(man["files"]), man["git_commit"][:12]))
    return man


if __name__ == "__main__":
    verify()

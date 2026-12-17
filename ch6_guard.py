"""ch6_guard.py: refuse to run unless the release in this folder is exactly the built one.

Usage:  python ch6_guard.py     prints '<version> VERIFIED (...)' and the manifest's SHA-256, or exits 2.
Import: ch6_guard.verify() returns the manifest dict or raises SystemExit(2).

Checks, in order:
  1. ch6_manifest.json is readable and lists at least one file;
  2. every listed file exists and has the listed SHA-256 (bytes);
  3. no unlisted file or folder beside the release shadows a module the release imports
     (numpy.py, json.py, a folder named scipy, ...), because the release runs from a shared folder;
  4. scipy has the version the release was tested with (the solver lives inside scipy); a manifest built by CH6-R1.B2
     or later also fixes Python, numpy and pandas and the build of numpy (installer and conda record), from
     ch6_environment.json (CH6_RECORD.md 3bt R2), and each is checked.
Other unlisted files in the folder are ignored. The manifest itself is not secret: its SHA-256 is
printed here and must equal the value in the registration and in every run's metadata.
"""
import hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = "ch6_manifest.json"
IMPORTED = ("numpy", "scipy", "pandas", "json", "hashlib", "os", "sys", "time", "math", "itertools",
            "datetime", "zipfile", "subprocess", "random", "csv", "re")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def environment():
    """Python, numpy, pandas and scipy as installed, and how numpy was installed (read without importing numpy)."""
    import glob
    import importlib.metadata as md
    out = {"python": sys.version.split()[0]}
    for n in ("numpy", "pandas", "scipy"):
        try:
            out[n] = md.version(n)
        except md.PackageNotFoundError:
            out[n] = None
    try:
        out["numpy_installer"] = (md.distribution("numpy").read_text("INSTALLER") or "").strip() or None
    except md.PackageNotFoundError:
        out["numpy_installer"] = None
    recs = sorted(os.path.basename(p) for p in glob.glob(os.path.join(sys.prefix, "conda-meta", "numpy-[0-9]*.json")))
    out["numpy_conda_record"] = recs[0] if len(recs) == 1 else (recs or None)
    out["numpy_pip_libs"] = os.path.isdir(os.path.join(sys.prefix, "Lib", "site-packages", "numpy.libs"))
    return out


def env_problems(requires, have=None):
    """What differs from the manifest's requirements (an empty list when nothing does)."""
    have = environment() if have is None else have
    bad = []
    for k in ("python", "numpy", "pandas", "scipy", "numpy_installer", "numpy_conda_record"):
        if k in (requires or {}) and have.get(k) != requires[k]:
            bad.append("%s is %s here; the release requires %s" % (k, have.get(k), requires[k]))
    if "numpy_conda_record" in (requires or {}) and have.get("numpy_pip_libs"):
        bad.append("numpy has pip's library folder (numpy.libs): another build of numpy has been installed over it")
    return bad


def _fail(lines):
    print("[ch6_guard] FAILED")
    for b in lines:
        print("   " + b)
    raise SystemExit(2)


def verify(folder=HERE, quiet=False, check_env=True):
    mpath = os.path.join(folder, MANIFEST)
    try:
        with open(mpath, "r", encoding="utf-8") as f:
            man = json.load(f)
        files, version = man["files"], man["version"]
        assert isinstance(files, dict) and len(files) > 0 and isinstance(man["git_commit"], str)
    except Exception as exc:                                   # missing, unreadable or malformed
        _fail(["%s is missing, unreadable or incomplete in %s (%s)" % (MANIFEST, folder, type(exc).__name__)])
    bad = []
    for rel, want in sorted(files.items()):
        p = os.path.join(folder, *rel.split("/"))
        if not os.path.isfile(p):
            bad.append("missing   " + rel)
        elif sha256(p) != want:
            bad.append("different " + rel)
    listed = {r.lower() for r in files}
    for name in IMPORTED:
        for cand in (name + ".py", name + ".pyc", name + ".pyd"):
            if os.path.exists(os.path.join(folder, cand)) and cand not in listed:
                bad.append("shadows a module the release imports: " + cand)
        if os.path.isdir(os.path.join(folder, name)):
            bad.append("shadows a module the release imports: folder " + name)
    if check_env:
        req = man.get("requires", {})
        if set(req) <= {"scipy"}:                                   # a manifest built before CH6-R1.B2
            need = req.get("scipy")
            try:
                import scipy
                have = scipy.__version__
            except Exception:
                have = None
            if need and have != need:
                bad.append("scipy %s is installed; the release was tested with scipy %s" % (have, need))
        else:
            bad += env_problems(req)
    if bad:
        _fail(["release %s: %d problem(s)" % (version, len(bad))] + bad)
    if not quiet:
        print("%s VERIFIED (%d files, commit %s%s)" % (version, len(files), man["git_commit"][:12],
                                                     ", DEVELOPMENT BUILD" if man.get("dev_build") else ""))
        print("manifest SHA-256 %s" % sha256(mpath))
    return man


if __name__ == "__main__":
    verify()

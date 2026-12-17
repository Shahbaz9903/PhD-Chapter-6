"""Build a fingerprinted release zip from a clean, tagged git tree.

  python tools/build_release.py            (refuses a dirty tree or an untagged commit)
  python tools/build_release.py --dev      (allows an untagged commit; still refuses a dirty tree)

Writes dist/<version>.zip holding every tracked release file plus ch6_manifest.json, all inside one folder named after the version,
and dist/<version>.zip.sha256. tools/ and docs/ are tracked in git but only docs/ ships.
"""
import hashlib, json, os, subprocess, sys, zipfile, datetime

# The release unpacks into its own folder in Downloads (author's decision 5A, 15 Nov 2026). Each build has
# its own folder name (CH6-R1.dev3 -> ch6_R1_dev3, CH6-R1 -> ch6_R1), so installing one never overwrites another.
def folder_of(version):
    return version.replace("CH6-", "ch6_").replace(".", "_")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*a):
    return subprocess.run(["git", "-C", ROOT] + list(a), check=True, capture_output=True, text=True).stdout.strip()


def main():
    dev = "--dev" in sys.argv
    if git("status", "--porcelain"):
        sys.exit("refused: the git tree has uncommitted changes")
    commit = git("rev-parse", "HEAD")
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    FOLDER = folder_of(version)
    tags = git("tag", "--points-at", "HEAD").split()
    if version not in tags and not dev:
        sys.exit("refused: HEAD is not tagged %s (tags here: %s)" % (version, tags or "none"))
    files = [f for f in git("ls-files").splitlines()
             if not f.startswith("tools/") and f not in (".gitignore", ".gitattributes")]
    with open(os.path.join(ROOT, "ch6_environment.json"), "r", encoding="utf-8") as fh:
        envreq = {k: v for k, v in json.load(fh).items() if k != "what"}      # the PC's environment (3bt R2)
    man = {"release": "CH6-R1", "version": version, "git_commit": commit, "dev_build": version not in tags,
           "requires": envreq,
           "built_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "files": {}}
    for f in files:
        with open(os.path.join(ROOT, f), "rb") as fh:
            man["files"][f] = hashlib.sha256(fh.read()).hexdigest()
    os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
    zpath = os.path.join(ROOT, "dist", version.replace(".", "_") + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(os.path.join(ROOT, f), FOLDER + "/" + f)
        mtxt = json.dumps(man, indent=1, sort_keys=True)
        z.writestr(FOLDER + "/ch6_manifest.json", mtxt)
    digest = hashlib.sha256(open(zpath, "rb").read()).hexdigest()
    open(zpath + ".sha256", "w").write(digest + "  " + os.path.basename(zpath) + "\n")
    print("built %s  files %d  commit %s\nzip SHA-256      %s\nmanifest SHA-256 %s" % (
        zpath, len(files), commit[:12], digest, hashlib.sha256(mtxt.encode("utf-8")).hexdigest()))


if __name__ == "__main__":
    main()

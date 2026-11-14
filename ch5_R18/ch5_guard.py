"""ch5_guard.py - Strict version control for the Chapter 5 code.

Every entry script calls require() before doing anything. require() checks
the release manifest (ch5_manifest.json, in the same folder) and aborts with
exit code 2 if ANY released file is missing, differs by a single byte from
the release, or has a browser-duplicate sibling such as "fb_query (1).py"
(the signature of a new download that landed beside an old file Python would
still import). Inputs the script needs are hash-checked the same way.

Full report:   python ch5_guard.py
In a script:   import ch5_guard; ch5_guard.require(__file__, inputs=[...])

Exit codes: 0 verified, 2 verification failed (tests use 1 for test failure).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "ch5_manifest.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest() -> dict:
    if not MANIFEST.is_file():
        print(f"[ch5] ABORT: release manifest not found: {MANIFEST}")
        raise SystemExit(2)
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _duplicates(name: str) -> list[Path]:
    stem, suf = Path(name).stem, Path(name).suffix
    pats = [f"{stem} (*){suf}", f"{stem}(*){suf}", f"{stem} - Copy*{suf}",
            f"Copy of {name}"]
    found = set()
    for p in pats:
        found.update(HERE.glob(p))
    return sorted(found)


def _check_code(m: dict) -> list[str]:
    problems = []
    for name, digest in m["code"].items():
        p = HERE / name
        if not p.is_file():
            problems.append(f"MISSING     {name}")
        elif sha256(p) != digest:
            problems.append(f"WRONG FILE  {name}: sha256 {sha256(p)[:12]}..., "
                            f"release {m['release']} expects {digest[:12]}... "
                            f"(an older version, or edited since release)")
        for d in _duplicates(name):
            problems.append(f"DUPLICATE   {d.name}: a browser saved a new download "
                            f"beside {name}. Delete the old {name}, then rename "
                            f"{d.name} to {name}.")
    return problems


def find_input(name: str, m: dict) -> tuple[Path | None, str]:
    """Locate and hash-check a registered input without printing.
    Returns (path, "") when verified, else (None, reason)."""
    spec = m["inputs"].get(name)
    if spec is None:
        return None, f"{name} is not a registered input of {m['release']}"
    for sub in spec["search"]:
        p = (HERE / sub / name) if sub != "." else (HERE / name)
        if p.is_file():
            got = sha256(p)
            if got != spec["sha256"]:
                return None, (f"{p} has sha256 {got[:12]}..., expected "
                              f"{spec['sha256'][:12]}... ({spec['what']})")
            return p, ""
    return None, (f"not found in {[str(HERE / s) for s in spec['search']]} "
                  f"({spec['what']})")


def input_path(name: str, m: dict | None = None) -> Path:
    """Locate a released input by name and verify its hash; abort otherwise."""
    m = m or load_manifest()
    p, why = find_input(name, m)
    if p is None:
        print(f"[ch5] ABORT: input {name}: {why}")
        raise SystemExit(2)
    return p


def verify_explicit_input(path: Path, name: str, m: dict | None = None) -> Path:
    """A user-supplied path to a registered input must still match its hash."""
    m = m or load_manifest()
    spec = m["inputs"][name]
    if not path.is_file():
        print(f"[ch5] ABORT: {path} not found")
        raise SystemExit(2)
    got = sha256(path)
    if got != spec["sha256"]:
        print(f"[ch5] ABORT: {path} is not the registered {name} "
              f"(sha256 {got[:12]}..., expected {spec['sha256'][:12]}...)")
        raise SystemExit(2)
    return path


def require(script_file: str, inputs: tuple = ()) -> dict:
    m = load_manifest()
    me = Path(script_file).name
    problems = _check_code(m)
    if me not in m["code"]:
        problems.append(f"NOT RELEASED {me} is not part of release {m['release']}")
    if problems:
        print(f"[ch5] ABORT: release {m['release']} verification failed "
              f"in {HERE}")
        for p in problems:
            print("   " + p)
        print("   Nothing has been run. Fix the files above, then rerun "
              "'python ch5_guard.py' for a full report.")
        raise SystemExit(2)
    for name in inputs:
        input_path(name, m)
    present = [s for s in m.get("superseded", []) if (HERE / s).exists()]
    print(f"[ch5] release {m['release']} ({m['date']}): "
          f"{len(m['code'])} code files verified"
          + (f"; inputs verified: {', '.join(inputs)}" if inputs else ""))
    if present:
        print(f"[ch5] note: superseded files still present (not used by "
              f"{m['release']}; archive them): {', '.join(present)}")
    return m


def main() -> int:
    m = load_manifest()
    print(f"Release {m['release']} ({m['date']}) - {HERE}\n")
    ok = True
    probs = _check_code(m)
    for name in m["code"]:
        bad = [p for p in probs if f" {name}" in p or p.endswith(name)]
        print(f"  {'FAIL' if bad else 'ok  '}  code   {name}")
    for p in probs:
        print("        " + p)
    ok &= not probs
    for name, spec in m["inputs"].items():
        p, why = find_input(name, m)
        if p is not None:
            print(f"  ok    input  {name}  ({p.parent.name or '.'})")
            continue
        req = spec.get("required", True)
        print(f"  {'FAIL' if req else 'skip'}  input  {name}  "
              f"({'required' if req else 'optional'}: {why})")
        ok &= not req
    for name, digest in m.get("docs", {}).items():
        p = HERE / name
        state = ("ok  " if p.is_file() and sha256(p) == digest else
                 "warn" if p.is_file() else "skip")
        print(f"  {state}  doc    {name}")
    for name, spec in m.get("runtime_modules", {}).items():
        print(f"  info  module {name}  sha256 {spec['sha256'][:12]}... - verified "
              f"by run_ch5.py on the file Python actually loads ({spec['what']})")
    for s in m.get("superseded", []):
        if (HERE / s).exists():
            print(f"  warn  superseded file present: {s} (archive it)")
    print(f"\nRELEASE {m['release']}: {'VERIFIED' if ok else 'NOT VERIFIED'}")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

# CH6-R1 changelog

Every change ships as a commit; every delivery is a tagged commit built by tools/build_release.py.
Nothing is edited in place after a tag.

## CH6-R1.dev1 (14 Nov 2026)
- Repository, guard (ch6_guard.py, ch6_manifest.json), release builder, commit hook (compile + every test).
- ch6_fortnights.py: windows D, W, U1 to U5.
- ch6_kpi.py: primary quantities S, N216, VM216, VM218, L.
- ch6_rules.py: smallest effect, setting and target selection, fortnight scoring, RQ1 to RQ3 verdicts, fronts.
- ch6_runs.py: the 160-run core matrix (names provisional).
- ch6_planner.py, ch6_tighten.py: planner core and tightening calibration on plain arrays.
- No engine, adapter or Chapter 5 controller code is included or touched.

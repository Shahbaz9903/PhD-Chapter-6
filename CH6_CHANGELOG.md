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
- After independent review (15 findings, none blocking): rules complete ("no safe setting on D" gives No;
  inputs validated), energy-limit widening restricted to 1 % of capacity, one time budget per re-plan,
  guard refuses shadowing files, a malformed or empty manifest and a different scipy, gate windows defined,
  re-plan counts reproduce the proposal's table (117,312), tests 472 checks.
- docs/REGISTRATION_PART0_DRAFT.md: draft pass marks for gates 1, 2 and 4 for the author to confirm and deposit.
- This is a development snapshot. It contains no entry script and makes no run.

## CH6-R1.dev2 (15 Nov 2026)
- Author's decisions 1A, 2A, 3A, 4B, 5A, 6 recorded (CH6_RECORD.md section 3a).
- ch6_rules.score_fortnight: guard for fortnights in which the comparator cuts under 100 kWh (3A).
- The release now unpacks into its own folder ch6_R1 (5A).
- docs/REGISTRATION_PART0.md replaces the draft (1A).
- Still a development snapshot: no entry script, makes no run.

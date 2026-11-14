# CH6-R1 record: decisions, readings and open points

Master record of the Chapter 6 build. Design source: Claude Doc "Chapter 6 proposal v2" (project copy
claude/ch6_proposal_v2.md), formulation of rev 123 Section 5.2 (claude/ch6_proposal.md).

## 1. Standing rules carried from Chapter 5
- g2b_engine.py is never edited. Behaviour changes go through adapter hooks only.
- Every change ships as a new fingerprinted release; nothing on the PC is moved, deleted or overwritten.
- A campaign run must be made by its release's exact code (guard first in every entry script).
- Analysis plans and claim rules are frozen before the runs they judge. A failed gate stays failed.
- Every number in a deliverable is computed by a script. Independent review before anything leaves.

## 2. Version control
- One git repository; a commit hook compiles every file and runs every test before each commit.
- A release is a tagged commit built by tools/build_release.py, which refuses a dirty tree and an
  untagged commit, writes ch6_manifest.json (SHA-256 of every file plus the commit) and prints the zip's SHA-256.
- ch6_guard.py verifies the manifest; every entry script will call it first.
- The cloud workspace is temporary, so each step ends with the git bundle and the zip delivered to the author.

## 3. Readings of the proposal that needed a choice (to be fixed in registration Part 0 or Part 1)
| # | Where | Choice made in code |
|---|---|---|
| C-1 | VM (volt-minutes below 216 V) | Lowest-bus form: sum over minutes of max(0, 216 - min over buses of V) |
| C-2 | Target selection tie | Smallest effect taken on the least safe S; the highest target within it is selected |
| C-3 | Setting selection on W | Fewest minutes below 216 V, then least S; an exact tie goes to the first listed setting |
| C-4 | RQ1 verdict order | "No" (two or more fortnights against C5) is checked before "Not testable" |
| C-5 | Seed check | Safety first in each seed pair, otherwise C5's S strictly lower |
| C-6 | RQ3 claim | Smallest effect taken on the lower S; an unsafe power-tracking interface counts as worse than a safe corridor |
| C-7 | Tightening | Time-of-day blocks of six hours from midnight; conservative order statistics; a cell with fewer than 100 residuals takes its lead band's pooled value; a plan step takes the largest back-off of the cells it touches |
| C-8 | Solver interface | HiGHS through scipy.optimize.milp (scipy 1.18.1, already on the PC) instead of the highspy package: same solver, no new installation |
| C-9 | Infeasible hard rows or envelope | Tiers H1 (volt-hours) and H2 (kWh) are solved first only when the exact problem is infeasible. Each tier is capped at its optimum plus 1e-5 (H1, A) or 1e-4 (H2, B) plus 1e-7 relative; an optimum of zero is held at exactly zero |
| C-10 | Measured energy outside the effective limits | Within 1 % of capacity the bounds are widened to include it; further out the planner refuses the re-plan and the interface falls back to C4 alone |
| C-11 | Targets not stated in the proposal | Gate and smoke runs use 222 V; the 25 MVA runs use 222 V; C4E runs at C4's selected target; smoke runs log 1 to 2 January; the switch-on gate stops at the start of U1 |
| C-12 | Comparator unsafe, C5 safe | The fortnight counts for C5 and towards the three counted fortnights |
| C-13 | Time and repeatability | One 60 s budget covers every stage of a re-plan, including a re-solve with binaries. scipy.optimize.milp exposes no thread count or seed; repeatability is tested (bit-identical repeat solves) and gate 6 repeats the test on the PC |
| C-14 | Release layout | The zip unpacks into its own folder, Downloads\ch6_R1 (decision 5A). The guard refuses any unlisted file in that folder that shadows an imported module, checks the scipy version and prints the manifest's SHA-256 for comparison with the registered value. g2b_engine.py stays in Downloads and is not copied |

## 3a. Author's decisions of 15 November 2026
| # | Decision |
|---|---|
| 1A | Gate pass marks of the Part 0 draft confirmed (docs/REGISTRATION_PART0.md) |
| 2A | Tier B stays as proposed (no storage losses); equivalent full cycles are reported for every arm. The author asked that this follow the literature: see D-1 |
| 3A | Guard added: a fortnight in which the comparator cuts under 100 kWh counts against C5 when C5 cuts 100 kWh or more and exceeds the comparator by more than the smallest effect |
| 4B | The author's writing rule stands: the paper does not use the word "registered". The OSF deposit is still made; how the paper refers to it is decided at drafting |
| 5A | The release is installed in its own folder, Downloads\ch6_R1 |
| 6 | Readings C-1 to C-14 accepted for now |

Checks on the Chapter 5 files read from the PC on 15 November (read only): ch5_R18.zip has the recorded SHA-256
(99ca4feb...); ch6_kpi.primary reproduces the A3 table for C4 on D (8,766.47 kWh at 222 V; 488.63 kWh and lowest
voltage 216.541 V at 220 V). Block T, 7 MVA, PV x1: C4 at 218 V has 3 (jan) and 11 (feb) minutes below 216 V; at
220 V none, with 488.6 kWh (jan) and 6,449.6 kWh (feb). C4's selected target on D is therefore 220 V.
PC timing of the synthetic campus-size planner instance (idle PC, 15 Nov): 0.74 to 0.96 s per re-plan; tier values
equal to the cloud workspace to the printed digits.

## 4. Open design points
- D-1. Tier B counts EV, load and PV energy lost but not storage losses. With a full battery under PV
  overvoltage the optimum cycles the battery to turn curtailed PV into losses (test T7: 71.3 kWh against
  75 kWh by curtailment alone). Decided 2A: left as proposed, cycles reported. On the literature: planners
  commonly price battery wear or throughput in the cost objective (Tang et al., 2025, price degradation per
  cycle, from its abstract). A cost term sits in tier C and so would not stop cycling that serves tier B; it is
  not added, because the proposal's tier C has none. Matters at 25 MVA only.
- D-2. The feeder-head balance has no marginal loss term yet; gate 4 is to fit it from logged runs.
- D-4. Closed by decision 3A.
- D-5. Exact-threshold comparisons use ordinary floating point; a difference equal to the smallest effect to
  the last digit may fall either side. Not expected to matter with measured kWh values.
- D-3. Reported tier values are model values; they can exceed the recomputed physical value by the cap tolerance.

## 5. Not yet built, and what each needs
| Item | Needs |
|---|---|
| Drop A: new fortnights, C4R, perturbation pass-through, runner plan, gates 7a, 8, 9 | The CH5-R18 release source (ch5_R18.zip): run_ch5.py, vr_c4.py, the adapter, campaign_runner.py, ch5_guard.py |
| KPI cross-check | analysis_ref kpis.py from the same zip: ch6_kpi.primary must reproduce the Chapter 5 values (C4, 7 MVA, D: 8,766 kWh) |
| Interface layer (corridor, power tracking, schedule with floors), forecasts, K in planner units | The same source, plus K_probe_src7_pv1.json and one logged C4 run of D |
| Final run names | The runner's name grammar |
| Gates 1, 2, 4 | Logged Chapter 5 runs of D (C1 and C4 at 7 MVA) |

## 6. Reviews
- dev1, 14 Nov 2026: independent review of commit 280af8f. No blocking defect; the planner matched an
  independent sequential reference on 200 random instances. 15 findings (4 high). Fixed in the next commit:
  the "no safe setting on D" rule, the energy-limit widening, the guard (shadowing, malformed or empty manifest,
  scipy version, manifest hash), RQ3 smallest-effect basis, input validation, gate windows and re-plan counts,
  the time budget, tightening edge cases. Tests grew from 248 to 472 checks after 54 of 131 single-line
  mutations had survived; the survivors named in the review are now covered except "H2 before H1".
- After cloning the bundle: `git config core.hooksPath tools` re-enables the commit hook.

## 7. Measured here (cloud workspace, not the PC)
- Campus-size synthetic instance (9 buses, 7 batteries, 12 loads, 3 PV groups, 108 steps; 8,431 variables,
  5,628 rows): 0.55 to 1.02 s per re-plan for the three-stage cascade, bit-identical on repeat. Gate 6 measures the PC.

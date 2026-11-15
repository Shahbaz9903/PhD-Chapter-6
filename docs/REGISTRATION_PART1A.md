# Chapter 6 registration, Part 1a: everything the runs without a planner need

Study: two-layer grid-to-building voltage control on a campus feeder (thesis Chapter 6), release CH6-R1.
Author: Muhammad Shahbaz Aziz, University of Wollongong.
This file is deposited before any run of phase 1 is made. Depositing it is the author's confirmation of it.
The code that makes and scores the phase 1 runs is release CH6-R1.A1; its manifest lists the SHA-256 of every
file, and the SHA-256 of the manifest itself is printed by ch6_guard.py and stated beside this file on OSF.

Part 1 of the proposal is deposited in two parts. Part 1a (this file) fixes what the runs without a planner
need. Part 1b is deposited before any run with a planner and before any sealed run is opened; Section 12
lists what it will fix. The evaluation runs of phase 1 stay sealed until Part 2 either way (Section 10).

## 1. What was known when this file was written

- Every Chapter 5 result, including the corrector C4 at targets of 218, 220, 222 and 224 V in the
  development fortnight and in the summer fortnight, and at 222 V in the winter fortnight.
- Gates 2 and 4 of Part 0, scored on 15 November 2026: both passed.
- From the Chapter 5 logs of the development fortnight at 7 MVA, PV x1: C4 at 222 V cut 7,020 of its 8,766 kWh
  between 07:00 and 16:00, and the mean battery state of charge in the minutes with a cut was 11.5 %
  against a lower rail of 10 %. This is why C4R is defined as in Section 5 and not as in the proposal.
- No run of C4R exists. No run with a planner exists. No run exists in the fortnights U2, U3 and U5.

## 2. Questions that phase 1 serves

- RQ1 (primary). At equal voltage safety, does day-ahead planning (C5) cut fewer services than the corrector
  over a strong rule-based schedule (C4R), and than the corrector alone (C4)?
- RQ2 (key secondary). At a common target of 222 V, does planning keep compliance when telemetry is late or
  noisy and the sensitivity model is wrong?

Phase 1 makes the C4 and C4R sides of both. The other questions of the proposal need the planner (Part 1b).

## 3. System, cells and windows
The plant is the Chapter 5 co-simulation, unchanged: g2b_engine.py and the release CH5-R18 are used byte for
byte and are hash-checked before every run. Cells: 7 MVA with PV x1 (primary); 9 MVA with PV x1 (stiffer
source); 25 MVA with PV x9 (PV recovery). EV seed 42 unless stated.

Every run starts at minute 0 (Sunday 1 January 2023, 00:00) and logs one window. Minutes count from there.

| Window | Dates (2023) | Logged minutes | Role | Declared FMU stop (days) |
|---|---|---|---|---|
| D | 2 to 15 Jan | 1,440 to 21,599 | development: selection of targets | 15 |
| W | 16 to 22 Jan | 21,600 to 31,679 | tuning week: selection of C4R's setting | 22 |
| U1 | 23 Jan to 5 Feb | 31,680 to 51,839 | evaluation (Chapter 5 summer test) | 36 |
| U2 | 20 Feb to 5 Mar | 72,000 to 92,159 | evaluation, not used before | 64 |
| U3 | 17 to 30 Apr | 152,640 to 172,799 | evaluation, not used before | 120 |
| U4 | 19 Jun to 2 Jul | 243,360 to 263,519 | evaluation (Chapter 5 winter test) | 183 |
| U5 | 14 to 27 Aug | 324,000 to 344,159 | evaluation, not used before | 239 |

U2, U3 and U5 lie outside every window Chapter 5 ran: its driver had only the periods of D, U1 and U4. The
author confirms by depositing this file that no Chapter 4 event week lies inside U2, U3 or U5. The engine
has no holiday calendar, so public holidays run as ordinary days.

## 4. Quantities
For one run and one window, from the one-minute results file:

- S, services cut [kWh]: the sum over minutes of max(0, ev_uncontrolled_kw - ev_actual_kw) / 60, plus the sum
  of |resp_dr_kw| / 60.
- N: the number of minutes in which the lowest of the nine monitored bus voltages (buses 2, 4, 10, 11, 12,
  13, 14, 16 and 17; per unit times 250 V) is below 216 V.
- VM: the sum over minutes of max(0, 216 V minus that lowest voltage) [volt-minutes].
- L: the lowest one-minute voltage over those buses.

A window must hold every one of its minutes exactly once with finite values, or the run is not scored.

## 5. Arms

- C4: the Chapter 5 corrector over the engine's time-of-use battery schedule, as released in CH5-R18.
- C4R: the same corrector over a rule-based battery schedule. The schedule repeats the engine's schedule
  line for line (its filter, dead band, rail latches and ramp limit) with three changes:
  1. Spread. Off-peak grid charging is sized to finish at the next 07:00: power = energy still needed /
     hours left (at least 0.25 h), up to rated power. The engine charges at rated power from 22:00.
  2. Top-up level and reserve. Off-peak grid charging runs to the top-up level (the engine: 50 %). During
     the peak window, scheduled discharge stops once the state of charge is at or below the reserve floor.
     The corrector's own voltage action is not bound by the floor. Charging stops 0.5 point under the
     top-up level. The schedule's last step and ramp-down carry a battery below the floor: at rated
     discharge by up to 3.5 points at the 400 kW, 600 kWh battery, 2.6 points at the 220 kW, 450 kWh battery
     and 1.3 points at the five 110 kW batteries.
     The peak window is the engine's: 07:00 to 22:00, Monday to Friday. Weekends are off-peak throughout, so
     there is no scheduled discharge and the spread top-up also runs in daytime.
  3. Ceiling. At the batteries on PV buses, no scheduled charging between 00:00 and 13:00 while the state of
     charge is at or above 90 %.
- C4R's four candidate settings, the same in every cell, in this order:

  | Setting | Top-up level | Reserve floor |
  |---|---|---|
  | 1 | 90 % | 25 % |
  | 2 | 90 % | 50 % |
  | 3 | 90 % | 75 % |
  | 4 | 70 % | 50 % |

  90 % is 5 points under the upper rail, the level at which the engine's charge latch releases; no
  candidate may exceed it. The levels are tuned candidates: no source was found that prescribes them, and
  the paper says so.
- Warm-up: every arm runs its own logic at its own target from minute 0.

## 6. Targets and selection
Every arm is run at corrector targets of 218, 220, 222 and 224 V.

- C4R's setting: the four candidates are run in W at 222 V in the primary cell. The kept setting has the
  fewest minutes below 216 V, then the least S; an exact tie goes to the lower setting number.
- Each arm's target, from its four runs of D in the primary cell (C4: the Chapter 5 runs; C4R: at its kept
  setting): among the targets with N = 0, find the least S. Every target with N = 0 whose S exceeds that least
  S by less than the smallest effect (the larger of 5 % of the least S and 10 kWh) is a candidate, and the
  highest candidate is selected. If no target has N = 0, the arm takes 224 V and is flagged "no safe setting
  on D".
- A selection is written once by ch6_select.py with the rows it used and the SHA-256 of each results file.
  A later call must reproduce both, or it stops.
- C5 and C5-NV will take their targets by this same rule from their own four runs of D. This is fixed here
  and is not left to Part 1b.
- An arm flagged "no safe setting on D" is reported as such. For C5 it gives the verdict "No" (Section 7);
  for a comparator it has no effect on the rules, and the comparator runs at 224 V.
- C4's selected target is expected to be 220 V (Chapter 5: 3 minutes below 216 V at 218 V, none at 220 V).

## 7. Scoring and verdicts (fixed here; they apply to planner runs that do not yet exist)
Each evaluation fortnight, C5 at its selected setting against a comparator at its selected setting:

1. Safety first. If only one arm has a minute below 216 V, the fortnight counts against that arm. If both
   have, the fortnight is "both unsafe" and is not counted.
2. Then services, when both are safe. If the comparator's S is at least 100 kWh: C5 wins when its S is lower
   by more than the smallest effect (the larger of 5 % of the comparator's S and 10 kWh), loses when it is
   higher by more than that, and ties otherwise. If the comparator's S is under 100 kWh the fortnight is
   "not material" and is not counted, unless C5's S is 100 kWh or more and exceeds the comparator's by more
   than the smallest effect, in which case it counts against C5.

Verdict on RQ1, against C4R (carries the claim) and against C4 (its own verdict):

- No: two or more fortnights count against C5, or C5 has no safe setting on D.
- Not testable: otherwise, fewer than three fortnights are counted.
- Yes: otherwise, no fortnight counts against C5, at most one counted fortnight is a tie, and in U1 the sign
  holds under EV seeds 43 and 44.
- Mixed: anything else.

The seed condition: both seeds are run, and in each of them C5 is favoured. C5 is favoured when only the
comparator has a minute below 216 V; it is not favoured when only C5 has one; in every other case
(neither has one, or both have) it is favoured when its S is lower. The condition is computed by
ch6_rules.seed_check from the two U1 pairs and from nothing else.
The verdict is also reported on U2, U3 and U5 alone, with the same seed condition from U1.
A fortnight in which a run of either arm is invalid in all three attempts (Section 9) is not judged; it is
listed, and it lowers the number of counted fortnights.

If RQ1 is not testable, the headline of the paper is RQ2. A strong C4R may itself remove most of the
services cut; the four runs of W show early whether that is so.

RQ2, at 222 V on D, over the nine perturbations of Section 8 (the rule is applied to seven only if the two
new ones are cut for every arm, which is declared before Part 2): the two arms are "equally robust" if neither has a
minute below 216 V in any perturbation. Otherwise C5 is "more robust" than a comparator if its summed VM is
lower, it has no more minutes below 216 V in any perturbation, and its S exceeds the comparator's by more
than the smallest effect in at most two perturbations. Otherwise "not more robust".

No significance claims are made. Runs are deterministic; intervals describe variation across days and
fortnights.

## 8. Perturbations (controllers' model and measurements only; the plant is unchanged)
Sensitivity matrix times 0.5, 0.7, 1.3 and 1.5; each element of the matrix changed by up to 30 % in one draw
(seed 1); voltage noise with a standard deviation of 0.5 V and of 1 V (noise seed 1); telemetry 2 and 5
minutes old. Nine in all. C4's runs for seven of them exist from Chapter 5; the two with factors 0.5 and 1.5 are new. The two
harshest (telemetry 5 minutes old, noise of 1 V) are repeated at each arm's selected setting in U1 as a
descriptive check.

## 9. Gates of phase 1
A failed gate is recorded as failed and answered by the response stated here.

| Gate | Check | Pass mark | If it fails |
|---|---|---|---|
| 7a | Carry-over: C4 run by this release on D at 222 V against the Chapter 5 run CH5R17_C4_pv1_src7_w2 | The run is complete and made with the stated arguments; every cell of every data column of the results file and of the side log is equal (a missing value equals a missing value; a column that only holds the run's name is not data) | The release is withdrawn; no further run until the cause is found |
| 8 | Perturbation pass-through: the same with telemetry 5 minutes old, against CH5R17_C4_pv1_src7_w2_age5 | As gate 7a | No further run until fixed |
| 9 | New windows: building twins over the long runs | Every phase 1 run of W, U2, U3 and U5 ends "complete" with both twins alive and no frozen zone, under the Chapter 5 twin check. The gate fails when a run of one of these windows does not end complete in three attempts | The window is replaced, see below |

The campaign runner makes no run of a later stage until gates 7a and 8 have both been scored as passed.

A run that does not end complete (a building twin failed anywhere, lead-in included, or the run was
interrupted) is invalid and is not scored. It is made again under a new name (suffix _a2, then _a3); its
earlier files are kept. The runs are deterministic, so the first complete attempt is the run.

Replacement of a window that fails gate 9: the window is shifted by whole weeks, trying +1, -1, +2 and -2
weeks in that order, keeping its Monday start and its length. A shift is skipped if it overlaps another
window of Section 3. The first shift in which the C4 run at 222 V ends complete is taken, for every arm.
If none of the four does, the window is dropped and the number of evaluation fortnights falls by one.
A shifted window needs a new build of the release, whose fingerprint is stated with the replacement.
The replacement is stated in Part 2. The same rule applies to U1 and U4 should a run there fail three times.

## 10. Runs of phase 1 and sealing
69 runs, named CH6R1_arm_pvN_srcM_window_uvT with seed, variant and perturbation where they apply. A run at
a selected target is listed as uvsel and its files carry the target.

| Stage | Runs | Content | Status |
|---|---|---|---|
| gates | 2 | Gates 7a and 8 | open |
| c4r_W | 4 | C4R settings 1 to 4, W, 222 V | open |
| c4r_D | 4 | C4R at its kept setting, D, 218 to 224 V | open |
| sealed | 59 | See below | sealed |

Sealed runs:

- C4R at its kept setting, U1 to U5, four targets (20).
- C4 where Chapter 5 has no run: U2, U3 and U5 at four targets; U4 at 218, 220 and 224 V (15).
- EV seeds 43 and 44 in U1 at the selected targets, C4 and C4R (4).
- Robustness on D at 222 V: C4R under the nine perturbations; C4 under the two new ones (11).
- The two harshest perturbations in U1 at the selected settings, C4 and C4R (4).
- 9 MVA on D: C4R at 220 and 222 V; C4 at 220 V (3).
- 25 MVA, PV x9: C4R at 222 V on D and in U1 (2).

Until Part 2 is deposited, a sealed run is checked for completion and twin health only: the campaign runner
and gate 9 read two fields of its metadata, the status and the twin check, and compute no KPI. Its results
file, side log, plots and console log are not opened. What the unchanged simulator and Chapter 5 driver
still write for every run, stated here so that the limits of the seal are known: the console log holds
progress lines with two bus voltages and the controller state, and the metadata holds counters of the
controller (minutes per state, clipped battery energy). Neither is read. The simulator's end-of-run summary
(minutes below 216 V, energy curtailed) is switched off for sealed runs. If a sealed run fails, the last
lines of its console log are read to find the cause, and that is recorded.
Reused from Chapter 5 (17 runs): C4 on D and in U1 at the four targets, in U4 at 222 V, on D at 222 V under
seven perturbations, and on D at 9 MVA at 222 V. For the 222 V runs of D, U1 and U4 the run of either
Chapter 5 release R16 or R17 is accepted, R16's runs having been carried into R17 unchanged.

## 11. Order of work
Gates 7a and 8; the four runs of W; selection of C4R's setting; the four runs of D; selection of both
targets; the sealed runs, shortest first. Phase 1 starts as soon as this file is on OSF and CH6-R1.A1 is
installed and verified.

## 12. Left to Part 1b (before any run with a planner, and before any sealed run is opened)

- The planner's candidate settings and their selection; the forecasts and the forecast ladder with its seed;
  the mechanism arms; the interfaces; the envelope experiment; C5-NV; the feedback-optimisation corrector.
- The corridor width. See deviation 2 below.
- A secondary rule in the planner's own order of aims (safety, then services, then energy cost at the
  connection point, corrected for the change in stored energy), for fortnights in which both arms are safe
  and their services cut tie or are not material; its smallest effect is set from development data. It does
  not alter the verdict of Section 7.
- Gates 1, 3, 5, 6, 7b and 10, and the run list of phase 2.

## 13. Deviations from the proposal (version 2) so far

1. C4R. The proposal defined an evening floor from the energy C4 delivered beyond its schedule between 16:00
   and 22:00. In the logs of the development fortnight that energy is 104.5 kWh at one battery and 0.6 to
   3.5 kWh at the other six, and 80 % of C4's services cut fell between 07:00 and 16:00 with the batteries
   empty. The rule of Section 5 addresses that. It was fixed before any C4R run.
2. Corridor width. The half-width defined in the proposal and in the addendum to Part 0 came out at 26 % to
   160 % of battery capacity and cannot serve as a corridor: the engine recomputes the schedule each minute
   from the present state of charge, so the statistic counts the same undelivered request repeatedly. The
   width will be defined in Part 1b on a basis that uses no outcome data.
3. Part 1 is deposited as Parts 1a and 1b.
4. The planner's candidate "terminal reserve of F0 or 0.5 F0" will be redefined in Part 1b for the reason
   given in deviation 1.

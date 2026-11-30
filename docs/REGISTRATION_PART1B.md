# Chapter 6 registration, Part 1b: the runs with a planner

Study: two-layer grid-to-building voltage control on a campus feeder (thesis Chapter 6), release CH6-R1.
Author: Muhammad Shahbaz Aziz, University of Wollongong.
This file is deposited before any campaign run with a planner, before any calibration it governs is computed, and
before any sealed run is opened. Depositing it is the author's confirmation of it. The code it registers is build
CH6-R1.B1.dev18; its manifest lists the SHA-256 of every file, and the SHA-256 of the manifest itself is printed by
ch6_guard.py and stated beside this file on OSF. The runs are made by release CH6-R1.B1, which is dev18 with the four
calibration files of Section 9 and its VERSION line added and nothing else changed (Section 17).

Part 1a (deposited before phase 1) fixed the questions, quantities, scoring and claim rules, fortnights, the arms
without a planner, targets and their selection rule, perturbations, gates 7a, 8 and 9, the phase 1 runs and the seal.
This part fixes what Part 1a Section 12 left to it, except where Section 15 states a deferral. Nothing here changes
Part 0 or Part 1a. Proposal v2 is not on OSF; every rule of it that this part relies on is written out here.

Terms. C5 is the day-ahead planner above C4, the Chapter 5 corrector. C5-NV is C5 without its network (voltage) rows.
C4E is C4 with the minute hook of the envelope experiment and no planner. The envelope is the import or export limit at
the 11 kV connection point that a distribution network service provider (DNSP) would publish. Phase 2a is the work
before Part 2 (gates, the runs on W and D, the selections); phase 2b is everything after Part 2.

## 1. What was known when this file was written

- Everything listed in Part 1a Section 1.
- Phase 1, open runs: gates 7a, 8 and 9 passed. C4R on W at 222 V, settings 1 to 4: S 8,967.99, 8,383.01, 7,858.76 and
  8,668.52 kWh, no minute below 216 V; setting 3 kept. C4R at setting 3 on D at 218, 220, 222 and 224 V: S 0.49, 6.22,
  5,174.1 and 25,107.8 kWh, no minute below 216 V. C4 on D (Chapter 5): 21.8 kWh with 3 minutes below 216 V at 218 V,
  488.6 kWh at 220 V, 8,766.5 kWh at 222 V, 28,304.1 kWh at 224 V. Selected targets: 220 V for C4 and for C4R. C4R's
  6.2 kWh on D at 220 V lies below the 100 kWh materiality floor; if that holds in the evaluation fortnights, RQ1
  against C4R is not testable and RQ2 is the headline (Part 1a Section 7). The 59 sealed runs have been checked for
  status and twin health only.
- Gates of Part 0 and its addenda: 2, 4 and 1c passed. Gate 1a failed with the matrix as measured; its mark met with
  regime gains is reported and not relied on (erratum to the second addendum), and the voltage model M1 with gate 1c
  followed from that failure. Gate 1b failed in the 0 to 1 h band, with its response: the beta = 0 arm in every
  evaluation fortnight and the larger of two back-off calibrations. Beside gate 1b, seen after its scoring: without the
  forecast's 15-minute anchor the 1 to 48 h back-offs were smaller (4 to 24 h: 0.711, 3.697, 2.110 and 2.109 V by
  block).
- 29 development runs with builds CH6-R1.B1.dev4 to dev16: 26 on D (2 to 15 January) and 3 on 1 and 2 January, all at
  7 MVA, PV x1, at a 222 V target. 22 ran C5 above C4 (20 of them on D); the others were C4E (4), C5-NV (2) and C4 with
  the planner never switched on (1). From dev9 on, every C5 run on D carried the envelope. These runs shaped C5's design
  (record sections 3p to 3ap). For the design frozen at dev16 with the flexible envelope, S on D was 3,701 kWh with no
  minute below 216 V. Energy cost at equal end state on D: C4 $27,493; C5 without the envelope $27,758 to $27,900
  (+1.0 to +1.5 %, record 3t); C5 with the flexible envelope $27,839 to $28,115. A perfect-foresight energy account on
  dev15's run (record 3an) put a lower bound of 1,285 kWh on S against 3,713 kWh realised. These are development results
  on the fortnight on which the back-offs and the voltage model were fitted.
- No planner run exists on W or on any evaluation fortnight, and none without the envelope since dev8.
- Gate 3's outcome is expected from the Chapter 5 records (Section 12).

## 2. Questions served

RQ1 and RQ2 as fixed in Part 1a Section 2. RQ3 (how the plan should reach the corrector) with the rule of Section 8.
RQ4 (what each element contributes), RQ5 (stiffer source and PV recovery) and RQ6 (the connection-point envelope) are
descriptive (Sections 11 and 13). RQ7 (planned HVAC events) only if gate 3 passes (Section 12).

## 3. C5 as frozen

C5 is the planner of drop B1 above C4, which is used unchanged at the run's target (release CH5-R18), including its
HVAC levers inside the two seasons the Chapter 4 surface covers (record finding F-6, section 3f: summer, day under 59
or from 334; winter, days 151 to 242). U3 therefore runs without HVAC levers, and U2 loses them from 1 March.

- Re-planning. Every 15 minutes from the switch-on minute, over 48 hours: 96 steps of 15 minutes, then 12 of 2 hours.
  A plan is used for its first step only. The planner switches on 24 hours before the logged window (at minute 0 for
  D; gate 7b's run is the one exception, Section 14). Before switch-on, and in any 15 minutes without a plan, C4 runs
  over the engine's time-of-use (TOU) schedule. One 60 s budget covers every stage of a re-plan. If tier A, AH or C
  fails after the tiers above it have solved, the plan of those tiers is kept; a failure of an earlier tier leaves no
  plan.
- Voltage model. M1 (gate 1c): the cell's measured matrix plus the inverters' volt-var response; the planner's rows are
  the safe-side form L2 (record 3o). The PV inverters' ratings are those of the run's PV scale (x9 at 25 MVA, checked
  against the engine's at the first minute). The volt-var coefficients were fitted at 7 MVA; at 9 and 25 MVA they are
  scaled by the ratio of the mean absolute matrix entries of the cells (an assumption, not checked).
- No-action reference: the batteries idle, EV demand uncurtailed and no load shed.
- Tiers, minimised in this order, each capped at its optimum before the next: H1, volt-hours outside the hard rows
  (only if the hard rows cannot all be met); H2, kWh outside the envelope (envelope block only, and only if it cannot be
  met); B, kWh of EV curtailed and load shed; A, volt-hours below the target level 216 + m and above 245.5 V at the PV
  buses, where m is the target plus 1 V less 216 V (the level C4 holds); AH, volt-hours below the hedged target
  (Section 7); C, energy cost at the TOU prices, the terminal reserve, a throughput term of 1e-6 per kWh, and with the
  envelope the evening reserve. The power-change penalty is zero.
- Hard rows: 216 V + beta_lo <= V <= 253 V - beta_hi, the back-offs of Section 7 by lead band and time-of-day block,
  capped at m (lower) and 7.5 V (upper).
- Feeder-head balance with measured import gains, in kW of import per kW of lever: at 7 MVA battery 0.966, EV 0.851 and
  shed 0.780 (ch6_import_gains_R1.json); at 9 and 25 MVA, gains fitted by the same method (Section 9).
- Batteries: efficiency 0.95 in each direction; energy limits 0.5 points inside the engine's rails. A plan that charges
  and discharges a battery in the same step is kept as the LP solved it and the step is counted.
- EV curtailment is at most 80 % of the forecast EV demand and load shed at most the engine's responsive fraction of the
  base load, in each step.
- Terminal reserve: each battery's requirement is the energy the forecast TOU schedule would leave it at the end of the
  horizon from its present state; a shortfall is priced at the peak price per kWh in tier C.
- Interface I1 (power tracking): the plan's battery power for the current step is the schedule C4 corrects, after the
  engine's ramp limit and rail latch. EV curtailment and load shedding stay with C4.
- Battery gates (settings 1 and 2 of Section 4). Effectiveness gate: each minute with a plan in force, at the operating
  point of the previous minute, each battery's M1 gain at the lowest bus is computed for a 5 kW step; a battery whose
  gain stays below 0.15 times its matrix gain there for 5 consecutive minutes is gated. Shadow-price gate: the plan
  prices each battery's stored energy at the start of the plan (tier A volt-hours per kWh, from the duals of tier A
  re-solved by linprog); a battery whose value of discharging now (0.95 times the sum of its M1 gains over the buses
  below 224 V) stays below its price for 5 consecutive minutes is gated. A gated battery's discharge capability, as C4
  reads it, is limited to the largest of its schedule command, zero and its previous command less C4's ramp step.
  Charging, the SoC clip at injection, EV and load are untouched.
- Forecasts: Section 6. Back-offs: Section 7.
- Measurements: the plant's state at minute t - 1 (bus voltages after the volt-var loop, battery commands and state of
  charge, EV demand and delivered EV power, load shed, PV per bus, feeder-head power). The no-action voltage of t - 1 is
  reconstructed by inverting M1 with the levers of t - 1. Under the perturbations of Part 1a Section 8, C5 reads what
  Section 10 states.
- Validity. A C5 or C5-NV run whose planner was disabled (the volt-var curve or the PV scale in force is not the
  model's) is not complete, and the campaign stops. Every summary reports the share of re-plans issued with a forecast
  that returned a plan.

## 4. C5's candidate settings and their selection

The four candidates cross the battery gates of Section 3 with the decay of the forecast's anchor offset (Section 6).
Both elements were adopted during development on D; the effectiveness gate's ratio and the decay's time constant were
chosen there (record notes D-17 and D-16), and the price gate's ratio of 1.0 was set without tuning (record 3an).

| Setting | Battery gates | Anchor decay |
|---|---|---|
| 1 | effectiveness 0.15 and price 1.0, 5 minutes each | tau = 2 h |
| 2 | as setting 1 | none (the forecaster of the fourth addendum) |
| 3 | off | tau = 2 h |
| 4 | off | none |

Setting 1 is the configuration frozen at dev16, without the envelope and with the back-offs of Section 7. The candidates
are run on W at 222 V in the primary cell without the envelope, each with the back-off table of its own forecaster.
The kept setting has the fewest minutes below 216 V, then the least S; an exact tie goes to the lower setting number.
This is the rule Part 1a Section 6 applies to C4R, and like it, it has no tie band: a difference on W smaller than the
smallest effect still decides. The kept setting is then run on D at 218, 220, 222 and 224 V, and C5's target is
selected by the rule of Part 1a Section 6. ch6_select.py writes both selections once, with the rows used and the
SHA-256 of each results file; a later call must reproduce them.

The record promised that Part 1b would fix the provisional values of D-16 and D-17 on its own calibration data. They
are kept as chosen on D; the selection on W, which no planner run has seen, decides only whether each element is used.
With the decay off, C5 plans with the forecaster the author kept for the main comparison after gate 1b (record 3o,
25 November 2026); with it on, the change of forecaster is one made after gate 1b, decided by the selection on W. The
verdict of gate 1b is not revisited either way.

## 5. C5-NV

C5-NV is the kept setting with the planner's voltage rows and voltage tiers removed (hard rows, tiers A and AH, and the
reactive rows). Without tier A the plan carries no prices, so the price gate cannot act; the effectiveness gate, which
acts on C4's capability from the measured operating point, is kept as in the kept setting, so that the plan's network
rows are the one element removed. C5-NV's target is selected from its four runs of D by the rule of Part 1a Section 6;
it then runs in U1 to U5 at that target and is scored against C5 by the rule of Part 1a Section 7.

## 6. Forecasts and the forecast ladder

- No-action voltage at each monitored bus: the forecaster of the fourth addendum to Part 0 (same-day-type persistence,
  weekday or weekend, visible at t - 1, falling back to the latest day; anchored on the mean offset of the last 15
  minutes against the reference day). A 15-minute step takes the mean over its minutes; a 2-hour step the minimum for
  the lower rows and the maximum for the upper rows. With the anchor decay (settings 1 and 3) the offset is weighted by
  exp(-lead / 2 h), lead in hours from the issue to the target minute.
- Every other forecast is same-day-type persistence with the same calendar rule, no anchor, and the mean over each step
  (2-hour steps included): the TOU reference power of each battery (for the terminal reserve), EV demand, the
  responsive-load base, PV output per bus, and the no-action feeder-head import.
- First day: a re-plan issued before a forecast can be formed (24 hours of history and the anchor) returns no plan and
  C4 runs over the TOU schedule; since every evaluation run switches on 24 hours before its window and records the plant
  from minute 0, this occurs only in the runs that switch on at minute 0 (D and the smoke runs). Forecast error by day
  since switch-on, which the fourth addendum mentions, is therefore not reported separately.
- Ladder. (1) Perfect forecast, a mechanism arm (Section 11): every forecast of the list above except the TOU reference
  is replaced by the series recorded minute by minute in the primary run of C5 at its selected setting and target in the
  same fortnight (the no-action voltage as C5 reconstructed it; EV demand, responsive-load base, PV per bus and the
  no-action import as measured there), stepped as the registered forecast is. Where that record holds no value, as past
  the end of its run, the registered forecast is used. It is a reference only: the reconstruction carries M1's error,
  and the run's own levers change the building twins' loads and the inverters' curtailment. The back-offs and the hedge
  stay as in the kept setting. (2) The registered forecasts above, in every other run. (3) The AR(1)-degraded forecast
  (Section 12).
- Leakage: a forecast or plan issued at minute t reads only what the plant showed up to minute t - 1, and the state of
  charge at the start of minute t (tested in gate 5).

## 7. Back-offs

- Gate 1b's tables (fourth addendum) were calibrated for the TOU reference with the C1 run's levers and without the
  decay. C5 plans with the idle reference and, in settings 1 and 3, with the decay. A second calibration is therefore
  made for each of the two forecasters, as the fourth addendum and record note C-54 require.
- Data: the calibration plant of record C-55, the Chapter 5 run of C4 on D at 220 V, 7 MVA, PV x1
  (CH5R17_C4_pv1_src7_w2_uv220), the data of gate 1b.
- Method (ch6_calib_p1b.py): the no-action voltage of every minute is reconstructed by the function C5 calls
  (ch6_v0fc.reconstruct), with the matrix applied to the levers realised in the plant less the idle reference
  (batteries idle, EV demand uncurtailed, no shed; the HVAC levers as realised, since C5 does not move them) and the
  headroom with the batteries idle; forecasts are issued by the forecast C5 calls (ch6_v0fc.forecast) at gate 1b's
  issue minutes (every 15 minutes from minute 2,895); residuals and tables are formed by gate 1b's own functions
  (ch6_gates_1b.residuals and tables). Before this file was written, this code reproduced gate 1b's registered tables
  exactly (largest difference 0.00 V) when given gate 1b's inputs, both through gate 1b's forecaster and through the
  decay path with an infinite time constant; the idle reference and the 2-hour decay have no registered result to be
  checked against.
- The residuals use M1, as gate 1b did, and not the L2 rows the planner uses, which the fourth addendum asked for. L2's
  lower bound never exceeds M1 and its upper bound is never below it (record 3o), so a back-off computed through M1 is
  the safe side for the rows L2 forms.
- Back-offs follow ch6_tighten.calibrate (Part 0 Section 2): alpha = 0.05 by lead band and time-of-day block, alpha =
  0.01 by lead band pooled over the blocks, pooled over buses, conservative order statistics, a cell with fewer than
  100 residuals taking its band's pooled value.
- The planner uses, cell by cell, the larger of gate 1b's value and the second calibration's for its forecaster and
  level, then the caps of Part 0 Section 2. The hedged target tier AH raises the target rows, in every step starting at
  least 1 hour after the re-plan, by the lower back-off of the same table, capped at m.
- The same tables, calibrated at 7 MVA, are used at 9 and 25 MVA (an assumption, stated as a limit).

## 8. Interfaces and the corridor width (RQ3)

C5's interface is I1. The proposal named the state-of-charge corridor (I3) as C5's interface. On D the corridor with
floors (I3F) cut more than power tracking on two builds (record 3t and 3ak), so I1 was kept for the development. RQ3
is answered by the interface block: at C5's kept setting and selected target, in U1 and U2, I2 (I1 plus floors: the
plan's EV curtailment and load shed of the current step are floors C4 may deepen but not relax) and I3 (I1 plus a
corridor) at width multipliers 1, 0 and 2. The I1 run is the primary run. The half-width is 10 % of each battery's
usable energy times the multiplier (proposal v2's basis was found unusable, Part 1a deviation 2); it was fixed without
outcome data and is not tuned. Under I3 the planner also starts from the corridor's nominal energy and tightens its
energy limits by the half-width on each side, so the width runs change two things at once (record 3t). Inside the
corridor C4 acts as in Chapter 5; in a minute whose previous voltages show the lowest bus below 216 V + beta_lo, the
highest above 253 V - beta_hi or a PV bus above 245.5 V, the corridor is lifted.

Rule (proposal v2 Section 7, written out). The three interfaces I1, I2 and I3 at width 1 are ranked by S among those
with no minute below 216 V in both U1 and U2; an interface with such a minute ranks below every one without. Differences
inside the smallest effect, taken on the lower S of the pair (record C-6), count as ties. The corridor is claimed
better only if it is first or tied first in both fortnights and better than power tracking by more than the smallest
effect in at least one. If the U2 runs are cut, the rule applies to U1 alone. Widths 0 and 2 are descriptive.

## 9. Calibrations made after this deposit and before the runs they serve

Each is computed by ch6_calib_p1b.py from Chapter 5 logs whose files are hash-checked, with no planner outcome; its file
and SHA-256 are written to the record before any run uses it, and Part 2 states them:
1. The back-off tables of Section 7 (ch6_backoffs_R1.json).
2. Import gains at 9 MVA and at 25 MVA, by ch6_import_gains.py, on the Chapter 5 run of C4 on D at 222 V in that cell
   (CH5R17_C4_pv1_src9_w2 and CH5R16_C4_pv9_src25_w2; ch6_import_gains_cells_R1.json).
3. The export limit at 25 MVA, PV x9 (Section 13): the 95th percentile of the feeder-head export of
   CH5R16_C4_pv9_src25_w2 over all minutes of D, rounded down to a multiple of 100 kW (ch6_envelope_export_R1.json).
   The import levels at 7 MVA were set near the 95th percentile of C1's import on D (1,200 kW against 1,258 kW); no
   Chapter 5 run of C1 on D at 25 MVA, PV x9 with two logged weeks was found among the files, so the C4 run is used. If
   the limit is 0 kW, the two export runs are not made (the code refuses them).
4. The inverter check at 25 MVA, PV x9 (ch6_qguard_R1.json): on CH5R16_C4_pv9_src25_w2, the inverter reactive power the
   model gives at the run's own voltages and powers, with the PV ratings at PV x9, against the logged total. The marks
   are gate 1c's guard (median of the absolute difference at most 1.0 kvar, 95th percentile at most 6.0 kvar). If they
   are missed, no C5 or C5-NV run is made at 25 MVA.

## 10. Robustness (RQ2)

C5 runs at 222 V on D under the nine perturbations of Part 1a Section 8, and under the two harshest at its selected
setting in U1. Each acts on C5 as on C4: a matrix factor or the per-element draw changes the matrix both layers use
(C5's planner rows, its reconstruction and its gates take the matrix C4 receives, built by the same function and seed);
telemetry age makes C5 read the voltages of minute t - a in place of t - 1 (the newest available while fewer than a
minutes have passed), and it reconstructs the no-action voltage from that reading with the levers of t - 1, unaware of
the delay; voltage noise of the same standard deviation is added to every voltage C5 reads, drawn from its own stream
(seed 2), independent of C4's draws. The volt-var coefficients are not perturbed. RQ2 is judged by the rule of Part 1a
Section 7.

## 11. Mechanism arms (RQ4)

At C5's kept setting and selected target, in U1 and U2; the arm beta = 0 in all five evaluation fortnights (gate 1b's
response):

| Arm | One change against C5 |
|---|---|
| planner_alone | No corrector. Each minute the battery commands are the plan's power for the current step after the engine's ramp limit and rail latch; the EV limit and the demand-response state are those the plan's EV curtailment and shed of the step imply (100 % and 0 without a plan); both buildings stay in their base HVAC mode. C4 takes no action of its own; the adapter's SoC clip at injection still applies. |
| beta0 | Every back-off zero, so the hard rows sit at 216 and 253 V and the hedge raises nothing. |
| alpha001 | The back-offs at alpha = 0.01 (Section 7), in the hard rows and in the hedge. |
| h24_notail | A 24-hour horizon of 96 steps of 15 minutes, with no 2-hour tail; the terminal reserve applies at 24 hours. |
| no_reserve | The terminal reserve removed. |
| fc_perfect | The perfect forecast of Section 6. |
| fc_ar1 | The AR(1)-degraded forecast (Section 12). |
| gates_toggled | The battery gates in the other state from the kept setting (off if it has them, on otherwise). |

The perfect-forecast runs follow the primary run whose record they read.

## 12. The AR(1) forecast, the feedback-optimisation corrector, and the HVAC arm

- AR(1)-degraded forecast. The registered no-action voltage forecast of the kept setting plus an error path, added
  alike to every bus and to the lower and upper values of every step of a plan. The path runs over the plan's steps in
  order (the 2-hour steps continue it): e_0 is drawn from the stationary distribution and e_k = phi e_(k-1) + u_k. phi
  is the lag-1 autocorrelation of the second calibration's lower residuals (Section 7, the kept setting's forecaster)
  between consecutive 15-minute targets of the same issue and bus, pooled; the stationary standard deviation is twice
  the standard deviation of those residuals, pooled over leads and buses. One path is drawn per re-plan, in re-plan
  order, from numpy default_rng(20261130). The other forecasts are unchanged. It belongs to drop B2 (built while phase
  2 runs, record 3aq) and is made by the build Part 3 fingerprints. - Feedback-optimisation corrector (OFO). A
  projected-gradient corrector on C4's levers with C4's matrix, run alone over the TOU schedule and under the C5 plan
  with I1, in U1 at C5's selected target. Its step size, projection and the rule that chooses its tuning (on W only)
  are fixed in Part 3, deposited before any drop B2 run (Section 15). - If drop B2 is not ready in time, its runs are
  the first cut. - Gate 3 (Section 14) decides whether the HVAC arm of proposal v2 (planned events at the modulating
  building) runs. Its outcome is expected from the Chapter 5 records, read before this pass mark was written: removing
  C4's HVAC levers changed S by -0.1 to +1.6 % (record of R17 block FS and R18 block FSW), below the 5 % of the pass
  mark. In effect the arm is dropped on Chapter 5 evidence (Section 15); the gate is scored from the files all the
  same. The arm is not built; if gate 3 passes, it is built after drop B2 and run only if the cut order leaves it
  time, and otherwise it is reported as not run.

## 13. Stiffer source, PV and the envelope (RQ5, RQ6)

- At 9 MVA, PV x1, C5 on D at 220 and 222 V; at 25 MVA, PV x9, C5 on D and in U1 at 222 V. Each at the kept setting,
  with that cell's matrix and import gains.
- Envelope block. The envelope of ch6_envelope_R1.json (flexible level 1,200 kW, tight 950 kW, firm 700 kW, 5-minute
  intervals; in each Monday-to-Sunday week one unannounced weekday step-down to the firm level from 17:00 to 20:00, on a
  day drawn with seed 20261127, ramping down over the first three 5-minute intervals; published 24 hours ahead every 6
  hours; the step-down is never published, and a controller learns all of it at its first minute; SHA-256 flexible
  aa3a880d...47de1, tight 5c04643f...c2b8). At 7 MVA, PV x1, on D at each arm's selected target, at both levels: C5 (the
  kept setting with the envelope rows, the minute hook and the evening reserve), C5-NV (with the envelope rows, the hook
  and the evening reserve) and C4E. The hook acts after C4's decision, aims 2 kW below the limit and uses the import
  gains. The evening reserve holds, on weekdays from 17:00 to 20:00, the energy needed to keep the forecast no-action
  import at the firm level less the margin, a shortfall held through the whole window costing 1.5 times the peak price
  per kWh. At 25 MVA, PV x9, on D at 222 V: C5 and C4E with the flat export limit of Section 9, no import limit and no
  step-down; the evening reserve is then off.
- Scored by ch6_envelope.compliance: minutes and kWh over each limit; on the import side also the 5-minute intervals
  over by 0.01 and 0.25 kW and the minutes to comply after each step-down; with N, S and L beside them. No claim rule;
  RQ6 is descriptive.

## 14. Secondary rule on energy cost, validation of the tightening, and the gates of phase 2

Secondary rule (Part 1a Section 12). In a fortnight in which both arms are safe and their services cut tie or the
fortnight is not material, the arms are compared on energy cost: the feeder-head import priced at the engine's TOU
energy prices (12.503 c/kWh from 07:00 to 22:00 on weekdays, 10.403 c/kWh otherwise; no demand or network charge;
export earns nothing), corrected to the comparator's change in stored energy over the window: C5's cost plus the
comparator's change in stored energy less C5's, priced at 10.403 c/kWh through an efficiency of 0.95 (a surplus is
credited at the same rate). C5 is cheaper when its corrected cost is lower by more than 1 % of the comparator's cost,
dearer when it is higher by more than that, and equal otherwise. Basis of the 1 %, from development data: it was the
threshold for a material cost rise used during development (record 3y, fixed before the runs it judged); the
development runs of C5 cost 1.0 to 2.3 % more than C4 on D (Section 1), so the band separates differences of that size
from equality. The price taken for the correction matters less: buying the whole usable energy of the fleet (about
2,800 kWh) back at the peak price in place of the off-peak price would add about $62, about 0.2 % of C4's cost on D.
The rule is reported per fortnight and does not alter any verdict of Part 1a Section 7.

Validation of the tightening (fourth addendum; proposal v2 Section 7). In each evaluation fortnight, for C5's primary
run at its selected setting and target and for its beta = 0 run: the residuals of the calibration (Section 7) are
formed on that run, with its own reconstruction, forecaster and levers; a pair exceeds on the lower side when the
realised voltage lies below M1's prediction less the lower back-off C5 used (beta_lo, capped), and on the upper side
when it lies above the prediction plus beta_hi. The share is taken pooled over buses, by lead band and time-of-day
block. Its 95 % interval comes from a moving-block bootstrap over the fortnight's days (blocks of 2 days, 2,000
resamples, seed 20261201, percentile interval). A cell is calibrated if the interval contains 0.05, conservative if it
lies wholly below, optimistic if wholly above (for the beta = 0 run, against a back-off of zero). This is descriptive.

The code for the cost rule and the validation is analysis code that makes no run; it is written and fingerprinted before
Part 2, which states its SHA-256.

A failed gate is recorded as failed and answered by the response stated here. For every gate below, the first scored
attempt is the verdict; ch6_gates_p2.py refuses to score a gate again once a PASS or FAIL is recorded.

| Gate | Check | Data | Pass mark | If it fails |
|---|---|---|---|---|
| 3 | HVAC materiality | The Chapter 5 pairs of C4 with and without its HVAC levers at 7 MVA, PV x1: CH5R17_C4_pv1_src7_w2 and CH5R17_C4xH_pv1_src7_w2 (D); the C4 run of the summer test and CH5R17_C4xH_pv1_src7_w2_feb (U1); the C4 run of the winter test and CH5R18_C4xH_pv1_src7_w2_jun (U4); S over each window, with the files' SHA-256 recorded | In at least one pair, removing the levers raises C4's S by more than the smallest effect (the larger of 5 % of the parent's S and 10 kWh) | The HVAC arm is not run |
| 5 | Unit and leakage tests | The build's test suite, on the build machine, for dev18 and again for release B1 | Every check passes, including: the planner against an independent sequential reference on random instances; the flag on a battery charging and discharging in one step; the corridor's nominal energy, reset and override; a C5 run equal to a plain run, bit for bit, before switch-on; and leakage (perturbing every input from minute t on changes no forecast and no plan issued at t, in a closed-loop stand-in) | Fixed before the release; no run with a build that fails it |
| 6 | Timing and determinism | (a) The planner's exact inputs dumped at every re-plan of the second day of the two C5 smoke runs of setting 1 (7 and 25 MVA); (b) the repeat of C5's W run at setting 1 | (a) At least 90 dumped states from each run; each solved three times on the PC with no other run; the 95th percentile of the solve time at most 20 s and none above 60 s (the verdict); the three solves of each state identical in every tier value and planned variable (reported as identity); (b) the results file, side log and plan records equal to those of the run it repeats, apart from solve times | Timing: re-planning every 30 minutes is built as a new build, and gates 7b, 10 and 6 are scored again on it before any further run. Identity, (a) or (b): the cause is sought before phase 2a goes on; if it is not removed, the runs proceed and the paper states that the plans are not bit-reproducible, with the differences found |
| 7b | Switch-on | C5 at setting 1 and C4, both at 222 V, logging W (16 to 22 January, minutes 21,600 to 31,679) and stopping at the start of U1, with the planner switched on at minute 30,240 (as for U1) | Both runs complete; every cell of every data column of the results file and the side log equal for minutes 21,600 to 30,239; C5's first plan, at minute 30,240, solved | The build is withdrawn; no further run until the cause is found |
| 10 | Smoke | At 222 V, simulating 1 and 2 January and logging 2 January (the Chapter 5 driver's smoke window): C5 at setting 1 at 7 MVA, PV x1 and at 25 MVA, PV x9; C4R at its kept setting; and, at 7 MVA with setting 1, one run of each code path the gate runs do not otherwise reach: planner_alone, I2, I3 at width 1, h24_notail, fc_perfect (reading the 7 MVA smoke run's record), the matrix factor 0.7, telemetry 5 minutes old, noise of 1 V, C5-NV, C4E and C5 with the flexible envelope, and at 25 MVA C5 with the export limit | Each run complete with healthy twins, every logged minute present once with finite values in the quantities of Part 1a Section 4; for C5 and C5-NV, every re-plan from the first one issued with a forecast returns a plan, and the summary shows the run's option in force | Revised, then frozen; no run of phase 2a before it passes |

Gate 1 of proposal v2 was scored as gates 1a, 1b and 1c under the addenda to Part 0.

## 15. Deviations

From Part 1a Section 12:
1. The AR(1) forecast is fixed in Section 12 except its code; the feedback-optimisation corrector's design is deferred
   to Part 3, deposited before any drop B2 run. Reason: drop B2 is built while phase 2 runs (record 3aq). The
   corrector's runs are the first cut if it is late.
2. The code of the secondary cost rule and of the validation of the tightening is fingerprinted in Part 2 (Section 14).

From proposal v2, beyond Part 1a Section 13:
3. Tier order: services before the target tier (B before A), so services are cut only as far as the hard rows need.
   Under the proposal's order the plans shed whenever the batteries could not lift a bus from the target to the level
   C4 holds (record 3r, D-10).
4. No-action reference: the batteries idle in place of the TOU schedule, because the TOU schedule depends on the state
   of charge the plan changes (record 3r, D-12). M1 was validated for departures from the TOU schedule.
5. Interface: I1 for C5 in place of I3 (Section 8).
6. The no-action voltage is forecast directly (fourth addendum, C-51), and the other forecasts are persistence: PV is
   not a blend of climatology and persistence, and the feeder-head import is not anchored (record D-14). The AR(1)
   error is applied to the no-action voltage forecast, the one the voltage rows use, where the proposal applied it to
   load and PV.
7. Added during development, each fixed before the runs that tested it: measured import gains (3w); the hedged target
   tier (3ag); the anchor decay (3ai, now a candidate); the effectiveness and shadow-price gates (3al, 3ao, now a
   candidate); with the envelope, the evening reserve (3y) and the minute hook acting after C4 (3u).
8. C5's candidate settings (Section 4) replace the proposal's (power-change penalty at rho0 or 10 rho0, terminal reserve
   of F0 or 0.5 F0); Part 1a deviation 4 had set aside the F0 basis. The penalty is zero in every run and the terminal
   reserve is as built. The only role found in development for the penalty was to choose among equal-cost plans in the
   flat peak (record D-13), which mattered before an unannounced step-down of the envelope.
9. C5 in every block but the envelope block carries no envelope, because the comparators' runs were made without one.
10. The envelope's level is flat in place of a headroom profile, and the export side is used at 25 MVA only, without a
    step-down.
11. The planner has no PV lever: C4 has no PV actuator and the matrix has no PV column (record 3q).
12. Mechanism arms added: gates_toggled; the beta = 0 arm extended to all five fortnights.
13. The C4 runs at 25 MVA, PV x9 from Chapter 5 (CH5R16_C4_pv9_src25_w2 and its February run) are cited as that cell's
    C4 baseline; no new C4 run is made there (record A-4). Gate 7a checked carry-over at 7 MVA only; R16's 222 V runs
    were carried into R17 unchanged (Part 1a Section 10), and no run checks R18 against R16 at 25 MVA.
14. The HVAC arm (RQ7) is in effect dropped on Chapter 5 evidence (Section 12).
15. The second calibration uses M1 in place of the planner's L2 rows (Section 7).

## 16. Threats added by the development history

- C5 was developed over 26 runs on D (20 of them with C5), at 222 V, mostly with the envelope; C4R had four candidates
  on W. The selection on W evens the tuning of the final parameters; the design effort stays unequal.
- RQ2 is judged at 222 V on D, the fortnight and target on which C5 was developed and its back-offs and M1 fitted. If
  RQ1 is not testable (Section 1), RQ2 becomes the headline and rests on in-sample data for C5. The envelope block
  (RQ6) and the D runs of RQ5 are in-sample too; the evening reserve, the hook's margin and the import gains were all
  designed on D. The two harshest perturbations at the selected settings in U1, the only out-of-sample robustness
  evidence, are reported beside RQ2 with equal prominence. RQ1 and RQ3, and the mechanism arms, rest on U1 to U5, which
  no planner run has seen.
- C5's target is selected on D, where its safety is optimistic. That can choose a lower target than C5 can hold later;
  the evaluation fortnights count any minute below 216 V against C5, but a lower target can also hold by chance and
  then lower C5's S. Both are possible, and the fronts at equal margin are reported beside the verdict.
- The W candidates are the first runs of C5 without the envelope since dev8.
- No further development run is made after this deposit.

## 17. Runs of phase 2 and order of work

Names follow Part 1a (CH6R1_arm_pvN_srcM_window_uvT, then seed, variant and perturbation). Planner arms switch on 24
hours before their window (gate 7b's run at minute 30,240; the smoke runs at minute 0). PC hours are estimates at 2.1
minutes per simulated day and 2.6 s per re-plan (the development pace on D); they are not measurements.

| Stage | Runs | Content |
|---|---|---|
| gates | 18 | 7b (C5 and C4); the 15 smoke runs of gate 10; the repeat of C5's W run at setting 1 (gate 6 b) |
| development | 8 | C5 settings 1 to 4 on W at 222 V; the kept setting on D at 218 to 224 V |
| c5nv development | 4 | C5-NV on D at 218 to 224 V |
| primary | 20 | C5 at 218 to 224 V in U1 to U5 |
| seeds | 2 | C5 at its selected setting in U1, EV seeds 43 and 44 |
| c5nv | 5 | C5-NV at its selected target in U1 to U5 |
| robustness | 11 | C5 at 222 V on D under the nine perturbations; the two harshest in U1 at the selected setting |
| interface | 8 | I2 and I3 at widths 1, 0 and 2, in U1 and U2 |
| mechanism | 19 | The arms of Section 11 in U1 and U2; beta0 also in U3, U4 and U5 |
| source and PV | 4 | Section 13 |
| envelope | 8 | Section 13 |
| drop B2 | 2 | OFO alone and under C5, U1 (fc_ar1 is counted under mechanism) |

109 runs. At the rates above (C5-NV at 0.1 s per re-plan), about 283 PC hours in all, about 12 days of continuous
running, of which drop B2 takes about 9 hours (computed by script from the run list).

Order of work: deposit of this file; the calibrations of Section 9; release CH6-R1.B1 (dev18 plus the four calibration
files and its VERSION line; tools/manifest_diff.py shows every other file unchanged, and the record states that result
and B1's manifest SHA-256 before its first run); gate 5 on B1; gates 7b and 10 (their runs, then the scoring); gate 6
(a); C5 on W; gate 6 (b); selection of C5's setting; C5 and C5-NV on D; selection of their targets; gate 3 (at any point
before Part 2); Part 2; then phase 2b: the primary runs, seeds, C5-NV, robustness, interface, mechanism, source and PV,
envelope, and drop B2 last.

Part 2, deposited before any C5 run in U1 to U5 and before any sealed run is opened, states the kept settings and
targets of C5 and C5-NV, the calibration files and their SHA-256, the results of gates 3, 5, 6, 7b and 10, the
fingerprint of release CH6-R1.B1 and of the analysis code of Section 14. The sealed runs of phase 1 are opened only
after Part 2 is deposited.

Cut order if time runs short (proposal v2 Section 10, written out, with this part's arms placed in it): drop B2; the
optional blocks (none is in this run list); the mechanism arms in U2 other than beta0, gates_toggled included; the
interface runs in U2 (RQ3 then falls back to U1); the tight envelope level; the x0.5 and x1.5 matrix perturbations
(RQ2 then falls back to the seven of Chapter 5); the stiffer-source runs at 220 V. Never cut: the primary block, the
seeds in U1, C5-NV, the seven common perturbations at 222 V, the interface runs in U1, planner_alone and fc_perfect in
U1, and beta0 in all five evaluation fortnights (Part 0's response to gate 1b).

# C5 as an integrated grid-to-building controller: design for approval

Status: approved by the author on 2 December 2026 (decisions in Section 10). The PV lever is built in dev19 (CH6_RECORD.md
3au; checks P1 and P2 in 3aw and 3ax); HVAC and the comfort tier are specified in 3ay, with the
author's answers of 3 December, and built in dev20 (3az). The exact event cascade failed check T1 (3ba); dev21 chooses
the events by relax-and-fix, the author's decision (3bb); its runs on D failed E2 (3be), and dev22 solves tier T of
pass 1 again by interior point when HiGHS's dual simplex fails (3bf), used in runs only if check T2 passes. Nothing
else here is built or run yet. It answers the author's decisions of 2 December
(CH6_RECORD.md 3as): C5 is rebuilt as an integrated grid-to-building (G2B) controller before registration Part 1b is
deposited; HVAC and thermal comfort through the Chapter 4 flexibility surface; the DNSP connection-point envelope in
the main runs; a PV curtailment cap set by the planner through a run-time hook, with the inverters' Layer 1 unchanged.
g2b_engine.py stays unedited; every behaviour change is a run-time replacement in the run's own process, as in drop B1.

## 1. What changes, in one paragraph

C5 as frozen at dev16 plans every lever but passes only battery power to C4 (interface I1). It has no HVAC and no PV
lever, and it meets the envelope in one block only. The integrated C5 plans batteries, EV curtailment, load shedding,
HVAC events at both buildings and a PV output cap in one optimisation, against grid-side requirements (the statutory
voltage band, the corrector's target and the DNSP envelope) and building-side requirements (thermal comfort through
the surface, EV and load service, energy cost). Every lever's plan reaches the plant: battery power as C4's schedule,
EV curtailment, shed and the HVAC event as floors that C4 may deepen and not relax, and the PV cap directly. C4 keeps
correcting every minute from measured voltage.

As run on D (corrected at build CH6-R1.B2, CH6_RECORD.md 3bq and 3bt W5): battery power reaches C4 as its schedule,
EV curtailment and load shed reach it as floors (interface I2, adopted in 3bq after check I2 on both pairs of D), and
HVAC events as floors on C4's HVAC mode. On D the floors acted only with the envelope (90 EV minutes and 9
demand-response minutes in one run); without it they never acted. The PV cap is a planner lever that has not acted on
D, and no pre-cooling event has been executed on D. "Integrated" in this document means that every lever is planned
in one optimisation and its plan reaches the plant; how much each lever was exercised is reported per run.

## 2. Levers and how each is modelled

| Lever | Plan variable | Voltage effect in the rows | Reaches the plant | State |
|---|---|---|---|---|
| Batteries (7) | power and energy per step | M1 (matrix plus inverter response), form L2 | C4's schedule (I1), with the battery gates | built |
| EV curtailment | kW per step, at most 80 % of the forecast | matrix column `ev` | floor on C4's EV limit (I2) | built (I2), in the main arm since B2 (3bq) |
| Load shed | kW per step, at most the responsive fraction | matrix column `resp_dr` | floor on C4's demand-response state (I2) | built (I2), in the main arm since B2 (3bq) |
| HVAC events, SBRC and Enterprise 1 | binary event starts by mode and duration | matrix columns `sbrc_hvac`, `ent1_hvac` | floor on C4's HVAC mode | new |
| PV output cap | kW cap per PV bus per step | a PV column per PV bus (Section 2.3) | run-time cap on available PV | built (dev19), checks P1 and P2 pending |

### 2.1 HVAC through the Chapter 4 surface

- The surface (fb_query_v5.FbSurface on Fb_Lookup_Table_v5.xlsx, a hash-registered Chapter 5 input on the PC) gives,
  for a building, season, setpoint mode and duration, the expected change in HVAC power (negative is a shed), its
  onset, its payback ratio and an accuracy band; it refuses outside the measured states (zone temperature more than
  0.5 K from the measured rows, an idle plant, a duration not sampled, SBRC in winter above 120 minutes, Enterprise 1
  without 30 plant-minutes of activity).
- In the plan, an HVAC event is a binary start variable per building, mode and duration, offered only in the first
  24 hours at 15-minute steps and only where the surface admits it at the forecast state (zone temperature and
  reference HVAC power by same-day-type persistence, as the other forecasts). An admitted event contributes its
  dependable shed (estimate less band) after its onset and its payback afterwards to the building's load, so to the
  voltage rows (matrix HVAC columns, with M1's inverter response), to the import balance and to cost. The payback is
  the measured mean profile of the 240 minutes after the event's end (the window of the surface's rebound energy),
  scaled to the query's estimate (3ay). At most one event per building at a time; no event starts within an earlier
  event's duration plus 240 minutes, so payback is not stacked (corrected in 3ay from "the event's duration", which
  would stack it).
- Comfort. The surface's rows are setpoint raises measured inside the comfort band, so an admitted event is, by
  measurement, a comfort-safe one. To co-optimise comfort rather than only respect it, a comfort tier is proposed
  (Section 4) that minimises the setpoint offset in degree-hours. Comfort is also measured in every run from the
  logged zone temperatures against the engine's band (21 to 26 °C, occupied hours) and registered as a quantity.
- Modes, as C4 uses them (ch5_R18/vr_c3.py): SBRC's baseline is the Chapter 3 setpoint, mode 3 (23 °C cooling, 21 °C
  heating), and the surface's modes are steps from it: modes 4, 5 and 6 raise the setpoint by 1, 2 and 3 K (sheds);
  modes 1 and 2 lower it by 2 and 1 K (more HVAC power). Enterprise 1's baseline is mode 1 and its one shed mode is 2.
  The workbook (read 2 December, SHA-256 114d510a...ba91 as registered) holds SBRC summer rows for modes 1, 2, 4, 5
  and 6 (mean change +6.6, +3.0, −1.4, −2.1 and −4.4 kW; 60 to 240 minutes), SBRC winter rows for mode 6 only, and
  Enterprise 1 rows for modes 0 and 2 (sheds only).
- Pre-cooling (decision 4: only if measured rows exist). Measured rows exist for SBRC in summer, modes 1 and 2; none for
  Enterprise 1. The planner may use them as load increases, as C4 does in overvoltage (absorbing PV at 25 MVA). A
  pre-cool followed by a shed cannot be valued: the surface does not predict the zone temperature an event leaves,
  and each event is queried at the forecast no-action state. Stated as a limit.
- At execution, the event is queried again at the measured state in the minute it starts; if the surface refuses, it
  is not applied and the refusal is logged. C4 may still choose a deeper HVAC mode for voltage, as now.
- Seasons: the surface covers summer (days before 59 or from 334) and winter (days 151 to 242). HVAC is planned in D,
  W, U1, part of U2, U4 and U5; not in U3 or after 1 March in U2 (as for C4, finding F-6).

### 2.2 EV and load shed

The plan's EV curtailment and shed of the current step become floors on C4's EV limit and demand-response state
(interface I2, built in dev7). C4 may deepen them for voltage and may not relax them. I3F (the corridor with I2's
floors) cut 18 % more than I1 on dev8 (5,508 against 4,670 kWh) and 16 % more on dev14. I2 with the integrated levers
was tested on D in December 2026 (check I2, CH6_RECORD.md 3bm, 3bp, 3bq): against I1, S changed by +6.1 kWh with the
flexible envelope and by 0.0 kWh without it (the run without it equals the I1 run), with no minute below 216 V and the
same cost in both. I2 is the main arm's interface from build CH6-R1.B2.

### 2.3 PV output cap

- Where the cap acts. The engine computes the available PV each minute from the PV profile (PV object, get_all_pu and
  get_all_kw), writes it as irradiance, and the inverters' volt-watt then rescales that irradiance. A cap applied only
  to the irradiance write would leave the inverters' reactive headroom, the volt-watt and the curtailment log working
  on the uncapped power. The cap is therefore applied where the engine reads the available PV (the two profile
  methods, replaced in the run's process), so the irradiance written, the inverters' volt-var headroom, the volt-watt
  and the batteries' self-consumption signals all see the capped power. Energy removed by the cap is logged by the
  hook, apart from the volt-watt's own curtailment.
- Voltage model. The measured matrix has no PV column. The matrix is per kW of net injection; a PV kW and a battery kW
  at the same bus are both net injection there, so the proposed PV column at buses 11, 12 and 17 is the measured
  column of the battery at that bus, with M1's inverter response at the capped power. This is an assumption to be
  checked (gate P2, Section 6) before any planner run uses it.
- Objective. PV energy removed by the cap counts as energy lost in tier B, beside EV and shed (the planner already
  carries PV curtailment variables, held at zero since dev7).
- Where it matters. At 7 MVA, PV x1 the feeder's problem is undervoltage, where curtailing PV does not help; the cap is
  expected to act mainly at 25 MVA, PV x9 (overvoltage).

## 3. Grid services: the envelope in the main runs

The envelope generator, the planner's envelope rows (tier H2), the minute hook after C4 and the evening reserve are
built (dev9 to dev11). The open question is the comparators: the 59 sealed runs of phase 1 (C4, C4R) were made without
the envelope, and Part 1a's primary comparison is between C5 and those runs. Two ways, for the author to choose:

- (a) Proposed. Part 1a's primary comparison stays like for like (C5 integrated, no envelope, against the sealed runs),
  and the envelope block is widened from D to all five evaluation fortnights: C5 integrated with the envelope against
  C4E (C4 with the envelope hook, built) and a new comparator C4R-E (C4R with the same hook) at their selected targets.
  The envelope is then judged out of sample, with its own registered rule, and Part 1a is not touched.
- (b) The primary comparison itself under the envelope, against C4E and C4R-E. This departs from Part 1a (its
  comparator runs become secondary), which needs a stated deviation and a reason.

## 4. Objective, in order

Proposed order (each tier capped at its optimum before the next): H1 hard voltage (only if the hard rows cannot be
met); H2 envelope (only if it cannot be met); B energy lost (EV, shed and PV removed by the cap); A voltage target; AH
hedged target; T comfort, the HVAC setpoint offset in degree-hours (new); C energy cost, the terminal reserve and, with
the envelope, the evening reserve. The place of T is a value judgement for the author: after A and AH it never costs
voltage or services; before them it would protect comfort first.

## 5. What stays as in Part 1b's draft

The forecasts and their anchor decay candidate, the back-offs and their second calibration, the hedge, the battery
gates as candidates, the 48-hour receding horizon, the 60-second budget, the fallback to C4 over the TOU schedule, C5-NV
as the arm without network rows (with the HVAC and PV levers kept, so that the network rows remain the one element
removed), and every rule of Part 0 and Part 1a.

## 6. Checks before any development run, and the runs

Each has its pass mark written in CH6_RECORD.md before it is scored; a failed check stays failed.

- P1, PV hook identity: with the cap at the available power, a run is identical byte for byte to the run without the
  hook; with a cap, the PV the engine is given is the lower of the cap and the available PV, minute by minute, and the
  volt-watt then scales that capped power (so the PV written is min(cap, available) times (1 - vw); corrected in
  3au from "the lower of the cap and the volt-watt output"). Pass marks in 3au.
- P2, PV column: measured by a PV probe run per cell (7 MVA PV x1, 9 MVA PV x1, 25 MVA PV x9), as Chapter 5 Block E
  measured the matrices, and judged by Gate 4's rule against the battery column; a bus that fails takes its measured
  column. Log regression on volt-watt events was not used: the PV systems follow the same sun (two share one profile
  file), so their outputs are expected to be nearly collinear in the logs, which would leave the three buses' columns
  poorly separated.
  Pass marks in 3au.
- S1, surface in the plan: the planner's event predictions logged against delivered HVAC power on the development
  runs (the October design's contribution 2: each event's prediction against its delivery).
- T1, re-plan time with HVAC event binaries: offline, before any run, on the seven dumped states of dev13 and dev14
  (no state was dumped from dev16; 3ay gives the pass mark); then gate 6 as registered.
- Tests: the new levers off reproduce dev18 bit for bit; leakage; the floors; the cap; the comfort tier.
- Development runs on D (in-sample; expectations written first): the integrated C5 without the envelope and with the
  flexible envelope, against the dev16 configuration. Then an independent review, then Part 1b revised.

## 7. Registration changes (Part 1b, not yet deposited)

New registered quantities: comfort (degree-hours outside 21 to 26 °C in occupied hours, per building), PV energy
removed by the cap and by volt-watt, envelope compliance (ch6_envelope.compliance) in every fortnight where the
envelope runs. Rules for them are written before any evaluation run (descriptive unless the author wants a claim
rule). The integrated hand-over, the comfort tier, the PV column assumption and the widened envelope block are added
to the deviations. Part 0 and Part 1a are unchanged under option (a) of Section 3.

## 8. Limits to state

- Comfort is co-optimised through a proxy (setpoint offset) and protected by the surface's admissibility; there is no
  thermal model, so a zone temperature path is not predicted, and a pre-cool followed by a shed cannot be valued.
  Pre-cooling rows exist for SBRC in summer only.
- HVAC moved S by only −0.1 to +1.6 % in Chapter 5; the integrated C5 may gain comfort-aware coordination without a
  lower S.
- The PV column is assumed from the co-located battery until P2 checks it; the cap matters mainly at 25 MVA.
- Passing more of the plan down cut more than I1 on D whenever it was tried (I3F on dev8 and dev14); the integrated
  hand-over may raise S, and that is reported, not tuned away.
- Every development result on D is in-sample.

## 9. Order and time (estimate, not measured)

Approval of this design; record; build dev19 (PV hook and column, the integrated hand-over, the new quantities) and
dev20 (HVAC through the surface, the comfort tier); checks P1, P2, T1 and the tests; two to four development runs on D
on the PC (about 1 to 1.5 hours each at the dev16 pace); independent review; Part 1b revised; deposit. About one to two
weeks before the deposit; phase 2 PC hours rise by the envelope runs in U1 to U5 under option (a) and by any slower
re-plans.

## 10. The author's decisions (2 December 2026, recorded in CH6_RECORD.md 3at)

1. The envelope and the comparators: option (a). The primary comparison stays like for like without the envelope; the
   envelope block runs in all five evaluation fortnights with C5, C4E and a new comparator C4R-E.
2. The comfort tier T after the voltage target and the hedge, before cost (order H1, H2, B, A, AH, T, C).
3. HVAC hand-over: the plan's event as a floor C4 may deepen.
4. Pre-cooling only where measured rows exist: SBRC in summer, modes 1 and 2 (Section 2.1).

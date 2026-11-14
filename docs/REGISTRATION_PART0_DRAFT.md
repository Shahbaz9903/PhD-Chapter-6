# Chapter 6 registration, Part 0 (DRAFT for the author to confirm and deposit on OSF)

Status: draft of 14 November 2026. Part 0 was planned for 11 November. It must be deposited before
gate 1, 2 or 4 is scored. The pass marks below are proposals made under the author's delegation of
7 November; they become binding only when the author deposits this file.

## 1. Thresholds of the primary analysis
- Materiality floor: a fortnight is material when the comparator's services cut is at least 100 kWh.
- Smallest effect of interest: the larger of 5 % of the comparator's services cut and 10 kWh.
- Volt-minutes below 216 V are taken at the lowest of the nine monitored buses in each minute.

## 2. Tightening
- Level: alpha = 0.05; the conservative arm uses alpha = 0.01, pooled over time of day.
- Lead-time bands: 0 to 1 h, 1 to 4 h, 4 to 24 h, 24 to 48 h.
- Time-of-day blocks: 00:00 to 06:00, 06:00 to 12:00, 12:00 to 18:00, 18:00 to 24:00.
- Quantiles are order statistics on the conservative side; a cell with fewer than 100 residuals takes
  its lead band's value pooled over the time-of-day blocks.
- Caps: the level C4 holds minus 216 V on the lower side; 7.5 V on the upper side.
- Calibration data: Chapter 5 logs of the development fortnight (2 to 15 January 2023) only.

## 3. Gate pass marks
A failed gate is recorded as failed and answered by the response stated here.

| Gate | Check | Data | Pass mark | If it fails |
|---|---|---|---|---|
| 2 | Common random numbers | `ev_uncontrolled_kw` of the Chapter 5 runs of D at 7 MVA, PV x1, seed 42: C1, C4 at 222 V, C4 at 220 V | Identical in every logged minute (largest absolute difference exactly 0) | Pairing claims are weakened in the text; the seed check stays |
| 4 | Battery model | 24-hour open-loop energy of each battery, predicted from its logged power with one efficiency, against its logged state of charge, over the 14 days of the C4 run of D at 222 V | 95th percentile of the absolute error at most 2 % of capacity for every battery | Efficiency and idle-loss terms are refitted once on D; if the mark is still missed the gate is recorded as failed and the corridor half-width is increased by the 95th-percentile error |
| 1a | Reconstruction of the no-action voltage | Reconstructed no-action voltage of the C4 run of D at 222 V against the paired C1 run, minute by minute, each bus | Median absolute error at most 0.5 V and 95th percentile at most 1.5 V at every bus | Regime-specific matrices are fitted on D; if still missed, the gate is failed and claims about the network rows are narrowed |
| 1b | Forecast error small enough to plan with | Lower back-off at alpha = 0.05 from D | At most 2.0 V in the 0 to 1 h band and at most 5.0 V in the 4 to 24 h band, in at least three of the four time-of-day blocks | The planner runs with the larger back-offs as calibrated; the mechanism arm beta = 0 becomes mandatory in every evaluation fortnight |

Gate 4 also outputs the corridor half-width (95th percentile over rolling 4-hour windows of the battery
energy C4 moved beyond its TOU schedule in the Chapter 5 runs of D); it has no pass mark.

## 4. What Part 0 does not fix
Everything else is fixed in Part 1: questions, scoring and claim rules, fortnights, arms, target grid,
candidate settings, selection rule, perturbations, forecast ladder, envelope parameters, the remaining
gate pass marks, the run list and the fingerprints of the scoring code.

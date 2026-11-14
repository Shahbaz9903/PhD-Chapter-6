# Chapter 6 registration, Part 0

Study: two-layer grid-to-building voltage control on a campus feeder (thesis Chapter 6), release CH6-R1.
Author: Muhammad Shahbaz Aziz, University of Wollongong. Confirmed by the author on 15 November 2026.
This file is deposited before gate 1, 2 or 4 is scored. No gate had been scored when it was confirmed.
Scoring code at the time of deposit: CH6-R1.dev2 (ch6_kpi.py, ch6_rules.py, ch6_tighten.py); the
release's manifest SHA-256 is printed by ch6_guard.py and stated beside this file on OSF.

## 1. Thresholds of the primary analysis
- Materiality floor: a fortnight is material when the comparator's services cut is at least 100 kWh.
- Smallest effect of interest: the larger of 5 % of the comparator's services cut and 10 kWh.
- A fortnight in which the comparator cuts under 100 kWh still counts against the planner when the planner
  cuts 100 kWh or more there and exceeds the comparator by more than the smallest effect.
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

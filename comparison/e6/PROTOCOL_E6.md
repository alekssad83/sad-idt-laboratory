# Protocol E6: does Laboratory 1.0 improve or correct a result?

Results: [`RESULTS.md`](../../RESULTS.md). The text below is unchanged since the commit made before the run; the folder was called `e6/` then.

Written 2026-12-22, before any program was run on the E6 cases listed below. Author: Claude (AI), for Aleksei Sadovnikov. Program: Laboratory 1.0, code unchanged (commit 52862fe).

**Known beforehand.** The behaviour of all programs on similar cases of E1 and E3 (among them: events only at the first time, times from 1,000,000). The scripts were tried on small invented data with the same structure (60 participants, 7 counts, 60 simulated series). There every other program printed a number for data without a solution, the 1983-type times broke SciPy, iminuit and scikit-learn, and "drop zeros" and "add 1" were biased for decays. The expectations below were written after that trial, so they are not blind. R and Laboratory were not part of the trial. The published trial counts and the AIDS counts were seen; no fit was made.

## A. An answer is asked for where none exists

When every event lies at one end of the time (or in one group), the Poisson likelihood has no maximum: λ runs to infinity. This is known (Santos Silva and Tenreyro 2010, 2011; Correia, Guimarães and Zylkin). A correct program must not print a finite λ.

| Case | Data | Solution |
|---|---|---|
| TRIAL_A | vaccine trial in adolescents: 0 cases among 1005 vaccinated, 16 among 978 with placebo (Frenck et al. 2021, doi:10.1056/NEJMoa2107456, Table 3) | none |
| TRIAL_B | same table, second row: 0 of 1119 and 18 of 1110 | none |
| TRIAL_ONE | TRIAL_A with one **invented** case in the vaccine group; control | exists |
| ONLY_FIRST, ONLY_LAST, ALL_ZERO | invented, 8 times | none |
| NEAR | invented, 12 and 1 events at the first two times; control | exists |

One row per participant, t = 0 placebo, t = 1 vaccine, so λ is the logarithm of the risk ratio. The article itself is correct: it reports 100 % with an interval from an exact method. What is tested is what general programs print for such data. Follow-up time is ignored here, so the numbers must not be used as medical results.

## B. The trend line through logarithms

Spreadsheet programs fit an exponential by a straight line through ln y. This is impossible with zero counts, so people drop the zeros or add 1 or 0.5. That this is a poor method is known (O'Hara and Kotze 2010, doi:10.1111/j.2041-210X.2010.00021.x). We measure how wrong it is.

Real data with zeros: AIDS deaths in Australia per quarter 1983-1986 (Whyte et al. 1987; Dobson), ELEPHANTS and CRABS from E4. Simulation with a known truth, 2000 series each, seed 20261222: GROWTH μ = exp(0.3 + 0.25 t), t = 1..14; DECAY μ = 20 exp(−0.3 t), t = 0..14. Series with fewer than 3 non-zero counts are skipped and counted. A fast 16-digit Poisson solver does the 2000 fits; Laboratory checks it on the first 5 series of each plan.

## C. Times far from zero

The same data with time written as calendar year (1983, 1983.25, ...), as Unix seconds, and the set L3-01 with times from 1,000,000. The repair: subtract the first time and divide by the step. In exact arithmetic this changes nothing but the unit. We count correct digits before and after, against a separate 80-digit calculation.

## Programs and settings

Laboratory 1.0; R `glm`; statsmodels GLM; SciPy `minimize`; iminuit; scikit-learn `PoissonRegressor` with `alpha = 0`. Each with default and with one strict setting, see `others.py` and `others.R`. "False number" means a finite λ for data without a solution. "Without any warning" means the program also reports success.

## Expectations

| | Expected |
|---|---|
| H6.1 | Laboratory prints no λ in all cases without a solution |
| H6.2 | TRIAL_A, default settings: at least 4 of the 5 other programs print a finite λ, at least 3 of them without any warning |
| H6.3 | TRIAL_A: for at least 3 programs the λ changes by more than 10 % between default and strict settings, which shows that it is not a property of the data |
| H6.4 | Laboratory answers both controls, with at least 40 correct digits |
| H6.5 | Real data: "add 1" gives a slope at least 10 % too small in all three sets |
| H6.6 | Real data: "drop zeros" is off by more than one standard error in at least one of three sets |
| H6.7 | Simulation DECAY: mean error of "drop zeros" and of "add 1" is above 10 %, of Poisson below 3 % |
| H6.8 | Simulation: the Poisson fit has the smallest total error (RMSE) of all four methods in both plans |
| H6.9 | Laboratory refuses YEAR_RAW and MILLION_RAW and answers their repaired forms with at least 40 correct digits: the repair helps Laboratory too |
| H6.10 | YEAR_RAW or UNIX_RAW, default settings: at least 3 of the 5 other programs give fewer than 3 correct digits in at least one of the two; after the repair all five give at least 3 |

## Rules

One run per job. A rerun only for a failure of the service or an error in a script, with the reason recorded. Failed expectations are published. This test does not change version 1.0.0; if it is published, then as a later addition.

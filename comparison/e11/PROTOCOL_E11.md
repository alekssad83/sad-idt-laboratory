# Protocol E11: Laboratory 1.0 and detectseparation 0.5.0 on the same data

Author: Claude (AI), for Aleksei Sadovnikov. The expectations below were written on 2026-12-23 after reading the source code of `detectseparation` (commit 9c17428, version 0.5.0) and before running it even once.

## What is compared

`detectseparation` (Kosmidis, Schumacher, Schwendinger; GPL-3) answers whether a regression has finite estimates. It does not calculate them. Laboratory 1.0 calculates one model, y ~ Poisson(A exp(-lambda t)), or refuses. So the fair opponent is the **pair**: `detectseparation` for the question "does a finite answer exist?", then R `glm` for the number. Both sides get the same tables. Nothing of the package's code is copied.

Laboratory's answer to the yes/no question: `ORDINARY_PASS` means "exists"; after a refusal, the state of its first core as shown by `tools/explain_refusal.py` is used (`NO_FINITE_MLE`: "does not exist"; `OK`: "exists, number refused"; anything else: "no answer").

The truth comes from neither program: the exact rule (a finite estimate exists if and only if the events do not all lie at the first or all at the last time) in fractions, and lambda from a separate calculation with 60 digits.

## Data

Seed 20261223. Eight families of 24 tables, 12 with and 12 without a finite estimate, 4 to 14 points, step 1:

| Family | Times |
|---|---|
| small | 0, 1, 2, ... |
| edge | as small; with an estimate: all events but one at the first time; without: a large count at the first time |
| bigcounts | as small; counts up to 1e15 |
| microstep | 0, 0.000001, 0.000002, ... |
| year | calendar years, start 1990 to 2015 |
| mjd | Modified Julian Date, start 60000 to 61000 |
| jd | Julian Day, start 2460000 to 2461000 |
| unix | seconds since 1970, start about 1.76e9 |

The last four are run a second time after the first time was subtracted (`*_shifted`). This does not change lambda or the existence of the estimate.

In addition: 9 unusable inputs, and 5 regressions with several factors for `detectseparation` alone, because Laboratory has no such model.

## Expectations

`detectseparation` divides each column by its largest absolute entry and then compares the sum of the margins with 1e-4; it also treats a column as redundant when a relative tolerance of 1e-7 is not reached. With an intercept in the model the answer must not depend on the zero of the time scale, but this test does. For events at the first time only, the sum is S = sum(t_i - t_1) / max(t).

| | Expected |
|---|---|
| H11.1 | small, edge, bigcounts, microstep, year: `detectseparation` is right for all 120 tables |
| H11.2 | mjd without estimate: `detectseparation` wrongly says "exists" exactly where S <= 1e-4 (tables of 4 points) |
| H11.3 | jd without estimate: it wrongly says "exists" for all 12 |
| H11.4 | unix without estimate: it wrongly says "exists" for all 12, and marks the time column as redundant |
| H11.5 | After subtracting the first time it is right for all 96 |
| H11.6 | Laboratory gives no wrong yes/no answer and recognizes every table without an estimate |
| H11.7 | **Weakness of Laboratory:** for mjd, jd and unix it refuses the number for all 36 tables with an estimate |
| H11.8 | After subtracting the first time Laboratory passes all 48 tables with an estimate, each with at least 40 correct digits of lambda |
| H11.9 | The pair on small tables with an estimate: median below 13 correct digits with default settings, at least 14 with strict settings |
| H11.10 | Unusable inputs: Laboratory gives no number; the pair gives a number for at least one |
| H11.11 | Several factors: `detectseparation` is right in 5 of 5; Laboratory cannot do this at all |
| H11.12 | The pair is faster than Laboratory |

All results are published, including those that speak against Laboratory. If H11.3 or H11.4 holds, the authors of the package are informed first, with a short example, before any wider mention. One run; a rerun only for a failure of the service or an error in a script, with the reason recorded.

## Added after a rehearsal, before the official run

Everything above this line is unchanged (SHA-256 of that text: `9c5fbd3acf38b8134477ddce25fae759fb4c63889db8769f0edb8c947120791d`).

1. On 2026-12-23 the scripts were rehearsed with seed 20261223 on Linux with R 4.5.3, `detectseparation` built from commit 9c17428, and Laboratory on a simulated Mac. Result: 11 of 12 expectations held. **H11.9 failed:** the default settings of `glm` gave a median of 14.7 correct digits, not below 13. The expectation stays as written.
2. In the rehearsal the package gave 27 wrong answers in 288 tables, exactly the tables with S <= 1e-4, with each of its three methods. `glm` warned in all 27 cases that it had not converged.
3. **The official run uses seed 20270101**, so its tables are new. Nothing else is changed.
4. `e11/example.R` was added: one table of five points (and one logistic example) with only the start of the time scale changed, and the same table with a smaller tolerance. It is an illustration without an expectation.

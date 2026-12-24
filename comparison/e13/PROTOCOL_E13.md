# Protocol E13: two proposed changes to detectseparation

Author: Claude (AI), for Aleksei Sadovnikov. Written 2026-12-24.

In [issue 30](https://github.com/ikosmidis/detectseparation/issues/30) the author of `detectseparation` asks whether a tolerance of 1e-6 or smaller removes the wrong results, and considers a warning for numerically collinear columns. E13 calculates both on tables wider than those of E11: Poisson, binomial and a model with a second factor, 4 to 40 points, uneven steps, nine origins of time. 1080 tables, six tolerances, version 0.5.0 unchanged. The truth follows from exact rules on the integer times.

The script was first run with seed 1 on 2026-12-24 (R 4.5.3, Linux). The expectations come from that run; the official run uses seed 2, so its tables are new.

| | Expected |
|---|---|
| H13.1 | Tolerance 1e-6: no separation missed at origins up to 1e7 |
| H13.2 | Tolerances below 1e-6 do not reduce the number of misses any further |
| H13.3 | At origin 1.76e9 every separated table is missed at every tolerance |
| H13.4 | No false alarm at any tolerance |
| H13.5 | With tolerance 1e-6, a warning below the relative size 1e-7, the limit the package already uses in its rank check, covers every remaining miss |
| H13.6 | With the present tolerance 1e-4 the same warning does not cover every miss |

All results are published. One run; a rerun only for a failure of the service or an error in a script.

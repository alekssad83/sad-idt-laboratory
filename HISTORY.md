# Dates of the first comparisons

These dates say when the work was done. They are not a claim of scientific priority: that a Poisson regression may have no finite maximum-likelihood estimate was described long before, for example by [Santos Silva and Tenreyro (2010)](https://doi.org/10.1016/j.econlet.2010.02.020).

| UTC time | Event | Commit in the private working repository |
|---|---|---|
| 2026-12-02 07:34:31 | First trial run of the other programs (R, statsmodels, iminuit, SciPy, mpmath) | `f2ee0fe9697541a40f7102efb211af60e2ed3da2` |
| 2026-12-02 08:00:15 | Plan of E1-E3 and its data stored before the comparison was run | `ad197245ca9e503479c0b27507274d4752f9e791` |
| 2026-12-02 08:16:19 | E1-E3 comparison of the other programs started | `0cabb20081113a4a1a8355a70ca7fd175e04fe75` |
| 2026-12-23 | This repository made public | `ee9d894439115666e7542523fca92f439103208a` (this repository) |

The times of 2 December are the start times GitHub recorded for the workflow runs, not times set by the author.

Case E3-08 of that plan (all events at the first moment, zeros afterwards) already carried the expectation, in Russian, that no finite estimate exists and that the Laboratory must not report a pass.

## What a reader can check

The plan and the case list were published here unchanged. Their SHA-256 values:

- [`comparison/PROTOCOL_E1_E3_v0_1.txt`](comparison/PROTOCOL_E1_E3_v0_1.txt): `9c59af113d135e628247e549ccdb6641938693bc5923c721555b81271191fbc5`
- [`comparison/e3/v0.1/E3_CASES.tsv`](comparison/e3/v0.1/E3_CASES.tsv): `3eee5935256dff1b0acd1535861f2c4d235e3a41930039f195c55e93e2840654`

## What a reader cannot check yet

- The working repository is private, so the three December entries rest on the author's statement. The run records, logs and full history are kept in an archive with SHA-256 `993fa265c701518714e5771954f016cfe98e97a86bd1b2e51fbaa3511ba88af6`.
- Those runs contained the other programs only. The Laboratory itself was run on the author's Mac; GitHub does not confirm the date of that run.

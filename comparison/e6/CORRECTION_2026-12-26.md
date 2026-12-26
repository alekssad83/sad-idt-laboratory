# Correction to PROTOCOL_E6.md, 2026-12-26

The protocol was written before the run and is left unchanged. One sentence in it is wrong:

> One row per participant, t = 0 placebo, t = 1 vaccine, so λ is the logarithm of the risk ratio.

With μ(t) = A·exp(−λt) the risk ratio is μ(1)/μ(0) = exp(−λ), so **λ is minus the logarithm of the risk ratio**. For the control TRIAL_ONE, risk ratio (1/1005)/(16/978), this gives λ = +2.7998, the value in the results. The scripts and all numbers used the right sign; only the sentence was wrong. 

A second sentence is unclear. "λ runs to infinity" in section A means plus infinity when all events lie at the first time (ONLY_FIRST, TRIAL_A, TRIAL_B) and minus infinity when they all lie at the last time (ONLY_LAST).

Both were found by the check of 26 December 2026, see `RELEASE_CHECK.md`.

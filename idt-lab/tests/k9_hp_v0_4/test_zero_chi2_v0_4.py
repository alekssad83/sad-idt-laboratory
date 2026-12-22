#!/usr/bin/env python3
"""Engineering tests for the bounded K9 v0.4 exact-zero proof."""

from fractions import Fraction
import itertools
import unittest

from zero_chi2_v0_4 import (
    PROVEN_NONZERO,
    PROVEN_ZERO,
    UNRESOLVED,
    ResourceLimits,
    prove_exact_zero,
)


class ZeroChi2ProofTests(unittest.TestCase):
    def assert_status(self, times, counts, expected):
        result = prove_exact_zero([Fraction(value) for value in times], counts)
        self.assertEqual(result.status, expected, result.as_dict())

    def test_required_exact_decay(self):
        self.assert_status([0, 1, 2, 3], [8, 4, 2, 1], PROVEN_ZERO)

    def test_required_broken_decay(self):
        self.assert_status([0, 1, 2, 3], [8, 4, 2, 2], PROVEN_NONZERO)

    def test_required_fractional_times(self):
        self.assert_status([0, Fraction(1, 2), Fraction(3, 2)], [16, 8, 2], PROVEN_ZERO)

    def test_required_repeated_times_equal(self):
        self.assert_status([0, 0, 1, 2], [8, 8, 4, 2], PROVEN_ZERO)

    def test_required_repeated_times_unequal(self):
        self.assert_status([0, 0, 1, 2], [8, 9, 4, 2], PROVEN_NONZERO)

    def test_required_exact_growth(self):
        self.assert_status([0, 1, 2], [1, 2, 4], PROVEN_ZERO)

    def test_unsorted_input_and_positive_offsets(self):
        self.assert_status([2, 0, 1], [2, 8, 4], PROVEN_ZERO)

    def test_nonpositive_count_is_proven_nonzero(self):
        self.assert_status([0, 1, 2], [4, 0, 1], PROVEN_NONZERO)

    def test_large_exponent_is_rejected_by_exact_size_bound(self):
        result = prove_exact_zero(
            [Fraction(0), Fraction(1), Fraction(10**30)],
            [2, 4, 3],
        )
        self.assertEqual(result.status, PROVEN_NONZERO, result.as_dict())

    def test_operation_limit_returns_unresolved(self):
        limits = ResourceLimits(max_operations=1)
        result = prove_exact_zero([Fraction(0), Fraction(1), Fraction(2)], [8, 4, 2], limits)
        self.assertEqual(result.status, UNRESOLVED)

    def test_input_bit_limit_returns_unresolved(self):
        limits = ResourceLimits(max_input_bits=8)
        result = prove_exact_zero([Fraction(0), Fraction(1)], [1, 1 << 20], limits)
        self.assertEqual(result.status, UNRESOLVED)

    def test_small_cases_match_direct_exact_equation(self):
        times = [Fraction(0), Fraction(1), Fraction(2)]
        for counts in itertools.product(range(1, 7), repeat=3):
            direct = Fraction(counts[1], counts[0]) ** 2 == Fraction(counts[2], counts[0])
            result = prove_exact_zero(times, counts)
            expected = PROVEN_ZERO if direct else PROVEN_NONZERO
            self.assertEqual(result.status, expected, (counts, result.as_dict()))


if __name__ == "__main__":
    unittest.main(verbosity=2)

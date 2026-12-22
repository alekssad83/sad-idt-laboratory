#!/usr/bin/env python3
"""Engineering tests for the shared K9 v0.4 input adapter."""

from fractions import Fraction
import unittest

from input_adapter_v0_4 import InputContractError, normalize_case, parse_case


def case(times, counts):
    return {"case_id": "C", "metadata": {"t_unit": "s"}, "t": times, "y": counts}


class InputAdapterTests(unittest.TestCase):
    def test_base_contract(self):
        parsed = parse_case(case(["0", "0.5", "1.5"], [16, 8, 2]))
        self.assertEqual(parsed.exact_times, (Fraction(0), Fraction(1, 2), Fraction(3, 2)))

    def test_exact_shift_precedes_binary64_conversion(self):
        parsed = parse_case(
            case(["10000000000000000", "10000000000000001", "10000000000000002"], [1, 2, 4])
        )
        self.assertEqual(parsed.binary64_shifted_times(), (0.0, 1.0, 2.0))

    def test_repeated_exact_times_remain_repeated(self):
        parsed = parse_case(case(["1.0", "1.00", "2"], [3, 3, 2]))
        self.assertEqual(parsed.binary64_shifted_times(), (0.0, 0.0, 1.0))

    def test_real_wrapper(self):
        raw = {
            "schema": "idt-k9-v0.3-real-input-1",
            "case_id": "REAL",
            "source": {"sha256": "abc", "path": "/source"},
            "mapping": {"t": "time", "y": "count"},
            "input": {
                "t_unit": "day",
                "y_unit": "count",
                "t_decimal_strings": ["0", "1", "2"],
                "y_nonnegative_integers": [3, 2, 1],
            },
        }
        normalized = normalize_case(raw)
        self.assertEqual(parse_case(normalized).case_id, "REAL")

    def test_forbidden_reference_field(self):
        raw = case(["0", "1", "2"], [3, 2, 1])
        raw["metadata"]["reference_lambda"] = "1"
        with self.assertRaisesRegex(InputContractError, "FORBIDDEN_REFERENCE_FIELD"):
            parse_case(raw)

    def test_invalid_count(self):
        with self.assertRaisesRegex(InputContractError, "COUNT_INVALID"):
            parse_case(case(["0", "1", "2"], [3, 2.0, 1]))


if __name__ == "__main__":
    unittest.main(verbosity=2)

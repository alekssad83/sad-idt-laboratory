#!/usr/bin/env python3
"""Focused engineering regression tests for HP v0.4."""

from decimal import Decimal
import ast
from pathlib import Path
import unittest
from unittest.mock import patch

import hp_v0_4 as hp
from zero_chi2_v0_4 import ProofResult, UNRESOLVED


def case(times, counts, case_id="C"):
    return {"case_id": case_id, "metadata": {"t_unit": "s"}, "t": times, "y": counts}


class HPV04Tests(unittest.TestCase):
    def primary(self, value):
        return hp.analyze_case(value)["primary_50"]

    def test_exact_decay_uses_shared_proof(self):
        result = self.primary(case(["0", "1", "2", "3"], [8, 4, 2, 1]))
        self.assertEqual(result["status"], "ZERO_CHI2")
        self.assertEqual(result["diagnostics"]["zero_chi2_proof"]["status"], "PROVEN_ZERO")
        self.assertEqual(Decimal(result["full_decimal"]["chi2"]), 0)

    def test_growth_status_precedes_exact_zero(self):
        result = self.primary(case(["0", "1", "2"], [1, 2, 4]))
        self.assertEqual(result["status"], "OUT_OF_DECAY_DOMAIN")
        self.assertEqual(result["diagnostics"]["mathematical_zero_status"], "PROVEN_ZERO")
        self.assertEqual(Decimal(result["full_decimal"]["lambda"]), 0)
        self.assertLess(abs(Decimal(result["full_decimal"]["chi2"]) - 2), Decimal("1e-48"))
        self.assertLess(abs(Decimal(result["full_decimal"]["chi2_per_dof"]) - 2), Decimal("1e-48"))

    def test_required_status_precedence(self):
        self.assertEqual(self.primary(case(["0", "1"], [2, 1]))["status"], "INVALID_DOF")
        self.assertEqual(self.primary(case(["0", "1", "2"], [0, 0, 0]))["status"], "NONIDENTIFIABLE_ALL_ZERO")
        self.assertEqual(self.primary(case(["1", "1", "1"], [3, 2, 1]))["status"], "NONIDENTIFIABLE_TIME")

    def test_nonzero_fit_remains_available(self):
        result = self.primary(case(["0", "1", "2", "3"], [10, 7, 5, 4]))
        self.assertEqual(result["status"], "OK")
        self.assertGreater(Decimal(result["full_decimal"]["chi2"]), 0)

    def test_unresolved_exact_zero_check_is_not_zero_unresolved(self):
        unresolved = ProofResult(UNRESOLVED, "TEST_LIMIT", 0, ())
        with patch.object(hp, "prove_exact_zero", return_value=unresolved):
            result = self.primary(case(["0", "1", "2", "3"], [10, 7, 5, 4]))
        self.assertEqual(result["status"], "OK", result)
        self.assertEqual(result["diagnostics"]["mathematical_zero_status"], UNRESOLVED)
        self.assertIs(result["diagnostics"]["exact_zero_check_complete"], False)

    def test_no_r2_dependency(self):
        tree = ast.parse(Path(hp.__file__).read_text(encoding="utf-8"))
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module)
        self.assertFalse(any(name.lower().startswith("r2") for name in imports))

    def test_never_certified(self):
        result = hp.analyze_case(case(["0", "1", "2", "3"], [10, 7, 5, 4]))
        self.assertEqual(result["certification"], "NOT_CERTIFIED")


if __name__ == "__main__":
    unittest.main(verbosity=2)

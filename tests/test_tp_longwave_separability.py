from __future__ import annotations

import unittest

from viat.tp_longwave_separability import (
    _decision,
    candidate_descriptors,
)


class TpLongwaveSeparabilityTest(unittest.TestCase):
    def test_candidate_descriptors_are_in_visual_range(self):
        descriptors = candidate_descriptors()
        self.assertTrue(len(descriptors["index"]) > 100)
        self.assertTrue((descriptors["index"] >= 0).all())
        self.assertTrue((descriptors["index"] < 310).all())
        self.assertEqual(
            len(descriptors["index"]),
            len(set(descriptors["index"].tolist())),
        )

    def test_decision_present(self):
        top = {"pearson": 0.35, "ci_low": 0.05, "ci_high": 0.20}
        summary = {
            "family_wise_permutation_p": 0.01,
            "top_descriptor": top,
        }
        self.assertEqual(
            _decision(summary), "LONGWAVE_VISUAL_SIGNAL_PRESENT")

    def test_decision_weak(self):
        top = {"pearson": 0.05, "ci_low": -0.10, "ci_high": 0.10}
        summary = {
            "family_wise_permutation_p": 0.25,
            "top_descriptor": top,
        }
        self.assertEqual(
            _decision(summary), "LONGWAVE_VISUAL_SIGNAL_WEAK")


if __name__ == "__main__":
    unittest.main()

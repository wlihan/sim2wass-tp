from __future__ import annotations

import unittest

from viat.tp_context_audit import is_main_run
from viat.tp_version_replay import _params_match


class TpVersionReplayTest(unittest.TestCase):
    def test_replay_params_ignore_output_identity_only(self):
        source = {
            "SIM2WASS_RUNNAME": "old",
            "SIM2WASS_GROUP_ID": "old-group",
            "SIM2WASS_TP": "6",
            "SIM2WASS_SEED": "741",
        }
        replay = {
            "SIM2WASS_RUNNAME": "new",
            "SIM2WASS_GROUP_ID": "new-group",
            "SIM2WASS_TP": "6",
            "SIM2WASS_SEED": "741",
        }
        exact, mismatches = _params_match(source, replay)
        self.assertTrue(exact)
        self.assertEqual(mismatches, [])

    def test_replay_params_catch_scientific_change(self):
        source = {"SIM2WASS_TP": "6", "SIM2WASS_SEED": "741"}
        replay = {"SIM2WASS_TP": "7", "SIM2WASS_SEED": "741"}
        exact, mismatches = _params_match(source, replay)
        self.assertFalse(exact)
        self.assertEqual(mismatches, ["SIM2WASS_TP"])

    def test_replay_names_never_enter_main_run_whitelist(self):
        self.assertFalse(
            is_main_run("tpreplay_short3_low_20261118_150000"))


if __name__ == "__main__":
    unittest.main()

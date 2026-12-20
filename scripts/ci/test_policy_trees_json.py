"""The verifier's trusted build list (evaluation/policy-trees.json `forshor_build`). Editing it is a pin-move-coupled change: the file is a
Lean-cache-key input (both caches) and a verification-identity input (every verified head re-verifies), so it moves with a verifier pin move."""
from pathlib import Path
import re
import unittest

from policy_environment import configuration

ROOT = Path(__file__).resolve().parents[2]


class ForShorBuildListTests(unittest.TestCase):
    def test_the_tree_route_closure_and_the_core_executables_are_warmed_with_the_band_and_ptp_closures(self):
        build = configuration(ROOT)["forshor_build"]
        for target in ("PolicySubmission", "PTPPolicySubmission", "forshor_policy_submission", "forshor_ptp_policy_submission",
                       "forshor_policy_submission_core", "TreePolicySubmission", "forshor_tree_policy_submission",
                       "forshor_tree_policy_submission_core", "WindowedPolicySubmission", "forshor_windowed_policy_submission"):
            self.assertEqual(build.count(target), 1, target)
        self.assertEqual(len(set(build)), len(build))
        self.assertTrue(all(re.fullmatch(r"[A-Za-z0-9_.]+", target) for target in build))


if __name__ == "__main__":
    unittest.main()

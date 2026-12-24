"""rust_preflight: a publisher refusal at POST /v2/check ends the publication before the archive write; anything else defers."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rust_preflight  # noqa: E402
from publish import PublisherRejected, RetryPublication  # noqa: E402

META = {"githubLogin": "someone", "pullRequest": 7, "headSha": "a" * 40, "runId": "11"}


class Preflight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.archive = root / "archive"
        (self.archive / "leaderboard").mkdir(parents=True)
        (self.archive / "leaderboard/results.json").write_text(json.dumps({"policies": [{"policy_id": "b" * 40}]}))
        (self.archive / "leaderboard/policy-submissions.json").write_text(
            json.dumps({"schema": "forshor.policy-archive/v1", "policies": [{"policy_id": "c" * 40}]}))
        subprocess.run(["git", "init", "-q"], cwd=self.archive, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "x", "--allow-empty"], cwd=self.archive, check=True)
        self.verification = root / "verification.json"
        self.verification.write_text(json.dumps({"canonicalSubmission": {"board": "compose"}}))

    def tearDown(self):
        self.tmp.cleanup()

    def run_with(self, effect):
        with mock.patch("intake_rust.publish_from", side_effect=effect) as publish_from:
            reason = rust_preflight.preflight(META, "http://publisher", "t", verification=self.verification,
                                              archive=self.archive, binary=Path("/bin/true"))
        return reason, publish_from

    def test_refusal_is_returned(self):
        reason, _ = self.run_with(PublisherRejected(400, "The PhaseProduct-board entry ... (R:pp-input-policy)"))
        self.assertIn("R:pp-input-policy", reason)

    def test_missing_route_transport_and_verdicts_defer(self):
        for effect in (PublisherRejected(404), RetryPublication("conflict"), ValueError("cold re-verify Q mismatch")):
            self.assertIsNone(self.run_with(effect)[0])

    def test_check_never_touches_the_real_archive_and_lists_the_submission(self):
        seen = {}

        def fake(**kw):
            seen["checkout"] = kw["archive_checkout"]
            seen["view"] = kw["refresh_archive_fn"]()
            self.assertTrue(kw["local_archive_only"])
            return {}
        before = subprocess.check_output(["git", "status", "--porcelain"], cwd=self.archive, text=True)
        reason, _ = self.run_with(fake)
        self.assertIsNone(reason)
        self.assertNotEqual(seen["checkout"].resolve(), self.archive.resolve())
        self.assertEqual(seen["view"][0], sorted({"a" * 40, "b" * 40, "c" * 40}))
        self.assertEqual(subprocess.check_output(["git", "status", "--porcelain"], cwd=self.archive, text=True), before)

    def test_experiment_is_refused_by_name_without_pricing(self):
        self.verification.write_text(json.dumps({"canonicalSubmission": {"board": "full", "experiment": True}}))
        reason, publish_from = self.run_with(AssertionError("must not price"))
        self.assertTrue(reason.startswith("experiment_not_publishable: "))
        publish_from.assert_not_called()


if __name__ == "__main__":
    unittest.main()

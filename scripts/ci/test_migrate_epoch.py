"""The operator epoch-migration request: built from the pin on this checkout, dry by default, refusals reported as failures."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import migrate_epoch  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


class MigrationRequest(unittest.TestCase):
    def test_the_request_carries_the_pinned_model_and_both_epochs(self):
        body = migrate_epoch.build_request(dry_run=True)
        self.assertEqual(body["schema"], "forshor.migrate-epoch/v2")
        self.assertEqual(body["expectedLegacyEpoch"], "ab1f8887b1b50e56")
        self.assertEqual(body["model"]["legacyEpoch"], "ab1f8887b1b50e56")
        pin = json.loads((REPO / "evaluation/rust_v2/forshor-rust.pin.json").read_text())
        self.assertEqual(body["model"]["forshorRust"]["commit"], pin["commit"])
        self.assertEqual(body["model"]["forshorRust"]["version"], pin["version"])
        self.assertEqual(body["expectedTargetEpoch"], migrate_epoch.epoch_rust.epoch_of(body["model"]))
        self.assertRegex(body["expectedTargetEpoch"], r"^[0-9a-f]{16}$")
        self.assertIs(body["dryRun"], True)
        self.assertIs(migrate_epoch.build_request(dry_run=False)["dryRun"], False)

    def run_main(self, argv, status, result):
        sent = []
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"PUBLISHER_URL": "https://publisher/", "PUBLISHER_TOKEN": "t",
                                                                          "GITHUB_STEP_SUMMARY": str(Path(d) / "summary.md")}):
            cwd = os.getcwd()
            os.chdir(d)
            try:
                with patch.object(migrate_epoch, "post", side_effect=lambda url, token, body: (sent.append(body), (status, result))[1]):
                    code = migrate_epoch.main(argv)
                return code, sent, (Path(d) / "summary.md").read_text(), json.loads((Path(d) / "migration-result.json").read_text())
            finally:
                os.chdir(cwd)

    def test_default_is_a_dry_run_and_the_parity_table_reaches_the_summary(self):
        result = {"dryRun": True, "migrated": False, "generation": "5", "uploadedPaths": [], "parity": {
            "legacySnapshotId": "a" * 64, "targetSnapshotId": "b" * 64, "submissionCount": 205, "assetCount": 979,
            "boards": [{"board": "pp", "delta": "1e-2", "rowCount": 133, "maxDeltaQ": 0, "maxRelDeltaT": 0, "rankSwaps": 0}]}}
        code, sent, text, saved = self.run_main([], 200, result)
        self.assertEqual(code, 0)
        self.assertIs(sent[0]["dryRun"], True)
        self.assertIn("Dry run", text)
        self.assertIn("| pp | 1e-2 | 133 | 0 | 0 | 0 |", text)
        self.assertEqual(saved, result)

    def test_real_needs_the_flag_and_a_refusal_fails_the_step(self):
        code, sent, text, _ = self.run_main(["--real"], 400, {"reason": "current live epoch is ea4e888f79dda488, expected ab1f8887b1b50e56"})
        self.assertEqual(code, 1)
        self.assertIs(sent[0]["dryRun"], False)
        self.assertIn("Refused; nothing was changed by this call.", text)
        self.assertIn("current live epoch is", text)


if __name__ == "__main__":
    unittest.main()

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


def released_pin(tmp: Path) -> Path:
    """The checked-in pin with its owner placeholders filled by obviously synthetic values (tests only: the real values
    come from the published release)."""
    pin = json.loads((REPO / "evaluation/rust_v2/forshor-rust.pin.json").read_text())
    pin.pop("ownerPlaceholders", None)
    pin["releaseStatus"] = "synthetic-test-status"
    pin["d1SourcesSha256"] = "d" * 64
    for i, spec in enumerate(pin["targets"].values()):
        spec.pop("sha256Placeholder", None)
        spec["tarballSha256"], spec["binarySha256"] = f"{i}" * 64, f"{i + 5}" * 64
    path = tmp / "forshor-rust.pin.json"
    path.write_text(json.dumps(pin))
    return path


class MigrationRequest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.pin_path = released_pin(Path(self.t.name))
        real = migrate_epoch.build_request
        patcher = patch.object(migrate_epoch, "build_request", lambda dry_run, pin_path=None: real(dry_run, pin_path or self.pin_path))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.t.cleanup)
        self.real_build = real

    def test_the_request_carries_the_pinned_model_and_both_epochs(self):
        body = migrate_epoch.build_request(dry_run=True)
        self.assertEqual(body["schema"], "forshor.migrate-epoch/v2")
        # The live epoch it moves from is the v1.0.1 Rust epoch; every Rust model still names the Lean root it descends from.
        self.assertEqual(body["expectedLegacyEpoch"], "ea4e888f79dda488")
        self.assertEqual(body["model"]["legacyEpoch"], "ab1f8887b1b50e56")
        self.assertNotEqual(body["expectedTargetEpoch"], body["expectedLegacyEpoch"])
        pin = json.loads(self.pin_path.read_text())
        self.assertEqual(body["model"]["forshorRust"]["commit"], pin["commit"])
        self.assertEqual(body["model"]["forshorRust"]["version"], pin["version"])
        self.assertEqual(body["expectedTargetEpoch"], migrate_epoch.epoch_rust.epoch_of(body["model"]))
        self.assertRegex(body["expectedTargetEpoch"], r"^[0-9a-f]{16}$")
        self.assertIs(body["dryRun"], True)
        self.assertIs(migrate_epoch.build_request(dry_run=False)["dryRun"], False)

    def test_the_live_epoch_is_the_epoch_of_the_previous_pin(self):
        # Main's pin before the v1.1.0 move (v1.0.1's epoch, served by the compatible release v1.0.3), frozen as a fixture:
        # its compatible releases do not change the epoch, so the live epoch is the epoch of its model.
        previous = json.loads((REPO / "evaluation/rust_v2/pytests/data/pin-epoch-ea4e888f-v1.0.1-verifier-v1.0.3.json").read_text())
        self.assertEqual(previous["verifier"]["version"], "1.0.3")
        self.assertEqual([s["version"] for s in previous["verifier"]["supersedes"]], ["1.0.2"])
        self.assertEqual(migrate_epoch.epoch_rust.rust_epoch_of(migrate_epoch.epoch_rust.forshor_rust_model(previous)),
                         migrate_epoch.EXPECTED_LIVE_EPOCH)
        self.assertEqual(previous["verifier"]["compatibleWith"], migrate_epoch.EXPECTED_LIVE_EPOCH)

    def test_a_pin_with_owner_placeholders_is_never_sent(self):
        checked_in = REPO / "evaluation/rust_v2/forshor-rust.pin.json"
        if json.loads(checked_in.read_text()).get("ownerPlaceholders"):
            with self.assertRaises(migrate_epoch.PlaceholderPin):
                self.real_build(True, checked_in)
        pin = json.loads(self.pin_path.read_text())
        next(iter(pin["targets"].values()))["sha256Placeholder"] = True
        self.pin_path.write_text(json.dumps(pin))
        with self.assertRaises(migrate_epoch.PlaceholderPin):
            self.real_build(True, self.pin_path)
        # A value still written as a placeholder refuses too, even when no list or flag names it.
        unlisted = json.loads(self.pin_path.read_text())
        next(iter(unlisted["targets"].values())).pop("sha256Placeholder", None)
        unlisted["releaseStatus"] = "OWNER-PLACEHOLDER: unreleased"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "pin.json"
            path.write_text(json.dumps(unlisted))
            with self.assertRaisesRegex(migrate_epoch.PlaceholderPin, "releaseStatus"):
                self.real_build(True, path)
        sent = []
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"PUBLISHER_URL": "https://publisher/", "PUBLISHER_TOKEN": "t",
                                                                          "GITHUB_STEP_SUMMARY": str(Path(d) / "summary.md")}):
            cwd = os.getcwd()
            os.chdir(d)
            try:
                with patch.object(migrate_epoch, "post", side_effect=lambda *a: sent.append(a)):
                    self.assertEqual(migrate_epoch.main([]), 1)
                self.assertEqual(sent, [])
                self.assertIn("Refused before calling the publisher", (Path(d) / "summary.md").read_text())
                self.assertIs(json.loads((Path(d) / "migration-result.json").read_text())["sent"], False)
            finally:
                os.chdir(cwd)

    def run_main(self, argv, status, result, env=None):
        sent = []
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"PUBLISHER_URL": "https://publisher/", "PUBLISHER_TOKEN": "t",
                                                                          "GITHUB_STEP_SUMMARY": str(Path(d) / "summary.md"), **(env or {})}):
            cwd = os.getcwd()
            os.chdir(d)
            try:
                with patch.object(migrate_epoch, "post", side_effect=lambda url, token, body, **kw: (sent.append({k: v for k, v in body.items() if not k.startswith("_")}), (status, result))[1]):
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

    def test_a_repricing_migration_names_the_staged_input_and_the_live_snapshot(self):
        env = {"REPRICE_INPUT_SHA256": "c" * 64, "REPRICE_LEGACY_SNAPSHOT": "d" * 64}
        result = {"dryRun": True, "migrated": False, "uploadedPaths": [], "repricing": {
            "rows": 1280, "submissions": 285, "pricesChanged": 1279, "archivedPrices": 0, "refused": 0, "stranded": 0}}
        code, sent, text, saved = self.run_main([], 200, result, env)
        self.assertEqual(code, 0)
        body = sent[0]
        self.assertEqual(body["schema"], "forshor.reprice-epoch/v2")
        self.assertEqual(body["mode"], "reprice")
        self.assertEqual((body["inputSha256"], body["expectedLegacySnapshot"], body["expectedLegacyEpoch"]), ("c" * 64, "d" * 64, "ea4e888f79dda488"))
        self.assertIs(body["dryRun"], True)
        self.assertNotIn("model", body)   # the publisher's strict re-pricing schema carries no model; the staged input does
        self.assertEqual(body["expectedTargetEpoch"], migrate_epoch.build_request(True)["expectedTargetEpoch"])
        self.assertIn("Re-pricing epoch migration (Dry run)", text)
        self.assertIn("prices changed: 1279", text)
        self.assertEqual(saved, result)
        code, sent, _, _ = self.run_main(["--real"], 200, result, env)
        self.assertIs(sent[0]["dryRun"], False)

    def test_a_repricing_migration_without_both_ids_is_never_sent(self):
        for env in ({"REPRICE_INPUT_SHA256": "c" * 64}, {"REPRICE_LEGACY_SNAPSHOT": "d" * 64}, {"REPRICE_INPUT_SHA256": "C" * 64, "REPRICE_LEGACY_SNAPSHOT": "d" * 64}):
            code, sent, text, saved = self.run_main([], 200, {}, env)
            self.assertEqual((code, sent, saved["sent"]), (1, [], False))
            self.assertIn("not sent", text)


if __name__ == "__main__":
    unittest.main()

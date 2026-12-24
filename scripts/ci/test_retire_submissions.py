"""The operator retirement request: ids and reason checked before any call, every id published, dry by default, refusals fail."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retire_submissions  # noqa: E402

A, B = "a" * 40, "b" * 40
REASON = "fixed error reservations total 5,368,970 ppb, not strictly below delta/2 = 5,000,000 ppb"
RELEASE = {"publisherCommit": "c" * 40}
STATE = {"baseGeneration": "17", "submissionIds": [A, B, "d" * 40]}
RESULT = {"dryRun": True, "retired": False, "generation": "17", "epoch": "e" * 16, "previousSnapshot": "1" * 64, "snapshotId": "2" * 64,
          "updatedAt": "2026-12-24T00:00:00.000Z", "submissionIds": [A], "reason": REASON, "submissions": {"before": 3, "after": 2},
          "removedRows": [{"board": "full", "delta": "1e-2", "rowId": A, "submissionId": A, "name": "x_sub70", "rank": 1, "qubits": 9589,
                           "T": 2.5e11, "score": 2.4e15}],
          "removedByBoard": {"full/1e-2": 1, "pp/1e-2": 0},
          "headlines": [{"board": "full", "before": {"rowId": A, "name": "x_sub70", "score": 2.4e15, "qubits": 9589, "T": 2.5e11},
                         "after": {"rowId": B, "name": "y_sub12", "score": 2.41e15, "qubits": 9590, "T": 2.5e11}}],
          "dependents": [], "retiredSubmissionIds": 1, "completedEvaluations": 5}


class Inputs(unittest.TestCase):
    def test_ids_are_full_hex_listed_once(self):
        self.assertEqual(retire_submissions.parse_ids(f" {A}, {B} ,"), [A, B])
        for bad in ("", " , ", A[:39], A.upper(), f"{A},{A}", ",".join(f"{i:040x}" for i in range(101)), f"{A};{B}"):
            with self.assertRaises(ValueError, msg=bad):
                retire_submissions.parse_ids(bad)

    def test_the_reason_is_one_printable_line(self):
        self.assertEqual(retire_submissions.parse_reason(f"  {REASON} "), REASON)
        for bad in ("", "a\nb", "x" * 301, "tab\there", "\u00e9"):
            with self.assertRaises(ValueError, msg=bad):
                retire_submissions.parse_reason(bad)

    def test_every_id_must_be_published_and_the_request_names_the_deployment_and_generation(self):
        body = retire_submissions.build_request([A], REASON, RELEASE, STATE, dry_run=True)
        self.assertEqual(body, {"schema": "forshor.retire/v2", "publisherCommit": "c" * 40, "baseGeneration": "17", "submissionIds": [A],
                                "reason": REASON, "dryRun": True})
        self.assertIs(retire_submissions.build_request([A], REASON, RELEASE, STATE, dry_run=False)["dryRun"], False)
        with self.assertRaisesRegex(ValueError, "not a currently published submission: " + "f" * 40):
            retire_submissions.build_request([A, "f" * 40], REASON, RELEASE, STATE, dry_run=True)


class Main(unittest.TestCase):
    def run_main(self, argv, retire_status=200, retire_result=RESULT, ids=A, state=STATE):
        sent = []

        def fake_call(url, token, method, path, body=None, timeout=330):
            sent.append((method, path, body))
            if path == "/v2/release":
                return 200, RELEASE
            if path == "/v2/state":
                return 200, state
            return retire_status, retire_result
        env = {"PUBLISHER_URL": "https://publisher/", "PUBLISHER_TOKEN": "t", "RETIRE_SUBMISSIONS": ids, "RETIRE_REASON": REASON}
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {**env, "GITHUB_STEP_SUMMARY": str(Path(d) / "summary.md")}):
            cwd = os.getcwd()
            os.chdir(d)
            try:
                with patch.object(retire_submissions, "call", side_effect=fake_call):
                    code = retire_submissions.main(argv)
                return code, sent, (Path(d) / "summary.md").read_text(), json.loads((Path(d) / "retirement-result.json").read_text())
            finally:
                os.chdir(cwd)

    def test_default_is_a_dry_run_and_the_removed_rows_and_headlines_reach_the_summary(self):
        code, sent, text, saved = self.run_main([])
        self.assertEqual(code, 0)
        self.assertEqual([(m, p) for m, p, _ in sent], [("GET", "/v2/release"), ("GET", "/v2/state"), ("POST", "/v2/retire")])
        self.assertIs(sent[-1][2]["dryRun"], True)
        self.assertIn("Dry run", text)
        self.assertIn("| full/1e-2 | 1 |", text)
        self.assertIn("| x_sub70 (`aaaaaaaaaaaa`) | full/1e-2 | 1 | 9589 |", text)
        self.assertIn("y_sub12 (`bbbbbbbbbbbb`", text)
        self.assertEqual(saved, RESULT)

    def test_real_needs_the_flag_and_a_refusal_with_dependents_fails_the_step(self):
        refused = {"reason": "Remaining entries depend on a retired submission", "dependents": [
            {"submissionId": B, "pullRequestUrl": "https://example/pull/2", "dependsOn": A, "via": "primitiveFrom"}]}
        code, sent, text, _ = self.run_main(["--real"], 400, refused)
        self.assertEqual(code, 1)
        self.assertIs(sent[-1][2]["dryRun"], False)
        self.assertIn("Refused; nothing was changed by this call.", text)
        self.assertIn(f"dependent `{B}`", text)

    def test_an_unpublished_id_is_refused_before_the_retirement_call(self):
        code, sent, text, saved = self.run_main([], ids=f"{A},{'f' * 40}")
        self.assertEqual(code, 1)
        self.assertNotIn("/v2/retire", [p for _, p, _ in sent])
        self.assertIn("not a currently published submission", saved["reason"])
        self.assertIn("Refused", text)

    def test_bad_inputs_stop_before_any_call(self):
        with patch.object(retire_submissions, "call", side_effect=AssertionError("no call")), \
                patch.dict(os.environ, {"PUBLISHER_URL": "u", "PUBLISHER_TOKEN": "t", "RETIRE_SUBMISSIONS": "nope", "RETIRE_REASON": REASON}):
            with self.assertRaises(ValueError):
                retire_submissions.main([])


if __name__ == "__main__":
    unittest.main()

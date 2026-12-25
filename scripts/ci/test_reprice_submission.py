import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reprice_submission as rp  # noqa: E402

HEAD = "a" * 40
OTHER = "b" * 40
RUN, PULL = "51484463340", 438
KEY = hashlib.sha256(f"{HEAD}:{RUN}:{PULL}".encode()).hexdigest()
SOURCE = '{"board": "full"}\n'


def state(**extra):
    base = {"baseGeneration": "7", "submissionIds": [HEAD, OTHER],
            "completedEvaluations": {KEY: {"headSha": HEAD, "runId": RUN}, "f" * 64: {"headSha": OTHER, "runId": "9"}}}
    base.update(extra)
    return base


def archive(root: Path, *, rust=True, source=SOURCE, summary=None, entries=1):
    from archive_policy import DIR, INDEX_PATH
    folder = root / DIR / HEAD
    folder.mkdir(parents=True)
    (folder / "Submission.policy.json").write_text(source, encoding="utf-8")
    (folder / "verification.json").write_text(json.dumps({"createdAt": "2026-12-24T01:40:41Z"}))
    entry = {"policy_id": HEAD, "sha256": hashlib.sha256(SOURCE.encode()).hexdigest(), "sourceFormat": "policy.json",
             "forshorRustVersion": "1.0.1" if rust else None,
             "source": {"pr_number": PULL, "github_login": "someone", "run_id": RUN, "created_at": "2026-12-24T01:40:41Z"}}
    if summary is not None:
        (folder / "summary.tex").write_bytes(summary)
        entry["summarySha256"] = hashlib.sha256(summary).hexdigest()
    (root / INDEX_PATH).parent.mkdir(parents=True, exist_ok=True)
    (root / INDEX_PATH).write_text(json.dumps({"policies": [entry] * entries}))
    (root / "leaderboard").mkdir(exist_ok=True)
    (root / "leaderboard/results.json").write_text(json.dumps({"policies": []}))
    return root


class Inputs(unittest.TestCase):
    def test_the_id_is_one_full_head_commit(self):
        self.assertEqual(rp.parse_id(f" {HEAD} "), HEAD)
        for bad in ("", "abc", HEAD.upper(), f"{HEAD},{OTHER}"):
            with self.assertRaises(rp.RepriceRefused):
                rp.parse_id(bad)

    def test_the_submission_must_be_published_with_exactly_one_finished_evaluation(self):
        self.assertEqual(rp.finished_evaluation(state(), HEAD), (KEY, {"headSha": HEAD, "runId": RUN}))
        with self.assertRaisesRegex(rp.RepriceRefused, "not a currently published"):
            rp.finished_evaluation(state(submissionIds=[OTHER]), HEAD)
        with self.assertRaisesRegex(rp.RepriceRefused, "exactly one"):
            rp.finished_evaluation(state(completedEvaluations={}), HEAD)
        two = state()
        two["completedEvaluations"]["e" * 64] = {"headSha": HEAD, "runId": "2"}
        with self.assertRaisesRegex(rp.RepriceRefused, "exactly one"):
            rp.finished_evaluation(two, HEAD)


class Archive(unittest.TestCase):
    def test_the_archived_source_identity_and_submission_time_are_read_from_the_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = rp.archived(archive(Path(tmp)), HEAD)
        self.assertEqual((record["pull"], record["login"], record["runId"], record["createdAt"]), (PULL, "someone", RUN, "2026-12-24T01:40:41Z"))
        self.assertIsNone(record["summaryFile"])

    def test_an_archive_that_does_not_match_its_index_or_is_not_a_rust_entry_is_refused(self):
        for kwargs, why in (({"source": "changed"}, "source does not match"), ({"rust": False}, "ForShor-Rust"), ({"entries": 2}, "2 entries")):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(rp.RepriceRefused, why):
                rp.archived(archive(Path(tmp), **kwargs), HEAD)
        with tempfile.TemporaryDirectory() as tmp:
            root = archive(Path(tmp), summary=b"\\section{x}")
            (root / "results/policy-submissions" / HEAD / "summary.tex").write_bytes(b"other")
            with self.assertRaisesRegex(rp.RepriceRefused, "summary does not match"):
                rp.archived(root, HEAD)


class Verify(unittest.TestCase):
    def record(self, tmp):
        return {"sourceFile": Path(tmp) / "Submission.policy.json", "login": "someone", "format": "policy.json", "summaryFile": None}

    def test_a_source_todays_verifier_refuses_is_reported_and_goes_no_further(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)

            def refuse(cmd, **_):
                self.assertIn("--verify-only", cmd)
                self.assertNotIn("--legacy-compat", cmd)
                (work / "verify-result.json").write_text(json.dumps({"refused": True, "reason": "error_budget_exceeded: reservations"}))
            with self.assertRaisesRegex(rp.RepriceRefused, "error_budget_exceeded"):
                rp.verify_again(self.record(tmp), Path("/bin/forshor"), work, None, run=refuse)

    def test_a_verified_source_gives_its_new_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)

            def verify(cmd, **_):
                self.assertEqual(cmd[cmd.index("--login") + 1], "someone")
                (work / "verification.json").write_text("{}")
                (work / "verify-result.json").write_text(json.dumps({"verified": True}))
            self.assertEqual(rp.verify_again(self.record(tmp), Path("/bin/forshor"), work, None, run=verify), work / "verification.json")


class Price(unittest.TestCase):
    def test_the_request_is_built_by_the_publication_code_with_the_submissions_own_identity_and_is_never_sent(self):
        seen = {}

        def publish_from(**kw):
            seen.update(kw)
            live = kw["fetch_state"]()
            self.assertNotIn(KEY, live["completedEvaluations"])       # priced as an evaluation not yet done
            self.assertTrue(kw["local_archive_only"])
            kw["send_request"]({"evaluationKey": KEY, "evaluation": {"headSha": HEAD}, "priced": []})
        with tempfile.TemporaryDirectory() as tmp:
            root = archive(Path(tmp) / "a")
            record = rp.archived(root, HEAD)
            live = state()
            got = rp.priced_request(record, live, KEY, HEAD, Path(tmp) / "v.json", Path("/bin/forshor"), root, Path(tmp), None,
                                    publish_from=publish_from)
        self.assertEqual(got["evaluationKey"], KEY)
        self.assertIn(KEY, live["completedEvaluations"])                # the caller's state is untouched
        self.assertEqual((seen["pull"], seen["run_id"], seen["head_sha"], seen["submitted_at"]), (PULL, RUN, HEAD, "2026-12-24T01:40:41Z"))

    def test_an_archive_that_does_not_give_the_ledgers_evaluation_key_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = archive(Path(tmp) / "a")
            record = dict(rp.archived(root, HEAD), runId="1")
            with self.assertRaisesRegex(rp.RepriceRefused, "evaluation key"):
                rp.priced_request(record, state(), KEY, HEAD, Path(tmp), Path("/bin/forshor"), root, Path(tmp), None, publish_from=lambda **_: None)


class Run(unittest.TestCase):
    def caller(self, calls, reply=(200, {"repriced": False})):
        def call(url, token, method, path, body=None):
            calls.append((method, path, body))
            return {"/v2/release": (200, {"publisherCommit": "c" * 40}), "/v2/state": (200, state())}.get(path, reply)
        return call

    def test_the_reprice_is_sent_once_with_the_built_request_and_dry_by_default(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            root = archive(Path(tmp) / "a")
            status, request, _ = rp.run(HEAD, "why", True, url="u", token="t", binary=Path("/bin/forshor"), archive=root, work=Path(tmp),
                                        caller=self.caller(calls), verify=lambda *a: Path(tmp) / "v.json", price=lambda *a: {"built": True})
        self.assertEqual(status, 200)
        self.assertEqual([c[:2] for c in calls], [("GET", "/v2/release"), ("GET", "/v2/state"), ("POST", "/v2/reprice")])
        self.assertEqual(request, {"schema": "forshor.reprice/v2", "publisherCommit": "c" * 40, "baseGeneration": "7", "submissionId": HEAD,
                                   "reason": "why", "dryRun": True, "publish": {"built": True}})

    def test_a_failure_before_the_call_sends_nothing_and_is_reported(self):
        calls = []

        def boom(*_):
            raise RuntimeError("model mismatch")
        with tempfile.TemporaryDirectory() as tmp:
            root = archive(Path(tmp) / "a")
            status, request, result = rp.run(HEAD, "why", False, url="u", token="t", binary=Path("/bin/forshor"), archive=root,
                                             work=Path(tmp), caller=self.caller(calls), verify=boom)
        self.assertEqual((status, request), (400, None))
        self.assertIn("RuntimeError: model mismatch", result["reason"])
        self.assertNotIn("POST", [c[0] for c in calls])

    def test_the_summary_shows_prices_before_and_after_or_the_refusal(self):
        ok = {"repriced": True, "name": "x_sub1", "revision": 2, "previousSnapshot": "p", "snapshotId": "s",
              "before": [{"key": "full/1e-2", "rank": 1, "qubits": 9590, "T": 2.519114e11}],
              "after": [{"key": "full/1e-2", "rank": 2, "qubits": 9590, "T": 2.526334e11}], "headlines": []}
        req = {"reason": "why", "publisherCommit": "c" * 40, "baseGeneration": "7"}
        text = rp.summary(200, req, ok, False, HEAD)
        self.assertIn("| full/1e-2 | 1 | 9590 | 2.519114e+11 | 2 | 9590 | 2.526334e+11 |", text)
        self.assertIn("Real run", text)
        self.assertIn("nothing was changed", rp.summary(400, None, {"reason": "no"}, True, HEAD))


if __name__ == "__main__":
    unittest.main()

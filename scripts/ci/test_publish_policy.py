import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import publish_policy
import publish


class PolicyPublisherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous = Path.cwd()
        os.chdir(self.temp.name)
        self.metadata = {'kind': 'policy', 'repository': 'zapatacomputing/forshor-submissions', 'headSha': 'a' * 40,
                         'githubLogin': 'contributor', 'pullRequest': 12, 'runId': '123',
                         'evaluationKey': 'b' * 64, 'policyDigest': 'c' * 64}
        Path('evaluation-metadata.json').write_text(json.dumps(self.metadata))

    def tearDown(self):
        os.chdir(self.previous)
        self.temp.cleanup()

    def test_already_published_skips_engine_and_keeps_a_bound_v2_receipt(self):
        state = {'epoch': '7a11b2b8b6d68718', 'completedEvaluations': {'b' * 64: {'headSha': 'a' * 40, 'runId': '123'}}}
        env = {'PUBLISHER_URL': 'https://publisher.example', 'PUBLISHER_TOKEN': 'test-only', 'GITHUB_OUTPUT': 'output.txt'}
        with patch.dict(os.environ, env), patch('sys.argv', ['publish_policy.py', '--check']), \
                patch.object(publish, 'request_json', return_value=state), patch('subprocess.run') as run:
            self.assertEqual(publish_policy.main(), 0)
            run.assert_not_called()
        result = json.loads(Path('publication-result.json').read_text())
        self.assertEqual(result['policy']['headSha'], self.metadata['headSha'])
        self.assertEqual(result['evaluationKey'], self.metadata['evaluationKey'])
        self.assertTrue(result['alreadyPublished'])
        self.assertEqual(Path('output.txt').read_text(), 'complete=true\n')
        self.assertEqual(json.loads(Path('evaluation-metadata.json').read_text())['epoch'], state['epoch'])

    def test_new_evaluation_does_not_claim_a_receipt(self):
        env = {'PUBLISHER_URL': 'https://publisher.example', 'PUBLISHER_TOKEN': 'test-only', 'GITHUB_OUTPUT': 'output.txt'}
        with patch.dict(os.environ, env), patch('sys.argv', ['publish_policy.py', '--check']), \
                patch.object(publish, 'request_json', return_value={'epoch': '7a11b2b8b6d68718', 'completedEvaluations': {}}):
            self.assertEqual(publish_policy.main(), 0)
        self.assertFalse(Path('publication-result.json').exists())
        self.assertEqual(Path('output.txt').read_text(), 'complete=false\n')

    def test_intake_uses_trusted_metadata_and_keeps_tokens_out_of_arguments(self):
        env = {'PUBLISHER_URL': 'https://publisher.example', 'ENGINE_PYTHON': '/engine/python', 'PUBLISHER_TOKEN': 'test-only'}
        with patch.dict(os.environ, env), patch('sys.argv', ['publish_policy.py']), patch('subprocess.run') as run:
            run.return_value.returncode = 0
            self.assertEqual(publish_policy.main(), 0)
            args = run.call_args.args[0]
        self.assertEqual(args[0], '/engine/python')
        self.assertEqual(args[args.index('--head-sha') + 1], self.metadata['headSha'])
        self.assertEqual(args[args.index('--run-id') + 1], '123')
        self.assertEqual(args[args.index('--archive') + 1], 'archive')
        self.assertNotIn('test-only', args)

    def test_the_summary_never_travels_on_the_command_line(self):
        """The optional summary.tex reaches the intake only through the verification file and the head commit; the publish command has no option for its text or path."""
        env = {'PUBLISHER_URL': 'https://publisher.example', 'ENGINE_PYTHON': '/engine/python', 'PUBLISHER_TOKEN': 'test-only'}
        with patch.dict(os.environ, env), patch('sys.argv', ['publish_policy.py']), patch('subprocess.run') as run:
            run.return_value.returncode = 0
            publish_policy.main()
            args = run.call_args.args[0]
        self.assertNotIn('--summary', args)

    def test_the_publish_job_supplies_the_receipts_trusted_origin(self):
        """The receipt cannot vouch for itself, so the TRUSTED workflow says where it must have come from.

        Production change that would fail this: dropping `--trusted-origin` from the command, which leaves the origin
        check inert and keeps the blanket refusal of every qualified readout on the only route production uses.
        """
        env = {'PUBLISHER_URL': 'https://publisher.example', 'ENGINE_PYTHON': '/engine/python', 'PUBLISHER_TOKEN': 'test-only'}
        with patch.dict(os.environ, env), patch('sys.argv', ['publish_policy.py']), patch('subprocess.run') as run:
            run.return_value.returncode = 0
            publish_policy.main()
            args = run.call_args.args[0]
        self.assertIn('--trusted-origin', args)
        # The origin is established against the run and head the TRUSTED metadata names, never anything the receipt
        # says, and the token still never appears in argv.
        self.assertEqual(args[args.index('--head-sha') + 1], self.metadata['headSha'])
        self.assertEqual(args[args.index('--run-id') + 1], self.metadata['runId'])
        self.assertNotIn('test-only', args)
        self.assertFalse([a for a in args if 'GH_TOKEN' in a or 'ghp_' in a])


class RetiredPolicyTests(unittest.TestCase):
    def test_retired_head_stops_before_engine_or_archive_work(self):
        import publish_v2
        with tempfile.TemporaryDirectory() as temp:
            old = Path.cwd()
            try:
                os.chdir(temp)
                head = 'a' * 40
                Path('evaluation-metadata.json').write_text(json.dumps({'kind': 'policy', 'headSha': head, 'evaluationKey': 'c' * 64, 'runId': '123'}))
                env = {'PUBLISHER_URL': 'https://publisher.example', 'PUBLISHER_TOKEN': 'test-only', 'GITHUB_OUTPUT': 'output.txt'}
                state = {'epoch': 'ab1f8887b1b50e56', 'retiredSubmissionIds': [head], 'completedEvaluations': {}}
                with patch.dict(os.environ, env), patch('sys.argv', ['publish_policy.py', '--check']), patch.object(publish, 'request_json', return_value=state), patch('subprocess.run') as run:
                    with self.assertRaisesRegex(ValueError, 'retired'):
                        publish_policy.main()
                    run.assert_not_called()
                self.assertFalse(Path('publication-result.json').exists())
                publish_v2.reject_retired(state, 'b' * 40)
            finally:
                os.chdir(old)


class PublisherRejectionTests(unittest.TestCase):
    """A deterministic publisher rejection (a 4xx that is not a conflict or throttle) says why, and reaches the PR as a refusal."""

    @staticmethod
    def _http_error(code, body):
        import io
        import urllib.error
        return urllib.error.HTTPError('https://publisher.example/v2/publish', code, 'x', {}, io.BytesIO(body) if body is not None else None)

    def _request(self, error):
        with patch('urllib.request.urlopen', side_effect=error):
            return publish.request_json('https://publisher.example/v2/publish', 'test-only', {'a': 1})

    def test_the_typed_reason_travels_with_the_error(self):
        body = json.dumps({'error': 'Publication rejected', 'reason': 'This participant already has the semiclassical design for this policy'}).encode()
        with self.assertRaises(publish.PublisherRejected) as caught:
            self._request(self._http_error(400, body))
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(caught.exception.reason, 'This participant already has the semiclassical design for this policy')
        self.assertEqual(str(caught.exception), 'Publisher rejected the request: HTTP 400: This participant already has the semiclassical design for this policy')
        self.assertIsInstance(caught.exception, RuntimeError, 'every existing handler of a rejection still catches it')

    def test_a_body_without_a_reason_keeps_the_old_message(self):
        for body in (None, b'not json', b'{}', json.dumps({'reason': 7}).encode(), json.dumps({'reason': '  \n\t '}).encode()):
            with self.subTest(body=body), self.assertRaises(RuntimeError) as caught:
                self._request(self._http_error(400, body))
            self.assertEqual(str(caught.exception), 'Publisher rejected the request: HTTP 400; inspect the publisher logs')
            self.assertIsNone(getattr(caught.exception, 'reason', None))

    def test_the_reason_is_plain_text_and_bounded(self):
        body = json.dumps({'reason': 'line one\nline\x1b[31m two ' + 'x' * 900}).encode()
        with self.assertRaises(publish.PublisherRejected) as caught:
            self._request(self._http_error(400, body))
        reason = caught.exception.reason
        self.assertLessEqual(len(reason), 300)
        self.assertTrue(reason.isprintable() and reason.startswith('line one line [31m two '), reason)   # a control character becomes a space, never markup

    def test_conflicts_throttles_and_server_errors_are_still_retried(self):
        for code in (408, 409, 429, 500, 503):
            with self.subTest(code=code), self.assertRaises(publish.RetryPublication):
                self._request(self._http_error(code, json.dumps({'reason': 'ignored'}).encode()))

    def _run_publish_with_result(self, result, returncode=2):
        with tempfile.TemporaryDirectory() as temp:
            old = Path.cwd()
            try:
                os.chdir(temp)
                Path('evaluation-metadata.json').write_text(json.dumps({'kind': 'policy', 'headSha': 'a' * 40, 'githubLogin': 'c', 'pullRequest': 12, 'runId': '1'}))
                Path('publication-result.json').write_text(json.dumps(result))
                env = {'PUBLISHER_URL': 'https://publisher.example', 'ENGINE_PYTHON': '/engine/python', 'PUBLISHER_TOKEN': 'test-only'}
                with patch.dict(os.environ, env), patch('sys.argv', ['publish_policy.py']), patch('subprocess.run') as run:
                    run.return_value.returncode = returncode
                    code = publish_policy.main()
                return code, json.loads(Path('publication-result.json').read_text())
            finally:
                os.chdir(old)

    def test_a_publisher_rejection_becomes_a_refusal_the_notifier_shows(self):
        failed = {'failed': True, 'error': 'PublisherRejected: Publisher rejected the request: HTTP 400: This participant already has the semiclassical design for this policy'}
        code, result = self._run_publish_with_result(failed)
        self.assertEqual(code, 2, 'the job still fails; only the result file says why')
        self.assertEqual(result, {'refused': True, 'stage': 'publisher',
                                  'reason': 'This participant already has the semiclassical design for this policy'})

    def test_every_other_result_is_left_exactly_as_it_was(self):
        for original, returncode in (({'failed': True, 'error': 'RuntimeError: Publisher rejected the request: HTTP 400; inspect the publisher logs'}, 2),
                                     ({'failed': True, 'error': 'RetryPublication: Publisher HTTP 409; rereading current state'}, 2),
                                     ({'refused': True, 'stage': 'duplicate', 'reason': 'x', 'duplicateOf': {}}, 1),
                                     ({'schema': 'forshor.publication/v2', 'kind': 'policy'}, 0)):
            with self.subTest(original=original):
                code, result = self._run_publish_with_result(original, returncode)
                self.assertEqual((code, result), (returncode, original))


class RustEntryCatalogTests(unittest.TestCase):
    """L8: only reading the verification (a missing file, invalid JSON) means no catalogue; a record that parses but is not
    an object raises, so a defect is never read as "this row has no PhaseProduct entry"."""

    def test_unreadable_record_gives_no_catalog_and_a_malformed_one_raises(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"FORSHOR_RUST_BIN": "/nonexistent/forshor"}):
            tmp = Path(tmp)
            self.assertIsNone(publish_policy.rust_entry_catalog(tmp / "missing.json", tmp, tmp / "c.json"))
            (tmp / "bad.json").write_text("{not json")
            self.assertIsNone(publish_policy.rust_entry_catalog(tmp / "bad.json", tmp, tmp / "c.json"))
            (tmp / "list.json").write_text(json.dumps([{"sourceText": "x"}]))
            with self.assertRaises(TypeError):
                publish_policy.rust_entry_catalog(tmp / "list.json", tmp, tmp / "c.json")
            (tmp / "nosource.json").write_text(json.dumps({"sourceFormat": "policy.json"}))
            self.assertIsNone(publish_policy.rust_entry_catalog(tmp / "nosource.json", tmp, tmp / "c.json"))

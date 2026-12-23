"""Run the workflow's base verifier against a disposable, separate PR checkout."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
SOURCE = (ROOT / 'docs/references/windowed.Policy.lean').read_bytes()
POLICY = Path('TableGeneration/Submission/Policy.lean')
TRUSTED = ('scripts/verifier.py', 'scripts/policy_verifier.py', 'scripts/rust_verifier.py', 'scripts/leaderboard.py',
           'scripts/ci/policy_source.py', 'scripts/ci/verification_identity.py', 'scripts/ci/rust_environment.py',
           'evaluation/summary_tex.py', 'evaluation/archive_policy.py', 'evaluation/publish.py', 'evaluation/publish_v2.py',
           'evaluation/rust_v2/__init__.py', 'evaluation/rust_v2/intake_rust.py', 'evaluation/rust_v2/epoch_rust.py',
           'evaluation/rust_v2/export_site_v2.py', 'evaluation/rust_v2/legacy_lean_bridge.py',
           'evaluation/rust_v2/qualtran_crosscheck.py', 'evaluation/rust_v2/forshor-rust.pin.json',
           'evaluation/export_v2/__init__.py', 'evaluation/export_v2/attempt.py',
           'evaluation/export_v2/canon.py', 'evaluation/export_v2/windowed.py')


class WindowedIntake(unittest.TestCase):
    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', *args], cwd=cwd or self.submission,
                                       env=self.env, text=True, timeout=10).strip()

    def snapshot(self):
        self.git('add', '--', 'TableGeneration/Submission')
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.submission = Path(tmp.name) / 'submission'
        self.trusted = Path(tmp.name) / 'verifier'
        self.policy = self.submission / POLICY
        self.policy.parent.mkdir(parents=True)
        self.summary = self.policy.with_name('summary.tex')
        self.artifacts = self.submission / 'artifacts'
        self.ack = self.artifacts / 'windowed-intake.json'
        self.env = dict(PATH=os.environ['PATH'], HOME=tmp.name, GIT_CONFIG_NOSYSTEM='1',
                        GIT_ALLOW_PROTOCOL='file', PYTHONDONTWRITEBYTECODE='1',
                        GIT_AUTHOR_DATE='2026-12-17T00:00:00Z', GIT_COMMITTER_DATE='2026-12-17T00:00:00Z',
                        GITHUB_EVENT_NAME='local-window-snapshot', GITHUB_REPOSITORY='org/repo',
                        GITHUB_RUN_ID='42', GITHUB_RUN_ATTEMPT='1')
        self.git('init', '-q')
        self.git('config', 'user.name', 'CI fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        for name in TRUSTED:
            target = self.submission / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        self.git('add', 'scripts', 'evaluation')
        self.git('commit', '-qm', 'trusted fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.git('worktree', 'add', '-q', '--detach', str(self.trusted), self.base)
        self.policy.write_bytes(SOURCE)
        self.head = self.snapshot()
        self.env.update(TABLE_GEN_BASE_SHA=self.base, TABLE_GEN_HEAD_SHA=self.head)
        # Even if PR-side helpers are present, the workflow runs only base Python.
        for name in ('scripts/policy_verifier.py', 'scripts/ci/policy_source.py', 'evaluation/export_v2/windowed.py'):
            (self.submission / name).write_text('raise RuntimeError("ran submission code")\n')

    def verify(self, code, *, full=False, **env):
        cmd = [sys.executable, '../verifier/scripts/verifier.py', '--out-dir', 'artifacts']
        if not full:
            cmd.append('--preflight-only')
        proc = subprocess.run(cmd, cwd=self.submission, env={**self.env, **env},
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        report = json.loads((self.artifacts / 'table-generation-submission-result.json').read_bytes())
        self.assertEqual(report['phase'], 'full' if full else 'preflight')
        for name in ('verification.json', 'intake-result.json', 'verification-identity.json', 'policy-verifier.log'):
            self.assertFalse((self.artifacts / name).exists(), name)
        if code != 2:
            self.assertFalse(self.ack.exists())
            self.assertNotIn('windowedIntake', report)
            self.assertNotIn('windowed', report)
        return report

    def test_hosted_intake_closed_in_both_phases(self):
        for env in (dict(GITHUB_EVENT_NAME='pull_request'), dict(GITHUB_ACTIONS='true'),
                    dict(TABLE_GEN_PR_NUMBER='9'), dict(GITHUB_EVENT_NAME='workflow_dispatch')):
            for full in (False, True):
                self.artifacts.mkdir(exist_ok=True)
                self.ack.write_text('stale')
                result = self.verify(2, full=full, **env)
                self.assertFalse(self.ack.exists())
                self.assertNotIn('windowedIntake', result)
                self.assertIsNone(result['verification'])
                self.assertEqual(result['status'], 'failure')
                self.assertFalse(result['windowed']['publishable'])

    def test_reproducible_across_phases_and_attempts(self):
        report = self.verify(2)
        self.assertEqual(report['metadata'], dict(repository='org/repo', run_id='42', run_attempt='1',
                                                  pr_number='', head_sha=self.head, base_sha=self.base))
        self.assertEqual(report['windowedIntake'], self.ack.name)
        original = self.ack.read_bytes()
        self.assertEqual(original, (json.dumps(json.loads(original), sort_keys=True, separators=(',', ':')) + '\n').encode())
        identity = json.loads(subprocess.check_output(
            [sys.executable, 'scripts/ci/verification_identity.py', '--head', self.head],
            cwd=self.trusted, env=self.env, timeout=10))
        bound = json.loads(original)
        request = bound.pop('applicationRequest')
        self.assertEqual(request['submittedPolicy']['verifierFingerprint'], identity['fingerprint'])
        self.assertEqual(len(request['requiredApplications']['ordered']), 471)
        self.assertEqual(bound, dict(schema='forshor.windowed-intake/v1', headSha=self.head,
                         baseSha=self.base, verifierFingerprint=identity['fingerprint'], summarySha256=None,
                         windowed=report['windowed']))
        proposal = report['windowed']
        self.assertEqual(proposal['sourceSha256'], hashlib.sha256(SOURCE).hexdigest())
        design = dict(schema='forshor.windowed-schedule/v1', instance='if2048-base51', widths=[27]*14 + [26]*143)
        encoded = json.dumps(design, sort_keys=True, separators=(',', ':')).encode()
        self.assertEqual(proposal['scheduleDigest'], hashlib.sha256(encoded).hexdigest())
        self.assertEqual(proposal['status'], 'incomplete')
        self.assertFalse(proposal['ranked'] or proposal['publishable'] or proposal['recoveryVerified'])
        self.assertTrue({'T', 'score', 'verification', 'price'}.isdisjoint(proposal))
        self.ack.write_text('stale')
        for name in ('verification.json', 'intake-result.json'):
            (self.artifacts / name).write_text('{}')
        retry = self.verify(2, full=True, GITHUB_RUN_ATTEMPT='2')
        self.assertEqual(retry['metadata']['run_attempt'], '2')
        self.assertEqual(self.ack.read_bytes(), original)
        for result in (report, retry):
            self.assertEqual(result['status'], 'failure')
            self.assertIsNone(result['verification'])
            self.assertIsNone(result['policy'])
            self.assertIn('[deterministic:', result['checks'][-1]['details'])

    def test_exact_bytes_summary_and_stale_checkout(self):
        original = self.verify(2)['windowed']
        raw = SOURCE.replace(b'\n', b'\r\n')
        self.policy.write_bytes(raw)
        self.assertIn('a tool failed', self.verify(1)['checks'][-1]['details'])
        self.summary.write_bytes(b'plain text\r\n')
        head = self.snapshot()
        report = self.verify(2, TABLE_GEN_HEAD_SHA=head)
        self.assertEqual(report['windowed']['sourceSha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(report['windowed']['scheduleDigest'], original['scheduleDigest'])
        self.assertEqual(json.loads(self.ack.read_bytes())['summarySha256'], hashlib.sha256(self.summary.read_bytes()).hexdigest())
        self.assertIn('a tool failed', self.verify(1, full=True)['checks'][-1]['details'])
        self.summary.write_bytes(b'changed')
        self.assertIn('a tool failed', self.verify(1, TABLE_GEN_HEAD_SHA=head)['checks'][-1]['details'])

    def test_refusal_and_path_checks_remove_stale_acknowledgement(self):
        self.verify(2)
        self.policy.write_bytes(SOURCE + b'\xff')
        error = self.verify(1, TABLE_GEN_HEAD_SHA=self.snapshot())['checks'][-1]
        self.assertEqual(error['name'], 'policy-source')
        self.assertTrue(error['details'].startswith('Rejected: R:window-form'))
        self.policy.write_bytes(SOURCE)
        self.summary.write_bytes(b'\0')
        self.assertEqual(self.verify(1, TABLE_GEN_HEAD_SHA=self.snapshot())['checks'][-1]['name'], 'summary')
        self.summary.unlink()
        self.policy.with_name('Policy.lean ').write_bytes(b'extra')
        self.assertEqual(self.verify(1, TABLE_GEN_HEAD_SHA=self.snapshot())['checks'][-1]['name'], 'changed files')

    def test_missing_head_wrong_trusted_base_and_skipped_diff(self):
        self.verify(2)
        for env in (dict(TABLE_GEN_HEAD_SHA=''), dict(TABLE_GEN_BASE_SHA='')):
            self.assertIn('a tool failed', self.verify(1, **env)['checks'][-1]['details'])
        self.git('checkout', '-q', '--detach', self.head, cwd=self.trusted)
        self.assertIn('a tool failed', self.verify(1)['checks'][-1]['details'])
        local = self.verify(2, TABLE_GEN_BASE_SHA='', GITHUB_EVENT_NAME='')
        self.assertEqual(local['windowed']['status'], 'incomplete')
        self.assertNotIn('windowedIntake', local)
        self.assertFalse(self.ack.exists())

    def test_empty_diff_cannot_acknowledge_an_existing_file(self):
        self.verify(2)
        self.git('checkout', '-q', '--detach', self.head, cwd=self.trusted)
        result = self.verify(1, TABLE_GEN_BASE_SHA=self.head)
        self.assertIn('a tool failed', result['checks'][-1]['details'])

    def test_link_and_ineligible_schedules_do_not_get_acknowledged(self):
        from scripts.ci.test_windowed_proposal import proposal
        for runs, reason in ((b'(256,16)', 'budget'), (b'(512,8)', 'hardware'), (b'(157,26)', 'total')):
            self.policy.write_bytes(proposal(runs))
            check = self.verify(1, full=True, TABLE_GEN_HEAD_SHA=self.snapshot())['checks'][-1]
            self.assertTrue(check['details'].startswith('Rejected: R:window-' + reason))
        self.policy.unlink()
        self.policy.symlink_to(ROOT / 'docs/references/windowed.Policy.lean')
        check = self.verify(1, TABLE_GEN_HEAD_SHA=self.snapshot())['checks'][-1]
        self.assertTrue(check['details'].startswith('Rejected: '))

    def test_different_order_binds_a_new_schedule(self):
        from scripts.ci.test_windowed_proposal import proposal
        original = self.verify(2)['windowed']
        self.policy.write_bytes(proposal(b'(143,26), (14,27)'))
        head = self.snapshot()
        changed = self.verify(2, TABLE_GEN_HEAD_SHA=head)['windowed']
        self.assertNotEqual(original['scheduleDigest'], changed['scheduleDigest'])
        self.assertEqual(changed['proposalStatus'], 'new-schedule-needs-proof')
        self.assertEqual(json.loads(self.ack.read_bytes())['headSha'], head)

    def test_retry_switches_to_original_policy_route(self):
        self.verify(2)
        from scripts.test_policy_verifier import PP, PTP
        for ordinary in (PP, PTP):
            self.policy.write_text(ordinary)
            report = self.verify(0, TABLE_GEN_HEAD_SHA=self.snapshot())
            self.assertEqual((report['kind'], report['status']), ('policy', 'success'))

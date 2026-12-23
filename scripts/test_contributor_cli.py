"""Contributor-side trust, freshness, and publication correlation regressions."""
import argparse
import io
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader('contributor_cli', str(Path(__file__).parents[1] / 'forshor'))
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)


def git(root, *args):
    return subprocess.check_output(['git', *args], cwd=root, text=True).strip()


class WorkingFiles(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        git(self.root, 'init', '-b', 'main')
        git(self.root, 'config', 'user.name', 'CLI tests')
        git(self.root, 'config', 'user.email', 'cli@invalid')
        (self.root / cli.POLICY).parent.mkdir(parents=True)
        (self.root / cli.POLICY).write_text('original policy\n')
        (self.root / 'protected.lean').write_text('trusted statement\n')
        (self.root / '.gitignore').write_text('artifacts/\n')
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-m', 'baseline')
        self.base = git(self.root, 'rev-parse', 'HEAD')

    def test_check_includes_uncommitted_and_untracked_lean_helpers(self):
        before = cli.fingerprint(self.root, self.base)
        (self.root / cli.POLICY).write_text('edited policy\n')
        helper = self.root / cli.HELPERS / 'Nested/Proof.lean'
        helper.parent.mkdir(parents=True)
        helper.write_text('new proof\n')
        paths = cli.validate_changes(self.root, self.base)
        self.assertEqual(paths, [cli.POLICY, str(helper.relative_to(self.root))])
        self.assertNotEqual(before, cli.fingerprint(self.root, self.base))
        self.assertEqual(git(self.root, 'rev-parse', 'HEAD'), self.base)

    def test_protected_rename_cannot_hide_its_deleted_source(self):
        target = self.root / cli.HELPERS / 'Stolen.lean'
        target.parent.mkdir(parents=True)
        git(self.root, 'mv', 'protected.lean', str(target.relative_to(self.root)))
        git(self.root, 'commit', '-m', 'rename protected file')
        with self.assertRaisesRegex(cli.UserError, 'protected.lean'):
            cli.validate_changes(self.root, self.base)

    def test_staged_unrelated_files_block_submission_before_any_push(self):
        (self.root / 'protected.lean').write_text('changed statement\n')
        git(self.root, 'add', 'protected.lean')
        args = argparse.Namespace(watch=False, json=False, timeout=1, title='test')
        with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=self.root), \
                patch.object(cli, 'refresh_base', return_value=self.base), patch.object(cli, 'network_git') as push:
            with self.assertRaisesRegex(cli.UserError, 'protected.lean'):
                cli.submit(args)
            push.assert_not_called()

    def test_nested_symlink_is_refused(self):
        helper = self.root / cli.HELPERS / 'Escape.lean'
        helper.parent.mkdir(parents=True)
        helper.symlink_to(self.root / 'protected.lean')
        with self.assertRaisesRegex(cli.UserError, 'symlink'):
            cli.validate_changes(self.root, self.base)

    def test_a_policy_file_is_the_whole_submission_and_helpers_are_refused(self):
        self.assertFalse(cli.policy_format(self.root), 'the older stub is not a policy file')
        (self.root / cli.POLICY).write_text('import ForShor.X\nnamespace PolicySubmission\ndef policy := 1\nend PolicySubmission\n')
        self.assertTrue(cli.policy_format(self.root))
        self.assertEqual(cli.validate_changes(self.root, self.base), [cli.POLICY])
        self.assertEqual(cli.source_files(self.root), [self.root / cli.POLICY])
        helper = self.root / cli.HELPERS / 'Proof.lean'
        helper.parent.mkdir(parents=True)
        helper.write_text('a helper\n')
        with self.assertRaisesRegex(cli.UserError, 'Only .*Policy.lean and the optional .*summary.tex may change in a policy submission'):
            cli.validate_changes(self.root, self.base)
        self.assertEqual(cli.source_files(self.root), [self.root / cli.POLICY], 'a helper is never copied into the checker')
        helper.unlink()
        (self.root / 'protected.lean').write_text('changed\n')
        with self.assertRaisesRegex(cli.UserError, 'protected.lean'):
            cli.validate_changes(self.root, self.base)

    # ---- the optional summary.tex
    HOSTILE = '\\documentclass{article}\n\\immediate\\write18{touch CANARY}\n\\input{/etc/passwd}\n@everyone <script>alert(1)</script>\n' + 'x' * 60000 + '\r\n\tend\n'

    def policy(self):
        (self.root / cli.POLICY).write_text('import ForShor.X\nnamespace PolicySubmission\ndef policy := 1\nend PolicySubmission\n')

    def test_summary_path_is_the_documented_one(self):
        self.assertEqual(cli.SUMMARY, 'TableGeneration/Submission/summary.tex')

    def test_a_summary_with_a_policy_is_part_of_the_submission_and_of_its_fingerprint(self):
        self.policy()
        before = cli.fingerprint(self.root, self.base)
        summary = self.root / cli.SUMMARY
        summary.write_bytes(self.HOSTILE.encode())
        self.assertEqual(cli.validate_changes(self.root, self.base), [cli.POLICY, cli.SUMMARY])
        self.assertEqual(cli.source_files(self.root), [self.root / cli.POLICY, summary])
        after = cli.fingerprint(self.root, self.base)
        self.assertNotEqual(before, after)
        summary.write_bytes(self.HOSTILE.encode() + b'x')
        self.assertNotEqual(after, cli.fingerprint(self.root, self.base), 'editing the summary invalidates a passed check')

    def test_a_policy_alone_is_unchanged(self):
        self.policy()
        self.assertEqual(cli.validate_changes(self.root, self.base), [cli.POLICY])
        self.assertEqual(cli.source_files(self.root), [self.root / cli.POLICY])

    def test_a_summary_alone_is_not_a_submission(self):
        (self.root / cli.SUMMARY).write_text('only a summary\n')
        with self.assertRaisesRegex(cli.UserError, 'cannot be submitted alone'):
            cli.validate_changes(self.root, self.base)
        self.policy()
        git(self.root, 'add', cli.POLICY)
        git(self.root, 'commit', '-m', 'a policy at the base')
        base = git(self.root, 'rev-parse', 'HEAD')
        (self.root / cli.SUMMARY).write_text('still only a summary\n')
        with self.assertRaisesRegex(cli.UserError, 'cannot be submitted alone'):
            cli.validate_changes(self.root, base)

    def test_nothing_else_may_travel_with_the_pair(self):
        self.policy()
        (self.root / cli.SUMMARY).write_text('fine\n')
        for extra in ('TableGeneration/Submission/notes.tex', cli.HELPERS + 'Helper.lean', cli.HELPERS + 'summary.tex', 'README.md'):
            target = self.root / extra
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('x\n')
            with self.assertRaisesRegex(cli.UserError, 'Only .*Policy.lean and the optional .*summary.tex may change'):
                cli.validate_changes(self.root, self.base)
            target.unlink()

    def test_every_summary_rule_is_checked_before_anything_is_built(self):
        self.policy()
        summary = self.root / cli.SUMMARY
        cases = [('symbolic link', lambda: summary.symlink_to(self.root / 'protected.lean')),
                 ('not a directory', lambda: summary.mkdir()),
                 ('limit is 102,400', lambda: summary.write_bytes(b'a' * 102401)),
                 ('must be UTF-8', lambda: summary.write_bytes(b'caf\xe9\n')),
                 ('U\\+0000', lambda: summary.write_bytes(b'a\x00b\n')),
                 ('is empty', lambda: summary.write_bytes(b''))]
        for expected, make in cases:
            if summary.is_symlink() or summary.is_file():
                summary.unlink()
            elif summary.is_dir():
                summary.rmdir()
            make()
            with self.assertRaisesRegex(cli.UserError, expected):
                cli.validate_changes(self.root, self.base)

    def test_a_deleted_summary_is_refused(self):
        self.policy()
        (self.root / cli.SUMMARY).write_text('x\n')
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-m', 'summary at the base')
        base = git(self.root, 'rev-parse', 'HEAD')
        (self.root / cli.SUMMARY).unlink()
        with self.assertRaisesRegex(cli.UserError, 'deleted or renamed'):
            cli.validate_changes(self.root, base)

    def test_submit_commits_the_summary_with_the_policy(self):
        self.policy()
        (self.root / cli.SUMMARY).write_bytes(self.HOSTILE.encode())
        git(self.root, 'switch', '-c', 'submission/with-summary')
        digest = cli.fingerprint(self.root, self.base)
        cli.write_state(self.root, {'checked': {'base': self.base, 'digest': digest}})
        args = argparse.Namespace(watch=False, json=False, timeout=1, title='test')
        calls = []
        def fake_run(command, cwd=None, env=None, capture=True, check=True):
            calls.append(command)
            if command[:3] == ['gh', 'pr', 'list']:
                return SimpleNamespace(stdout='[]', returncode=0)
            if command[:3] == ['gh', 'api', 'user']:
                return SimpleNamespace(stdout=json.dumps({'login': 'tester', 'id': 1}), returncode=0)
            if command[:3] == ['gh', 'pr', 'create']:
                return SimpleNamespace(stdout='https://github.com/zapatacomputing/forshor-submissions/pull/9\n', returncode=0)
            if command[0] == 'gh':
                self.fail(f'Unexpected GitHub command in an offline test: {command}')
            return cli_run(command, cwd=cwd, env=env, capture=capture, check=check)
        cli_run = cli.run
        with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=self.root), patch.object(cli, 'refresh_base', return_value=self.base), \
                patch.object(cli, 'submission_repository', return_value=cli.REPO), patch.object(cli, 'pull_requests', return_value=[]), \
                patch.object(cli, 'run', side_effect=fake_run), patch.object(cli, 'network_git'), patch.object(cli, 'api', return_value={}) as fetch_pr, \
                patch.object(cli, 'validate_pr'), patch.object(cli, 'watch', return_value=0):
            cli.submit(args)
        fetch_pr.assert_called_once_with('pulls/9')
        self.assertEqual(sorted(git(self.root, 'show', '--name-only', '--format=', 'HEAD').splitlines()), [cli.POLICY, cli.SUMMARY])
        self.assertEqual(subprocess.check_output(['git', 'show', f'HEAD:{cli.SUMMARY}'], cwd=self.root), self.HOSTILE.encode(), 'committed byte for byte')

    def test_nothing_in_the_cli_runs_the_summary(self):
        """The CLI hands the file to the verifier's copy as bytes; it never starts a TeX engine or anything else for it."""
        source = (Path(__file__).parents[1] / 'forshor').read_text()
        for word in ('pdflatex', 'xelatex', 'lualatex', 'latexmk', 'tectonic', 'write18', 'shell-escape'):
            self.assertNotIn(word, source)

    def test_the_ptp_namespace_is_a_policy_file_too_and_a_symlink_is_not(self):
        (self.root / cli.POLICY).write_text('namespace PTPPolicySubmission\nend PTPPolicySubmission\n')
        self.assertTrue(cli.policy_format(self.root))
        (self.root / cli.POLICY).unlink()
        (self.root / cli.POLICY).symlink_to(self.root / 'protected.lean')
        self.assertFalse(cli.policy_format(self.root))

    def test_a_comment_is_not_a_namespace_declaration(self):
        """The same reading as the hosted verifier's: a block comment's line that begins `namespace ...` does not make a file a policy, and a
        declaration after a comment on its line does."""
        for text, expected in (('/-\nnamespace TreePolicySubmission\n-/\ndef x := 1\n', False),
                               ('-- namespace PolicySubmission\n', False),
                               ('/- x -/ namespace PTPPolicySubmission\nend PTPPolicySubmission\n', True),
                               ('/-\nnamespace TreePolicySubmission\n-/\nnamespace PolicySubmission\nend PolicySubmission\n', True)):
            (self.root / cli.POLICY).write_text(text)
            self.assertEqual(cli.policy_format(self.root), expected, text)

    def test_the_trusted_toolchain_may_be_a_pinned_release_or_release_candidate_and_nothing_else(self):
        for good in ('leanprover/lean4:v4.28.0', 'leanprover/lean4:v4.36.0-rc1'):
            self.assertTrue(cli.supported_toolchain(good), good)
        for bad in ('leanprover/lean4:stable', 'leanprover/lean4:nightly-2026-01-01', 'leanprover/lean4:v4.36.0-rc', 'leanprover/lean4:v4.36.0-rc1\nx',
                    'leanprover/lean4:v4.36', 'other/lean4:v4.36.0', 'leanprover/lean4:v4.36.0-beta1'):
            self.assertFalse(cli.supported_toolchain(bad), bad)

    def test_checker_cache_cannot_replace_an_unrecognized_directory(self):
        cache = cli.storage(self.root) / 'checker'
        cache.mkdir()
        sentinel = cache / 'keep.txt'
        sentinel.write_text('user data')
        with self.assertRaisesRegex(cli.UserError, 'unrecognized'):
            cli.trusted_checkout(self.root, self.base)
        self.assertEqual(sentinel.read_text(), 'user data')

    def test_full_check_rejects_a_preflight_only_success(self):
        artifacts = self.root / 'artifacts/forshor/verification'
        artifacts.mkdir(parents=True)
        outcome = artifacts / 'table-generation-submission-result.json'
        outcome.write_text(json.dumps({'status': 'success', 'phase': 'full'}))
        # Pre-create the trusted clone and let check snapshot real edited files.
        cache = self.root / '.git/fake-checker'
        subprocess.run(['git', 'clone', '--quiet', str(self.root), str(cache)], check=True)
        (self.root / cli.POLICY).write_text('edited policy\n')
        with patch.object(cli, 'authenticate'), patch.object(cli, 'lean_environment', return_value={}), \
                patch.object(cli, 'prepare', return_value=cache), patch.object(cli, 'logged') as logged:
            def write_preflight(*args):
                self.assertFalse(outcome.exists(), 'an old full success must not be reused')
                outcome.write_text(json.dumps({'status': 'success', 'phase': 'preflight'}))

            logged.side_effect = write_preflight
            with self.assertRaisesRegex(cli.UserError, r'Verification could not complete \(not a verdict on your policy\): full verification did not succeed'):
                cli.check(self.root, self.base)
            def report_failure(*args):
                outcome.write_text(json.dumps({'status': 'failure', 'phase': 'full', 'checks': [
                    {'name': 'threshold', 'status': 'failure', 'details': 'band at width 16 does not shrink'}]}))
                raise cli.UserError('failed; see log')

            logged.side_effect = report_failure
            with self.assertRaisesRegex(cli.UserError, r'Rejected: proof check failed \(threshold\): band at width 16 does not shrink.*summary.md'):
                cli.check(self.root, self.base)
        self.assertNotIn('checked', cli.read_state(self.root))
        self.assertEqual((self.root / cli.POLICY).read_text(), 'edited policy\n')
        self.assertEqual(git(self.root, 'rev-parse', 'HEAD'), self.base)

    WORKFLOW = "      - name: Run verifier\n        env:\n          LEAN_NUM_THREADS: '1'\n          POLICY_STAGE_TIMEOUT: '2400'\n          POLICY_MIRROR_TIMEOUT: '600'\n"

    def hosted_base(self, text=None):
        """A commit that carries the verification workflow, as the trusted main does."""
        workflow = self.root / cli.VERIFIER
        workflow.parent.mkdir(parents=True, exist_ok=True)
        workflow.write_text(self.WORKFLOW if text is None else text)
        git(self.root, 'add', '--', cli.VERIFIER)
        git(self.root, 'commit', '-m', 'workflow')
        return git(self.root, 'rev-parse', 'HEAD')

    def run_check(self, base, hosted=False, artifacts_after=None, fail=False):
        """`check` with the Lean run replaced; returns (env the verifier would get, printed text)."""
        import contextlib
        import io
        artifacts = self.root / 'artifacts/forshor/verification'
        cache = self.root / '.git/fake-checker'
        subprocess.run(['git', 'clone', '--quiet', str(self.root), str(cache)], check=True)
        (self.root / cli.POLICY).write_text('edited policy\n')
        seen = {}

        def logged(root, label, args, cwd, env=None):
            seen.update(env or {})
            artifacts.mkdir(parents=True, exist_ok=True)
            for name, content in (artifacts_after or {}).items():
                (artifacts / name).write_text(content if isinstance(content, str) else json.dumps(content))
            if fail:
                raise cli.UserError('failed; see log')

        out = io.StringIO()
        with patch.object(cli, 'authenticate'), patch.object(cli, 'lean_environment', return_value={}), patch.object(cli, 'prepare', return_value=cache), \
                patch.object(cli, 'logged', side_effect=logged), contextlib.redirect_stdout(out):
            try:
                cli.check(self.root, base, hosted=hosted)
            except cli.UserError as error:
                seen['__error__'] = str(error)
        return seen, out.getvalue()

    def test_hosted_limits_are_read_from_the_trusted_workflow_at_the_base_commit(self):
        self.assertEqual(cli.hosted_limits(self.root, self.base), {}, 'a base without the workflow has no limits to report')
        base = self.hosted_base()
        self.assertEqual(cli.hosted_limits(self.root, base), {'POLICY_STAGE_TIMEOUT': '2400', 'POLICY_MIRROR_TIMEOUT': '600'})
        later = self.hosted_base(self.WORKFLOW.replace("'2400'", "'3000'"))
        self.assertEqual(cli.hosted_limits(self.root, later)['POLICY_STAGE_TIMEOUT'], '3000', 'the number follows main, not a constant in the CLI')
        # The workflow may write the budget as an expression with the constant as its fallback; the number after `||` is the hosted default.
        budgeted = self.hosted_base(self.WORKFLOW.replace("POLICY_STAGE_TIMEOUT: '2400'", "POLICY_STAGE_TIMEOUT: ${{ steps.budget.outputs.stage || '2400' }}")
                                    .replace("POLICY_MIRROR_TIMEOUT: '600'", "POLICY_MIRROR_TIMEOUT: ${{ steps.budget.outputs.mirror || '600' }}"))
        self.assertEqual(cli.hosted_limits(self.root, budgeted), {'POLICY_STAGE_TIMEOUT': '2400', 'POLICY_MIRROR_TIMEOUT': '600'})

    def test_check_prints_stage_seconds_and_the_hosted_budget_from_the_verification_record(self):
        base = self.hosted_base()
        record = {'stages': {'kernel': 44.0, 'document': 6.0, 'full-qubits': 753.2}, 'seconds': 900.5}
        seen, out = self.run_check(base, artifacts_after={
            'table-generation-submission-result.json': {'status': 'success', 'phase': 'full'}, 'verification.json': record})
        self.assertNotIn('__error__', seen)
        self.assertIn('Lean seconds by stage: kernel 44, document 6, full-qubits 753.2; 803.2 s in all', out)
        self.assertIn('gives all Lean stages together 2400 s', out)
        self.assertIn('Local verification passed', out)

    def test_default_check_sets_no_timeout_and_the_flag_exports_the_hosted_budget(self):
        base = self.hosted_base()
        seen, _ = self.run_check(base)
        self.assertFalse({'POLICY_STAGE_TIMEOUT', 'POLICY_MIRROR_TIMEOUT'} & set(seen), 'a laptop is not the runner: no limit unless asked')
        self.git_reset_checker()
        seen, _ = self.run_check(base, hosted=True)
        self.assertEqual((seen['POLICY_STAGE_TIMEOUT'], seen['POLICY_MIRROR_TIMEOUT']), ('2400', '600'))

    def git_reset_checker(self):
        import shutil
        shutil.rmtree(self.root / '.git/fake-checker')

    def test_the_flag_refuses_to_guess_when_the_workflow_has_no_limits(self):
        seen, _ = self.run_check(self.base, hosted=True)
        self.assertIn('hosted limits could not be read', seen['__error__'])
        self.assertNotIn('LEAN_NUM_THREADS', seen)           # nothing was started

    def test_the_stage_line_survives_a_long_failure_detail(self):
        # policy_verifier.py cuts a check's detail at 900 characters; the full detail is in intake-result.json.
        base = self.hosted_base()
        sentence = '(Lean seconds by stage: kernel 44, document 6, audit 2.8, qubits 10.5, widths 7; 2400 s elapsed of the 2400 s budget)'
        detail = 'the verification could not complete (not a verdict on the policy): time limit reached while proving the full board\'s qubit count ' + sentence
        long = 'x' * 900
        seen, out = self.run_check(base, fail=True, artifacts_after={
            'table-generation-submission-result.json': {'status': 'failure', 'phase': 'full', 'checks': [{'name': 'full-qubits', 'status': 'failure', 'details': long}]},
            'intake-result.json': {'status': 'unverified', 'stage': 'full-qubits', 'detail': detail}})
        self.assertIn('Lean seconds by stage: kernel 44, document 6, audit 2.8, qubits 10.5, widths 7; 2400 s elapsed of the 2400 s budget', out)
        self.assertIn('Rejected: proof check failed (full-qubits)', seen['__error__'])

    def test_no_record_means_no_stage_line_and_a_malformed_one_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            artifacts = Path(directory)
            self.assertIsNone(cli.stage_seconds(artifacts, {}))
            for content in ('not json', json.dumps({'stages': 'oops'}), json.dumps({'stages': {'kernel': 'slow'}}), json.dumps([1])):
                (artifacts / 'verification.json').write_text(content)
                self.assertIsNone(cli.stage_seconds(artifacts, {}), content)

    def test_the_check_command_takes_a_hosted_limits_flag(self):
        for argv, expected in ((['check'], False), (['check', '--hosted-limits'], True)):
            with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=self.root), patch.object(cli, 'check') as check:
                self.assertEqual(cli.main(argv), 0)
            check.assert_called_once_with(self.root, hosted=expected)

    def test_submit_rechecks_after_an_edit_instead_of_reusing_stale_success(self):
        cli.write_state(self.root, {'checked': {'base': self.base, 'digest': cli.fingerprint(self.root, self.base)}})
        (self.root / cli.POLICY).write_text('changed after verification\n')
        args = argparse.Namespace(watch=False, json=False, timeout=1, title='test')
        with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=self.root), \
                patch.object(cli, 'refresh_base', return_value=self.base), \
                patch.object(cli, 'check', side_effect=cli.UserError('check rejected edit')) as check, \
                patch.object(cli, 'network_git') as push:
            with self.assertRaisesRegex(cli.UserError, 'check rejected edit'):
                cli.submit(args)
            check.assert_called_once_with(self.root, self.base)
            push.assert_not_called()

    def test_local_policy_source_is_refused_before_lean_or_dependency_setup(self):
        self.policy()
        (self.root / cli.POLICY).write_text((self.root / cli.POLICY).read_text() + '\n#eval IO.println "canary"\n')
        trusted = Path(__file__).resolve().parents[1]
        with patch.object(cli, 'authenticate'), patch.object(cli, 'trusted_checkout', return_value=trusted) as checkout, \
                patch.object(cli, 'lean_environment') as setup:
            with self.assertRaisesRegex(cli.UserError, 'build-time commands'):
                cli.check(self.root, self.base)
            checkout.assert_called_once_with(self.root, self.base)
            setup.assert_not_called()

    def test_submit_reuses_existing_pr_after_interrupted_state_save(self):
        git(self.root, 'switch', '-c', 'submission/test')
        (self.root / cli.POLICY).write_text('new table\n')
        git(self.root, 'add', cli.POLICY)
        git(self.root, 'commit', '-m', 'table')
        head = git(self.root, 'rev-parse', 'HEAD')
        cli.write_state(self.root, {'checked': {'base': self.base, 'digest': cli.fingerprint(self.root, self.base)}})
        pr = {'number': 12, 'url': 'https://github.com/example/pull/12', 'headRefOid': head, 'state': 'OPEN'}
        details = {'head': {'sha': head, 'repo': {'full_name': cli.REPO}},
                   'base': {'ref': 'main', 'repo': {'full_name': cli.REPO}}}
        args = argparse.Namespace(watch=False, json=False, timeout=1, title='test')
        with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=self.root), \
                patch.object(cli, 'refresh_base', return_value=self.base), \
                patch.object(cli, 'submission_repository', return_value=cli.REPO), \
                patch.object(cli, 'pull_requests', return_value=[pr]) as github, \
                patch.object(cli, 'api', return_value=details), patch.object(cli, 'network_git'), \
                patch.object(cli, 'watch'), patch.object(cli, 'check') as check:
            cli.submit(args)
            check.assert_not_called()
            self.assertEqual(github.call_count, 1, 'Only PR discovery is needed; no second PR creation')
            self.assertEqual(cli.read_state(self.root)['submission']['pr'], 12)

    def test_two_commands_cannot_reset_the_same_checker_concurrently(self):
        with cli.repository_lock(self.root):
            with self.assertRaisesRegex(cli.UserError, 'Another ForShor command'):
                with cli.repository_lock(self.root):
                    self.fail('A second command entered the checker')

    def closed_pr_iteration(self, edit):
        git(self.root, 'switch', '-c', 'submission/accepted')
        (self.root / cli.POLICY).write_text('accepted table\n')
        git(self.root, 'add', cli.POLICY)
        git(self.root, 'commit', '-m', 'accepted table')
        accepted_head = git(self.root, 'rev-parse', 'HEAD')
        if edit:
            (self.root / cli.POLICY).write_text('next table\n')
            if edit == 'committed':
                git(self.root, 'add', cli.POLICY)
                git(self.root, 'commit', '-m', 'next table')
        cli.write_state(self.root, {'checked': {'base': self.base, 'digest': cli.fingerprint(self.root, self.base)}})
        pr = {'number': 12, 'url': 'https://github.com/example/pull/12', 'headRefOid': accepted_head, 'state': 'CLOSED'}
        def details(_):
            return {'state': 'closed' if not edit else 'open',
                    'head': {'sha': git(self.root, 'rev-parse', 'HEAD'), 'repo': {'full_name': cli.REPO}},
                    'base': {'ref': 'main', 'repo': {'full_name': cli.REPO}}}
        original_run = cli.run
        creations = []
        def run(args, **kwargs):
            if args[:3] == ['gh', 'pr', 'create']:
                creations.append(args)
                return SimpleNamespace(stdout='https://github.com/example/pull/13\n')
            return original_run(args, **kwargs)
        def github(*args):
            return {'login': 'test', 'id': 1} if args == ('api', 'user') else [pr]
        args = argparse.Namespace(watch=False, json=False, timeout=1, title='test')
        with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=self.root), \
                patch.object(cli, 'refresh_base', return_value=self.base), patch.object(cli, 'lane_loads', return_value=[0, 0, 0, 0]), \
                patch.object(cli, 'submission_repository', return_value=cli.REPO), patch.object(cli, 'pull_requests', return_value=[pr]), \
                patch.object(cli, 'gh_json', side_effect=github), patch.object(cli, 'run', side_effect=run), \
                patch.object(cli, 'api', side_effect=details), patch.object(cli, 'network_git') as push, \
                patch.object(cli, 'watch'), patch.object(cli, 'check') as check:
            cli.submit(args)
            check.assert_not_called()
        submission = cli.read_state(self.root)['submission']
        self.assertEqual(submission['pr'], 13 if edit else 12)
        self.assertEqual(len(creations), 1 if edit else 0)
        if edit:
            self.assertNotEqual(submission['branch'], 'submission/accepted')
            self.assertNotIn('HEAD:refs/heads/submission/accepted', push.call_args.args)
        else:
            self.assertEqual(submission['branch'], 'submission/accepted')

    def test_new_working_table_after_closed_pr_creates_new_branch_and_pr(self):
        self.closed_pr_iteration('working')

    def test_new_committed_table_after_closed_pr_creates_new_branch_and_pr(self):
        self.closed_pr_iteration('committed')

    def test_unchanged_accepted_submission_reuses_closed_pr_for_status(self):
        self.closed_pr_iteration(None)

    def test_fork_submission_pushes_only_to_fork_and_binds_the_pr_to_it(self):
        # Real commits and a real Git push: the upstream bare repository must
        # remain unchanged even though the test participant can write locally.
        upstream = self.root.parent / (self.root.name + '-upstream.git')
        fork = self.root.parent / (self.root.name + '-fork.git')
        self.addCleanup(lambda: __import__('shutil').rmtree(upstream))
        self.addCleanup(lambda: __import__('shutil').rmtree(fork))
        subprocess.run(['git', 'clone', '--quiet', '--bare', str(self.root), str(upstream)], check=True)
        subprocess.run(['git', 'clone', '--quiet', '--bare', str(upstream), str(fork)], check=True)
        self.policy()
        (self.root / cli.SUMMARY).write_text('Explanation, retained as text.\n')
        cli.write_state(self.root, {'checked': {'base': self.base, 'digest': cli.fingerprint(self.root, self.base)}})
        source_repo = 'participant/forshor-submissions'
        calls = []
        def push(root, *args):
            self.assertEqual(args[:2], ('push', f'https://github.com/{source_repo}.git'))
            return git(root, 'push', str(fork), args[-1])
        original_run = cli.run
        def run(args, **kwargs):
            if args[:3] == ['gh', 'pr', 'create']:
                calls.append(args)
                return SimpleNamespace(stdout='https://github.com/zapatacomputing/forshor-submissions/pull/99\n')
            if args[:3] == ['gh', 'api', 'user']:
                return SimpleNamespace(stdout=json.dumps({'login': 'participant', 'id': 1}), returncode=0)
            if args[0] == 'gh':
                self.fail(f'Unexpected network command in fork test: {args}')
            return original_run(args, **kwargs)
        def pr(_):
            return {'head': {'sha': git(self.root, 'rev-parse', 'HEAD'), 'repo': {'full_name': source_repo}},
                    'base': {'ref': 'main', 'repo': {'full_name': cli.REPO}}}
        args = argparse.Namespace(watch=False, json=False, timeout=1, title='Test public submission')
        with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=self.root), \
                patch.object(cli, 'refresh_base', return_value=self.base), patch.object(cli, 'lane_loads', return_value=[0, 0, 0, 0]), \
                patch.object(cli, 'submission_repository', return_value=source_repo), \
                patch.object(cli, 'pull_requests', return_value=[]), patch.object(cli, 'api', side_effect=pr), \
                patch.object(cli, 'network_git', side_effect=push), patch.object(cli, 'watch'), \
                patch.object(cli, 'run', side_effect=run):
            cli.submit(args)
        state = cli.read_state(self.root)['submission']
        self.assertEqual(state['repository'], source_repo)
        self.assertEqual(git(fork, 'show', f'{state["branch"]}:{cli.POLICY}'), (self.root / cli.POLICY).read_text().strip())
        self.assertEqual(git(fork, 'show', f'{state["branch"]}:{cli.SUMMARY}'), 'Explanation, retained as text.')
        self.assertEqual(git(upstream, 'for-each-ref', '--format=%(refname)'), 'refs/heads/main')
        self.assertEqual(git(upstream, 'rev-parse', 'main'), self.base)
        self.assertEqual(calls[0][calls[0].index('--head') + 1], f'participant:{state["branch"]}')


class LaneChoice(unittest.TestCase):
    """A new submission branch takes the least-loaded of the four hosted queue lanes; scheduling never fails a submit."""
    BRANCH = re.compile(r'^submission/q[0-3]/\d{8}-\d{6}-[0-9a-f]{8}$')

    @staticmethod
    def runs(*items):
        return {'workflow_runs': [{'status': status, 'head_branch': branch} for status, branch in items]}

    def branch(self, nibble='0', **patches):
        with patch.object(cli.uuid, 'uuid4', return_value=SimpleNamespace(hex='0123456789abcde' + nibble)), \
                patch.object(cli, 'api', **patches) as api:
            return cli.submission_branch(), api

    def test_the_least_loaded_lane_is_chosen(self):
        busy = self.runs(*[('in_progress', 'submission/q3/a')] * 3, ('queued', 'submission/q1/b'), ('queued', 'submission/q2/c'), ('queued', 'submission/q2/d'))
        for nibble in '0123456789abcdef':   # lanes 3, 1, 2 hold 3, 1, 2 runs and q0 none: every random draw lands on q0
            branch, api = self.branch(nibble, return_value=busy)
            self.assertTrue(branch.startswith('submission/q0/'), (nibble, branch))
        api.assert_called_once_with('actions/workflows/table-generation-submission.yml/runs?event=pull_request&per_page=100')

    def test_only_unfinished_runs_count_and_an_unmatched_branch_is_lane_zero_like_the_workflow(self):
        runs = self.runs(('completed', 'submission/q0/done'), ('completed', 'submission/q0/done2'), ('in_progress', 'someone/hand-named'), ('queued', 'submission/q1/x'),
                         ('queued', 'submission/q2/y'), ('queued', 'submission/q4/not-a-lane'), ('waiting', 'submission/q3x/also-not'))
        with patch.object(cli, 'api', return_value=runs):
            self.assertEqual(cli.lane_loads(), [3, 1, 1, 0])        # q0: the hand-named, q4 and q3x branches fall to the workflow's default group
            self.assertTrue(self.branch('0', return_value=runs)[0].startswith('submission/q3/'))   # q3 is the only empty lane

    def test_ties_are_broken_by_the_random_identifier_among_the_quietest_lanes_only(self):
        runs = self.runs(('queued', 'submission/q0/a'), ('queued', 'submission/q3/b'))
        lanes = {self.branch(nibble, return_value=runs)[0][12] for nibble in '0123456789abcdef'}
        self.assertEqual(lanes, {'1', '2'})

    def test_with_no_queue_anywhere_the_choice_is_the_old_random_lane(self):
        for nibble in '0123456789abcdef':
            for runs in (self.runs(), self.runs(('completed', 'submission/q2/x'))):
                self.assertEqual(self.branch(nibble, return_value=runs)[0][12], str(int(nibble, 16) % 4))

    def test_any_failure_to_read_the_queue_falls_back_to_the_random_lane(self):
        for failure in ({'side_effect': cli.UserError('gh failed')}, {'side_effect': OSError('no network')}, {'side_effect': ValueError('bad json')},
                        {'return_value': {}}, {'return_value': []}, {'return_value': {'workflow_runs': [{'head_branch': 'submission/q1/x'}]}}, {'return_value': {'workflow_runs': None}}):
            with self.subTest(failure=failure):
                branch, _ = self.branch('7', **failure)
                self.assertTrue(branch.startswith('submission/q3/'), branch)     # 0x7 % 4 == 3, today's choice

    def test_the_branch_name_keeps_the_shape_the_workflow_routes_on(self):
        for nibble in '0123456789abcdef':
            self.assertRegex(self.branch(nibble, return_value=self.runs())[0], self.BRANCH)
        workflow = (Path(__file__).parents[1] / cli.VERIFIER).read_text()
        for lane in '123':
            self.assertIn(f"startsWith(github.head_ref, 'submission/q{lane}/')", workflow)


class ForkRouting(unittest.TestCase):
    FORK = {'full_name': 'participant/forshor-submissions', 'fork': True,
            'parent': {'full_name': cli.REPO}, 'source': {'full_name': cli.REPO}}

    def test_public_maintainer_also_uses_fork_without_requesting_upstream_write(self):
        with patch.object(cli, 'github_repository', side_effect=[{'private': False, 'permissions': {'push': True}}, self.FORK]), \
                patch.object(cli, 'gh_json', return_value={'login': 'participant'}), patch.object(cli, 'run') as run:
            self.assertEqual(cli.submission_repository(Path('.')), self.FORK['full_name'])
            run.assert_not_called()

    def test_missing_fork_is_created_without_cloning_or_changing_remotes(self):
        with patch.object(cli, 'github_repository', side_effect=[{'private': False}, None, self.FORK]), \
                patch.object(cli, 'gh_json', return_value={'login': 'participant'}), patch.object(cli, 'run') as run:
            self.assertEqual(cli.submission_repository(Path('.')), self.FORK['full_name'])
            run.assert_called_once_with(['gh', 'repo', 'fork', cli.REPO, '--clone=false'])

    def test_an_unrelated_existing_repository_cannot_be_used_or_overwritten(self):
        with patch.object(cli, 'github_repository', side_effect=[{'private': False}, {'fork': False, 'full_name': self.FORK['full_name']}]), \
                patch.object(cli, 'gh_json', return_value={'login': 'participant'}), patch.object(cli, 'run') as run:
            with self.assertRaisesRegex(cli.UserError, 'not your fork'):
                cli.submission_repository(Path('.'))
            run.assert_not_called()

    def test_private_staging_writer_retains_existing_route(self):
        with patch.object(cli, 'github_repository', return_value={'private': True, 'permissions': {'push': True}}), \
                patch.object(cli, 'gh_json') as github:
            self.assertEqual(cli.submission_repository(Path('.')), cli.REPO)
            github.assert_not_called()

    def test_a_private_read_only_participant_does_not_get_upstream_write(self):
        with patch.object(cli, 'github_repository', side_effect=[{'private': True, 'permissions': {'push': False}}, None]), \
                patch.object(cli, 'gh_json', return_value={'login': 'participant'}), \
                patch.object(cli, 'run', side_effect=cli.UserError('Private forks are disabled')):
            with self.assertRaisesRegex(cli.UserError, 'Private forks are disabled'):
                cli.submission_repository(Path('.'))

    def test_api_denial_is_not_treated_as_a_missing_fork(self):
        response = SimpleNamespace(returncode=1, stdout=json.dumps({'status': '403'}))
        with patch.object(cli, 'run', return_value=response):
            with self.assertRaisesRegex(cli.UserError, 'Could not inspect'):
                cli.github_repository(self.FORK['full_name'], missing_ok=True)
        response.stdout = json.dumps({'status': '404'})
        with patch.object(cli, 'run', return_value=response):
            self.assertIsNone(cli.github_repository(self.FORK['full_name'], missing_ok=True))

    def test_verifier_fetch_is_fixed_even_when_origin_is_a_fork(self):
        with patch.object(cli, 'network_git') as fetch, patch.object(cli, 'git', return_value='trusted-main'):
            self.assertEqual(cli.refresh_base(Path('.')), 'trusted-main')
        self.assertEqual(fetch.call_args.args[1:4], ('fetch', '--no-tags', f'https://github.com/{cli.REPO}.git'))
        self.assertIn('refs/remotes/forshor-upstream/main', fetch.call_args.args[-1])

    def test_repository_accepts_a_verified_github_fork_and_refuses_lookalikes(self):
        def check(origin, details):
            with patch.object(cli, 'run', return_value=SimpleNamespace(returncode=0, stdout='/tmp/checkout\n')), \
                    patch.object(cli, 'git', return_value=origin), patch.object(cli, 'github_repository', return_value=details):
                return cli.repository()
        self.assertEqual(check(f'https://github.com/{self.FORK["full_name"]}.git', self.FORK), Path('/tmp/checkout').resolve())
        for origin, details in [(f'https://github.com/{self.FORK["full_name"]}.git', {'fork': False}),
                                (f'https://github.com.evil/{cli.REPO}', self.FORK),
                                (f'https://token@github.com/{cli.REPO}', self.FORK)]:
            with self.assertRaises(cli.UserError):
                check(origin, details)

    def test_pr_discovery_filters_out_another_forks_identically_named_branch(self):
        def pr(name, number):
            return {'number': number, 'html_url': f'https://github.com/example/pull/{number}', 'state': 'open',
                    'head': {'sha': 'a' * 40, 'repo': {'full_name': name} if name else None}}
        with patch.object(cli, 'gh_json', return_value=[[pr('other/forshor-submissions', 1)], [pr(self.FORK['full_name'], 2), pr(None, 3)]]) as gh:
            records = cli.pull_requests('submission/test', self.FORK['full_name'])
        self.assertEqual([r['number'] for r in records], [2])
        self.assertIn('head=participant%3Asubmission%2Ftest', gh.call_args.args[3])

    def test_status_accepts_only_the_recorded_fork_and_exact_commit(self):
        pr = {'head': {'sha': 'a' * 40, 'repo': {'full_name': self.FORK['full_name']}},
              'base': {'ref': 'main', 'repo': {'full_name': cli.REPO}}}
        cli.validate_pr(pr, 'a' * 40, self.FORK['full_name'])
        for head, repo in [('b' * 40, self.FORK['full_name']), ('a' * 40, 'other/forshor-submissions')]:
            with self.assertRaises(cli.UserError):
                cli.validate_pr(pr, head, repo)


class PublicationIdentity(unittest.TestCase):
    def setUp(self):
        self.submission = {'pr': 12, 'head': 'a' * 40, 'url': 'https://github.com/example/pull/12'}
        self.verifier = {'id': 123, 'run_attempt': 2, 'head_sha': 'a' * 40, 'html_url': 'https://github.com/example/actions/runs/123'}
        self.source = {'run': dict(self.verifier), 'pr': {'number': 12, 'headSha': 'a' * 40}}
        self.publisher = {'id': 456, 'run_attempt': 1, 'conclusion': 'success', 'html_url': 'https://github.com/example/actions/runs/456'}

    def test_receipt_must_match_verifier_attempt_pr_and_commit(self):
        self.assertTrue(cli.publication_matches(self.source, self.submission, self.verifier))
        for section, key, value in [('run', 'id', 999), ('run', 'run_attempt', 1),
                                    ('run', 'head_sha', 'b' * 40), ('pr', 'number', 13),
                                    ('pr', 'headSha', 'b' * 40)]:
            with self.subTest(key=key):
                altered = json.loads(json.dumps(self.source))
                altered[section][key] = value
                self.assertFalse(cli.publication_matches(altered, self.submission, self.verifier))

    def test_unrelated_success_does_not_mean_our_submission_published(self):
        self.source['pr']['number'] = 88
        self.assertIsNone(cli.publication_result(self.publisher, self.source, {'snapshotId': 'c' * 64}, self.submission, self.verifier))

    def test_success_without_a_receipt_is_not_publication(self):
        with self.assertRaisesRegex(cli.UserError, 'without a publication receipt'):
            cli.publication_result(self.publisher, self.source, None, self.submission, self.verifier)

    def test_replay_flag_must_be_boolean(self):
        for value in ('false', 'true', 1, 0, None):
            with self.subTest(value=value), self.assertRaisesRegex(cli.UserError, 'without a publication receipt'):
                receipt = {'alreadyPublished': value, 'snapshotId': 'c' * 64}
                cli.publication_result(self.publisher, self.source, receipt, self.submission, self.verifier)
        receipt = {'alreadyPublished': False, 'snapshotId': 'c' * 64}
        result = cli.publication_result(self.publisher, self.source, receipt, self.submission, self.verifier)
        self.assertIs(result['alreadyPublished'], False)

    def test_invalid_snapshot_or_refusal_is_not_publication(self):
        for receipt in (['published'], {'alreadyPublished': 'false'}, {'snapshotId': int('1' * 64)},
                        {'refused': True, 'snapshotId': 'c' * 64}, {'alreadyPublished': True, 'snapshotId': 'invalid'}):
            with self.subTest(receipt=receipt), self.assertRaisesRegex(cli.UserError, 'without a publication receipt'):
                cli.publication_result(self.publisher, self.source, receipt, self.submission, self.verifier)

    def test_unrelated_or_incomplete_source_records_are_ignored(self):
        for source in (None, [], dict(self.source, run=None), dict(self.source, pr=[])):
            with self.subTest(source=source):
                self.assertIsNone(cli.publication_result(self.publisher, source, None, self.submission, self.verifier))

    def test_boolean_attempt_cannot_stand_in_for_first_run(self):
        source = dict(self.source, run=dict(self.source['run'], run_attempt=True))
        self.assertFalse(cli.publication_matches(source, self.submission, dict(self.verifier, run_attempt=1)))

    def test_a_failed_hosted_verification_does_not_blame_the_submission(self):
        message = cli.hosted_failure({'conclusion': 'failure', 'html_url': self.verifier['html_url']})
        self.assertIn(self.verifier['html_url'], message)
        self.assertIn('Verification could not complete (not a verdict on your policy)', message)
        self.assertIn('without a result the checker can read', message)
        self.assertNotIn('did not pass', message)
        self.assertIn('hosted environment', message)
        self.assertIn('./forshor check', message)
        self.assertNotIn('Fix the submission', message)

    def test_a_publication_that_did_not_finish_reads_as_the_notifier_words_it(self):
        self.publisher['conclusion'] = 'failure'
        with self.assertRaises(cli.UserError) as caught:
            cli.publication_result(self.publisher, self.source, None, self.submission, self.verifier)
        message = str(caught.exception)
        sentence = 'The accepted verification is reused: a maintainer re-runs the Publish Verified Results run; Lean does not run again.'
        self.assertTrue(message.startswith('Publication could not complete. This is not a verdict on your policy.'), message)
        self.assertIn(sentence, message)
        self.assertIn('nothing for you to change', message)
        for text in ('Rejected', 'Verification could not complete', 'push', 'reopen', 'Publication failed'):
            self.assertNotIn(text, message)
        if shutil.which('node'):                                  # the notifier says the same thing in the same words
            script = "const n = require('./scripts/ci/notify_submitters.js');" \
                     "console.log(n.buildComment({ outcome: 'incomplete', cause: 'publication', login: 'x', headSha: 'a'.repeat(40), runUrl: 'https://example.test/r', reason: 'stopped' }));"
            body = subprocess.run(['node', '-e', script], cwd=Path(__file__).parents[1], text=True, capture_output=True, check=True).stdout
            self.assertIn(sentence, body)
            self.assertIn('### Publication could not complete', body)
            self.assertIn('This is not a verdict on your policy.', body)

    def test_failed_publication_directs_recovery_to_publisher_not_lean(self):
        self.publisher['conclusion'] = 'failure'
        with self.assertRaisesRegex(cli.UserError, 'Publication could not complete. This is not a verdict on your policy.*The accepted verification is reused: a maintainer re-runs the Publish Verified Results run; Lean does not run again'):
            cli.publication_result(self.publisher, self.source, None, self.submission, self.verifier)

    def duplicate_receipt(self, **over):
        found = {'policyId': 'e' * 40, 'login': 'tester', 'pull': 92, 'createdAt': '2026-11-15T14:50:23Z', 'sameParticipant': True}
        found.update(over)
        return {'refused': True, 'stage': 'duplicate', 'reason': 'x', 'duplicateOf': found}

    def test_a_repeated_policy_is_reported_as_such_not_as_a_failed_publication(self):
        self.publisher['conclusion'] = 'failure'
        with self.assertRaises(cli.UserError) as caught:
            cli.publication_result(self.publisher, self.source, self.duplicate_receipt(), self.submission, self.verifier)
        message = str(caught.exception)
        self.assertIn('already submitted this exact policy', message)
        self.assertIn('#92', message)
        self.assertIn('2026-11-15', message)
        self.assertNotIn('Publication failed', message)

    def test_stale_verification_receipt_directs_author_to_new_pr(self):
        self.publisher['conclusion'] = 'failure'
        stale = {'schema': 'forshor.publication-stale/v1'}
        with self.assertRaises(cli.UserError) as caught:
            cli.publication_result(self.publisher, self.source, None, self.submission, self.verifier, stale=stale)
        message = str(caught.exception)
        self.assertIn('Verification out of date', message)
        self.assertIn('open a new submission pull request', message.lower())
        self.assertNotIn('nothing for you to change', message)

    def test_non_duplicate_publisher_refusal_reports_reason_without_false_retry_advice(self):
        self.publisher['conclusion'] = 'failure'
        refusal = {'refused': True, 'stage': 'format', 'reason': 'R:budget: allowances exceed pool'}
        with self.assertRaises(cli.UserError) as caught:
            cli.publication_result(self.publisher, self.source, refusal, self.submission, self.verifier)
        message = str(caught.exception)
        self.assertIn('Publication refused (stage: format)', message)
        self.assertIn('R:budget: allowances exceed pool', message)
        self.assertNotIn('nothing for you to change', message)
        self.assertNotIn('rerun', message)

    def test_a_repeat_the_rules_refuse_for_another_participant_does_not_say_you_did_it(self):
        self.publisher['conclusion'] = 'failure'
        with self.assertRaises(cli.UserError) as caught:
            cli.publication_result(self.publisher, self.source, self.duplicate_receipt(sameParticipant=False), self.submission, self.verifier)
        self.assertIn('already published', str(caught.exception))
        self.assertNotIn('you already submitted', str(caught.exception))

    def test_a_malformed_duplicate_receipt_falls_back_to_the_ordinary_failure(self):
        self.publisher['conclusion'] = 'failure'
        for bad in ({'policyId': 'zz'}, {'pull': 'x'}, {'pull': -1}, {'createdAt': '\x1b[2Jboo'}):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(cli.UserError, 'Publication could not complete'):
                    cli.publication_result(self.publisher, self.source, self.duplicate_receipt(**bad), self.submission, self.verifier)

    def test_completed_replay_is_a_success_without_a_new_snapshot(self):
        result = cli.publication_result(self.publisher, self.source, {'alreadyPublished': True}, self.submission, self.verifier)
        self.assertEqual(result['stage'], 'published')
        self.assertTrue(result['alreadyPublished'])

    def test_a_policy_publication_names_its_row_and_boards_and_is_matched_the_same_way(self):
        receipt = {'schema': 'forshor.publication/v2', 'kind': 'policy', 'snapshotId': 'd' * 64, 'name': 'tester_sub3', 'boards': ['full', 'pp']}
        result = cli.publication_result(self.publisher, self.source, receipt, self.submission, self.verifier)
        self.assertEqual((result['stage'], result['kind'], result['name'], result['boards']), ('published', 'policy', 'tester_sub3', ['full', 'pp']))
        self.assertEqual(result['snapshotId'], 'd' * 64)
        self.assertTrue(result['submission'].endswith('/#results'), 'a policy is looked at on the page, not in the archive branch')
        self.source['pr']['number'] = 88
        self.assertIsNone(cli.publication_result(self.publisher, self.source, receipt, self.submission, self.verifier), 'another PR\'s receipt is not ours')
        self.source['pr']['number'] = 12
        with self.assertRaisesRegex(cli.UserError, 'without a publication receipt'):
            cli.publication_result(self.publisher, self.source, dict(receipt, snapshotId='nope'), self.submission, self.verifier)

    def test_an_older_receipt_still_reads_as_before(self):
        result = cli.publication_result(self.publisher, self.source, {'snapshotId': 'c' * 64}, self.submission, self.verifier)
        self.assertNotIn('kind', result)
        self.assertIn('submission-results/results/policies/', result['submission'])

    def test_pr_moved_to_another_head_is_superseded(self):
        with self.assertRaisesRegex(cli.UserError, 'another commit'):
            cli.validate_pr({'head': {'sha': 'b' * 40}}, 'a' * 40)

    def run_status(self, artifacts):
        """Exercise argument parsing, receipt downloads and disk state; replace only the GitHub boundary."""
        head = self.submission['head']
        repo = {'full_name': cli.REPO}
        pr = {'head': {'sha': head, 'repo': repo}, 'base': {'ref': 'main', 'repo': repo}}
        verification = dict(self.verifier, path=cli.VERIFIER, event='pull_request', status='completed',
                            conclusion='success', created_at='2026-01-01T00:00:00Z')
        publishers = [dict(self.publisher, id=identifier, event='workflow_run', path=cli.PUBLISHER,
                           status='completed') for identifier in artifacts]
        responses = {f'pulls/{self.submission["pr"]}': pr,
                     f'actions/workflows/table-generation-submission.yml/runs?head_sha={head}&event=pull_request&per_page=100':
                         {'workflow_runs': [verification]}}
        for identifier in artifacts:
            responses[f'actions/runs/{identifier}/artifacts?per_page=100'] = {
                'artifacts': [{'name': f'publication-{identifier}-1', 'expired': False}]}
        original_run = cli.run

        def download(args, **kwargs):
            if args[0] != 'gh':
                return original_run(args, **kwargs)
            self.assertEqual(args[:3], ['gh', 'run', 'download'])
            source, receipt = artifacts[int(args[3])]
            folder = Path(args[args.index('--dir') + 1])
            (folder / 'publication-source.json').write_text(json.dumps(source))
            if receipt is not None:
                (folder / 'publication-result.json').write_text(receipt)

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            git(root, 'init', '-b', 'main')
            cli.write_state(root, {'submission': self.submission})
            with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=root), \
                    patch.object(cli, 'api', side_effect=responses.__getitem__), \
                    patch.object(cli, 'gh_json', return_value=[{'workflow_runs': publishers}]), \
                    patch.object(cli, 'run', side_effect=download), \
                    patch('sys.stdout', new_callable=io.StringIO) as out, patch('sys.stderr', new_callable=io.StringIO) as err:
                code = cli.main(['status', '--json'])
            return code, out.getvalue(), err.getvalue(), cli.read_state(root)

    def test_status_ignores_another_pr_before_decoding_its_receipt(self):
        unrelated = dict(self.source, pr=dict(self.source['pr'], number=88))
        receipt = json.dumps({'snapshotId': 'c' * 64})
        code, out, err, state = self.run_status({457: (unrelated, '{'), 456: (self.source, receipt)})
        self.assertEqual(code, 0, err)
        self.assertEqual(state['published'], json.loads(out.splitlines()[-1]))
        self.assertEqual(state['published']['snapshotId'], 'c' * 64)

    def test_status_does_not_fall_back_after_a_broken_matching_receipt(self):
        prior = json.dumps({'snapshotId': 'c' * 64})
        for invalid in ('{', None, json.dumps({'failed': True, 'snapshotId': 'c' * 64}),
                        json.dumps({'schema': cli.PUBLICATION_V2, 'kind': 'policy',
                                               'boards': [None], 'snapshotId': 'e' * 64})):
            with self.subTest(invalid=invalid):
                code, out, err, state = self.run_status({457: (self.source, invalid), 456: (self.source, prior)})
                self.assertEqual(code, 1)
                self.assertIn('without a publication receipt', err)
                self.assertNotIn('Published', out)
                self.assertEqual(state, {'submission': self.submission})

    def test_status_persists_replay_without_inventing_a_snapshot(self):
        receipt = json.dumps({'schema': cli.PUBLICATION_V2, 'kind': 'policy', 'alreadyPublished': True,
                              'evaluationKey': 'e' * 64, 'policy': {'headSha': self.submission['head'], 'pull': 12}})
        code, out, err, state = self.run_status({456: (self.source, receipt)})
        self.assertEqual(code, 0, err)
        self.assertIsNone(state['published']['snapshotId'])
        self.assertEqual(state['published'], json.loads(out.splitlines()[-1]))
        self.assertTrue(state['published']['alreadyPublished'])

    def test_status_rejects_a_policy_receipt_for_another_commit_or_pr(self):
        policy = {'headSha': self.submission['head'], 'pull': self.submission['pr']}
        for other in (dict(policy, headSha='b' * 40), dict(policy, pull=88), {}, None):
            with self.subTest(other=other):
                receipt = {'schema': cli.PUBLICATION_V2, 'kind': 'policy', 'snapshotId': 'e' * 64, 'policy': other}
                code, out, err, state = self.run_status({456: (self.source, json.dumps(receipt))})
                self.assertEqual(code, 1)
                self.assertIn('without a publication receipt', err)
                self.assertNotIn('Published', out)
                self.assertNotIn('published', state)

    def test_status_recognizes_main_workflow_dispatch_recovery_after_failed_workflow_run(self):
        head = self.submission['head']
        repo = {'full_name': cli.REPO}
        pr = {'head': {'sha': head, 'repo': repo}, 'base': {'ref': 'main', 'repo': repo}}
        verification = dict(self.verifier, path=cli.VERIFIER, event='pull_request', status='completed',
                            conclusion='success', created_at='2026-01-01T00:00:00Z')
        failed = dict(self.publisher, id=456, event='workflow_run', path=cli.PUBLISHER,
                      status='completed', conclusion='failure', head_branch='main')
        recovered = dict(self.publisher, id=457, event='workflow_dispatch', path=cli.PUBLISHER,
                         status='completed', conclusion='success', head_branch='main',
                         html_url='https://github.com/example/actions/runs/457')
        receipt = {'schema': cli.PUBLICATION_V2, 'kind': 'policy', 'snapshotId': 'd' * 64,
                   'name': 'ssenge_sub1', 'boards': ['full', 'pp'],
                   'policy': {'headSha': head, 'pull': self.submission['pr']}}
        artifacts = {456: (self.source, None), 457: (self.source, json.dumps(receipt))}
        responses = {
            f'pulls/{self.submission["pr"]}': pr,
            f'actions/workflows/table-generation-submission.yml/runs?head_sha={head}&event=pull_request&per_page=100':
                {'workflow_runs': [verification]},
            'actions/runs/456/artifacts?per_page=100': {'artifacts': [{'name': 'publication-456-1', 'expired': False}]},
            'actions/runs/457/artifacts?per_page=100': {'artifacts': [{'name': 'publication-457-1', 'expired': False}]},
        }
        original_run = cli.run

        def download(args, **kwargs):
            if args[0] != 'gh':
                return original_run(args, **kwargs)
            source, body = artifacts[int(args[3])]
            folder = Path(args[args.index('--dir') + 1])
            (folder / 'publication-source.json').write_text(json.dumps(source))
            if body is not None:
                (folder / 'publication-result.json').write_text(body)

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            git(root, 'init', '-b', 'main')
            cli.write_state(root, {'submission': self.submission})
            with patch.object(cli, 'authenticate'), patch.object(cli, 'repository', return_value=root), \
                    patch.object(cli, 'api', side_effect=responses.__getitem__), \
                    patch.object(cli, 'gh_json', return_value=[{'workflow_runs': [failed, recovered]}]) as gh, \
                    patch.object(cli, 'run', side_effect=download), \
                    patch('sys.stdout', new_callable=io.StringIO) as out, patch('sys.stderr', new_callable=io.StringIO) as err:
                code = cli.main(['status', '--json'])
            self.assertEqual(code, 0, err.getvalue())
            self.assertNotIn('event=workflow_run', gh.call_args.args[3])
            published = json.loads(out.getvalue().splitlines()[-1])
            self.assertEqual(published['stage'], 'published')
            self.assertEqual(published['publication'], recovered['html_url'])
            self.assertEqual(published['snapshotId'], 'd' * 64)

    def test_status_ignores_non_main_workflow_dispatch_publisher_runs(self):
        head = self.submission['head']
        repo = {'full_name': cli.REPO}
        pr = {'head': {'sha': head, 'repo': repo}, 'base': {'ref': 'main', 'repo': repo}}
        verification = dict(self.verifier, path=cli.VERIFIER, event='pull_request', status='completed',
                            conclusion='success', created_at='2026-01-01T00:00:00Z')
        untrusted = [
            dict(self.publisher, id=458, event='workflow_dispatch', path=cli.PUBLISHER,
                 status='completed', conclusion='success', head_branch='feature'),
            dict(self.publisher, id=459, event='workflow_dispatch', path=cli.PUBLISHER,
                 status='completed', conclusion='success'),
        ]
        responses = {
            f'pulls/{self.submission["pr"]}': pr,
            f'actions/workflows/table-generation-submission.yml/runs?head_sha={head}&event=pull_request&per_page=100':
                {'workflow_runs': [verification]},
        }
        with patch.object(cli, 'api', side_effect=responses.__getitem__), \
                patch.object(cli, 'gh_json', return_value=[{'workflow_runs': untrusted}]):
            outcome = cli.inspect_status(self.submission, set())
        self.assertEqual(outcome['stage'], 'Verification passed; waiting for resource estimation and publication')


class VerificationFeedback(unittest.TestCase):
    def setUp(self):
        self.submission = {'pr': 12, 'head': 'a' * 40, 'url': 'https://github.com/example/pull/12'}
        self.verification = {'id': 123, 'run_attempt': 2, 'path': cli.VERIFIER, 'event': 'pull_request',
                             'status': 'completed', 'conclusion': 'failure', 'html_url': 'https://github.com/example/actions/runs/123'}
        self.metadata = {'repository': cli.REPO, 'pr_number': '12', 'head_sha': 'a' * 40, 'run_id': '123', 'run_attempt': '2'}

    def failure(self, stage, detail):
        return cli.hosted_failure(self.verification, {'status': 'failure', 'checks': [{'name': stage, 'status': 'failure', 'details': detail}]})

    def test_source_rejection_explains_when_the_run_ended(self):
        message = self.failure('policy-source', 'Rejected: synthetic detail')
        self.assertIn('Rejected: submission not accepted (policy-source)', message)
        self.assertIn('The source check rejected the submission before compilation.', message)
        self.assertIn('synthetic detail', message)
        other = self.failure('source', 'Rejected: bad namespace')
        self.assertIn('Rejected: submission not accepted (source): bad namespace', other)
        self.assertNotIn('before compilation', other)

    def test_policy_source_tool_failure_is_not_a_rejection(self):
        detail = 'the verification could not complete (a tool failed, not a verdict on the policy): OSError: disk full'
        stopped = self.failure('policy-source', detail)
        self.assertTrue(stopped.startswith('Verification could not complete (not a verdict on your policy): OSError: disk full'))
        missing = cli.hosted_failure(self.verification, None)
        self.assertIn('without a result', missing)
        for message in (stopped, missing):
            self.assertIn('not a verdict on your policy', message)
            self.assertNotIn('Rejected:', message)
            self.assertNotIn('before compilation', message)

    @unittest.skipUnless(shutil.which('node'), 'Node is required to render PR comments')
    def test_source_rejection_comment_is_distinct_from_an_early_stop(self):
        script = """
            const notify = require('./scripts/ci/notify_submitters.js');
            const source = {run: {id: 123, run_attempt: 2, conclusion: 'failure'}, pr: {headSha: 'a'.repeat(40)}};
            function comment(name, details) {
                const result = {status: 'failure', checks: [{name, status: 'failure', details}]};
                return notify.compose({source, result});
            }
            console.log(JSON.stringify([
                comment('policy-source', 'Rejected: synthetic detail'),
                comment('policy-source', 'the verification could not complete (a tool failed, not a verdict on the policy): OSError: disk full'),
                notify.compose({source, result: null}),
                comment('source', 'Rejected: bad namespace'),
            ]));
        """
        output = subprocess.check_output(['node', '-e', script], cwd=Path(__file__).parents[1], text=True)
        rejected, stopped, missing, other = json.loads(output)
        self.assertIn('### Rejected: submission not accepted', rejected)
        self.assertIn('The source check (policy-source) rejected the submission before compilation.', rejected)
        self.assertIn('synthetic detail', rejected)
        self.assertIn('OSError: disk full', stopped)
        self.assertIn('without a result', missing)
        for message in (stopped, missing):
            self.assertIn('### Verification could not complete (not a verdict on your policy)', message)
            self.assertNotIn('Rejected:', message)
            self.assertNotIn('before compilation', message)
        self.assertIn('not a valid tree policy submission', other)
        self.assertNotIn('before compilation', other)

    def test_guard_stops_and_proof_failures_have_distinct_messages(self):
        for stage, detail, expected in (
            ('memory', 'killed: memory 12.04 GB > cap 12.0 GB', 'Stopped: memory limit reached'),
            ('replay', 'killed: memory 10.14 GB > cap 10.0 GB', 'Stopped: memory limit reached'),
            ('timeout', 'stage deadline', 'Stopped: time limit reached'),
            ('cert', 'killed: timeout 900 s', 'Stopped: time limit reached'),
            ('cert', 'type mismatch', 'Rejected: proof check failed (cert): type mismatch'),
            ('format', 'a policy needs at least one band', 'Rejected: submission not accepted (format): a policy needs at least one band'),
        ):
            with self.subTest(stage=stage, detail=detail):
                message = self.failure(stage, detail)
                self.assertIn(expected, message)
                self.assertIn(self.verification['html_url'], message)
                if 'Stopped' in expected:
                    self.assertIn('This is not a verdict on your policy.', message)
                    self.assertNotIn('fix it', message)
                    self.assertNotIn('Rejected', message)
                if 'memory' in expected:
                    self.assertIn("We're working towards supporting submissions that need more memory", message)

    def test_a_phrase_of_a_stop_inside_a_rejection_detail_cannot_make_it_a_stop(self):
        """Lean output and file text are participant-controlled: a limit or could-not-complete phrase anywhere but the start of a detail decides nothing."""
        prefix = 'the verification could not complete (not a verdict on the policy): '
        phrases = ('killed: memory 12.04 GB > cap 12.0 GB', 'killed: timeout 900 s', 'excessive memory consumption detected', prefix + 'time limit reached',
                   prefix + 'memory limit (16384 MB) reached', '[deterministic: running the same submission again gives the same result]', 'maximum recursion depth has been reached')
        for stage in ('forshor', 'widths', 'cert', 'replay', 'mirror', 'format'):
            for phrase in phrases:
                for detail in (f'error: {phrase}', f'type mismatch\n{phrase}\nat line 3', f' {phrase}'):
                    with self.subTest(stage=stage, detail=detail):
                        message = self.failure(stage, detail)
                        self.assertTrue(message.startswith('Rejected: '), message)
        # after the verifier's sentence, a limit phrase that does not start what follows it is not a limit; a note away from the start is not a deterministic mark
        for rest in ('the kernel said: memory limit (16384 MB) reached', 'error: time limit reached', 'killed: memory 12.04 GB > cap 12.0 GB', 'killed: timeout 900 s'):
            message = self.failure('widths', prefix + rest)
            self.assertNotIn('Stopped:', message, rest)
        self.assertTrue(self.failure('verification', 'OSError: x [deterministic: y]').startswith('Verification could not complete'))
        # the real signals still read as stops
        self.assertIn('Stopped: memory limit reached', self.failure('widths', prefix + 'memory limit (16384 MB) reached while checking'))
        self.assertIn('Stopped: time limit reached', self.failure('widths', prefix + 'time limit reached'))
        self.assertTrue(self.failure('verification', prefix + '[deterministic: y] x').startswith('Verification stopped (deterministic)'))
        # a note without the verifier's sentence before it is nothing
        self.assertTrue(self.failure('verification', '[deterministic: y] x').startswith('Verification could not complete'))

    def test_every_failure_class_reads_as_the_fault_table_says(self):
        prefix = 'the verification could not complete (not a verdict on the policy): '
        det = '[deterministic: running the same submission again gives the same result] '
        rows = (
            ('memory', 'killed: memory 1 GB > cap 1 GB', 'Stopped: memory limit reached. This is not a verdict on your policy.'),
            ('timeout', '', 'Stopped: time limit reached. This is not a verdict on your policy.'),
            ('verification', prefix + 'OSError: disk full', 'Verification could not complete (not a verdict on your policy): OSError: disk full.'),
            ('trees', 'no prepared trees', 'Verification could not complete (not a verdict on your policy): no prepared trees.'),
            ('harness', 'x', 'Verification could not complete (not a verdict on your policy): a time or resource limit was reached (harness)'),
            ('changed files', 'could not compare with the base commit', 'Verification could not complete (not a verdict on your policy): could not compare'),
            ('verification', prefix + det + 'the Python mirror disagrees', 'Verification stopped (deterministic): '),
            ('widths', 'a declared width is below the exact width', 'Rejected: proof check failed (widths): a declared width'),
            ('changed files', 'only TableGeneration/Submission/Policy.lean may change; also changed: x', 'Rejected: submission not accepted (changed files)'),
            ('something-new', 'x', 'Rejected: submission not accepted (something-new): x.'),
        )
        for stage, detail, expected in rows:
            with self.subTest(stage=stage, detail=detail):
                message = self.failure(stage, detail)
                self.assertTrue(message.startswith(expected), message)
                self.assertNotIn('nothing to change', message)
                if expected.startswith('Verification stopped'):
                    self.assertIn('do not retry unchanged', message)
        # every route's verdict and stop is read from the same first non-successful check, as the notifier does
        result = {'status': 'failure', 'checks': [{'name': 'changed files', 'status': 'success'}, {'name': 'widths', 'status': 'refused', 'details': 'x'}]}
        self.assertTrue(cli.hosted_failure(self.verification, result).startswith('Rejected: proof check failed (widths)'))

    def test_the_verifiers_prefix_and_note_are_not_repeated(self):
        prefix = 'the verification could not complete (not a verdict on the policy): '
        det = '[deterministic: running the same submission again gives the same result; it is not a verdict on the policy, report it to the maintainers] '
        self.assertEqual(self.failure('kernel', 'Rejected: Policy.lean:3:1: error: x'), 'Rejected: proof check failed (kernel): Policy.lean:3:1: error: x. Details: ' + self.verification['html_url'])
        self.assertTrue(self.failure('points', 'Rejected: a tree palette is outside the board envelope').startswith('Rejected: submission not accepted (points): a tree palette'))
        self.assertTrue(self.failure('widths', 'Rejected: Rejected: x').startswith('Rejected: proof check failed (widths): Rejected: x.'), 'only the verifier prefix, once')
        message = self.failure('verification', prefix + det + 'stage kernel: deterministic timeout')
        self.assertTrue(message.startswith('Verification stopped (deterministic): stage kernel: deterministic timeout. Running the same policy again gives the same stop'), message)
        self.assertNotIn('[deterministic', message)
        self.assertNotIn('nothing to change', message)

    def test_the_verifiers_could_not_complete_sentence_is_never_a_proof_failure(self):
        """The tree route names a check after its stage (full-qubits, widths, kernel...); the sentence, not the name, says it is not a verdict."""
        prefix = 'the verification could not complete (not a verdict on the policy): '
        recursion = 'the kernel did not confirm the widths the price uses: line 22: maximum recursion depth has been reached'
        det = '[deterministic: running the same submission again gives the same result; it is not a verdict on the policy, report it to the maintainers] '
        # The single stop table, the CLI half; scripts/test_notify_submitters.js asserts the same rows for the notifier.
        # (stop, check name, details, wording that must appear, wording that must not)
        table = (
            ('time limit', 'full-qubits', prefix + "time limit reached while proving the full board's qubit count", 'Stopped: time limit reached', 'deterministic'),
            ('memory limit', 'kernel', prefix + 'memory limit (16384 MB) reached while checking the submission', 'Stopped: memory limit reached', 'deterministic'),
            ('recursion depth, sentence only', 'widths', prefix + recursion, 'Verification could not complete (not a verdict on your policy): ' + recursion, 'deterministic'),
            ('recursion depth', 'verification', prefix + det + 'stage widths: ' + recursion, 'Verification stopped (deterministic): stage widths: ' + recursion, 'not a verdict on your policy'),
            ('toolchain', 'toolchain', prefix + 'OSError: No space left on device', 'Verification could not complete (not a verdict on your policy)', 'deterministic'),
            ('setup', 'setup', prefix + '--forshor-tree must name a built ForShor checkout with the tree route', 'Verification could not complete (not a verdict on your policy)', 'deterministic'),
            ('transient exception', 'verification', prefix + 'OSError: disk full', 'Verification could not complete (not a verdict on your policy)', 'deterministic'),
            ('band route tool failure', 'verification', 'the verification could not complete (a tool failed, not a verdict on the policy): x', 'Verification could not complete', 'deterministic'),
            ('mirror disagrees', 'verification', prefix + det + 'the Python mirror disagrees with the kernel-checked submission', 'Verification stopped (deterministic)', 'not a verdict on your policy'),
            ('no price', 'verification', prefix + det + 'ForShor printed no Lean-model price at the board width 2048', 'Verification stopped (deterministic)', 'not a verdict on your policy'),
            ('negative extra', 'verification', prefix + det + 'the price claims fewer qubits than the two operands', 'Verification stopped (deterministic)', 'not a verdict on your policy'),
            ('peak extras differ', 'verification', prefix + det + "the full board's peak extra differs between the exponent widths ({4095: 416, 4096: 417})", 'Verification stopped (deterministic)', 'not a verdict on your policy'),
            ('RecursionError', 'verification', prefix + det + 'RecursionError: maximum recursion depth exceeded', 'Verification stopped (deterministic)', 'not a verdict on your policy'),
            ('audit binding', 'verification', prefix + det + 'stage audit: the kernel did not bind the printed document to the submission', 'Verification stopped (deterministic)', 'not a verdict on your policy'),
            ('mirror (sentence only)', 'mirror', prefix + 'the Python mirror disagrees with the kernel-checked submission', 'Verification could not complete (not a verdict on your policy)', 'deterministic'),
        )
        for stop, stage, detail, expected, forbidden in table:
            with self.subTest(stop=stop):
                message = self.failure(stage, detail)
                self.assertIn(expected, message)
                self.assertNotIn(forbidden, message)
                self.assertNotIn('Rejected', message)
                self.assertNotIn('fix it', message)
                if forbidden == 'not a verdict on your policy':       # a deterministic stop never says "nothing to change"; it says not to retry unchanged
                    self.assertIn('do not retry unchanged', message)
                    self.assertNotIn('nothing to change', message)
        # Controls: a plain widths verdict, and a policy-authored copy of the sentence in the middle of a refusal, are still verdicts.
        for detail in ('a declared width is below the exact width', 'error: ' + prefix + 'time limit reached'):
            self.assertIn('Rejected: proof check failed (widths)', self.failure('widths', detail))
        # A kernel that did not confirm a claim is a verdict: the verifier says so with status `refused`, so the detail has no "could not complete" sentence.
        for stage in ('widths', 'qubits', 'full-qubits'):
            message = self.failure(stage, 'the kernel did not confirm the claim: error: decide failed')
            self.assertIn(f'Rejected: proof check failed ({stage})', message)
            self.assertNotIn('deterministic', message)

    def test_feedback_requires_the_exact_repository_commit_pr_run_and_attempt(self):
        result = {'status': 'failure', 'checks': [{'name': 'memory', 'status': 'failure'}], 'metadata': self.metadata}

        def download(args, **kwargs):
            self.assertIn('table-generation-submission-123-2', args)
            (Path(args[args.index('--dir') + 1]) / 'table-generation-submission-result.json').write_text(json.dumps(result))
            return SimpleNamespace(returncode=0)

        with patch.object(cli, 'run', side_effect=download):
            self.assertEqual(cli.verification_feedback(self.verification, self.submission), result)
            for key in self.metadata:
                with self.subTest(key=key):
                    result['metadata'] = dict(self.metadata, **{key: 'wrong'})
                    self.assertIsNone(cli.verification_feedback(self.verification, self.submission))
        with patch.object(cli, 'run', return_value=SimpleNamespace(returncode=1)):
            self.assertIsNone(cli.verification_feedback(self.verification, self.submission))

    def test_status_distinguishes_waiting_job_from_active_job(self):
        pr = {'head': {'sha': self.submission['head'], 'repo': {'full_name': cli.REPO}},
              'base': {'ref': 'main', 'repo': {'full_name': cli.REPO}}}
        self.verification.update(status='in_progress', conclusion=None)
        for state, expected in [('queued', 'Queued'), ('in_progress', 'Verifying')]:
            responses = [pr, {'workflow_runs': [self.verification]},
                         {'jobs': [{'name': 'Verify submission with Lean', 'status': state}]}]
            with self.subTest(state=state), patch.object(cli, 'api', side_effect=responses) as api:
                status = cli.inspect_status(self.submission, {})
                self.assertTrue(status['stage'].startswith(expected))
                self.assertEqual(api.call_args.args[0], 'actions/runs/123/attempts/2/jobs?per_page=100')

    def test_status_uses_failed_attempt_diagnostics(self):
        pr = {'head': {'sha': self.submission['head'], 'repo': {'full_name': cli.REPO}},
              'base': {'ref': 'main', 'repo': {'full_name': cli.REPO}}}
        feedback = {'status': 'failure', 'checks': [{'name': 'memory', 'status': 'failure'}]}
        with patch.object(cli, 'api', side_effect=[pr, {'workflow_runs': [self.verification]}]), \
                patch.object(cli, 'verification_feedback', return_value=feedback) as read:
            with self.assertRaisesRegex(cli.UserError, 'Stopped: memory limit reached'):
                cli.inspect_status(self.submission, {})
            read.assert_called_once_with(self.verification, self.submission)


@unittest.skipUnless(shutil.which('node'), 'node runs the notifier half of the contract')
class StopContract(unittest.TestCase):
    """The verifier words each fault once (`FAULT_SENTENCES` in scripts/policy_verifier.py: the limit and tool sentences, the deterministic note after the limit
    sentence, and the verdict prefix). `classify` in scripts/ci/notify_submitters.js and `stop_message` in `forshor` (distributed alone, so it cannot import
    them) read those sentences. Each fault is built here from the producer's CURRENT constants with a representative reason, made a check by the verifier's own
    `check`, `stop_detail` and `tree_stop_check`, and read by both consumers: rewording a sentence on one side without the other fails here instead of turning
    limit stops into rejections. NEEDS lane P's producer (FAULT_SENTENCES, stop_detail, tree_stop_check with a `fault`)."""
    ROOT = Path(__file__).parents[1]
    CLI_WORDS = {'memory': 'Stopped: memory limit reached', 'timed_out': 'Stopped: time limit reached',
                 'tool': 'Verification could not complete (not a verdict on your policy)', 'deterministic': 'Verification stopped (deterministic)'}

    @classmethod
    def setUpClass(cls):
        sys.path[:0] = [str(cls.ROOT / 'scripts'), str(cls.ROOT / 'evaluation')]
        import policy_verifier
        cls.pv = policy_verifier

    def detail(self, fault, text):
        return self.pv.stop_detail(fault, text)

    def rows(self):
        """(label, check name, detail, notifier cause or None for a verdict)."""
        d = self.detail
        recursion = 'stage widths: line 22: maximum recursion depth has been reached'
        return [
            ('memory limit', 'memory', d('limit', 'memory limit (16384 MB) reached while checking the submission'), 'memory'),
            ('time limit', 'timeout', d('limit', "time limit reached while proving the full board's qubit count"), 'timed_out'),
            ('time limit with the budget note', 'timeout', d('limit', 'time limit reached (Lean seconds by stage: kernel 44, audit 2.8; 2400 s elapsed of the 2400 s budget)'), 'timed_out'),
            ('limit sentence under a stage name', 'kernel', d('limit', 'memory limit (16384 MB) reached while checking the submission'), 'memory'),
            ('guard kill, named by stage', 'memory', 'killed: memory 12.04 GB > cap 12.0 GB', 'memory'),
            ('guard kill, named by stage', 'timeout', 'killed: timeout 900 s', 'timed_out'),
            ('tool failed', 'verification', d('tool', 'stage setup: the tree check exited with status 1'), 'tool'),
            ('tool failed, band route', 'verification', d('tool', 'could not start intake: x'), 'tool'),
            ('tool failed, any check name', 'widths', d('tool', 'x'), 'tool'),
            ('limit sentence only, no limit wording', 'verification', self.pv.FAULT_SENTENCES['limit'] + 'OSError: disk full', 'tool'),
            ('deterministic', 'verification', d('deterministic', 'stage kernel: deterministic timeout'), 'deterministic'),
            ('deterministic, mirror', 'verification', d('deterministic', 'stage mirror: the Python mirror disagrees with the kernel-checked submission'), 'deterministic'),
            ('deterministic, recursion depth', 'verification', d('deterministic', recursion), 'deterministic'),
            ('verdict', 'kernel', d('verdict', 'Policy.lean:3:1: error: type mismatch'), None),
            ('verdict, proof stage', 'widths', d('verdict', 'a declared width is below the exact width'), None),
        ]

    def tree_rows(self):
        """The same faults as the tree route's own results, whichever status they carry: (label, result, notifier cause or None)."""
        return [
            ('tree: limit, unverified (exit 3)', {'status': 'unverified', 'fault': 'limit', 'stage': 'full-qubits', 'check': 'timeout', 'detail': 'time limit reached'}, 'timed_out'),
            ('tree: memory, unverified', {'status': 'unverified', 'fault': 'limit', 'stage': 'kernel', 'check': 'memory', 'detail': 'memory limit (16384 MB) reached'}, 'memory'),
            ('tree: tool-failure (exit 2)', {'status': 'tool-failure', 'fault': 'tool', 'stage': 'audit', 'detail': 'stage audit: the audit run was interrupted'}, 'tool'),
            ('tree: deterministic tool-failure', {'status': 'tool-failure', 'fault': 'deterministic', 'stage': 'kernel', 'detail': 'stage kernel: deep recursion detected'}, 'deterministic'),
            ('tree: a result without the fault key', {'status': 'tool-failure', 'stage': 'toolchain', 'check': 'verification', 'detail': 'OSError: disk full'}, 'tool'),
            ('tree: refused', {'status': 'refused', 'fault': 'verdict', 'refused': True, 'stage': 'kernel', 'detail': 'Policy.lean:3:1: error: type mismatch'}, None),
        ]

    def hostile(self):
        """Details a participant can influence: every phrase of the contract in the middle of text that is a verdict."""
        fs = self.pv.FAULT_SENTENCES
        phrases = ['killed: memory 12.04 GB > cap 12.0 GB', 'killed: timeout 900 s', 'excessive memory consumption detected', fs['limit'] + 'time limit reached',
                   fs['limit'] + 'memory limit (16384 MB) reached', fs['tool'] + 'x', fs['deterministic'] + 'x', fs['deterministic'].strip(), 'maximum recursion depth has been reached']
        return [(f'{phrase!r} after {lead!r}', stage, self.detail('verdict', lead + phrase))
                for phrase in phrases for stage in ('forshor', 'widths', 'cert', 'kernel', 'mirror') for lead in ('error: ', 'type mismatch\n', ' ', '')]

    def read(self, results):
        """What the notifier (run by node on the result JSON) and the CLI make of each result: [(outcome, cause, CLI message)]."""
        script = "const n = require('./scripts/ci/notify_submitters.js'); const rows = JSON.parse(require('fs').readFileSync(0, 'utf8'));" \
                 "console.log(JSON.stringify(rows.map(r => n.classify({ conclusion: 'failure', result: r }))));"
        done = subprocess.run(['node', '-e', script], input=json.dumps(results), cwd=self.ROOT, text=True, capture_output=True, check=True)
        verification = {'conclusion': 'failure', 'html_url': 'https://github.com/example/actions/runs/1'}
        return [(c['outcome'], c.get('cause'), cli.hosted_failure(verification, r)) for c, r in zip(json.loads(done.stdout), results)]

    def checks(self, details):
        return [{'status': 'failure', 'checks': [self.pv.check(stage, False, detail)]} for stage, detail in details]

    def assert_read_as(self, cause, outcome, got_cause, message):
        if cause is None:                                     # a verdict: neither consumer calls it a stop
            self.assertEqual((outcome, got_cause), ('rejected', None))
            self.assertTrue(message.startswith('Rejected: '), message)
            self.assertNotIn('): Rejected: ', message)          # the verifier's prefix is not repeated
            return
        self.assertEqual((outcome, got_cause), ('incomplete', cause))
        self.assertTrue(message.startswith(self.CLI_WORDS[cause]), message)
        self.assertNotIn('Rejected', message)
        self.assertNotIn('[deterministic:', message)            # the verifier's note is not repeated
        if cause == 'deterministic':
            self.assertIn('do not retry unchanged', message)
            self.assertNotIn('nothing to change', message)
        if cause in ('memory', 'timed_out'):
            self.assertIn('This is not a verdict on your policy.', message)

    def test_every_sentence_the_verifier_builds_is_read_the_same_way_by_the_notifier_and_the_cli(self):
        rows = self.rows()
        for (label, *_, cause), seen in zip(rows, self.read(self.checks([(stage, detail) for _, stage, detail, _ in rows]))):
            with self.subTest(label):
                self.assert_read_as(cause, *seen)

    def test_the_tree_routes_own_results_are_read_the_same_way_whichever_status_they_carry(self):
        rows = self.tree_rows()
        for (label, _, cause), seen in zip(rows, self.read([{'status': 'failure', 'checks': [self.pv.tree_stop_check(got)]} for _, got, _ in rows])):
            with self.subTest(label):
                self.assert_read_as(cause, *seen)

    def test_the_verifiers_sentences_in_the_middle_of_a_detail_stay_verdicts_for_both_consumers(self):
        hostile = self.hostile()
        for (label, _, _), seen in zip(hostile, self.read(self.checks([(stage, detail) for _, stage, detail in hostile]))):
            with self.subTest(label):
                self.assert_read_as(None, *seen)

    def test_the_sentences_are_a_wire_format_not_prose(self):
        """A `forshor` copied onto someone's PATH (docs/CLI.md) keeps the sentences it shipped with and cannot be updated with the repository. Rewording them
        in all three files together still passes the contract above but makes every older copy read a limit stop as a rejection. To change one, make the
        consumers accept the old and the new text first, then edit this pin."""
        fs = self.pv.FAULT_SENTENCES
        self.assertEqual(fs['limit'], 'the verification could not complete (not a verdict on the policy): ')
        self.assertEqual(fs['tool'], 'the verification could not complete (a tool failed, not a verdict on the policy): ')
        self.assertTrue(fs['deterministic'].startswith(fs['limit'] + '[deterministic: '))
        self.assertEqual(fs['verdict'], 'Rejected: ')

    def classes(self):
        """{(label, check name): (outcome, cause, CLI message)} for the rows built from the producer's constants as they are now."""
        rows = self.rows()
        return {(label, stage): seen for (label, stage, _, _), seen in zip(rows, self.read(self.checks([(stage, detail) for _, stage, detail, _ in rows])))}

    def test_rewording_a_sentence_on_the_verifier_side_alone_is_caught(self):
        """Control: the contract is not vacuous. With one of the producer's sentences changed and the consumers untouched, the rows built from it read differently."""
        base = self.classes()
        mutations = (
            ('limit', 'the verification stopped early (not a verdict): ', {'limit sentence under a stage name', 'limit sentence only, no limit wording'}),
            ('tool', 'a tool failed: ', {'tool failed', 'tool failed, band route', 'tool failed, any check name'}),
            ('deterministic', 'the verification could not complete (not a verdict on the policy): [stopped: the same again] ', {'deterministic', 'deterministic, recursion depth'}),
            ('verdict', 'Refused: ', {'verdict', 'verdict, proof stage'}),
        )
        for fault, text, labels in mutations:
            with self.subTest(fault), patch.dict(self.pv.FAULT_SENTENCES, {fault: text}):
                moved = {label for (label, stage), seen in self.classes().items() if base[label, stage] != seen}
                self.assertTrue(labels <= moved, (fault, labels - moved))


class ToolchainSetup(unittest.TestCase):
    def test_existing_toolchain_is_reused_and_environment_is_pinned(self):
        with patch.object(cli, 'git', return_value='leanprover/lean4:v4.28.0'), \
                patch.object(cli.shutil, 'which', return_value='/bin/elan'), \
                patch.object(cli, 'run', return_value=SimpleNamespace(stdout='leanprover/lean4:v4.28.0 (default)\n')), \
                patch.object(cli, 'logged') as logged:
            env = cli.lean_environment(Path('/tmp'), 'a' * 40)
            self.assertEqual(env['ELAN_TOOLCHAIN'], 'leanprover/lean4:v4.28.0')
            self.assertEqual(logged.call_count, 1)
            self.assertEqual(logged.call_args.args[2], ['elan', 'run', 'leanprover/lean4:v4.28.0', 'lean', '--version'])

    def test_missing_pinned_version_is_installed_without_changing_default(self):
        with patch.object(cli, 'git', return_value='leanprover/lean4:v4.28.0'), \
                patch.object(cli.shutil, 'which', return_value='/bin/elan'), \
                patch.object(cli, 'run', return_value=SimpleNamespace(stdout='leanprover/lean4:v4.30.0\n')), \
                patch.object(cli, 'logged') as logged:
            cli.lean_environment(Path('/tmp'), 'a' * 40)
            self.assertEqual(logged.call_args_list[0].args[2], ['elan', 'toolchain', 'install', 'leanprover/lean4:v4.28.0'])
            self.assertEqual(logged.call_count, 2)


class DashboardUrl(unittest.TestCase):
    def test_cli_dashboard_and_policy_results_link_to_forshor_ai(self):
        self.assertEqual(cli.DASHBOARD, 'https://forshor.ai')
        submission = {'pr': 12, 'head': 'a' * 40, 'url': 'https://github.com/example/pull/12'}
        verifier = {'id': 123, 'run_attempt': 1, 'head_sha': 'a' * 40, 'html_url': 'https://github.com/example/actions/runs/123'}
        source = {'run': dict(verifier), 'pr': {'number': 12, 'headSha': 'a' * 40}}
        publisher = {'id': 456, 'run_attempt': 1, 'conclusion': 'success', 'html_url': 'https://github.com/example/actions/runs/456'}
        policy_receipt = {'schema': cli.PUBLICATION_V2, 'kind': 'policy', 'snapshotId': 'd' * 64,
                          'name': 'tester_sub1', 'boards': ['full', 'pp'],
                          'policy': {'headSha': submission['head'], 'pull': submission['pr']}}
        policy_outcome = cli.publication_result(publisher, source, policy_receipt, submission, verifier)
        self.assertEqual(policy_outcome['dashboard'], 'https://forshor.ai')
        self.assertEqual(policy_outcome['submission'], 'https://forshor.ai/#results')
        legacy_outcome = cli.publication_result(publisher, source, {'snapshotId': 'c' * 64}, submission, verifier)
        self.assertEqual(legacy_outcome['dashboard'], 'https://forshor.ai')


if __name__ == '__main__':
    unittest.main()

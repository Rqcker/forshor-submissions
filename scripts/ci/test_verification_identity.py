from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

import hashlib
import re

import verification_identity
from verification_identity import accepted, identity, valid_receipt, reuse, write_identity


class VerificationIdentityTests(unittest.TestCase):
    def test_this_checkouts_own_fingerprint_keys_carried(self):
        # A change to a verification input re-keys CARRIED to the fingerprint it produces, so published results stay found.
        root = Path(__file__).resolve().parents[2]
        self.assertIn(identity(root, 'a' * 40)['fingerprint'], verification_identity.CARRIED)

    def test_commit_and_configuration_change_identity(self):
        with patch('subprocess.check_output', return_value=b'contract-v1'):
            first = identity(Path('.'), 'a' * 40)
            self.assertNotEqual(first['key'], identity(Path('.'), 'b' * 40)['key'])
        with patch('subprocess.check_output', return_value=b'contract-v2'):
            self.assertNotEqual(first['key'], identity(Path('.'), 'a' * 40)['key'])

    def test_forged_or_incomplete_receipts_are_not_reusable(self):
        expected = identity(Path('.'), 'a' * 40)
        receipt = {**expected, 'runId': '123', 'runAttempt': 2, 'pullRequest': 1}
        self.assertTrue(valid_receipt(receipt, expected))
        self.assertFalse(valid_receipt({**receipt, 'fingerprint': 'forged'}, expected))
        self.assertFalse(valid_receipt({**receipt, 'runId': '../elsewhere'}, expected))
        self.assertFalse(valid_receipt({**receipt, 'runAttempt': 0}, expected))

    def test_inputs_flag_prints_exactly_the_fingerprinted_paths(self):
        # The restart workflow compares these paths between a run's base and main; one list, not a copy.
        import sys
        from verification_identity import INPUTS
        script = Path(__file__).with_name('verification_identity.py')
        done = subprocess.run([sys.executable, '-I', str(script), '--inputs'], capture_output=True, text=True)
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, INPUTS))
        self.assertNotEqual(subprocess.run([sys.executable, '-I', str(script)], capture_output=True, text=True).returncode, 0, '--head is still required otherwise')

    def test_ci_only_edits_do_not_invalidate_math_but_scoring_changes_do(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(['git', 'init', '-q', directory], check=True)
            (root / 'TableGeneration').mkdir()
            (root / 'TableGeneration/Basic.lean').write_text('contract')
            subprocess.run(['git', '-C', directory, 'add', '.'], check=True)
            subprocess.run(['git', '-C', directory, '-c', 'user.name=test', '-c', 'user.email=test@example.com',
                            'commit', '-qm', 'contract'], check=True)
            first = identity(root, 'a' * 40)
            (root / 'README.md').write_text('docs')
            subprocess.run(['git', '-C', directory, 'add', '.'], check=True)
            subprocess.run(['git', '-C', directory, '-c', 'user.name=test', '-c', 'user.email=test@example.com',
                            'commit', '-qm', 'docs'], check=True)
            self.assertEqual(first, identity(root, 'a' * 40))
            (root / 'TableGeneration/Basic.lean').write_text('new contract')
            subprocess.run(['git', '-C', directory, 'add', '.'], check=True)
            subprocess.run(['git', '-C', directory, '-c', 'user.name=test', '-c', 'user.email=test@example.com',
                            'commit', '-qm', 'contract change'], check=True)
            self.assertNotEqual(first['key'], identity(root, 'a' * 40)['key'])

    def test_committed_policy_options_guard_controls_receipt_reuse(self):
        with tempfile.TemporaryDirectory(prefix="receipt-identity-") as d:
            root = Path(d)

            def git(*args):
                subprocess.run([
                    "git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Local Test",
                    "-c", "user.email=local-test@example.invalid", *args], cwd=root, check=True,
                    stdout=subprocess.DEVNULL)

            git("init", "-q")
            helper = root / "evaluation/starter/pack/harness/policy_options.py"
            helper.parent.mkdir(parents=True)
            helper.write_text("# initial guard\n")
            git("add", "--", "evaluation")
            git("commit", "-q", "--no-gpg-sign", "-m", "Initial guard")
            before = identity(root, "a" * 40)
            helper.write_text("# updated guard\n")
            self.assertEqual(identity(root, "a" * 40), before)
            git("add", "--", str(helper.relative_to(root)))
            git("commit", "-q", "--no-gpg-sign", "-m", "Update only the imported guard")
            self.assertNotEqual(identity(root, "a" * 40)["fingerprint"], before["fingerprint"])

    def test_the_pinned_synthesis_table_controls_receipt_reuse(self):
        # Production change that would fail this: dropping the pinned direct-synthesis table or its pin from the
        # verification identity. A new table moves every direct price, so it must re-verify already-verified heads.
        from verification_identity import INPUTS
        self.assertIn("evaluation/export_v2/data/synthesis", INPUTS)
        with tempfile.TemporaryDirectory(prefix="receipt-identity-") as d:
            root = Path(d)

            def git(*args):
                subprocess.run([
                    "git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Local Test",
                    "-c", "user.email=local-test@example.invalid", *args], cwd=root, check=True,
                    stdout=subprocess.DEVNULL)

            git("init", "-q")
            pin = root / "evaluation/export_v2/data/synthesis/pin.json"
            pin.parent.mkdir(parents=True)
            pin.write_text('{"provisional": true}\n')
            git("add", "--", "evaluation")
            git("commit", "-q", "--no-gpg-sign", "-m", "Initial pin")
            before = identity(root, "a" * 40)
            pin.write_text('{"provisional": false}\n')
            git("add", "--", "evaluation")
            git("commit", "-q", "--no-gpg-sign", "-m", "Final pin")
            self.assertNotEqual(identity(root, "a" * 40)["fingerprint"], before["fingerprint"])

    def test_committed_policy_source_gate_controls_receipt_reuse(self):
        # Production change that would fail this: dropping scripts/ci/policy_source.py from INPUTS. That module decides, through
        # without_default_selectors, whether intake refuses or accepts a selector token, so a change to it must re-verify already-verified heads.
        with tempfile.TemporaryDirectory(prefix="receipt-identity-") as d:
            root = Path(d)

            def git(*args):
                subprocess.run([
                    "git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Local Test",
                    "-c", "user.email=local-test@example.invalid", *args], cwd=root, check=True,
                    stdout=subprocess.DEVNULL)

            git("init", "-q")
            gate = root / "scripts/ci/policy_source.py"
            gate.parent.mkdir(parents=True)
            gate.write_text("# initial source gate\n")
            git("add", "--", "scripts")
            git("commit", "-q", "--no-gpg-sign", "-m", "Initial source gate")
            before = identity(root, "a" * 40)
            gate.write_text("# updated source gate\n")
            self.assertEqual(identity(root, "a" * 40), before)      # uncommitted edits never move the fingerprint
            git("add", "--", str(gate.relative_to(root)))
            git("commit", "-q", "--no-gpg-sign", "-m", "Update only the source gate")
            self.assertNotEqual(identity(root, "a" * 40)["fingerprint"], before["fingerprint"])

    def test_exact_accepted_receipt_skips_verification(self):
        expected = identity(Path('.'), 'a' * 40)
        receipt = {**expected, 'runId': '123', 'runAttempt': 1, 'pullRequest': 1}
        index = {'policies': [{'policy_id': 'a' * 40, 'source': {'run_id': '123'}}]}
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'GH_TOKEN': 'test-only'}), \
                patch('urllib.request.urlopen', side_effect=[io.StringIO(json.dumps(receipt)), io.StringIO(json.dumps(index))]):
            self.assertTrue(reuse(Path('.'), 'a' * 40, Path(directory)))
            self.assertEqual(json.loads((Path(directory) / 'reused-verification.json').read_text()), receipt)

    def test_receipt_for_a_replaced_configuration_is_not_reused(self):
        expected = identity(Path('.'), 'a' * 40)
        receipt = {**expected, 'runId': '123', 'runAttempt': 1, 'pullRequest': 1}
        index = {'policies': [{'policy_id': 'a' * 40, 'source': {'run_id': '456'}}]}
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'GH_TOKEN': 'test-only'}), \
                patch('urllib.request.urlopen', side_effect=[io.StringIO(json.dumps(receipt)), io.StringIO(json.dumps(index))]):
            self.assertFalse(reuse(Path('.'), 'a' * 40, Path(directory)))

    def test_missing_receipt_is_a_miss_but_api_failure_is_not(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'GH_TOKEN': 'test-only'}):
            with patch('urllib.request.urlopen', side_effect=urllib.error.HTTPError('https://api.github.com', 404, '', {}, None)):
                self.assertFalse(reuse(Path('.'), 'a' * 40, Path(directory)))
            with patch('urllib.request.urlopen', side_effect=urllib.error.HTTPError('https://api.github.com', 403, '', {}, None)):
                with self.assertRaises(urllib.error.HTTPError):
                    reuse(Path('.'), 'a' * 40, Path(directory))

    def committed_inputs(self, directory):
        subprocess.run(['git', 'init', '-q', directory], check=True)
        (Path(directory) / 'TableGeneration').mkdir()
        (Path(directory) / 'TableGeneration/Basic.lean').write_text('contract')
        subprocess.run(['git', '-C', directory, 'add', '.'], check=True)
        subprocess.run(['git', '-C', directory, '-c', 'user.name=test', '-c', 'user.email=test@example.com', 'commit', '-qm', 'contract'], check=True)
        return Path(directory)

    def test_write_identity_writes_only_the_marker_and_makes_no_request(self):
        # The verify job needs the marker the publisher compares (publication.js `archive`), not the receipt lookup that never hits.
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out, patch('urllib.request.urlopen', side_effect=AssertionError('no request')):
            root = self.committed_inputs(d)
            expected = write_identity(root, 'a' * 40, Path(out) / 'artifacts')
            self.assertEqual(sorted(p.name for p in (Path(out) / 'artifacts').iterdir()), ['verification-identity.json'])
            self.assertEqual(json.loads((Path(out) / 'artifacts/verification-identity.json').read_text()), expected)
            self.assertEqual(expected, identity(root, 'a' * 40))

    def test_the_marker_is_byte_identical_to_the_one_reuse_writes(self):
        # Staleness checks compare this file's keys with main's identity; the new mode must not change a byte of it.
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as old, tempfile.TemporaryDirectory() as new, \
                patch.dict(os.environ, {'GH_TOKEN': 'test-only'}), \
                patch('urllib.request.urlopen', side_effect=urllib.error.HTTPError('https://api.github.com', 404, '', {}, None)):
            root = self.committed_inputs(d)
            self.assertFalse(reuse(root, 'a' * 40, Path(old)))
            write_identity(root, 'a' * 40, Path(new))
            self.assertEqual((Path(old) / 'verification-identity.json').read_bytes(), (Path(new) / 'verification-identity.json').read_bytes())

    def test_the_command_line_flag_needs_no_token_and_prints_nothing_for_the_output_file(self):
        script = Path(__file__).with_name('verification_identity.py')
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            root = self.committed_inputs(d)
            env = {k: v for k, v in os.environ.items() if k != 'GH_TOKEN'}
            done = subprocess.run([sys.executable, '-I', str(script), '--head', 'a' * 40, '--root', str(root), '--write-identity', out], env=env, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (0, ''), done.stderr)
            self.assertEqual(json.loads((Path(out) / 'verification-identity.json').read_text()), identity(root, 'a' * 40))
            old = subprocess.run([sys.executable, '-I', str(script), '--head', 'a' * 40, '--root', str(root), '--reuse', out], env=env, capture_output=True, text=True)
            self.assertNotEqual(old.returncode, 0, 'the old interface still needs its token: it is kept only for pull requests opened before the flag existed')

    def test_accepted_is_this_checkouts_identity_first_then_the_head_under_each_carried_fingerprint(self):
        main = hashlib.sha256(b'main-inputs').hexdigest()
        with patch('subprocess.check_output', return_value=b'main-inputs'), \
                patch.dict(verification_identity.CARRIED, {main: ('c' * 64,)}, clear=True):
            current = identity(Path('.'), 'a' * 40)
            identities = accepted(Path('.'), 'a' * 40)
        self.assertEqual(identities[0], current)
        carried_key = hashlib.sha256(f"forshor-verification/v1\n{'a' * 40}\n{'c' * 64}".encode()).hexdigest()
        self.assertEqual(identities[1:], [{'schema': 'forshor-verification/v1', 'key': carried_key, 'headSha': 'a' * 40, 'fingerprint': 'c' * 64}])

    def test_nothing_is_carried_unless_mains_fingerprint_is_exactly_a_key(self):
        main = hashlib.sha256(b'later-inputs').hexdigest()
        with patch('subprocess.check_output', return_value=b'later-inputs'), \
                patch.dict(verification_identity.CARRIED, {'d' * 64: ('c' * 64,)}, clear=True):
            self.assertEqual(accepted(Path('.'), 'a' * 40), [identity(Path('.'), 'a' * 40)])
            self.assertNotIn(main, verification_identity.CARRIED)

    def test_one_change_is_carried_at_a_time(self):
        self.assertLessEqual(len(verification_identity.CARRIED), 1)
        for earlier in verification_identity.CARRIED.values():
            self.assertTrue(earlier)
            self.assertEqual(len(set(earlier)), len(earlier))

    def test_every_carried_entry_is_well_formed(self):
        for key, earlier in verification_identity.CARRIED.items():
            self.assertRegex(key, r'^[a-f0-9]{64}$')
            self.assertIsInstance(earlier, tuple)
            self.assertTrue(earlier)
            self.assertEqual(len(set(earlier)), len(earlier))
            self.assertNotIn(key, earlier, 'a fingerprint never carries itself')
            for fingerprint in earlier:
                self.assertRegex(fingerprint, r'^[a-f0-9]{64}$')

    def test_a_receipt_under_a_carried_fingerprint_is_reused_and_one_under_any_other_is_not(self):
        main = hashlib.sha256(b'main-inputs').hexdigest()
        missing = urllib.error.HTTPError('https://api.github.com', 404, '', {}, None)
        index = {'policies': [{'policy_id': 'a' * 40, 'source': {'run_id': '123'}}]}
        with patch('subprocess.check_output', return_value=b'main-inputs'), \
                patch.dict(verification_identity.CARRIED, {main: ('c' * 64,)}, clear=True), \
                tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'GH_TOKEN': 'test-only'}):
            carried = accepted(Path('.'), 'a' * 40)[1]
            receipt = {**carried, 'runId': '123', 'runAttempt': 1, 'pullRequest': 1}
            with patch('urllib.request.urlopen', side_effect=[missing, io.StringIO(json.dumps(receipt)), io.StringIO(json.dumps(index))]) as urlopen:
                self.assertTrue(reuse(Path('.'), 'a' * 40, Path(directory)))
            self.assertIn(f"results/evaluations/{carried['key']}.json", urlopen.call_args_list[1].args[0].full_url)
            self.assertEqual(json.loads((Path(directory) / 'reused-verification.json').read_text()), receipt)
            self.assertEqual(json.loads((Path(directory) / 'verification-identity.json').read_text()), identity(Path('.'), 'a' * 40),
                             'the marker is still the identity this verification runs under')
            other = {**receipt, 'fingerprint': 'e' * 64}
            with patch('urllib.request.urlopen', side_effect=[missing, io.StringIO(json.dumps(other))]):
                with self.assertRaises(ValueError):
                    reuse(Path('.'), 'a' * 40, Path(directory))
        with patch('subprocess.check_output', return_value=b'main-inputs'), \
                patch.dict(verification_identity.CARRIED, {}, clear=True), \
                tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'GH_TOKEN': 'test-only'}):
            with patch('urllib.request.urlopen', side_effect=[missing]) as urlopen:
                self.assertFalse(reuse(Path('.'), 'a' * 40, Path(directory)))
            self.assertEqual(urlopen.call_count, 1, 'with nothing carried only this checkout\'s key is asked for')

    def test_the_accepted_flag_prints_the_list_and_the_default_output_is_unchanged(self):
        script = Path(__file__).with_name('verification_identity.py')
        with tempfile.TemporaryDirectory() as d:
            root = self.committed_inputs(d)
            done = subprocess.run([sys.executable, '-I', str(script), '--head', 'a' * 40, '--root', str(root), '--accepted'], capture_output=True, text=True)
            self.assertEqual((done.returncode, json.loads(done.stdout)), (0, accepted(root, 'a' * 40)), done.stderr)
            self.assertEqual(json.loads(done.stdout)[0], identity(root, 'a' * 40))
            plain = subprocess.run([sys.executable, '-I', str(script), '--head', 'a' * 40, '--root', str(root)], capture_output=True, text=True)
            self.assertEqual(json.loads(plain.stdout), identity(root, 'a' * 40))


    # Main's fingerprint when this change was written (the merge base, forshor-submissions d35628e), and two heads published on
    # the boards before it: the PhaseProduct policy of pull request 403 and the PhaseTripleProduct policy of pull request 398.
    LAUNCH_FINGERPRINT = '098ed0fa94a3e67d446090a1ef4e74e2beb04d995b0ea9323f4e5b8067bb8859'
    PUBLISHED_HEADS = ('519c77bc09f4edb32001ca626f83ced8c895c09e', '63e0b32568e93c668c09018432e2c159f1bda768')

    def test_a_result_published_under_the_launch_fingerprint_stays_published_across_the_pin_move(self):
        # Only lookups of an already PUBLISHED result (its receipt, its archive record) use the carried identity; a new
        # verification's marker must be main's own identity (scripts/test_publication.js) and a stale base is refused at
        # admission (scripts/test_submission_admission.js).
        self.assertEqual(len(verification_identity.CARRIED), 1)
        (main, earlier), = verification_identity.CARRIED.items()
        self.assertEqual(earlier[0], self.LAUNCH_FINGERPRINT, 'the merge base comes first')
        missing = urllib.error.HTTPError('https://api.github.com', 404, '', {}, None)
        for head in self.PUBLISHED_HEADS:
            with self.subTest(head=head), \
                    patch.object(verification_identity, 'identity', lambda root, h: verification_identity._identity(h, main)):
                identities = accepted(Path('.'), head)
                launch_key = hashlib.sha256(f"forshor-verification/v1\n{head}\n{self.LAUNCH_FINGERPRINT}".encode()).hexdigest()
                self.assertEqual(identities[0]['fingerprint'], main)
                self.assertIn({'schema': 'forshor-verification/v1', 'key': launch_key, 'headSha': head,
                               'fingerprint': self.LAUNCH_FINGERPRINT}, identities)
                receipt = {**identities[1], 'runId': '123', 'runAttempt': 1, 'pullRequest': 1}
                index = {'policies': [{'policy_id': head, 'source': {'run_id': '123'}}]}
                with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'GH_TOKEN': 'test-only'}), \
                        patch('urllib.request.urlopen', side_effect=[missing, io.StringIO(json.dumps(receipt)),
                                                                     io.StringIO(json.dumps(index))]) as urlopen:
                    self.assertTrue(reuse(Path('.'), head, Path(directory)))
                self.assertIn(f"results/evaluations/{launch_key}.json", urlopen.call_args_list[1].args[0].full_url)
            with self.subTest(head=head, under='a fingerprint main does not carry'), \
                    patch.object(verification_identity, 'identity', lambda root, h: verification_identity._identity(h, 'f' * 64)):
                self.assertEqual(len(accepted(Path('.'), head)), 1)
        # on the checkout of this change itself the real fingerprint is the key
        root = Path(__file__).resolve().parents[2]
        try:
            real = identity(root, self.PUBLISHED_HEADS[0])['fingerprint']
        except (subprocess.CalledProcessError, ValueError, FileNotFoundError):
            real = None
        if real == main:
            self.assertEqual([i['fingerprint'] for i in accepted(root, self.PUBLISHED_HEADS[0])], [main, *earlier])


if __name__ == '__main__':
    unittest.main()
import io
import json
import os
import sys

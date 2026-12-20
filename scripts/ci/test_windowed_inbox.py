"""Real git snapshots and verifier dispatch. GitHub transport stays offline."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
loader = importlib.machinery.SourceFileLoader('window_cli', str(ROOT / 'forshor'))
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)
RAW = (ROOT / 'docs/references/windowed.Policy.lean').read_bytes()


class WindowInbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'checkout'
        cli.git(ROOT, 'clone', '--quiet', '--shared', '--', str(ROOT), str(self.root))
        cli.git(self.root, 'switch', '-C', 'main')
        self.policy = self.root / cli.POLICY
        self.base = cli.git(self.root, 'rev-parse', 'HEAD')
        self.policy.write_bytes(RAW)

    def call(self, *args, code=0):
        result = subprocess.run([sys.executable, '-B', ROOT / 'forshor', *args], cwd=self.root,
                                timeout=45, capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr)
        return json.loads(result.stdout) if result.stdout else result.stderr.decode()

    def test_round_trip_and_replay_after_new_submission(self):
        first = self.call('submit', '--local', '--json')
        self.assertTrue(first['current'])
        self.assertEqual(first['status'], 'incomplete')
        self.assertFalse(first['publishable'] or first['ranked'] or first['recoveryVerified'])
        self.assertEqual(self.call('status', '--local', '--json'), first)
        self.assertEqual(self.call('submit', '--local', '--json'), first)
        self.assertEqual(cli.git(self.root, 'rev-parse', 'HEAD'), self.base)
        self.assertEqual(cli.git(self.root, 'diff', '--cached', '--name-only'), '')
        self.assertNotIn('submission', cli.read_state(self.root))
        self.assertNotIn('checked', cli.read_state(self.root))
        self.policy.write_bytes(RAW.replace(b'(14, 27), (143, 26)', b'(143, 26), (14, 27)'))
        self.assertFalse(self.call('status', '--local', '--json')['current'])
        other = self.call('submit', '--local', '--json')
        self.assertNotEqual(first['scheduleDigest'], other['scheduleDigest'])
        self.assertNotEqual(other['id'], first['id'])
        original = self.call('receipt', '--local', '--id', first['id'], '--replay')
        self.assertEqual(original['source'].encode(), RAW)
        self.assertEqual(self.call('receipt', '--local')['id'], other['id'])

    def test_raw_bytes_summary_and_corruption(self):
        first = self.call('submit', '--local', '--json')
        self.policy.write_bytes(RAW.replace(b'\n', b'\r\n'))
        (self.root / cli.SUMMARY).write_bytes(b'My proposal\r\n')
        second = self.call('submit', '--local', '--json')
        self.assertEqual(first['scheduleDigest'], second['scheduleDigest'])
        self.assertNotEqual(first['sourceSha256'], second['sourceSha256'])
        record = self.call('receipt', '--local', '--replay')
        self.assertEqual(record['source'].encode(), self.policy.read_bytes())
        self.assertEqual(record['summary'], 'My proposal\r\n')
        path = cli.storage(self.root) / 'window-proposals' / (second['id'] + '.json')
        path.write_bytes(path.read_bytes().replace(b'"ranked":false', b'"ranked":true'))
        self.assertIn('integrity', self.call('status', '--local', code=1))
        self.assertIn('overwrite', self.call('submit', '--local', code=1))
        self.assertIn('proposal ID', self.call('receipt', '--local', '--id', '../old', code=1))

    def test_report_requires_local_replay_and_pinned_checkout(self):
        self.assertIn('--local', self.call('report', '--forshor', self.root, code=2))
        self.assertIn('--forshor', self.call('report', '--local', code=2))
        args = ('report', '--local', '--forshor')
        self.assertIn('proposal ID', self.call(*args, self.root, code=1))
        self.assertFalse((self.root / '.git/forshor').exists())
        self.call('submit', '--local', '--json')
        self.assertIn('preview unavailable', self.call(*args, self.root / 'missing', code=2))
        self.assertIn('reviewed pin', self.call(*args, self.root, code=2))
        from scripts import windowed_intake as intake
        entry = self.call('receipt', '--local')
        payload = {k: v for k, v in entry.items() if k != 'id'}
        payload['snapshot'] = '0' * 40
        key = intake.sha256_hex(payload)
        intake.save(cli.storage(self.root) / 'window-proposals', dict(payload, id=key))
        self.assertIn('no longer reproduces', self.call(*args, self.root, '--id', key, code=1))

    def test_local_reads_recompute_the_screen_even_without_replay(self):
        from scripts import windowed_intake as intake
        self.call('submit', '--local', '--json')
        entry = self.call('receipt', '--local')
        inbox = cli.storage(self.root) / 'window-proposals'
        for change in ({'ranked': True}, {'publishable': True}, {'recoveryVerified': 0},
                       {'windows': 157.0}, {'scheduleDigest': '0' * 64}, {'current': True}):
            with self.subTest(change=change):
                payload = {k: v for k, v in entry.items() if k != 'id'}
                payload['screen'] = {**payload['screen'], **change}
                key = intake.sha256_hex(payload)
                intake.save(inbox, dict(payload, id=key))
                for command in ('status', 'receipt'):
                    error = self.call(command, '--local', '--id', key, code=1)
                    self.assertIn('screen', error)
        self.assertEqual(self.call('receipt', '--local'), entry)

    def test_local_record_summary_must_match_the_saved_bytes(self):
        from scripts import windowed_intake as intake
        raw = self.call('submit', '--local', '--json')
        entry = self.call('receipt', '--local', '--id', raw['id'])
        inbox = cli.storage(self.root) / 'window-proposals'
        for summary, digest in [('edited', None), ('', intake.summary_tex.sha256(b'')), (1, None)]:
            payload = {k: v for k, v in entry.items() if k != 'id'}
            payload.update(summary=summary, summarySha256=digest)
            key = intake.sha256_hex(payload)
            intake.save(inbox, dict(payload, id=key))
            with self.assertRaisesRegex(ValueError, 'summary'):
                intake.load(inbox, key)

    @unittest.skipUnless(os.environ.get('FORSHOR_REFERENCE'), 'requires pinned local ForShor checkout')
    def test_report_preserves_receipt_and_ordered_preview(self):
        from evaluation.harness.windowed_verify import preview
        pin = Path(os.environ['FORSHOR_REFERENCE']).resolve()
        args = ('report', '--local', '--forshor', pin)
        first = self.call('submit', '--local', '--json')
        original = self.call(*args)
        self.assertEqual(original, {'schema': 'forshor.local-window-report/v1',
                                    'receipt': self.call('receipt', '--local'), 'preview': preview(RAW, pin),
                                    'ranked': False, 'publishable': False})
        reordered = RAW.replace(b'(14, 27), (143, 26)', b'(143, 26), (14, 27)').replace(b'\n', b'\r\n')
        self.policy.write_bytes(reordered)
        (self.root / cli.SUMMARY).write_bytes(b'New order\r\n')
        self.call('submit', '--local', '--json')
        self.policy.unlink()
        latest = self.call(*args)
        self.assertEqual(latest['receipt'], self.call('receipt', '--local'))
        self.assertEqual(latest['preview'], preview(reordered, pin))
        self.assertNotEqual(latest['preview']['planDigest'], original['preview']['planDigest'])
        self.assertEqual(self.call(*args, '--id', first['id']), original)

    def test_refused_and_extra_files_do_not_enter_inbox(self):
        self.policy.write_bytes(RAW.replace(b'(14, 27), (143, 26)', b'(256, 16)'))
        self.assertIn('R:window-budget', self.call('submit', '--local', code=1))
        self.policy.write_bytes(RAW)
        (self.root / 'unexpected').write_text('extra')
        self.assertIn('unexpected', self.call('submit', '--local', code=1))
        self.assertNotIn('localWindow', cli.read_state(self.root))
        self.assertFalse((cli.storage(self.root) / 'window-proposals').exists())

    def test_hosted_submit_is_not_offered(self):
        self.assertIn('--proposal', self.call('submit', '--proposal', code=2))
        self.assertEqual(self.call('submit', code=2)['status'], 'incomplete')
        self.assertNotIn('submission', cli.read_state(self.root))
        self.assertNotIn('localWindow', cli.read_state(self.root))

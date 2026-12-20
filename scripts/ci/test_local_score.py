"""Offline integration: set WINDOW_REPORTS and WINDOW_FORSHOR to the archive and pinned repo."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


class LocalStatus(unittest.TestCase):
    def test_rehashed_legacy_record_is_readable_but_not_current(self):
        from scripts import windowed_intake as intake

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'participant'
            subprocess.run(['git', 'clone', '--quiet', '--local', '--shared', ROOT, root], check=True)
            (root / intake.POLICY).write_bytes((ROOT / 'docs/references/windowed.Policy.lean').read_bytes())

            def local(command, *args):
                return json.loads(subprocess.check_output(
                    [sys.executable, '-B', ROOT / 'forshor', command, '--local', *args], cwd=root))

            self.assertTrue(local('submit', '--json')['current'])
            record = local('receipt')
            del record['applicationRequest'], record['id']
            record['id'] = digest(record)
            intake.save(root / '.git/forshor/window-proposals', record)
            self.assertEqual(local('receipt', '--id', record['id']), record)
            self.assertIs(local('status', '--json', '--id', record['id'])['current'], False)


@unittest.skipUnless(os.getenv('WINDOW_REPORTS') and os.getenv('WINDOW_FORSHOR'), 'needs offline archive and pin')
class LocalScore(unittest.TestCase):
    def setUp(self):
        self.pin = Path(os.environ['WINDOW_FORSHOR']).resolve()
        self.archive = Path(os.environ['WINDOW_REPORTS'])
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'participant'
        subprocess.run(['git', 'clone', '--quiet', '--local', '--shared', '--no-checkout', ROOT, self.root],
                       check=True, env=dict(os.environ, GIT_ALLOW_PROTOCOL='file'))
        self.inbox = self.root / '.git/forshor/window-proposals'
        self.inbox.mkdir(parents=True)

    def submit(self, historical):
        from scripts import windowed_intake as intake
        base = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        data = {k: historical[k] for k in ('source', 'summary', 'screen')}
        bound = intake.verify_snapshot(self.root, base, data, verifier=ROOT)
        return intake.record(bound, data)

    def test_rehashed_manifest(self):
        historical = json.loads((self.archive / 'reference.json').read_bytes())['receipt']
        for change in ('order', 'score'):
            receipt = self.submit(historical)
            request = receipt['applicationRequest']
            request.pop('manifestDigest')
            sites = request['requiredApplications']['ordered']
            if change == 'order':
                sites[0], sites[1] = sites[1], sites[0]
            else:
                request['score'] = 42
            request['manifestDigest'] = digest(request)
            receipt.pop('id')
            receipt['id'] = digest(receipt)
            self.install(receipt)
            self.score(code=1, diagnostic=b'Application manifest')

    def install(self, entry):
        (self.inbox / (entry['id'] + '.json')).write_bytes(canonical(entry) + b'\n')
        (self.inbox.parent / 'state.json').write_text(json.dumps({'localWindow': entry['id']}))

    def score(self, *args, code=2, pin=None, diagnostic=None):
        result = subprocess.run([sys.executable, '-B', ROOT / 'forshor', 'score', '--local', '--json',
                                 '--forshor', pin or self.pin, *args], cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr)
        if diagnostic:
            self.assertEqual(result.stdout, b'')
            self.assertIn(diagnostic, result.stderr)
        return result.stdout

    def test_score_errors(self):
        stop = b'Local scoring stopped'
        self.score(diagnostic=stop)
        for key in ('', 'a' * 63, 'A' * 64):
            self.score('--id', key, diagnostic=b'argument --id: expected 64')
        for name in ('reference', 'reverse', '156', '158'):
            receipt = json.loads((self.archive / (name + '.json')).read_bytes())['receipt']
            key = receipt['id']
            self.score('--id', key, diagnostic=b'Local proposal record unavailable')
            receipt['snapshot'] = '0' * 40
            self.install(receipt)
            self.score('--id', key, code=1, diagnostic=b'Invalid local receipt:')
        (self.inbox.parent / 'state.json').write_text('[]')
        self.score(diagnostic=stop + b' (not a policy verdict): Unreadable local state.')

    def test_handoff(self):
        bindings = []
        for name in ('reference', 'reverse', '156', '158'):
            archived = json.loads((self.archive / (name + '.json')).read_bytes())
            receipt, preview = self.submit(archived['receipt']), archived['preview']
            self.install(receipt)
            raw = self.score()
            result = json.loads(raw)
            self.assertEqual(result['status'], 'incomplete')
            self.assertIsNone(result['score'])
            for field in ('ranked', 'publishable', 'recoveryVerified'):
                self.assertIs(result[field], False)
            binding = result['binding']
            request = receipt['applicationRequest']
            self.assertEqual(request, {k: binding[k] for k in request})
            self.assertEqual(request['manifestDigest'], digest({k: request[k] for k in
                                                               ('submittedPolicy', 'requiredApplications')}))
            bindings.append(binding)
            self.assertEqual(result['bindingDigest'], digest(binding))
            self.assertEqual(binding['receiptId'], receipt['id'])
            for field in ('base', 'snapshot', 'verifierFingerprint'):
                self.assertEqual(binding[field], receipt[field])
            self.assertEqual(binding['certificateScreen'], receipt['screen']['certificateScreen'])
            self.assertEqual(binding['planDigest'], preview['planDigest'])
            self.assertEqual(binding['sourceModel'], preview['plan']['sourceModel'])
            self.assertEqual(binding['widths'], [row['width'] for row in preview['plan']['rows']])
            if name == 'reference':
                bogus = self.root / 'score.json'
                bogus.write_text('{"score":42,"ranked":true,"recoveryVerified":true}')
                self.assertEqual(self.score('--id', receipt['id']), raw)
                self.assertFalse(self.score('--evidence', bogus))
                self.score(pin=bogus, diagnostic=b'Local scoring stopped')
        self.assertEqual(bindings[0]['sourceModel'], bindings[1]['sourceModel'])
        self.assertNotEqual(bindings[0]['scheduleDigest'], bindings[1]['scheduleDigest'])

    @unittest.skipUnless(os.getenv('WINDOW_NATIVE'), 'needs native source trace')
    def test_source_join(self):
        data = Path(os.environ['WINDOW_NATIVE']).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         '0e05207c50016a0f59e25e78525b0675f55e4a8b26c38691c9858a7f59e59121')
        native = json.loads(data)
        runs = native['runs']
        providers = {item['role']: item['install'] for item in runs['reference']['trace'][:3]}

        def joins(binding, trace):
            plan = binding['planDigest']
            context = digest(binding['submittedPolicy'])
            expected = []
            for ordinal, item in enumerate(trace):
                window, slot = divmod(ordinal, 3)
                role = (1, 2, 5)[slot]
                row = source['plan']['rows'][window]
                install = providers[role]
                lease = digest([plan, window, row, ordinal, role, install])
                if item != dict(window=window, ordinal=ordinal, role=role, install=install,
                                lease=lease, id=digest(['native/v1', lease])):
                    return False
                site = {k: row[k] for k in ('width', 'exponentOffset', 'feedbackOffset', 'multipliersSha256')}
                site.update(window=window, ordinal=ordinal, role=f'U{role}', owner=native['sites'][str(role)]['owner'])
                site['id'] = digest(['forshor.required-application/v1', context, site])
                expected.append(site)
            return expected == binding['requiredApplications']['ordered']

        roots = set()
        for name, count in [('reference', 471), ('reverse', 471), ('156', 468), ('158', 474)]:
            source = runs[name]
            trace = source['trace']
            receipt = json.loads((self.archive / (name + '.json')).read_bytes())['receipt']
            receipt = self.submit(receipt)
            self.install(receipt)
            raw = self.score()
            self.assertEqual(raw, self.score('--id', receipt['id']))
            result = json.loads(raw)
            self.assertIsNone(result['score'])
            binding = result['binding']
            self.assertEqual(result['bindingDigest'], digest(binding))
            roots.add(result['bindingDigest'])
            self.assertEqual(binding['planDigest'], digest(source['plan']))
            apps = binding['requiredApplications']
            self.assertEqual(apps['counts'], dict.fromkeys(('U1', 'U2', 'U5'), count // 3))
            self.assertEqual(len(trace), count)
            self.assertEqual(len({site['id'] for site in apps['ordered']}), count)
            self.assertTrue(joins(binding, trace))
            if name == 'reference':
                self.assertEqual(binding['sourceModel'], runs['reverse']['plan']['sourceModel'])
                self.assertFalse(joins(binding, runs['reverse']['trace']))
            for change in (dict(lease=trace[3]['lease']), dict(install=providers[2])):
                self.assertFalse(joins(binding, [dict(trace[0], **change), *trace[1:]]))
        self.assertEqual(len(roots), 4)

    def test_changed_receipt(self):
        receipt = json.loads((self.archive / 'reference.json').read_bytes())['receipt']
        receipt['snapshot'] = '0' * 40
        self.install(receipt)
        self.assertFalse(self.score(code=1))
        receipt.pop('id')
        receipt['score'] = 42
        receipt['id'] = digest(receipt)
        self.install(receipt)
        self.assertFalse(self.score(code=1))


if __name__ == '__main__':
    unittest.main()

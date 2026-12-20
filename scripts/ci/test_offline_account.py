import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from evaluation.harness import windowed_verify as verify


class Accounting(unittest.TestCase):
    @unittest.skipUnless(os.getenv('REC56_TAPE'), 'supply raw REC56_TAPE')
    def test_rec56(self):
        with open(os.environ['REC56_TAPE'], 'rb') as tape:
            row = verify.census(tape, hashlib.sha256())
        self.assertEqual(row['sha256'], 'fb62d6773296532d7b53e5eba88459ff78cfa378e17f0b2202fa505325b3a5b6')
        self.assertEqual((row['ops'], row['T'], row['measurements']), (88696, 21704, 5387))

    def test_comparison_only(self):
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT).decode().strip()
        _, summary, base, fingerprint = verify._committed_subject(head)
        raw = (ROOT / 'docs/references/windowed.Policy.lean').read_bytes()
        request = verify.application_request(raw, None, base, head, fingerprint)
        lines = [b'["t",[0]]\n', b'["measure",[0]]\n']
        parts = []
        for site in request['requiredApplications']['ordered']:
            parts.extend([('before:' + site['id'], []), (site['id'], lines)])
        parts.append(('tail', []))
        ledger = verify._ledger(request, verify.schedule(raw), parts)
        data = b''.join(line for _, records in parts for line in records)
        pin = verify.sha256_hex(ledger)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path = Path(folder) / 'ledger'
            tape = Path(folder) / 'tape'

            def check(expected='incomplete', digest=pin):
                result = verify.trusted_accounting(head, path, tape, trusted_sha256=digest)
                self.assertEqual(result['status'], expected)
                self.assertIsNone(result['score'])
                if expected == 'incomplete':
                    self.assertIsNone(result['emittedPrice'])
                self.assertFalse(result['publishable'])

            check()
            path.write_bytes(verify.canonical_json(ledger).encode())
            tape.write_bytes(data)
            check()
            with patch.object(verify, '_committed_subject', return_value=(raw, None, base, fingerprint)):
                check('accounted-only')
                check(digest=None)
                for altered in (data[:-1], data + lines[0], data.replace(b't"', b's"')):
                    tape.write_bytes(altered)
                    check()
                tape.unlink()
                check()
                tape.write_bytes(data)
                rows = ledger['segments']
                for index in (0, 1, 3, 5, -1):
                    partial = dict(ledger, segments=[r for r in rows if r != rows[index]])
                    path.write_bytes(verify.canonical_json(partial).encode())
                    check()
                    check(digest=verify.sha256_hex(partial))
                rows[1], rows[3] = rows[3], rows[1]
                path.write_bytes(verify.canonical_json(ledger).encode())
                check(digest=verify.sha256_hex(ledger))

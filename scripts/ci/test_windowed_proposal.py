"""Exercise only the local, unranked proposal path. No live archive or Lean process."""
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from evaluation.export_v2 import windowed
from evaluation.harness import windowed_verify
from scripts.ci import policy_source


EXAMPLE = ROOT / 'docs/references/windowed.Policy.lean'
RAW = EXAMPLE.read_bytes()


def proposal(runs):
    return RAW.replace(b'(14, 27), (143, 26)', runs)


#: The shipped scripts/ci/intake-state.json decides whether a whole windowed submission passes the source gate.
WINDOWING_OPEN = policy_source.read_windowing_intake() == 'open'

class WindowedProposal(unittest.TestCase):
    def test_source_gate_file_and_stdin_use_the_same_crlf_limits(self):
        gate = ROOT / 'scripts/ci/policy_source.py'
        ordinary = b'namespace PolicySubmission\r\nend PolicySubmission\r\n'
        cases = [
            (ordinary + (b'--' + b'x'*996 + b'\r\n')*1000, 0, b''),
            (ordinary + b' ' * 980000 + b'\r\n' * 35000, 1, b'exceeds 1000000 bytes'),
            (RAW.replace(b'\n', b'\r\n'), *((0, b'') if WINDOWING_OPEN else (2, b'R:window-pending'))),
            (RAW + b'\r\n'*33000, 1, b'R:window-size'),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Policy.lean'
            for text, expected, marker in cases:
                path.write_bytes(text)
                for arg in (str(path), '--stdin'):
                    proc = subprocess.run([sys.executable, '-B', gate, arg], input=text,
                                          capture_output=True, timeout=10)
                    self.assertEqual(proc.returncode, expected, proc.stderr)
                    self.assertIn(marker, proc.stderr)

    def test_standalone_cli_stops_without_verifier(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cli = root / 'forshor'
            shutil.copyfile(ROOT / 'forshor', cli)
            path = root / 'TableGeneration/Submission/Policy.lean'
            path.parent.mkdir(parents=True)
            path.write_bytes(RAW)
            for command in ('check', 'submit', 'windowed-check'):
                proc = subprocess.run([sys.executable, '-B', cli, command], cwd=root,
                                      env={'PATH': ''}, capture_output=True, timeout=10)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn('R:window-tools', json.loads(proc.stdout)['reason'])

    def test_budget_screen_precedes_optional_estimate(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Policy.lean'
            path.write_bytes(proposal(b'(256,16)'))
            for options in ([], ['--forshor', folder], ['--forshor', folder, '--lean-witness']):
                proc = subprocess.run([sys.executable, '-B', ROOT / 'forshor', 'windowed-check', path, *options],
                                      capture_output=True, timeout=10)
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertIn(b'R:window-budget', proc.stderr)
                self.assertFalse(proc.stdout)

    def test_participant_screen_is_conditional_and_stops_before_scoring(self):
        for runs, upper, lower in [
            (b'(40,27),(116,26)', '0.00460930665863', '0.00867069334137'),
            (b'(1,25),(15,27),(141,26)', '0.00463641065863', '0.00864358934137'),
            (b'(5,27),(152,26),(1,9)', '0.00466351465863', '0.00861648534137'),
        ]:
            result = windowed.participant_preflight(proposal(runs))
            self.assertEqual(result['status'], 'incomplete')
            self.assertFalse(result['recoveryVerified'] or result['ranked'] or result['publishable'])
            self.assertTrue({'T', 'score', 'verification'}.isdisjoint(result))
            self.assertEqual(result['certificateScreen'], {
                'status': 'conditional-only',
                'assumptions': ['Words.WordAccuracy', 'ContinuedFractionSearchComplete'],
                'tvUpperBound': upper, 'exactOrderLowerBound': lower,
            })
        for runs, reason in [(b'(512,8)', 'hardware'), (b'(38,25),(121,26)', 'budget'),
                             (b'(256,16)', 'budget'), (b'(157,26)', 'total')]:
            with self.assertRaisesRegex(ValueError, 'R:window-' + reason):
                windowed.participant_preflight(proposal(runs))

    def test_schedule_cost_domain_is_narrower_than_descriptive_preflight(self):
        for runs in (b'(584,7), (1,8)', b'(512,8)', b'(1,28), (226,18)', b'(4096,1)', b'(1,4096)'):
            raw = proposal(runs)
            self.assertEqual(sum(windowed.schedule(raw)), 4096)
            with self.assertRaisesRegex(windowed_verify.ProposalRefused, 'R:window-hardware'):
                windowed_verify.preview(raw, ROOT)

    def test_exponent_and_feedback_offsets_are_opposite_sides_of_the_window(self):
        widths = (27,) * 14 + (26,) * 143
        # Exercise nontrivial modular reductions without a checkout or a generated table.
        modulus = 2 ** 2047 + 1
        model = (modulus, 0, 358579, {k: 1 for k in range(2, 34)})
        plan = windowed_verify.schedule_plan(widths, model)
        other = windowed_verify.schedule_plan(widths[::-1], model)
        self.assertEqual(plan['sourceModel'], other['sourceModel'])
        self.assertNotEqual(plan['scheduleDigest'], other['scheduleDigest'])
        self.assertNotEqual(plan['rows'][0]['multipliersSha256'], other['rows'][0]['multipliersSha256'])
        for i, row in enumerate(plan['rows']):
            self.assertEqual(row['exponentOffset'], sum(widths[i + 1:]))
            self.assertEqual(row['feedbackOffset'], sum(widths[:i]))
        last = [pow(51, 1 << j, modulus) for j in range(26)]
        self.assertEqual(plan['rows'][-1]['multipliersSha256'], windowed_verify.sha256_hex(last))
        for ws in ((9,) * 454 + (10,), (16,) * 256):
            short = windowed_verify.schedule_plan(ws, model)
            self.assertEqual(short['sourceModel']['qubits'], plan['sourceModel']['qubits'])
            self.assertEqual(short['sourceModel']['readoutT'], sum(min(25, i) for i in range(4096)))
            self.assertNotEqual(short['sourceModel']['T'], plan['sourceModel']['T'])

    def test_witness_is_computed_from_the_ordered_schedule(self):
        model = (2 ** 2047 + 1, 0, 358579, {k: 1 for k in range(2, 34)})
        with patch.object(windowed_verify, 'trusted_sources', return_value=('',) * 6), \
                patch.object(windowed_verify, 'source_model', return_value=model):
            raw = proposal(b'(256,16)')
            result = windowed_verify.preview(raw, ROOT)
            self.assertFalse(result['ranked'] or result['publishable'] or result['recoveryVerified'])
            self.assertNotIn('recovery', result)
            proof = windowed_verify.lean_witness(raw, ROOT)
            self.assertIn(result['scheduleDigest'], proof)
            self.assertIn(f"selected.run.tcount = {result['plan']['sourceModel']['T']}", proof)
            self.assertIn('selected.Slots', proof)
            self.assertIn('selected.run.summary = some ⟨6237, 6237, 887083⟩', proof)
            self.assertEqual(proof, windowed_verify.lean_witness(proposal(b'(128,16),(128,16)'), ROOT))
            with self.assertRaisesRegex(ValueError, 'R:window-form'):
                windowed_verify.lean_witness(raw + b'\n#eval 1', ROOT)

    def test_cli_is_offline_and_never_publishes(self):
        result = subprocess.run([sys.executable, '-B', ROOT / 'forshor', 'windowed-check', EXAMPLE],
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        record = json.loads(result.stdout)
        self.assertEqual(record['status'], 'incomplete')
        self.assertEqual(record['proposalStatus'], 'reference-match')
        self.assertEqual((record['windows'], record['exponentBits']), (157, 4096))
        self.assertFalse(record['ranked'] or record['publishable'])
        self.assertNotIn('T', record)
        self.assertNotIn('score', record)

    def test_identity_uses_the_ordered_schedule(self):
        split = proposal(b'(7,27), (7,27), (143,26)')
        reverse = proposal(b'(143,26), (14,27)')
        ref = windowed.preflight(windowed.schedule(RAW))
        self.assertEqual(ref, windowed.preflight(windowed.schedule(split)))
        other = windowed.preflight(windowed.schedule(reverse))
        self.assertNotEqual(ref['scheduleDigest'], other['scheduleDigest'])
        self.assertEqual(other['status'], 'new-schedule-needs-proof')
        with self.assertRaisesRegex(windowed_verify.ProposalRefused, 'R:window-proof'):
            windowed_verify.replay(reverse, ROOT, ROOT)

    def test_maximum_expansion(self):
        self.assertEqual(windowed.schedule(proposal(b'(4096,1)')), (1,) * 4096)
        self.assertEqual(windowed.schedule(proposal(b'(1,4096)')), (4096,))

    def test_malformed_or_extra_claims_are_refused(self):
        for raw in [proposal(b''), proposal(b'(4095,1)'), proposal(b'(1,4097)'), proposal(b'(0,4)'),
                    proposal(b'(9999,9999)'), proposal(b'(1,4096),'), proposal(b'(-1,27)'),
                    proposal('\u00a0(14,27), (143,26)'.encode()), RAW + b'def T := 0', RAW + RAW,
                    RAW + b' ' * 65536, RAW + b'\xff']:
            with self.subTest(raw=raw[:80]), self.assertRaises(ValueError):
                windowed.schedule(raw)

    def test_no_linked_or_oversized_files(self):
        with tempfile.TemporaryDirectory() as directory:
            f = Path(directory) / 'Policy.lean'
            f.symlink_to(EXAMPLE)
            with self.assertRaisesRegex(ValueError, 'R:window-file'):
                windowed.read_source(f)
            large = Path(directory) / 'large.lean'
            large.write_bytes(b' ' * 65537)
            with self.assertRaisesRegex(ValueError, 'R:window-size'):
                windowed.read_source(large)

    def test_ordinary_verifier_refuses_an_unpriced_selector(self):
        # A whole windowed submission follows the shipped windowingIntake; stray selectors are refused either way.
        if WINDOWING_OPEN:
            policy_source.validate(RAW.decode())
        else:
            with self.assertRaisesRegex(ValueError, 'R:window-pending'):
                policy_source.validate(RAW.decode())
        for text in ['def submittedWindowing : Bool := true', 'def submittedWindows : List Nat := [27]']:
            with self.assertRaisesRegex(ValueError, 'R:window-pending'):
                policy_source.validate(text)

    def test_missing_checkout_is_not_a_policy_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = subprocess.run([sys.executable, '-B', ROOT / 'evaluation/harness/windowed_verify.py', EXAMPLE,
                                   '--forshor', directory, '--proofs', directory], capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stdout)['status'], 'incomplete')

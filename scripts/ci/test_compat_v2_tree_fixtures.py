"""Replacement fixtures for the four tree rows of the FullMenu compatibility matrix (rows 688, 689, 711, 712).

The original fixtures are kept byte-for-byte and still refused: they are `namespace TreePolicySubmission` fragments with
no import header and no `def policy : ShorTreeSubmission`, which every tree file needs. Each replacement has its own ID,
names the original it replaces, and is the starter's tree template (`templates/tree.Policy.lean`) with the option
imports and the four option lines the original meant to test. Its intended result is acceptance at the source gate."""
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

import policy_source as ps  # noqa: E402

TEMPLATE = os.path.join(ROOT, 'evaluation', 'starter', 'pack', 'templates', 'tree.Policy.lean')
READOUT = {'C': 'coherent', 'M': 'semiclassical'}


def original(tag, step3):
    """The archived fixture bytes (FullMenu plan.py `source()`), unchanged."""
    return ('namespace TreePolicySubmission\ndef submittedOverflow : Shor.OverflowMode := .shave\n'
            f'def submittedDesign : Shor.SubmissionDesign := {{ readout := .{READOUT[tag]} }}\n'
            'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n'
            f'def submittedHybridStep3 : Shor.HybridStep3 := .{step3}\nend TreePolicySubmission\n')


def replacement(tag, step3):
    """The starter tree template with the option imports and the original's four option lines."""
    with open(TEMPLATE, encoding='utf-8') as fh:
        text = fh.read()
    decide = 'import ForShor.ShorVerification.Submission.Decide\n'
    imports = decide + f'import {ps.OVERFLOW_IMPORT}\nimport ForShor.ShorVerification.Framework.ComparatorChoice\n'
    options = ('def submittedOverflow : Shor.OverflowMode := .shave\n'
               f'def submittedDesign : Shor.SubmissionDesign := {{ readout := .{READOUT[tag]} }}\n'
               'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n'
               f'def submittedHybridStep3 : Shor.HybridStep3 := .{step3}\n\n')
    assert text.count(decide) == 1 and text.count('open Shor Operations\n\n') == 1
    return text.replace(decide, imports, 1).replace('open Shor Operations\n\n', 'open Shor Operations\n\n' + options, 1)


#: new ID -> (original row, original input SHA-256 (canonical JSON of the plan inputs), readout tag, Step 3)
FIXTURES = {
    'compat-v2/tree/C/flagCarry': ('row-688', '244e1b17879130436ccbaeda4d00a51df704e65c26cd1051ef9709982993aee9', 'C', 'flagCarry'),
    'compat-v2/tree/C/borrowedHelper': ('row-689', '535220cca6ffd5e684269df88ac23933e7f025446dc67ebdeb217aef11d480db', 'C', 'borrowedHelper'),
    'compat-v2/tree/M/flagCarry': ('row-711', '99ec8b21995a0cabdbc2a046770084c0ed62b6d52e2678c44efd370303cb9797', 'M', 'flagCarry'),
    'compat-v2/tree/M/borrowedHelper': ('row-712', '543ae13c787b556baebfebc78e81b9dd6cef8004f4a829d4e5e3c52e4d3c68ba', 'M', 'borrowedHelper'),
}


def input_digest(text):
    import json
    return hashlib.sha256(json.dumps({'deferred': None, 'text': text}, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


class TreeReplacementFixtures(unittest.TestCase):
    def test_the_originals_are_kept_and_still_refused(self):
        for new_id, (row, digest, tag, step3) in FIXTURES.items():
            text = original(tag, step3)
            with self.subTest(row=row):
                self.assertEqual(input_digest(text), digest)
                with self.assertRaisesRegex(ValueError, 'a tree submission imports ForShor.ShorVerification.Framework.Policy'):
                    ps.validate(text)

    def test_each_replacement_is_accepted_with_its_options(self):
        for new_id, (row, _digest, tag, step3) in FIXTURES.items():
            text = replacement(tag, step3)
            with self.subTest(fixture=new_id, replaces=row):
                self.assertIn('def policy : ShorTreeSubmission where', text)
                ps.validate(text)
                self.assertEqual(ps.declared_overflow(text), 'shave')
                self.assertEqual(ps.declared_readout(text), READOUT[tag])
                self.assertEqual(sorted(ps.declared_boards(text)), ['TreePolicySubmission'])
                self.assertTrue(ps.hybrid_declared(text))

    def test_a_replacement_without_its_header_or_policy_is_refused(self):
        """Negative controls: each half of the repair is needed."""
        text = replacement('C', 'flagCarry')
        headerless = text[text.index('/-!'):]
        with self.assertRaises(ValueError):
            ps.validate(headerless)
        start = text.index('def policy : ShorTreeSubmission where')
        no_policy = text[:start] + text[text.index('end TreePolicySubmission'):]
        with self.assertRaises(ValueError):
            ps.validate(no_policy)


if __name__ == '__main__':
    unittest.main()

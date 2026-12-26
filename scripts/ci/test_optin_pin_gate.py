"""The Lean-pin opt-in gate (`policy_source.OPTIN_LIFTED_AT_PIN`).

Every pair the verifier's pinned ForShor refuses is refused at intake, before any build, with that commit's own message;
a pin move lifts a rule only through `OPTIN_LIFTED_AT_PIN`, and an unlisted commit lifts nothing."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts' / 'ci'))
sys.path.insert(0, str(ROOT / 'evaluation' / 'rust_v2'))

import policy_source as ps  # noqa: E402

PIN = '6230a6a4981a3395f9d195edd571e5e3b91863c9'
HEAD = 'import ForShor.ShorVerification.Framework.Policy\n'
B3 = 'def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3'
B2 = 'def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2'
MEASURED = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }'
HYBRID = ps.SHIPPED_HYBRID_FORM
SHAVE = 'def submittedOverflow : Shor.OverflowMode := .shave'
DRIVER = 'def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 85 }'


def design(value):
    return f'def submittedFullRunDesign : Shor.FullRunDesign := {value}'


QFT = design('{ data := some ⟨.rossSelinger, .approximate ⟨25, 100000, by decide, by decide, by decide⟩⟩ }')
STEP2 = design('{ step2 := some (.catalytic 1 10000) }')
STEP4 = design('{ step4 := some (.catalytic 1 10000) }')
GLOBAL = design('{ synthesis := some .fallback }')
WORK_METHOD = design('{ workRotations := some .fallback }')


def source(*declarations, namespace='PolicySubmission'):
    body = ''.join(d + '\n' for d in declarations)
    return f'{HEAD}namespace {namespace}\n{body}def points := #[1, 2, 3]\nend {namespace}\n'


#: rule -> a submission that breaks it (and, where Lean's order puts one first, the earlier rule it also breaks).
CASES = {
    'exclusive': source(MEASURED, QFT, B3),
    'comparatorExclusive': source(HYBRID, B3),
    'comparatorCatalyticStep': source(MEASURED, HYBRID, STEP4),
    'catalyticStepPrimitive': source(MEASURED, STEP2, B3),
    'primitiveGlobalSynthesis': source(MEASURED, GLOBAL, B3),
    'aqftExclusive': source(MEASURED, DRIVER, B3),
    'aqftSynthesis': source(MEASURED, DRIVER, WORK_METHOD),
    'shavePrimitivePTP': source(SHAVE, B3, namespace='PTPPolicySubmission'),
}
#: Rules the gate's earlier full-run check already refuses by its own named rule (the text main has always shown); the
#: opt-in gate runs last so that text does not move, and still names the rule in `optin_refused`.
REFUSED_EARLIER = {'comparatorCatalyticStep': 'a catalytic phase-product step (`step4`) beside'}


class PinnedTable(unittest.TestCase):
    def test_the_verifier_pin_is_listed_and_lifts_nothing(self):
        pinned = json.loads((ROOT / 'evaluation/policy-trees.json').read_text())['forshor']['ref']
        self.assertEqual(pinned, PIN)
        self.assertEqual(ps.optin_lifted(), frozenset())
        self.assertEqual(ps.OPTIN_LIFTED_AT_PIN[PIN], frozenset())

    def test_an_unlisted_commit_lifts_nothing(self):
        self.assertEqual(ps.optin_lifted('0' * 40), frozenset())
        self.assertEqual(ps.optin_lifted(None), ps.OPTIN_LIFTED_AT_PIN.get(ps.pinned_forshor_ref(), frozenset()))

    def test_every_rule_names_its_pinned_definition_and_message(self):
        for rule, (lean, menu, rid, text) in ps.OPTIN_PINNED_RULES.items():
            with self.subTest(rule=rule):
                self.assertTrue(lean.endswith('.' + rule), lean)
                self.assertIn(lean, text)
                self.assertTrue(rid.startswith('R:'))
                self.assertTrue(menu)

    def test_the_b3_rankable_lift_keeps_the_ptp_shave_rule(self):
        self.assertNotIn('shavePrimitivePTP', ps.OPTIN_B3_RANKABLE_LIFT)
        self.assertLessEqual(ps.OPTIN_B3_RANKABLE_LIFT, set(ps.OPTIN_PINNED_RULES))
        self.assertEqual(set(CASES), set(ps.OPTIN_PINNED_RULES))


class RefusedAtIntakeToday(unittest.TestCase):
    """For each rule: the hosted gate (`validate`) and the Lean-source bridge refuse it with the pinned message."""

    def test_each_rule_is_refused_by_the_source_gate_with_the_pinned_message(self):
        for rule, text in CASES.items():
            _, _, rid, message = ps.OPTIN_PINNED_RULES[rule]
            with self.subTest(rule=rule):
                self.assertIn(rule, ps.optin_refused(ps.strip_lean_comments(text)))
                with self.assertRaises(ValueError) as caught:
                    ps.validate(text)
                self.assertIn(REFUSED_EARLIER.get(rule, f'{rid}: {message}'), str(caught.exception))

    def test_each_rule_is_refused_by_the_lean_source_bridge(self):
        import legacy_lean_bridge as bridge
        for rule, text in CASES.items():
            _, _, rid, message = ps.OPTIN_PINNED_RULES[rule]
            with self.subTest(rule=rule):
                with self.assertRaises(Exception) as caught:
                    bridge.translate_lean_source(text)
                self.assertIn(REFUSED_EARLIER.get(rule, message), str(caught.exception))

    def test_lifting_a_rule_at_a_listed_pin_releases_exactly_that_rule(self):
        ref = 'f' * 40
        try:
            for rule, text in CASES.items():
                with self.subTest(rule=rule):
                    ps.OPTIN_LIFTED_AT_PIN[ref] = frozenset(set(ps.OPTIN_PINNED_RULES) - {rule})
                    with self.assertRaises(ValueError):
                        ps.check_optin_pinned(ps.strip_lean_comments(text), ref)
                    ps.OPTIN_LIFTED_AT_PIN[ref] = frozenset(ps.OPTIN_PINNED_RULES)
                    ps.check_optin_pinned(ps.strip_lean_comments(text), ref)
        finally:
            ps.OPTIN_LIFTED_AT_PIN.pop(ref, None)

    def test_pairs_the_pin_admits_are_not_touched(self):
        for text in (source(MEASURED, QFT, B2), source(HYBRID, B2), source(MEASURED, STEP2, B2), source(MEASURED, DRIVER, B2),
                     source(B3), source(MEASURED, HYBRID, STEP2), source(HYBRID, DRIVER, WORK_METHOD.replace('work', 'data')),
                     source(MEASURED, DRIVER, design('{ dataRotations := some .fallback }')),
                     source(B3, namespace='PTPPolicySubmission'), source(SHAVE, B2, namespace='PTPPolicySubmission'),
                     source(B3, 'def submittedFullRunDesign : Shor.FullRunDesign := .reference')):
            with self.subTest(text=text):
                self.assertEqual(ps.optin_refused(ps.strip_lean_comments(text)), [])

    def test_comments_do_not_trip_the_gate(self):
        text = source(MEASURED, QFT, '-- ' + B3)
        self.assertEqual(ps.optin_refused(ps.strip_lean_comments(text)), [])


if __name__ == '__main__':
    unittest.main()

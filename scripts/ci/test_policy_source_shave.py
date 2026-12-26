"""The source gate recognises the ancilla-free PhaseProduct declaration, `def submittedOverflow : Shor.OverflowMode := .shave`.

The selector is SEMANTIC (ForShor lowers through `PhaseProductLowerer.ofPolicyShaved`), so admission is decided by the verifier
pin: the pinned ForShor commit is looked up in `SHAVE_PINS` (`shave_boards`), and a board it does not offer refuses every
declaration by name (`R:shave-pending`); an import of the framework module is refused as any unapproved module is. On an
offering pin the shipped form is admitted on a PhaseProduct band policy and on a PhaseTripleProduct policy, the explicit default
`.grow` is omission, and every option it is not priced beside is refused by its `R:shave-*` id (`SHAVE_BESIDE`), with
`selectiveKick` refused for good. A source that does not mention the name is checked exactly as before."""
import re
import unittest
from unittest import mock

import policy_source as ps

HEAD = ('import ForShor.ShorVerification.Framework.ToomCookTable\nimport ForShor.ShorVerification.Framework.Policy\n'
        'import ForShor.ShorVerification.Submission.Decide\n')
OVF = f'import {ps.OVERFLOW_IMPORT}\n'
FULL = 'import ForShor.ShorVerification.Framework.FullRunDesign\n'
AQFT = 'import ForShor.ShorVerification.Framework.AqftDriver\n'
CMP = 'import ForShor.ShorVerification.Framework.ComparatorChoice\n'
LEAF = 'import ForShor.ShorVerification.Framework.PhaseLeaf\n'
PRIM = 'import ForShor.ShorVerification.Framework.PrimitiveSynthesis\n'
MEASURED = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
SHAVE = 'def submittedOverflow : Shor.OverflowMode := .shave\n'
GROW = 'def submittedOverflow : Shor.OverflowMode := .grow\n'
SLICED = 'def slicedAdd : Bool := true\n'
POLICY = 'def policy : ShorPolicySubmission where\n  bands := []\n  sorted := by decide\n\n'
CATALYTIC = '⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩'


def src(body, head=HEAD + OVF, namespace='PolicySubmission'):
    return f'{head}namespace {namespace}\n\nopen Shor Operations\n\n{POLICY}{body}\nend {namespace}\n'


def design(fields):
    return f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {{ {fields} }}\n'


#: The operational pin before the local lift (upstream #317: ForShor ef6ae76): no `SHAVE_PINS` entry.
FORMER_PIN = 'ef6ae76d97062a3e91202e2aa4d1173ac68892d0'
#: Merged ForShor #102.
LIVE_PIN = '6230a6a4981a3395f9d195edd571e5e3b91863c9'


class CoherentMethods(unittest.TestCase):
    def test_overrides(self):
        for comparator in ('', 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n'):
            for method in ps.LEAF_METHOD_LABELS:
                field = f'exponentRotations := some .{method}'
                source = src(SHAVE + comparator + design(field), HEAD + OVF + FULL + (CMP if comparator else ''))
                ps.validate(source)
                for bad in (source.replace(SHAVE, SHAVE + MEASURED), source.replace(field, field + ', ' + field)):
                    with self.assertRaises(ValueError):
                        ps.validate(bad)
        mix = 'synthesis := some .mixedFallback, workRotations := some .direct, step2 := some .fallback, step4 := some .rossSelinger'
        ps.validate(src(SHAVE + design(mix), HEAD + OVF + FULL))


@mock.patch.object(ps, 'pinned_forshor_ref', lambda: FORMER_PIN)
class Pending(unittest.TestCase):
    """At a pin with no `SHAVE_PINS` entry: refused by name, import included; nothing else moves."""

    def test_the_shipped_form_and_the_default_are_refused_pending(self):
        self.assertEqual(ps.shave_boards(), frozenset())
        self.assertNotIn(ps.pinned_forshor_ref(), ps.SHAVE_PINS)
        for body in (SHAVE, GROW):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, rf'{ps.SHAVE_REFUSAL}: line 13, .*R:shave-pending'):
                ps.validate(src(body))

    def test_the_import_alone_is_an_unapproved_module(self):
        with self.assertRaisesRegex(ValueError, rf'{ps.IMPORT_REFUSAL}: line 4 imports {ps.OVERFLOW_IMPORT}'):
            ps.validate(src(''))

    def test_a_source_that_does_not_mention_it_is_unchanged(self):
        for body in ('', 'def x := 1\n', '-- ' + SHAVE, '/- ' + SHAVE + ' -/\n'):
            with self.subTest(body=body):
                ps.validate(src(body, head=HEAD))
                self.assertIsNone(ps.declared_overflow(src(body, head=HEAD)))


    def test_the_ptp_board_is_refused_pending_at_the_pin_too(self):
        with self.assertRaisesRegex(ValueError, r'on the PhaseTripleProduct board at this verifier pin.*R:shave-pending'):
            ps.validate(src(SHAVE, namespace='PTPPolicySubmission'))

    def test_admission_follows_the_pin(self):
        ref = ps.pinned_forshor_ref()
        with mock.patch.dict(ps.SHAVE_PINS, {ref: {'boards': ['pp', 'full'], 'theorems': []}}):
            self.assertEqual(ps.declared_overflow(src(SHAVE)), 'shave')
            with self.assertRaisesRegex(ValueError, r'PhaseTripleProduct board .*R:shave-pending'):
                ps.declared_overflow(src(SHAVE, namespace='PTPPolicySubmission'))
        with mock.patch.dict(ps.SHAVE_PINS, {ref: {'boards': ['pp'], 'theorems': []}}):
            with self.assertRaisesRegex(ValueError, r"order-finding run at this verifier pin.*R:shave-pending"):
                ps.declared_overflow(src(SHAVE))
        with mock.patch.dict(ps.SHAVE_PINS, {'0' * 40: {'boards': ['pp', 'full', 'ptp']}}):
            with self.assertRaisesRegex(ValueError, r'R:shave-pending'):          # another commit's entry admits nothing here
                ps.declared_overflow(src(SHAVE))


class PinnedLive(unittest.TestCase):
    """At the live pin (the local lift): every board offers `.shave`; the entry names each theorem once."""

    def test_the_live_pin_offers_every_board(self):
        self.assertEqual(ps.pinned_forshor_ref(), LIVE_PIN)
        self.assertEqual(ps.shave_boards(), frozenset({'pp', 'full', 'ptp'}))

    def test_the_shipped_form_is_admitted_on_both_namespaces(self):
        self.assertEqual(ps.declared_overflow(src(SHAVE)), 'shave')
        self.assertEqual(ps.declared_overflow(src(SHAVE, namespace='PTPPolicySubmission')), 'shave')

    def test_the_entry_names_each_theorem_once(self):
        theorems = ps.SHAVE_PINS[LIVE_PIN]['theorems']
        self.assertEqual(len(theorems), len(set(theorems)))

    def test_pin_does_not_override_compatible_selectors(self):
        for body in (MEASURED, SLICED, 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n',
                     'def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .mixedFallback\n'):
            with self.subTest(body=body):
                self.assertEqual(ps.check_overflow_selector(src(body + SHAVE, HEAD + OVF + CMP + LEAF)), 'shave')
        self.assertEqual(ps.check_overflow_selector(src(SHAVE, namespace='TreePolicySubmission')), 'shave')

    def test_rotation_methods_are_offered_on_both_products_and_trees(self):
        for namespace in ('PolicySubmission', 'TreePolicySubmission', 'PTPPolicySubmission'):
            for method in ('direct', 'fallback', 'mixedFallback'):
                with self.subTest(namespace=namespace, method=method):
                    body = f'def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .{method}\n'
                    text = src(body + SHAVE, HEAD + OVF + LEAF, namespace)
                    if namespace == 'TreePolicySubmission':
                        text = text.replace(POLICY, 'def policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\n')
                    elif namespace == 'PTPPolicySubmission':
                        text = text.replace('ShorPolicySubmission', 'PTP.PTPPolicy')
                    ps.validate(text)
                    self.assertEqual(ps.declared_overflow(text), 'shave')


class Offered(unittest.TestCase):
    """Exercise the actual verifier pin, including board-specific refusals."""

    def test_the_shipped_form_is_recognised(self):
        s = src(SHAVE)
        ps.validate(s)
        self.assertEqual(ps.declared_overflow(s), 'shave')
        self.assertEqual(ps.SHIPPED_SHAVE_FORM, SHAVE.strip())

    def test_the_explicit_default_is_omission(self):
        s = src(GROW)
        ps.validate(s)
        self.assertIsNone(ps.declared_overflow(s))

    def test_the_qualified_spelling_is_recognised(self):
        s = src('def submittedOverflow : Shor.OverflowMode := Shor.OverflowMode.shave\n')
        ps.validate(s)
        self.assertEqual(ps.declared_overflow(s), 'shave')

    def test_the_form_is_exact(self):
        bad = ('def submittedOverflow : Shor.OverflowMode := .shaved\n', 'def submittedOverflow := .shave\n',
               'def submittedOverflow : Shor.OverflowMode :=\n  .shave\n', 'private def submittedOverflow : Shor.OverflowMode := .shave\n',
               '@[inline] def submittedOverflow : Shor.OverflowMode := .shave\n', '  def submittedOverflow : Shor.OverflowMode := .shave\n',
               SHAVE + 'def y := submittedOverflow\n', 'abbrev submittedOverflow : Shor.OverflowMode := .shave\n')
        for body in bad:
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, ps.SHAVE_REFUSAL):
                ps.validate(src(body))

    def test_a_second_declaration_is_refused(self):
        with self.assertRaisesRegex(ValueError, rf'{ps.SHAVE_REFUSAL}: line 15, `submittedOverflow` is declared twice.*R:shave-twice'):
            ps.validate(src(SHAVE + '\n' + GROW))

    def test_the_ptp_board_and_a_tree_take_it(self):
        s = src(SHAVE, namespace='PTPPolicySubmission')
        ps.validate(s)
        self.assertEqual(ps.declared_overflow(s), 'shave')
        self.assertEqual(ps.declared_overflow(src(SHAVE + SLICED, namespace='PTPPolicySubmission')), 'shave')
        # lane B (B-PTP): both kick-form primitives are priced beside it on the PTP board; on the PhaseProduct board they
        # wait for lane K
        self.assertEqual(ps.declared_overflow(src('def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n' + SHAVE,
                                                  head=HEAD + OVF + PRIM, namespace='PTPPolicySubmission')), 'shave')
        # adaptiveB3 is the AF-B3 kick form on the triple board, and it ranks there: an expected T is ranked as one
        self.assertEqual(ps.declared_overflow(src('def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n' + SHAVE,
                                                  head=HEAD + OVF + PRIM, namespace='PTPPolicySubmission')), 'shave')
        self.assertEqual(ps.declared_full_board_primitive(
            src('def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n' + SHAVE,
                head=HEAD + OVF + PRIM, namespace='PTPPolicySubmission')), 'adaptiveB3')
        # K4: on a policy's PhaseProduct and full boards both kick-form primitives are priced beside it (lane K's K2 rules)
        for prim in ('.catalyticB2', '.adaptiveB3'):
            self.assertEqual(ps.declared_overflow(src(f'def submittedPrimitive : Shor.PrimitiveSynthesis := {prim}\n' + SHAVE,
                                                      head=HEAD + OVF + PRIM)), 'shave')
        # upstream #101: the signed-product leaf beside it, on the policy board (refused on the PTP board by upstream's own id)
        sp_leaf = 'def submittedPhaseLeaf : Shor.PhaseLeaf := .signedProduct\n'
        self.assertEqual(ps.declared_overflow(src(MEASURED + sp_leaf + SHAVE, head=HEAD + OVF + LEAF)), 'shave')
        with self.assertRaises(ValueError) as e:
            ps.validate(src(sp_leaf + SHAVE, head=HEAD + OVF + LEAF, namespace='PTPPolicySubmission'))
        self.assertEqual(str(e.exception), ps.SHAVE_PTP_LEAF_REFUSAL)        # Lean's `leaf_ptp`, word for word
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evaluation'))
        from export_v2.shave_signed_product import PTP_REFUSAL
        self.assertEqual(ps.SHAVE_PTP_LEAF_REFUSAL, PTP_REFUSAL)
        # lane B3: the approximate-QFT driver beside the AF hybrid is priced (its cuts); COMPAT #18 (build 16): beside J5 every
        # role choice is priced too, arithmeticCT included; on a tree too since B20
        aqft = 'import ForShor.ShorVerification.Framework.AqftDriver\n'
        drv = 'def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 40 }\n'
        self.assertEqual(ps.declared_overflow(src('def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n' + drv
                                                  + SHAVE, head=HEAD + OVF + CMP + aqft)), 'shave')
        for d in (drv, 'def submittedAqftDriver : Shor.AqftDriver := { scratch := .arithmeticCT 40 }\n',
                  'def submittedAqftDriver : Shor.AqftDriver := { work := .classic 8, dataCarry := .arithmeticCT 3 }\n'):
            self.assertEqual(ps.declared_overflow(src(d + SHAVE, head=HEAD + OVF + aqft)), 'shave')
        # B20 (M1 group 2): the tree's J5 takes the driver too (Lean `treeShaveDriverDoc`, derived)
        self.assertEqual(ps.declared_overflow(HEAD + OVF + aqft + 'namespace TreePolicySubmission\n\nopen Shor Operations\n\n'
                                              + drv + SHAVE + '\ndef policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\n'
                                              'end TreePolicySubmission\n'), 'shave')
        tree = (HEAD + OVF + 'namespace TreePolicySubmission\n\nopen Shor Operations\n\n' + SHAVE
                + '\ndef policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\nend TreePolicySubmission\n')
        ps.validate(tree)                       # a tree's `.shave`: the PhaseProduct board (`forshor.shave-tree/v1`)
        self.assertEqual(ps.declared_overflow(tree), 'shave')
        grown = tree.replace(SHAVE, 'def submittedOverflow : Shor.OverflowMode := .grow\n')
        ps.validate(grown)                      # the explicit default is omission in a tree too
        self.assertIsNone(ps.declared_overflow(grown))

    def test_it_composes_with_the_readout_the_sliced_adder_and_the_pp_entry(self):
        entry = 'def phaseProductEntry : String := "' + 'a' * 40 + '"\n'
        for body in (MEASURED + SHAVE, SHAVE + SLICED, MEASURED + SHAVE + entry, SLICED + MEASURED + SHAVE):
            with self.subTest(body=body):
                s = src(body)
                ps.validate(s)
                self.assertEqual(ps.declared_overflow(s), 'shave')

    def test_explicit_defaults_are_omission_beside_it(self):
        s = src('def submittedPrimitive : Shor.PrimitiveSynthesis := .rossSelinger\n'
                'def submittedComparator : Shor.ComparatorChoice := .scratch\n'
                'def submittedAqftDriver : Shor.AqftDriver := { }\n' + SHAVE, head=HEAD + OVF + PRIM + CMP + AQFT)
        ps.validate(s)
        self.assertEqual(ps.declared_overflow(s), 'shave')

    def test_it_is_refused_beside_each_option_it_is_not_priced_with(self):
        cases = {
            'R:shave-selective-kick': src(MEASURED + design('step2 := some .selectiveKick') + SHAVE, head=HEAD + OVF + FULL),
            'R:shave-hybrid': src('def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n'
                                  'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .partialProductKicks\n'
                                  + SHAVE, head=HEAD + OVF + CMP),
            # a synthesis-only design is priced (COMPAT A3); beside a rotations leaf it is one method too many
            'R:shave-synthesis': src(MEASURED + 'def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .direct\n'
                                     + design('dataRotations := some .fallback') + SHAVE, head=HEAD + OVF + FULL + LEAF),
        }
        for rid, s in cases.items():
            with self.subTest(rid=rid), self.assertRaisesRegex(ValueError, rf'{ps.SHAVE_REFUSAL}: line \d+, .*\({rid}\)'):
                ps.declared_overflow(s)

    def test_the_af_hybrid_as_built_is_priced_on_either_readout(self):
        hybrid = 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n'
        for body in (MEASURED + hybrid + SHAVE, hybrid + SHAVE):
            s = src(body, head=HEAD + OVF + CMP)
            ps.validate(s)
            self.assertEqual(ps.declared_overflow(s), 'shave')
        # lane B: the flag-carry Step 3 and the approximate-CT cuts, alone and together, on either readout
        flag = 'def submittedHybridStep3 : Shor.HybridStep3 := .flagCarry\n'
        cuts = ('def submittedHybridApproxCT : Shor.HybridApproxCT := { t1 := some (.truncated 40), t2 := some (.classic 45), '
                'wide := some 40 }\n')
        for body in (MEASURED + hybrid + flag + SHAVE, hybrid + flag + SHAVE, MEASURED + hybrid + cuts + SHAVE,
                     hybrid + flag + cuts + SHAVE):
            self.assertEqual(ps.declared_overflow(src(body, head=HEAD + OVF + CMP)), 'shave')
        # a catalytic a = -M route (COMPAT #24) is priced beside a catalytic comparator family, as at `.grow`, and not
        # without one
        for route in ('.leafY', '.extendedHalf', '.partialProductKicks'):
            decl = f'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := {route}\n'
            option = src(MEASURED + hybrid + decl + SHAVE, head=HEAD + OVF + CMP)
            with self.subTest(route=route), self.assertRaisesRegex(ValueError, r'\(R:shave-hybrid\)') as refused:
                ps.declared_overflow(option)
            # COMPAT-02-A: the refusal names the price's requirement, not a Lean source rule (Lean's `scaledRouteOn`
            # names every route beside the hybrid)
            self.assertIn(ps.SHAVE_ROUTE_WITHOUT_CATALYTIC, str(refused.exception))
            self.assertNotIn('Lean requires', str(refused.exception))
            for coherent in (src(hybrid + decl + SHAVE, head=HEAD + OVF + CMP),):
                with self.subTest(route=route, readout='coherent'), self.assertRaisesRegex(ValueError, r'\(R:shave-hybrid\)'):
                    ps.validate(coherent)
            beside = src(MEASURED + hybrid + decl + design('comparator := some ⟨.catalytic, .exact⟩') + SHAVE,
                         head=HEAD + OVF + CMP + FULL)
            with self.subTest(route=route, beside='catalytic comparator'):
                self.assertEqual(ps.declared_overflow(beside), 'shave')
            other = src(MEASURED + hybrid + decl + design('data := some ⟨.catalytic, .exact⟩') + SHAVE,
                        head=HEAD + OVF + CMP + FULL)
            with self.subTest(route=route, beside='catalytic data'), self.assertRaisesRegex(ValueError, r'\(R:shave-hybrid\)'):
                ps.declared_overflow(other)

    def test_the_kick_forms_are_priced_on_a_policy_and_on_a_tree(self):
        """K4 (COMPAT #8-#11, #16, #17): the uniform / cma leaf, both primitives, a catalytic QFT family and a catalytic phase
        step are priced beside `.shave` on a policy's boards (Lean DL14 admits each) and on a tree's (Lean af/build15,
        `TreeCell.attestKick`; the tree route prices them, `tree_route.verify._tree_kick_options`)."""
        head = HEAD + OVF + LEAF + FULL + PRIM
        kicks = {'R:shave-leaf': ['def submittedPhaseLeaf : Shor.PhaseLeaf := .uniform\n',
                                  'def submittedPhaseLeaf : Shor.PhaseLeaf := .cma ⟨25, 5, by decide, by decide, by decide⟩\n',
                                  'def submittedPhaseLeaf : Shor.PhaseLeaf := .cma ⟨25, 5, by decide, by decide, by decide⟩ (some 13)\n'],
                 'R:shave-primitive': ['def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n',
                                       'def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n'],
                 'R:shave-phase-step': [design('step2 := some (.catalytic ⟨75, 5, by decide, by decide, by decide⟩)'),
                                        design('step1 := some (.catalytic ⟨75, 5, by decide, by decide, by decide⟩ (some 13))')],
                 'R:shave-design': [design(f'data := some {CATALYTIC}'), design('work := some ⟨.catalytic, .exact⟩'),
                                    design(f'data := some {CATALYTIC}, work := some ⟨.rossSelinger, .exact⟩')]}
        tree_head = HEAD + OVF + LEAF + FULL + PRIM
        for rid, decls in kicks.items():
            for decl in decls:
                with self.subTest(decl=decl):
                    self.assertEqual(ps.declared_overflow(src(MEASURED + decl + SHAVE, head=head)), 'shave')
                    tree = (tree_head + 'namespace TreePolicySubmission\n\nopen Shor Operations\n\n' + MEASURED + decl + SHAVE
                            + '\ndef policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\nend TreePolicySubmission\n')
                    self.assertEqual(ps.declared_overflow(tree), 'shave', rid)
        # a kick field beside anything the gate does not take is still refused (a profile, a non-reference multiplier)
        with self.assertRaisesRegex(ValueError, r'R:shave-design|names a'):
            ps.declared_overflow(src(MEASURED + design(f'data := some {CATALYTIC}, dataRotations := some .bogus') + SHAVE,
                                     head=head))

    def test_each_leaf_form_is_refused_by_its_cell(self):
        head = HEAD + OVF + LEAF + FULL
        ps.validate(src('def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .rossSelinger\n' + SHAVE, head=head))
        # every rotations leaf is priced beside it (COMPAT A2), alone and beside the AF hybrid
        for m in ('fallback', 'direct'):
            self.assertEqual(ps.declared_overflow(src(MEASURED + f'def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .{m}\n'
                                                      + SHAVE, head=head)), 'shave')
        # a synthesis-only design is priced beside it (COMPAT A3)
        for body in ('dataRotations := some .fallback', 'synthesis := some .mixedFallback', 'step2 := some .direct',
                     'synthesis := some .mixedFallback, step1 := some .fallback'):
            self.assertEqual(ps.declared_overflow(src(MEASURED + design(body) + SHAVE, head=HEAD + OVF + FULL)), 'shave')
        # an exact Ross-Selinger family is the reference circuit (COMPAT A4); an approximate one is refused by name
        self.assertEqual(ps.declared_overflow(src(MEASURED + design('data := some ⟨.rossSelinger, .exact⟩') + SHAVE,
                                                  head=HEAD + OVF + FULL)), 'shave')
        self.assertEqual(ps.declared_overflow(src(MEASURED + design('synthesis := some .direct, work := some ⟨.rossSelinger, .exact⟩')
                                                  + SHAVE, head=HEAD + OVF + FULL)), 'shave')
        rsa = '⟨.rossSelinger, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩'
        self.assertEqual(ps.declared_overflow(src(MEASURED + design(f'data := some {rsa}, scratch := some {rsa}') + SHAVE,
                                                  head=HEAD + OVF + FULL)), 'shave')
        # a catalytic family is the K4 kick form (priced; `test_the_kick_forms_are_priced_on_a_policy_and_refused_on_a_tree`)
        self.assertEqual(ps.declared_overflow(src(MEASURED + design('data := some ⟨.catalytic, .exact⟩') + SHAVE,
                                                  head=HEAD + OVF + FULL)), 'shave')
        mf = 'def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .mixedFallback\n'
        self.assertEqual(ps.declared_overflow(src(MEASURED + mf + SHAVE, head=head)), 'shave')
        self.assertEqual(ps.declared_overflow(src(
            MEASURED + mf + 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n' + SHAVE, head=head + CMP)), 'shave')

    def test_no_refusal_text_names_a_known_issue(self):
        for text in list(ps.SHAVE_BESIDE.values()) + list(ps.SHAVE_BOARD_ONLY.values()) + [ps.SHAVE_PENDING,
                                                                                     ps.SHAVE_ROUTE_WITHOUT_CATALYTIC]:
            for word in ('bug', 'broken', 'wrong', 'incorrect', 'unsound', 'known issue'):
                self.assertNotIn(word, text.lower())


if __name__ == '__main__':
    unittest.main()


class KickBesideTheJ5Driver(unittest.TestCase):
    """M1 #18: a kick form beside J5's approximate-QFT driver is the mixed run (Lean DL19 `shaveDriverDoc` prints it in
    kick form; `shave_kick_scoped`'s `driver=` prices it); adaptiveB3 stays refused (Lean's `aqftExclusive`)."""

    def test_each_kick_form_is_accepted_and_adaptive_b3_refused(self):
        drv = 'def submittedAqftDriver : Shor.AqftDriver := { scratch := .directCT 40 }\n'
        cat = '⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩'
        for body, head in (
                ('def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n', HEAD + OVF + AQFT + PRIM),
                ('def submittedPhaseLeaf : Shor.PhaseLeaf := .uniform\n', HEAD + OVF + AQFT + LEAF),
                ('def submittedPhaseLeaf : Shor.PhaseLeaf := .cma ⟨25, 5, by decide, by decide, by decide⟩\n',
                 HEAD + OVF + AQFT + LEAF),
                (design(f'data := some {cat}'), HEAD + OVF + AQFT + FULL)):
            with self.subTest(body=body):
                self.assertEqual(ps.declared_overflow(src(MEASURED + drv + body + SHAVE, head=head)), 'shave')
        with self.assertRaises(ValueError) as e:
            ps.validate(src(MEASURED + drv + 'def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n' + SHAVE,
                            head=HEAD + OVF + AQFT + PRIM))
        self.assertIn('aqftExclusive', str(e.exception))
        # a rotations leaf beside it is printed (and priced)
        self.assertEqual(ps.declared_overflow(src(MEASURED + drv + 'def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .direct\n'
                                                  + SHAVE, head=HEAD + OVF + AQFT + LEAF)), 'shave')
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evaluation'))
        from export_v2.shave_aqft_driver import BESIDE_REFUSAL
        self.assertEqual(ps.SHAVE_AQFT_BESIDE_REFUSAL, BESIDE_REFUSAL)


class TreeHybridKick(unittest.TestCase):
    """COMPLETION_STATUS #27k: a kick form on a tree's HRS-PP-hybrid is refused by name (no tree-hybrid kick statement);
    the tree's kick forms without the hybrid, the hybrid without a kick form and adaptiveB3 (its full run stays plain) are not."""

    def tree(self, body, imports=''):
        return (HEAD + OVF + CMP + imports + 'namespace TreePolicySubmission\n\nopen Shor Operations\n\n' + body + SHAVE
                + '\ndef policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\nend TreePolicySubmission\n')

    def test_each_kick_form_on_the_tree_hybrid_passes_the_gate(self):
        # #27k, lifted at DL19 (7b07dd5fb): Lean retires shaveTreeHybridKick; the refusal text stays as the record
        hyb = 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n'
        cat = '⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩'
        for body, imp in (('def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n', PRIM),
                          ('def submittedPhaseLeaf : Shor.PhaseLeaf := .uniform\n', LEAF),
                          ('def submittedPhaseLeaf : Shor.PhaseLeaf := .cma ⟨25, 5, by decide, by decide, by decide⟩\n', LEAF),
                          (design(f'comparator := some {cat}'), FULL),
                          (design('step2 := some (.catalytic ⟨75, 5, by decide, by decide, by decide⟩)'), FULL)):
            for readout in ((MEASURED,) if 'FullRunDesign' in body else (MEASURED, '')):   # a design takes the readout
                with self.subTest(body=body, readout=readout):
                    text = self.tree(readout + hyb + body, imp)
                    ps.validate(text)
                    self.assertEqual(ps.declared_overflow(text), 'shave')
        self.assertTrue(ps.SHAVE_TREE_HYBRID_KICK_OPEN)
        # not refused by this rule: the tree's kick forms without the hybrid, the plain tree hybrid, adaptiveB3 beside it
        for text in (self.tree('def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n', PRIM),
                     self.tree(MEASURED + hyb), self.tree(hyb + 'def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n',
                                                          PRIM)):
            with self.subTest(text=text):
                self.assertEqual(ps.declared_overflow(text), 'shave')
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evaluation'))
        from export_v2.shave_kick_scoped import TREE_HYBRID_KICK_REFUSAL
        self.assertEqual(ps.SHAVE_TREE_HYBRID_KICK_REFUSAL, TREE_HYBRID_KICK_REFUSAL)

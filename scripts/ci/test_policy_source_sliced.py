"""The source gate recognises the bit-sliced adder declaration, `def slicedAdd : Bool := true`, in one form.

The declaration is INERT: Lean elaborates it and ForShor reads no declaration of that name, so this gate is the only thing
that tells a recognised declaration from a typo or a mention. It is accepted on a PhaseProduct policy only, once, in
exactly the shipped form, and refused by name beside every option the sliced price does not compose with (`R:sliced-*`).
A source that does not mention the name is checked exactly as it was before the option existed."""
import unittest

import policy_source as ps

HEAD = ('import ForShor.ShorVerification.Framework.ToomCookTable\nimport ForShor.ShorVerification.Framework.Policy\n'
        'import ForShor.ShorVerification.Submission.Decide\n')
FULL = 'import ForShor.ShorVerification.Framework.FullRunDesign\n'
AQFT = 'import ForShor.ShorVerification.Framework.AqftDriver\n'
CMP = 'import ForShor.ShorVerification.Framework.ComparatorChoice\n'
MEASURED = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
SLICED = 'def slicedAdd : Bool := true\n'
POLICY = 'def policy : ShorPolicySubmission where\n  bands := []\n  sorted := by decide\n\n'
CATALYTIC = '⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩'


def src(body, head=HEAD, namespace='PolicySubmission'):
    return f'{head}namespace {namespace}\n\nopen Shor Operations\n\n{POLICY}{body}\nend {namespace}\n'


def design(fields):
    return f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {{ {fields} }}\n'


class SlicedAddGate(unittest.TestCase):
    def test_the_shipped_form_is_recognised(self):
        s = src(SLICED)
        ps.validate(s)
        self.assertTrue(ps.declared_sliced_add(s))
        self.assertEqual(ps.SHIPPED_SLICED_FORM, SLICED.strip())

    def test_a_source_that_does_not_mention_it_is_not_sliced(self):
        for body in ('', 'def x := 1\n', '-- def slicedAdd : Bool := true\n', '/- def slicedAdd : Bool := false -/\n'):
            with self.subTest(body=body):
                s = src(body)
                ps.validate(s)
                self.assertFalse(ps.declared_sliced_add(s))

    def test_it_is_recognised_wherever_in_the_namespace_a_command_can_stand(self):
        for body in (SLICED + 'def x := 1\n', 'def x := 1\n\n' + SLICED, MEASURED + SLICED,
                     SLICED + 'theorem t : True := trivial\n'):
            with self.subTest(body=body):
                s = src(body)
                ps.validate(s)
                self.assertTrue(ps.declared_sliced_add(s))

    def test_the_form_is_exact(self):
        bad = ('def slicedAdd : Bool := false\n', 'def slicedAdd : Bool := True\n', 'def slicedAdd : Nat := 1\n',
               'def slicedAdd := true\n', 'def slicedAdd : Bool :=\n  true\n', 'def slicedAdd : Bool := true && true\n',
               'def slicedAdd : Bool := true\n  -- not a continuation\n  && true\n', 'private def slicedAdd : Bool := true\n',
               '@[inline] def slicedAdd : Bool := true\n', 'abbrev slicedAdd : Bool := true\n',
               'theorem slicedAdd : True := trivial\n', '  def slicedAdd : Bool := true\n',
               'def slicedAddX : Bool := true\ndef y := slicedAdd\n', 'def PolicySubmission.slicedAdd : Bool := true\n',
               'def policy2 := slicedAdd\n', 'def slicedAdd : Bool := true\ndef y : Bool := slicedAdd\n',
               'def slicedAdd : Bool := true\ndef y : Bool := PolicySubmission.slicedAdd\n')
        for body in bad:
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, ps.SLICED_REFUSAL):
                ps.validate(src(body))

    def test_a_refusal_names_the_line(self):
        with self.assertRaisesRegex(ValueError, rf'{ps.SLICED_REFUSAL}: line 12, .*R:sliced-form'):
            ps.validate(src('def slicedAdd : Bool := false\n'))

    def test_a_second_declaration_is_refused(self):
        with self.assertRaisesRegex(ValueError, rf'{ps.SLICED_REFUSAL}: line 14, `slicedAdd` is declared twice, at lines 12 and 14.*R:sliced-twice'):
            ps.validate(src(SLICED + '\n' + SLICED))

    def test_a_declaration_before_the_modifier_check(self):
        with self.assertRaisesRegex(ValueError, ps.SLICED_REFUSAL):
            ps.validate(src('@[reducible]\n' + SLICED))

    def test_a_ptp_policy_and_a_tree_take_it_and_other_namespaces_are_refused_by_name(self):
        # freeing:D4 -- the PhaseTripleProduct namespace is a board the option is priced on
        self.assertTrue(ps.declared_sliced_add(src(SLICED, namespace='PTPPolicySubmission')))
        tree = (HEAD + 'namespace TreePolicySubmission\n\nopen Shor Operations\n\n' + SLICED + '\ndef policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\n'
                'end TreePolicySubmission\n')
        ps.validate(tree)                                                            # freeing:D3: a tree takes the option
        self.assertTrue(ps.declared_sliced_add(tree))
        beside = tree.replace(SLICED, SLICED + 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n')
        with self.assertRaisesRegex(ValueError, r'R:sliced-hybrid'):                  # beside the coherent run, the readout and the design only
            ps.declared_sliced_add(beside)
        with self.assertRaisesRegex(ValueError, ps.SLICED_REFUSAL):
            ps.validate(src(SLICED, namespace='Elsewhere'))
        with self.assertRaisesRegex(ValueError, ps.SLICED_REFUSAL):                 # outside the namespace
            ps.validate(HEAD + SLICED + src(''))

    def test_it_composes_with_the_readout_and_a_qft_design(self):
        coherent = src('def submittedDesign : Shor.SubmissionDesign := { readout := .coherent }\n' + SLICED, head=HEAD)
        for s in (coherent, src(MEASURED + SLICED),
                  src(MEASURED + design(f'data := some {CATALYTIC}') + SLICED, head=HEAD + FULL),
                  src(design(f'exponent := some {CATALYTIC}') + SLICED, head=HEAD + FULL)):
            with self.subTest(s=s):
                ps.validate(s)
                self.assertTrue(ps.declared_sliced_add(s))

    def test_explicit_defaults_are_omission_and_do_not_block_it(self):
        s = src('def submittedPrimitive : Shor.PrimitiveSynthesis := .rossSelinger\n'
                'def submittedComparator : Shor.ComparatorChoice := .scratch\n'
                'def submittedAqftDriver : Shor.AqftDriver := { }\n' + SLICED,
                head=HEAD + 'import ForShor.ShorVerification.Framework.PrimitiveSynthesis\n' + CMP + AQFT)
        ps.validate(s)
        self.assertTrue(ps.declared_sliced_add(s))

    def test_the_freed_pairs_are_priced_not_refused(self):
        # freeing:D1, D2, D5 -- the hybrid comparator, an approximate-QFT driver and catalyticB2 compose with the option
        cases = {
            'D1': src('def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n' + MEASURED + SLICED, head=HEAD + CMP),
            'D2': src(MEASURED + 'def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 85 }\n' + SLICED,
                      head=HEAD + AQFT),
            'D5': src(MEASURED + 'def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n' + SLICED,
                      head=HEAD + 'import ForShor.ShorVerification.Framework.PrimitiveSynthesis\n'),
            'D5-B3': src(MEASURED + 'def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n' + SLICED,
                         head=HEAD + 'import ForShor.ShorVerification.Framework.PrimitiveSynthesis\n'),
        }
        for name, s in cases.items():
            with self.subTest(name=name):
                self.assertTrue(ps.declared_sliced_add(s))

    def test_it_is_refused_beside_each_option_it_does_not_compose_with(self):
        cases = {
            'R:sliced-primitive': src('def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\ndef x := 1\n'
                                      'def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n' + SLICED,
                                      head=HEAD + 'import ForShor.ShorVerification.Framework.PrimitiveSynthesis\n'),
            'R:sliced-synthesis': src(MEASURED + design('dataRotations := some .fallback') + SLICED, head=HEAD + FULL),
            'R:sliced-phase-step': src(MEASURED + design('step2 := some (.catalytic ⟨75, 5, by decide, by decide, by decide⟩)') + SLICED,
                                       head=HEAD + FULL),
        }
        for name, s in cases.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, rf'{ps.SLICED_REFUSAL}: line \d+, .*\({name}\)'):
                    ps.validate(s)
                with self.assertRaisesRegex(ValueError, name):
                    ps.declared_sliced_add(s)

    def test_it_is_admitted_beside_each_priced_phase_product_leaf_form(self):
        # A rotations or cma leaf prices rotation sites the option does not touch, and the uniform leaf is catalyticB2 (priced
        # beside the option): each form is admitted, with its method and cutoff.
        head = HEAD + 'import ForShor.ShorVerification.Framework.PhaseLeaf\n'
        ceiling = '⟨25, 5, by decide, by decide, by decide⟩'
        for value in ('.rotations .fallback', '.uniform', f'.cma {ceiling}', f'.cma {ceiling} (some 24) .mixedFallback'):
            s = src(MEASURED + f'def submittedPhaseLeaf : Shor.PhaseLeaf := {value}\n' + SLICED, head=head)
            with self.subTest(value=value):
                ps.validate(s)
                self.assertTrue(ps.declared_sliced_add(s))
        # negative control: the signed-product leaf is not priced under the option, refused by name
        s = src(MEASURED + f'def submittedPhaseLeaf : Shor.PhaseLeaf := .{ps.SHELL_LEAF_CTOR}\n' + SLICED, head=head)
        with self.assertRaisesRegex(ValueError, 'R:sliced-leaf|R:signed'):
            ps.validate(s)

    def test_the_explicit_default_leaf_prints_nothing_and_is_accepted_beside_it(self):
        head = HEAD + 'import ForShor.ShorVerification.Framework.PhaseLeaf\n'
        s = src(MEASURED + 'def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .rossSelinger\n' + SLICED, head=head)
        ps.validate(s)
        self.assertTrue(ps.declared_sliced_add(s))

    def test_without_the_declaration_those_sources_are_judged_as_before(self):
        # the same sources minus the declaration: nothing the new gate does is reachable
        for s in (src(MEASURED + design('dataRotations := some .fallback'), head=HEAD + FULL),
                  src(MEASURED + 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n', head=HEAD + CMP),
                  src(MEASURED + 'def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 85 }\n', head=HEAD + AQFT)):
            with self.subTest(s=s):
                ps.validate(s)
                self.assertFalse(ps.declared_sliced_add(s))

    def test_the_declaration_needs_no_import(self):
        s = src(SLICED)
        self.assertNotIn('Framework', s.split('namespace')[0].replace(HEAD, ''))
        ps.validate(s)

    def test_the_command_line_gate_accepts_and_refuses(self):
        import subprocess, sys, tempfile, pathlib
        with tempfile.TemporaryDirectory() as d:
            for text, code in ((src(SLICED), 0), (src('def slicedAdd : Bool := false\n'), 1)):
                path = pathlib.Path(d) / 'Policy.lean'
                path.write_text(text)
                run = subprocess.run([sys.executable, ps.__file__, str(path)], capture_output=True, text=True)
                self.assertEqual(run.returncode, code, run.stderr)
                if code:
                    self.assertIn(ps.SLICED_REFUSAL, run.stderr)


if __name__ == '__main__':
    unittest.main()

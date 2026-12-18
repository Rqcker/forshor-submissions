"""At the pinned verifier, the five named quotient profiles require `.shave` and semiclassical readout.
Literal multiplier records and coherent variants remain unsupported."""
import re
import unittest

import policy_source as ps
import test_policy_source_shave as T

KICK_PROFILES = ("quotientCatalytic", "quotientBandedDataCatalyticWork", "quotientFallbackDataCatalyticWork", "quotientStep2Fallback")
LINE = re.compile(r"line \d+")
LITERALS = ("{ multiplier := .quotientStream }",
            "{ multiplier := .quotientStream, data := some ⟨.rossSelinger, .exact⟩ }",
            f"{{ multiplier := .quotientStream, data := some {T.CATALYTIC} }}")


def refusal(source):
    try:
        ps.validate(source)
    except ValueError as error:
        return str(error)
    return None


def decl(value, measured=True):
    return (T.MEASURED if measured else "") + f"def submittedFullRunDesign : Shor.FullRunDesign := {value}\n"


class QuotientStreamShave(unittest.TestCase):
    def test_quotient_exact_admitted_beside_shave(self):
        for value in ("Shor.FullRunDesign.quotientExact", "FullRunDesign.quotientExact", ".quotientExact"):
            with self.subTest(value=value):
                self.assertIsNone(refusal(T.src(decl(value) + T.SHAVE, head=T.HEAD + T.OVF + T.FULL)))

    def test_grow_unchanged(self):
        for value in ("Shor.FullRunDesign.quotientExact",) + tuple(f"Shor.FullRunDesign.{p}" for p in KICK_PROFILES) + LITERALS:
            with self.subTest(value=value):
                grow = refusal(T.src(decl(value), head=T.HEAD + T.FULL))
                self.assertIsNotNone(grow)
                self.assertTrue(grow.startswith(ps.FULL_RUN_REFUSAL))
                self.assertNotRegex(grow, re.escape("R:shave"))

    def test_named_kick_profiles_admitted(self):
        for p in KICK_PROFILES:
            with self.subTest(profile=p):
                self.assertIsNone(refusal(T.src(decl(f"Shor.FullRunDesign.{p}") + T.SHAVE, head=T.HEAD + T.OVF + T.FULL)))

    def test_named_profile_survives_source_extraction(self):
        profiles = {
            'quotientExact': 'quotient-exact',
            'quotientCatalytic': 'quotient-catalytic',
            'quotientStep2Fallback': 'quotient-step2-fallback',
            'quotientBandedDataCatalyticWork': 'quotient-banded-data-catalytic-work',
            'quotientFallbackDataCatalyticWork': 'quotient-fallback-data-catalytic-work',
        }
        for name, expected in profiles.items():
            for prefix in ('.', 'FullRunDesign.', 'Shor.FullRunDesign.'):
                with self.subTest(name=name, prefix=prefix):
                    text = T.src('-- submittedFullRunDesign := .quotientExact\n' + decl(prefix + name) + T.SHAVE,
                                 head=T.HEAD + T.OVF + T.FULL)
                    self.assertEqual(ps.declared_shave_quotient(text), expected)

    def test_literals_refused_as_grow(self):
        for value in LITERALS:
            with self.subTest(value=value):
                grow = refusal(T.src(decl(value), head=T.HEAD + T.FULL))
                shave = refusal(T.src(decl(value) + T.SHAVE, head=T.HEAD + T.OVF + T.FULL))
                self.assertEqual(LINE.sub("line N", grow), LINE.sub("line N", shave))

    def test_tree_admits_quotient_exact_beside_shave(self):
        # `.grow`'s tree board takes the profiles (the Lean tree checks share `OptIn`), so `.shave`'s does
        tree = (T.HEAD + T.OVF + T.FULL + 'namespace TreePolicySubmission\n\nopen Shor Operations\n\n' + T.SHAVE
                + decl("Shor.FullRunDesign.quotientExact")
                + '\ndef policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\nend TreePolicySubmission\n')
        self.assertIsNone(refusal(tree))
        # M6w: lane Q's kick / banded labels on the tree too (Lean prints them, `TreeCell.attestKick`; the tree route binds them)
        for profile in KICK_PROFILES:
            self.assertIsNone(refusal(tree.replace("quotientExact", profile)), profile)

    def test_coherent_refused(self):
        why = refusal(T.src(decl("Shor.FullRunDesign.quotientExact", measured=False) + T.SHAVE, head=T.HEAD + T.OVF + T.FULL))
        self.assertIsNotNone(why)
        self.assertTrue(why.startswith(ps.FULL_RUN_REFUSAL))

    def test_cma_on_named_quotients_matches_the_lean_gate(self):
        cma = 'def submittedPhaseLeaf : Shor.PhaseLeaf := .cma ⟨25, 5, by decide, by decide, by decide⟩'
        for ns in ('PolicySubmission', 'TreePolicySubmission'):
            for profile in ('quotientExact', *KICK_PROFILES):
                for threshold in ('', ' (some 13)'):
                    body = T.SHAVE + decl('.' + profile) + cma + threshold + '\n'
                    src = T.src(body, T.HEAD + T.OVF + T.FULL + T.LEAF, namespace=ns)
                    if ns == 'TreePolicySubmission':
                        src = src.replace(T.POLICY, 'def policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\n')
                    with self.subTest(namespace=ns, profile=profile, threshold=threshold):
                        ps.validate(src)
                        self.assertEqual(ps.declared_leaf(src)['form'], 'cma')
                        with self.assertRaisesRegex(ValueError, 'R:leaf-max-leaf-bits'):
                            ps.validate(src.replace(cma + threshold, cma + ' (some 0)'))
                        with self.assertRaises(ValueError):
                            ps.validate(src.replace(T.SHAVE, T.GROW))
                        with self.assertRaises(ValueError):
                            ps.validate(src.replace(T.MEASURED, ''))


if __name__ == "__main__":
    unittest.main()

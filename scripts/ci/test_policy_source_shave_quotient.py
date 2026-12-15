"""COMPAT #12 (lane Q, W1; owner ruling 2026-12-11: above the `.grow` bar). Beside `.shave` in its shipped form and the
semiclassical readout, `Shor.FullRunDesign.quotientExact` is the ancilla-free quotient-stream multiplier and is ADMITTED
(priced by `export_v2/shave_quotient.py`; Lean `Shor.ShaveRule.shaveQuotient`). The other four profiles name a catalytic or
banded QFT family that is not priced beside `.shave` yet and are refused by name (`R:shave-quotient-pending`). Without `.shave`
every quotient-stream design is refused exactly as before, and beside `.shave` a design literal naming the topology
(`{ multiplier := .quotientStream, .. }`) is refused as grow refuses it."""
import re
import unittest
from unittest import mock

import policy_source as ps
import test_policy_source_shave as T

PENDING = ("quotientCatalytic", "quotientBandedDataCatalyticWork", "quotientFallbackDataCatalyticWork", "quotientStep2Fallback")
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


@mock.patch.object(ps, "shave_boards", lambda: T.ALL_BOARDS)
@mock.patch.object(ps, "plain_shave_only", lambda: False)
class QuotientStreamShave(unittest.TestCase):
    def test_quotient_exact_admitted_beside_shave(self):
        for value in ("Shor.FullRunDesign.quotientExact", "FullRunDesign.quotientExact", ".quotientExact"):
            with self.subTest(value=value):
                self.assertIsNone(refusal(T.src(decl(value) + T.SHAVE, head=T.HEAD + T.OVF + T.FULL)))

    def test_grow_unchanged(self):
        for value in ("Shor.FullRunDesign.quotientExact",) + tuple(f"Shor.FullRunDesign.{p}" for p in PENDING) + LITERALS:
            with self.subTest(value=value):
                grow = refusal(T.src(decl(value), head=T.HEAD + T.FULL))
                self.assertIsNotNone(grow)
                self.assertTrue(grow.startswith(ps.FULL_RUN_REFUSAL))
                self.assertNotRegex(grow, re.escape("R:shave"))

    def test_pending_profiles_refused_by_name(self):
        # lane Q's hand-off: the four kick / banded labels are priced (at Lean's printed W / g / m*) on the policy board
        for p in PENDING:
            with self.subTest(profile=p):
                self.assertIsNone(refusal(T.src(decl(f"Shor.FullRunDesign.{p}") + T.SHAVE, head=T.HEAD + T.OVF + T.FULL)))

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
        for profile in ("quotientCatalytic", "quotientBandedDataCatalyticWork", "quotientFallbackDataCatalyticWork",
                        "quotientStep2Fallback"):
            self.assertIsNone(refusal(tree.replace("quotientExact", profile)), profile)

    def test_coherent_refused(self):
        why = refusal(T.src(decl("Shor.FullRunDesign.quotientExact", measured=False) + T.SHAVE, head=T.HEAD + T.OVF + T.FULL))
        self.assertIsNotNone(why)
        self.assertTrue(why.startswith(ps.FULL_RUN_REFUSAL))


if __name__ == "__main__":
    unittest.main()

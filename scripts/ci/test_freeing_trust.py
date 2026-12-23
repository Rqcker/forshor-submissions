"""`trust_of` table test with negative controls (rule-freeing WS-V S0). Standard library only; no engine needed.

Every class of option that exists today is checked for its Table 13 wording, as the pack words it and as the priced rows
carry it, and every mutant ("priced" turned into "proved", ...) must make its check fail.
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path[:0] = [str(HERE.parents[1] / "evaluation"), str(HERE.parents[1] / "scripts")]
import freeing_trust as ft  # noqa: E402


class Table13(unittest.TestCase):
    def test_document_table_is_the_frozen_table(self):
        self.assertEqual(ft.check_document(ft.RULES.read_text()), [])

    def test_frozen_table_has_the_16_rows_and_the_exact_headline_strings(self):
        table = ft.frozen()
        self.assertEqual([r["key"] for r in table["rows"]], list(ft.ROW_KEYS))
        exact = ft.exact_strings(table)
        self.assertEqual(exact["any_t"], "T counted in Python (Qualtran), not proved in Lean.")
        self.assertEqual(exact["any_q"], "Q is the live-qubit peak, a formula over the policy's widths, not proved in Lean for this policy.")
        self.assertEqual(exact["qft_design"], "ForShor attests the declared design; its approximate or catalysed QFTs are priced, not proved in Lean.")
        self.assertEqual(exact["catalytic_step"], "ForShor attests the declared design; the catalytic steps' T, widths and error bounds are priced, not proved in Lean.")
        self.assertEqual(exact["synthesis"], "An expected T, priced, not proved in Lean.")
        self.assertEqual(exact["mixed_fallback"], "It assumes a fresh, independent random draw at every rotation on every shot.")
        self.assertEqual(exact["full_run"], "ForShor policy-verified")
        self.assertEqual(exact["pp_checked"], "Policy Lean-verified at exact widths")
        self.assertEqual(ft.all_exact(table)["ptp_option_q"], [exact["ptp_checked"]])

    def test_every_class_names_rows_that_exist(self):
        for name, keys in ft.CLASSES.items():
            self.assertTrue(set(keys) <= set(ft.ROW_KEYS), name)
            self.assertIn("any_t", keys, name)

    def test_the_option_classes_exercise_every_row(self):
        """If a row of Table 13 had no class, a change to its wording would pass every class test."""
        self.assertEqual(set(ft.ROW_KEYS) - {k for keys in ft.CLASSES.values() for k in keys}, set())

    def test_the_pack_restates_every_exact_row_verbatim(self):
        self.assertEqual(ft.check_pack_restatements(ft.LEGACY_TRUST.read_text()), [])
        restated = ft.skill_restatements(ft.LEGACY_TRUST.read_text())
        self.assertTrue(all(v for v in restated.values()), restated)

    #: Rows whose Table 13 string the pack does not carry verbatim (a local finding for the pack owner, not a failure here).
    KNOWN_PACK_GAPS = {"tree_parts"}

    def test_the_ptp_option_row_says_what_the_row_q_is_and_does_not_say_proved(self):
        row = next(r for r in ft.frozen()["rows"] if r["key"] == "ptp_option_q")
        self.assertIn("the PhaseTripleProduct board's Q plus any extra qubits the option adds (none for the sliced adder), a priced count", row["say"])
        self.assertIn("is counted in Python (Qualtran), not proved in Lean", row["say"])
        self.assertEqual(ft.unsupported_claims(row["say"], strict=True), [])
        self.assertIn("the row's Q is the PhaseTripleProduct board's Q", ft.LEGACY_TRUST.read_text())

    def test_the_sliced_tree_row_says_priced_not_proved_and_not_kernel_checked(self):
        """A sliced tree's Q is priced (`SLICED_TREE_Q_PROVED` is False): the row says so in the owner's words, the plain-tree rows
        exclude a sliced adder, and the pack restates the row."""
        rows = {r["key"]: r for r in ft.frozen()["rows"]}
        row = rows["tree_sliced_q"]
        self.assertEqual(row["case"], "A tree policy with a sliced adder")
        self.assertEqual(row["say"], "Say that " + ft.SKILL_PROSE["tree_sliced_q"] + ".")
        self.assertIn("is a priced count (the PhaseProduct board's priced Q), not proved in Lean, and not a kernel-checked number", row["say"])
        self.assertIn("the tree's T is counted in Python (Qualtran)", row["say"])
        self.assertEqual(row["exact"], [])
        self.assertEqual(ft.unsupported_claims(row["say"], strict=True), [])
        for key in ("tree_plain", "tree_parts"):
            self.assertIn("has no sliced adder", rows[key]["case"], key)
        self.assertNotIn("sliced", rows["tree_leaf"]["case"] + rows["tree_b2"]["case"])
        self.assertIn(ft.SKILL_PROSE["tree_sliced_q"], " ".join(ft.LEGACY_TRUST.read_text().split()))
        self.assertEqual(ft.check_pack_restatements(ft.LEGACY_TRUST.read_text()), [])

    def test_the_sliced_tree_class_carries_no_proof_words_of_another_tree_row(self):
        wording = " ".join(ft.required("tree_sliced") + [ft.frozen()["rows"][-1]["say"]])
        self.assertEqual(ft.check_class_wording("tree_sliced", wording), [])
        self.assertTrue(any("another class" in p for p in ft.check_class_wording("tree_sliced", wording + " " + ft.all_exact()["tree_plain"][0])))

    def test_the_sliced_tree_q_stays_unproved_in_the_producer(self):
        """The row is only as strong as the producer: while the label is off, the words above are the only ones a sliced tree's Q may carry."""
        import export_v2.sliced_v2 as sliced
        self.assertFalse(sliced.SLICED_TREE_Q_PROVED)

    def test_the_pack_gaps_are_exactly_the_recorded_ones(self):
        self.assertEqual(ft.pack_gaps(ft.LEGACY_TRUST.read_text()), self.KNOWN_PACK_GAPS)

    def test_wording_produced_for_each_existing_option_class_carries_its_rows(self):
        """The wording offered for a class: the pack's own words where the pack restates a row verbatim, the Table 13 string
        otherwise (the gap above). It must carry every string of its rows and none of another class's exclusive wording."""
        restated = ft.skill_restatements(ft.LEGACY_TRUST.read_text())
        exact = ft.all_exact()
        for name, keys in ft.CLASSES.items():
            offered = " ".join(restated[k] if restated.get(k) else " ".join(exact[k]) for k in keys)
            self.assertEqual(ft.check_class_wording(name, offered), [], name)
            self.assertEqual(ft.unsupported_claims(offered, strict=True), [], name)

    def test_wording_of_another_class_is_refused(self):
        exact = ft.all_exact()
        plain = " ".join(exact["any_t"] + exact["any_q"] + exact["tree_plain"])
        self.assertTrue(any("another class" in p for p in ft.check_class_wording("tree_with_parts",
                        " ".join(exact["any_t"] + exact["any_q"] + exact["tree_parts"]) + " " + plain)))
        self.assertTrue(any("another class" in p for p in ft.check_class_wording("pp_policy",
                        " ".join(exact["any_t"] + exact["any_q"] + exact["pp_checked"] + exact["full_run"]))))
        # a class whose wording contains another's as a substring is not refused for it (ptp carries the pp words)
        self.assertEqual(ft.check_class_wording("ptp_policy", " ".join(exact["any_t"] + exact["any_q"] + exact["ptp_checked"])), [])

    def test_no_pack_text_says_a_price_is_proved(self):
        for name in ("AGENT_RULES.md", "SKILL.md", "SUBMISSION_FORMAT.md", "README.md"):
            self.assertEqual(ft.unsupported_claims((ft.SKILL.parent / name).read_text()), [], name)


class UnsupportedClaims(unittest.TestCase):
    """The detector that backs 'priced is not proved', and what it must flag in the wording produced for a result."""

    BAD = ("Lean proves the T count of this policy.", "The T count is proved in Lean, not merely priced.", "Q is proved, no doubt about it.",
           "The T count\nis proved in Lean.", "The T count is provably correct.", "The qubit peak is Lean-checked.",
           "The peak is verified by Lean.", "The width is a theorem.", "The cost is guaranteed by the kernel.",
           "The T count is proved in Lean.", "Q is formally verified for this policy.", "The qubit peak is kernel-checked.",
           "The price has been proven.", "Rotation cost is machine-checked in Lean.", "T count: proof attached.",
           "The cost of the synthesis step is Lean-verified.", "A proof of the qubit count is on file.")
    GOOD = ("T counted in Python (Qualtran), not proved in Lean.", "Q is not proved.", "Nothing here is proved about the T count.",
            "The tree is signed, and the policy passed the check.")

    def test_strict_mode_flags_each_way_of_saying_a_price_is_proved(self):
        for sentence in self.BAD:
            self.assertTrue(ft.unsupported_claims(sentence, strict=True), sentence)

    def test_negated_and_table_13_wording_is_not_flagged(self):
        for sentence in self.GOOD:
            self.assertEqual(ft.unsupported_claims(sentence, strict=True), [], sentence)
        for row in ft.frozen()["rows"]:
            for exact in row["exact"]:
                self.assertEqual(ft.unsupported_claims(exact, strict=True), [], exact)

    def test_prose_mode_flags_a_price_tied_to_lean(self):
        self.assertTrue(ft.unsupported_claims("The T count is verified in Lean."))
        self.assertTrue(ft.unsupported_claims("The qubit count is proved in Lean."))


class StructuredTrust(unittest.TestCase):
    """`mapping.trust_of`, the trust every priced row carries: three keys, and `cost` is never `proved`."""

    @classmethod
    def setUpClass(cls):
        try:
            from export_v2 import mapping
        except Exception as e:      # pragma: no cover
            raise unittest.SkipTest(f"export_v2.mapping is not importable here: {e}")
        cls.mapping = mapping

    def test_trust_of_table(self):
        accepted, none = {"verdict": "accepted"}, None
        table = [({}, ("none", "none")), ({"stoMirror": accepted}, ("accepted", "none")),
                 ({"stoMirror": accepted, "forshorPolicy": {"verified": True}}, ("accepted", "verified")),
                 ({"stoMirror": accepted, "forshorPolicy": {"verified": False}}, ("accepted", "not-verified")),
                 ({"forshorPolicy": {"verified": True}}, ("none", "verified"))]
        for verification, (mirror, policy) in table:
            got = self.mapping.trust_of(verification)
            self.assertEqual(got, {"stoMirror": mirror, "forshorPolicy": policy, "cost": "python-not-proved-in-lean"})
            self.assertEqual(ft.check_trust_object(got), [])

    def test_baseline_rows_carry_only_allowed_trust(self):
        path = HERE / "freeing_data" / "price_baseline.json"
        if not path.exists():
            self.skipTest("no price baseline recorded yet")
        seen = set()
        for item in json.loads(path.read_text())["items"].values():
            for panel in item.get("panels", []):
                self.assertEqual(ft.check_trust_object(panel["trust"]), [], item)
                seen.add(json.dumps(panel["trust"], sort_keys=True))
        self.assertTrue(seen)

    def test_negative_control_on_trust_of(self):
        original = self.mapping.trust_of
        try:
            self.mapping.trust_of = lambda v: {**original(v), "cost": "proved-in-lean"}
            self.assertTrue(ft.check_trust_object(self.mapping.trust_of({})))
        finally:
            self.mapping.trust_of = original


class NegativeControls(unittest.TestCase):
    def test_every_mutant_makes_its_check_fail(self):
        names = []
        for name, check, args in ft.mutants():
            names.append(name)
            self.assertTrue(check(*args), f"the check did not fail on the mutant: {name}")
        self.assertGreaterEqual(len(names), 10)

    def test_unmutated_inputs_pass_the_same_checks(self):
        self.assertEqual(ft.check_document(ft.RULES.read_text()), [])
        self.assertEqual(ft.check_pack_restatements(ft.LEGACY_TRUST.read_text()), [])
        self.assertEqual(ft.unsupported_claims("T counted in Python (Qualtran), not proved in Lean."), [])
        self.assertEqual(ft.check_trust_object({"stoMirror": "accepted", "forshorPolicy": "none", "cost": "python-not-proved-in-lean"}), [])


if __name__ == "__main__":
    unittest.main()

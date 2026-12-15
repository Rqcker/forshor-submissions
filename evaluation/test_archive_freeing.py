"""Replay oracle for the archive planner over the archived index (unittest, standard library only).

`scripts/ci/freeing_data/archive_index_snapshot.json` is the archive index (`leaderboard/policy-submissions.json`) as it stood
on `submission-results` (120 entries). For every entry this module computes

  * `entry_kind`, `entry_boards`, `entry_route` and whether `check_entry` accepts it, and
  * the DECISION `plan_readout_variant` takes when that same entry is submitted again on the index without itself: the
    primitive id it returns, or the exception class and message it raises,

and compares the result with `scripts/ci/freeing_data/archive_decisions_baseline.json`. Every later change to the archive
planner must leave all 120 outcomes unchanged.

    python evaluation/test_archive_freeing.py record     # rewrite the baseline from the current code
    python -m unittest evaluation.test_archive_freeing   # compare
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "scripts" / "ci" / "freeing_data"
SNAPSHOT = DATA / "archive_index_snapshot.json"
BASELINE = DATA / "archive_decisions_baseline.json"
sys.path.insert(0, str(HERE))
import archive_policy as ap  # noqa: E402

FAKE_HEAD = "f0" * 20
#: entry_kind axis -> the keyword of `plan_readout_variant` that carries it
KEYWORD = {"readout": "readout", "primitive": "primitive", "design": "design", "comparator": "comparator", "synthesis": "synthesis",
           "fullPrimitive": "full_primitive", "aqft": "aqft", "leaf": "leaf", "adder": "adder"}


def load_snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text())


def kind_keywords(entry: dict) -> dict:
    """The planner keywords an entry's own result kind names (axes the planner has no keyword for are not passed)."""
    kind = ap.entry_kind(entry)
    return {KEYWORD[axis]: copy.deepcopy(value) for axis, value in kind.items() if axis in KEYWORD}


def decision(index: dict, entry: dict):
    """What the planner does with `entry` submitted again, on the index without that entry."""
    others = {**index, "policies": [p for p in index["policies"] if p["policy_id"] != entry["policy_id"]]}
    try:
        result = ap.plan_readout_variant(others, digest=entry["digest"], login=entry["source"]["github_login"], head_sha=FAKE_HEAD,
                                         mode=entry["mode"], board=entry["board"], **kind_keywords(entry))
    except Exception as error:      # the decision is whatever the planner says, class and text included
        return {"raised": type(error).__name__, "message": str(error)}
    return {"returned": result}


def check_outcome(entry: dict):
    try:
        ap.check_entry(copy.deepcopy(entry))
    except Exception as error:
        return {"raised": type(error).__name__, "message": str(error)}
    return {"accepted": True}


def outcomes(index: dict | None = None) -> dict:
    index = load_snapshot() if index is None else index
    out = {}
    for entry in index["policies"]:
        out[entry["policy_id"]] = {"kind": ap.entry_kind(entry), "boards": ap.entry_boards(entry), "route": ap.entry_route(entry),
                                   "check_entry": check_outcome(entry), "decision": decision(index, entry)}
    return out


def record() -> dict:
    raw = SNAPSHOT.read_bytes()
    doc = {"schema": "freeing.archive-decisions/v1", "snapshotSha256": hashlib.sha256(raw).hexdigest(), "entries": len(load_snapshot()["policies"]),
           "fakeHead": FAKE_HEAD, "outcomes": outcomes()}
    BASELINE.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return doc


def differences(baseline: dict, fresh: dict) -> list:
    """The policy ids (and fields) whose fresh outcome is not the frozen one; an id missing on either side is a difference."""
    problems = []
    for pid in sorted(set(baseline) | set(fresh)):
        a, b = baseline.get(pid), fresh.get(pid)
        if a is None or b is None:
            problems.append((pid, "missing in " + ("baseline" if a is None else "fresh")))
            continue
        for field in sorted(set(a) | set(b)):
            if a.get(field) != b.get(field):
                problems.append((pid, field))
    return problems


class ArchiveReplayOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = json.loads(BASELINE.read_text())
        cls.fresh = outcomes()

    def test_the_snapshot_is_the_one_the_baseline_was_recorded_on(self):
        self.assertEqual(hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest(), self.baseline["snapshotSha256"])
        self.assertEqual(len(load_snapshot()["policies"]), self.baseline["entries"])
        self.assertEqual(self.baseline["entries"], 120)

    def test_all_120_outcomes_are_the_frozen_ones(self):
        self.assertEqual(len(self.fresh), 120)
        self.assertEqual(differences(self.baseline["outcomes"], self.fresh), [])
        self.assertEqual(self.fresh, self.baseline["outcomes"])

    def test_every_stored_entry_passes_check_entry(self):
        self.assertEqual([pid for pid, o in self.fresh.items() if o["check_entry"] != {"accepted": True}], [])

    def test_the_baseline_covers_every_decision_class(self):
        # the oracle is only useful if it sees returns and refusals alike
        kinds = {("returned" if "returned" in o["decision"] else o["decision"]["raised"]) for o in self.baseline["outcomes"].values()}
        self.assertIn("returned", kinds)
        self.assertTrue(kinds - {"returned"}, kinds)

    def test_a_tampered_baseline_value_is_seen(self):
        for field, tamper in (("decision", lambda o: o.__setitem__("decision", {"returned": "x" * 40})),
                              ("kind", lambda o: o["kind"].__setitem__("readout", "tampered")),
                              ("boards", lambda o: o.__setitem__("boards", ["tampered"])),
                              ("route", lambda o: o.__setitem__("route", "tampered")),
                              ("check_entry", lambda o: o.__setitem__("check_entry", {"raised": "X", "message": "m"}))):
            tampered = copy.deepcopy(self.baseline["outcomes"])
            tamper(tampered[next(iter(tampered))])
            self.assertEqual(differences(tampered, self.fresh), [(next(iter(tampered)), field)])
        removed = copy.deepcopy(self.baseline["outcomes"])
        del removed[next(iter(removed))]
        self.assertEqual(len(differences(removed, self.fresh)), 1)


# ---------------------------------------------------------------------------------------------------------------------
# The freed archive shapes: round trips through `write_policy` into a temporary checkout, and exact refusals.

SOURCE = "namespace PolicySubmission\n-- the file\n"
DIGEST = "d" * 16
HEADS = [f"{n:02x}" * 20 for n in (0xa1, 0xa2, 0xa3, 0xa4, 0xa5)]
LEAF_A = {"schema": ap.LEAF_SCHEMA, "form": "rotations", "method": "fallback"}
LEAF_B = {"schema": ap.LEAF_SCHEMA, "form": "rotations", "method": "mixed_fallback"}
COMPARATOR = {"comparator": ap.HYBRID_COMPARATOR, "readout": "coherent", "approx_ct": None, "scaled_route": "A", "design": None}
AQFT = {"schema": ap.AQFT_SCHEMA, "work": {"choice": "classic", "m": 3}}
SYNTHESIS = {site: "fallback" for site in ap.SYNTHESIS_SITES["reference"]}
PTP_ONLY_REFUSAL = ("a 'ptp' entry that declares a leaf, a sliced adder or a scratch negation carries no readout design, primitive, "
                    "QFT design, comparator, synthesis method, full-board primitive or aqft driver")


@contextlib.contextmanager
def pre_entry_rule():
    """Write as the archive did before an order-finding submission named a PhaseProduct-board entry (R:pp-input-*): the tests
    here are about the keys, boards and repeat rules of each axis, not about the entry rule, which
    `test_archive_pp_entry_freeing.py` covers with a real entry."""
    real = ap.order_finding_axes
    ap.order_finding_axes = lambda kind: []
    try:
        yield
    finally:
        ap.order_finding_axes = real


def verification(board="pp", created="2026-12-01T10:00:00Z"):
    return {"digest": DIGEST, "mode": {"pp": "PhaseProduct", "ptp": "PhaseTripleProduct"}[board], "board": board, "policy": {"bands": []},
            "createdAt": created, "envelope": {"record": {"verdict": "accepted"}}, "leanSource": SOURCE, "leanSha256": ap.sha256(SOURCE)}


class Checkout:
    """A temporary checkout holding an index, written only through `write_policy`."""

    def __init__(self, test: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        (self.path / ap.INDEX_PATH).parent.mkdir(parents=True)
        self.clock = 0

    def put(self, n: int, board="pp", login="tester", **kw):
        """Archive the n-th head (each one a minute after the last) and return what `write_policy` returned."""
        self.clock += 1
        v = verification(board, created=f"2026-12-01T10:{self.clock:02d}:00Z")
        with pre_entry_rule():
            return ap.write_policy(self.path, v, login=login, pull=n + 1, head_sha=HEADS[n], run_id="9", source=SOURCE, **kw)

    def entry(self, n: int) -> dict:
        return next(p for p in ap.read_index(self.path)["policies"] if p["policy_id"] == HEADS[n])

    def ids(self) -> list:
        return [p["policy_id"] for p in ap.read_index(self.path)["policies"]]

    def index_bytes(self) -> bytes:
        return (self.path / ap.INDEX_PATH).read_bytes()


class FrozenTables(unittest.TestCase):
    def test_the_three_frozen_tables_and_the_entry_kind_of_an_entry_without_new_keys_are_unchanged(self):
        self.assertEqual(ap.KIND_DEFAULT, {"readout": "coherent", "primitive": None, "design": None, "comparator": None, "synthesis": None,
                                           "fullPrimitive": None, "aqft": None, "leaf": None, "adder": None})
        self.assertEqual(ap.AXIS_BOARD, {"readout": "full", "design": "full", "primitive": "standalone", "comparator": "full", "synthesis": "full",
                                         "fullPrimitive": "both", "aqft": "full", "leaf": "both", "adder": "all"})
        self.assertEqual(ap.AXIS_BOARDS, {"full": ("full",), "standalone": ("standalone",), "both": ("full", "standalone"),
                                          "all": ("full", "standalone")})
        self.assertEqual(ap.entry_kind({}), ap.KIND_DEFAULT)
        self.assertEqual(ap.entry_kind({"adder": "sliced", "board": "pp"}), {**ap.KIND_DEFAULT, "adder": "sliced"})
        self.assertEqual(ap.entry_kind({"negation": "scratch"}), {**ap.KIND_DEFAULT, "negation": "scratch"})
        self.assertEqual(ap.AXIS_BOARD_EXT, {"negation": "all", "steps": "full", "overflow": "all"})      # freeing:steps, shave (the three tables above are untouched)
        self.assertEqual(ap.KIND_DEFAULT_EXT, {"negation": None, "steps": None, "overflow": None})
        self.assertEqual(ap.entry_kind({"steps": {"step2": {"backend": "catalytic", "max_error": "75e-5"}}}),
                         {**ap.KIND_DEFAULT, "steps": {"step2": {"backend": "catalytic", "max_error": "75e-5"}}})
        self.assertEqual(ap.axis_board("negation"), "all")
        self.assertEqual(ap.axis_board("leaf"), "both")


class PhaseTripleProductLeafAndAdder(unittest.TestCase):
    """I6 / F2 / D4: the leaf and the sliced adder on the `ptp` board."""

    def test_a_plain_entry_and_a_leaf_entry_of_one_policy_coexist_in_either_order(self):
        for order in ("plain-first", "leaf-first"):
            c = Checkout(self)
            plain, leaf = ({}, {"leaf": LEAF_A})
            first, second = (plain, leaf) if order == "plain-first" else (leaf, plain)
            self.assertTrue(c.put(0, "ptp", **first))
            self.assertTrue(c.put(1, "ptp", **second))
            self.assertEqual(c.ids(), HEADS[:2])
            leaf_entry = c.entry(0 if order == "leaf-first" else 1)
            plain_entry = c.entry(1 if order == "leaf-first" else 0)
            self.assertEqual(leaf_entry["boards"], ["ptp"])
            self.assertEqual(leaf_entry["leaf"], LEAF_A)
            self.assertEqual(ap.entry_kind(leaf_entry)["leaf"], LEAF_A)
            self.assertEqual(ap.entry_boards(plain_entry), ["ptp"])
            self.assertNotIn("leaf", plain_entry)

    def test_the_same_leaf_declaration_twice_is_a_repeat_and_two_declarations_coexist(self):
        c = Checkout(self)
        c.put(0, "ptp", leaf=LEAF_A)
        with self.assertRaises(ap.DuplicatePolicy):
            c.put(1, "ptp", leaf=LEAF_A)
        self.assertEqual(c.ids(), HEADS[:1])
        self.assertTrue(c.put(1, "ptp", leaf=LEAF_B))
        self.assertTrue(c.put(2, "ptp"))
        self.assertEqual(c.ids(), HEADS[:3])
        with self.assertRaises(ap.DuplicatePolicy):
            c.put(3, "ptp", leaf=LEAF_B)
        with self.assertRaises(ap.DuplicatePolicy):
            c.put(3, "ptp")

    def test_a_leaf_ceiling_in_other_units_is_the_same_declaration(self):
        c = Checkout(self)
        cma = {"schema": ap.LEAF_SCHEMA, "form": "cma", "max_error": "250e-6"}
        c.put(0, "ptp", leaf=cma)
        with self.assertRaises(ap.DuplicatePolicy):
            c.put(1, "ptp", leaf={**cma, "max_error": "25e-5"})

    def test_the_sliced_adder_on_ptp_coexists_with_a_plain_entry_and_repeats_are_refused(self):
        c = Checkout(self)
        self.assertTrue(c.put(0, "ptp"))
        self.assertTrue(c.put(1, "ptp", adder="sliced"))
        self.assertEqual(c.entry(1)["adder"], "sliced")
        self.assertEqual(c.entry(1)["boards"], ["ptp"])
        self.assertEqual(ap.entry_kind(c.entry(1))["adder"], "sliced")
        with self.assertRaises(ap.DuplicatePolicy):
            c.put(2, "ptp", adder="sliced")
        self.assertTrue(c.put(2, "ptp", adder="sliced", leaf=LEAF_A))      # a sliced row with a leaf is a result of its own
        self.assertEqual(c.ids(), HEADS[:3])
        d = Checkout(self)
        d.put(0, "ptp", adder="sliced")
        self.assertTrue(d.put(1, "ptp"))                                    # either order

    def test_another_participant_is_unaffected(self):
        c = Checkout(self)
        c.put(0, "ptp", leaf=LEAF_A)
        duplicates = []
        self.assertTrue(c.put(1, "ptp", login="other", leaf=LEAF_A, duplicates=duplicates))
        self.assertEqual([d["policyId"] for d in duplicates], [HEADS[0]])      # identified, not refused
        self.assertTrue(c.put(2, "ptp", login="other", adder="sliced"))
        self.assertEqual(c.ids(), HEADS[:3])

    def test_the_leaf_and_adder_refusals_on_other_boards_and_other_axes_have_their_exact_text(self):
        index = {"schema": ap.INDEX_SCHEMA, "policies": []}
        kw = dict(digest=DIGEST, login="tester", head_sha=HEADS[0], readout="coherent")
        with self.assertRaises(ap.ArchiveRefused) as raised:
            ap.plan_readout_variant(index, board="tree", leaf=LEAF_A, **kw)
        self.assertEqual(str(raised.exception), "R:leaf-ptp: a PhaseProduct leaf cannot be archived for the 'tree' board")
        with self.assertRaises(ap.ArchiveRefused) as raised:
            ap.plan_readout_variant(index, board="tree", adder="sliced", **kw)
        self.assertEqual(str(raised.exception), "a sliced-adder result is a PhaseProduct entry with no primitive, comparator, synthesis method "
                                                "or aqft driver (refused by R:sliced-*); it cannot be archived beside one")
        for extra in ({"comparator": COMPARATOR}, {"primitive": "catalyticB2"}, {"synthesis": SYNTHESIS}, {"aqft": AQFT}, {"design": {"data": {}}},
                      {"full_primitive": "catalyticB2"}):
            for option in ({"leaf": LEAF_A}, {"adder": "sliced"}, {"negation": "scratch"}):
                with self.assertRaises(ap.ArchiveRefused) as raised:
                    ap.plan_readout_variant(index, board="ptp", **option, **extra, **kw)
                self.assertEqual(str(raised.exception), PTP_ONLY_REFUSAL, (option, extra))
        with self.assertRaises(ap.ArchiveRefused) as raised:
            ap.plan_readout_variant(index, board="ptp", leaf=LEAF_A, **{**kw, "readout": "semiclassical"})
        self.assertEqual(str(raised.exception), PTP_ONLY_REFUSAL)

    def test_what_a_ptp_policy_never_archived_is_still_refused(self):
        c = Checkout(self)
        with self.assertRaisesRegex(ap.ArchiveRefused, "re-prices no board of a 'ptp' policy"):
            c.put(0, "ptp", comparator=COMPARATOR)
        with self.assertRaisesRegex(ap.ArchiveRefused, "re-prices no board of a 'ptp' policy"):
            c.put(0, "ptp", readout="semiclassical")
        self.assertEqual(c.ids(), [])

    def test_the_same_head_again_is_a_no_op_for_a_ptp_leaf_entry(self):
        c = Checkout(self)
        c.put(0, "ptp", leaf=LEAF_A)
        before = c.index_bytes()
        variant = {}
        self.assertFalse(ap.write_policy(c.path, verification("ptp", created="2026-12-01T10:01:00Z"), login="tester", pull=1, head_sha=HEADS[0],
                                         run_id="9", source=SOURCE, leaf=LEAF_A, variant=variant))
        self.assertEqual(variant["boards"], ["ptp"])
        self.assertEqual(c.index_bytes(), before)
        with self.assertRaisesRegex(ap.ArchiveRefused, "already archived as a different result"):
            c.put(0, "ptp")


class SlicedAdderBesideOtherAxes(unittest.TestCase):
    """D1 / D2 / D5: the sliced adder beside a comparator, an aqft driver, and a full-board or standalone primitive."""

    CASES = {"comparator": {"comparator": COMPARATOR}, "aqft": {"aqft": AQFT}, "full_primitive": {"full_primitive": "catalyticB2"},
             "primitive": {"primitive": "catalyticB2"}}

    def test_each_freed_pair_is_archived_with_both_keys_and_recorded(self):
        for name, extra in self.CASES.items():
            c = Checkout(self)
            self.assertTrue(c.put(0, "pp", adder="sliced", **extra), name)
            entry = c.entry(0)
            self.assertEqual(entry["adder"], "sliced")
            kind = ap.entry_kind(entry)
            self.assertEqual(kind["adder"], "sliced")
            axis = {"full_primitive": "fullPrimitive"}.get(name, name)
            self.assertEqual(kind[axis], next(iter(extra.values())), name)
            self.assertEqual(entry["boards"], ["pp", "full"], name)

    def test_the_duplicate_keying_reads_the_adder_style_first(self):
        for name, extra in self.CASES.items():
            c = Checkout(self)
            c.put(0, "pp", **extra)                                            # the legacy-priced row of the pair
            self.assertTrue(c.put(1, "pp", adder="sliced", **extra), name)     # a sliced row is not a repeat of it
            with self.assertRaises(ap.DuplicatePolicy, msg=name):              # but a second sliced row is
                c.put(2, "pp", adder="sliced", **extra)
            self.assertEqual(c.ids(), HEADS[:2])

    def test_a_sliced_row_is_planned_among_sliced_rows_only(self):
        c = Checkout(self)
        c.put(0, "pp", adder="sliced")
        # a plain-adder comparator row of one policy sits beside the sliced plain row: no board is shared with it
        self.assertTrue(c.put(1, "pp", comparator=COMPARATOR))
        self.assertEqual(c.entry(1)["boards"], ["pp", "full"])
        with self.assertRaisesRegex(ap.DuplicatePolicy, "full-board readout rule"):     # one full-board design per readout, within a style
            c.put(2, "pp", adder="sliced", aqft=AQFT)
        self.assertTrue(c.put(2, "pp", adder="sliced", aqft=AQFT, readout="semiclassical"))
        self.assertEqual(c.entry(2)["boards"], ["full"])                      # a variant of the sliced row: the full board only

    def test_sliced_with_a_synthesis_method_stays_refused_with_the_shortened_text(self):
        c = Checkout(self)
        with self.assertRaises(ap.ArchiveRefused) as raised:
            c.put(0, "pp", adder="sliced", synthesis=SYNTHESIS)
        self.assertEqual(str(raised.exception), "a sliced-adder result is a PhaseProduct entry with no synthesis method "
                                                "(refused by R:sliced-*); it cannot be archived beside one")
        self.assertEqual(c.ids(), [])
        index = {"schema": ap.INDEX_SCHEMA, "policies": []}
        with self.assertRaises(ap.ArchiveRefused) as raised:
            ap.plan_readout_variant(index, digest=DIGEST, login="t", head_sha=HEADS[0], readout="coherent", board="pp", adder="sliced",
                                    synthesis=SYNTHESIS, comparator=COMPARATOR)
        self.assertTrue(str(raised.exception).endswith("(refused by R:sliced-*); it cannot be archived beside one"))


class CoherentSynthesisExponentSite(unittest.TestCase):
    """G2: a coherent route's synthesis key names the `exponent` site only when the design does; both spellings are archived."""

    WITH = {**SYNTHESIS, "exponent": "direct"}

    def test_the_shape_accepts_each_route_with_and_without_the_exponent_site_and_nothing_else(self):
        for sites in ap.SYNTHESIS_SITES.values():
            plain = {s: "fallback" for s in sites}
            self.assertTrue(ap._synthesis_shape(plain))
            self.assertTrue(ap._synthesis_shape({**plain, "exponent": "mixed_fallback"}))
            self.assertFalse(ap._synthesis_shape({**plain, "exponent2": "fallback"}))
            self.assertFalse(ap._synthesis_shape({k: v for k, v in plain.items() if k != "rest"}))
            self.assertFalse(ap._synthesis_shape({**plain, "exponent": "bogus"}))
            self.assertFalse(ap._synthesis_shape({s: "ross_selinger" for s in (*sites, "exponent")}), "all Ross-Selinger is no result")

    def test_an_exponent_keyed_entry_round_trips_and_is_a_result_of_its_own(self):
        c = Checkout(self)
        self.assertTrue(c.put(0, "pp", synthesis=SYNTHESIS, readout="semiclassical"))
        self.assertTrue(c.put(1, "pp", synthesis=self.WITH, readout="coherent"))
        self.assertEqual(c.entry(1)["synthesis"], dict(sorted(self.WITH.items())))
        self.assertEqual(ap.entry_kind(c.entry(1))["synthesis"], dict(sorted(self.WITH.items())))
        self.assertEqual(c.entry(1)["tKind"], "expected")
        with self.assertRaises(ap.DuplicatePolicy):                    # the same resolved key twice is a repeat
            c.put(2, "pp", synthesis=self.WITH, readout="coherent")
        self.assertEqual(c.ids(), HEADS[:2])

    def test_a_malformed_exponent_key_is_refused_and_writes_nothing(self):
        c = Checkout(self)
        with self.assertRaisesRegex(ap.ArchiveRefused, "unknown synthesis design"):
            c.put(0, "pp", synthesis={**SYNTHESIS, "exponent": "not_a_method"})
        self.assertEqual(c.ids(), [])


class ScratchNegation(unittest.TestCase):
    """I1: the `negation` axis."""

    def test_the_key_is_recorded_only_when_set_and_read_back(self):
        c = Checkout(self)
        self.assertTrue(c.put(0, "pp"))
        legacy = c.index_bytes()
        d = Checkout(self)
        d.put(0, "pp", negation=None)
        self.assertEqual(d.index_bytes(), legacy)      # the explicit default writes what the omitted one writes
        e = Checkout(self)
        self.assertTrue(e.put(0, "pp", negation="scratch"))
        entry = e.entry(0)
        self.assertEqual(entry["negation"], "scratch")
        self.assertEqual(ap.entry_kind(entry)["negation"], "scratch")
        self.assertEqual(entry["boards"], ["pp"])      # freeing:audit-fix B2: a scratch negation is priced on the standalone board alone (R:negation-full)
        self.assertEqual(entry["readout"], "coherent")
        self.assertNotIn("negation", c.entry(0))
        self.assertEqual(ap.entry_kind(c.entry(0)), ap.KIND_DEFAULT)
        self.assertEqual(json.loads(e.index_bytes())["policies"][0]["negation"], "scratch")     # stored in the file, not only in memory

    def test_the_negation_style_is_part_of_what_a_repeat_is(self):
        c = Checkout(self)
        c.put(0, "pp")
        self.assertTrue(c.put(1, "pp", negation="scratch"))
        with self.assertRaises(ap.DuplicatePolicy):
            c.put(2, "pp", negation="scratch")
        with self.assertRaises(ap.DuplicatePolicy):
            c.put(2, "pp")
        d = Checkout(self)
        d.put(0, "pp", negation="scratch")
        self.assertTrue(d.put(1, "pp"))                                         # either order
        self.assertTrue(d.put(2, "pp", negation="scratch", adder="sliced"))
        self.assertTrue(d.put(3, "pp", negation="scratch", leaf=LEAF_A))
        with self.assertRaises(ap.DuplicatePolicy):
            d.put(4, "pp", negation="scratch", leaf=LEAF_A)
        self.assertEqual(d.ids(), HEADS[:4])

    def test_the_same_head_priced_with_another_negation_is_refused_as_a_different_result(self):
        c = Checkout(self)
        c.put(0, "pp", negation="scratch")
        with self.assertRaises(ap.ArchiveRefused) as raised:
            c.put(0, "pp")
        self.assertIn("already archived as a different result", str(raised.exception))
        self.assertIn("'negation': 'scratch'", str(raised.exception))
        self.assertFalse(c.put(0, "pp", negation="scratch"))

    def test_a_scratch_entry_occupies_the_boards_its_request_prices(self):
        # freeing:audit-fix B2: PhaseProduct -> the standalone board; PhaseTripleProduct -> its own; the default twin keeps every board it enters
        for board, want in (("pp", ["pp"]), ("ptp", ["ptp"])):
            c = Checkout(self)
            c.put(0, board, negation="scratch")
            self.assertEqual(c.entry(0)["boards"], want)
            self.assertEqual(ap.entry_boards(c.entry(0)), want)
        d = Checkout(self)
        d.put(0, "pp", negation=None)
        self.assertEqual(ap.entry_boards(d.entry(0)), ["pp", "full"])

    def test_the_negation_axis_prices_every_board(self):
        scratch = {**ap.KIND_DEFAULT, "negation": "scratch"}
        self.assertEqual(ap.variant_boards("pp", scratch, ap.KIND_DEFAULT), ["pp", "full"])
        self.assertEqual(ap.variant_boards("ptp", scratch, ap.KIND_DEFAULT), ["ptp"])
        self.assertEqual(ap.variant_boards("pp", scratch, scratch), [])
        self.assertEqual(ap.variant_boards("pp", scratch, ap.entry_kind({"negation": "scratch"})), [])

    def test_unknown_values_are_refused_by_the_planner_the_writer_and_check_entry(self):
        index = {"schema": ap.INDEX_SCHEMA, "policies": []}
        with self.assertRaises(ap.ArchiveRefused) as raised:
            ap.plan_readout_variant(index, digest=DIGEST, login="t", head_sha=HEADS[0], readout="coherent", negation="vector")
        self.assertEqual(str(raised.exception), "unknown negation style 'vector': the archive admits 'scratch' and records the default as no key at all")
        c = Checkout(self)
        with self.assertRaisesRegex(ap.ArchiveRefused, "unknown negation style 'vector'"):
            c.put(0, "pp", negation="vector")
        self.assertEqual(c.ids(), [])
        with self.assertRaises(ap.ArchiveRefused) as raised:
            ap.check_entry({"negation": "vector"})
        self.assertEqual(str(raised.exception), "unknown negation style 'vector': an entry records `negation` only as 'scratch', "
                                                "and the default as no key at all")
        self.assertEqual(ap.check_entry({"negation": "scratch"}), {"negation": "scratch"})

    def test_a_stored_entry_with_an_unknown_negation_is_unrecognized_to_the_planner(self):
        index = {"schema": ap.INDEX_SCHEMA, "policies": [{
            "policy_id": HEADS[0], "digest": DIGEST, "mode": "PhaseProduct", "board": "pp", "negation": "vector",
            "source": {"github_login": "tester", "pr_number": 1, "created_at": "2026-12-01T10:00:00Z"}}]}
        with self.assertRaisesRegex(ap.ArchiveRefused, "unrecognized circuit or boards in published archive entry"):
            ap.plan_readout_variant(index, digest=DIGEST, login="tester", head_sha=HEADS[1], readout="coherent", mode="PhaseProduct")

    def test_the_refusal_text_names_the_axis_only_when_it_is_set(self):
        self.assertNotIn("negation", ap._kind_text(ap.entry_kind({})))
        self.assertIn("'negation': 'scratch'", ap._kind_text(ap.entry_kind({"negation": "scratch"})))

    def test_archive_policy_passes_the_axis_to_the_writer(self):
        seen = {}
        def fake_write(*args, **kw):
            seen.update(kw)
            return False
        with mock.patch.object(ap, "_env", lambda token: {}), mock.patch.object(ap, "_git", lambda *a, **k: mock.Mock(stdout="tip\n")), \
                mock.patch.object(ap, "write_policy", fake_write):
            ap.archive_policy(Path("."), {}, login="t", pull=1, head_sha=HEADS[0], run_id="1", source=SOURCE, negation="scratch")
            self.assertEqual(seen["negation"], "scratch")
            seen.clear()
            ap.archive_policy(Path("."), {}, login="t", pull=1, head_sha=HEADS[0], run_id="1", source=SOURCE)
            self.assertNotIn("negation", seen)


class ComparatorSelectionIsStoredWhole(unittest.TestCase):
    """G-ARC: no key of a comparator selection is dropped on the way into the index."""

    STEP3 = {**COMPARATOR, "step3": "flag_carry"}

    def test_step3_is_stored_exactly_as_before(self):
        self.assertEqual(list(ap.COMPARATOR_OPTIONAL_KEYS), ["step3"])
        self.assertTrue(ap.COMPARATOR_OPTIONAL_KEYS["step3"]("flag_carry"))
        self.assertFalse(ap.COMPARATOR_OPTIONAL_KEYS["step3"]("other"))
        c = Checkout(self)
        c.put(0, "pp", comparator=dict(reversed(list(self.STEP3.items()))))        # the stored key order is the table's, not the caller's
        stored = c.entry(0)["comparator"]
        self.assertEqual(list(stored), list(ap.COMPARATOR_SELECTION_KEYS) + ["step3"])
        self.assertEqual(stored, self.STEP3)
        self.assertEqual(ap.entry_kind(c.entry(0))["comparator"], self.STEP3)
        plain = Checkout(self)
        plain.put(0, "pp", comparator=COMPARATOR)
        self.assertEqual(list(plain.entry(0)["comparator"]), list(ap.COMPARATOR_SELECTION_KEYS))

    def test_a_wrong_step3_value_and_an_unregistered_key_are_refused_by_the_shape_and_store_nothing(self):
        index = {"schema": ap.INDEX_SCHEMA, "policies": []}
        for selection in ({**COMPARATOR, "step3": "other"}, {**COMPARATOR, "extra": 1}, {**self.STEP3, "extra": 1}):
            with self.assertRaises(ap.ArchiveRefused) as raised:
                ap.plan_readout_variant(index, digest=DIGEST, login="t", head_sha=HEADS[0], readout="coherent", comparator=selection)
            self.assertEqual(str(raised.exception), "unknown comparator selection: expected the HRS-PP-hybrid selection that was priced "
                                                    "(['comparator', 'readout', 'approx_ct', 'scaled_route', 'design']), with this entry's readout")
            c = Checkout(self)
            with self.assertRaises(ap.ArchiveRefused):
                c.put(0, "pp", comparator=selection)
            self.assertEqual(c.ids(), [])

    def test_the_writer_refuses_an_unregistered_key_even_when_the_shape_check_is_bypassed(self):
        for selection, names in (({**COMPARATOR, "extra": 1}, "['extra']"), ({**self.STEP3, "zeta": 1, "alpha": 2}, "['alpha', 'zeta']")):
            c = Checkout(self)
            with mock.patch.object(ap, "_comparator_shape", lambda *a, **k: True):
                with self.assertRaises(ap.ArchiveRefused) as raised:
                    c.put(0, "pp", comparator=selection)
            self.assertEqual(str(raised.exception), f"unknown comparator selection key(s) {names}: the archive stores "
                                                    "['comparator', 'readout', 'approx_ct', 'scaled_route', 'design'] and the registered optional keys ['step3']")
            self.assertEqual(c.ids(), [])
            self.assertFalse((c.path / ap.DIR).exists(), "nothing was written")

    def test_a_registered_key_round_trips_into_the_entry_and_entry_kind(self):
        selection = {**COMPARATOR, "phase_steps": {"step1": "catalytic"}}
        with mock.patch.dict(ap.COMPARATOR_OPTIONAL_KEYS, {"phase_steps": lambda value: isinstance(value, dict) and bool(value)}):
            self.assertTrue(ap._comparator_shape(selection))
            self.assertFalse(ap._comparator_shape({**COMPARATOR, "phase_steps": {}}))
            c = Checkout(self)
            self.assertTrue(c.put(0, "pp", comparator={**selection, "step3": "flag_carry"}))
            stored = c.entry(0)["comparator"]
            self.assertEqual(list(stored), list(ap.COMPARATOR_SELECTION_KEYS) + ["step3", "phase_steps"])
            self.assertEqual(stored["phase_steps"], {"step1": "catalytic"})
            self.assertEqual(ap.entry_kind(c.entry(0))["comparator"], stored)
            self.assertEqual(json.loads(c.index_bytes())["policies"][0]["comparator"]["phase_steps"], {"step1": "catalytic"})
            # the stored entry is recognized by the planner while the key is registered, and a repeat is a repeat
            with self.assertRaises(ap.DuplicatePolicy):
                c.put(1, "pp", comparator={**selection, "step3": "flag_carry"})
            self.assertTrue(c.put(1, "pp", comparator={**COMPARATOR, "readout": "semiclassical"}, readout="semiclassical"))
        self.assertNotIn("phase_steps", ap.COMPARATOR_OPTIONAL_KEYS)
        self.assertFalse(ap._comparator_shape(selection))


if __name__ == "__main__":
    if sys.argv[1:] == ["record"]:
        print(f"recorded {record()['entries']} outcomes")
    else:
        unittest.main()

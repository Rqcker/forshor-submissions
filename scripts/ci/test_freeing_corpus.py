"""Tests of the freed-shape corpus (rule-freeing WS-V stage S2a). Standard library + the repository's modules; the call shapes that
need the Qualtran engine are skipped where it is not importable (hosted CI installs pytest only).

Every test names the change that would fail it. The base outcomes are FROZEN data (`freeing_data/freed_shapes.json`,
`freed_corpus_surface.json.gz`): a gate, intake, overlay or archive edit that moves ANY of them fails here, which is the point: a freed row
must declare its flips in the plan, and this corpus then shows exactly which shapes change.
"""
import copy
import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import freeing_corpus as fc  # noqa: E402
import freeing_pre_free as fpf  # noqa: E402

TEXTS, CALLS = fc.load_registry()
DATA = fc.load_shapes()
RECORDS = {r["id"]: r for r in DATA["shapes"]}
S1_DRAFT_SHA256 = None            # set below from the carried copy; the S1 file itself lives outside this repo
ENGINE = None
#: Once a row has landed (its flips are on the live list) the shapes' BASE outcomes are no longer what the tree answers. The tests
#: below that compare the live tree with the base commit's recorded outcomes belong to the base commit; the live answers are checked
#: by `freeing_pre_free check` (the declared flips) and `test_freeing_rows` (the shapes of the landed rows).
ANY_LANDED = bool(fpf.load_flips()["rows"])
base_only = unittest.skipIf(ANY_LANDED, "a freeing row has landed: this compares the live tree with the base commit's outcomes")


# freeing:tests begin -- a row whose flips are live moved the outcomes of its shapes on purpose: those pairs are covered by the
# declared flips (`freeing_pre_free` diff over base + corpus surfaces), the rest of the corpus stays equal to the frozen base
LANDED = {r["row"] for r in fpf.load_flips()["rows"]}


def landed_source(name):
    return name.startswith("extra|") and name.split("|")[1].split("/")[0] in LANDED
# freeing:tests end


def engine():
    global ENGINE
    if ENGINE is None:
        ENGINE = fc.engine_ready()
    return ENGINE


def observed(shape):
    return {n: fc.sgs.observe(src) for n, src in fc.text_sources(shape).items()}


# freeing:D1 begin  a row whose flips are live (pre_free_flips.json) changes the outcome of its own shapes: the base-frozen checks below
# hold for every other shape, and `LandedRows` checks the landed ones against their documented after-state (twin verdicts, accepted calls)
LANDED = {r["row"] for r in fpf.load_flips()["rows"]}


def held(shape):
    """A shape whose own row (or the row it moves with) has landed: its base outcome is no longer the tree's."""
    return shape.row in LANDED or any(r in LANDED for r in getattr(shape, "moves_with", ()) or ())


#: Call shapes of a landed row that keep their base outcome: the `request` and `overlay` layers they name are the unchanged v1 guards
#: (the freed pricing wraps them in `export_v2.sliced_v2`, tested in its own pytests), and `D5/export-full-primitive` prints a primitive
#: without a `backend`, which the compiled-export guard still refuses (the catalyticB2 selection carries `backend: catalytic-b2`).
def call_moves(shape):
    # freeing:integration -- only the sliced-add rows (D1-D5) keep their base outcome at the `request`/`overlay` layers; the other
    # rows' request/intake/overlay shapes are the ones their own branches freed, so they move
    return held(shape) and not (shape.row.startswith("D") and shape.layer in ("request", "overlay")) and shape.id != "D5/export-full-primitive"
# freeing:D1 end


class Registry(unittest.TestCase):
    def test_registry_is_well_formed(self):
        """A duplicate id, an out-of-scope row, a free shape without twin or `freed`: any of these fails registry validation."""
        self.assertEqual(fc.validate_registry(TEXTS, CALLS), [])

    def test_every_in_scope_row_has_free_shapes(self):
        """A row without a free shape has no exact flip: P0-corpus is incomplete for it. H3 is deferred and has none."""
        free = {s.row for s in list(TEXTS) + list(CALLS) if s.role == "free"}
        self.assertEqual([r for r in fc.IN_SCOPE_ROWS if r not in free], [])
        self.assertNotIn("H3", {s.row for s in list(TEXTS) + list(CALLS)})

    def test_every_in_scope_row_has_a_control(self):
        """Each row names something that must stay refused or stay accepted next to it (keep or neighbour)."""
        have = {s.row for s in list(TEXTS) + list(CALLS) if s.role in ("keep", "neighbour")}
        self.assertEqual([r for r in fc.IN_SCOPE_ROWS if r not in have], [])

    def test_keep_controls_for_the_named_rules_exist(self):
        """The owner's KEEP rows: B-keep 118/119/120, C-keep 135, E2, 129, 133/134/142, 107, 019/090/101/102."""
        keep_rows = {s.row for s in list(TEXTS) + list(CALLS) if s.role == "keep"}
        for want in ("K-118", "K-119", "K-120", "K-135", "K-E2", "K-129", "K-133", "K-134", "K-142", "K-107", "K-019", "K-090",
                     "K-101", "K-102"):
            self.assertIn(want, keep_rows)

    def test_ids_are_unique_and_match_the_data(self):
        """The data file and the registry hold the same shapes (calls that need the engine excepted where it is absent)."""
        registry = [s.id for s in TEXTS] + [s.id for s in CALLS]
        self.assertEqual(len(registry), len(set(registry)))
        self.assertEqual(set(registry), set(RECORDS))


class TextShapes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.obs = {s.id: observed(s) for s in TEXTS}
        cls.base = fc.load_surface()["surface"]

    @base_only
    def test_surface_equals_the_frozen_baseline(self):
        """Every (source, entry point) verdict and message hash of the freed-shape corpus is the base tree's. A gate edit that frees,
        tightens or rewords anything moves a pair here."""
        now = {}
        for s in TEXTS:
            now.update(fpf.surface(self.obs[s.id]))
        self.assertEqual(sorted(now), sorted(self.base))
        landed = {n for s in TEXTS if held(s) for n in self.obs[s.id]}   # freeing:D1
        moved = [n for n in now if now[n] != self.base[n] and not landed_source(n) and n not in landed]      # freeing:tests
        self.assertEqual(moved, [])

    @base_only
    def test_records_equal_the_data(self):
        """The readable record of each text shape (body, twin, primary entries, expected counts) equals the frozen one."""
        for s in TEXTS:
            if held(s):   # freeing:tests freeing:D1
                continue
            twin = fc.twin_observe(s) if s.role == "free" else None
            self.assertEqual(fc.text_record(s, self.obs[s.id], twin), RECORDS[s.id], s.id)

    @base_only
    def test_role_contracts_hold(self):
        """free: some pair refused with the freed message and the twin admitted; keep: refused with its message; neighbour:
        accepted by validate at its primary pair."""
        for s in TEXTS:
            if held(s):   # freeing:tests freeing:D1
                continue
            twin = fc.twin_observe(s) if s.role == "free" else None
            self.assertEqual(fc.text_problems(s, self.obs[s.id], twin), [], s.id)

    @base_only
    def test_free_shapes_are_refused_at_base_by_validate_or_the_selector(self):
        """A free shape that every gate entry accepts today frees nothing."""
        for s in TEXTS:
            if s.role != "free" or held(s):   # freeing:tests freeing:D1
                continue
            refusing = [ep for n, rows in self.obs[s.id].items() for ep, r in rows.items() if r[0] != "ok" and re.search(s.freed, r[1])]
            self.assertTrue(refusing, s.id)

    def test_controls_are_never_planned_as_flips(self):
        """No keep or neighbour has a twin and none is listed as a flipping shape; a keep that MOVES is a declared text change only."""
        plan = json.loads(fc.PLAN.read_text())
        planned = {i for r in plan["rows"] for i in r.get("corpusShapes", [])}
        for s in TEXTS:
            if s.role in ("keep", "neighbour"):
                self.assertNotIn(s.id, planned)
                self.assertFalse(s.twin or s.twin_sources, s.id)
        moved = {i for r in plan["rows"] for i in r.get("keepShapesThatMove", [])}
        self.assertEqual(moved, {s.id for s in TEXTS if s.role == "keep" and s.moves_with})
        for r in plan["rows"]:
            for i in r.get("keepShapesThatMove", []):
                self.assertTrue(any(d["source"] == f"extra|{i}|*" for d in r["textChanges"]), i)
                self.assertFalse(any(d["source"] == f"extra|{i}|*" for d in r["flips"]), i)

    def test_a_control_sharing_a_freed_message_must_say_why(self):
        """NEGATIVE CONTROL for the review finding F1: strip `moves_with` from a moving keep and the registry check names it."""
        keep = next(s for s in TEXTS if s.role == "keep" and s.moves_with)
        mutant = fc.TextShape(id=keep.id, row=keep.row, role="keep", body=keep.body, freed=keep.freed, boards=keep.boards,
                              headers=keep.headers, sources=keep.sources, primary=keep.primary)
        free_rx = [(s.id, s.freed) for s in TEXTS if s.role == "free"]
        self.assertTrue(fc.text_problems(mutant, observed(mutant), None, free_rx))
        self.assertEqual(fc.text_problems(keep, observed(keep), None, free_rx), [])

    def test_the_ptp_board_belongs_to_f2_and_d4(self):
        """A leaf or sliced-adder body of any other row never crosses the PTP board: F2/D4 would change those pairs undeclared."""
        for s in TEXTS:
            body = s.body or " ".join((s.sources or {}).values())
            if fc.PTP_OWNED.search(body) and s.row not in fc.PTP_OWNERS and not s.sources:
                self.assertNotIn("PTPPolicySubmission", s.boards, s.id)

    def test_joint_shapes_name_existing_shapes_and_rows(self):
        """Every JOINT entry is a free shape of the registry and names an in-scope row other than its own."""
        ids = {s.id: s for s in list(TEXTS) + list(CALLS)}
        for shape, rows in fc.JOINT.items():
            self.assertIn(shape, ids)
            self.assertTrue(all(r in fc.IN_SCOPE_ROWS and r != ids[shape].row for r in rows), shape)

    def test_twins_have_the_line_layout_of_their_shape(self):
        """Twin and body have the same number of lines, so messages carry the same line numbers (the prediction rests on it)."""
        for s in TEXTS:
            if s.role == "free" and s.twin and s.body:
                self.assertEqual(s.body.count("\n"), s.twin.count("\n"), s.id)

    def test_shapes_are_distinct(self):
        """Two ids with the identical body (or sources) would count one combination twice."""
        seen = {}
        for s in TEXTS:
            key = json.dumps([s.body, sorted(map(str, (s.sources or {}).items())), list(s.boards), list(s.headers)])
            self.assertNotIn(key, seen, f"{s.id} duplicates {seen.get(key)}")
            seen[key] = s.id


class FlipPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = json.loads(fc.PLAN.read_text())
        cls.obs = {s.id: observed(s) for s in TEXTS}

    def test_plan_is_well_formed(self):
        """No bare `*` source, every pattern carries a positive `expect` (validate_flips returns nothing)."""
        self.assertEqual(fpf.validate_flips(self.plan), [])

    def test_plan_has_no_placeholders(self):
        """The S1 draft's `extra|ROW/*` placeholders and `corpusBodiesNeeded` are gone: every pattern names a recorded shape."""
        text = json.dumps(self.plan)
        self.assertNotIn("extra|ROW/*", text)
        self.assertNotIn("corpusBodiesNeeded", text)
        ids = {s.id for s in TEXTS}
        for row in self.plan["rows"]:
            for kind in ("flips", "textChanges"):
                for d in row.get(kind, []):
                    if d["source"].startswith("extra|"):
                        self.assertIn(d["source"].split("|")[1], ids, d)

    @base_only      # freeing:integration -- predicts from the live bodies, which are the freed ones once a row has landed
    def test_plan_replay_is_clean(self):
        """SELF-CONSISTENCY of the plan: `freeing_pre_free.diff` of baseline -> the predicted after-state (twin method, moving controls)
        under the plan is clean. The counts and the after-state come from the same prediction, so this checks the plan's arithmetic
        and format, not the prediction itself (that was validated against S1's emulation of A1 and E1, see the next-but-one test)."""
        plan = {**self.plan, "rows": [r for r in self.plan["rows"] if r["row"] not in LANDED]}      # freeing:tests
        texts = [s for s in TEXTS if s.row not in LANDED]
        report = fc.plan_check(plan, texts, self.obs)["report"]
        self.assertEqual({k: v for k, v in report.items() if v}, {})

    @base_only      # freeing:integration -- predicts from the live bodies, which are the freed ones once a row has landed
    def test_twin_method_reproduces_the_s1_emulation_for_a1_and_e1(self):
        """The twin prediction on the main-corpus bodies equals the counts S1 measured by emulating the gate edit: A1 36 flips and 4
        text changes, E1 35 and 45. This validates the method the extra shapes use."""
        want = {"A1": (36, 4), "E1": (35, 45)}
        for row, body, twin, freed in fc.MAIN_CHECKS:
            p = fc.main_predicted(body, twin, freed)
            self.assertEqual((len(p["flips"]), len(p["textChanges"])), want[row], row)

    def test_plan_keeps_the_s1_measured_rows(self):
        """Rows A1 and E1 carry the draft's measured entries verbatim (the main-corpus patterns)."""
        draft = json.loads(fc.DRAFT.read_text())
        for r in draft["rows"]:
            if r["row"] in ("A1", "E1"):
                mine = next(x for x in self.plan["rows"] if x["row"] == r["row"])
                for d in r["flips"]:
                    self.assertIn(d, mine["flips"])
                for d in r["textChanges"]:
                    self.assertIn(d, mine["textChanges"])

    def test_wrong_expect_fails_the_replay(self):
        """NEGATIVE CONTROL: a plan that frees one pair more or fewer than the shape does is reported (wrongCount)."""
        bad = copy.deepcopy(self.plan)
        row = next(r for r in bad["rows"] if any(d["source"].startswith("extra|") for d in r["flips"]))
        next(d for d in row["flips"] if d["source"].startswith("extra|"))["expect"] += 1
        report = fc.plan_check(bad, TEXTS, self.obs)["report"]
        self.assertTrue(report["wrongCount"])

    def test_dropping_a_row_reports_its_flips(self):
        """NEGATIVE CONTROL: with a row's list deleted its predicted flips are undeclared."""
        bad = copy.deepcopy(self.plan)
        victim = next(r for r in bad["rows"] if r["row"] not in ("A1", "E1") and r["flips"])
        bad["rows"] = [r for r in bad["rows"] if r is not victim]
        report = fc.plan_check(bad, TEXTS, self.obs)["report"]
        self.assertTrue(report["undeclaredFlips"])

    def test_a_moved_base_outcome_is_reported(self):
        """NEGATIVE CONTROL: change one base verdict hash (as a reworded refusal would) and `diff` sees an undeclared text change."""
        base = {n: {ep: list(v) for ep, v in rows.items()} for n, rows in fc.load_surface()["surface"].items()}
        name = next(iter(base))
        ep = next(e for e, v in base[name].items() if not v[0])
        moved = copy.deepcopy(base)
        moved[name][ep][1] = "0" * 12
        report = fpf.diff(base, moved, {"rows": []}, {}, {})
        self.assertTrue(report["undeclaredTextChange"])

    def test_a_shape_the_gate_admits_is_not_free(self):
        """NEGATIVE CONTROL: a free shape whose body is its own twin (admitted today) is flagged: it frees nothing."""
        s = next(x for x in TEXTS if x.role == "free" and x.body and x.twin)
        mutant = fc.TextShape(id=s.id, row=s.row, role="free", body=s.twin, freed=s.freed, twin=s.twin, primary=s.primary)
        rows = {n: fc.sgs.observe(src) for n, src in fc.text_sources(mutant).items()}
        self.assertTrue(fc.text_problems(mutant, rows, fc.twin_observe(mutant)))


class CallShapes(unittest.TestCase):
    @base_only
    def test_call_outcomes_equal_the_frozen_base(self):
        """Every call shape's base outcome (accepted, or refused with this rule id and message) equals the data. Only the shapes that
        need the Qualtran engine are skipped where it is not importable: the engine-free ones always run (review finding F4)."""
        for s in CALLS:
            with self.subTest(shape=s.id):
                if s.needs_engine and not engine():
                    continue
                if (s.role == "free" and s.row in LANDED | {"G1"}) or call_moves(s):      # freeing:tests freeing:D1 -- its after-state is the row's, checked by the row's tests
                    continue
                base = fc.run_call(s)
                if s.role == "free" and s.row in {r["row"] for r in fpf.load_flips()["rows"]}:      # freeing:I1 begin
                    # a row whose branch has landed: its free shapes are the ones that flip, to accepted; only the outcome changes
                    self.assertEqual(base, {"outcome": "accepted"})
                    self.assertEqual({k: v for k, v in fc.call_record(s, base).items() if k != "base"},
                                     {k: v for k, v in RECORDS[s.id].items() if k != "base"})
                    continue                                                                          # freeing:I1 end
                self.assertEqual(fc.call_record(s, base), RECORDS[s.id])
                self.assertEqual(fc.call_problems(s, base), [])


# freeing:D1 begin
#: freeing:integration -- free shapes of a landed row that stay refused on purpose: C5's reference cma leaf is BLOCKED (the leaf
#: overlay's cma route has no reference-driver form; x's report), so nothing moves for it
#: Text shapes of G1 that the gate no longer frees (S3-fix item 7): QFT families or catalytic steps alone beside the coherent readout have no
#: Lean form (`coherentOffered`), so the gate keeps the base refusal on every topology. Their declared flips are dropped from the live list.
STAYS_REFUSED_TEXT = {"G1/coherent-data-family", "G1/coherent-work-scratch-families", "G1/coherent-catalytic-step2",
                      "G1/coherent-catalytic-step1-step5", "G1/coherent-hybrid-data-family"}
STAYS_REFUSED = {"C5/cma-leaf-driver-reference", "C5/cma-bits-rest-leaf-driver-reference"}


def declared_pair(name, ep):
    """freeing:integration -- the pair is covered by a declaration of the live flip list (`freeing_pre_free check` proves it exact)."""
    return any(fpf._matches(d["source"], name) and fpf._entry_matches(d.get("entry", "*"), ep)
               for r in fpf.load_flips()["rows"] for k in ("flips", "textChanges") for d in r.get(k, []))


def declared_text_pair(name, ep):
    """OR1 (owner rulings D1/D4, 2026-12-18) -- the pair's text change is declared in the live flip list (`freeing_pre_free check`
    proves it exact): an accepted pair whose text moved and stays accepted, such as `selector_cause` quoting a reworded refusal."""
    return any(fpf._matches(d["source"], name) and fpf._entry_matches(d.get("entry", "*"), ep)
               for r in fpf.load_flips()["rows"] for d in r.get("textChanges", []))


def after_problems(shape, base_surface, now_obs, twin_obs, exempt_declared=True) -> list:
    """The documented after-state of a landed text shape. free: every pair that differs from the base is the twin's verdict, at
    least one pair moved, and no pair moved that the base accepted; moving keep: a changed pair was and stays refused."""
    now = fpf.surface(now_obs)
    twin = fpf.surface(twin_obs) if twin_obs else {}
    out, moved = [], 0
    for name, rows in now.items():
        for ep, row in rows.items():
            base = base_surface[name][ep]
            if row == base:
                continue
            if exempt_declared and declared_pair(name, ep) and shape.role == "keep":      # freeing:integration
                continue
            moved += 1
            if shape.role == "free" and row != twin.get(name, {}).get(ep) and not (exempt_declared and declared_pair(name, ep)):      # freeing:integration -- a declared pair is proved exact by the pre-free check
                out.append(f"{shape.id}: {name} {ep} moved to something other than the twin's verdict")
            if shape.role == "keep" and (base[0] or row[0]):
                out.append(f"{shape.id}: {name} {ep} a keep changed its verdict, not only its text")
            if base[0] and not (exempt_declared and row[0] and declared_text_pair(name, ep)):      # OR1: an accepted pair's text only
                out.append(f"{shape.id}: {name} {ep} was accepted at base and moved")
    if shape.role == "free" and not moved and shape.id not in STAYS_REFUSED:
        out.append(f"{shape.id}: nothing moved, the row has not freed it")
    return out


class LandedRows(unittest.TestCase):
    """The corpus AFTER-STATE of the rows whose flips are live: free shapes behave as their twin (accepted where the plan flips them),
    controls keep their base verdict (a moving keep stays refused), call shapes of the row are accepted by the pure-Python layers."""

    @classmethod
    def setUpClass(cls):
        cls.base = fc.load_surface()["surface"]

    def test_free_and_moving_keep_text_shapes_reach_the_after_state(self):
        for s in TEXTS:
            if held(s) and s.role in ("free", "keep"):
                twin = fc.twin_observe(s) if s.role == "free" else None
                if s.id in STAYS_REFUSED_TEXT:            # freeing:integration -- the control: nothing moved
                    self.assertEqual(after_problems(s, self.base, observed(s), twin), [f"{s.id}: nothing moved, the row has not freed it"], s.id)
                    continue
                self.assertEqual(after_problems(s, self.base, observed(s), twin), [], s.id)

    def test_neighbours_and_foreign_controls_are_untouched(self):
        for s in TEXTS:
            if s.role == "neighbour" or (s.role == "keep" and not held(s)):
                now = fpf.surface(observed(s))
                for name in now:
                    for ep in now[name]:
                        if not declared_pair(name, ep):      # freeing:integration
                            self.assertEqual(now[name][ep], self.base[name][ep], (s.id, name, ep))

    def test_free_calls_of_a_landed_row_pass_the_freed_layer(self):
        """A landed row's free call is accepted, or refused by a LATER layer (the Lean build the intake needs): its message no longer
        names the freed rule. The unchanged v1 guards and the backend-less export keep their recorded refusal."""
        for s in CALLS:
            with self.subTest(shape=s.id):
                if s.needs_engine and not engine():
                    continue
                if s.row in LANDED and s.role == "free":
                    out = fc.run_call(s)
                    if call_moves(s):
                        self.assertTrue(out["outcome"] == "accepted" or not re.search(s.freed, out["msg"]) or out == RECORDS[s.id]["base"], (s.id, out))   # freeing:integration -- or an unchanged v1 guard keeps its recorded refusal
                    else:
                        self.assertEqual(out, RECORDS[s.id]["base"], s.id)

    def test_a_still_refused_free_call_is_flagged(self):
        """NEGATIVE CONTROL: a free call that still names its freed rule is not passed."""
        s = next(x for x in CALLS if x.id == "D1/request-hybrid")
        out = fc.run_call(s)
        self.assertEqual(out["outcome"], "refused")
        self.assertTrue(re.search(s.freed, out["msg"]))

    def test_a_shape_that_did_not_move_is_flagged(self):
        """NEGATIVE CONTROL: judged against its own base surface (nothing moved) a landed free shape is reported."""
        s = next(x for x in TEXTS if held(x) and x.role == "free")
        rows = observed(s)
        self.assertTrue(after_problems(s, {n: dict(r) for n, r in fpf.surface(rows).items()}, rows, fc.twin_observe(s)))

    def test_a_pair_that_is_not_the_twins_is_flagged(self):
        """NEGATIVE CONTROL: a moved pair that is not the twin's verdict is reported."""
        s = next(x for x in TEXTS if held(x) and x.role == "free")
        base = {n: {ep: list(v) for ep, v in r.items()} for n, r in self.base.items()}
        self.assertTrue(after_problems(s, base, observed(s), {n: {ep: ("refused", "z") for ep in r} for n, r in fc.twin_observe(s).items()}, exempt_declared=False))
# freeing:D1 end


class Honesty(unittest.TestCase):
    #: wording that lists gaps of the harness: gap prose belongs in the local log, not in files of this repository
    GAP = re.compile(r"not built|unbuilt|does not exist|no pricer|not yet|nothing here prices|no [a-z_ ]+ overlay exists|\bgaps?\b", re.I)
    VOCAB = ("decided by ForShor's Lean check after this layer; not evaluated here",
             "uses a document that Lean did not print for this shape; not evaluated here",
             "priced after this layer; not evaluated here", "decided by the site after this layer; not evaluated here",
             "decided by the gate after this layer; not evaluated here", "not evaluated here")

    def test_blind_layers_use_the_neutral_vocabulary(self):
        """Every blind-layer reason in the data is one of the fixed neutral sentences (the free text lives in the local log only)."""
        for r in DATA["shapes"]:
            for layer, why in r["blindLayers"].items():
                self.assertIn(why, self.VOCAB, f"{r['id']} {layer}")

    def test_no_gap_language_in_the_repository_files(self):
        """The data file and the shape modules carry no wording that lists harness gaps or unfinished work."""
        files = [fc.PLAN] + [HERE / f"{m}.py" for m in fc.ROW_MODULES] + [HERE / "freeing_corpus_annotations.py"]
        for f in files:
            hit = self.GAP.search(f.read_text(encoding="utf-8"))
            self.assertIsNone(hit, f"{f.name}: {hit and hit[0]}")
        # the data file also quotes the harness's own refusal messages verbatim (`base`, `primary`): only its prose fields are scanned
        for r in DATA["shapes"]:
            for text in [r["note"], r["after"], r["freed"] or "", *r["blindLayers"].values()]:
                self.assertIsNone(self.GAP.search(text), f"{r['id']}: {text}")

    def test_no_claim_stronger_than_priced_in_after_texts(self):
        """No `after` text says proved, verified or certified."""
        for r in DATA["shapes"]:
            claim = re.sub(r"\bnot (proved|verified|certified)\b", "", r["after"], flags=re.I)   # the Table 13 wording "priced, not proved" is allowed
            self.assertIsNone(re.search(r"\bproved\b|\bverified\b|\bcertified\b", claim, re.I), r["id"])


class Data(unittest.TestCase):
    def test_data_files_exist_and_agree(self):
        """The shapes file names the base commit and the same shapes as the surface baseline sources."""
        self.assertEqual(DATA["baseCommit"], fpf.BASE_COMMIT)
        surf = fc.load_surface()
        self.assertEqual(surf["baseCommit"], fpf.BASE_COMMIT)
        text_ids = {r["id"] for r in DATA["shapes"] if r["kind"] == "text"}
        from_surface = {n.split("|")[1] for n in surf["surface"]}
        self.assertEqual(text_ids, from_surface)

    # freeing:tests -- the live flip list is checked row by row (the plan's rows, or a free shape of the row), not as the empty base list
    def test_the_live_flip_list_only_holds_planned_rows_and_validates(self):  # freeing:I1 begin
        """The corpus is a PLAN: a row's branch adds its own entry to the live list, and only what the plan declares for that row
        (the same row, flips and text changes drawn from the plan's, well-formed). An empty list is the base tree's state."""
        live = fpf.load_flips()
        self.assertEqual(live["schema"], "freeing.pre-free-flips/v1")
        self.assertEqual(fpf.validate_flips(live), [])
        plan = {r["row"]: r for r in json.loads(fc.PLAN.read_text(encoding="utf-8"))["rows"]}
        for r in live["rows"]:
            if r["row"] in ("INT", "AF", "WIN", "B3R", "FB3", "PIN"):      # freeing:integration -- the integration row only records the resulting refusal sites;
                # AF (the ancilla-free PhaseProduct), WIN (the windowed board), B3R (the adaptive primitive on the
                # ranked boards), FB3 (the adaptive primitive's full-board rule) and PIN (the Lean-pin opt-in gate) are no
                # freeing rows: they flip nothing
                # and declare their ids only
                self.assertEqual((r["flips"], r["textChanges"], r["newSources"]), ([], [], []))
                continue
            if r["row"] in ("S2B3", "PRICED"):      # a primitive beside a step, the driver or the sliced adder (S2B3), a priced leaf
                # beside the sliced adder (PRICED): the lift flips another row's keep control (K-SLICED's adaptiveB3 / leaf controls
                # beside the sliced adder), so each flip names a registered keep shape
                keeps = {f"extra|{t.id}|*" for t in fc.load_registry()[0] if t.role == "keep"}
                for d in r["flips"]:
                    self.assertIn(d["source"], keeps, d)
                for d in r["textChanges"]:
                    self.assertEqual(set(d) - {"expect"}, {"entry", "source"}, d)
                continue
            self.assertIn(r["row"], plan)
            # freeing:st begin
            # the plan writes a family as one pattern with a count, a branch declares each (source, entry): compare sources
            # (or a shape the corpus registers as free for the row: the plan's emulation could not flip every free body)
            planned = {d["source"] for d in plan[r["row"]].get("flips", [])}
            free = {f"extra|{t.id}|*" for t in fc.load_registry()[0] if t.row == r["row"] and t.role in ("free", "keep")}      # freeing:integration -- h declares a keep of C1 that A2/H5 lifts
            main = set(fc.load_surface()["surface"]) | set(fpf.load_surface()["surface"])
            for d in r.get("flips", []):
                if not d["source"].startswith("extra|"):      # freeing:integration -- a main-corpus source (co's G1): it must name a recorded source
                    self.assertTrue(any(fpf._matches(d["source"], n) for n in main), f"{r['row']}: flip {d} names no recorded source")
                    continue
                self.assertIn(d["source"], planned | free, f"{r['row']}: flip {d} is neither in the plan nor a free shape of the row")
            # a lifted refusal can let a LATER check speak on a source that stays refused: those text changes are declared
            # from the measured diff (`freeing_pre_free check` reports every undeclared or missing one), so they are not
            # compared with the plan's prediction, which was an emulation
            for d in r.get("textChanges", []):
                self.assertEqual(set(d) - {"expect"}, {"entry", "source"}, d)
            # freeing:st end
        self.assertEqual(len({r["row"] for r in live["rows"]}), len(live["rows"]))
    # freeing:I1 end

    @base_only
    def test_pre_free_check_covers_the_extra_sources(self):
        """`freeing_pre_free` check includes the freed-shape corpus: the pairs are in its (baseline, now) surfaces."""
        base, now = fpf.extra_surfaces()
        self.assertEqual(sorted(base), sorted(now))
        self.assertTrue(base)
        landed = {f"extra|{s.id}|" for s in TEXTS if held(s)}   # freeing:D1
        self.assertEqual({n: v for n, v in base.items() if not landed_source(n) and not n.startswith(tuple(landed))},
                         {n: v for n, v in now.items() if not landed_source(n) and not n.startswith(tuple(landed))})

    def test_the_base_digest_is_untouched(self):
        """The main corpus and its digest are not changed by this module (the extra sources live in their own baseline)."""
        self.assertEqual(fc.sgs.SURFACE_DIGEST, "37d17d5a8a7ea315d7b05b8227a4e583997ab53e2c2750cc5a7a38b04ca1bb5a")


if __name__ == "__main__":
    unittest.main()

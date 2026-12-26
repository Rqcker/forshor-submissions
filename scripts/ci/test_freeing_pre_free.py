"""PRE_FREE_DIGEST skeleton tests (rule-freeing WS-V S0): the gate surface, the refusal ids, the flip list, entry_kind
stability and the readout ledger probe, each with a negative control. The corpus-dependent checks read a
`submission-results` snapshot named by $FREEING_CORPUS (default: build/corpus next to this clone) and skip without one."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import freeing_pre_free as pf  # noqa: E402

CORPUS = Path(os.environ.get("FREEING_CORPUS", pf.ROOT.parent / "corpus" / "submission-results-b08fef7"))
ROWS = {"H3", "SP", "INT", "A1", "A2", "B1", "B2", "B3", "C1", "C2", "C3", "C4", "C5", "D1", "D2", "D3", "D4", "D5", "E1", "E3", "F2", "F3", "F4",
        "G1", "G2", "G3", "H2", "H4", "H5", "H6", "H7", "I1", "I3", "I6",
        "AF",   # AF: the ancilla-free PhaseProduct (no flip; its new ids only)
        "OR1",  # OR1: owner rulings D1/D4 (2026-12-18), the route refusal's wording (text changes only)
        "WIN",  # WIN: Track 2 WindowedSubmission local-only refusal IDs (no flip; new ids only)
        "B3R",  # B3R: adaptive-b3 ranks on the ranked boards (the opt-in rule stops refusing it; one new id)
        "FB3",  # FB3: adaptive-b3 priced on the full board by its own rule (one id retired, one new)
        "S2B3",  # S2B3: a primitive beside a catalytic step, the driver or the sliced adder (K-SLICED's adaptiveB3 control flips)
        "PRICED",  # PRICED: every circuit priced beside the driver, the hybrid's steps and the sliced adder (K-SLICED's leaf controls flip)
        "PIN"}  # PIN: the Lean-pin opt-in gate refuses what the verifier's pinned ForShor refuses (no flip; new ids and sites only)


class GateSurface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = pf.load_surface()
        cls.live = pf.surface()
        cls.flips = pf.load_flips()
        # freeing:D1 begin  rows declare flips on the freed-shape corpus sources too: judge them as the command line does
        cls.base_all = dict(cls.base["surface"])
        cls.now_all = dict(cls.live)
        _eb, _en = pf.extra_surfaces()
        cls.base_all.update(_eb)
        cls.now_all.update(_en)
        # freeing:D1 end
        # The synthetic controls below start from "the gate as the baseline froze it": every pair a row has declared as
        # freed is put back to its baseline value, so a control's flip is the only difference. The live surface itself is
        # judged against the declared list in `test_every_flip_of_the_current_gate_is_on_the_list`.
        cls.now = {n: {ep: (cls.base["surface"][n].get(ep, v) if n in cls.base["surface"] else v) for ep, v in rows.items()}
                   for n, rows in cls.live.items()}

    def test_baseline_is_the_frozen_pre_free_digest(self):
        self.assertEqual(self.base["preFreeDigest"], pf.sgs.SURFACE_DIGEST)
        if not any(r.get("flips") or r.get("textChanges") for r in self.flips["rows"]):   # a declared flip moves the live digest
            self.assertEqual(pf.sgs.digest(pf.sgs.ENTRY_POINTS), pf.sgs.SURFACE_DIGEST)
        self.assertEqual(self.base["entryPoints"], list(pf.sgs.ENTRY_POINTS))
        self.assertEqual(self.base["sources"], len(self.base["surface"]))

    def test_flip_list_is_well_formed(self):
        self.assertEqual(pf.validate_flips(self.flips), [])
        self.assertEqual(self.flips["schema"], "freeing.pre-free-flips/v1")
        for row in self.flips["rows"]:
            self.assertIn(row["row"], ROWS)
            self.assertLessEqual(set(row), {"row", "flips", "textChanges", "newSources", "newIds", "removedIds", "siteChanges", "note",
                                         "rule", "dependsOn", "callShapes", "corpusShapes", "conditionalShapes", "jointShapes",
                                         "siteChangesPlanned"})
            for f in row.get("flips", []) + row.get("textChanges", []):
                self.assertIn("source", f)
                self.assertTrue(f.get("entry", "*") in pf.sgs.ENTRY_POINTS or f.get("entry") == "*")

    def test_every_flip_of_the_current_gate_is_on_the_list(self):
        report = pf.diff(self.base_all, self.now_all, self.flips, self.base["refusalSites"], pf.refusal_sites())  # freeing:D1
        self.assertTrue(pf.clean(report), {k: v[:5] for k, v in report.items() if v})

    def test_refusal_ids_are_the_frozen_set(self):
        declared_new = {i for r in self.flips["rows"] for i in r.get("newIds", [])}
        declared_gone = {i for r in self.flips["rows"] for i in r.get("removedIds", [])}
        self.assertEqual(sorted(pf.refusal_ids()), sorted((set(self.base["refusalSites"]) | declared_new) - declared_gone))
        self.assertGreater(len(self.base["refusalSites"]), 100)

    def test_every_refusal_site_is_the_frozen_one(self):
        # freeing:D1 begin  a refusal id may move only as a row's `siteChanges` declares, exactly
        report = pf.diff(self.base_all, self.now_all, self.flips, self.base["refusalSites"], pf.refusal_sites())
        self.assertEqual(report["siteChanges"], [])
        # freeing:D1 end

    def test_the_scan_covers_the_gates_list_and_everything_on_disk(self):
        import agent_rules_check as arc
        files = set(pf.scan_files())
        self.assertLessEqual(set(arc.code_paths(pf.ROOT)), files)
        for must in ("scripts/ci/policy_source.py", "evaluation/intake_v2.py", "evaluation/export_v2/readout_overlay.py"):
            self.assertIn(must, files)

    # ------------------------------------------------------------------ negative controls (synthetic)
    def refused_source(self):
        name = next(n for n, rows in self.now.items() if not rows["check_full_run_selector"][0])
        return name, "check_full_run_selector"

    def flipped(self, name, ep, accepted=True, text="x"):
        now = copy.deepcopy(self.now)
        now[name][ep] = [accepted, text]
        return now

    def run_diff(self, now, rows=(), ids_now=None):
        flips = {"rows": list(rows)}
        return pf.diff(self.base["surface"], now, flips, self.base["refusalSites"], ids_now if ids_now is not None else self.base["refusalSites"])

    def test_undeclared_flip_is_caught(self):
        name, ep = self.refused_source()
        report = self.run_diff(self.flipped(name, ep))
        self.assertEqual(report["undeclaredFlips"], [f"{name} :: {ep}"])

    def test_declared_flip_passes_and_must_actually_happen(self):
        name, ep = self.refused_source()
        row = {"row": "A1", "flips": [{"source": name, "entry": ep}], "textChanges": []}
        self.assertTrue(pf.clean(self.run_diff(self.flipped(name, ep), [row])))
        report = self.run_diff(self.now, [row])
        self.assertEqual(len(report["declaredNotHappened"]), 1)
        self.assertFalse(pf.clean(report))

    def test_pattern_flip_covers_a_family_only_and_needs_its_count(self):
        name, ep = self.refused_source()
        family = name.rsplit("|", 1)[0] + "|*"
        row = {"row": "B1", "flips": [{"source": family, "entry": ep, "expect": 1}]}
        self.assertTrue(pf.clean(self.run_diff(self.flipped(name, ep), [row])))
        other = {"row": "B1", "flips": [{"source": "NoSuchBoard|*", "entry": ep, "expect": 1}]}
        self.assertFalse(pf.clean(self.run_diff(self.flipped(name, ep), [other])))
        # a wildcard without `expect` is malformed; with the wrong count it is a wrongCount
        bare = {"row": "B1", "flips": [{"source": family, "entry": ep}]}
        self.assertTrue(self.run_diff(self.flipped(name, ep), [bare])["malformedFlipList"])
        too_few = {"row": "B1", "flips": [{"source": family, "entry": ep, "expect": 2}]}
        self.assertTrue(self.run_diff(self.flipped(name, ep), [too_few])["wrongCount"])

    def test_a_wildcard_cannot_free_more_than_it_declared(self):
        """One row, `expect: 1`, but two refused sources of the family flip: the second is a wrongCount."""
        refused = [n for n, rows in self.now.items() if not rows["check_full_run_selector"][0]]
        family = refused[0].rsplit("|", 1)[0] + "|"
        same = [n for n in refused if n.startswith(family)]
        if len(same) < 2:
            self.skipTest("no family of two refused sources")
        now = copy.deepcopy(self.now)
        for n in same[:2]:
            now[n]["check_full_run_selector"] = [True, "x"]
        row = {"row": "B1", "flips": [{"source": family + "*", "entry": "check_full_run_selector", "expect": 1}]}
        self.assertTrue(self.run_diff(now, [row])["wrongCount"])

    def test_a_bare_star_source_is_malformed_and_frees_nothing(self):
        name, ep = self.refused_source()
        row = {"row": "A1", "flips": [{"source": "*", "entry": ep, "expect": 1}]}
        report = self.run_diff(self.flipped(name, ep), [row])
        self.assertTrue(report["malformedFlipList"])
        self.assertEqual(report["undeclaredFlips"], [f"{name} :: {ep}"])

    def test_an_id_spelled_in_a_new_place_is_a_site_change(self):
        some, files = next(iter(self.base["refusalSites"].items()))
        moved = dict(self.base["refusalSites"], **{some: dict(files, **{"evaluation/export_v2/hybrid_compose.py": 1})})
        self.assertEqual(len(self.run_diff(self.now, ids_now=moved)["siteChanges"]), 1)
        more = dict(self.base["refusalSites"], **{some: {f: n + 1 for f, n in files.items()}})
        self.assertEqual(len(self.run_diff(self.now, ids_now=more)["siteChanges"]), 1)
        row = {"row": "H2", "siteChanges": [{"id": some, "sites": moved[some]}]}
        self.assertTrue(pf.clean(self.run_diff(self.now, [row], ids_now=moved)))
        self.assertFalse(pf.clean(self.run_diff(self.now, [row])), "declared but the sites did not change")
        # the declaration is the exact resulting sites: a row cannot bless more than it names
        greedy = dict(moved, **{some: dict(moved[some], **{"evaluation/export_v2/other.py": 99})})
        self.assertTrue(self.run_diff(self.now, [row], ids_now=greedy)["siteChanges"])
        # a bare id is malformed
        self.assertTrue(pf.validate_flips({"rows": [{"row": "H2", "siteChanges": [some]}]}))

    def test_a_gate_row_that_loses_or_gains_an_entry_point_is_caught(self):
        name = next(iter(self.now))
        short = copy.deepcopy(self.now)
        del short[name]["check_comparator_selector"]
        self.assertEqual(self.run_diff(short)["removedEntryPoints"], [f"{name} :: check_comparator_selector"])
        empty = copy.deepcopy(self.now)
        empty[name] = {}
        self.assertTrue(self.run_diff(empty)["removedEntryPoints"])
        extra = copy.deepcopy(self.now)
        extra[name]["brand_new_entry"] = [True, "x"]
        self.assertTrue(self.run_diff(extra)["removedEntryPoints"])

    def test_expect_must_be_a_real_integer(self):
        row = {"row": "A1", "flips": [{"source": "Board|*", "entry": "validate", "expect": True}]}
        self.assertTrue(pf.validate_flips({"rows": [row]}))

    def test_freeing_modules_outside_the_tooling_are_scanned_and_tests_are_not(self):
        import tempfile
        import shutil
        tmp = Path(tempfile.mkdtemp(prefix="freeing-scan-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        for rel in pf.scan_files():
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_bytes((pf.ROOT / rel).read_bytes())
        (tmp / "scripts" / "ci").mkdir(parents=True, exist_ok=True)
        for rel, scanned in (("evaluation/export_v2/freeing_overlay.py", True), ("scripts/ci/freeing_mine.py", False),
                             ("evaluation/export_v2/test_x.py", False), ("evaluation/export_v2/pytests/x.py", False)):
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_text('need(False, "R:comparator-selector", "x")\n')
            self.assertEqual(rel in pf.scan_files(tmp), scanned, rel)

    def test_an_untracked_file_that_emits_an_id_is_seen(self):
        import tempfile
        import shutil
        tmp = Path(tempfile.mkdtemp(prefix="freeing-sites-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        for rel in pf.scan_files():
            dst = tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((pf.ROOT / rel).read_bytes())
        before = pf.refusal_sites(tmp)
        (tmp / "evaluation" / "export_v2" / "hybrid_compose.py").write_text('need(False, "R:comparator-selector", "x")\n')
        (tmp / "evaluation" / "export_v2" / "hybrid_compose.py").chmod(0o644)
        after = pf.refusal_sites(tmp)
        self.assertIn("evaluation/export_v2/hybrid_compose.py", after.get("comparator-selector", {}))
        self.assertNotEqual(before, after)

    def test_accept_to_refuse_is_never_allowed_even_if_declared(self):
        name = next(n for n, rows in self.now.items() if rows["validate"][0])
        row = {"row": "A1", "flips": [{"source": name, "entry": "validate"}]}
        report = self.run_diff(self.flipped(name, "validate", accepted=False), [row])
        self.assertEqual(report["acceptToRefuse"], [f"{name} :: validate"])

    def test_text_change_of_a_refusal_needs_its_own_declaration(self):
        name, ep = self.refused_source()
        changed = self.flipped(name, ep, accepted=False, text="reworded")
        self.assertEqual(self.run_diff(changed)["undeclaredTextChange"], [f"{name} :: {ep}"])
        row = {"row": "F3", "textChanges": [{"source": name, "entry": ep}]}
        self.assertTrue(pf.clean(self.run_diff(changed, [row])))

    def test_new_and_removed_sources_and_ids_are_caught(self):
        now = copy.deepcopy(self.now)
        now["Board|new|source"] = next(iter(now.values()))
        self.assertEqual(self.run_diff(now)["newSources"], ["Board|new|source"])
        self.assertTrue(pf.clean(self.run_diff(now, [{"row": "H2", "newSources": ["Board|new|*"]}])))
        gone = {k: v for k, v in self.now.items() if k != next(iter(self.now))}
        self.assertEqual(len(self.run_diff(gone)["removedSources"]), 1)
        ids = dict(self.base["refusalSites"], **{"brand-new-id": {"x.py": 1}})
        self.assertEqual(self.run_diff(self.now, ids_now=ids)["newIds"], ["brand-new-id"])
        self.assertTrue(pf.clean(self.run_diff(self.now, [{"row": "I1", "newIds": ["brand-new-id"]}], ids_now=ids)))
        some = next(iter(self.base["refusalSites"]))
        fewer = {k: v for k, v in self.base["refusalSites"].items() if k != some}
        self.assertEqual(self.run_diff(self.now, ids_now=fewer)["removedIds"], [some])
        self.assertTrue(pf.clean(self.run_diff(self.now, [{"row": "A2", "removedIds": [some]}], ids_now=fewer)))

    # ------------------------------------------------------------------ negative control (the real gate, mutated)
    def test_freeing_a_rule_in_the_real_gate_is_detected(self):
        """Replace the comparator selector's gate by an accept-everything stub: the surface moves and the guard says where."""
        with mock.patch.object(pf.sgs.ps, "check_comparator_selector", lambda text: None):
            report = pf.diff(self.base["surface"], pf.surface(), {"rows": []}, self.base["refusalSites"], self.base["refusalSites"])
        self.assertTrue(report["undeclaredFlips"], "a freed refusal went unnoticed")
        self.assertTrue(any("check_comparator_selector" in item for item in report["undeclaredFlips"]))


class RecordGuard(unittest.TestCase):
    def test_a_re_record_is_refused_when_a_guarded_path_differs_from_the_base(self):
        """On a throwaway git repository (the real tree is never touched)."""
        import shutil
        import subprocess
        import tempfile
        import freeing_freeze as ff
        tmp = Path(tempfile.mkdtemp(prefix="freeing-guard-"))
        self.addCleanup(shutil.rmtree, tmp, True)

        def git(*args):
            return subprocess.run(["git", "-C", str(tmp), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                                  capture_output=True, text=True).stdout.strip()
        try:
            git("init", "-q")
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git is not available")
        (tmp / "g").mkdir()
        (tmp / "g" / "a.py").write_text("x = 1\n")
        git("add", ".")
        git("commit", "-q", "-m", "base")
        base = git("rev-parse", "HEAD")
        ff.require_base(["g"], root=tmp, base=base)
        (tmp / "g" / "a.py").write_text("x = 2\n")
        with self.assertRaises(SystemExit):
            ff.require_base(["g"], root=tmp, base=base)
        (tmp / "g" / "a.py").write_text("x = 1\n")
        (tmp / "g" / "new.py").write_text("")
        with self.assertRaises(SystemExit):
            ff.require_base(["g"], root=tmp, base=base)

    def test_the_guard_covers_the_gate_and_the_overlays(self):
        for must in ("scripts/ci/policy_source.py", "evaluation/intake_v2.py", "evaluation/export_v2"):
            self.assertIn(must, pf.RECORD_GUARD)


class MainCheck(unittest.TestCase):
    def test_main_check_is_clean_and_includes_entry_kind_and_ledger(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pf.main(["check"] + (["--corpus", str(CORPUS)] if (CORPUS / "leaderboard").exists() else []))
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("PRE_FREE: clean", out.getvalue())

    def test_main_check_fails_when_a_frozen_fact_moves(self):
        import contextlib
        import io
        import archive_policy as ap
        out = io.StringIO()
        with mock.patch.dict(ap.KIND_DEFAULT, {"readout": "semiclassical"}), contextlib.redirect_stdout(out):
            code = pf.main(["check"])
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn("entryKind", out.getvalue())
        out = io.StringIO()
        from export_v2 import readout_overlay
        with mock.patch.object(readout_overlay, "VERIFIER_PIN", "0" * 40), contextlib.redirect_stdout(out):
            code = pf.main(["check"])
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn("readoutLedger", out.getvalue())


class EntryKind(unittest.TestCase):
    def test_axis_tables_and_legacy_reading_are_frozen(self):
        base = json.loads(pf.ENTRY_KINDS.read_text())
        self.assertEqual(pf.compare_entry_kinds(base, pf.entry_kinds()), [])

    @unittest.skipUnless((CORPUS / "leaderboard" / "policy-submissions.json").exists(), "no submission-results snapshot")
    def test_all_archived_entries_read_the_same(self):
        base = json.loads(pf.ENTRY_KINDS.read_text())
        self.assertEqual(len(base["entries"]), 120)
        self.assertEqual(pf.compare_entry_kinds(base, pf.entry_kinds(CORPUS)), [])

    def test_negative_control_moving_a_default_is_caught(self):
        import archive_policy as ap
        base = json.loads(pf.ENTRY_KINDS.read_text())
        with mock.patch.dict(ap.KIND_DEFAULT, {"readout": "semiclassical"}):
            self.assertTrue(pf.compare_entry_kinds(base, pf.entry_kinds()))


class ReadoutLedger(unittest.TestCase):
    def test_four_recorded_pairs_and_the_current_pair(self):
        base = json.loads(pf.LEDGER.read_text())
        facts = pf.ledger_facts()
        self.assertEqual(pf.compare_ledger(base, {"facts": facts}), [])
        self.assertEqual(facts["currentPin"], pf.CURRENT_PIN)
        self.assertTrue(facts["currentRule"].startswith(pf.CURRENT_RULE_PREFIX))
        self.assertEqual([p for p, _ in facts["recordedPairs"]], sorted(pf.RECORDED_PAIR_PINS))
        self.assertEqual(len(facts["recordedPairs"]), 8)

    def test_current_rule_is_the_sha256_of_the_readout_overlay_bytes(self):
        import hashlib
        data = (pf.ROOT / "evaluation/export_v2/readout_overlay.py").read_bytes()
        self.assertEqual(pf.ledger_facts()["currentRule"], hashlib.sha256(data).hexdigest())

    @unittest.skipUnless((CORPUS / "results" / "policy-submissions").exists(), "no submission-results snapshot")
    def test_probe_over_the_snapshot_is_the_frozen_probe(self):
        base = json.loads(pf.LEDGER.read_text())
        self.assertIn("probe", base)
        self.assertEqual(pf.compare_ledger(base, {"facts": pf.ledger_facts(), "probe": pf.ledger_probe(CORPUS)}), [])

    def test_negative_controls(self):
        base = json.loads(pf.LEDGER.read_text())
        for key, value in (("currentPin", "0" * 40), ("recordedSnapshot", "f" * 40), ("ledgerSize", 45)):
            facts = dict(base["facts"], **{key: value})
            self.assertTrue(pf.compare_ledger(base, {"facts": facts}), key)
        if "probe" in base:
            probe = dict(base["probe"], missing=base["probe"]["missing"] + ["f" * 40])
            self.assertTrue(pf.compare_ledger(base, {"facts": base["facts"], "probe": probe}))


if __name__ == "__main__":
    unittest.main()

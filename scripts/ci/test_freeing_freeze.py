"""Guards of the freeze manifest (`freeing_freeze.py`): the tree is clean, the manifest is honest, and the guard is not blind.

Standard library only (hosted CI installs pytest and nothing else). Negative controls edit COPIES of the frozen files in a
temporary directory, never the tree itself.
"""
import ast
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import freeing_freeze as ff  # noqa: E402


def copy_modules(dst: Path) -> None:
    for rel in ff.MODULES:
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ff.ROOT / rel, target)


class FreezeManifest(unittest.TestCase):
    def test_tree_has_no_forbidden_edit(self):
        self.assertEqual(ff.violations(), [])

    def test_manifest_covers_the_14_fingerprinted_modules_and_what_they_hash(self):
        manifest = ff.load_manifest()
        self.assertEqual(len(ff.FINGERPRINTED), 14)
        self.assertEqual(set(manifest["modules"]), set(ff.MODULES))
        self.assertEqual(set(manifest["trees"]), {"evaluation/engine", "TableGeneration"})
        self.assertEqual(manifest["baseCommit"], ff.BASE_COMMIT)

    def test_declared_rule_inputs_cover_every_file_a_fingerprint_names(self):
        """Each `rule_fingerprint()` is read as source: a file name it hashes that the manifest does not list fails here."""
        declared = ff.rule_inputs()
        for rel in ff.FINGERPRINTED:
            tree = ast.parse((ff.ROOT / rel).read_text())
            fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "rule_fingerprint")
            names = {n.value for n in ast.walk(fn) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                     and n.value.endswith((".py", ".json"))}
            listed = {Path(p).name for p in declared[rel]}
            self.assertLessEqual(names, listed, f"{rel} hashes {sorted(names - listed)} which the freeze manifest does not list")
            # every listed input must itself be frozen or pin-literal-only
            for p in declared[rel]:
                self.assertIn(p, ff.MODULES, f"{p} (an input of {rel}) is not in the freeze manifest")

    def test_instrumented_rule_fingerprint_reads_exactly_the_declared_files(self):
        """Run each `rule_fingerprint()` with file reads recorded: what it reads must be what `rule_inputs` declares (the
        comparator's census is read by its `componentRules`, not by `rule_fingerprint` itself)."""
        import builtins
        import importlib
        sys.path.insert(0, str(ff.ROOT / "evaluation"))
        try:
            modules = {rel: importlib.import_module("export_v2." + Path(rel).stem) for rel in ff.FINGERPRINTED}
        except ImportError as e:  # engine dependencies (numpy, Qualtran) absent: hosted CI installs pytest only
            self.skipTest(f"export_v2 does not import here: {e}")
        reads = set()
        orig = {"b": Path.read_bytes, "t": Path.read_text, "o": builtins.open}

        def note(p):
            try:
                reads.add(Path(p).resolve().relative_to(ff.ROOT).as_posix())
            except (ValueError, OSError, TypeError):
                pass

        def rb(self, *a, **k):
            note(self)
            return orig["b"](self, *a, **k)

        def rt(self, *a, **k):
            note(self)
            return orig["t"](self, *a, **k)

        def op(f, *a, **k):
            if isinstance(f, (str, Path)):
                note(f)
            return orig["o"](f, *a, **k)

        declared = ff.rule_inputs()
        indirect = {ff.EXPORT + "comparator_overlay.py": {ff.EXPORT + "hybrid_census.py"}}
        for rel in ff.FINGERPRINTED:
            module = modules[rel]
            reads.clear()
            Path.read_bytes, Path.read_text, builtins.open = rb, rt, op
            try:
                module.rule_fingerprint()
            finally:
                Path.read_bytes, Path.read_text, builtins.open = orig["b"], orig["t"], orig["o"]
            want = set(declared[rel]) - indirect.get(rel, set())
            self.assertEqual(set(reads), want, f"{rel}: reads {sorted(set(reads) ^ want)} differ from the declared inputs")

    def test_every_byte_reading_export_module_is_frozen_or_exempt_with_a_reason(self):
        readers = ff.byte_readers()
        undecided = readers - set(ff.MODULES) - set(ff.BYTE_READERS_EXEMPT)
        self.assertEqual(undecided, set(), f"export_v2 modules read bytes and are neither frozen nor exempt: {sorted(undecided)}")
        for rel, why in ff.BYTE_READERS_EXEMPT.items():
            self.assertTrue(why.strip(), rel)
            self.assertNotIn(rel, ff.MODULES)
            self.assertTrue((ff.ROOT / rel).exists(), rel)

    def test_every_module_of_the_base_commit_with_a_fingerprint_is_in_the_manifest(self):
        """Read from git at the base commit, so a later fork that defines `rule_fingerprint` does not trip it and a baseline
        module that does but is missing from the manifest does."""
        try:
            listing = subprocess.run(["git", "-C", str(ff.ROOT), "ls-tree", "--name-only", ff.BASE_COMMIT, ff.EXPORT],
                                     check=True, capture_output=True, text=True).stdout.split()
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("the base commit is not in this checkout")
        defining = set()
        for rel in listing:
            if not rel.endswith(".py") or Path(rel).name.startswith("test_"):
                continue
            body = subprocess.run(["git", "-C", str(ff.ROOT), "show", f"{ff.BASE_COMMIT}:{rel}"], check=True, capture_output=True).stdout
            if b"def rule_fingerprint" in body:
                defining.add(rel)
        self.assertEqual(defining, set(ff.FINGERPRINTED), sorted(defining ^ set(ff.FINGERPRINTED)))

    def test_manifest_hashes_are_those_of_the_base_commit(self):
        commit = ff.BASE_COMMIT
        try:
            subprocess.run(["git", "-C", str(ff.ROOT), "cat-file", "-e", f"{commit}^{{commit}}"], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("the base commit is not in this checkout")
        for rel, rec in ff.load_manifest()["modules"].items():
            shown = subprocess.run(["git", "-C", str(ff.ROOT), "show", f"{commit}:{rel}"], capture_output=True, check=True).stdout
            self.assertEqual(ff.sha(shown), rec["sha256"], rel)

    def test_git_reports_no_frozen_path_changed_since_the_base(self):
        changed = ff.git_cross_check()
        if changed is None:
            self.skipTest("the base commit is not in this checkout")
        self.assertEqual(changed, [])


class NegativeControls(unittest.TestCase):
    """The guard must fail on a forbidden edit and pass on an allowed one, or a green run means nothing."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="freeing-freeze-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        copy_modules(self.tmp)
        self.manifest = ff.load_manifest()

    def check(self, **kw):
        return ff.violations(self.tmp, self.manifest, trees=False, **kw)

    def test_copy_is_clean(self):
        self.assertEqual(self.check(registered_edits={}), [])

    def test_one_byte_in_a_frozen_module_is_caught(self):
        for rel in (ff.EXPORT + "qft_overlay.py", ff.EXPORT + "comparator_overlay.py", ff.EXPORT + "hybrid_census.py",
                    ff.EXPORT + "data/board_instance.json", ff.EXPORT + "canon.py", "evaluation/tree_route/lean_modules.py"):
            path = self.tmp / rel
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            self.assertTrue(any(rel in v for v in self.check(registered_edits={})), rel)
            path.write_bytes(original)

    def test_a_comment_in_a_pin_literal_module_is_caught_but_the_literal_is_not(self):
        path = self.tmp / (ff.EXPORT + "readout_overlay.py")
        original = path.read_bytes()
        path.write_bytes(original.replace(b"c5c1a0fc9c9284d80be5788d0b41892f4fd9bb04", b"0" * 40))
        self.assertEqual(self.check(registered_edits={}), [], "the repin tool's edit must be allowed")
        path.write_bytes(original + b"# a comment\n")
        self.assertTrue(any("readout_overlay.py" in v for v in self.check(registered_edits={})))
        path.write_bytes(original.replace(b'VERIFIER_PIN = "c5c1a0fc9c9284d80be5788d0b41892f4fd9bb04"', b"VERIFIER_PIN = 'x'"))
        self.assertTrue(any("VERIFIER_PIN" in v or "readout_overlay.py" in v for v in self.check(registered_edits={})))

    def test_fallback_edit_needs_a_registered_hash(self):
        rel = ff.EXPORT + "fallback_overlay.py"
        path = self.tmp / rel
        path.write_bytes(path.read_bytes() + b"\n# the one pre-registered edit\n")
        self.assertTrue(any(rel in v for v in self.check(registered_edits={})))
        self.assertTrue(any(rel in v for v in self.check(registered_edits={rel: ["0" * 64]})))
        self.assertEqual(self.check(registered_edits={rel: [ff.sha(path.read_bytes())]}), [])

    def test_two_registered_hashes_for_the_fallback_overlay_are_refused(self):
        rel = ff.EXPORT + "fallback_overlay.py"
        found = self.check(registered_edits={rel: ["a" * 64, "b" * 64]})
        self.assertTrue(any("more than one registered edit" in v for v in found), found)

    def test_a_pin_move_in_both_pin_modules_is_allowed(self):
        for name in ("readout_overlay.py", "primitive_overlay.py"):
            path = self.tmp / (ff.EXPORT + name)
            data = path.read_bytes()
            self.assertTrue(ff.PIN_LINE.search(data), name)
            path.write_bytes(ff.PIN_LINE.sub(rb"\g<1>" + b"1" * 40 + rb"\g<2>", data))
        self.assertEqual(self.check(registered_edits={}), [])

    def _tree_setup(self):
        for rel in ff.LOCKED_FILES:
            dst = self.tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ff.ROOT / rel, dst)
        tree = self.tmp / "evaluation" / "engine"
        (tree / "sub").mkdir(parents=True)
        (tree / "sub" / "a.py").write_text("x = 1\n")
        (tree / "empty").mkdir()
        (self.tmp / "TableGeneration").mkdir(exist_ok=True)
        manifest = dict(self.manifest, trees={t: ff.tree_digest(self.tmp, t) for t in ff.TREES},
                        lockedFiles={f: ff.sha((self.tmp / f).read_bytes()) for f in ff.LOCKED_FILES})
        return tree, manifest

    def test_a_locked_file_edit_is_caught(self):
        tree, manifest = self._tree_setup()
        self.assertEqual(ff.violations(self.tmp, manifest, registered_edits={}), [])
        for rel in ff.LOCKED_FILES:
            path = self.tmp / rel
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            found = ff.violations(self.tmp, manifest, registered_edits={})
            self.assertTrue(any(rel in v for v in found), f"{rel}: {found}")
            path.write_bytes(original)

    @staticmethod
    def _tree_edits(tree: Path) -> dict:
        return {
            "content": lambda: (tree / "sub" / "a.py").write_text("x = 2\n"),
            "new empty file": lambda: (tree / "sub" / "b.py").write_text(""),
            "new empty directory": lambda: (tree / "sub" / "d").mkdir(),
            "executable bit": lambda: (tree / "sub" / "a.py").chmod(0o755),
            "symlink": lambda: (tree / "sub" / "l").symlink_to("a.py"),
            "sourceless module": lambda: (tree / "sub" / "m.pyc").write_bytes(b"\0"),
            "py inside __pycache__": lambda: ((tree / "sub" / "__pycache__").mkdir(),
                                              (tree / "sub" / "__pycache__" / "x.py").write_text("y")),
            "removed directory": lambda: (tree / "empty").rmdir(),
        }

    def test_a_tree_edit_is_caught_whatever_its_shape(self):
        tree, manifest = self._tree_setup()
        self.assertEqual(ff.violations(self.tmp, manifest, registered_edits={}), [])
        for name in self._tree_edits(tree):
            shutil.rmtree(self.tmp / "evaluation")  # a fresh tree per shape
            tree, manifest = self._tree_setup()
            self._tree_edits(tree)[name]()
            found = ff.violations(self.tmp, manifest, registered_edits={})
            self.assertTrue(any("evaluation/engine" in v for v in found), f"{name} not caught")

    def test_a_package_or_compiled_module_shadowing_a_frozen_module_is_caught(self):
        rel = ff.EXPORT + "qft_overlay.py"
        pkg = self.tmp / ff.EXPORT / "qft_overlay"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("def rule_fingerprint():\n    return 'x'\n")
        self.assertTrue(any("shadowed" in v and rel in v for v in self.check(registered_edits={})))
        shutil.rmtree(pkg)
        (self.tmp / ff.EXPORT / "qft_overlay.cpython-312-darwin.so").write_bytes(b"")
        self.assertTrue(any("shadowed" in v for v in self.check(registered_edits={})))

    def test_generated_text_modules_with_stamped_hashes_are_frozen(self):
        for rel in (ff.EXPORT + "canon.py", "evaluation/tree_route/lean_modules.py"):
            self.assertEqual(ff.MODULES[rel], ff.FROZEN)
            self.assertNotIn(rel, ff.FINGERPRINTED)

    def test_a_missing_module_is_caught(self):
        (self.tmp / (ff.EXPORT + "pp_cma.py")).unlink()
        self.assertTrue(any("missing" in v for v in self.check(registered_edits={})))

    def test_tree_digest_sees_content_names_and_new_files_but_not_caches(self):
        tree = self.tmp / "t"
        (tree / "a").mkdir(parents=True)
        (tree / "a" / "f.py").write_text("x")
        before = ff.tree_digest(self.tmp, "t")
        (tree / "a" / "__pycache__").mkdir()
        (tree / "a" / "__pycache__" / "f.pyc").write_text("noise")
        (tree / ".DS_Store").write_text("noise")
        self.assertEqual(ff.tree_digest(self.tmp, "t"), before)
        (tree / "a" / "f.py").write_text("y")
        self.assertNotEqual(ff.tree_digest(self.tmp, "t"), before)
        (tree / "a" / "f.py").write_text("x")
        (tree / "a" / "g.py").write_text("")
        self.assertNotEqual(ff.tree_digest(self.tmp, "t"), before)

    def _submission_tree(self):
        sub = self.tmp / "TableGeneration" / "Submission"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / "Policy.lean").write_text("def submittedComparator := 1\n")
        (sub / "Defs.lean").write_text("def d := 1\n")
        return sub

    def test_a_submission_edits_only_its_policy_file_and_the_guard_lets_that_through(self):
        """The submitted policy replaces TableGeneration/Submission/Policy.lean by design: not an epoch migration."""
        _, manifest = self._tree_setup()
        sub = self._submission_tree()
        manifest["trees"]["TableGeneration"] = ff.tree_digest(self.tmp, "TableGeneration")
        (sub / "Policy.lean").write_text("def submittedComparator := 2\n-- a different submission\n")
        self.assertEqual(ff.tree_digest(self.tmp, "TableGeneration"), manifest["trees"]["TableGeneration"])
        self.assertFalse([v for v in ff.violations(self.tmp, manifest, registered_edits={}) if "TableGeneration/**" in v])

    def test_every_other_file_under_the_tree_stays_locked(self):
        _, manifest = self._tree_setup()
        sub = self._submission_tree()
        recorded = manifest["trees"]["TableGeneration"] = ff.tree_digest(self.tmp, "TableGeneration")
        for name, edit in {
            "a sibling edited": lambda: (sub / "Defs.lean").write_text("def d := 2\n"),
            "a sibling added": lambda: (sub / "Extra.lean").write_text(""),
            "a sibling removed": lambda: (sub / "Defs.lean").unlink(),
            "another directory": lambda: ((self.tmp / "TableGeneration" / "Other.lean").write_text("x")),
        }.items():
            edit()
            self.assertNotEqual(ff.tree_digest(self.tmp, "TableGeneration"), recorded, name)
            self.assertTrue([v for v in ff.violations(self.tmp, manifest, registered_edits={}) if "TableGeneration/**" in v], name)
            shutil.rmtree(self.tmp / "TableGeneration")
            sub = self._submission_tree()

    def test_a_submission_may_add_or_edit_its_summary_and_the_guard_lets_that_through(self):
        """A submission can carry `summary.tex` beside its policy (a new file, then an edit): not an epoch migration."""
        _, manifest = self._tree_setup()
        sub = self._submission_tree()
        recorded = manifest["trees"]["TableGeneration"] = ff.tree_digest(self.tmp, "TableGeneration")
        (sub / "summary.tex").write_text("\\section{A summary}\n")
        self.assertEqual(ff.tree_digest(self.tmp, "TableGeneration"), recorded, "adding the summary")
        (sub / "summary.tex").write_text("\\section{A different summary}\n")
        self.assertEqual(ff.tree_digest(self.tmp, "TableGeneration"), recorded, "editing the summary")
        self.assertFalse([v for v in ff.violations(self.tmp, manifest, registered_edits={}) if "TableGeneration/**" in v])
        (sub / "Other.tex").write_text("")
        self.assertNotEqual(ff.tree_digest(self.tmp, "TableGeneration"), recorded, "any other file beside it stays locked")

    def test_the_exemption_is_exactly_the_submission_files(self):
        self.assertEqual(ff.EXEMPT, ("TableGeneration/Submission/Policy.lean", "TableGeneration/Submission/summary.tex"))

    def _git_repo(self):
        sub = self._submission_tree()
        git = lambda *a: subprocess.run(["git", "-C", str(self.tmp), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                        check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        git("add", "-A")
        git("commit", "-q", "-m", "base")
        return sub, git("rev-parse", "HEAD")

    def test_git_cross_check_ignores_the_submission_file_and_nothing_else(self):
        sub, base = self._git_repo()
        self.assertEqual(ff.git_cross_check(self.tmp, base), [])
        (sub / "Policy.lean").write_text("def submittedComparator := 3\n")
        self.assertEqual(ff.git_cross_check(self.tmp, base), [], "an edit of the submission file is not an epoch migration")
        (sub / "summary.tex").write_text("\\section{A summary}\n")
        self.assertEqual(ff.git_cross_check(self.tmp, base), [], "nor is the summary beside it")
        (sub / "Defs.lean").write_text("def d := 3\n")
        self.assertEqual(ff.git_cross_check(self.tmp, base), ["TableGeneration/Submission/Defs.lean"])
        (sub / "Defs.lean").write_text("def d := 1\n")
        (sub / "New.lean").write_text("")
        self.assertEqual(ff.git_cross_check(self.tmp, base), ["TableGeneration/Submission/New.lean"])


#: sha256 of each recorded baseline. A re-record changes these on purpose and a reviewer sees the line move; a silent
#: re-record (or an edit of a baseline) fails the test. The two lists a later row is allowed to extend are not pinned.
PINNED_BASELINES = {
    "entry_kind_baseline.json": "aafa3e04c2572aec53cf34d68cfe1e34d2f71e5e6d19bd2e3db0270e8bfe66da",
    "freeze_manifest.json": "d32fbc1313c85b14f092e69798295f7298be490a18be7b1ba95e512b2433b4da",
    "pre_free_surface.json.gz": "9f6b7f3c014a01928437b0cc9c9d27e89214c6b2c9165fb3b4cbcb49fc0e6c75",
    "price_baseline.json": "e4813cfefd9c7b947693fc69b8bee35efe90621581b67134f0a21db1d9f6895b",
    "readout_ledger_baseline.json": "3cccdf64a0ea88f8726b1b94d89302b237f23d11610c18aa09d7092cb704c82d",
    "trust_table13.json": "403379ef7bd5436c3fbf253d1cd3d4cc8ecb1290a3d3db62f0c73fb1b80ec323",
}


class RecordedBaselines(unittest.TestCase):
    def test_baseline_files_are_the_pinned_ones(self):
        for name, digest in PINNED_BASELINES.items():
            path = ff.DATA / name
            self.assertTrue(path.exists(), name)
            self.assertEqual(ff.sha(path.read_bytes()), digest, f"{name} was re-recorded or edited")


if __name__ == "__main__":
    unittest.main()

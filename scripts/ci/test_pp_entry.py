"""pp_entry: the CI step that copies the PhaseProduct-board entry an order-finding submission names. No network: the
GitHub API is a dictionary of URLs."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]

import pp_entry  # noqa: E402

ID = "ab" * 20
COMMIT = "c" * 40
API = f"https://api.github.com/repos/{pp_entry.REPOSITORY}"
SOURCE = f'namespace PolicySubmission\ndef phaseProductEntry : String := "{ID}"\ndef policy := 1\nend PolicySubmission\n'


def archive(entries, files, ref=COMMIT):
    """The API pages of an archive whose branch tip is COMMIT; the files are served at `ref`."""
    pages = {f"{API}/commits/{pp_entry.BRANCH}": {"sha": COMMIT},
             f"{API}/contents/{pp_entry.INDEX_PATH}?ref={ref}": {"schema": "forshor.policy-archive/v1", "policies": entries}}
    for (head, name), doc in files.items():
        pages[f"{API}/contents/{pp_entry.ENTRY_DIR}/{head}/{name}.json?ref={ref}"] = doc
    asked = []

    def fetch(url, raw):
        asked.append((url, raw))
        if url not in pages:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return json.dumps(pages[url]).encode()
    return fetch, asked


class PPEntry(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.out = Path(self.t.name) / "pp-entry"

    def tearDown(self):
        self.t.cleanup()

    def test_the_named_entry_is_copied_in_the_layout_the_verifier_reads(self):
        entry = {"policy_id": ID, "digest": "d" * 16, "mode": "pair", "board": "pp"}
        fetch, asked = archive([entry], {(ID, "verification"): {"envelope": {"x": 1}}, (ID, "policy"): {"digest": "d" * 16}})
        lookup = pp_entry.fetch_entry(SOURCE, self.out, fetch)
        self.assertEqual(lookup, {"schema": pp_entry.LOOKUP_SCHEMA, "id": ID, "found": True, "archiveCommit": COMMIT})
        self.assertEqual(json.loads((self.out / "entry.json").read_text()), entry)
        self.assertEqual(json.loads((self.out / "verification.json").read_text()), {"envelope": {"x": 1}})
        self.assertEqual(json.loads((self.out / "lookup.json").read_text()), lookup)
        self.assertTrue(all(raw for url, raw in asked if "/contents/" in url), "file contents are asked for raw")
        sys.path.insert(0, str(HERE.parents[1] / "evaluation"))
        from export_v2 import pp_input
        self.assertEqual(pp_entry.LOOKUP_SCHEMA, pp_input.LOOKUP_SCHEMA, "the writer and the reader name one schema")
        self.assertEqual(pp_input.load(self.out, ID)["entry"], entry)

    def test_every_file_is_read_at_the_commit_read_first_not_at_the_branch(self):
        # Fails if the index and the entry's files are read at the branch name: an archive push between two reads would
        # give a bundle whose files come from two commits, under a lookup that names only one.
        entry = {"policy_id": ID, "digest": "d" * 16, "mode": "pair", "board": "pp"}
        files = {(ID, "verification"): {"envelope": {"x": 1}}, (ID, "policy"): {"digest": "d" * 16}}
        fetch, asked = archive([entry], files)
        self.assertTrue(pp_entry.fetch_entry(SOURCE, self.out, fetch)["found"])
        self.assertTrue(all(url.endswith(f"?ref={COMMIT}") for url, _ in asked if "/contents/" in url), asked)
        self.assertEqual([url for url, _ in asked][0], f"{API}/commits/{pp_entry.BRANCH}", "the commit is read first")
        fetch, _ = archive([entry], files, ref=pp_entry.BRANCH)
        self.assertIsNone(pp_entry.fetch_entry(SOURCE, Path(self.t.name) / "at-branch", fetch))

    def test_an_id_the_archive_does_not_have_is_recorded_as_not_found(self):
        fetch, _ = archive([{"policy_id": "9" * 40}], {})
        self.assertFalse(pp_entry.fetch_entry(SOURCE, self.out, fetch)["found"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["lookup.json"])

    def test_nothing_is_written_when_the_file_names_no_entry_or_the_archive_cannot_be_read(self):
        fetch, asked = archive([], {})
        self.assertIsNone(pp_entry.fetch_entry("namespace PolicySubmission\ndef policy := 1\nend PolicySubmission\n", self.out, fetch))
        self.assertEqual(asked, [], "a file that names no entry costs no request")
        self.assertIsNone(pp_entry.fetch_entry(SOURCE.replace(ID, ID.upper()), self.out, fetch), "a refused declaration")
        broken = {"policy_id": ID, "board": "pp"}
        fetch, _ = archive([broken], {})                    # the entry's files are missing: an incomplete bundle is no bundle
        self.assertIsNone(pp_entry.fetch_entry(SOURCE, self.out, fetch))
        self.assertFalse(self.out.exists())

    def test_the_cli_never_fails_the_job(self):
        self.assertEqual(pp_entry.main(["fetch", "--source", str(Path(self.t.name) / "missing.lean"), "--out", str(self.out)]), 0)


BUILTIN = "be" * 20
FAKE_BINARY = f"""#!{sys.executable}
import json, sys
head = json.loads(sys.stdin.read())["head"]
argv = sys.argv[1:]
if "--catalog" in argv:
    rows = json.load(open(argv[argv.index("--catalog") + 1]))
    if any(r["id"] == "{BUILTIN}" for r in rows):
        print("catalog_shadows_builtin_head", file=sys.stderr); sys.exit(2)
    held = any(r["id"] == head and r["prices"].get("pp") for r in rows)
else:
    held = False
ok = held or head == "{BUILTIN}"
print(json.dumps({{"ok": ok, "refusal": None if ok else {{"code": "E:unknown_head", "reason": "unknown_head"}}}}))
"""


def rust_verification(request=None, submitted=None, route="rust_v2"):
    return {"route": route, "digest": "d" * 64, "boards": ["pp", "full"],
            "canonicalSubmission": {"board": "pp", "request": request or {"mode": "PhaseProduct", "bands": [], "tree": [0]},
                                    "submitted": submitted or {}},
            "bills": {"pp/1e-2": {"Q": 4501, "T": 8872698.5}}}


class Catalog(unittest.TestCase):
    """`catalog`: the ForShor-Rust overlay row for an entry published after the pinned binary was built."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.dir = Path(self.t.name)
        self.binary = self.dir / "forshor"
        self.binary.write_text(FAKE_BINARY)
        self.binary.chmod(0o755)
        self.out = self.dir / "catalog.json"

    def tearDown(self):
        self.t.cleanup()

    def bundle(self, policy_id, verification, found=True):
        entry = self.dir / "pp-entry"
        entry.mkdir(exist_ok=True)
        (entry / "verification.json").write_text(json.dumps(verification))
        (entry / "lookup.json").write_text(json.dumps({"schema": pp_entry.LOOKUP_SCHEMA, "id": policy_id, "found": found}))
        return entry

    def test_the_row_carries_the_entry_request_declarations_and_price(self):
        leaf = {"schema": "forshor.phase-leaf/v1", "form": "signed_product"}
        row = pp_entry.catalog_row(ID, rust_verification({"mode": "PhaseProduct", "bands": [], "sliced_add": True},
                                                         {"submitted_phase_leaf": leaf, "submitted_readout": "semiclassical"}))
        self.assertEqual(row["id"], ID)
        self.assertEqual(row["request"], {"mode": "PhaseProduct", "bands": [], "sliced_add": True})
        self.assertEqual(row["methods"], {"adder": "sliced"})
        self.assertEqual(row["submitted"], {"submitted_phase_leaf": leaf}, "only the product declarations the binary binds")
        self.assertEqual(row["prices"], {"pp": {"Q": 4501, "T": 8872698.5}})
        self.assertEqual(row["route"], "band")
        self.assertIsNone(pp_entry.catalog_row(ID, rust_verification(route="lean")), "only a ForShor-Rust verification")
        self.assertIsNone(pp_entry.catalog_row(ID, {**rust_verification(), "boards": ["full"]}), "only a PhaseProduct-board entry")
        self.assertIsNone(pp_entry.catalog_row(ID.upper(), rust_verification()))

    def test_an_entry_the_binary_lacks_gets_a_row_it_then_holds(self):
        written = pp_entry.write_catalog(self.bundle(ID, rust_verification()), self.binary, self.out)
        self.assertEqual(written, self.out)
        self.assertEqual([r["id"] for r in json.loads(self.out.read_text())], [ID])

    def test_a_built_in_entry_or_an_unusable_bundle_gets_none(self):
        self.assertIsNone(pp_entry.write_catalog(self.bundle(BUILTIN, rust_verification()), self.binary, self.out))
        self.assertFalse(self.out.exists())
        self.assertIsNone(pp_entry.write_catalog(self.bundle(ID, rust_verification(), found=False), self.binary, self.out))
        self.assertIsNone(pp_entry.write_catalog(self.dir / "nothing", self.binary, self.out))
        self.assertIsNone(pp_entry.write_catalog(self.bundle(ID, rust_verification()), self.dir / "no-binary", self.out))
        self.assertFalse(self.out.exists())

    def test_the_publish_job_reads_the_entry_from_its_archive_checkout(self):
        archive = self.dir / "archive"
        (archive / pp_entry.ENTRY_DIR / ID).mkdir(parents=True)
        (archive / pp_entry.ENTRY_DIR / ID / "verification.json").write_text(json.dumps(rust_verification()))
        source = json.dumps({"board": "full", "phaseProductEntry": ID, "request": {}, "submitted": {}})
        self.assertEqual(pp_entry.archive_catalog(archive, source, self.binary, self.out), self.out)
        self.assertIsNone(pp_entry.archive_catalog(archive, json.dumps({"board": "full"}), self.binary, self.dir / "x.json"))
        self.assertIsNone(pp_entry.archive_catalog(self.dir / "empty", source, self.binary, self.dir / "y.json"))

    def test_a_malformed_archived_record_raises_instead_of_reading_as_no_entry(self):
        """L8: a record that parses but is not an object (or a bills block that is a list) is a defect. It used to be read
        as "no entry" (AttributeError caught with the I/O errors), so the design was priced without its PhaseProduct entry."""
        archive = self.dir / "archive"
        (archive / pp_entry.ENTRY_DIR / ID).mkdir(parents=True)
        source = json.dumps({"board": "full", "phaseProductEntry": ID, "request": {}, "submitted": {}})
        (archive / pp_entry.ENTRY_DIR / ID / "verification.json").write_text(json.dumps([rust_verification()]))
        with self.assertRaises(TypeError):
            pp_entry.archive_catalog(archive, source, self.binary, self.out)
        with self.assertRaises(TypeError):
            pp_entry.write_catalog(self.bundle(ID, [rust_verification()]), self.binary, self.out)
        bad_bills = dict(rust_verification(), bills=[1, 2])
        (archive / pp_entry.ENTRY_DIR / ID / "verification.json").write_text(json.dumps(bad_bills))
        with self.assertRaises(AttributeError):
            pp_entry.archive_catalog(archive, source, self.binary, self.out)
        self.assertFalse(self.out.exists())

    def test_the_cli_exports_the_overlay_and_never_fails_the_job(self):
        env_file = self.dir / "github_env"
        entry = self.bundle(ID, rust_verification())
        import os
        old = os.environ.get("GITHUB_ENV")
        os.environ["GITHUB_ENV"] = str(env_file)
        try:
            self.assertEqual(pp_entry.main(["catalog", "--entry", str(entry), "--binary", str(self.binary), "--out", str(self.out)]), 0)
            self.assertEqual(env_file.read_text(), f"FORSHOR_RUST_CATALOG={self.out}\n")
            self.assertEqual(pp_entry.main(["catalog", "--entry", str(self.dir / "none"), "--binary", str(self.binary),
                                            "--out", str(self.dir / "z.json")]), 0)
            self.assertEqual(env_file.read_text(), f"FORSHOR_RUST_CATALOG={self.out}\n", "no row, no variable")
        finally:
            if old is None:
                os.environ.pop("GITHUB_ENV", None)
            else:
                os.environ["GITHUB_ENV"] = old


if __name__ == "__main__":
    unittest.main()


class VerifierHandoff(unittest.TestCase):
    """The verifier hands the binary the entry the verified file itself names, in either format, wherever it runs."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.dir = Path(self.t.name)
        self.binary = self.dir / "forshor"
        self.binary.write_text(FAKE_BINARY)
        self.binary.chmod(0o755)
        self.fetch, self.asked = archive([{"policy_id": ID}], {(ID, "verification"): rust_verification(), (ID, "policy"): {}})

    def tearDown(self):
        self.t.cleanup()

    def test_a_policy_lean_source_gets_its_entry_overlay(self):
        got = pp_entry.catalog_for_source(SOURCE, self.binary, self.dir / "work", is_json=False, fetch=self.fetch)
        self.assertIsNotNone(got)
        self.assertEqual([r["id"] for r in json.loads(got.read_text())], [ID])

    def test_a_ci_overlay_for_another_entry_is_not_used_and_one_for_this_entry_is(self):
        other = self.dir / "other.json"
        other.write_text(json.dumps([{"id": "cd" * 20}]))   # e.g. written from the seeded Submission/policy.json
        got = pp_entry.catalog_for_source(SOURCE, self.binary, self.dir / "work", is_json=False, fetch=self.fetch, existing=other)
        self.assertNotEqual(got, other)
        self.assertEqual([r["id"] for r in json.loads(got.read_text())], [ID])
        mine = self.dir / "mine.json"
        mine.write_text(json.dumps([{"id": ID}]))
        self.assertEqual(pp_entry.catalog_for_source(SOURCE, self.binary, self.dir / "w2", is_json=False, fetch=self.fetch, existing=mine), mine)

    def test_a_malformed_archive_index_raises_instead_of_giving_no_overlay(self):
        """A commits page or an index that is a list (`.get` raises) is a defect, not an unreadable archive."""
        fetch, _ = archive([{"policy_id": ID}], {(ID, "verification"): rust_verification(), (ID, "policy"): {}})

        def list_commit(url, raw):
            if url.endswith(f"/commits/{pp_entry.BRANCH}"):
                return json.dumps([{"sha": COMMIT}]).encode()
            return fetch(url, raw)
        with self.assertRaises(AttributeError):
            pp_entry.catalog_for_source(SOURCE, self.binary, self.dir / "work", is_json=False, fetch=list_commit)

    def test_no_entry_or_an_unreadable_archive_gives_no_overlay(self):
        plain = "namespace PolicySubmission\ndef policy := 1\nend PolicySubmission\n"
        self.assertIsNone(pp_entry.catalog_for_source(plain, self.binary, self.dir / "work", is_json=False, fetch=self.fetch))

        def down(url, raw):
            raise urllib.error.URLError("offline")
        self.assertIsNone(pp_entry.catalog_for_source(SOURCE, self.binary, self.dir / "work", is_json=False, fetch=down))

    def test_the_rust_verifier_passes_the_overlay_for_a_policy_lean_submission(self):
        sys.path.insert(0, str(HERE.parent))
        import rust_verifier
        repo = self.dir / "repo"
        (repo / "TableGeneration/Submission").mkdir(parents=True)
        (repo / "TableGeneration/Submission/Policy.lean").write_text(SOURCE)
        seen = self.dir / "argv.json"
        intake = self.dir / "intake.py"
        intake.write_text(f"""import json, sys
argv = sys.argv[1:]
json.dump(argv, open({str(seen)!r}, "w"))
open(argv[argv.index("--out") + 1], "w").write(json.dumps({{"refused": True, "reason": "stop here"}}))
""")
        with unittest.mock.patch.object(rust_verifier, "_check_source_preflight",
                                        lambda *a, **k: (rust_verifier.check("source", True, "ok"), None)):
            rust_verifier.run(repo, self.dir / "out", get_changed_files=lambda _r: (True, ["TableGeneration/Submission/Policy.lean"], "d"),
                              env={"FORSHOR_RUST_BIN": str(self.binary), "TABLE_GEN_LOGIN": "alice"},
                              intake=[sys.executable, str(intake)], legacy_compat=True, entry_fetch=self.fetch)
        argv = json.loads(seen.read_text())
        self.assertIn("--catalog", argv)
        self.assertEqual([r["id"] for r in json.loads(Path(argv[argv.index("--catalog") + 1]).read_text())], [ID])
